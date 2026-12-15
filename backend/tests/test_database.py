# database.py 시험: 새 DB 만들기, 거래 저장, 옛 구조(버전 0) → 새 구조(버전 1) 옮기기, 오래된 거래 정리, DB 경로

import inspect
import os
import sqlite3
import subprocess
import sys

import pytest

import api
import database
import kakao_geocoder
from helpers import BACKEND, V0_ROWS, V0_SEPT, cols, deal, make_v0_db, q

KEY_COLUMNS = ("SELECT id, region_code, dong, jibun, building_name, deal_type, deposit, monthly_rent,"
               " exclusive_area, deal_year, deal_month, deal_day, floor, latitude, longitude, created_at"
               " FROM real_estate_deals ORDER BY id")


# ---------- 새 DB와 저장 ----------

def test_new_db_has_house_type_and_version_1(tmp_path):
    db = tmp_path / "new.db"
    database.init_db(db)
    assert "house_type" in cols(db)
    assert q(db, "PRAGMA user_version") == [(1,)]
    assert not (tmp_path / "new_before_v1.db").exists()      # 새 DB는 백업을 만들지 않음


def test_save_default_house_type_is_apartment(tmp_path):
    db = tmp_path / "n.db"
    database.init_db(db)
    assert database.save_deals([deal()], db) == 1
    assert database.save_deals([deal()], db) == 0            # 같은 거래는 중복 스킵
    assert q(db, "SELECT house_type FROM real_estate_deals") == [("아파트",)]


def test_same_deal_different_house_type_both_saved(tmp_path):
    db = tmp_path / "n.db"
    database.init_db(db)
    assert database.save_deals([deal(), deal(house_type="오피스텔")], db) == 2


# ---------- 옛 구조(버전 0) → 새 구조(버전 1) ----------

def test_migrate_old_db(tmp_path):
    db = tmp_path / "rhc_database.db"
    make_v0_db(db)
    old_size = db.stat().st_size
    before = q(db, KEY_COLUMNS)
    assert q(db, "PRAGMA user_version") == [(0,)]

    database.init_db(db)

    after = q(db, KEY_COLUMNS)
    assert after == before                                   # 거래·id·좌표·저장 시각 모두 그대로
    assert len(after) == V0_ROWS
    assert q(db, "SELECT DISTINCT house_type FROM real_estate_deals") == [("아파트",)]
    assert q(db, "PRAGMA user_version") == [(1,)]
    assert "house_type" in cols(db)
    # 백업은 옮기기 전 상태 그대로
    bak = tmp_path / "rhc_database_before_v1.db"
    assert bak.exists()
    assert q(bak, "PRAGMA user_version") == [(0,)]
    assert q(bak, "SELECT COUNT(*) FROM real_estate_deals") == [(V0_ROWS,)]
    # 임시 표 이름이 남지 않음, 새 거래 id는 기존 최대값 다음부터
    names = {r[0] for r in q(db, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "real_estate_deals_new" not in names
    max_id = after[-1][0]
    database.save_deals([deal(building_name="새건물")], db)
    assert q(db, "SELECT MAX(id) FROM real_estate_deals") == [(max_id + 1,)]
    # 파일 크기가 두 배로 남지 않음 (VACUUM)
    assert db.stat().st_size < old_size * 1.2


def test_migrate_twice_is_safe(tmp_path):
    db = tmp_path / "rhc_database.db"
    make_v0_db(db)
    database.init_db(db)
    (tmp_path / "rhc_database_before_v1.db").unlink()
    database.init_db(db)                                     # 두 번째는 아무것도 안 함
    assert not (tmp_path / "rhc_database_before_v1.db").exists()
    assert q(db, "SELECT COUNT(*) FROM real_estate_deals") == [(V0_ROWS,)]


def test_migrate_failure_rolls_back(tmp_path, monkeypatch):
    db = tmp_path / "rhc_database.db"
    make_v0_db(db)
    # 옮기는 도중(INSERT 뒤, DROP 앞) 오류가 나는 상황을 흉내
    monkeypatch.setattr(database, "MIGRATE_V1_SQL",
                        database.MIGRATE_V1_SQL[:2] + ["SELECT * FROM 없는표"] + database.MIGRATE_V1_SQL[2:])
    with pytest.raises(sqlite3.OperationalError):
        database.init_db(db)
    assert q(db, "PRAGMA user_version") == [(0,)]
    assert "house_type" not in cols(db)
    assert q(db, "SELECT COUNT(*) FROM real_estate_deals") == [(V0_ROWS,)]
    names = {r[0] for r in q(db, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "real_estate_deals_new" not in names


def test_geocoder_and_api_still_work_after_migration(tmp_path, monkeypatch):
    db = tmp_path / "rhc_database.db"
    make_v0_db(db)
    database.init_db(db)
    monkeypatch.setattr(kakao_geocoder, "search_address", lambda a: (None, None))
    monkeypatch.setattr(kakao_geocoder, "get_coordinates_by_keyword", lambda g, d, b: (None, None))
    assert kakao_geocoder.update_db_coordinates(db) == (0, 0)   # 좌표 없는 건물 0개 그대로
    monkeypatch.setattr(api, "DB_PATH", db)
    from fastapi.testclient import TestClient
    r = TestClient(api.app).get("/buildings", params={"q": "자이"})
    assert r.status_code == 200 and len(r.json()) == 50     # 건물 60개 중 최대 50개


# ---------- 오래된 거래 정리 ----------

def test_delete_old_deals_boundary(tmp_path):
    db = tmp_path / "n.db"
    database.init_db(db)
    database.save_deals([deal(deal_year=2025, deal_month=12, deal_day=31),
                         deal(deal_year=2026, deal_month=1, deal_day=1),
                         deal(deal_year=2026, deal_month=12, deal_day=14)], db)
    assert database.delete_old_deals("202601", db) == 1      # 2025-12만 지움
    assert q(db, "SELECT deal_year, deal_month FROM real_estate_deals ORDER BY 1, 2") == [(2026, 1), (2026, 12)]
    assert database.delete_old_deals("202601", db) == 0      # 다시 해도 0건


def test_old_db_keeps_all_rows_for_12_months(tmp_path):
    db = tmp_path / "rhc_database.db"
    make_v0_db(db)
    database.init_db(db)
    assert database.delete_old_deals("202601", db) == 0      # 2026-09~12뿐 → 지울 것 없음
    assert database.delete_old_deals("202610", db) == V0_SEPT    # 9월 거래만 지움
    assert q(db, "SELECT COUNT(*) FROM real_estate_deals") == [(V0_ROWS - V0_SEPT,)]


# ---------- DB 경로는 하나 (database.DB_PATH) ----------

def test_one_db_path_everywhere():
    assert database.DB_PATH == BACKEND / "rhc_database.db"
    assert database.DB_PATH.is_absolute()
    assert api.DB_PATH is database.DB_PATH
    for f in (database.init_db, database.save_deals, database.delete_old_deals,
              kakao_geocoder.update_db_coordinates):
        assert inspect.signature(f).parameters["db_path"].default is database.DB_PATH
    assert not hasattr(database, "DB_FILE")


@pytest.mark.parametrize("where", ["tmp", "repo", "backend"])
def test_same_path_from_any_folder(where, tmp_path):
    cwd = {"tmp": tmp_path, "repo": BACKEND.parent, "backend": BACKEND}[where]
    code = "import database, api, kakao_geocoder; print(database.DB_PATH); print(api.DB_PATH)"
    out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env={**os.environ, "PYTHONPATH": str(BACKEND)},
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == [str(database.DB_PATH)] * 2
