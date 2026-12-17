# kakao_geocoder.py 시험: 시간 초과 재시도, 오류와 '주소 없음' 구별, 같은 동만 인정, 연속 실패 시 멈춤, 직장 찾기(주소 → 장소 후보)
# 카카오 요청(requests.get)은 미리 정한 응답을 순서대로 돌려주는 가짜로 바꿈

import pytest
import requests

import database
import kakao_geocoder as kg
from helpers import deal, q


class Resp:
    """가짜 카카오 응답"""
    def __init__(self, status=200, docs=None):
        self.status_code, self._docs, self.text = status, docs or [], "err"

    def json(self):
        return {"documents": self._docs}


@pytest.fixture
def fake(monkeypatch):
    """요청을 받을 때마다 plan에서 하나씩 꺼내 돌려줌(예외면 발생). log에는 (주소 종류, 검색어)를 남김"""
    log, plan = [], []

    def get(url, headers=None, params=None, timeout=None):
        log.append((url.rsplit("/", 1)[-1], params["query"]))
        r = plan.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(kg, "KAKAO_REST_API_KEY", "x")
    monkeypatch.setattr(kg.requests, "get", get)
    return log, plan


def test_timeout_retried_once_then_ok(fake):
    log, plan = fake
    plan += [requests.ConnectTimeout(), Resp(docs=[{"y": "37.6", "x": "126.9"}])]
    assert kg.search_address("서울특별시 은평구 역촌동2-100") == (37.6, 126.9)
    assert len(log) == 2


def test_timeout_twice_raises(fake):
    _, plan = fake
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("a")


def test_status_error_raises(fake):
    _, plan = fake
    plan += [Resp(429)]
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("a")


def test_not_found_returns_none(fake):
    _, plan = fake
    plan += [Resp(docs=[])]
    assert kg.search_address("a") == (None, None)


def test_keyword_requires_same_dong(fake):
    _, plan = fake
    other = {"place_name": "라움", "address_name": "서울 은평구 신사동 4-7",
             "category_name": "부동산 > 주거시설 > 아파트", "y": "37.5985", "x": "126.9121"}
    plan += [Resp(docs=[other])]
    assert kg.get_coordinates_by_keyword("은평구", "역촌동", "라움") == (None, None)
    same = dict(other, address_name="서울 은평구 역촌동 2-100", y="37.6085", x="126.9194")
    plan += [Resp(docs=[other, same])]
    assert kg.get_coordinates_by_keyword("은평구", "역촌동", "라움") == (37.6085, 126.9194)
    # '양평동1가'처럼 숫자가 붙은 동을 '양평동'과 헷갈리지 않음
    p = dict(other, address_name="서울 영등포구 양평동1가 273")
    plan += [Resp(docs=[p])]
    assert kg.get_coordinates_by_keyword("영등포구", "양평동", "x") == (None, None)
    plan += [Resp(docs=[p])]
    assert kg.get_coordinates_by_keyword("영등포구", "양평동1가", "x") != (None, None)


# ---------- 건물 위치 실시간 (find_building_location): 주소 → 없으면 키워드 ----------

RAUM = ("11380", "역촌동", "2-100", "라움")      # 은평구 역촌동 2-100 라움


def test_location_by_address(fake):
    log, plan = fake
    plan += [Resp(docs=[{"y": "37.6", "x": "126.9"}])]
    assert kg.find_building_location(*RAUM) == (37.6, 126.9)
    assert log == [("address.json", "서울특별시 은평구 역촌동2-100")]     # 주소로 찾으면 키워드는 안 부름


def test_location_keyword_fallback(fake):
    log, plan = fake
    plan += [Resp(docs=[]), Resp(docs=[{"place_name": "라움", "address_name": "서울 은평구 역촌동 2-100",
                                        "category_name": "아파트", "y": "37.61", "x": "126.92"}])]
    assert kg.find_building_location(*RAUM) == (37.61, 126.92)
    assert log[1] == ("keyword.json", "은평구 라움")


def test_location_not_found(fake):
    _, plan = fake
    plan += [Resp(docs=[]), Resp(docs=[])]
    assert kg.find_building_location(*RAUM) is None


def test_location_unknown_gu(fake):
    log, _ = fake
    assert kg.find_building_location("99999", "역촌동", "2-100", "라움") is None
    assert log == []                                      # 주소를 만들 수 없으면 카카오를 부르지 않음


def test_location_keyword_error_raises(fake):
    _, plan = fake
    plan += [Resp(docs=[]), Resp(500)]
    with pytest.raises(kg.KakaoRequestError):             # 키워드 검색 오류도 '못 찾음'이 아니라 오류
        kg.find_building_location(*RAUM)


def make_db(tmp_path):
    db = tmp_path / "g.db"
    database.init_db(db)
    database.save_deals([deal(region_code="11380", dong="역촌동", jibun="2-100", building_name="라움")], db)
    return db


def test_update_timeout_skips_keyword_and_keeps_null(fake, tmp_path):
    log, plan = fake
    db = make_db(tmp_path)
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    assert kg.update_db_coordinates(db) == (0, 1)
    assert [u for u, _ in log] == ["address.json", "address.json"]     # 키워드 검색으로 넘어가지 않음
    assert q(db, "SELECT latitude FROM real_estate_deals") == [(None,)]
    # 다음 실행 때 다시 찾음
    plan += [Resp(docs=[{"y": "37.6085313239435", "x": "126.919390635756"}])]
    assert kg.update_db_coordinates(db) == (1, 0)
    assert q(db, "SELECT latitude, longitude FROM real_estate_deals") == [(37.6085313239435, 126.919390635756)]


def test_update_not_found_uses_keyword_with_dong(fake, tmp_path):
    log, plan = fake
    db = make_db(tmp_path)
    plan += [Resp(docs=[]), Resp(docs=[{"place_name": "라움", "address_name": "서울 은평구 역촌동 2-100",
                                        "category_name": "아파트", "y": "37.6", "x": "126.9"}])]
    assert kg.update_db_coordinates(db) == (1, 0)
    assert log[1] == ("keyword.json", "은평구 라움")


def test_twenty_errors_in_a_row_stop(fake, tmp_path):
    _, plan = fake
    db = tmp_path / "g.db"
    database.init_db(db)
    database.save_deals([deal(building_name=f"b{i}", jibun=str(i)) for i in range(25)], db)
    plan += [requests.ConnectTimeout()] * 100
    assert kg.update_db_coordinates(db) == (0, 20)


def test_default_path_is_db_path(monkeypatch, tmp_path):
    db = tmp_path / "g.db"
    database.init_db(db)
    monkeypatch.setattr(kg.update_db_coordinates, "__defaults__", (db, None))   # 기본 경로만 시험 DB로
    assert kg.update_db_coordinates() == (0, 0)             # 좌표 없는 건물 0개 → 카카오 호출 없음


# ---------- 직장 찾기 (find_workplace): 주소 → 아니면 장소 이름 후보 ----------

def place(name, road="서울 강남구 강남대로 396", jibun="서울 강남구 역삼동 858", group="지하철역",
          cat="교통,수송 > 지하철,전철 > 수도권2호선", code="SW8"):
    """가짜 카카오 장소 하나"""
    return {"place_name": name, "road_address_name": road, "address_name": jibun, "category_group_code": code,
            "category_group_name": group, "category_name": cat, "y": "37.498", "x": "127.028"}


def test_workplace_exact_address_only(fake):
    log, plan = fake
    plan += [Resp(docs=[{"address_type": "ROAD_ADDR", "address_name": "서울 중구 세종대로 110", "y": "37.5664", "x": "126.9779"}])]
    assert kg.find_workplace("세종대로 110") == [
        {"name": "서울 중구 세종대로 110", "address": "서울 중구 세종대로 110", "category": "주소",
         "latitude": 37.5664, "longitude": 126.9779, "approx": False}]
    assert len(log) == 1                                    # 정확한 주소면 장소 검색은 하지 않음


def test_workplace_region_then_places(fake):
    log, plan = fake
    plan += [Resp(docs=[{"address_type": "REGION", "address_name": "서울 용산구", "y": "37.53", "x": "126.98"}]),
             Resp(docs=[place("용산역"), place("용산전자상가"), place("용산공원")])]
    r = kg.find_workplace("용산")
    assert [x["name"] for x in r] == ["서울 용산구", "용산역", "용산전자상가", "용산공원"]
    assert r[0]["approx"] is True and r[0]["category"] == "지역(대략)"
    assert all(x["approx"] is False for x in r[1:])
    assert log == [("address.json", "용산"), ("keyword.json", "용산")]


def test_workplace_places_in_capital_area_max_five(fake, monkeypatch):
    # 장소 검색은 수도권 사각형 안에서 15개를 받아 거른 뒤 5개만
    _, plan = fake
    plan += [Resp(), Resp(docs=[place(f"강남역 {i}") for i in range(8)])]
    asked = []
    get = kg.requests.get
    def spy(url, headers=None, params=None, timeout=None):
        if url.endswith("keyword.json"): asked.append((params.get("size"), params.get("rect")))
        return get(url, headers=headers, params=params, timeout=timeout)
    monkeypatch.setattr(kg.requests, "get", spy)
    r = kg.find_workplace("강남역")
    assert len(r) == 5 and r[0]["address"] == "서울 강남구 강남대로 396" and r[0]["category"] == "지하철역"
    assert asked == [(15, "124.5,36.8,127.9,38.3")]


def test_workplace_outside_capital_area_dropped(fake):
    # 충남 판교면(지명)·충남 판교역은 버리고, 경기 판교역만 남김
    _, plan = fake
    plan += [Resp(docs=[{"address_type": "REGION", "address_name": "충남 서천군 판교면", "y": "36.1", "x": "126.7"}]),
             Resp(docs=[place("판교역(충남)", road="충남 서천군 판교면 저산길 8", jibun="충남 서천군 판교면 저산리 1"),
                        place("판교역 신분당선", road="경기 성남시 분당구 판교역로 지하 160", jibun="경기 성남시 분당구 백현동 534")])]
    assert [x["name"] for x in kg.find_workplace("판교")] == ["판교역 신분당선"]


def test_workplace_skips_tourism_and_parking(fake):
    _, plan = fake
    plan += [Resp(), Resp(docs=[place("N서울타워", group="관광명소", code="AT4"), place("환승 공영주차장", group="주차장", code="PK6"),
                                place("용산전자상가", group="", code="", cat="쇼핑 > 전자제품"), place("용산역")])]
    assert [x["name"] for x in kg.find_workplace("용산")] == ["용산역", "용산전자상가"]


def test_workplace_station_first(fake):
    _, plan = fake
    plan += [Resp(), Resp(docs=[place("강남역 CGV", group="문화시설", code="CT1"), place("강남역 2호선"), place("강남역 신분당선")])]
    assert [x["name"] for x in kg.find_workplace("강남역")] == ["강남역 2호선", "강남역 신분당선", "강남역 CGV"]


def test_workplace_nothing_found(fake):
    _, plan = fake
    plan += [Resp(), Resp()]
    assert kg.find_workplace("아무것도없는곳") == []


def test_workplace_kakao_error_raises(fake, monkeypatch):
    _, plan = fake
    plan += [Resp(500)]
    with pytest.raises(kg.KakaoRequestError):
        kg.find_workplace("강남역")
    plan += [Resp(), Resp(429)]                              # 장소 검색에서 오류가 나도 마찬가지
    with pytest.raises(kg.KakaoRequestError):
        kg.find_workplace("강남역")
    monkeypatch.setattr(kg, "KAKAO_REST_API_KEY", None)
    with pytest.raises(kg.KakaoRequestError):
        kg.find_workplace("강남역")


def test_workplace_place_fallbacks(fake):
    # 도로명 주소·분류 그룹이 빈 장소 → 지번 주소, 분류 이름의 마지막 칸
    _, plan = fake
    plan += [Resp(), Resp(docs=[place("일공이디자인", road="", group="", cat="서비스,산업 > 디자인")])]
    r = kg.find_workplace("일공이")
    assert r[0]["address"] == "서울 강남구 역삼동 858"
    assert r[0]["category"] == "디자인"
