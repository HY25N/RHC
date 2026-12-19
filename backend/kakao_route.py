import requests

from kakao_geocoder import KAKAO_REST_API_KEY, KakaoRequestError

# 카카오 대중교통 경로 조회 (v1.3.0)
# - 화면이 POST /route 로 건물·직장 좌표를 보내면, 여기서 카카오를 한 번 불러 경로를 골라 돌려줌
# - 카카오 정책: 결과(시간·요금·좌표)는 저장·캐시하지 않고 실시간으로만 씀
# - 서버 로그에 좌표가 남지 않게, 오류 메시지에 카카오 응답 본문을 넣지 않음

ROUTE_URL = "https://dapi.kakao.com/v2/routing/publictraffic"
EXTRA_ROUTES = 3           # 가장 빠른 경로 말고 더 보여 줄 경로 수 (카카오 추천 순서)


class KakaoQuotaError(KakaoRequestError):
    """카카오 하루 무료 한도(대중교통 경로 1,000건)를 다 씀 (429) → 화면은 직선 추정으로 대신"""


def fetch_transit_routes(start_lat, start_lng, end_lat, end_lng):
    """
    카카오 대중교통 경로 원본 목록 (카카오 추천 순서, 보통 15개). 경로가 없으면 []
    키 없음·연결 실패(한 번 더 시도 후)·오류 응답·잘못된 요청이면 KakaoRequestError, 한도 초과면 KakaoQuotaError
    """
    if not KAKAO_REST_API_KEY:
        raise KakaoRequestError("KAKAO_REST_API_KEY가 설정되지 않았습니다.")

    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    params = {"start_x": start_lng, "start_y": start_lat, "end_x": end_lng, "end_y": end_lat}   # x = 경도, y = 위도

    for attempt in (1, 2):   # 연결이 끊기는 경우 한 번 더
        try:
            response = requests.get(ROUTE_URL, headers=headers, params=params, timeout=10)
        except requests.RequestException as e:
            if attempt == 2:
                raise KakaoRequestError(f"연결 실패: {type(e).__name__}") from e
            continue
        if response.status_code == 429:
            raise KakaoQuotaError("Status Code 429")
        if response.status_code != 200:
            raise KakaoRequestError(f"Status Code {response.status_code}")   # 응답 본문은 넣지 않음 (좌표가 있을 수 있음)
        body = response.json()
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


def summarize(route):
    """
    경로 하나 → 화면에 보낼 값
    minutes = 전체 시간(카카오 totalTime: 승차 + 도보, 대기시간 제외), ride_minutes = 걷기를 뺀 구간 시간 합, walk_minutes = 나머지
    fare = 요금 value, 없으면 min(최소 요금), 둘 다 없으면 None. fare_max = max 가 있고 fare 와 다를 때만
    """
    props = route.get("properties", {})
    rides = [s.get("properties", {}) for s in route.get("steps") or []]
    rides = [p for p in rides if p.get("type") != "WALKING"]

    minutes = to_minutes(props.get("totalTime", 0))
    ride_minutes = to_minutes(sum(p.get("time", 0) for p in rides))

    fare_info = props.get("fare") or {}
    fare = fare_info.get("value", fare_info.get("min"))
    fare_max = fare_info.get("max")
    if fare_max == fare:
        fare_max = None

    return {
        "minutes": minutes,
        "ride_minutes": ride_minutes,
        "walk_minutes": max(0, minutes - ride_minutes),
        "summary": " → ".join(ride_name(p) for p in rides) or "걷기",
        "fare": fare,
        "fare_max": fare_max,
    }


def find_transit_routes(start_lat, start_lng, end_lat, end_lng):
    """/route 에서 부름: 카카오 한 번 → 가장 빠른 경로 + 추천 3개를 요약해서 돌려줌 (저장하지 않음)"""
    routes = fetch_transit_routes(start_lat, start_lng, end_lat, end_lng)
    return [summarize(r) for r in pick_routes(routes)]
