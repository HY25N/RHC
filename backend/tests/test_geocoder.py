# kakao_geocoder.py 시험: 시간 초과 재시도, 오류와 '주소 없음' 구별, 같은 동만 인정, 연속 실패 시 멈춤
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


def test_timeout_twice_raises_and_get_coordinates_returns_none(fake):
    _, plan = fake
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    with pytest.raises(kg.KakaoRequestError):
        kg.search_address("a")
    plan += [requests.ConnectTimeout(), requests.ConnectTimeout()]
    assert kg.get_coordinates("a") == (None, None)          # /geocode는 (None, None) → 404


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
