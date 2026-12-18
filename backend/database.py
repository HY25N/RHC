import sqlite3
from pathlib import Path

# DB 파일 위치: database.py와 같은 폴더(backend). 어디서 실행해도 같은 파일을 씀
DB_PATH = Path(__file__).resolve().parent / "rhc_database.db"
SCHEMA_VERSION = 2            # DB 구조 버전 (DB 파일 안의 PRAGMA user_version에 저장)

# 거래 표. house_type = 집 종류(아파트/오피스텔/연립다세대), 현재는 '아파트'
# UNIQUE: 같은 거래가 두 번 저장되지 않게 막음 (집 종류가 다르면 다른 거래)
# 좌표 칸 없음: 카카오 좌표는 저장하면 안 되므로 화면에서 고를 때 /location 으로 받음 (버전 2)
CREATE_DEALS_SQL = """
CREATE TABLE {table} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_code TEXT NOT NULL,
    house_type TEXT NOT NULL DEFAULT '아파트',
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(region_code, house_type, dong, building_name, deal_type, deposit, monthly_rent,
           exclusive_area, deal_year, deal_month, deal_day, floor)
)
"""

# 버전 1 표 (좌표 칸 있음). 버전 0 → 1 변환에만 씀 — 고치지 말 것
CREATE_DEALS_V1_SQL = """
CREATE TABLE {table} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_code TEXT NOT NULL,
    house_type TEXT NOT NULL DEFAULT '아파트',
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
    UNIQUE(region_code, house_type, dong, building_name, deal_type, deposit, monthly_rent,
           exclusive_area, deal_year, deal_month, deal_day, floor)
)
"""

# 버전 0 → 1: house_type 칸 추가
# SQLite는 UNIQUE 규칙을 ALTER로 못 바꿔서, 새 표를 만들고 → 옮기고 → 옛 표를 지우고 → 이름을 바꿈
OLD_COLUMNS = ("id, region_code, dong, jibun, building_name, deal_type, deposit, monthly_rent, "
               "exclusive_area, deal_year, deal_month, deal_day, floor, latitude, longitude, created_at")
MIGRATE_V1_SQL = [
    CREATE_DEALS_V1_SQL.format(table="real_estate_deals_new"),
    f"INSERT INTO real_estate_deals_new ({OLD_COLUMNS}, house_type) "
    f"SELECT {OLD_COLUMNS}, '아파트' FROM real_estate_deals",
    "DROP TABLE real_estate_deals",
    "ALTER TABLE real_estate_deals_new RENAME TO real_estate_deals",
]

# 버전 1 → 2: 카카오에서 받아 저장했던 좌표 칸 삭제 (카카오 정책: 결과 저장 금지)
MIGRATE_V2_SQL = [
    "ALTER TABLE real_estate_deals DROP COLUMN latitude",
    "ALTER TABLE real_estate_deals DROP COLUMN longitude",
]

def init_db(db_path=DB_PATH):
    """DB 준비. 표가 없으면 새로 만들고, 옛 구조(버전 0·1)면 한 번만 새 구조(버전 2)로 옮김"""
    conn = sqlite3.connect(db_path, isolation_level=None)   # BEGIN/COMMIT을 직접 관리
    try:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'real_estate_deals'"
        ).fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]

        if not has_table:                       # 새 DB
            conn.execute(CREATE_DEALS_SQL.format(table="real_estate_deals"))
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        elif version == 0:                      # house_type 칸이 없는 옛 DB → 1 → 2
            migrate_to_v1(conn, db_path)
            migrate_to_v2(conn)
        elif version == 1:                      # 좌표 칸이 있는 DB → 2
            migrate_to_v2(conn)
    finally:
        conn.close()

def migrate_to_v1(conn, db_path):
    """옛 DB를 백업하고 house_type 칸이 있는 표로 옮김. 중간에 실패하면 전부 되돌림"""
    backup_path = Path(db_path).with_name(Path(db_path).stem + "_before_v1.db")
    backup = sqlite3.connect(backup_path)
    try:
        conn.backup(backup)                     # 옮기기 전 상태를 파일로 복사
    finally:
        backup.close()
    print(f"DB 구조 변경(house_type 칸 추가): 백업 → {backup_path.name}")

    conn.execute("BEGIN")
    try:
        for sql in MIGRATE_V1_SQL:
            conn.execute(sql)
        conn.execute("PRAGMA user_version = 1")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")                # 하나라도 실패하면 옮기기 전으로
        raise

    conn.execute("VACUUM")                      # 지운 옛 표 자리를 정리해 파일 크기를 줄임
    count = conn.execute("SELECT COUNT(*) FROM real_estate_deals").fetchone()[0]
    print(f"DB 구조 변경 완료: {count}건 옮김 (버전 1)")

def migrate_to_v2(conn):
    """좌표 칸 두 개를 지움. 중간에 실패하면 전부 되돌림
    백업 파일은 만들지 않음 (백업에 카카오 좌표가 그대로 남으므로). 필요하면 실행 전에 직접 복사"""
    conn.execute("BEGIN")
    try:
        for sql in MIGRATE_V2_SQL:
            conn.execute(sql)
        conn.execute("PRAGMA user_version = 2")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")                # 하나라도 실패하면 옮기기 전으로
        raise

    conn.execute("VACUUM")                      # 지운 칸의 숫자가 파일 빈자리에 남지 않게 파일을 새로 씀
    count = conn.execute("SELECT COUNT(*) FROM real_estate_deals").fetchone()[0]
    print(f"DB 구조 변경 완료: {count}건 (버전 2, 좌표 칸 삭제)")

def save_deals(deals, db_path=DB_PATH):
    """파싱된 거래 데이터를 DB에 삽입(중복은 무시)하고, 신규 삽입 건수를 반환"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # INSERT OR IGNORE: UNIQUE에 걸리는 중복 거래는 에러 없이 건너뜀
    insert_sql = """
    INSERT OR IGNORE INTO real_estate_deals
    (region_code, house_type, dong, jibun, building_name, deal_type, deposit, monthly_rent,
     exclusive_area, deal_year, deal_month, deal_day, floor)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    # ? 13개와 값 13개의 개수가 같아야 함
    data_tuples = [
        (
            d["region_code"],
            d.get("house_type", "아파트"),  # parser가 house_type을 안 주면 아파트
            d["dong"],
            d.get("jibun", ""),  # parser가 jibun을 안 주면 빈 값
            d["building_name"],
            d["deal_type"],
            d["deposit"],
            d["monthly_rent"],
            d["exclusive_area"],
            d["deal_year"],
            d["deal_month"],
            d["deal_day"],
            d["floor"]
        ) for d in deals
    ]
    
    cursor.executemany(insert_sql, data_tuples)
    conn.commit()

    # 새 연결에서의 total_changes = 이번에 실제로 삽입된 건수 (무시된 중복은 제외)
    inserted_count = conn.total_changes
    conn.close()
    
    return inserted_count

def delete_old_deals(oldest_ym, db_path=DB_PATH):
    """계약 연월이 oldest_ym('YYYYMM')보다 오래된 거래를 지우고, 지운 건수를 반환"""
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.execute(
            "DELETE FROM real_estate_deals WHERE deal_year * 100 + deal_month < ?",
            (int(oldest_ym),)
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()

if __name__ == "__main__":
    init_db()