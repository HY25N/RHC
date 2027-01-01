# 배포 서버(Render)가 빌드할 때 DB 파일을 GitHub 릴리스에서 받아 옴
# python download_db.py → DB 파일이 없으면 받기 (이미 있으면 아무것도 안 함)
# python download_db.py --force → 있어도 새로 받아서 바꾸기

import os
import sqlite3
import sys

import requests

from database import DB_PATH, SCHEMA_VERSION

# 고정 'data' 릴리스의 첨부 파일 주소. 환경 변수 RHC_DB_URL이 있으면 그 주소를 씀
DEFAULT_DB_URL = "https://github.com/HY25N/RHC/releases/download/data/rhc_deals.db"
SQLITE_HEADER = b"SQLite format 3\x00"   # 모든 SQLite 파일의 맨 앞 16바이트


def check_db(path):
    """받은 파일이 쓸 수 있는 RHC DB인지 확인. 거래 건수를 돌려주고, 문제가 있으면 ValueError"""
    with open(path, "rb") as f:
        if f.read(16) != SQLITE_HEADER:
            raise ValueError("SQLite 파일이 아닙니다 (주소가 틀렸거나 오류 페이지를 받았을 수 있음)")
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise ValueError(f"DB 구조 버전이 {version}입니다 (필요: {SCHEMA_VERSION})")
        if conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":      # 거래는 셀 수 있어도 다른 표가 깨졌을 수 있음
            raise ValueError("DB가 깨졌습니다")
        count = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        if not count:
            raise ValueError("DB에 거래가 없습니다")
        return count
    except sqlite3.DatabaseError as e:
        raise ValueError(f"DB를 읽지 못했습니다: {e}")
    finally:
        conn.close()


def download_db(url, db_path=DB_PATH):
    """url에서 받아 임시 파일에 저장 → 확인 → 통과하면 db_path로 바꿔 넣음. 거래 건수를 돌려줌"""
    tmp_path = db_path.with_name(db_path.name + ".download")
    try:
        with requests.get(url, stream=True, timeout=(10, 60)) as r:
            r.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    f.write(chunk)
        count = check_db(tmp_path)
        os.replace(tmp_path, db_path)       # 확인이 끝난 파일만 진짜 이름으로 (중단돼도 옛 DB는 그대로)
        return count
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


if __name__ == "__main__":
    force = "--force" in sys.argv[1:]
    if DB_PATH.exists() and not force:
        print(f"DB 파일이 이미 있어서 받지 않습니다: {DB_PATH} (새로 받으려면 --force)")
        sys.exit(0)

    url = os.getenv("RHC_DB_URL") or DEFAULT_DB_URL
    print(f"DB 받는 중: {url}")
    try:
        count = download_db(url)
    except (requests.RequestException, ValueError) as e:
        print(f"DB 받기 실패: {e}")
        sys.exit(1)                         # 빌드를 실패로 끝냄 → Render는 이전 배포를 계속 씀
    size_mb = DB_PATH.stat().st_size / 1024 / 1024
    print(f"DB 받기 완료: 거래 {count:,}건, {size_mb:.1f}MB → {DB_PATH}")
