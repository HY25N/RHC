import sqlite3
from pathlib import Path

# DB 파일 위치: database.py와 같은 폴더(backend). 어디서 실행해도 같은 파일을 씀
DB_PATH = Path(__file__).resolve().parent / "rhc_deals.db"
SCHEMA_VERSION = 4            # DB 구조 버전 (DB 파일 안의 PRAGMA user_version에 저장)

# 새 DB의 표 세 개 (구조 버전 4)
# buildings = 건물 표: 구·집 종류·동·지번·이름을 건물마다 한 번만 적고 번호(id)를 붙임
#   좌표 칸 없음: 카카오 좌표는 저장하면 안 되므로 화면에서 고를 때 /location 으로 받음
# deals = 거래 표: 건물은 번호로만 적음. 전세/월세는 적지 않음 (월세가 0이면 전세)
#   deal_ymd = 계약일(20261212), contract = 계약 구분(CONTRACTS의 번호)
#   PRIMARY KEY = 같은 거래인지 가리는 칸. WITHOUT ROWID = 표를 이 순서로 저장해서 중복 막는 색인이 따로 필요 없음
# meta = 그 밖의 정보: collected_at = 마지막으로 모든 지역을 끝까지 받은 시각(UTC)
CREATE_SQL = """
CREATE TABLE buildings (
    id INTEGER PRIMARY KEY,
    region_code TEXT NOT NULL,
    house_type TEXT NOT NULL,
    dong TEXT NOT NULL,
    jibun TEXT NOT NULL,
    building_name TEXT NOT NULL,
    UNIQUE(region_code, house_type, dong, jibun, building_name)
);
CREATE TABLE deals (
    building_id INTEGER NOT NULL,
    exclusive_area REAL NOT NULL,
    deal_ymd INTEGER NOT NULL,
    deposit INTEGER NOT NULL,
    monthly_rent INTEGER NOT NULL,
    floor INTEGER NOT NULL,
    contract INTEGER NOT NULL,
    PRIMARY KEY(building_id, exclusive_area, deal_ymd, deposit, monthly_rent, floor)
) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
"""

CONTRACTS = {"": 0, "신규": 1, "갱신": 2}      # 계약 구분 → 번호 (0 = 모름)


def init_db(db_path=DB_PATH):
    """DB 준비. 새 파일이면 표를 만들고, 이미 있으면 그대로 둠. 구조가 다른 파일이면 건드리지 않고 RuntimeError"""
    conn = sqlite3.connect(db_path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if conn.execute("SELECT 1 FROM sqlite_master").fetchone() is None:      # 새 파일 (표가 하나도 없음)
            conn.executescript(f"BEGIN; {CREATE_SQL} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")
        elif version != SCHEMA_VERSION:
            raise RuntimeError(f"{Path(db_path).name}의 DB 구조 버전이 {version}입니다 (필요: {SCHEMA_VERSION}). "
                               "이 파일을 다른 곳으로 옮기고 python main.py --full 로 새로 수집하세요.")
    finally:
        conn.close()


SAVE_BUILDING_SQL = """
INSERT INTO buildings (region_code, house_type, dong, jibun, building_name)
VALUES (:region_code, :house_type, :dong, :jibun, :building_name)
ON CONFLICT DO NOTHING
"""

SAVE_DEAL_SQL = """
INSERT INTO deals (building_id, exclusive_area, deal_ymd, deposit, monthly_rent, floor, contract)
SELECT id, :exclusive_area, :deal_ymd, :deposit, :monthly_rent, :floor, :contract FROM buildings
WHERE region_code = :region_code AND house_type = :house_type AND dong = :dong
  AND jibun = :jibun AND building_name = :building_name
ON CONFLICT DO NOTHING
"""

# 이미 있던 거래는 계약 구분만 고침 (이번 값이 빈칸이면 그대로 둠)
FILL_CONTRACT_SQL = """
UPDATE deals SET contract = :contract
WHERE :contract <> 0 AND contract <> :contract
  AND building_id = (SELECT id FROM buildings WHERE region_code = :region_code AND house_type = :house_type AND dong = :dong
                     AND jibun = :jibun AND building_name = :building_name)
  AND exclusive_area = :exclusive_area AND deal_ymd = :deal_ymd AND deposit = :deposit
  AND monthly_rent = :monthly_rent AND floor = :floor
"""


def save_deals(deals, db_path=DB_PATH):
    """파싱된 거래 데이터를 DB에 넣고, 새로 들어간 건수를 반환
    이미 있는 거래는 건너뛰되, 계약 구분이 비어 있으면 이번 값으로 채움 (빈 값으로 지우지는 않음)"""
    rows = [{
        **d,
        "deal_ymd": d["deal_year"] * 10000 + d["deal_month"] * 100 + d["deal_day"],
        "contract": CONTRACTS.get(d["contract_type"], 0),      # 처음 보는 글자는 0(모름)
    } for d in deals]

    conn = sqlite3.connect(db_path)
    try:
        with conn:          # 모두 저장되거나, 중간에 실패하면 하나도 저장되지 않음
            conn.executemany(SAVE_BUILDING_SQL, rows)
            inserted = conn.executemany(SAVE_DEAL_SQL, rows).rowcount      # 새로 들어간 줄만 셈. 앞뒤로 전체 거래를 세면 200만 건에서 느림
            conn.executemany(FILL_CONTRACT_SQL, rows)
            return inserted
    finally:
        conn.close()


def mark_collected(db_path=DB_PATH):
    """수집일(화면 위 '실거래 데이터: … 수집')을 지금으로 바꿈. main.py 가 모든 지역을 끝까지 받은 뒤에만 부름"""
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('collected_at', CURRENT_TIMESTAMP)")
    finally:
        conn.close()


def delete_old_deals(oldest_ym, db_path=DB_PATH):
    """계약 연월이 oldest_ym('YYYYMM')보다 오래된 거래를 지우고, 지운 건수를 반환. 거래가 하나도 안 남은 건물도 지움"""
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            deleted = conn.execute("DELETE FROM deals WHERE deal_ymd < ?", (int(oldest_ym) * 100,)).rowcount
            conn.execute("DELETE FROM buildings WHERE NOT EXISTS (SELECT 1 FROM deals WHERE building_id = buildings.id)")
        return deleted
    finally:
        conn.close()
