# 여러 시험 파일이 같이 쓰는 도구: 가짜 거래, DB 읽기, 작은 시험용 DB 만들기

import sqlite3
from pathlib import Path

import database

BACKEND = Path(__file__).resolve().parents[1]     # backend 폴더


def deal(**kw):
    """가짜 거래 하나 (필요한 칸만 바꿔서 씀). 예: deal(deal_month=9)"""
    d = dict(region_code="11110", house_type="아파트", dong="무악동", jibun="89", building_name="테스트",
             deposit=1000, monthly_rent=50, exclusive_area=59.9,
             deal_year=2026, deal_month=11, deal_day=1, floor="3", contract_type="신규")
    d.update(kw)
    return d


def q(db, sql, args=()):
    """DB에 SQL 하나를 실행해 결과를 돌려주고 바로 닫음 (Windows에서 파일이 잠기지 않게)"""
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def make_db(path, n=3, version=None):
    """새 구조 DB에 거래 n건(건물0, 건물1, …)을 넣고, 파일 내용을 돌려줌. version을 주면 구조 버전 번호만 바꿈"""
    database.init_db(path)
    database.save_deals([deal(building_name=f"건물{i}", deal_month=12) for i in range(n)], path)
    if version is not None:
        conn = sqlite3.connect(path)
        try:
            conn.execute(f"PRAGMA user_version = {version}")
            conn.commit()
        finally:
            conn.close()
    return Path(path).read_bytes()
