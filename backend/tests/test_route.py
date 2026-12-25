# kakao_route.py 테스트: 카카오 대중교통 경로 요청 값, 경로 고르기(가장 빠른 것 + 추천 순서 3개), 탈것마다 걸리는 시간·요금, 오류 구별
# 카카오 요청(session.get)은 미리 정한 응답을 돌려주는 가짜로 바꿈. 가짜 경로 모양은 12-18 사용자 PC 실측 응답을 줄인 것

from datetime import datetime, timedelta, timezone

import pytest
import requests

import kakao_route as kr


class Resp:
    """가짜 카카오 응답"""
    def __init__(self, status=200, body=None, text="err"):
        self.status_code, self._body, self.text = status, body or {}, text

    def json(self):
        if isinstance(self._body, Exception):      # JSON 이 아닌 응답 흉내
            raise self._body
        return self._body


def step(kind, sec, name=None, points=None):
    """경로 구간 하나 (kind: BUS / SUBWAY / WALKING). points 는 카카오 순서 그대로 [[경도, 위도], …]"""
    p = {"type": kind, "time": sec, "distance": 100}
    if name:
        p["vehicles"] = [{"type": "x", "name": name}]
    return {"properties": p} if points is None else {"properties": p, "path": {"points": points}}


def route(total, steps=None, fare=None):
    """경로 하나. fare 를 안 주면 1550원"""
    return {"properties": {"type": "SUBWAY", "totalTime": total, "totalDistance": 1000, "transfers": 0,
                           "fare": {"value": 1550} if fare is None else fare},
            "steps": steps or [step("SUBWAY", total // 2, "1호선")]}


def ok(*routes):
    return Resp(body={"status": "OK", "properties": {"total": len(routes)}, "routes": list(routes)})


@pytest.fixture
def fake(monkeypatch):
    """요청을 받을 때마다 plan에서 하나씩 꺼내 돌려줌(예외면 발생). log에는 (url, headers, params)를 남김"""
    log, plan = [], []

    def get(url, headers=None, params=None, timeout=None):
        log.append((url, headers, params))
        r = plan.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(kr, "KAKAO_REST_API_KEY", "x")
    monkeypatch.setattr(kr.session, "get", get)
    return log, plan


# ---------- 카카오에 보내는 값 ----------

def test_request_params_x_is_longitude(fake):
    log, plan = fake
    plan += [ok(route(600))]
    kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)
    url, headers, params = log[0]
    assert url == "https://dapi.kakao.com/v2/routing/publictraffic"
    assert headers == {"Authorization": "KakaoAK x"}
    assert params == {"start_x": 126.9, "start_y": 37.5, "end_x": 126.97, "end_y": 37.56}   # x = 경도, y = 위도


# ---------- 경로 고르기 ----------

def times(routes):
    return [r["properties"]["totalTime"] for r in routes]


def test_pick_fastest_first_then_recommended():
    routes = [route(t) for t in (3265, 2411, 2467, 3000, 2500)]
    assert times(kr.pick_routes(routes)) == [2411, 3265, 2467, 3000]     # 가장 빠른 것 → 나머지는 카카오 추천 순서 앞 3개


def test_pick_fastest_outside_top3():
    routes = [route(t) for t in (3000, 3100, 3200, 3300, 1000)]
    assert times(kr.pick_routes(routes)) == [1000, 3000, 3100, 3200]


def test_pick_no_duplicate_when_fastest_is_first():
    routes = [route(t) for t in (1957, 2295, 3227, 2800, 2900)]
    assert times(kr.pick_routes(routes)) == [1957, 2295, 3227, 2800]


def test_pick_fewer_routes():
    assert times(kr.pick_routes([route(900), route(800)])) == [800, 900]
    assert kr.pick_routes([]) == []


def test_pick_tie_keeps_order():
    a, b = route(1000, fare={"value": 1}), route(1000, fare={"value": 2})
    assert kr.pick_routes([a, b]) == [a, b]                             # 시간이 같으면 추천 순서가 앞선 것이 먼저


# ---------- 탈것마다 걸리는 시간 · 요금 ----------

def rides(summary):
    """타는 구간을 짧게: [('버스 171', 6), …]"""
    return [(r["name"], r["minutes"]) for r in summary["rides"]]


GANGNAM = route(2411, [step("BUS", 346, "171"), step("WALKING", 262), step("SUBWAY", 1110, "3호선"),
                       step("WALKING", 128), step("SUBWAY", 309, "신분당선")], fare={"value": 2350})


def test_summarize_subway_bus_walk():
    # 경희궁자이 → 강남역 실측 2번 경로: 346 + 1110 + 309 = 1765초 → 29분. 하나씩 반올림하면 6 + 19 + 5 = 30분이 되어 전체(40분)와 어긋남
    assert kr.summarize(GANGNAM) == {"minutes": 40, "walk_minutes": 11, "fare": 2350, "fare_max": None, "distance": 1000, "toll": None, "lines": [],
                                     "rides": [{"name": "버스 171", "minutes": 6}, {"name": "3호선", "minutes": 18}, {"name": "신분당선", "minutes": 5}]}


def test_minutes_round_half_up():
    s = kr.summarize(route(150, [step("SUBWAY", 90, "1호선")]))     # 2.5분 → 3분, 1.5분 → 2분 (파이썬 round 는 2.5 → 2)
    assert (s["minutes"], rides(s), s["walk_minutes"]) == (3, [("1호선", 2)], 1)


def test_walk_minutes_never_negative():
    s = kr.summarize(route(100, [step("SUBWAY", 100, "1호선")]))
    assert (s["minutes"], rides(s), s["walk_minutes"]) == (2, [("1호선", 2)], 0)


def test_walk_only_route():
    s = kr.summarize(route(300, [step("WALKING", 300)], fare={}))
    assert (rides(s), s["walk_minutes"], s["fare"]) == ([], 5, None)


def test_ride_without_vehicle_name():
    s = kr.summarize(route(600, [step("BUS", 300), step("SUBWAY", 240)]))
    assert rides(s) == [("버스", 5), ("지하철", 4)]


def test_fare_value():
    assert kr.summarize(route(600, fare={"value": 1550}))["fare"] == 1550


def test_fare_min_max():
    s = kr.summarize(route(600, fare={"min": 1500, "max": 2500}))
    assert (s["fare"], s["fare_max"]) == (1500, 2500)


def test_fare_min_equals_max():
    s = kr.summarize(route(600, fare={"min": 1500, "max": 1500}))
    assert (s["fare"], s["fare_max"]) == (1500, None)


def test_fare_missing():
    s = kr.summarize({"properties": {"totalTime": 600}, "steps": []})
    assert (s["fare"], s["fare_max"]) == (None, None)


# ---------- 지도에 그릴 선 ----------

def test_lines_are_lat_lng_and_split_by_step():
    # 카카오는 [경도, 위도], 화면에는 [위도, 경도]. 걷는 구간(점선)과 타는 구간(실선)을 나눔
    r = route(600, [step("WALKING", 60, points=[[126.966, 37.569], [126.967, 37.57]]),
                    step("SUBWAY", 500, "3호선", points=[[126.967, 37.57], [126.98, 37.56], [127.028, 37.498]])])
    assert kr.summarize(r)["lines"] == [
        {"walk": True, "points": [[37.569, 126.966], [37.57, 126.967]]},
        {"walk": False, "points": [[37.57, 126.967], [37.56, 126.98], [37.498, 127.028]]},
    ]


def test_lines_rounded_to_5_digits():
    r = route(600, [step("BUS", 500, "470", points=[[126.9661234567, 37.5691234567], [126.97, 37.57]])])
    assert kr.summarize(r)["lines"][0]["points"][0] == [37.56912, 126.96612]      # 소수 5자리 = 약 1m


def test_lines_skip_steps_without_enough_points():
    # 좌표가 없거나 점이 하나뿐인 구간은 선을 그릴 수 없으므로 뺌. 시간 계산은 그대로
    r = route(600, [step("BUS", 100, "1"), step("BUS", 100, "2", points=[]), step("BUS", 100, "3", points=[[126.9, 37.5]]),
                    {"properties": {"type": "BUS", "time": 60}, "path": None}])
    s = kr.summarize(r)
    assert s["lines"] == [] and sum(minutes for _, minutes in rides(s)) == 6


def test_find_transit_routes_end_to_end(fake):
    _, plan = fake
    plan += [ok(route(3265, [step("BUS", 2284, "470")], fare={"value": 1500}), GANGNAM)]
    found = kr.find_transit_routes(37.569, 126.966, 37.498, 127.028)
    assert [r["minutes"] for r in found] == [40, 54]
    assert [rides(r)[0] for r in found] == [("버스 171", 6), ("버스 470", 38)]


# ---------- 도보 ----------

def walk_ok(total, *steps, distance=1800):
    """도보 응답. steps 는 구간마다 좌표 목록 [[경도, 위도], …]"""
    return Resp(body={"status": "OK", "route": {
        "properties": {"totalTime": total, "totalDistance": distance},
        "legs": [{"steps": [{"properties": {"time": 1}, "path": {"points": p}} for p in steps]}]}})


def test_walk_request_and_result(fake):
    log, plan = fake
    plan += [walk_ok(1590, [[126.966, 37.569], [126.967, 37.57]], [[126.967, 37.57], [126.977, 37.566]])]
    found = kr.find_walk_routes(37.569, 126.966, 37.566, 126.977)
    url, _, params = log[0]
    assert url == "https://dapi.kakao.com/v2/routing/walk"
    assert params == {"start_x": 126.966, "start_y": 37.569, "end_x": 126.977, "end_y": 37.566}
    assert found == [{"minutes": 27, "rides": [], "walk_minutes": 27, "fare": None, "fare_max": None,
                      "distance": 1800, "toll": None,          # 1590초 = 26.5분 → 27분. 구간이 만나는 점은 한 번만
                      "lines": [{"walk": True, "points": [[37.569, 126.966], [37.57, 126.967], [37.566, 126.977]]}]}]


def test_walk_without_points_keeps_time(fake):
    _, plan = fake
    plan += [walk_ok(600)]
    found = kr.find_walk_routes(37.5, 126.9, 37.56, 126.97)
    assert found[0]["minutes"] == 10 and found[0]["lines"] == []


@pytest.mark.parametrize("status", ["TOO_FAR_AWAY", "SAME_POINT", "START_LINK_NOT_FOUND", "END_LINK_NOT_FOUND",
                                    "TOO_MANY_SEARCH_LINK", "ROUTE_RESULT_NOT_FOUND"])
def test_walk_not_found_returns_empty(fake, status):
    _, plan = fake
    plan += [Resp(body={"status": status})]
    assert kr.find_walk_routes(37.5, 126.9, 37.56, 126.97) == []


# ---------- 자가용 (다음 평일 아침 8시 출발) ----------

KST = timezone(timedelta(hours=9))


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 12, 21, 22, 0, tzinfo=KST), "2026-12-22"),             # 월 → 화
    (datetime(2026, 12, 22, 7, 0, tzinfo=KST), "2026-12-23"),              # 화 아침 7시여도 내일(수)
    (datetime(2026, 12, 18, 9, 0, tzinfo=KST), "2026-12-21"),              # 금 → 월
    (datetime(2026, 12, 19, 9, 0, tzinfo=KST), "2026-12-21"),              # 토 → 월
    (datetime(2026, 12, 20, 9, 0, tzinfo=KST), "2026-12-21"),              # 일 → 월
    (datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc), "2026-12-22"),    # 배포 서버(UTC)는 일요일이지만 한국은 월요일 새벽 1시 → 화
    (datetime(2026, 12, 31, 9, 0, tzinfo=KST), "2027-01-01"),              # 해가 바뀜 (공휴일은 거르지 않음)
])
def test_next_workday_8am(now, expected):
    d = kr.next_workday_8am(now)
    assert d.strftime("%Y-%m-%d %H:%M:%S") == f"{expected} 08:00:00" and d.utcoffset() == timedelta(hours=9)


DEPARTURE = datetime(2026, 12, 22, 8, 0, tzinfo=KST)


def car_ok(*sections, seconds=1830, distance=12345, toll=0):
    """자가용 응답. sections 는 구간마다 도로 목록, 도로 하나는 [경도, 위도, 경도, 위도, …] 한 줄"""
    return Resp(body={"routes": [{
        "result_code": 0, "result_msg": "길찾기 성공",
        "summary": {"duration": seconds, "distance": distance, "fare": {"taxi": 9000, "toll": toll}},
        "sections": [{"roads": [{"vertexes": v} for v in roads]} for roads in sections]}]})


def test_car_request_and_result(fake):
    log, plan = fake
    plan += [car_ok([[126.966, 37.569, 126.967, 37.57], [126.967, 37.57, 126.98, 37.56]], [[126.98, 37.56, 127.028, 37.498]], toll=1500)]
    found = kr.find_car_routes(37.569, 126.966, 37.498, 127.028, DEPARTURE)
    url, headers, params = log[0]
    assert url == "https://apis-navi.kakaomobility.com/v1/future/directions"
    assert headers == {"Authorization": "KakaoAK x"}
    assert params == {"origin": "126.966,37.569", "destination": "127.028,37.498", "departure_time": "202612220800"}   # 경도,위도 순서
    assert found == [{"minutes": 31, "rides": [], "walk_minutes": 0, "fare": None, "fare_max": None,
                      "distance": 12345, "toll": 1500,         # 택시 요금은 쓰지 않음
                      "lines": [{"walk": False, "points": [[37.569, 126.966], [37.57, 126.967], [37.56, 126.98], [37.498, 127.028]]}]}]


@pytest.mark.parametrize("body", [{"routes": [{"result_code": 104, "result_msg": "가까움"}]}, {"routes": []}, {}])
def test_car_not_found_returns_empty(fake, body):
    _, plan = fake
    plan += [Resp(body=body)]
    assert kr.find_car_routes(37.5, 126.9, 37.56, 126.97, DEPARTURE) == []


def test_car_error_message_has_no_coordinates(fake):
    # 자가용은 좌표가 요청 주소에 들어가므로 연결 오류 메시지에도 주소가 섞이지 않는지 확인
    _, plan = fake
    plan += [requests.ConnectionError("/v1/future/directions?origin=126.9123,37.5123")] * 2
    with pytest.raises(kr.KakaoRequestError) as e:
        kr.find_car_routes(37.5123, 126.9123, 37.56, 126.97, DEPARTURE)
    assert "126.9123" not in str(e.value) and "37.5123" not in str(e.value)


# ---------- 오류 구별 ----------

@pytest.mark.parametrize("status", ["NO_RESULTS", "EQUAL_POINTS", "STARTNODES_NULL", "ENDNODES_NULL"])
def test_not_ok_status_returns_empty(fake, status):
    _, plan = fake
    plan += [Resp(body={"status": status})]
    assert kr.fetch_transit_routes(37.5, 126.9, 37.5, 126.9) == []


def test_ok_without_routes_returns_empty(fake):
    _, plan = fake
    plan += [Resp(body={"status": "OK"})]
    assert kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97) == []


def test_invalid_request_raises(fake):
    _, plan = fake
    plan += [Resp(body={"status": "INVALID_REQUEST"})]
    with pytest.raises(kr.KakaoRequestError):
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)


def test_429_raises_quota(fake):
    _, plan = fake
    plan += [Resp(429)]
    with pytest.raises(kr.KakaoQuotaError):
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)
    assert issubclass(kr.KakaoQuotaError, kr.KakaoRequestError)        # api 에서 429 를 먼저 구별, 나머지는 502


def test_400_code_minus_10_is_quota(fake):
    # 카카오는 한도를 넘으면 429 말고 400 + 코드 -10 으로 알려 주기도 함
    _, plan = fake
    plan += [Resp(400, body={"code": -10, "msg": "API limit has been exceeded."})]
    with pytest.raises(kr.KakaoQuotaError):
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)


@pytest.mark.parametrize("body", [{"code": -2}, ValueError("JSON 아님")])
def test_other_400_is_not_quota(fake, body):
    _, plan = fake
    plan += [Resp(400, body=body)]
    with pytest.raises(kr.KakaoRequestError) as e:
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)
    assert not isinstance(e.value, kr.KakaoQuotaError)


def test_500_raises(fake):
    _, plan = fake
    plan += [Resp(500)]
    with pytest.raises(kr.KakaoRequestError) as e:
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)
    assert not isinstance(e.value, kr.KakaoQuotaError)


def test_timeout_retried_once(fake):
    log, plan = fake
    plan += [requests.ConnectTimeout(), ok(route(600))]
    assert len(kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)) == 1
    assert len(log) == 2


def test_timeout_twice_raises(fake):
    _, plan = fake
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    with pytest.raises(kr.KakaoRequestError):
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)


def test_waits_5_seconds_at_most(monkeypatch):
    # 카카오가 멈추면 한 번에 5초까지만 기다림 (한 번 더 시도하므로 많아야 10초)
    waited = []

    def get(*args, timeout=None, **kwargs):
        waited.append(timeout)
        raise requests.Timeout()

    monkeypatch.setattr(kr, "KAKAO_REST_API_KEY", "x")
    monkeypatch.setattr(kr.session, "get", get)
    with pytest.raises(kr.KakaoRequestError):
        kr.find_walk_routes(37.5, 126.9, 37.56, 126.97)
    assert waited == [5, 5]


def test_broken_answer_raises(fake):
    # 카카오가 200 인데 JSON 이 아닌 것(점검 안내 화면 등)을 주면 '카카오 문제'로 알림
    _, plan = fake
    plan += [Resp(body=ValueError("JSON 아님"))]
    with pytest.raises(kr.KakaoRequestError):
        kr.find_walk_routes(37.5, 126.9, 37.56, 126.97)


def test_no_key_raises(fake, monkeypatch):
    log, _ = fake
    monkeypatch.setattr(kr, "KAKAO_REST_API_KEY", None)
    with pytest.raises(kr.KakaoRequestError):
        kr.fetch_transit_routes(37.5, 126.9, 37.56, 126.97)
    assert log == []                                                    # 키가 없으면 카카오에 묻지 않음


def test_error_message_has_no_coordinates(fake):
    # 오류 메시지는 서버 로그(print)에 찍힘 → 카카오 응답 본문(좌표가 들어 있을 수 있음)을 넣지 않음
    _, plan = fake
    plan += [Resp(500, text='{"start_x": 126.9123, "start_y": 37.5123}')]
    with pytest.raises(kr.KakaoRequestError) as e:
        kr.fetch_transit_routes(37.5123, 126.9123, 37.56, 126.97)
    assert "126.9123" not in str(e.value) and "37.5123" not in str(e.value)
