# database.py 시험: 새 DB 만들기(건물 표·거래 표·정보 표), 구조가 다른 파일은 안 건드리기, 거래 저장(다시 수집하면 계약 구분 채움, 실패하면 하나도 안 남음), 수집일 적기, 오래된 거래와 빈 건물 정리, DB 경로

import inspect
import os
import sqlite3
import subprocess
import sys

import pytest

import api
import database
from helpers import BACKEND, deal, make_db, q


@pytest.fixture
def db(tmp_path):
    """비어 있는 새 DB 파일"""
    path = tmp_path / "n.db"
    database.init_db(path)
    return path


def tables(path):
    return {r[0] for r in q(path, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def contracts(path):
    """거래마다 (보증금, 계약 구분 번호)"""
    return q(path, "SELECT deposit, contract FROM deals ORDER BY deposit")


# ---------- 새 DB ----------

def test_new_db_version_4_tables(db):
    assert tables(db) == {"buildings", "deals", "meta"}
    assert q(db, "PRAGMA user_version") == [(4,)]
    columns = {r[1] for t in tables(db) for r in q(db, f"PRAGMA table_info({t})")}
    assert "latitude" not in columns and "longitude" not in columns     # 좌표는 저장하지 않음 (카카오 정책)
    assert [p.name for p in db.parent.iterdir()] == ["n.db"]            # 다른 파일을 만들지 않음


def test_init_twice_changes_nothing(tmp_path):
    path = tmp_path / "n.db"
    before = make_db(path)
    database.init_db(path)
    assert path.read_bytes() == before


def test_init_failure_leaves_no_tables(tmp_path, monkeypatch):
    # 표를 만드는 도중 오류가 나면 표가 일부만 남지 않음 → 다시 실행하면 처음부터 만듦
    path = tmp_path / "n.db"
    with monkeypatch.context() as m:
        m.setattr(database, "CREATE_SQL", database.CREATE_SQL + "SELECT * FROM 없는표;")
        with pytest.raises(sqlite3.OperationalError):
            database.init_db(path)
    assert tables(path) == set()
    database.init_db(path)
    assert tables(path) == {"buildings", "deals", "meta"}


def test_init_does_not_touch_other_version(tmp_path):
    # 옛 구조 파일(버전 3)을 새 이름으로 잘못 놓은 경우: 표를 섞어 만들지 않고 멈춤
    path = tmp_path / "rhc_deals.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE real_estate_deals (id INTEGER PRIMARY KEY)")
    conn.execute("PRAGMA user_version = 3")
    conn.commit()
    conn.close()
    before = path.read_bytes()
    with pytest.raises(RuntimeError) as e:
        database.init_db(path)
    assert "rhc_deals.db의 DB 구조 버전이 3" in str(e.value) and "--full" in str(e.value)
    assert path.read_bytes() == before


# ---------- 저장 ----------

def test_save_default_house_type_is_apartment(db):
    assert database.save_deals([deal()], db) == 1
    assert database.save_deals([deal()], db) == 0            # 같은 거래는 중복 스킵
    assert q(db, "SELECT house_type FROM buildings") == [("아파트",)]


def test_same_deal_different_house_type_both_saved(db):
    assert database.save_deals([deal(), deal(house_type="오피스텔")], db) == 2


def test_building_saved_once(db):
    # 건물 이름과 주소는 한 번만 적고, 거래에는 건물 번호만 적음. 지번만 달라도 다른 건물
    database.save_deals([deal(deposit=n) for n in (1000, 2000)] + [deal(jibun="90")], db)
    database.save_deals([deal(deposit=3000)], db)
    assert q(db, "SELECT jibun, COUNT(*) FROM buildings JOIN deals ON building_id = id GROUP BY id ORDER BY jibun") == [("89", 3), ("90", 1)]
    assert q(db, "SELECT COUNT(*) FROM buildings") == [(2,)]


def test_save_keeps_contract_type(db):
    # 0 = 모름, 1 = 신규, 2 = 갱신. 처음 보는 글자는 모름으로
    database.save_deals([deal(), deal(deposit=900, contract_type="갱신"), deal(deposit=800, contract_type=""),
                         deal(deposit=700, contract_type="기타")], db)
    assert contracts(db) == [(700, 0), (800, 0), (900, 2), (1000, 1)]


def test_recollect_fills_type_and_counts_only_new(db):
    # 다시 수집: 있던 거래는 계약 구분만 채우고, 신규 건수에는 새 거래만 셈
    old = [deal(building_name=f"건물{i}", contract_type="") for i in range(3)]
    assert database.save_deals(old, db) == 3
    again = [deal(building_name=f"건물{i}") for i in range(3)] + [deal(building_name="새건물")]
    assert database.save_deals(again, db) == 1
    assert contracts(db) == [(1000, 1)] * 4
    assert database.save_deals(again, db) == 0                    # 또 하면 0건


def test_blank_type_does_not_erase(db):
    database.save_deals([deal(contract_type="갱신")], db)
    assert database.save_deals([deal(contract_type="")], db) == 0     # 국토부가 빈 값을 줘도
    assert contracts(db) == [(1000, 2)]                               # 있던 값은 그대로


@pytest.mark.parametrize("floor", ["3", "-1", ""])
def test_same_floor_text_is_same_deal(db, floor):
    # 층은 글자로 오고 숫자로 저장됨. 지하·빈칸도 다시 수집했을 때 같은 거래로 봄
    assert database.save_deals([deal(floor=floor)], db) == 1
    assert database.save_deals([deal(floor=floor)], db) == 0


def test_save_failure_saves_nothing(db):
    # 묶음 하나를 저장하다 실패하면 앞의 거래도, 건물도 남지 않음
    with pytest.raises(sqlite3.IntegrityError):
        database.save_deals([deal(), deal(building_name="다른집", deposit=None)], db)
    assert [q(db, f"SELECT COUNT(*) FROM {t}") for t in ("buildings", "deals")] == [[(0,)]] * 2


# ---------- 수집일 ----------

def test_save_does_not_change_collected_at(db):
    # 묶음을 저장할 때마다 바꾸면 한 지역만 받아도 오늘 날짜가 됨 → 저장은 수집일을 건드리지 않음
    database.save_deals([deal()], db)
    assert q(db, "SELECT * FROM meta") == []


def test_mark_collected_writes_now(db):
    database.mark_collected(db)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE meta SET value = '2020-01-01 00:00:00'")
    conn.commit()
    conn.close()
    database.mark_collected(db)                                   # 다음 수집 때는 새 시각으로 바뀜
    [(key, value)] = q(db, "SELECT key, value FROM meta")
    assert key == "collected_at" and value > "2026"


# ---------- 오래된 거래 정리 ----------

def test_delete_old_deals_boundary(db):
    database.save_deals([deal(deal_year=2025, deal_month=12, deal_day=31),
                         deal(deal_year=2026, deal_month=1, deal_day=1),
                         deal(deal_year=2026, deal_month=12, deal_day=14)], db)
    assert database.delete_old_deals("202601", db) == 1      # 2025-12만 지움
    assert q(db, "SELECT deal_ymd FROM deals ORDER BY 1") == [(20260101,), (20261214,)]
    assert database.delete_old_deals("202601", db) == 0      # 다시 해도 0건


def test_delete_removes_buildings_without_deals(db):
    # 거래가 하나도 안 남은 건물만 지움. 돌려주는 값은 지운 '거래' 수
    old = dict(deal_year=2025, deal_month=5)
    database.save_deals([deal(building_name="옛건물", deposit=n, **old) for n in (1000, 2000)]
                        + [deal(building_name="남는건물", **old), deal(building_name="남는건물")], db)
    assert database.delete_old_deals("202601", db) == 3
    assert q(db, "SELECT building_name FROM buildings") == [("남는건물",)]
    assert q(db, "SELECT COUNT(*) FROM deals") == [(1,)]


# ---------- DB 경로는 하나 (database.DB_PATH) ----------

def test_one_db_path_everywhere():
    assert database.DB_PATH == BACKEND / "rhc_deals.db"
    assert database.DB_PATH.is_absolute()
    assert api.DB_PATH is database.DB_PATH
    for f in (database.init_db, database.save_deals, database.mark_collected, database.delete_old_deals):
        assert inspect.signature(f).parameters["db_path"].default is database.DB_PATH


@pytest.mark.parametrize("where", ["tmp", "repo", "backend"])
def test_same_path_from_any_folder(where, tmp_path):
    cwd = {"tmp": tmp_path, "repo": BACKEND.parent, "backend": BACKEND}[where]
    code = "import database, api, kakao_geocoder; print(database.DB_PATH); print(api.DB_PATH)"
    out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env={**os.environ, "PYTHONPATH": str(BACKEND)},
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == [str(database.DB_PATH)] * 2
