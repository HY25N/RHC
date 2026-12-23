# guard.py 테스트: 접속 기록에 검색어·집 주소가 안 남는지, 한 사람이 하루에 카카오를 부르는 횟수 제한, 배포 서버에서 /docs 끄기
# 그리고 카카오가 느릴 때도 서버가 살아 있다고 답하는지
# 카카오는 부르지 않음(가짜 함수). 접속 기록과 느릴 때는 진짜 uvicorn 을 내 컴퓨터 안에서만 잠깐 켜서 확인

import logging
import runpy
import threading
import time
from datetime import date, datetime, timezone

import pytest
import requests
import uvicorn
from fastapi.testclient import TestClient

import api
import guard
from helpers import BACKEND


# ---------- 진짜 서버 ----------

@pytest.fixture
def server_url(tmp_path, monkeypatch):
    """진짜 서버를 내 컴퓨터 안에서 켜고 주소를 돌려줌 (port=0: 빈 포트를 골라 씀)"""
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "none.db")
    server = uvicorn.Server(uvicorn.Config(api.app, port=0, log_config=None))
    thread = threading.Thread(target=server.run)
    thread.start()
    for _ in range(500):
        if server.started:
            break
        time.sleep(0.01)
    assert server.started, "서버가 5초 안에 켜지지 않음"
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()


def ask(method, url, **kwargs):
    with requests.Session() as session:
        session.trust_env = False                              # 컴퓨터에 프록시 설정이 있어도 바로 연결
        return session.request(method, url, **kwargs)


def test_access_log_has_no_search_words(server_url, monkeypatch, caplog):
    # 접속 기록에는 접속한 사람의 IP 가 같이 적히므로, 주소 뒤의 '?…'(검색어·집 주소)는 남기지 않음
    monkeypatch.setattr(api, "find_home", lambda q, region: [])
    caplog.set_level(logging.INFO, logger="uvicorn.access")
    ask("GET", server_url + "/address", params={"q": "house 409-136"})
    ask("GET", server_url + "/buildings", params={"q": "house 409-136"})
    assert '"GET /address HTTP/1.1" 404' in caplog.text        # 어디를 불렀고 어떻게 됐는지는 그대로 남음
    assert '"GET /buildings HTTP/1.1" 503' in caplog.text
    assert "409-136" not in caplog.text


def test_health_answers_while_kakao_is_slow(server_url, monkeypatch):
    # 서버는 한꺼번에 40명까지 처리함. 40명이 카카오를 기다리는 동안에도 /health 는 바로 답해야 함 (답이 없으면 Render 가 서버를 껐다 켬)
    waiting, answered = threading.Semaphore(0), threading.Event()

    def slow(*args):
        waiting.release()
        answered.wait(10)

    monkeypatch.setattr(api, "find_workplace", slow)
    people = [threading.Thread(target=ask, args=("POST", server_url + "/geocode"), kwargs={"json": {"query": "강남역"}})
              for _ in range(45)]
    for person in people:
        person.start()
    try:
        assert all(waiting.acquire(timeout=5) for _ in range(40))
        assert ask("GET", server_url + "/health", timeout=2).json() == {"status": "ok"}
    finally:
        answered.set()
        for person in people:
            person.join()


# ---------- 한 사람의 하루 횟수 ----------

SEOUL, BUNDANG = {"latitude": 37.57, "longitude": 126.97}, {"latitude": 37.36, "longitude": 127.1}
KAKAO_CALLS = [                                                # 카카오를 부르는 주소 네 곳
    ("POST", "/geocode", {"json": {"query": "강남역"}}),
    ("GET", "/address", {"params": {"q": "화곡동 409-136"}}),
    ("GET", "/location", {"params": {"region_code": "41135", "dong": "정자동", "jibun": "6", "building_name": "파크뷰"}}),
    ("POST", "/route", {"json": {"start": BUNDANG, "end": SEOUL}}),
]


@pytest.fixture
def client(monkeypatch):
    """카카오를 부르는 함수를 모두 '못 찾음'(404)으로 바꾼 서버. 하루 횟수는 3번으로 줄임"""
    for name in ("find_workplace", "find_home", "find_building_location", "find_transit_routes"):
        monkeypatch.setattr(api, name, lambda *args: None)
    monkeypatch.setattr(guard, "DAILY_LIMIT", 3)
    monkeypatch.setattr(guard, "used", {"day": None, "count": {}})
    return TestClient(api.app)


def statuses(client, call, ip, times):
    method, path, values = call
    headers = {"CF-Connecting-IP": ip} if ip else {}
    return [client.request(method, path, headers=headers, **values).status_code for _ in range(times)]


@pytest.mark.parametrize("call", KAKAO_CALLS, ids=lambda call: call[1])
def test_one_person_cannot_use_up_kakao(client, call):
    assert statuses(client, call, "1.1.1.1", 4) == [404, 404, 404, 429]
    assert statuses(client, call, "2.2.2.2", 1) == [404]       # 다른 사람은 그대로 쓸 수 있음


def test_each_address_is_counted_separately(client):
    # 경로를 다 썼어도 건물 위치와 직장은 찾을 수 있음
    assert statuses(client, KAKAO_CALLS[3], "1.1.1.1", 4)[-1] == 429
    assert statuses(client, KAKAO_CALLS[0], "1.1.1.1", 1) == [404]


def test_limit_tells_when_to_come_back(client):
    statuses(client, KAKAO_CALLS[1], "1.1.1.1", 3)
    r = client.get("/address", params={"q": "화곡동 1"}, headers={"CF-Connecting-IP": "1.1.1.1"})
    assert r.json()["detail"] == "오늘 찾을 수 있는 횟수를 다 썼어요. 내일 다시 이용해 주세요."


def test_limit_starts_over_next_day(client, monkeypatch):
    monkeypatch.setattr(guard, "korean_date", lambda now: date(2026, 12, 23))
    assert statuses(client, KAKAO_CALLS[1], "1.1.1.1", 4)[-1] == 429
    monkeypatch.setattr(guard, "korean_date", lambda now: date(2026, 12, 24))
    assert statuses(client, KAKAO_CALLS[1], "1.1.1.1", 1) == [404]
    assert list(guard.used["count"].values()) == [1]           # 어제 것은 메모리에서도 지움


@pytest.mark.parametrize("hour,minute,day", [(14, 59, 23), (15, 0, 24)])
def test_day_changes_at_korean_midnight(hour, minute, day):
    # 배포 서버 시계는 UTC, 카카오 한도는 한국 시간 하루 단위
    assert guard.korean_date(datetime(2026, 12, 23, hour, minute, tzinfo=timezone.utc)) == date(2026, 12, day)


def test_server_on_pc_is_not_limited(client):
    # PC 에서 켠 서버 앞에는 Cloudflare 가 없어 누가 부르는지 모름 → 세지 않음
    assert statuses(client, KAKAO_CALLS[1], None, 10) == [404] * 10


def test_pages_without_kakao_are_not_limited(client):
    assert statuses(client, ("GET", "/regions", {}), "1.1.1.1", 10) == [200] * 10


# ---------- /docs ----------

@pytest.mark.parametrize("on_render,status", [(False, 200), (True, 404)])
def test_docs_only_on_pc(monkeypatch, on_render, status):
    # 배포 서버에서는 아무나 /docs 에서 카카오를 불러 볼 수 없게 끔. RENDER 는 Render 가 넣어 주는 환경 변수
    monkeypatch.setenv("RENDER", "true") if on_render else monkeypatch.delenv("RENDER", raising=False)
    client = TestClient(runpy.run_path(str(BACKEND / "api.py"))["app"])      # api.py 를 처음부터 다시 실행한 새 서버
    assert {client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")} == {status}
    assert client.get("/health").status_code == 200
