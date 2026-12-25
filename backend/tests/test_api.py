# api.py 시험: 화면(/)·계산 함수 파일(/rhc_calc.js) 제공(브라우저 캐시 끄기), /health·/regions, 건물 검색(집 종류, 동·지번, 지역 이름), 거래 10,000건 제한·압축·계약 구분·집 종류, /data-info(한 번만 세기), CORS, DB 경로, DB가 없을 때 503
# 진짜 DB 대신 시험마다 임시 DB를 만들어 api.DB_PATH를 바꿔 끼움

import re
import sqlite3
from datetime import datetime
from typing import get_args

import pytest
from fastapi.testclient import TestClient

import api
import database
import kakao_geocoder
import molit_parser
from helpers import BACKEND, deal, make_db

BIG = dict(region_code="11110", house_type="아파트", dong="무악동", jibun="89", building_name="큰단지")


@pytest.fixture
def client_with(tmp_path, monkeypatch):
    """거래 n건이 든 임시 DB로 서버를 준비하는 함수를 돌려줌"""
    def make(n):
        db = tmp_path / "d.db"
        database.init_db(db)
        database.save_deals([deal(building_name="큰단지", deal_day=1 + i % 28, deposit=1000 + i) for i in range(n)], db)
        monkeypatch.setattr(api, "DB_PATH", db)
        return TestClient(api.app)
    return make


@pytest.fixture
def client(tmp_path, monkeypatch):
    """DB가 없는 상태의 서버 (DB가 필요 없는 주소 시험용)"""
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "none.db")
    return TestClient(api.app)


# ---------- 화면과 기본 주소 ----------

def test_index_serves_calculator_html(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.content == (BACKEND.parent / "frontend" / "rhc_calculator.html").read_bytes()


def test_index_is_gzipped_when_asked(client):
    r = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"


def test_health_and_regions(client):
    assert client.get("/health").json() == {"status": "ok"}
    regions = client.get("/regions").json()
    assert len(regions) == 256 and regions[0] == {"code": "11110", "sido": "서울", "name": "종로구"}
    assert {"code": "41135", "sido": "경기", "name": "성남시 분당구"} in regions
    assert {"code": "36110", "sido": "세종", "name": ""} in regions


def test_index_hidden_from_docs(client):
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_frontend_path_independent_of_cwd():
    assert api.FRONTEND_FILE.is_absolute() and api.FRONTEND_FILE.exists()


def test_frontend_api_base_switches_by_port():
    # Live Server(5500)로 열면 로컬 서버(8000)에, 서버가 보낸 화면이면 같은 주소에 요청
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "const API_BASE = location.port === '5500' ? 'http://127.0.0.1:8000' : '';" in html


def test_calc_js_served(client):
    # 화면이 쓰는 계산 함수 파일도 같은 서버가 내보냄 (배포 주소에서 계산기가 멈추지 않게)
    r = client.get("/rhc_calc.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.content == (BACKEND.parent / "frontend" / "rhc_calc.js").read_bytes()


def test_calc_js_hidden_from_docs(client):
    assert "/rhc_calc.js" not in client.get("/openapi.json").json()["paths"]


def test_screen_files_not_cached(client):
    # 배포 직후 브라우저가 옛 화면을 보여 주지 않게, 화면 파일 두 개는 매번 서버에 확인하게 함
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/rhc_calc.js").headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path, status", [("/", 200), ("/rhc_calc.js", 200), ("/health", 200), ("/deals", 422), ("/nowhere", 404)])
def test_security_headers(client, path, status):
    # 화면·데이터·오류 응답 모두에 붙어야 함
    r = client.get(path)
    assert r.status_code == status
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_html_loads_calc_js():
    # 화면 파일이 계산 함수 파일을 불러오는 줄 (주소가 바뀌면 /rhc_calc.js 와 함께 고쳐야 함)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert '<script src="rhc_calc.js"></script>' in html


def test_html_does_not_redeclare_calc_names():
    # 화면과 rhc_calc.js 는 같은 전역에서 돌아서, 같은 이름을 또 선언하면 화면 스크립트 전체가 멈춤 (SyntaxError)
    js = api.CALC_FILE.read_text(encoding="utf-8")
    names = re.search(r"module\.exports = \{(.*?)\}", js, re.S).group(1)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for name in re.findall(r"\w+", names):
        assert not re.search(rf"\b(const|let|var|function)\s+{name}\b", html), name


def test_html_has_contract_toggle():
    # 매물 A·B 마다 신규/갱신 버튼이 있고, 거래 거르기는 rhc_calc.js 함수를 씀
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for p in "AB":
        assert f'id="kindRow{p}"' in html and f'id="kind{p}"' in html
    for name in ("startPick", "dealsFor", "areaList", "kindForArea", "otherKind"):
        assert f"{name}(" in html


def test_html_has_three_region_boxes():
    # 지역 칸은 매물마다 늘 셋: 시·도 → 시·군·구 → 구. 지역 이름은 화면에 적어 두지 않고 /regions 에서 받음
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for p in "AB":
        boxes = [html.index(f'<select class="search gu" id="{k}{p}"') for k in ("sd", "ct", "gu", "ht")]
        assert boxes == sorted(boxes) and boxes[-1] < html.index(f'id="q{p}"')
        for k in ("ct", "gu"):                                          # 앞 칸을 고르기 전에는 꺼져 있음
            assert " disabled>" in re.search(rf'<select[^>]*id="{k}{p}"[^>]*>', html).group()
    assert "/regions`" in html and "서울 전체" not in html and "gu_name" not in html


def test_html_shows_data_info():
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert 'id="dataInfo"' in html and "${API_BASE}/data-info" in html


def test_html_calls_location():
    # 건물을 고르면 화면이 /location 으로 위치를 받아 옴 (검색 결과의 좌표는 쓰지 않음)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "/location?" in html


def test_html_finds_address():
    # 건물 검색칸에서 집 주소로 위치 찾기. 화면의 후보 최대 개수는 서버와 같아야 함
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "/address?" in html and "📍 이 주소로 찾기" in html
    assert f"const MAX_ADDRESSES = {kakao_geocoder.HOME_RESULTS};" in html
    assert f"const MAX_WORKPLACES = {kakao_geocoder.WORK_ADDRESSES};" in html


def test_html_does_not_stop_at_capital_area():
    # v1.13.0부터 전국. 수도권만 된다는 안내가 남아 있지 않고, 통근 시간에 무엇이 빠졌는지 적혀 있음
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "수도권" not in html and "만 고를 수 있어요" not in html
    assert "KTX 등 기차와 고속버스 제외(시외버스는 일부만 나오고, 버스가 드문 곳은 실제로 더 걸릴 수 있음)" in html


def test_html_has_no_example_place():
    # 안내에 특정 장소를 예시로 두지 않음 (넣는 모양만 알려 줌)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    hints = re.findall(r'<input[^>]*class="search[^>]*placeholder="([^"]*)"', html)
    assert hints == ["주소·역·회사 이름", "건물명, 동·번지, 도로명 주소", "건물명, 동·번지, 도로명 주소"]


def test_html_search_boxes_stop_at_100():
    # 서버가 검색어를 100글자까지만 받으므로 화면에서도 더 못 넣음
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    boxes = re.findall(r'<input[^>]*type="search"[^>]*>', html)
    assert len(boxes) == 3 and all('maxlength="100"' in box for box in boxes)


def test_html_shows_server_message_when_limit_is_used_up():
    # 하루 횟수를 다 쓰면(429) 직장 찾기와 주소로 찾기 모두 서버의 안내 글자를 보여 줌 ('서버에 연결하지 못했습니다'가 아니라)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert html.count("[404, 429, 502].includes(res.status)") == 2


def test_html_has_no_words_for_developers():
    # 이용자가 할 수 없는 일(서버 켜기, 키 확인)은 화면에 띄우지 않고 주석에만 적음
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    shown = re.sub(r"<!--.*?-->|/\*.*?\*/|//[^\n]*", "", html, flags=re.S)      # 주석을 뺀 나머지
    for word in ("uvicorn", "backend", "서버 상태", "JavaScript 키", "도메인"):
        assert word not in shown


def test_html_choosing_stops_waiting_search():
    # 검색어를 치자마자 목록을 누르면, 0.3초 뒤에 시작하려던 검색을 그만둠 (그대로 두면 '거래로 채움' 안내가 지워짐)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for name in ("choose(b)", "chooseAddress(r)", "clearHome()"):
        start = html.index(f"  function {name} {{")
        assert "clearTimeout(timer);\n    lastQuery = '';" in html[start:start + 200], name


def test_html_tells_blank_commute_from_zero():
    # 통근 시간 빈칸은 0분이 아니라 '아직 모름'으로 계산 함수에 알려 줌 (0을 넣으면 넣은 것으로 봄). 판정 규칙은 rhc_calc.js
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "noCommute: $('t' + p).value === ''," in html


def test_html_sends_workplace_in_body():
    # 직장과 기준 위치는 주소창이 아니라 본문으로 (서버 접속 기록에 안 남게)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "/geocode`, {" in html and "/geocode?" not in html
    assert "body: JSON.stringify({ query, ...near })" in html


def test_html_map_menu():
    # 지도 우클릭 메뉴: 좌표 → 주소는 카카오 SDK 의 services 로 바로 물음 (좌표를 우리 서버로 보내지 않음)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert re.search(r'dapi\.kakao\.com/v2/maps/sdk\.js\?appkey=\w+&libraries=services"', html)
    menu = html[html.index('id="mapMenu"'):html.index('id="mapMsg"')]
    assert re.findall(r'data-pick="(\w)">([^<]+)<', menu) == [("W", "직장으로"), ("A", "매물 A로"), ("B", "매물 B로")]
    assert "sameLot(" in html and "placeFromAddress(" in html


def test_html_pins_can_be_removed():
    # 고른 것 취소: 매물 A·B 와 직장 이름표는 모두 makePin 으로 만들어 ✕ 가 달림
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert html.count("= makePin(") == 2 and html.count("className = 'pin ") == 1
    assert "clearHome" in html and "clearWorkplace" in html


def test_html_desktop_layout():
    # 데스크탑 배치: 왼쪽(.side) = 지도·판정·결과 카드, 오른쪽(.inputs-col) = 내 조건·매물 A·B
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    side = html.index('<aside class="side">')
    inputs = html.index('<div class="inputs-col">')
    assert side < inputs
    for id_ in ("map", "verdict", "cardA", "cardB"):
        assert side < html.index(f'id="{id_}"') < inputs, id_
    for id_ in ("inc", "work", "dA", "dB"):
        assert inputs < html.index(f'id="{id_}"'), id_
    assert "grid-template: subgrid" in html and "'--row'" in html       # 매물 A·B 의 같은 칸은 같은 높이에
    assert 'rel="icon" href="data:image/svg+xml,' in html                # 탭 아이콘 (따로 요청하지 않게 파일 안에)
    assert "new ResizeObserver" in html                                 # 지도 칸 크기가 바뀌면 지도가 다시 잼


def test_html_ids_used_by_script_exist():
    # 칸을 옮기다 id 를 빠뜨리면 그 칸을 쓰는 스크립트가 멈춤: $('글자') 로 부르는 id 는 모두 화면에 있어야 함
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    used = set(re.findall(r"\$\('([A-Za-z]+)'\)", html))
    used |= {f"{name}{p}" for name in re.findall(r"\$\('([A-Za-z]+)' \+ p\)", html) for p in "AB"}
    assert used and not (used - ids), sorted(used - ids)


def test_html_listing_inputs_start_empty():
    # 매물 칸은 예시 값 없이 빈칸 + 회색 예시 글자(placeholder)로 시작 (대출 비율·금리는 보통 값 그대로)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for p in "AB":
        for k in "ndarmutf":
            tag = re.search(rf'<input[^>]*\bid="{k}{p}"[^>]*>', html).group(0)
            assert "value=" not in tag and "placeholder=" in tag, tag
        for k in "ly":
            assert re.search(rf'<input[^>]*\bid="{k}{p}"[^>]*value="', html), k + p


def test_html_search_lists_float():
    # 검색 목록은 아래 칸을 밀어내지 않고 검색칸 위에 떠서 펼쳐짐
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    rule = re.search(r"\.results \{[^}]*\}", html).group(0)
    assert "position: absolute" in rule


def test_html_area_filled_like_area_select():
    # 거래로 채우는 전용 면적은 면적 선택칸과 같은 규칙(areaKey, 1㎡ 단위 반올림): 85㎡ 를 골랐는데 84.97 이 보이지 않게
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "$('qm' + p).value = areaKey(d);" in html


def test_html_credits_kakao_search():
    # 카카오 안내대로 화면에 출처 표시 (주소·장소 검색 + 대중교통·도보 경로는 카카오맵, 자가용 경로는 카카오모빌리티)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "주소·장소 검색, 대중교통·도보 경로: 카카오맵 오픈 API · 자가용 경로: 카카오모빌리티" in html


def test_html_calls_route_with_post():
    # 화면이 /route 로 통근 경로를 받아 옴. 좌표는 주소창이 아니라 본문(POST)으로
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert "/route`" in html and "method: 'POST'" in html
    assert "/route?" not in html


# ---------- 검색·거래 목록 ----------

def test_buildings_reads_db_path(tmp_path, monkeypatch):
    db = tmp_path / "a.db"
    database.init_db(db)
    database.save_deals([deal(building_name="자이테스트", deal_month=12)], db)
    monkeypatch.setattr(api, "DB_PATH", db)
    r = TestClient(api.app).get("/buildings", params={"q": "자이"})
    assert [b["building_name"] for b in r.json()] == ["자이테스트"]


def test_buildings_has_no_coordinates(tmp_path, monkeypatch):
    # 좌표는 /buildings 로 보내지 않음 (화면이 고를 때 /location 으로 받음)
    db = tmp_path / "a.db"
    database.init_db(db)
    database.save_deals([deal(building_name="자이테스트", deal_month=12)], db)
    monkeypatch.setattr(api, "DB_PATH", db)
    [b] = TestClient(api.app).get("/buildings", params={"q": "자이"}).json()
    assert set(b) == {"region_code", "house_type", "dong", "jibun", "building_name", "deal_count", "region"}


def test_buildings_special_chars_are_plain_letters(tmp_path, monkeypatch):
    # 검색어의 %·_ 는 '아무 글자'가 아니라 글자 그대로 찾음 (예전에는 % 하나로 모든 건물이 나옴)
    db = tmp_path / "s.db"
    database.init_db(db)
    names = ["래미안", "A_B타워", "100%아파트", "느낌표!빌", "AxB타워"]
    database.save_deals([deal(building_name=n) for n in names], db)
    monkeypatch.setattr(api, "DB_PATH", db)
    c = TestClient(api.app)
    found = lambda q: sorted(b["building_name"] for b in c.get("/buildings", params={"q": q}).json())
    assert found("%") == ["100%아파트"]
    assert found("_") == ["A_B타워"]
    assert found("A_B") == ["A_B타워"]          # 예전에는 AxB타워도 나옴
    assert found("!") == ["느낌표!빌"]
    assert found("래미") == ["래미안"]          # 보통 검색은 그대로


@pytest.fixture
def search(tmp_path, monkeypatch):
    """거래 목록으로 임시 DB를 만들고 /buildings 를 부르는 함수를 돌려줌: search(거래들) → find(q=…, …)"""
    def make(deals):
        db = tmp_path / "f.db"
        database.init_db(db)
        database.save_deals(deals, db)
        monkeypatch.setattr(api, "DB_PATH", db)
        c = TestClient(api.app)

        def find(**params):
            res = c.get("/buildings", params=params)
            assert res.status_code == 200
            return [(b["building_name"], b["house_type"], b["jibun"]) for b in res.json()]
        return find
    return make


def test_house_types_same_as_collection():
    # 서버가 받는 집 종류 = 수집하는 집 종류 (한쪽만 고치는 실수 방지)
    assert list(get_args(api.HouseType)) == list(molit_parser.HOUSE_TYPES)


def test_same_name_and_jibun_split_by_house_type(search):
    # 구·동·지번·이름이 모두 같은 오피스텔과 아파트 (12-22 측정: 297곳) → 따로 두 줄, 거래도 따로
    same = dict(building_name="버넷하임1", dong="숭인동", jibun="1421")
    find = search([deal(**same, house_type="아파트", deposit=50000), deal(**same, house_type="오피스텔", deposit=1000),
                   deal(**same, house_type="오피스텔", deposit=2000)])
    assert sorted(find(q="버넷")) == [("버넷하임1", "아파트", "1421"), ("버넷하임1", "오피스텔", "1421")]
    assert find(q="버넷", house_type="오피스텔") == [("버넷하임1", "오피스텔", "1421")]
    c = TestClient(api.app)
    deposits = lambda kind: sorted(d["deposit"] for d in c.get(
        "/deals", params=dict(region_code="11110", house_type=kind, **same)).json())
    assert deposits("아파트") == [50000]
    assert deposits("오피스텔") == [1000, 2000]


def test_house_type_checked(client):
    no_type = {k: v for k, v in BIG.items() if k != "house_type"}
    assert client.get("/deals", params=no_type).status_code == 422            # 빠뜨리면 거래가 섞이므로 꼭 있어야 함
    assert client.get("/deals", params={**BIG, "house_type": "원룸"}).status_code == 422
    assert client.get("/buildings", params={"q": "자이", "house_type": "원룸"}).status_code == 422


VILLAS = [deal(house_type="연립다세대", region_code="11500", dong=dong, jibun=jibun, building_name=name) for dong, jibun, name in [
    ("화곡동", "70-2", "(70-2)"), ("화곡동", "70-21", "현대빌라"), ("화곡동", "170-2", "(170-2)"),
    ("등촌동", "70-2", "그린빌"), ("화곡동", "5", "우성 1차"),
    ("화곡동", "270-2", "동산빌라")]]          # 지번은 앞에서부터 맞춤 → '70-2' 로 찾으면 안 나옴


@pytest.mark.parametrize("q, expected", [
    ("화곡동 70-2", ["(70-2)", "(170-2)", "현대빌라"]),      # 지번이 딱 맞는 건물이 맨 앞
    ("화곡동 현대", ["현대빌라"]),                            # 동 + 이름
    ("현대 화곡", ["현대빌라"]),                              # 순서가 바뀌어도, 동 이름을 덜 쳐도
    ("강서구 화곡동 5", ["우성 1차"]),                        # 화면에 보이는 주소를 그대로 쳐도 (구 이름)
    ("우성 1차", ["우성 1차"]),                               # 띄어쓰기가 든 이름
    ("우성1차", ["우성 1차"]),                                # 붙여 쳐도 찾음
    ("  현대  ", ["현대빌라"]),
    ("종로구 현대", []),
    ("화곡동 없는집", []),                                    # 모든 낱말이 맞아야 함
    ("   ", []),
])
def test_search_by_dong_and_jibun(search, q, expected):
    assert [name for name, _, _ in search(VILLAS)(q=q)] == expected


JAI = [deal(region_code=code, dong=dong, jibun=str(i), building_name=name) for i, (code, dong, name) in enumerate([
    ("11680", "개포동", "개포자이"), ("41135", "정자동", "분당자이"), ("41131", "신흥동", "산성역자이"), ("41117", "이의동", "광교자이"),
    ("28185", "송도동", "송도자이"), ("41131", "태평동", "수정빌라"), ("11500", "화곡동", "수정빌라")], 1)]


@pytest.mark.parametrize("params, expected", [
    ({"q": "강남 자이"}, ["개포자이"]),
    ({"q": "성남 자이"}, ["분당자이", "산성역자이"]),
    ({"q": "경기도 자이"}, ["광교자이", "분당자이", "산성역자이"]),
    ({"q": "분당 자이"}, ["분당자이"]),
    ({"q": "강남"}, []),                                                  # 하나만 치면 이름·동에서만
    ({"q": "강남 강남"}, []),                                             # 같은 낱말은 한 번만 찾음 (되풀이할수록 검색이 느려졌음)
    ({"q": "자이", "region_code": "41"}, ["광교자이", "분당자이", "산성역자이"]),
    ({"q": "자이", "region_code": "4113"}, ["분당자이", "산성역자이"]),   # 성남시 전체
    ({"q": "자이", "region_code": "41135"}, ["분당자이"]),
    ({"q": "강남 자이", "region_code": "41"}, []),
    ({"q": "자이", "region_code": "99999"}, []),
])
def test_search_by_region(search, params, expected):
    assert [name for name, _, _ in search(JAI)(**params)] == expected


NATION = [deal(region_code=code, dong=dong, jibun=str(i), building_name=name) for i, (code, dong, name) in enumerate([
    ("11140", "순화동", "덕수궁자이"), ("26110", "영주동", "부산항자이"), ("26350", "우동", "해운대자이"),
    ("41610", "경안동", "경안자이"), ("12240", "치평동", "상무자이"), ("12110", "상동", "목포자이"),
    ("36110", "어진동", "정부청사자이"), ("50110", "연동", "연동자이"), ("50130", "서귀동", "서귀포자이"), ("12110", "옥암동", "광주현대")], 1)]


@pytest.mark.parametrize("q, expected", [
    ("중구 자이", ["덕수궁자이", "부산항자이"]),                          # 이름이 같은 구는 여러 도시를 모두
    ("부산 중구 자이", ["부산항자이"]),
    ("광주 자이", ["경안자이", "상무자이"]),                              # 경기 광주시와 옛 광주광역시
    ("광주광역시 자이", ["상무자이"]),
    ("전라남도 자이", ["목포자이"]),
    ("전남광주 자이", ["목포자이", "상무자이"]),
    ("전남 광주 자이", ["목포자이", "상무자이"]),                         # 띄어 쳐도 같은 곳. 따로 보면 시·군이면서 구인 곳이라 하나도 안 나옴
    ("전남  광주시 서구 자이", ["상무자이"]), ("전남 광주현대", ["광주현대"]),
    ("제주시 자이", ["연동자이"]), ("제주 자이", ["서귀포자이", "연동자이"]),
    ("세종시", ["정부청사자이"]), ("세종", []),
])
def test_search_by_region_nationwide(search, q, expected):
    assert [name for name, _, _ in search(NATION)(q=q)] == expected


def test_search_result_has_region_name(search):
    search(JAI)
    [b] = TestClient(api.app).get("/buildings", params={"q": "분당 자이"}).json()
    assert b["region"] == "경기 성남시 분당구"


def test_building_name_comes_before_region(search):
    # '수정 빌라': 이름이 수정빌라인 곳이 모두 먼저, 성남시 수정구의 다른 빌라는 그다음
    rows = [*JAI, deal(region_code="41131", dong="태평동", jibun="99", building_name="가나빌라")]
    assert [name for name, _, _ in search(rows)(q="수정 빌라")] == ["수정빌라", "수정빌라", "가나빌라"]


def test_name_matches_come_before_dong_matches(search):
    # '신사' 를 치면 이름이 신사인 건물이 먼저, 신사동에 있는 건물은 그 뒤 (50개 제한에 이름이 밀려나지 않게). 이름의 띄어쓰기는 안 봄
    find = search([deal(dong="신사동", jibun=str(i), building_name=f"가나{i:02d}") for i in range(60)]
                  + [deal(dong="무악동", jibun="1", building_name="하늘신사"), deal(dong="무악동", jibun="2", building_name="하늘 신 사옥")])
    names = [n for n, _, _ in find(q="신사")]
    assert len(names) == 50 and names[:3] == ["하늘 신 사옥", "하늘신사", "가나00"]


def test_same_name_and_dong_order(search):
    # 이름과 동까지 같으면 구 → 집 종류 → 지번 순서 (검색할 때마다 순서가 바뀌지 않게)
    same = dict(building_name="현대", dong="신사동")
    order = [dict(region_code="11380", house_type="연립다세대", jibun="1"), dict(region_code="11680", house_type="아파트", jibun="10"),
             dict(region_code="11680", house_type="아파트", jibun="2"), dict(region_code="11680", house_type="연립다세대", jibun="1")]
    find = search([deal(**same, **o) for o in order[::-1]])
    assert find(q="현대") == [("현대", o["house_type"], o["jibun"]) for o in order]


def test_building_deal_count(tmp_path, monkeypatch):
    # 거래 수는 건물마다. 거래가 모두 지워진 건물은 '거래 0건'으로 남지 않고 검색에서 빠짐
    db = tmp_path / "c.db"
    database.init_db(db)
    database.save_deals([deal(building_name="가현대", deposit=n) for n in (1000, 2000, 3000)]
                        + [deal(building_name="나현대", deal_year=2025)], db)
    monkeypatch.setattr(api, "DB_PATH", db)
    count = lambda: {b["building_name"]: b["deal_count"] for b in TestClient(api.app).get("/buildings", params={"q": "현대"}).json()}
    assert count() == {"가현대": 3, "나현대": 1}
    database.delete_old_deals("202601", db)
    assert count() == {"가현대": 3}


def test_dong_and_jibun_special_chars_are_plain_letters(search):
    find = search(VILLAS)
    assert find(q="%") == [] and find(q="_") == [] and find(q="화곡동 7_") == []


def test_too_long_query_rejected(client):
    assert client.get("/buildings", params={"q": "가 " * 60}).status_code == 422


def test_html_has_house_type_select():
    # 매물 A·B 마다 집 종류 선택칸이 있고, 값은 서버가 받는 집 종류와 같음 (전체는 빈 값)
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    for p in "AB":
        select = re.search(rf'<select class="search gu" id="ht{p}".*?</select>', html, re.S).group()
        assert re.findall(r'<option value="(.*?)">', select) == ["", *get_args(api.HouseType)]
    assert "params.set('house_type', type)" in html      # 고른 종류를 /buildings 로 보냄
    assert "`${b.house_type} · ${placeOf(b)}" in html    # 검색 결과에 집 종류를 보여 줌


def test_html_uses_label_and_months_ago():
    # 화면에 보이는 건물 이름은 모두 buildingLabel 을 거치고(이름이 지번뿐이면 '화곡동 70-2'), 채운 계약이 몇 개월 전인지 늘 보여 줌
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    assert html.count("buildingLabel(b)") == 5            # 검색 목록, 이름 칸, 불러오는 중, 선택 안내, 지도 이름표
    assert html.count("b.building_name") == 2             # 서버로 보내는 값(/location, /deals)만 원래 이름
    assert "monthsAgoText(d.deal_year, d.deal_month)" in html


def test_html_sends_house_type_to_deals():
    html = api.FRONTEND_FILE.read_text(encoding="utf-8")
    fill = html[html.index("async function fillFromDeals"):html.index("${API_BASE}/deals?")]
    assert "house_type: b.house_type" in fill


def test_deals_has_contract_type(client_with):
    r = client_with(1).get("/deals", params=BIG)
    assert set(r.json()[0]) == {"deal_type", "deposit", "monthly_rent", "exclusive_area", "floor",
                                "deal_year", "deal_month", "deal_day", "contract_type"}
    assert r.json()[0]["contract_type"] == "신규"


@pytest.fixture
def deals_of(tmp_path, monkeypatch):
    """거래 목록으로 임시 DB를 만들고, 건물 '큰단지'의 /deals 응답을 돌려주는 함수"""
    def make(deals):
        db = tmp_path / "o.db"
        database.init_db(db)
        database.save_deals([deal(building_name="큰단지", **d) for d in deals], db)
        monkeypatch.setattr(api, "DB_PATH", db)
        return TestClient(api.app).get("/deals", params=BIG).json()
    return make


def test_deals_values(deals_of):
    # DB에는 숫자로 줄여 저장해도, 응답은 화면이 쓰는 모양 그대로 (층은 글자, 날짜는 세 칸, 전세/월세·계약 구분은 글자)
    got = deals_of([dict(monthly_rent=0, deposit=30000, exclusive_area=84.9712, deal_day=5, floor="-1", contract_type="갱신"),
                    dict(monthly_rent=70, deposit=2000, exclusive_area=59.0, deal_day=4, floor="15", contract_type="")])
    assert got == [
        {"deal_type": "전세", "deposit": 30000, "monthly_rent": 0, "exclusive_area": 84.9712, "floor": "-1",
         "deal_year": 2026, "deal_month": 11, "deal_day": 5, "contract_type": "갱신"},
        {"deal_type": "월세", "deposit": 2000, "monthly_rent": 70, "exclusive_area": 59.0, "floor": "15",
         "deal_year": 2026, "deal_month": 11, "deal_day": 4, "contract_type": ""}]


def test_same_day_deals_order(deals_of):
    # 화면은 맨 앞 거래로 값을 채움. 최신 계약일이 먼저이고, 같은 날이면 월세가 큰 것 → 보증금이 큰 것
    # → 면적이 큰 것 → 층이 높은 것 (층은 숫자로 비교: 10층이 9층보다 앞)
    order = [dict(deal_day=2, monthly_rent=0, deposit=100),
             dict(monthly_rent=160, deposit=55000),
             dict(monthly_rent=0, deposit=100000),
             dict(monthly_rent=0, deposit=40000, exclusive_area=84.9),
             dict(monthly_rent=0, deposit=40000, floor="10"),
             dict(monthly_rent=0, deposit=40000, floor="9")]
    got = deals_of(order[::-1])
    assert [(d["deal_day"], d["monthly_rent"], d["deposit"], d["exclusive_area"], d["floor"]) for d in got] == [
        (2, 0, 100, 59.9, "3"), (1, 160, 55000, 59.9, "3"), (1, 0, 100000, 59.9, "3"),
        (1, 0, 40000, 84.9, "3"), (1, 0, 40000, 59.9, "10"), (1, 0, 40000, 59.9, "9")]


# ---------- 데이터 기준일 (/data-info) ----------

def test_data_info(tmp_path, monkeypatch):
    db = tmp_path / "d.db"
    database.init_db(db)
    database.save_deals([deal(deal_month=12, deal_day=12), deal(deal_year=2027, deal_month=1, deal_day=5),
                         deal(deal_month=9, deal_day=30)], db)
    database.mark_collected(db)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE meta SET value = '2026-12-14 16:30:00' WHERE key = 'collected_at'")   # DB에는 UTC로 저장됨
    conn.commit()
    conn.close()
    monkeypatch.setattr(api, "DB_PATH", db)
    r = TestClient(api.app).get("/data-info")
    assert r.status_code == 200
    assert r.json() == {"collected_at": "2026-12-15", "latest_deal": "2027-01-05", "deal_count": 3}   # 한국 시간 다음 날 01:30, 달·날 두 자리


def test_data_info_empty_db(tmp_path, monkeypatch):
    db = tmp_path / "d.db"
    database.init_db(db)
    monkeypatch.setattr(api, "DB_PATH", db)
    assert TestClient(api.app).get("/data-info").json() == {"collected_at": None, "latest_deal": None, "deal_count": 0}


def test_data_info_counts_once_until_file_changes(tmp_path, monkeypatch):
    # 화면을 열 때마다 거래를 모두 세면 배포 서버에서 1초 가까이 걸림 → 한 번만 세고 기억함. DB 파일이 바뀌면 다시 셈
    db = tmp_path / "d.db"
    make_db(db, 3)
    monkeypatch.setattr(api, "DB_PATH", db)
    opened, connect = [], api.get_connection
    monkeypatch.setattr(api, "get_connection", lambda: opened.append(1) or connect())
    ask = lambda: TestClient(api.app).get("/data-info").json()["deal_count"]
    assert [ask(), ask(), len(opened)] == [3, 3, 1]
    database.save_deals([deal(building_name="새로 수집한 거래")], db)              # 서버를 켜 둔 채 수집함
    assert [ask(), ask(), len(opened)] == [4, 4, 2]


def test_deals_up_to_10000(client_with):
    r = client_with(10100).get("/deals", params=BIG)
    assert r.status_code == 200 and len(r.json()) == 10000


def test_1445_all_returned_and_gzipped(client_with):
    r = client_with(1445).get("/deals", params=BIG, headers={"Accept-Encoding": "gzip"})
    assert len(r.json()) == 1445
    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) < len(r.content) / 5     # 압축으로 1/5 이하


def test_small_response_not_gzipped_and_cors_ok(client_with):
    c = client_with(1)
    r = c.get("/health", headers={"Accept-Encoding": "gzip", "Origin": "http://127.0.0.1:5500"})
    assert "content-encoding" not in r.headers
    assert r.headers["access-control-allow-origin"] == "http://127.0.0.1:5500"
    r = c.get("/regions", headers={"Accept-Encoding": "gzip", "Origin": "http://localhost:5500"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5500" and len(r.json()) == 256


# ---------- DB 파일이 없을 때 ----------

def test_503_when_db_missing(client, tmp_path):
    r = client.get("/buildings", params={"q": "자이"})
    assert r.status_code == 503 and "download_db.py" in r.json()["detail"]
    assert client.get("/deals", params=BIG).status_code == 503
    assert client.get("/data-info").status_code == 503
    assert not (tmp_path / "none.db").exists()                       # 빈 DB 파일을 만들지 않음
    assert client.get("/health").status_code == 200 and client.get("/").status_code == 200


# ---------- 직장 찾기 (/geocode): 카카오 대신 가짜 find_workplace ----------

GANGNAM = {"name": "강남역 2호선", "address": "서울 강남구 강남대로 396", "category": "지하철역",
           "latitude": 37.498, "longitude": 127.028, "approx": False}


def test_geocode_returns_results(client, monkeypatch):
    asked = []
    monkeypatch.setattr(api, "find_workplace", lambda q, near: asked.append((q, near)) or [GANGNAM])
    r = client.post("/geocode", json={"query": "  강남역 "})
    assert r.status_code == 200
    assert r.json() == {"results": [GANGNAM]}
    assert client.post("/geocode", json={"query": "강남역", "near": {"latitude": 37.36, "longitude": 127.1}}).status_code == 200
    assert asked == [("강남역", None), ("강남역", (37.36, 127.1))]    # 앞뒤 빈칸은 떼고 찾음


def test_geocode_near_region(client, monkeypatch):
    # 매물이 아직 없으면 고른 지역의 한가운데가 기준. 모르는 지역 번호면 기준 없이 찾음
    asked, regions = [], []
    monkeypatch.setattr(api, "find_workplace", lambda q, near: asked.append(near) or [GANGNAM])
    monkeypatch.setattr(api, "region_center", lambda name: regions.append(name) or (37.42, 127.12))
    for code in ("4113", "41135", "99999"):
        assert client.post("/geocode", json={"query": "강남역", "region_code": code}).status_code == 200
    assert regions == ["경기 성남시", "경기 성남시 분당구"]
    assert asked == [(37.42, 127.12), (37.42, 127.12), None]
    # 기준 위치를 직접 주면 그것이 먼저
    client.post("/geocode", json={"query": "강남역", "region_code": "4113", "near": {"latitude": 37.5, "longitude": 127.0}})
    assert asked[-1] == (37.5, 127.0) and len(regions) == 2


def test_geocode_does_not_put_place_in_address_bar(client, monkeypatch, caplog):
    # 주소창(GET)으로 받으면 직장·기준 위치가 서버 접속 기록에 남음 → POST 만. 오류 기록에도 안 남김
    assert client.get("/geocode", params={"address": "강남역"}).status_code == 405
    monkeypatch.setattr(api, "find_workplace", lambda q, near: (_ for _ in ()).throw(api.KakaoRequestError("Status Code 500")))
    client.post("/geocode", json={"query": "강남역", "near": {"latitude": 37.3612, "longitude": 127.1034}})
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "Status Code 500" in caplog.text and not re.search("37.3612|127.1034|강남역", caplog.text)


def test_geocode_404_when_nothing_found(client, monkeypatch):
    monkeypatch.setattr(api, "find_workplace", lambda q, near: [])
    r = client.post("/geocode", json={"query": "없는곳"})
    assert r.status_code == 404
    assert r.json()["detail"] == "찾지 못했습니다. 주소, 역 이름, 회사 이름으로 입력해 보세요."


def test_geocode_404_for_blank_without_asking_kakao(client, monkeypatch):
    for name in ("find_workplace", "region_center"):
        monkeypatch.setattr(api, name, lambda *a: pytest.fail("빈칸인데 카카오에 물어봄"))
    assert client.post("/geocode", json={"query": "   ", "region_code": "41135"}).status_code == 404


def test_geocode_too_long_without_asking_kakao(client, monkeypatch):
    # 아주 긴 글자를 카카오에 그대로 보내지 않음 (/address 와 같은 100글자)
    asked = []
    monkeypatch.setattr(api, "find_workplace", lambda q, near: asked.append(q) or [GANGNAM])
    assert client.post("/geocode", json={"query": "가" * 101}).status_code == 422 and asked == []
    assert client.post("/geocode", json={"query": "가" * 100}).status_code == 200


@pytest.mark.parametrize("name", ["find_workplace", "region_center"])
def test_geocode_502_when_kakao_fails(client, monkeypatch, name):
    def boom(*args):
        raise api.KakaoRequestError("Status Code 500")
    monkeypatch.setattr(api, "find_workplace", lambda q, near: [GANGNAM])
    monkeypatch.setattr(api, "region_center", lambda region: (37.42, 127.12))
    monkeypatch.setattr(api, name, boom)                               # 둘 중 하나만 실패하게
    r = client.post("/geocode", json={"query": "강남역", "region_code": "41135"})
    assert r.status_code == 502
    assert r.json()["detail"] == "주소 검색 서비스에 연결하지 못했습니다. 잠시 후 다시 시도하세요."


# ---------- 집 주소 찾기 (/address): 카카오 대신 가짜 find_home, DB는 안 씀 ----------

HOME = {"name": "화곡동 409-136", "address": "서울 강서구 화곡동 409-136", "latitude": 37.54, "longitude": 126.84, "lot": None}


def test_address_returns_results(client, monkeypatch):
    asked = []
    monkeypatch.setattr(api, "find_home", lambda q, region: asked.append((q, region)) or [HOME])
    r = client.get("/address", params={"q": " 화곡동 409-136 "})
    assert r.status_code == 200 and r.json() == {"results": [HOME]}
    assert client.get("/address", params={"q": "화곡동 409-136", "region_code": "11500"}).status_code == 200
    assert client.get("/address", params={"q": "정자동 6", "region_code": "4113"}).status_code == 200
    assert asked == [("화곡동 409-136", ""), ("화곡동 409-136", "서울 강서구"), ("정자동 6", "경기 성남시")]     # 앞뒤 빈칸은 떼고, 지역 번호는 이름으로


def test_address_404_when_nothing_found(client, monkeypatch):
    monkeypatch.setattr(api, "find_home", lambda q, gu: [])
    r = client.get("/address", params={"q": "화곡로 100"})
    assert r.status_code == 404
    assert r.json()["detail"] == "주소를 찾지 못했습니다. 동과 번지나 도로명 주소로 입력해 보세요."


def test_address_without_asking_kakao(client, monkeypatch):
    monkeypatch.setattr(api, "find_home", lambda q, gu: pytest.fail("카카오에 물어봄"))
    assert client.get("/address", params={"q": "   "}).status_code == 404                                 # 빈칸
    assert client.get("/address", params={"q": "화곡동 1", "region_code": "99999"}).status_code == 404    # 모르는 구
    assert client.get("/address", params={"q": "가" * 101}).status_code == 422                            # 너무 긴 검색어


def test_address_502_without_kakao_body_in_log(client, monkeypatch, caplog):
    def boom(q, gu):
        raise api.KakaoRequestError("Status Code 500: 카카오 응답 본문")
    monkeypatch.setattr(api, "find_home", boom)
    r = client.get("/address", params={"q": "화곡동 1"})
    assert r.status_code == 502
    assert r.json()["detail"] == "주소 검색 서비스에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "Status Code 500" in caplog.text and "본문" not in caplog.text


# ---------- 건물 위치 (/location): 카카오에서 실시간으로, DB는 안 씀 ----------

LOC = dict(region_code="11380", dong="역촌동", jibun="2-100", building_name="라움")


def test_location_ok(client, monkeypatch):
    got = []
    monkeypatch.setattr(api, "find_building_location", lambda *a: got.append(a) or (37.6, 126.9))
    r = client.get("/location", params=LOC)
    assert r.status_code == 200
    assert r.json() == {"latitude": 37.6, "longitude": 126.9}
    assert got == [("11380", "역촌동", "2-100", "라움")]


def test_location_404(client, monkeypatch):
    monkeypatch.setattr(api, "find_building_location", lambda *a: None)
    r = client.get("/location", params=LOC)
    assert r.status_code == 404
    assert r.json()["detail"] == "건물 위치를 찾지 못했습니다."


def test_location_502(client, monkeypatch, caplog):
    def boom(*a):
        raise api.KakaoRequestError("Status Code 500")
    monkeypatch.setattr(api, "find_building_location", boom)
    r = client.get("/location", params=LOC)
    assert r.status_code == 502
    assert r.json()["detail"] == "주소 검색 서비스에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "/location 카카오 오류" in caplog.text and "역촌동" not in caplog.text                  # 고른 집은 서버 로그에 남지 않음


@pytest.mark.parametrize("name", ["dong", "jibun", "building_name"])
def test_location_too_long_without_asking_kakao(client, monkeypatch, name):
    monkeypatch.setattr(api, "find_building_location", lambda *a: pytest.fail("카카오에 물어봄"))
    assert client.get("/location", params={**LOC, name: "가" * 101}).status_code == 422


def test_location_does_not_touch_db(client, monkeypatch):
    # client 는 DB 파일이 없는 서버: /location 은 DB를 열지 않으므로 그래도 200
    monkeypatch.setattr(api, "find_building_location", lambda *a: (37.6, 126.9))
    assert client.get("/location", params={**LOC, "jibun": ""}).status_code == 200   # 지번이 빈 건물도 받음


# ---------- 통근 경로 (POST /route): 카카오 대신 가짜 find_…_routes, DB는 안 씀 ----------

ROUTE_BODY = {"start": {"latitude": 37.5, "longitude": 126.9}, "end": {"latitude": 37.56, "longitude": 126.97}}
ONE_ROUTE = {"minutes": 33, "ride_minutes": 20, "walk_minutes": 13, "summary": "1호선", "fare": 1550, "fare_max": None}


def test_route_ok(client, monkeypatch):
    got = []
    monkeypatch.setattr(api, "find_transit_routes", lambda *a: got.append(a) or [ONE_ROUTE])
    r = client.post("/route", json=ROUTE_BODY)
    assert r.status_code == 200
    assert r.json() == {"routes": [ONE_ROUTE], "departure": None}      # 출발 시각은 자가용만
    assert got == [(37.5, 126.9, 37.56, 126.97)]                       # 출발(건물) 위도·경도, 도착(직장) 위도·경도 순서


def test_route_walk_mode(client, monkeypatch):
    got = []
    monkeypatch.setattr(api, "find_transit_routes", lambda *a: pytest.fail("도보인데 대중교통을 물어봄"))
    monkeypatch.setattr(api, "find_walk_routes", lambda *a: got.append(a) or [ONE_ROUTE])
    r = client.post("/route", json={**ROUTE_BODY, "mode": "walk"})
    assert r.status_code == 200 and r.json() == {"routes": [ONE_ROUTE], "departure": None}
    assert got == [(37.5, 126.9, 37.56, 126.97)]


def test_route_car_mode_sends_departure(client, monkeypatch):
    got = []
    departure = datetime(2026, 12, 22, 8, 0)
    monkeypatch.setattr(api, "next_workday_8am", lambda now: departure)
    monkeypatch.setattr(api, "find_car_routes", lambda *a: got.append(a) or [ONE_ROUTE])
    r = client.post("/route", json={**ROUTE_BODY, "mode": "car"})
    assert r.status_code == 200 and r.json() == {"routes": [ONE_ROUTE], "departure": "2026-12-22T08:00"}
    assert got == [(37.5, 126.9, 37.56, 126.97, departure)]            # 화면에 보여 주는 시각 = 카카오에 물어본 시각


def test_route_404_when_empty(client, monkeypatch):
    monkeypatch.setattr(api, "find_transit_routes", lambda *a: [])
    r = client.post("/route", json=ROUTE_BODY)
    assert r.status_code == 404
    assert r.json()["detail"] == "경로를 찾지 못했습니다."


def test_route_429(client, monkeypatch):
    def quota(*a):
        raise api.KakaoQuotaError("Status Code 429")
    monkeypatch.setattr(api, "find_transit_routes", quota)
    r = client.post("/route", json=ROUTE_BODY)
    assert r.status_code == 429
    assert r.json()["detail"] == "오늘 경로 조회 한도를 다 썼습니다. 직선거리로 추정합니다."


def test_route_502_and_no_coordinates_in_log(client, monkeypatch, caplog):
    def boom(*a):
        raise api.KakaoRequestError("Status Code 500")
    monkeypatch.setattr(api, "find_transit_routes", boom)
    r = client.post("/route", json={"start": {"latitude": 37.5123, "longitude": 126.9123},
                                    "end": {"latitude": 37.56, "longitude": 126.97}})
    assert r.status_code == 502
    assert r.json()["detail"] == "경로 서비스에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "/route 카카오 오류" in caplog.text and "126.9123" not in caplog.text and "37.5123" not in caplog.text   # 서버 로그에 좌표가 남지 않음


@pytest.mark.parametrize("body", [
    {"start": {"latitude": 40.0, "longitude": 126.9}, "end": ROUTE_BODY["end"]},     # 위도 범위 밖 (33~39)
    {"start": {"latitude": 37.5, "longitude": 140.0}, "end": ROUTE_BODY["end"]},     # 경도 범위 밖 (124~132)
    {"start": {"latitude": 37.5}, "end": ROUTE_BODY["end"]},                          # 칸 빠짐
    {"start": ROUTE_BODY["start"]},
    {**ROUTE_BODY, "mode": "bicycle"},                                                # 모르는 통근 수단
])
def test_route_422_bad_body(client, monkeypatch, body):
    monkeypatch.setattr(api, "find_transit_routes", lambda *a: pytest.fail("잘못된 요청인데 카카오에 물어봄"))
    assert client.post("/route", json=body).status_code == 422


def test_route_get_not_allowed(client):
    # 좌표를 주소창(GET)으로 받지 않음: 접속 기록에 좌표가 남기 때문
    assert client.get("/route", params={"start_lat": 37.5}).status_code == 405


def test_route_cors_preflight_post(client):
    # 개발 화면(5500)은 JSON 본문 POST라 브라우저가 먼저 OPTIONS로 물어봄
    r = client.options("/route", headers={"Origin": "http://127.0.0.1:5500", "Access-Control-Request-Method": "POST",
                                          "Access-Control-Request-Headers": "content-type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://127.0.0.1:5500"
    assert "POST" in r.headers["access-control-allow-methods"]


def test_route_does_not_touch_db(client, monkeypatch):
    # client 는 DB 파일이 없는 서버: /route 는 DB를 열지 않으므로 그래도 200
    monkeypatch.setattr(api, "find_transit_routes", lambda *a: [ONE_ROUTE])
    assert client.post("/route", json=ROUTE_BODY).status_code == 200
