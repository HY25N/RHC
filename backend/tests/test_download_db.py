# download_db.py 시험: 정상 받기, GitHub처럼 주소 이동(302), 잘못된 파일·중간 끊김이면 옛 DB 유지, 명령어 동작
# 실제 GitHub 대신 이 컴퓨터 안(127.0.0.1)에 작은 가짜 파일 서버를 띄워서 받음

import runpy
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import database
import download_db
from helpers import BACKEND, make_db, q


def break_buildings(path):
    """건물 표만 깨진 DB: 거래는 셀 수 있지만 건물을 찾으면 오류가 남"""
    data = bytearray(make_db(path, 3))
    size, root = q(path, "PRAGMA page_size")[0][0], q(path, "SELECT rootpage FROM sqlite_master WHERE name = 'buildings'")[0][0]
    data[(root - 1) * size:root * size] = b"\xff" * size
    return bytes(data)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """가짜 파일 서버. /good.db(거래 3건), /v0.db·/v3.db(옛 구조 버전), /empty.db(거래 0건), /page.html(오류 페이지), /broken.db(깨진 파일), /half.db(건물 표만 깨짐),
    /redirect(→ /good.db), /cut(절반만 보내고 끊음), 그 밖은 404"""
    d = tmp_path_factory.mktemp("srv")
    files = {"/good.db": make_db(d / "good.db", 3), "/v0.db": make_db(d / "v0.db", 1, version=0),
             "/v3.db": make_db(d / "v3.db", 1, version=3),
             "/empty.db": make_db(d / "empty.db", 0), "/half.db": break_buildings(d / "half.db"),
             "/page.html": b"<html>Not Found</html>", "/broken.db": b"SQLite format 3\x00" + b"\x00garbage" * 50}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/good.db")
                self.end_headers()
                return
            if self.path == "/cut":
                body = files["/good.db"]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:len(body) // 2])
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            body = files.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Not Found")
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def count(db):
    return q(db, "SELECT COUNT(*) FROM deals")[0][0]


# ---------- download_db() 함수 ----------

def test_good_download(server, tmp_path):
    db = tmp_path / "rhc_deals.db"
    assert download_db.download_db(server + "/good.db", db) == 3
    assert count(db) == 3
    assert not (tmp_path / "rhc_deals.db.download").exists()      # 임시 파일이 남지 않음


def test_follows_redirect_like_github(server, tmp_path):
    assert download_db.download_db(server + "/redirect", tmp_path / "x.db") == 3


@pytest.mark.parametrize("path,word", [("/nope.db", "404"), ("/page.html", "SQLite 파일이 아닙니다"),
                                       ("/broken.db", "DB를 읽지 못했습니다"), ("/v0.db", "구조 버전이 0"),
                                       ("/v3.db", "구조 버전이 3"), ("/empty.db", "거래가 없습니다"), ("/half.db", "DB가 깨졌습니다")],
                         ids=["404", "html", "broken", "v0", "v3", "empty", "half"])
def test_bad_files_keep_old_db(server, tmp_path, path, word):
    db = tmp_path / "rhc_deals.db"
    old = make_db(db, 5)
    with pytest.raises(Exception) as e:
        download_db.download_db(server + path, db)
    assert word in str(e.value)
    assert db.read_bytes() == old                                     # 옛 DB 그대로
    assert not (tmp_path / "rhc_deals.db.download").exists()


def test_cut_in_middle_keeps_old_db(server, tmp_path):
    db = tmp_path / "rhc_deals.db"
    old = make_db(db, 5)
    with pytest.raises((download_db.requests.RequestException, ValueError)):
        download_db.download_db(server + "/cut", db)
    assert db.read_bytes() == old
    assert not (tmp_path / "rhc_deals.db.download").exists()


def test_default_url():
    assert download_db.DEFAULT_DB_URL == "https://github.com/HY25N/RHC/releases/download/data/rhc_deals.db"


# ---------- python download_db.py 명령 ----------

def run_script(monkeypatch, db, url, argv=()):
    """download_db.py를 명령어로 실행한 것처럼 돌림. DB 경로는 db, 받을 주소는 RHC_DB_URL로. 종료 코드를 돌려줌"""
    monkeypatch.setattr(database, "DB_PATH", db)
    monkeypatch.setenv("RHC_DB_URL", url)
    monkeypatch.setattr(sys, "argv", ["download_db.py", *argv])
    try:
        runpy.run_path(str(BACKEND / "download_db.py"), run_name="__main__")
    except SystemExit as e:
        return e.code
    return 0                                                          # 끝까지 실행 = 정상 종료


def test_script_downloads_when_missing(monkeypatch, server, tmp_path, capsys):
    db = tmp_path / "rhc_deals.db"
    assert run_script(monkeypatch, db, server + "/redirect") == 0
    assert "DB 받기 완료: 거래 3건" in capsys.readouterr().out
    assert count(db) == 3


def test_script_skips_when_exists(monkeypatch, server, tmp_path, capsys):
    db = tmp_path / "rhc_deals.db"
    old = make_db(db, 5)
    assert run_script(monkeypatch, db, server + "/good.db") == 0
    assert "이미 있어서" in capsys.readouterr().out
    assert db.read_bytes() == old


def test_script_force_replaces(monkeypatch, server, tmp_path):
    db = tmp_path / "rhc_deals.db"
    make_db(db, 5)
    assert run_script(monkeypatch, db, server + "/good.db", ["--force"]) == 0
    assert count(db) == 3


def test_script_fail_exit_1(monkeypatch, server, tmp_path, capsys):
    db = tmp_path / "rhc_deals.db"
    assert run_script(monkeypatch, db, server + "/nope.db") == 1
    assert "DB 받기 실패" in capsys.readouterr().out
    assert not db.exists()
