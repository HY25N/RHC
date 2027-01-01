# kakao_geocoder.py 시험: 시간 초과 재시도, 오류와 '주소 없음' 구별, 긴 시·도 이름 줄이기, 같은 동·맞는 이름만 인정, 건물 위치(주소 → 키워드), 직장 찾기(주소 → 장소 후보), 집 주소 찾기
# 카카오 요청(session.get)은 미리 정한 응답을 순서대로 돌려주는 가짜로 바꿈

import json

import pytest
import requests

import kakao_geocoder as kg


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
    monkeypatch.setattr(kg.session, "get", get)
    return log, plan


def test_timeout_retried_once_then_ok(fake):
    log, plan = fake
    plan += [requests.ConnectTimeout(), Resp(docs=[addr("서울 은평구 역촌동 2-100")])]
    assert kg.search_address("서울 은평구 역촌동2-100") == (37.54, 126.84)
    assert len(log) == 2


def test_timeout_twice_raises(fake):
    _, plan = fake
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("a")


def test_waits_5_seconds_at_most(monkeypatch):
    # 카카오가 멈추면 한 번에 5초까지만 기다림 (한 번 더 시도하므로 많아야 10초)
    waited = []

    def get(*args, timeout=None, **kwargs):
        waited.append(timeout)
        raise requests.Timeout()

    monkeypatch.setattr(kg, "KAKAO_REST_API_KEY", "x")
    monkeypatch.setattr(kg.session, "get", get)
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("화곡동 1")
    assert waited == [5, 5]


def test_broken_answer_raises(fake, monkeypatch):
    # 카카오가 200 인데 JSON 이 아닌 것(점검 안내 화면 등)을 주면 '카카오 문제'로 알림
    _, plan = fake
    broken = Resp()
    monkeypatch.setattr(broken, "json", lambda: json.loads("<html>"))
    plan += [broken]
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("화곡동 1")


def test_status_error_raises(fake):
    _, plan = fake
    plan += [Resp(429)]
    with pytest.raises(kg.KakaoRequestError) as e:
        kg.search_address("a")
    assert str(e.value) == "한도 초과 (Status Code 429)"      # 오류 글은 서버 기록에 찍히므로 카카오 응답 본문(err)을 넣지 않음


def test_not_found_returns_none(fake):
    _, plan = fake
    plan += [Resp(docs=[])]
    assert kg.search_address("a") == (None, None)


def test_whole_dong_is_not_a_building(fake):
    # 번지가 빈칸인 새 아파트는 카카오가 동네 한가운데를 줌 → 건물 위치로 쓰지 않음
    _, plan = fake
    plan += [Resp(docs=[addr("경기 과천시 갈현동", "REGION")])]
    assert kg.search_address("경기 과천시 갈현동") == (None, None)


@pytest.mark.parametrize("address, short", [
    ("전북특별자치도 전주시 덕진구 우아동3가 235-10", "전북 전주시 덕진구 우아동3가 235-10"),
    ("세종특별자치시 어진동 556", "세종 어진동 556"), ("전남광주통합특별시 서구 내방로 111", "전남광주 서구 내방로 111"),
    ("강원특별자치도", "강원"), ("대전충남통합특별시 서구", "대전충남 서구"),          # 앞으로 합쳐질 곳이 또 생겨도 됨
    ("서울 중구 세종대로 110", "서울 중구 세종대로 110"), ("경기 수원시 특별자치시로 1", "경기 수원시 특별자치시로 1"), ("", ""),
])
def test_short_sido(address, short):
    assert kg.short_sido(address) == short


def test_long_sido_name_is_shortened_on_arrival(fake):
    # 카카오는 다섯 곳의 시·도 이름을 길게 줌 → 받은 자리에서 줄여서, 화면에 나가는 이름과 주소가 모두 짧음
    _, plan = fake
    plan += [Resp(docs=[addr("전북특별자치도 전주시 완산구 노송광장로 10", "ROAD_ADDR")])] * 2
    assert kg.find_home("노송광장로 10")[0]["address"] == "전북 전주시 완산구 노송광장로 10"
    assert kg.find_workplace("노송광장로 10")[0]["name"] == "전북 전주시 완산구 노송광장로 10"
    plan += [Resp(docs=[addr("세종특별자치시", "REGION")]),
             Resp(docs=[place("세종특별자치시청", road="세종특별자치시 한누리대로 2130", jibun="세종특별자치시 보람동 718")])]
    assert [(x["name"], x["address"]) for x in kg.find_workplace("세종")] == [("세종", "세종"), ("세종특별자치시청", "세종 한누리대로 2130")]


def test_keyword_requires_same_dong(fake):
    _, plan = fake
    other = {"place_name": "라움", "address_name": "서울 은평구 신사동 4-7",
             "category_name": "부동산 > 주거시설 > 아파트", "y": "37.5985", "x": "126.9121"}
    plan += [Resp(docs=[other])]
    assert kg.get_coordinates_by_keyword("서울 은평구", "역촌동", "라움") == (None, None)
    same = dict(other, address_name="서울 은평구 역촌동 2-100", y="37.6085", x="126.9194")
    plan += [Resp(docs=[other, same])]
    assert kg.get_coordinates_by_keyword("서울 은평구", "역촌동", "라움") == (37.6085, 126.9194)
    # '양평동1가'처럼 숫자가 붙은 동을 '양평동'과 헷갈리지 않음
    p = dict(other, address_name="서울 영등포구 양평동1가 273")
    plan += [Resp(docs=[p])]
    assert kg.get_coordinates_by_keyword("서울 영등포구", "양평동", "라움") == (None, None)
    plan += [Resp(docs=[p])]
    assert kg.get_coordinates_by_keyword("서울 영등포구", "양평동1가", "라움") != (None, None)


def spot(name, lat, category="부동산 > 주거시설 > 아파트"):
    """카카오 장소 하나 (서울 은평구 역촌동 안)"""
    return {"place_name": name, "address_name": "서울 은평구 역촌동 2-100", "category_name": category, "y": str(lat), "x": "126.9"}


SHOP = "가정,생활 > 편의점"


@pytest.mark.parametrize("name, places, lat", [
    ("가나자이", [spot("다라자이", 37.1)], None),                                      # 같은 동의 다른 건물
    ("가나자이", [spot("다라자이", 37.1), spot("가나자이", 37.2)], 37.2),               # 다른 건물이 먼저 나와도 이름이 맞는 곳
    ("가나 자이", [spot("가나자 이", 37.1)], 37.1),                                    # 띄어쓰기만 다름
    ("가나S-클래스", [spot("가나S클래스", 37.1)], 37.1),                                # 기호만 다름
    ("가나 SK Leaders` VIEW", [spot("가나SK LEADERS' VIEW", 37.1)], 37.1),             # 기호와 영어 대소문자만 다름
    ("--", [spot("가나자이", 37.1)], None),                                           # 기호뿐인 이름은 빈 이름과 같음
    ("가나자이", [spot("가나자이아파트", 37.1)], 37.1),                                # 카카오 이름이 더 긺
    ("가나자이아파트", [spot("가나자이", 37.1)], 37.1),                                # 카카오 이름이 더 짧음
    ("가나자이", [spot("가나자이2차", 37.1), spot("가나자이", 37.2, SHOP)], 37.2),      # 똑같은 이름이 포함하는 이름보다 먼저 (아파트가 아니어도)
    ("가나자이", [spot("가나자이", 37.1, SHOP), spot("가나자이", 37.2)], 37.2),         # 둘 다 똑같으면 아파트 먼저
    ("가나자이", [spot("편의점 가나자이점", 37.1, SHOP), spot("가나자이아파트", 37.2)], 37.2),   # 둘 다 포함하면 아파트 먼저
    ("", [spot("가나자이", 37.1)], None),                                             # 빈 이름은 맞는 것으로 보지 않음
    (" ", [spot("", 37.1)], None),
    ("가나자이", [spot("", 37.1)], None),
])
def test_keyword_requires_same_name(fake, name, places, lat):
    _, plan = fake
    plan.append(Resp(docs=places))
    assert kg.get_coordinates_by_keyword("서울 은평구", "역촌동", name) == ((lat, 126.9) if lat else (None, None))


# ---------- 건물 위치 실시간 (find_building_location): 주소 → 없으면 키워드 ----------

RAUM = ("11380", "역촌동", "2-100", "라움")      # 은평구 역촌동 2-100 라움


def test_location_by_address(fake):
    log, plan = fake
    plan += [Resp(docs=[addr("서울 은평구 역촌동 2-100")])]
    assert kg.find_building_location(*RAUM) == (37.54, 126.84)
    assert log == [("address.json", "서울 은평구 역촌동2-100")]     # 주소로 찾으면 키워드는 안 부름


def test_location_keyword_fallback(fake):
    log, plan = fake
    plan += [Resp(docs=[]), Resp(docs=[{"place_name": "라움", "address_name": "서울 은평구 역촌동 2-100",
                                        "category_name": "아파트", "y": "37.61", "x": "126.92"}])]
    assert kg.find_building_location(*RAUM) == (37.61, 126.92)
    assert log[1] == ("keyword.json", "서울 은평구 라움")


def test_location_outside_seoul(fake):
    # 읍·면·리 주소와, 번지가 빈칸이라 이름으로 찾는 새 아파트
    log, plan = fake
    plan += [Resp(docs=[addr("경기 화성시 만세구 향남읍 행정리 480")])]
    assert kg.find_building_location("41591", "향남읍 행정리", "480", "가나아파트") == (37.54, 126.84)
    plan += [Resp(docs=[addr("경기 과천시 갈현동", "REGION")]),
             Resp(docs=[{"place_name": "과천자이엘라에디션오피스텔", "address_name": "경기 과천시 갈현동 1",
                         "category_name": "오피스텔", "y": "37.41", "x": "126.98"}])]
    assert kg.find_building_location("41290", "갈현동", "", "과천자이엘라 에디션") == (37.41, 126.98)
    assert log == [("address.json", "경기 화성시 만세구 향남읍 행정리480"), ("address.json", "경기 과천시 갈현동"),
                   ("keyword.json", "경기 과천시 과천자이엘라 에디션")]


@pytest.mark.parametrize("code, dong, asked, found", [
    ("52113", "우아동3가", "전북 전주시 덕진구", "전북특별자치도 전주시 덕진구 우아동3가 235-10"),
    ("36110", "어진동", "세종", "세종특별자치시 어진동 556"),                      # 세종은 시·군·구가 없음
])
def test_location_by_name_when_kakao_answers_long_sido(fake, code, dong, asked, found):
    # 번지가 없는 건물을 이름으로 찾을 때: 카카오가 긴 이름으로 답해도 같은 동으로 알아봄
    log, plan = fake
    plan += [Resp(), Resp(docs=[place("가나아파트", jibun=found)])]
    assert kg.find_building_location(code, dong, "", "가나아파트") == (37.498, 127.028)
    assert log == [("address.json", f"{asked} {dong}"), ("keyword.json", f"{asked} 가나아파트")]


def test_location_leaves_nothing_in_log(fake, capsys):
    # 카카오가 준 장소 이름·주소는 서버 기록에도 남기지 않음 (카카오 정책: 저장 금지). 고른 집의 주소도 마찬가지
    _, plan = fake
    plan += [Resp(docs=[]), Resp(docs=[{"place_name": "라움아파트", "address_name": "서울 은평구 역촌동 2-100",
                                        "category_name": "아파트", "y": "37.61", "x": "126.92"}])]
    assert kg.find_building_location(*RAUM) == (37.61, 126.92)
    assert "".join(capsys.readouterr()) == ""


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


# ---------- 직장 찾기 (find_workplace): 주소 → 아니면 장소 이름 후보 ----------

def place(name, road="서울 강남구 강남대로 396", jibun="서울 강남구 역삼동 858", group="지하철역",
          cat="교통,수송 > 지하철,전철 > 수도권2호선", code="SW8"):
    """가짜 카카오 장소 하나 (이름이 같으면 같은 장소)"""
    return {"id": name, "place_name": name, "road_address_name": road, "address_name": jibun, "category_group_code": code,
            "category_group_name": group, "category_name": cat, "y": "37.498", "x": "127.028"}


def test_workplace_exact_address_only(fake):
    log, plan = fake
    plan += [Resp(docs=[{"address_type": "ROAD_ADDR", "address_name": "서울 중구 세종대로 110", "y": "37.5664", "x": "126.9779"}])]
    assert kg.find_workplace("세종대로 110") == [
        {"name": "서울 중구 세종대로 110", "address": "서울 중구 세종대로 110", "category": "주소",
         "latitude": 37.5664, "longitude": 126.9779, "approx": False}]
    assert len(log) == 1                                    # 정확한 주소면 장소 검색은 하지 않음


CENTRAL_100 = [("서울 구로구 중앙로 100", "37.50", "126.85"), ("경기 파주시 중앙로 100", "37.76", "126.77"),
               ("경기 평택시 중앙로 100", "36.99", "127.09"), ("충남 천안시 동남구 중앙로 100", "36.81", "127.15")]


@pytest.mark.parametrize("near, first", [(None, "서울 구로구"), ((37.0, 127.1), "경기 평택시"), ((37.8, 126.8), "경기 파주시"),
                                         ((36.8, 127.15), "충남 천안시 동남구")])
def test_workplace_same_address_in_many_cities(fake, near, first):
    # '중앙로 100'은 여러 도시에 있음 → 하나로 정하지 않고 모두 보여 줌 (가까운 순)
    log, plan = fake
    plan += [Resp(docs=[{"address_type": "ROAD_ADDR", "address_name": a, "y": y, "x": x} for a, y, x in CENTRAL_100])]
    r = kg.find_workplace("중앙로 100", near)
    assert len(r) == 4 and r[0]["address"] == f"{first} 중앙로 100"
    assert all(x["category"] == "주소" and not x["approx"] for x in r)
    assert log == [("address.json", "중앙로 100")]


def test_workplace_shows_at_most_ten_addresses(fake):
    _, plan = fake
    plan += [Resp(docs=[{"address_type": "ROAD_ADDR", "address_name": f"경기 가{i}시 중앙로 1", "y": "37", "x": "127"} for i in range(12)])]
    assert len(kg.find_workplace("중앙로 1")) == 10


def test_workplace_near_places_first(fake, monkeypatch):
    # 기준 위치가 있으면: 가까운 곳 5개 + 지금 방식 5개. 두 묶음 모두 지하철역 먼저, 겹치는 곳은 한 번만
    _, plan = fake
    shop = lambda n: place(n, group="", code="", cat="가전")
    plan += [Resp(), Resp(docs=[*map(shop, ["매장1", "매장2", "본사", "매장3"]), place("가까운역"), shop("매장4"), shop("매장5")]),
             Resp(docs=[*map(shop, ["본사", "캠퍼스", "빌딩"]), place("먼역"), *map(shop, ["센터1", "센터2", "센터3"])])]
    asked = []
    get = kg.session.get
    def spy(url, headers=None, params=None, timeout=None):
        if url.endswith("keyword.json"): asked.append(params)
        return get(url, headers=headers, params=params, timeout=timeout)
    monkeypatch.setattr(kg.session, "get", spy)
    r = kg.find_workplace("삼성전자", (37.36, 127.1))
    assert [x["name"] for x in r] == ["가까운역", "매장1", "매장2", "본사", "매장3", "먼역", "캠퍼스", "빌딩", "센터1", "센터2"]
    assert asked == [{"query": "삼성전자", "size": 15, "y": 37.36, "x": 127.1}, {"query": "삼성전자", "size": 15}]     # 지역을 막지 않음


@pytest.mark.parametrize("docs, center", [
    ([{"address_type": "REGION", "address_name": "경기 성남시", "y": "37.42", "x": "127.12"}], (37.42, 127.12)), ([], None)])
def test_region_center(fake, docs, center):
    log, plan = fake
    plan += [Resp(docs=docs)]
    assert kg.region_center("경기 성남시") == center
    assert log == [("address.json", "경기 성남시")]


def test_workplace_region_then_places(fake):
    log, plan = fake
    plan += [Resp(docs=[{"address_type": "REGION", "address_name": a, "y": "37.53", "x": "126.98"} for a in ("서울 용산구", "서울 용산구 용산동1가")]),
             Resp(docs=[place("용산역"), place("용산전자상가"), place("용산공원")])]
    r = kg.find_workplace("용산")
    assert [x["name"] for x in r] == ["서울 용산구", "용산역", "용산전자상가", "용산공원"]
    assert r[0]["approx"] is True and r[0]["category"] == "지역(대략)"
    assert all(x["approx"] is False for x in r[1:])
    assert log == [("address.json", "용산"), ("keyword.json", "용산")]


def test_workplace_shows_at_most_five_places(fake):
    _, plan = fake
    plan += [Resp(), Resp(docs=[place(f"강남역 {i}") for i in range(8)])]
    r = kg.find_workplace("강남역")
    assert len(r) == 5 and r[0]["address"] == "서울 강남구 강남대로 396" and r[0]["category"] == "지하철역"


YONGSAN = [("서울 용산구", "37.53", "126.98"), ("충북 영동군 용산면", "36.26", "127.80"), ("대전 유성구 용산동", "36.42", "127.39")]
JEONGJA = [("경기 성남시 분당구 정자동", "37.36", "127.11"), ("경기 수원시 장안구 정자동", "37.30", "126.99"),
           ("경기 성남시 분당구 정자2동", "37.37", "127.10"), ("울산 북구 정자동", "35.62", "129.44")]


@pytest.mark.parametrize("docs, near, first", [
    (YONGSAN, None, "서울 용산구"),                                 # 기준 위치가 없으면 카카오가 먼저 준 것
    (YONGSAN, (37.36, 127.11), "서울 용산구"),
    (YONGSAN, (36.35, 127.38), "대전 유성구 용산동"),               # 대전에서 찾으면 대전의 용산동
    (JEONGJA, (37.37, 127.10), "경기 성남시 분당구 정자동"),        # 정자2동에 더 가까워도 친 이름 그대로인 정자동
    (JEONGJA, (37.30, 126.99), "경기 수원시 장안구 정자동"),
])
def test_workplace_same_dong_name_in_many_cities(fake, docs, near, first):
    # 이름이 같은 동네가 여러 도시에 있으면, '대략' 후보는 기준 위치에서 가까운 도시의 동네 하나
    _, plan = fake
    plan += [Resp(docs=[{"address_type": "REGION", "address_name": a, "y": y, "x": x} for a, y, x in docs]), Resp(), Resp()]
    [r] = kg.find_workplace("이름", near)
    assert (r["name"], r["approx"]) == (first, True)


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


# ---------- 집 주소 찾기 (find_home): 정확한 주소만, 장소 이름은 찾지 않음 ----------

def addr(name, kind="REGION_ADDR", lot=None):
    """가짜 카카오 주소 하나. lot 은 카카오가 같이 주는 지번 주소 (없으면 None)"""
    return {"address_type": kind, "address_name": name, "y": "37.54", "x": "126.84", "address": lot}


def lot_of(code, dong, main, sub="", mountain="N"):
    """가짜 카카오 지번 주소 (주소 검색 응답의 address 칸). b_code = 법정동 코드 10자리, 앞 5자리가 지역 번호"""
    return {"b_code": f"{code}10100", "region_3depth_name": dong, "main_address_no": main, "sub_address_no": sub, "mountain_yn": mountain}


def test_home_exact_address(fake):
    log, plan = fake
    plan += [Resp(docs=[addr("서울 강서구 화곡동 409-136")])]
    assert kg.find_home("화곡동 409-136") == [
        {"name": "화곡동 409-136", "address": "서울 강서구 화곡동 409-136", "latitude": 37.54, "longitude": 126.84, "lot": None}]
    assert log == [("address.json", "화곡동 409-136")]


@pytest.mark.parametrize("lot, expected", [
    (lot_of("11110", "홍파동", "199"), {"region": "서울 종로구", "dong": "홍파동", "jibun": "199"}),
    (lot_of("11500", "화곡동", "980", "16"), {"region": "서울 강서구", "dong": "화곡동", "jibun": "980-16"}),
    (lot_of("11500", "화곡동", "172", "4", "Y"), {"region": "서울 강서구", "dong": "화곡동", "jibun": "산172-4"}),
    (lot_of("41135", "정자동", "6"), {"region": "경기 성남시 분당구", "dong": "정자동", "jibun": "6"}),
    (lot_of("41820", "가평읍 읍내리", "481"), {"region": "경기 가평군", "dong": "가평읍 읍내리", "jibun": "481"}),
    (lot_of("36110", "보람동", "718"), {"region": "세종", "dong": "보람동", "jibun": "718"}),
    (lot_of("52111", "서노송동", "568", "1"), {"region": "전북 전주시 완산구", "dong": "서노송동", "jibun": "568-1"}),
    (lot_of("28260", "가좌동", "1"), None),                  # 지역 목록 표에 없는 번호 (옛 인천 서구)
    (lot_of("", "홍파동", "199"), None),                     # 법정동 코드가 비어 있음
    (lot_of("11110", "홍파동", ""), None),                   # 번지가 비어 있음
    (None, None),                                            # 카카오가 지번 주소를 안 줌
])
def test_home_road_address_has_lot(fake, lot, expected):
    # 도로명 주소면 그 집의 번지를 같이 줌 (화면이 그 번지의 실거래 건물을 찾음). 모양은 실거래 자료와 같게
    _, plan = fake
    plan += [Resp(docs=[addr("서울 종로구 송월길 99", "ROAD_ADDR", lot)])]
    assert kg.find_home("송월길 99")[0]["lot"] == expected


def test_home_jibun_address_has_lot(fake):
    # 번지로 찾은 주소도 번지를 줌: 화면이 그 번지의 건물이나 같은 동의 다가구 거래를 찾음
    _, plan = fake
    plan += [Resp(docs=[addr("서울 종로구 홍파동 199", "REGION_ADDR", lot_of("11110", "홍파동", "199"))])]
    assert kg.find_home("홍파동 199")[0]["lot"] == {"region": "서울 종로구", "dong": "홍파동", "jibun": "199"}


def test_home_never_searches_places(fake):
    # 동네·도로 전체만 맞거나 아무것도 없으면 '못 찾음'. 가게 이름으로 넘어가지 않음 (없는 주소가 '100억곱창'으로 잡히지 않게)
    log, plan = fake
    plan += [Resp(docs=[addr("서울 강서구 화곡동", "REGION"), addr("서울 강서구 화곡로", "ROAD")]), Resp(docs=[])]
    assert kg.find_home("화곡동") == []
    assert kg.find_home("강서구 화곡로 100") == []
    assert [kind for kind, _ in log] == ["address.json", "address.json"]


def test_home_same_address_in_many_cities(fake):
    # 이름이 같은 길이 여러 도시에 있으면 모두 후보로 (최대 10개, 같은 주소는 한 번)
    _, plan = fake
    cities = ["경기 가평군 가평읍", "인천 제물포구", "인천 제물포구", "강원특별자치도 춘천시", *(f"경남 {c}시" for c in "ABCDEFGHI")]
    plan += [Resp(docs=[addr(f"{c} 중앙로 10", "ROAD_ADDR") for c in cities])]
    r = kg.find_home("중앙로 10")
    assert [x["address"] for x in r] == [f"{c} 중앙로 10" for c in
                                         ["경기 가평군 가평읍", "인천 제물포구", "강원 춘천시", *(f"경남 {c}시" for c in "ABCDEFG")]]
    assert {x["name"] for x in r} == {"중앙로 10"}


@pytest.mark.parametrize("typed", ["화곡동 409-136", "서울 화곡동 409-136", "서울시 화곡동 409-136", "서울특별시 화곡동 409-136"])
def test_home_adds_picked_gu(fake, typed):
    log, plan = fake
    plan += [Resp(docs=[addr("서울 강서구 화곡동 409-136")])]
    assert len(kg.find_home(typed, "서울 강서구")) == 1
    assert log == [("address.json", "서울 강서구 화곡동 409-136")]


def test_home_only_in_picked_gu(fake):
    # 고른 구와 다른 구를 직접 치면: 친 그대로 찾고, 고른 구 밖의 주소는 버림
    log, plan = fake
    plan += [Resp(docs=[addr("서울 양천구 화곡로 100", "ROAD_ADDR")]),
             Resp(docs=[addr("인천 중구 중앙로 10", "ROAD_ADDR"), addr("서울 중구 중앙로 10", "ROAD_ADDR")])]
    assert kg.find_home("양천구 화곡로 100", "서울 강서구") == []
    assert log == [("address.json", "양천구 화곡로 100")]
    assert [x["address"] for x in kg.find_home("중구 중앙로 10", "서울 중구")] == ["서울 중구 중앙로 10"]


@pytest.mark.parametrize("region, typed, asked", [
    ("경기", "정자동 6", "경기 정자동 6"),                                    # 시·도까지만 고름
    ("경기 성남시", "정자동 6", "경기 성남시 정자동 6"),                      # 시까지만 고름
    ("경기 성남시 분당구", "경기도 정자동 6", "경기 성남시 분당구 정자동 6"),
    ("경기 성남시 분당구", "성남시 정자동 6", "성남시 정자동 6"),             # 지역 이름을 직접 쳤으면 그대로
    ("경기 성남시", "서울 정자동 6", "서울 정자동 6"),                        # 다른 시·도를 직접 쳤으면 그대로
])
def test_home_in_picked_region(fake, region, typed, asked):
    log, plan = fake
    plan += [Resp(docs=[addr("경기 성남시 분당구 정자동 6"), addr("경기 수원시 장안구 정자동 6"), addr("서울 중구 정자동 6")])]
    found = [x["address"] for x in kg.find_home(typed, region)]
    assert log == [("address.json", asked)]
    assert found == ["경기 성남시 분당구 정자동 6"] + (["경기 수원시 장안구 정자동 6"] if region == "경기" else [])


@pytest.mark.parametrize("typed, asked", [("동구릉로 100", "경기 구리시 동구릉로 100"), ("강남구청로5", "경기 구리시 강남구청로5"), ("중구로12번길 3", "경기 구리시 중구로12번길 3"),
                                          ("구리시 동구릉로 100", "구리시 동구릉로 100"), ("서울강서구 화곡동 1", "서울강서구 화곡동 1")])
def test_region_word_inside_road_name(fake, typed, asked):
    # '동구릉로'의 '동구'를 지역 이름으로 보지 않음: 고른 지역을 앞에 붙여서 찾음
    log, plan = fake
    plan += [Resp(docs=[])]
    kg.find_home(typed, "경기 구리시")
    assert log == [("address.json", asked)]


@pytest.mark.parametrize("typed", ["보람동 718", "세종 보람동 718", "세종시 보람동 718", "세종특별자치시 보람동 718"])
def test_home_in_sejong(fake, typed):
    # 세종은 시·군·구가 없고 카카오가 긴 이름으로 답함 → 그래도 고른 지역 안의 주소로 알아봄
    log, plan = fake
    plan += [Resp(docs=[addr("세종특별자치시 보람동 718"), addr("서울 중구 보람동 718")])]
    assert [x["address"] for x in kg.find_home(typed, "세종")] == ["세종 보람동 718"]
    assert log == [("address.json", "세종 보람동 718")]


@pytest.mark.parametrize("address, name", [
    ("서울 강서구 화곡동 409-136", "화곡동 409-136"),
    ("서울 강서구 화곡동 산 5-7", "화곡동 산 5-7"),
    ("서울 중구 세종대로 지하 2", "세종대로 지하 2"),
    ("경기 부천시 원미구 중동 1100", "중동 1100"),
])
def test_short_address(address, name):
    assert kg.short_address(address) == name


def test_home_kakao_error_raises(fake):
    _, plan = fake
    plan += [Resp(500)]
    with pytest.raises(kg.KakaoRequestError):
        kg.find_home("화곡동 409-136")
