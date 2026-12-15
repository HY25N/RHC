# 모든 시험에 자동으로 적용되는 준비
# 1) backend 폴더를 import 경로에 넣음 (어느 폴더에서 pytest를 실행해도 database, api 등을 찾게)
# 2) 바깥 인터넷 접속 금지 (국토부·카카오·GitHub에 실제로 요청하지 않게, 내 컴퓨터 안 주소만 허용)
# 3) PC의 진짜 DB(backend/rhc_database.db)가 시험 전후로 그대로인지 확인

import socket
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

REAL_DB = BACKEND / "rhc_database.db"
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """시험 중 바깥 주소로 연결하려 하면 바로 오류 (가짜로 바꾸는 걸 잊은 시험을 잡아냄)"""
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and host not in LOCAL_HOSTS:
            raise RuntimeError(f"시험 중 바깥 네트워크 접속 금지: {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)


def file_state(path):
    return (path.stat().st_size, path.stat().st_mtime_ns) if path.exists() else None


@pytest.fixture(autouse=True, scope="session")
def real_db_untouched():
    """시험을 모두 마친 뒤 진짜 DB의 크기·수정 시각이 처음과 같아야 함 (없던 파일이 생겨도 실패)"""
    before = file_state(REAL_DB)
    yield
    assert file_state(REAL_DB) == before, "시험이 진짜 DB(backend/rhc_database.db)를 건드렸습니다"
