from datetime import timedelta, timezone

import requests

from kakao_geocoder import KAKAO_REST_API_KEY, KAKAO_TIMEOUT, KakaoRequestError, session

# 카카오 경로 조회: 대중교통(v1.3.0), 도보·자가용(v1.6.0)
# - 화면이 POST /route 로 건물·직장 좌표를 보내면, 여기서 카카오를 한 번 불러 경로를 골라 돌려줌
# - 카카오 정책: 결과(시간·요금·좌표)는 저장·캐시하지 않고 실시간으로만 씀
# - 서버 로그에 좌표가 남지 않게, 오류 메시지에 카카오 응답 본문을 넣지 않음

ROUTE_URL = "https://dapi.kakao.com/v2/routing/publictraffic"
WALK_URL = "https://dapi.kakao.com/v2/routing/walk"
CAR_URL = "https://apis-navi.kakaomobility.com/v1/future/directions"   # 자가용은 카카오모빌리티, 출발 시각을 정할 수 있음
KST = timezone(timedelta(hours=9))                    # 한국 시간 (배포 서버 시계는 UTC)
EXTRA_ROUTES = 3           # 가장 빠른 경로 말고 더 보여 줄 경로 수 (카카오 추천 순서)


class KakaoQuotaError(KakaoRequestError):
    """카카오 하루 무료 한도(대중교통·도보 각 1,000건, 자가용 5,000건)를 다 씀 → 화면은 직선 추정으로 대신"""


def is_quota_error(response):
    """한도 초과 응답인지: 429, 또는 400 + 코드 -10 (카카오가 두 가지로 알려 줌)"""
    if response.status_code == 429:
        return True
    if response.status_code != 400:
        return False
    try:
        return response.json().get("code") == -10
    except ValueError:       # JSON 이 아닌 응답
        return False


def kakao_get(url, params):
    """
    카카오 경로 API 한 번 호출 → 응답 JSON (대중교통·도보·자가용이 같이 씀)
    키 없음·연결 실패(한 번 더 시도 후)·오류 응답이면 KakaoRequestError, 한도 초과면 KakaoQuotaError
    오류 메시지에는 응답 본문과 주소를 넣지 않음 (좌표가 있을 수 있음)
    """
    if not KAKAO_REST_API_KEY:
        raise KakaoRequestError("KAKAO_REST_API_KEY가 설정되지 않았습니다.")

    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    for attempt in (1, 2):   # 연결이 끊기는 경우 한 번 더
        try:
            response = session.get(url, headers=headers, params=params, timeout=KAKAO_TIMEOUT)
        except requests.RequestException as e:
            if attempt == 2:
                raise KakaoRequestError(f"연결 실패: {type(e).__name__}") from e
            continue
        if is_quota_error(response):
            raise KakaoQuotaError(f"한도 초과 (Status Code {response.status_code})")
        if response.status_code != 200:
            raise KakaoRequestError(f"Status Code {response.status_code}")
        try:
            return response.json()
        except ValueError as e:                        # 200 인데 JSON 이 아님 (점검 안내 화면 등)
            raise KakaoRequestError("JSON 이 아닌 응답") from e


def fetch_transit_routes(start_lat, start_lng, end_lat, end_lng):
    """카카오 대중교통 경로 원본 목록 (카카오 추천 순서, 보통 15개). 경로가 없으면 [], 오류는 kakao_get 과 같음"""
    body = kakao_get(ROUTE_URL, {"start_x": start_lng, "start_y": start_lat, "end_x": end_lng, "end_y": end_lat})   # x = 경도, y = 위도
    status = body.get("status")
    if status == "INVALID_REQUEST":
        raise KakaoRequestError("INVALID_REQUEST")
    if status != "OK":       # NO_RESULTS, EQUAL_POINTS, STARTNODES_NULL, ENDNODES_NULL = 경로 없음
        return []
    return body.get("routes") or []


def pick_routes(routes, extra=EXTRA_ROUTES):
    """0번 = 가장 빠른 경로(시간이 같으면 추천 순서가 앞선 것), 그다음 나머지를 카카오 추천 순서대로 extra 개"""
    if not routes:
        return []
    fastest = min(range(len(routes)), key=lambda i: routes[i]["properties"]["totalTime"])   # 같으면 앞 번호
    others = [r for i, r in enumerate(routes) if i != fastest]
    return [routes[fastest]] + others[:extra]


def to_minutes(seconds):
    """초 → 분, 반올림 (0.5는 올림. 파이썬 round 는 2.5 → 2 라서 쓰지 않음)"""
    return int(seconds / 60 + 0.5)


def ride_name(props):
    """타는 구간 이름: 지하철은 노선 이름(3호선), 버스는 '버스 470' (여러 대면 첫 번째)"""
    vehicles = props.get("vehicles") or []
    name = vehicles[0].get("name") if vehicles else None
    if props.get("type") == "BUS":
        return f"버스 {name}" if name else "버스"
    return name or "지하철"


def make_line(points, walk):
    """
    지도에 그릴 선 하나. points 는 카카오 순서 [[경도, 위도], …] → 화면 순서 [[위도, 경도], …] 로 바꿈
    walk 가 True 면 걷는 구간(점선). 소수 5자리(약 1m)로 줄여 응답을 작게 함
    """
    return {"walk": walk, "points": [[round(y, 5), round(x, 5)] for x, y in points]}


def transit_lines(route):
    """대중교통 경로의 구간별 선. 점이 2개보다 적은 구간은 그릴 수 없으므로 뺌 (집 ↔ 정류장은 카카오가 좌표를 안 줌)"""
    lines = []
    for s in route.get("steps") or []:
        points = (s.get("path") or {}).get("points") or []
        if len(points) >= 2:
            lines.append(make_line(points, s.get("properties", {}).get("type") == "WALKING"))
    return lines


def summarize(route):
    """
    경로 하나 → 화면에 보낼 값
    minutes = 전체 시간(카카오 totalTime: 승차 + 도보, 대기시간 제외), rides = 타는 구간마다 { name, minutes }, walk_minutes = 나머지
    fare = 요금 value, 없으면 min(최소 요금), 둘 다 없으면 None. fare_max = max 가 있고 fare 와 다를 때만
    distance = 전체 거리(m), toll = 통행료(자가용만 씀), lines = 지도에 그릴 선
    """
    props = route.get("properties", {})
    minutes = to_minutes(props.get("totalTime", 0))

    rides, seconds, ride_minutes = [], 0, 0          # 앞에서부터 더해 가며 반올림: 구간의 분을 더하면 늘 전체와 맞음 (하나씩 반올림하면 1~2분 어긋남)
    for step in route.get("steps") or []:
        p = step.get("properties", {})
        if p.get("type") == "WALKING":
            continue
        seconds += p.get("time", 0)
        rides.append({"name": ride_name(p), "minutes": to_minutes(seconds) - ride_minutes})
        ride_minutes = to_minutes(seconds)

    fare_info = props.get("fare") or {}
    fare = fare_info.get("value", fare_info.get("min"))
    fare_max = fare_info.get("max")
    if fare_max == fare:
        fare_max = None

    return {
        "minutes": minutes,
        "rides": rides,
        "walk_minutes": max(0, minutes - ride_minutes),
        "fare": fare,
        "fare_max": fare_max,
        "distance": props.get("totalDistance"),
        "toll": None,
        "lines": transit_lines(route),
    }


def find_transit_routes(start_lat, start_lng, end_lat, end_lng):
    """/route 에서 부름: 카카오 한 번 → 가장 빠른 경로 + 추천 3개를 요약해서 돌려줌 (저장하지 않음)"""
    routes = fetch_transit_routes(start_lat, start_lng, end_lat, end_lng)
    return [summarize(r) for r in pick_routes(routes)]


def one_route(seconds, distance, parts, walk, toll=None):
    """도보·자가용 경로 1개를 대중교통(summarize)과 같은 모양으로. parts = 구간별 좌표 목록 → 선 하나로 이음 (구간이 만나는 점은 한 번만)"""
    points = []
    for part in parts:
        for p in part:
            if not points or points[-1] != p:
                points.append(p)
    minutes = to_minutes(seconds)
    return {
        "minutes": minutes,
        "rides": [],
        "walk_minutes": minutes if walk else 0,
        "fare": None,
        "fare_max": None,
        "distance": distance,
        "toll": toll,
        "lines": [make_line(points, walk)] if len(points) >= 2 else [],
    }


def find_walk_routes(start_lat, start_lng, end_lat, end_lng):
    """/route 에서 부름(도보): 경로 1개. 너무 멀거나 길을 못 찾으면 []"""
    body = kakao_get(WALK_URL, {"start_x": start_lng, "start_y": start_lat, "end_x": end_lng, "end_y": end_lat})
    route = body.get("route")
    if body.get("status") != "OK" or not route:      # TOO_FAR_AWAY, SAME_POINT 등 = 경로 없음
        return []
    props = route.get("properties", {})
    parts = [(s.get("path") or {}).get("points") or [] for leg in route.get("legs") or [] for s in leg.get("steps") or []]
    return [one_route(props.get("totalTime", 0), props.get("totalDistance"), parts, walk=True)]


def next_workday_8am(now):
    """자가용 출발 시각: 한국 시간으로 내일부터 첫 월~금요일 아침 8시 (언제 조회해도 출근 시간 기준. 공휴일은 거르지 않음)"""
    day = now.astimezone(KST) + timedelta(days=1)
    while day.weekday() >= 5:                        # 5 = 토, 6 = 일
        day += timedelta(days=1)
    return day.replace(hour=8, minute=0, second=0, microsecond=0)


def find_car_routes(start_lat, start_lng, end_lat, end_lng, departure):
    """/route 에서 부름(자가용): departure 에 출발하는 추천 경로 1개. 길을 못 찾으면 []. 주차 시간은 들어 있지 않음"""
    body = kakao_get(CAR_URL, {
        "origin": f"{start_lng},{start_lat}",        # 경도,위도
        "destination": f"{end_lng},{end_lat}",
        "departure_time": departure.strftime("%Y%m%d%H%M"),
    })
    routes = body.get("routes") or []
    if not routes or routes[0].get("result_code") != 0:   # 0 = 성공
        return []
    summary = routes[0].get("summary", {})
    parts = []
    for section in routes[0].get("sections") or []:
        for road in section.get("roads") or []:
            v = road.get("vertexes") or []           # [경도, 위도, 경도, 위도, …] 한 줄 → 두 개씩 묶음
            parts.append(list(zip(v[0::2], v[1::2])))
    return [one_route(summary.get("duration", 0), summary.get("distance"), parts, walk=False,
                      toll=(summary.get("fare") or {}).get("toll"))]
