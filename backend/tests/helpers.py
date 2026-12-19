# 여러 시험 파일이 같이 쓰는 도구: 가짜 거래, DB 읽기, 작은 시험용 DB 만들기

import sqlite3
from pathlib import Path

import database

BACKEND = Path(__file__).resolve().parents[1]     # backend 폴더


def deal(**kw):
    """가짜 거래 하나 (필요한 칸만 바꿔서 씀). 예: deal(deal_month=9)"""
    d = dict(region_code="11110", dong="무악동", jibun="89", building_name="테스트",
             deal_type="월세", deposit=1000, monthly_rent=50, exclusive_area=59.9,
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


def cols(db):
    """거래 표의 칸 이름 목록"""
    return [r[1] for r in q(db, "PRAGMA table_info(real_estate_deals)")]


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


# 좌표 칸이 있던 버전 1 DB (v1.2.0 전의 PC·릴리스 DB). 좌표는 카카오에서 받은 것처럼 채움
V1_LAT, V1_LNG = 37.6085313239435, 126.919390635756


def make_v1_db(path, n=3):
    """버전 1 구조(latitude·longitude 칸 있음) DB에 거래 n건, 모두 좌표 V1_LAT·V1_LNG. 파일 내용을 돌려줌"""
    conn = sqlite3.connect(path)
    try:
        conn.execute(database.CREATE_DEALS_V1_SQL.format(table="real_estate_deals"))
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    finally:
        conn.close()
    # save_deals는 지금 구조(계약 구분 칸 있음)에 맞춰 쓰므로, 옛 표에는 SQL로 직접 넣음
    names = ("region_code", "dong", "jibun", "building_name", "deal_type", "deposit", "monthly_rent",
             "exclusive_area", "deal_year", "deal_month", "deal_day", "floor")
    rows = [tuple(deal(building_name=f"건물{i}", deal_month=12)[k] for k in names) for i in range(n)]
    conn = sqlite3.connect(path)
    try:
        conn.executemany(f"INSERT INTO real_estate_deals ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", rows)
        conn.execute("UPDATE real_estate_deals SET latitude = ?, longitude = ?", (V1_LAT, V1_LNG))
        conn.commit()
    finally:
        conn.close()
    return Path(path).read_bytes()


def make_v2_db(path, n=3):
    """버전 2 구조(계약 구분 칸 없음, v1.2.0~v1.3.0의 DB)에 거래 n건. 버전 1을 만든 뒤 진짜 변환 함수로 2로 바꿈"""
    make_v1_db(path, n)
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        database.migrate_to_v2(conn)
    finally:
        conn.close()
    return Path(path).read_bytes()


# 옛 구조(버전 0) 표: house_type 칸이 없음 (PC의 rhc_database_before_v1.db에서 그대로 가져옴)
V0_SCHEMA = """
CREATE TABLE real_estate_deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_code TEXT NOT NULL,
    dong TEXT NOT NULL DEFAULT '',
    jibun TEXT NOT NULL DEFAULT '',
    building_name TEXT NOT NULL,
    deal_type TEXT NOT NULL,
    deposit INTEGER NOT NULL,
    monthly_rent INTEGER NOT NULL DEFAULT 0,
    exclusive_area REAL NOT NULL DEFAULT 0,
    deal_year INTEGER NOT NULL,
    deal_month INTEGER NOT NULL,
    deal_day INTEGER NOT NULL DEFAULT 0,
    floor TEXT NOT NULL DEFAULT '',
    latitude REAL,
    longitude REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(region_code, dong, building_name, deal_type, deposit, monthly_rent,
           exclusive_area, deal_year, deal_month, deal_day, floor)
)
"""
V0_ROWS = 3000        # 거래 수 (옮긴 뒤 파일 크기 확인이 의미 있을 만큼)
V0_BUILDINGS = 60     # 건물 수 ('자이'가 들어간 이름, 검색 50개 제한보다 많게)
V0_SEPT = 126         # 2026년 9월 거래 수 (나머지는 10~12월)


def make_v0_db(path):
    """옛 PC DB를 흉내 낸 작은 버전 0 DB. id는 띄엄띄엄, 모든 건물에 좌표가 있음"""
    conn = sqlite3.connect(path)
    try:
        conn.execute(V0_SCHEMA)
        rows = []
        for i in range(V0_ROWS):
            b = i % V0_BUILDINGS
            rows.append((2 * i + 1, "11110", "무악동", str(100 + b), f"테스트자이{b:02d}", "월세",
                         1000 + i, 50, 59.9, 2026, 9 if i < V0_SEPT else 10 + i % 3, 1 + i % 28,
                         str(1 + i % 20), 37.57 + b * 0.001, 126.96 + b * 0.001, "2026-12-01 00:00:00"))
        conn.executemany("INSERT INTO real_estate_deals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        # 지운 거래가 있었던 것처럼 AUTOINCREMENT 번호를 최대 id보다 크게 만듦 (진짜 PC DB도 그랬음)
        conn.execute("INSERT INTO real_estate_deals (id, region_code, building_name, deal_type, deposit,"
                     " deal_year, deal_month) VALUES (99999, '11110', '지울건물', '월세', 1, 2026, 9)")
        conn.execute("DELETE FROM real_estate_deals WHERE id = 99999")
        conn.commit()
    finally:
        conn.close()
