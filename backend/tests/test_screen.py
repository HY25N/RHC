# 화면 시험: 진짜 브라우저(크롬, 없으면 엣지)로 열어 사람처럼 고르고 누른 뒤, 보이는 값과 배치가 맞는지 봄
# 서버는 진짜 코드(api.app)에 작은 가짜 DB, 카카오는 가짜 답과 가짜 지도(fake_kakao_map.js) → 키·인터넷·포트가 필요 없음

import json
import re
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error, expect, sync_playwright

import api
import database
from helpers import deal
from kakao_geocoder import KakaoQuotaError, KakaoRequestError

SITE = "http://rhc.test"                                  # 진짜로 있는 주소가 아님. 모든 요청을 아래 answer 가 대신 받음
FAKE_MAP = (Path(__file__).parent / "fake_kakao_map.js").read_text(encoding="utf-8")

SKY = dict(building_name="하늘아파트", dong="무악동", jibun="89", exclusive_area=59.9)
SEA = dict(building_name="바다 오피스텔", house_type="오피스텔", region_code="41135", dong="정자동", jibun="5", exclusive_area=25.2)
DEALS = [
    deal(**SKY, deal_month=12, deposit=10000, monthly_rent=80),
    deal(**SKY, deal_month=11, deposit=9000, monthly_rent=70, contract_type="갱신"),
    deal(**SKY, deal_month=9, deposit=5000, monthly_rent=100),
    deal(**SKY, deal_month=10, deposit=50000, monthly_rent=0),
    deal(**SEA, deal_month=12, deposit=1000, monthly_rent=60),
    deal(building_name="파도아파트", region_code="26350", dong="우동", jibun="1", deposit=2000),
]
SPOTS = {"하늘아파트": (37.57, 126.96), "바다 오피스텔": (37.36, 127.11), "파도아파트": (35.16, 129.16)}
WORK = dict(name="우리회사", address="서울 중구 태평로1가 31", category="회사", latitude=37.566, longitude=126.978, approx=False)
HOUSE = dict(name="무악동 7", address="서울 종로구 무악동 7", latitude=37.57, longitude=126.95, lot=None)


def route(minutes, fare, name="1호선", **kw):
    """가짜 경로: name 을 타고, 6분은 걸음"""
    line = dict(walk=False, points=[[37.57, 126.961], [37.566, 126.977]])
    return dict(dict(minutes=minutes, rides=[dict(name=name, minutes=minutes - 6)], walk_minutes=6, fare=fare, fare_max=None,
                     distance=9000, toll=None, lines=[line]), **kw)


TWO_ROUTES = [route(20, 1650), route(26, 1500, "버스 470")]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        for channel in ("chrome", "msedge"):
            try:
                browser = p.chromium.launch(channel=channel)
                break
            except Error:                                 # 그 브라우저가 이 컴퓨터에 없음
                continue
        else:
            pytest.fail("화면 시험에는 크롬이나 엣지가 필요합니다.")
        yield browser
        browser.close()


@pytest.fixture
def page(browser, tmp_path, monkeypatch):
    """화면을 연 브라우저 탭. 시험이 끝나면 화면에서 난 오류가 없었는지도 봄"""
    db = tmp_path / "s.db"
    database.init_db(db)
    database.save_deals(DEALS, db)
    database.mark_collected(db)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "find_building_location", lambda code, dong, jibun, name: SPOTS.get(name, SPOTS["하늘아파트"]))
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [WORK])
    monkeypatch.setattr(api, "find_home", lambda query, region: [HOUSE])
    monkeypatch.setattr(api, "region_center", lambda region: None)
    monkeypatch.setattr(api, "find_transit_routes", lambda lat, *rest: [route(20, 1650) if lat > 37.5 else route(50, 2800)])
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [])
    server = TestClient(api.app)

    def answer(asked):
        url, request = asked.request.url, asked.request
        if url.startswith(SITE):
            r = server.request(request.method, url[len(SITE):], content=request.post_data, headers={"Content-Type": "application/json"})
            asked.fulfill(status=r.status_code, body=r.content, content_type=r.headers["content-type"])
        elif "dapi.kakao.com" in url:
            asked.fulfill(body=FAKE_MAP, content_type="text/javascript")
        else:
            asked.abort()                                 # 글꼴 같은 바깥 주소

    tab = browser.new_page(viewport={"width": 1536, "height": 730})
    errors = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    tab.route("**/*", answer)
    tab.set_default_timeout(5000)
    tab.goto(SITE + "/")
    yield tab
    tab.close()
    assert errors == []


def finder(page, k):
    """집 k('A'·'B')를 찾는 칸과 목록. 처음 화면이면 그 칸, 결과 화면이면 '집 바꾸기'를 엶"""
    if page.is_visible(".form"):
        return page.locator(f"#f{k}"), page.locator(f'.field[data-f="{k}"] .pop')
    row = page.locator(f'[data-p="find"][data-k="{k}"]')
    if row.get_attribute("aria-expanded") != "true":
        row.click()
    return page.locator("#panel .find"), page.locator("#panel")


def pick(page, k, word):
    """집 k 의 찾는 칸에 word 를 치고 목록의 첫 건물을 고름"""
    box, found = finder(page, k)
    box.fill(word)
    found.locator("li button", has_text=word[:2]).first.click()


def pick_work(page):
    if page.is_visible(".form"):
        page.fill("#fW", "우리회사")
        page.press("#fW", "Enter")
        expect(page.locator("#fW")).to_have_value(re.compile("^우리회사|^서울"))
        expect(page.locator('.field[data-f="W"] .pop')).to_have_count(0)      # 결과가 하나면 바로 고름
    else:
        page.click('[data-p="work"]')
        page.fill("#panel .find", "우리회사")
        page.press("#panel .find", "Enter")
        expect(page.locator("#panel")).to_be_hidden()


def money(page, k):
    """집 k 의 [보증금, 월세] 칸"""
    return [page.input_value(f"#{key}{k}") for key in ("deposit", "rent")]


def commute(page, k):
    """집 k 의 '통근'을 열어 [편도 분, 월 교통비]를 읽음 (열린 채로 둠)"""
    row = page.locator(f'[data-p="way"][data-k="{k}"]')
    if row.get_attribute("aria-expanded") != "true":
        row.click()
    return [page.input_value("#min"), page.input_value("#fare")]


# ---------- 배치: 한 화면에 다 들어오고, 무엇을 열어도 밀리지 않음 ----------

HEIGHTS = [680, 730, 768, 800, 850, 900, 950, 1000]
ROWS = [("work", None), ("cond", None)] + [(p, k) for k in "AB" for p in ("find", "deal", "way", "loan")]
# 페이지가 스크롤되거나, 상자 밖으로 나가거나, 잘리거나, 두 줄이 된 글자를 찾음. 목록(.scroll) 안과 지도 이름표는 뺌
BAD_SPOTS = """() => {
    const bad = new Set(), page = document.documentElement;
    if (page.scrollHeight > innerHeight + 1) bad.add('세로 스크롤 ' + (page.scrollHeight - innerHeight));
    if (page.scrollWidth > innerWidth + 1) bad.add('가로 스크롤');
    for (const e of document.querySelectorAll('.page *')) {
        if (!e.getClientRects().length || e.closest('svg, #map') || ['OPTION', 'H1'].includes(e.tagName)) continue;
        const style = getComputedStyle(e), r = e.getBoundingClientRect(), name = `${e.id || e.className || e.tagName} '${e.textContent.trim().slice(0, 20)}'`;
        if (!e.closest('.scroll') && (r.bottom > innerHeight + 1 || r.right > innerWidth + 1 || r.left < -1)) bad.add('화면 밖 ' + name);
        const box = style.display !== 'inline' && e.clientHeight && !['INPUT', 'SELECT'].includes(e.tagName);
        if (box && !e.classList.contains('scroll') && e.scrollHeight > e.clientHeight + 2) bad.add('세로로 넘침 ' + name);
        if (box && !e.classList.contains('cut') && e.scrollWidth > e.clientWidth + 1) bad.add('가로로 넘침 ' + name);
        const text = [...e.childNodes].find(n => n.nodeType === 3 && n.textContent.trim());
        if (text) {
            const range = document.createRange();
            range.selectNodeContents(text);
            if (new Set([...range.getClientRects()].map(x => Math.round(x.top))).size > 1) bad.add('두 줄 ' + name);
        }
    }
    return [...bad]; }"""
BOXES = """() => ['#homeA', '#homeB', '.sum'].map(s => { const r = document.querySelector(s).getBoundingClientRect();
    return [r.x, r.y, r.width, r.height].map(Math.round); })"""


def two_homes(page):
    """집 두 곳과 직장을 골라 결과 화면으로"""
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#wayB")).to_have_text("대중교통 50분")


def check_windows(page, width):
    """폭 하나에서 높이마다, 줄을 하나씩 열어 가며 봄 → 문제가 있는 곳 목록"""
    page.add_style_tag(content="* { transition: none !important; }")
    bad, still = [], {}
    for p, k in [("", None)] + ROWS:
        if p:
            page.click(f'[data-p="{p}"]' + (f'[data-k="{k}"]' if k else ""))
            expect(page.locator("#panel")).to_be_visible()
        for height in HEIGHTS:
            page.set_viewport_size({"width": width, "height": height})
            bad += [(p, k, height, spot) for spot in page.evaluate(BAD_SPOTS)]
            boxes = page.evaluate(BOXES)
            if boxes != still.setdefault(height, boxes):
                bad.append((p, k, height, "밀림"))
    return bad


@pytest.mark.parametrize("width", [1200, 1280, 1366, 1440, 1536, 1600, 1680, 1792, 1920])
def test_fits_every_window(page, width):
    # 창 72가지(폭 9 × 높이 8)에서 처음 화면과, 줄 10개를 하나씩 연 결과 화면이 스크롤 없이 들어오고 A·B·결과가 제자리에 있음
    for height in HEIGHTS:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate(BAD_SPOTS) == [], height
    page.click("#condBtn")                                # 처음 화면에서 조건을 펼쳐도 한 화면
    for more in (False, True):                            # 접힌 채로도, '더 보기'를 눌러도
        if more:
            page.click("#startCond .more button")
        for height in HEIGHTS:
            page.set_viewport_size({"width": width, "height": height})
            assert page.evaluate(BAD_SPOTS) == [], ("조건", more, height)
    page.select_option("#startCond .wfh select", "3")     # 가장 긴 글자: 재택근무를 고르고, 접힌 값도 바꿔서 펼쳐진 채로 봄
    page.select_option('#startCond select[aria-label="시간 가치"]', "100")
    two_homes(page)
    assert check_windows(page, width) == []


def test_long_name_is_cut(page):
    # 건물 이름이 아주 길어도 말줄임으로 자르고 배치는 그대로
    name = "가" * 60
    database.save_deals([deal(building_name=name)], api.DB_PATH)
    pick_work(page)
    pick(page, "A", "가가")
    pick(page, "B", "바다")
    expect(page.locator("#nameA")).to_have_text(name)
    expect(page.locator("#wayB")).to_have_text("대중교통 50분")
    assert check_windows(page, 1200) == []


# ---------- 집 찾기 ----------

def test_two_homes_open_result(page):
    # 직장과 집 두 곳을 고르면 결과 화면으로. 금액은 README 의 계산식으로 손으로 계산한 값
    expect(page.locator(".sum")).to_be_hidden()
    two_homes(page)
    expect(page.locator(".form")).to_be_hidden()
    expect(page.locator("#say")).to_have_text("B가 월 16.6만원 유리해요")
    expect(page.locator("#bars strong")).to_have_text(["125.7만원", "109.1만원"])
    assert money(page, "A") == ["10,000", "80"] and money(page, "B") == ["1,000", "60"]


def test_search_waits_until_typing_stops(page):
    # 글자마다 묻지 않고, 0.3초 멈추면 한 번만 물어봄
    asked = []
    page.on("request", lambda r: "/buildings?" in r.url and asked.append(unquote(r.url)))
    page.click("#fA")
    page.keyboard.type("하늘아파", delay=40)
    expect(page.locator(".field .pop li")).to_have_count(1)
    assert len(asked) == 1 and "q=하늘아파" in asked[0]


def test_filters_narrow_search(page):
    # 지역이나 종류를 바꾸면 바로 다시 찾음. 구가 있는 시는 '전체'도 고를 수 있음
    database.save_deals([deal(building_name="바다빌라", house_type="연립다세대")], api.DB_PATH)
    page.fill("#fA", "바다")
    rows = page.locator(".field .pop li")
    expect(rows).to_have_count(2)
    page.select_option('.field select[aria-label="시·도"]', "경기")
    expect(rows).to_have_count(1)
    with page.expect_request(lambda r: "region_code=4113&" in r.url + "&"):
        page.select_option('.field select[aria-label="시·군·구"]', label="성남시 전체")
    with page.expect_request(lambda r: "region_code=41135" in r.url):
        page.select_option('.field select[aria-label="시·군·구"]', label="성남시 분당구")
    page.select_option('.field select[aria-label="집 종류"]', "아파트")
    expect(page.locator(".field .msg")).to_contain_text("찾는 건물이 없어요")


def test_filters_start_over_for_next_home(page):
    # A 를 찾을 때 고른 지역이 남아 B 를 못 찾는 일이 없게, 집을 고르면 지역과 종류를 처음으로 돌림
    page.fill("#fA", "하늘")
    page.select_option('.field select[aria-label="시·도"]', "서울")
    page.select_option('.field select[aria-label="집 종류"]', "아파트")
    page.click(".field .pop li button")
    page.fill("#fB", "바다")
    expect(page.locator('.field select[aria-label="시·도"]')).to_have_value("")
    expect(page.locator(".field .pop li")).to_have_count(1)


def test_sejong_has_no_city(page):
    page.fill("#fA", "하늘")
    page.select_option('.field select[aria-label="시·도"]', "세종")
    expect(page.locator('.field select[aria-label="시·군·구"]')).to_be_disabled()


def test_home_by_address(page):
    # 실거래에 없는 집: 주소로 고르고 금액을 직접 넣으면 결과까지 나옴
    pick_work(page)
    pick(page, "B", "바다")
    page.fill("#fA", "무악동 7")
    expect(page.locator(".field .msg")).to_have_text("이 주소로 고를 수 있어요.")
    page.click(".field .pop li button")
    expect(page.locator("#nameA")).to_have_text("무악동 7")
    expect(page.locator("#dealA")).to_have_text("없음")
    expect(page.locator("#say")).to_have_text("보증금과 월세를 넣어 주세요")
    page.fill("#depositA", "5000")
    page.fill("#rentA", "40")
    expect(page.locator("#say")).to_contain_text("유리해요")


def test_road_address_of_traded_building(page, monkeypatch):
    # 도로명 주소는 건물 목록에 안 나오지만, 그 번지에 거래가 있을 수 있음 → 거래가 없다고 말하지 않고, 고르면 건물이 있다고 알려 줌
    lot = dict(region="서울 종로구", dong="무악동", jibun="89")
    monkeypatch.setattr(api, "find_home", lambda query, region: [dict(HOUSE, name="통일로 12", address="서울 종로구 통일로 12", lot=lot)])
    page.fill("#fA", "통일로 12")
    expect(page.locator(".field .pop li")).to_have_count(1)
    assert "거래" not in page.inner_text(".field .msg")
    page.click(".field .pop li button")
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("건물 1곳 있음")


def test_house_type_for_multi_household(page, monkeypatch):
    # 다가구는 국토부 자료에 건물 이름과 번지가 없음 → 고르면 주소를 넣으라고 알려 주고, 건물 목록 대신 주소를 찾음
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/buildings" in r.url else None)
    message = page.locator(".field .msg")
    page.click("#fA")
    page.select_option('.field select[aria-label="집 종류"]', "다가구")
    expect(message).to_have_text("번지까지 주소를 넣어 주세요.")
    page.fill("#fA", "무악동")
    page.wait_for_timeout(400)
    expect(message).to_have_text("번지까지 주소를 넣어 주세요.")
    page.fill("#fA", "무악동 89")                        # 실거래 건물이 있는 번지여도 주소만 보여 줌
    expect(page.locator(".field .pop li")).to_have_text(["무악동 7서울 종로구 무악동 7"])
    monkeypatch.setattr(api, "find_home", lambda query, region: [])
    page.fill("#fA", "무악동 99999")
    expect(message).to_have_text("주소를 찾지 못했어요.")
    assert asked == []
    page.select_option('.field select[aria-label="집 종류"]', "")
    page.fill("#fA", "없는이름")
    expect(message).to_have_text("찾는 건물이 없어요. 번지까지 넣어 보세요.")


def town_home(page, monkeypatch, k="A", deals=None):
    """무악동의 단독·다가구 거래가 있을 때, 실거래 건물이 없는 번지를 집 k 로 고름"""
    room = dict(house_type="단독다가구", jibun="", building_name="", floor="", dong="무악동")
    database.save_deals([deal(**room, **d) for d in deals or [
        dict(exclusive_area=23.14, deposit=500, monthly_rent=45, deal_month=12), dict(exclusive_area=21, deposit=1000, monthly_rent=40, deal_month=11),
        dict(exclusive_area=35, deposit=2000, monthly_rent=60, deal_month=12, deal_day=2), dict(exclusive_area=28, deposit=7000, monthly_rent=0, deal_month=10),
        dict(exclusive_area=26, deposit=300, monthly_rent=38, deal_month=9, contract_type="갱신")]], api.DB_PATH)
    lot = dict(region="서울 종로구", dong="무악동", jibun="7")
    monkeypatch.setattr(api, "find_home", lambda query, region: [dict(HOUSE, lot=lot)])
    box, found = finder(page, k)
    box.fill("무악동 7")
    found.locator("li button").first.click()


def test_town_deals_of_multi_household(page, monkeypatch):
    # 다가구: 같은 동의 거래를 보여 주되 저절로 채우지 않음. 고르면 금액과 면적이 들어오고, 유형이나 면적을 바꿔도 고른 것이 그대로
    pick_work(page)
    town_home(page, monkeypatch)
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("같은 동 다가구 보기")
    assert money(page, "A") == ["", ""]
    expect(page.locator("#say")).to_have_text("보증금과 월세를 넣어 주세요")
    page.click('[data-p="deal"][data-k="A"]')
    panel = page.locator("#panel")
    expect(panel.locator(".town")).to_contain_text("같은 동의 단독·다가구 거래예요. 자료에 이름과 번지가 없어 어느 집인지는 알 수 없어요.")
    expect(panel.locator(".town")).to_contain_text("내 방과 크기가 비슷한 것을 고르세요. 아파트와 오피스텔은 건물 이름으로 찾으세요.")
    expect(panel.locator("th")).to_have_text(["계약일", "면적", "보증금", "월세"])
    expect(panel.locator('select[aria-label="면적"] option')).to_have_text(["20㎡대, 2건", "30㎡대, 1건"])
    expect(panel.locator("tbody tr")).to_have_text(["26.12.123㎡50045", "26.11.121㎡1,00040"])
    assert money(page, "A") == ["", ""] and panel.locator("tr.on").count() == 0
    panel.locator("tbody tr").nth(1).locator("button").click()
    assert money(page, "A") == ["1,000", "40"]
    expect(page.locator("#dealA")).to_have_text("같은 동 11.1 신규")
    expect(page.locator("#sizeA")).to_have_text("21㎡, 6.4평")
    expect(page.locator("#say")).to_contain_text("유리해요")
    panel.locator('button:has-text("전세")').click()
    panel.locator('button:has-text("월세")').click()
    panel.locator('button:has-text("갱신")').click()
    panel.locator('select[aria-label="면적"]').select_option("30")
    assert money(page, "A") == ["1,000", "40"]
    expect(page.locator("#dealA")).to_have_text("같은 동 11.1 신규")


def test_town_deals_go_away_with_the_home(page, monkeypatch):
    # 고른 다가구 거래도 다른 집으로 바꾸면 비워지고, 직접 넣은 값은 남음. 다시 동의 거래가 저절로 채워지지 않음
    pick_work(page)
    town_home(page, monkeypatch)
    pick(page, "B", "바다")
    page.fill("#mgmtA", "7")
    page.click('[data-p="deal"][data-k="A"]')
    page.locator("#panel tbody tr button").first.click()
    assert money(page, "A") == ["500", "45"]
    pick(page, "A", "하늘")
    expect(page.locator("#depositA")).to_have_value("10,000")
    expect(page.locator("#sizeA")).to_have_text("60㎡, 18.2평")
    page.click('[data-p="deal"][data-k="A"]')
    expect(page.locator("#panel th")).to_have_text(["계약일", "층", "보증금", "월세"])
    town_home(page, monkeypatch)
    expect(page.locator("#dealA")).to_have_text("같은 동 다가구 보기")
    assert money(page, "A") == ["", ""] and page.input_value("#mgmtA") == "7"


def test_building_on_the_lot_comes_first(page, monkeypatch):
    # 번지로 찾은 집이라도 그 번지에 실거래 건물이 있으면 동의 거래 대신 건물을 알려 줌
    monkeypatch.setattr(api, "find_home", lambda query, region: [dict(HOUSE, name="무악동 89", lot=dict(region="서울 종로구", dong="무악동", jibun="89"))])
    page.click("#fA")
    page.select_option('.field select[aria-label="집 종류"]', label="다가구")
    page.fill("#fA", "무악동 89")
    page.click(".field .pop li button")
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("건물 1곳 있음")


def test_town_deals_can_fail(page, monkeypatch):
    # 거래를 못 받으면 알리고, 다시 시도하면 나옴
    broken = []
    page.route("**/deals?*", lambda asked: (broken.append(1), asked.abort()) if len(broken) < 1 else asked.fallback())
    pick_work(page)
    town_home(page, monkeypatch)
    expect(page.locator("#nameA")).to_have_text("무악동 7")
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("불러오지 못함")
    page.click('[data-p="deal"][data-k="A"]')
    page.click('#panel button:has-text("다시 시도")')
    expect(page.locator("#dealA")).to_have_text("같은 동 다가구 보기")
    expect(page.locator("#panel tbody tr")).to_have_count(2)


@pytest.mark.parametrize("width", [1200, 1366, 1920])
def test_town_deals_fit(page, monkeypatch, width):
    pick_work(page)
    town_home(page, monkeypatch, deals=[dict(exclusive_area=20 + i / 10, deposit=12345, monthly_rent=100 + i, deal_month=12, deal_day=12) for i in range(40)]
              + [dict(exclusive_area=120, deposit=12345, monthly_rent=100, deal_month=12, contract_type="갱신")])
    pick(page, "B", "바다")
    page.click('[data-p="deal"][data-k="A"]')
    page.locator("#panel tbody tr button").first.click()
    page.click('[data-p="deal"][data-k="A"]')
    assert check_windows(page, width) == []


def test_many_addresses_are_listed(page, monkeypatch):
    monkeypatch.setattr(api, "find_home", lambda query, region: [dict(HOUSE, name=f"중앙로 {i}", address=f"서울 종로구 중앙로 {i}") for i in range(10)])
    page.fill("#fA", "중앙로 1")                              # 건물이 없으면 누르지 않아도 주소가 나옴
    expect(page.locator(".field .pop li")).to_have_count(10)
    page.click(".field .pop li >> nth=3")
    expect(page.locator("#fA")).to_have_value("중앙로 3")


def test_address_shows_buildings_on_that_lot(page, monkeypatch):
    # 고른 주소의 번지에 실거래 건물이 있으면 '거래' 줄에서 알려 주고, 고르면 금액까지 채움
    monkeypatch.setattr(api, "find_home", lambda query, region: [dict(HOUSE, lot=dict(region="서울 종로구", dong="무악동", jibun="89"))])
    pick(page, "B", "바다")
    page.fill("#fA", "통일로 7")
    page.click(".field .pop li button")
    expect(page.locator("#dealA")).to_have_text("건물 1곳 있음")
    page.click('[data-p="deal"][data-k="A"]')
    page.click("#panel li button")
    expect(page.locator("#nameA")).to_have_text("하늘아파트")
    expect(page.locator("#depositA")).to_have_value("10,000")


def test_late_answers_are_dropped(page):
    # 앞에 고른 집의 거래가 늦게 와도 지금 집을 덮지 않음. 늦게 온 검색 답도 목록을 다시 열지 않음
    pick(page, "B", "바다")
    late = []
    page.route("**/deals?*", late.append)
    pick(page, "A", "하늘")
    expect(page.locator("#nameA")).to_have_text("하늘아파트")
    page.wait_for_timeout(50)
    page.unroute("**/deals?*")
    pick(page, "A", "파도")
    expect(page.locator("#depositA")).to_have_value("2,000")
    with page.expect_response("**/deals?*"):
        late[0].fallback()
    page.wait_for_timeout(100)
    assert money(page, "A") == ["2,000", "50"]


@pytest.mark.parametrize("error, shown", [(KakaoRequestError("x"), "카카오에 연결하지 못했어요."), (KakaoQuotaError("x"), "오늘 조회를 다 썼어요."), (None, "찾는 건물도 주소도 없어요.")])
def test_address_failures(page, monkeypatch, error, shown):
    def fail(query, region):
        if error:
            raise error
        return []
    monkeypatch.setattr(api, "find_home", fail)
    page.fill("#fA", "무악동 7")
    expect(page.locator(".field .msg")).to_have_text(shown)
    if error:                                             # 연결이 안 된 것이면 단추로 다시 찾을 수 있음
        monkeypatch.setattr(api, "find_home", lambda query, region: [HOUSE])
        page.click(".field .addr")
        expect(page.locator("#fB")).to_be_focused()       # 하나뿐이라 바로 고르고 B 로 넘어감
        expect(page.locator("#fA")).to_have_value("무악동 7")


def test_address_button_stays_with_buildings(page):
    # 건물이 있어도 주소로 고를 수 있음. 그때는 눌러야만 카카오에 묻고, 하나면 바로 고름
    asked = []
    page.on("request", lambda r: "/address?" in r.url and asked.append(r))
    page.fill("#fA", "무악동 89")
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.wait_for_timeout(200)
    assert asked == []
    page.click(".field .addr")
    expect(page.locator("#fA")).to_have_value("무악동 7")


def test_server_down(page):
    page.route("**/buildings?*", lambda asked: asked.abort())
    page.fill("#fA", "무악동 7")
    expect(page.locator(".field .msg")).to_have_text("서버에 연결하지 못했어요.")
    expect(page.locator(".field .addr")).to_be_visible()  # 건물 검색만 안 될 수 있음


def test_new_home_clears_old_values(page):
    # 거래로 채운 값은 비우고 직접 고친 값은 남김. 거래를 못 받으면 '다시 시도'로 다시 받음
    two_homes(page)
    page.fill("#mgmtA", "12")
    page.route("**/deals?*", lambda asked: asked.abort())
    pick(page, "A", "파도")
    expect(page.locator("#dealA")).to_have_text("불러오지 못함")
    assert money(page, "A") == ["", ""] and page.input_value("#mgmtA") == "12"
    page.unroute("**/deals?*")
    page.click('[data-p="deal"][data-k="A"]')
    page.click("#panel >> text=다시 시도")
    expect(page.locator("#depositA")).to_have_value("2,000")


def test_typed_rent_is_kept_for_address(page):
    two_homes(page)
    page.fill("#rentA", "77")
    box, found = finder(page, "A")
    box.fill("무악동 7")
    found.locator("li button", has_text="무악동 7").click()
    expect(page.locator("#nameA")).to_have_text("무악동 7")
    assert money(page, "A") == ["", "77"]


# ---------- 거래 ----------

def test_choose_another_deal(page):
    # 다른 거래를 누르면 금액과 결과가 바로 바뀌고, 이어서 고를 수 있게 목록은 열린 채
    two_homes(page)
    expect(page.locator("#dealA")).to_have_text("12.1 신규, 3층")
    page.click('[data-p="deal"][data-k="A"]')
    rows = page.locator(".deals tbody tr")
    expect(rows).to_have_count(2)
    before = page.inner_text("#say")
    rows.nth(1).click()
    assert money(page, "A") == ["5,000", "100"]
    assert page.inner_text("#say") != before
    expect(page.locator("#panel")).to_be_visible()
    expect(page.locator(".deals tr.on")).to_contain_text("5,000")


@pytest.mark.parametrize("sort, first, second", [
    ("recent", ["26.12.27", "10,000", "80"], ["26.12.26", "10,000", "80"]),
    ("depAsc", ["26.9.1", "5,000", "100"], ["26.12.27", "10,000", "80"]),
    ("depDesc", ["26.8.1", "20,000", "30"], ["26.12.27", "10,000", "80"]),
    ("rentAsc", ["26.8.1", "20,000", "30"], ["26.12.27", "10,000", "80"]),
    ("rentDesc", ["26.9.1", "5,000", "100"], ["26.12.27", "10,000", "80"]),
])
def test_sort_looks_at_all_deals(page, sort, first, second):
    # 21번째보다 오래된 거래도 정렬에 들어감. 채우는 값은 정렬과 상관없이 최신 거래
    database.save_deals([deal(**SKY, deal_month=12, deal_day=day, deposit=10000, monthly_rent=80) for day in range(2, 28)]
                        + [deal(**SKY, deal_month=8, deposit=20000, monthly_rent=30)], api.DB_PATH)
    two_homes(page)
    page.click('[data-p="deal"][data-k="A"]')
    page.select_option('#panel select[aria-label="정렬"]', sort)
    rows = page.locator(".deals tbody tr")
    expect(rows).to_have_count(20)
    top = [rows.nth(i).locator("td").all_inner_texts() for i in range(2)]
    assert [[t[0], t[2], t[3]] for t in top] == [first, second]
    page.click('#panel .seg >> text=갱신')
    assert money(page, "A") == ["9,000", "70"]
    page.click('#panel .seg >> text=신규')
    assert money(page, "A") == ["10,000", "80"]


def test_deal_type_buttons(page):
    # 전세 ⇄ 월세를 누르면 그 거래로. 전세에는 갱신이 없으므로 그 단추는 꺼짐. 두 번째 집은 첫 집의 유형을 따라감
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    page.click('[data-p="deal"][data-k="A"]')
    page.click('#panel .seg >> text=전세')
    assert money(page, "A") == ["50,000", "0"]
    expect(page.locator('#panel .seg button', has_text="갱신")).to_be_disabled()
    pick(page, "B", "하늘")
    expect(page.locator("#depositB")).to_have_value("50,000")


def test_second_home_follows_first(page):
    # 두 번째 집의 거래가 먼저 도착해도, 먼저 고른 집의 유형(월세)을 따라감
    database.save_deals([deal(**SEA, deal_month=12, deal_day=20, deposit=20000, monthly_rent=0)], api.DB_PATH)
    late = []
    page.route("**/deals?*", lambda asked: late.append(asked) if "하늘" in unquote(asked.request.url) else asked.fallback())
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    page.wait_for_timeout(100)
    late[0].fallback()
    expect(page.locator("#depositA")).to_have_value("10,000")
    expect(page.locator("#depositB")).to_have_value("1,000")


def test_first_home_changed_while_second_waits(page):
    # 첫 집의 거래를 기다리는 사이 첫 집을 바꿔도, 두 집이 서로를 기다리며 멈추지 않음
    late = []
    page.route("**/deals?*", lambda asked: late.append(asked) if "하늘" in unquote(asked.request.url) else asked.fallback())
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    page.wait_for_timeout(100)
    pick(page, "A", "파도")
    page.wait_for_timeout(100)
    late[0].fallback()
    expect(page.locator("#depositA")).to_have_value("2,000")
    expect(page.locator("#depositB")).to_have_value("1,000")


def test_typed_value_matches_result(page):
    # 월세를 넣는 사이 거래가 도착하면 거래로 채움. 칸에 보이는 값과 계산에 쓴 값이 늘 같음
    late = []
    page.route("**/deals?*", lambda asked: late.append(asked) if "하늘" in unquote(asked.request.url) else asked.fallback())
    pick(page, "B", "바다")
    pick(page, "A", "하늘")
    page.fill("#rentA", "55")
    late[0].fallback()
    expect(page.locator("#depositA")).to_have_value("10,000")
    page.press("#rentA", "Tab")
    expect(page.locator("#rentA")).to_have_value("80")
    expect(page.locator("#cost tr").nth(1).locator("td").first).to_have_text("80.0")


# ---------- 직장과 통근 ----------

def test_places_are_sent_in_body(page):
    # 직장 이름과 좌표는 주소가 아니라 본문으로 보냄 (서버 접속 기록에 남지 않게)
    asked = []
    page.on("request", lambda r: asked.append((unquote(r.url), r.post_data)))
    pick(page, "A", "하늘")
    page.wait_for_timeout(200)
    pick_work(page)
    pick(page, "B", "바다")
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")
    home, work = dict(latitude=37.57, longitude=126.96), dict(latitude=37.566, longitude=126.978)
    sent = [(url.removeprefix(SITE), json.loads(body)) for url, body in asked if body]
    assert sent[:2] == [("/geocode", dict(query="우리회사", near=home)), ("/route", dict(start=home, end=work, mode="transit"))]
    assert not [url for url, _ in asked if re.search(r"우리회사|37\.5|126\.9", url)]


def test_route_changes_commute(page, monkeypatch):
    # 경로를 고르면 시간과 교통비가 바뀌고, 고른 경로는 탈것마다 걸리는 시간이 나옴 (요금이 범위면 최소 요금으로)
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [TWO_ROUTES[0], dict(TWO_ROUTES[1], fare_max=2500)])
    two = page.locator("#panel .item")
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")
    assert commute(page, "A") == ["20", "7.3"]
    expect(page.locator("#panel .legs span")).to_have_text(["1호선 (14분)", "도보 (6분)"])
    expect(two.nth(1)).to_contain_text("26분, 환승 0번, 1,500~2,500원")
    two.nth(1).click()
    assert commute(page, "A") == ["26", "6.6"]
    expect(page.locator("#panel .legs span")).to_have_text(["버스 470 (20분)", "도보 (6분)"])


def test_commute_notes_are_in_sight(page, monkeypatch):
    # 경로가 여러 개여도 안내가 목록 밑에 가려지지 않음. 탈것마다 걸리는 시간은 고른 경로 바로 아래
    page.set_viewport_size({"width": 1200, "height": 680})
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [route(50 + i, None, f"버스 {i}") for i in range(4)])
    two_homes(page)
    pick(page, "A", "파도")
    commute(page, "A")
    for text in ("KTX와 고속버스는 빠졌을 수 있어요.", "교통비를 직접 넣어 주세요."):
        note = page.locator("#panel .notes p", has_text=text)
        expect(note).to_be_in_viewport(ratio=0.99)
        assert note.evaluate("e => !e.closest('.scroll')")
    page.locator("#panel .item").nth(1).click()
    assert page.locator("#panel .item").nth(1).evaluate("e => e.nextElementSibling.className").startswith("legs")


def test_car_and_walk(page, monkeypatch):
    # 자가용은 통행료를 보여 주고 교통비는 직접 넣음. 걸으면 교통비가 없음
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [route(41, None, rides=[], walk_minutes=0, toll=2400)])
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [route(33, None, rides=[], walk_minutes=33)])
    two_homes(page)
    commute(page, "A")
    page.click("#panel .seg >> text=자가용")
    expect(page.locator("#wayA")).to_have_text("자가용 41분")
    expect(page.locator("#panel .notes")).to_contain_text("통행료 편도 2,400원")
    expect(page.locator("#panel .notes")).to_contain_text("교통비에 기름값과 주차비를 넣어 주세요.")
    page.click("#panel .seg >> text=도보")
    expect(page.locator("#wayA")).to_have_text("도보 33분")
    assert commute(page, "A") == ["33", ""]
    expect(page.locator("#panel .notes")).not_to_contain_text("교통비")


def test_mode_changed_back_while_loading(page, monkeypatch):
    # 자가용 경로를 기다리다 대중교통에 다녀와도, 대중교통 시간을 자가용 시간으로 보여 주지 않음
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [route(41, None, rides=[], walk_minutes=0)])
    two_homes(page)
    late = []
    page.route("**/route", lambda asked: late.append(asked) if '"car"' in asked.request.post_data else asked.fallback())
    commute(page, "A")
    for mode in ("자가용", "대중교통", "자가용"):
        page.click(f"#panel .seg >> text={mode}")
    expect(page.locator("#wayA")).to_have_text("찾는 중")
    assert commute(page, "A") == ["", ""]
    late[0].fallback()
    expect(page.locator("#wayA")).to_have_text("자가용 41분")


def test_edited_commute_is_kept(page):
    # 직접 고친 값은 거래나 근무일을 바꿔도 그대로. 비우고 나오면 자동 값. 집을 바꾸면 새로 채움
    two_homes(page)
    commute(page, "A")
    page.fill("#min", "45")
    expect(page.locator("#panel .notes")).to_contain_text("경로는 20분이에요. 지우면 돌아와요.")
    page.fill("#fare", "10")
    page.click('[data-p="cond"]')
    page.fill("#days", "20")
    assert commute(page, "A") == ["45", "10"]
    for box in ("#min", "#fare"):
        page.fill(box, "")
        page.press(box, "Tab")
    assert commute(page, "A") == ["20", "6.6"]
    page.fill("#min", "45")
    pick(page, "A", "하늘")
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")


def test_typed_commute_is_kept_without_workplace(page):
    # 직장이 없으면 자동으로 채울 값도 없으므로, 건물을 바꿔도 직접 넣은 값을 지우지 않음 (v1.13 까지 지웠음)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    commute(page, "A")
    page.fill("#min", "30")
    page.fill("#fare", "5")
    pick(page, "A", "파도")
    expect(page.locator("#depositA")).to_have_value("2,000")
    assert commute(page, "A") == ["30", "5"]


def test_retry_after_route_failure(page, monkeypatch):
    # 카카오가 잠깐 안 되면 직선거리로 어림하고, '다시 시도'를 누르면 진짜 경로를 받음 (v1.13 까지 집을 다시 골라야 했음)
    def fail(*points):
        raise KakaoRequestError("Status Code 500")
    monkeypatch.setattr(api, "find_transit_routes", fail)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "하늘")
    expect(page.locator("#wayA")).to_have_text("대중교통 약 17분")
    assert commute(page, "A") == ["17", ""]
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [route(20, 1650)])
    page.click("#panel >> text=다시 시도")
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")
    assert commute(page, "A") == ["20", "7.3"]


def test_route_limit(page, monkeypatch):
    def over_limit(*points):
        raise KakaoQuotaError("HTTP 429")
    monkeypatch.setattr(api, "find_transit_routes", over_limit)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "하늘")
    commute(page, "A")
    expect(page.locator("#panel .notes")).to_contain_text("오늘 경로 조회를 다 썼어요.")
    expect(page.locator("#panel >> text=다시 시도")).to_have_count(0)


def test_far_commute(page, monkeypatch):
    # 40km 를 넘으면 KTX 가 빠졌을 수 있다고 알리고, 경로가 없으면 어림하지 않고 빈칸으로 둠
    two_homes(page)
    pick(page, "A", "파도")
    expect(page.locator("#wayA")).to_have_text("대중교통 50분")
    commute(page, "A")
    expect(page.locator("#panel .notes")).to_contain_text("KTX와 고속버스는 빠졌을 수 있어요.")
    page.click("#panel .seg >> text=도보")
    expect(page.locator("#wayA")).to_have_text("넣기")
    assert commute(page, "A") == ["", ""]
    expect(page.locator("#say")).to_have_text("A 통근 시간을 넣어 주세요")


def test_rough_workplace(page, monkeypatch):
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [dict(WORK, approx=True)])
    two_homes(page)
    expect(page.locator("#note")).to_have_text("직장 위치가 대략적이에요.")


def test_far_commute_without_route_tells_what_to_type(page, monkeypatch):
    # 멀어서 어림도 못 하면 시간과 교통비를 모두 넣게 알려 주고, 넣은 것은 안내에서 빠짐
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [])
    pick_work(page)
    pick(page, "A", "파도")
    pick(page, "B", "하늘")
    commute(page, "A")
    notes = page.locator("#panel .notes p")
    expect(notes).to_have_text(["경로를 찾지 못했어요.", "통근 시간과 교통비를 직접 넣어 주세요."])
    page.fill("#min", "160")
    page.press("#min", "Tab")
    expect(notes).to_have_text(["경로를 찾지 못했어요.", "교통비를 직접 넣어 주세요."])
    page.click("#panel .seg >> text=도보")
    expect(notes).to_have_text(["경로를 찾지 못했어요.", "통근 시간을 직접 넣어 주세요."])


def test_location_not_found(page, monkeypatch):
    # 건물 위치를 못 찾으면 통근 시간을 직접 넣게 함
    monkeypatch.setattr(api, "find_building_location", lambda *building: None)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#wayA")).to_have_text("넣기")
    commute(page, "A")
    expect(page.locator("#panel .notes")).to_have_text("건물 위치를 찾지 못했어요.")


# ---------- 지도 ----------

def map_spot(page):
    """지도의 지금 단계와 한가운데 [단계, 위도, 경도]"""
    return page.evaluate("[map.getLevel(), map.getCenter().getLat(), map.getCenter().getLng()]")


def test_map_shows_pins_and_routes(page):
    two_homes(page)
    expect(page.locator(".pin")).to_have_count(3)
    expect(page.locator(".pin.A")).to_contain_text("A 하늘아파트")
    page.wait_for_function("kakao.lines.size === 2")
    page.click(".pin.W button")                           # 직장을 지우면 경로와 통근 시간도 사라짐
    expect(page.locator(".pin")).to_have_count(2)
    page.wait_for_function("kakao.lines.size === 0")
    expect(page.locator("#wayA")).to_have_text("넣기")
    page.click(".pin.A button")
    expect(page.locator("#nameA")).to_have_text("집 고르기")
    assert money(page, "A") == ["", ""]


# ---------- 집 지우기, 한 집만 보기 ----------

def amounts(page, k):
    return [page.input_value(f"#{key}{k}") for key in ("deposit", "rent", "mgmt", "util")]


@pytest.mark.parametrize("where", ["#homeA .x", ".pin.A button"], ids=["card", "map"])
def test_remove_one_home(page, where):
    # 카드의 X 와 지도의 X 는 똑같이 그 집의 값을 모두 비움. 직접 넣은 값도 남지 않고, 남은 집의 값만 보여 줌
    two_homes(page)
    page.fill("#rentA", "85")
    page.fill("#mgmtA", "8")
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#pct", "50")
    commute(page, "A")
    page.fill("#min", "45")
    height = page.locator(".sum").bounding_box()["height"]
    page.click(where)
    assert amounts(page, "A") == ["", "", "", ""]
    expect(page.locator("#nameA")).to_have_text("집 고르기")
    assert [page.inner_text(f"#{row}A") for row in ("size", "deal", "way", "loan")] == ["", "없음", "넣기", "없음"]
    expect(page.locator("#homeA .x")).to_be_hidden()
    expect(page.locator("#panel")).to_be_hidden()           # 지운 집의 내용을 열어 두었으면 닫음
    expect(page.locator(".pin.A")).to_have_count(0)
    expect(page.locator("#say")).to_have_text("B는 월 72.3만원 나가요")
    expect(page.locator("#sub")).to_have_text("보증금 이자와 출퇴근 시간까지 더하면 109.1만원이에요.")
    expect(page.locator("#note")).to_have_text("빈칸은 0원으로 계산했어요.")
    expect(page.locator("#bars strong:visible")).to_have_text(["109.1만원"])
    assert page.locator("#tbl thead th:visible").all_inner_texts() == ["만원/월", "B"]
    assert page.locator("#cost tr", has_text="실제 지출").locator("td:visible").all_inner_texts() == ["72.3"]
    assert abs(page.locator(".sum").bounding_box()["height"] - height) <= 1      # 결과 상자의 크기는 그대로
    page.click("#bars button")                              # 빈 자리를 누르면 두 번째 집을 고름
    page.fill("#panel .find", "하늘")
    page.locator("#panel li button", has_text="하늘").first.click()
    expect(page.locator("#say")).to_have_text("B가 월 16.6만원 유리해요")
    expect(page.locator("#bars strong")).to_have_count(2)


def test_remove_both_homes(page):
    # 둘 다 지우면 처음 화면으로. 직장과 조건은 남음
    two_homes(page)
    page.click('[data-p="cond"]')
    page.fill("#income", "400")
    page.click("#homeB .x")
    expect(page.locator("#panel")).to_be_visible()          # 다른 내용을 열어 두었으면 그대로
    expect(page.locator("#say")).to_contain_text("A는 월")
    page.click("#homeA .x")
    expect(page.locator(".form")).to_be_visible()
    assert [page.input_value(box) for box in ("#fW", "#fA", "#fB")] == ["우리회사", "", ""]
    expect(page.locator("#condText")).to_contain_text("월급 400만원")
    expect(page.locator("#sample")).to_have_text("예시 보기")
    expect(page.locator(".pin")).to_have_count(1)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#say")).to_contain_text("유리해요")


def test_remove_home_typed_by_hand(page):
    # 집을 안 고르고 금액만 넣은 것도 집으로 봄: 지울 수 있고, 남은 하나로 보여 줌
    two_homes(page)
    page.click("#homeB .x")
    page.fill("#rentB", "50")
    expect(page.locator("#homeB .x")).to_be_visible()
    page.click("#homeA .x")
    expect(page.locator(".sum")).to_be_visible()
    expect(page.locator("#say")).to_have_text("B는 월 50만원 나가요")
    page.click("#homeB .x")
    expect(page.locator(".form")).to_be_visible()


def test_one_home_from_start(page):
    # 집을 하나만 골라도 결과를 볼 수 있고, '예시 보기'가 고른 집을 덮어쓰지 않음
    expect(page.locator("#sample")).to_have_text("예시 보기")
    pick(page, "A", "하늘")
    expect(page.locator("#sample")).to_have_text("이 집만 보기")
    page.click("#sample")
    expect(page.locator("#nameA")).to_have_text("하늘아파트")
    expect(page.locator("#say")).to_have_text("A는 월 80만원 나가요")
    expect(page.locator("#note")).to_have_text("직장을 넣으면 통근도 더해 드려요.")
    pick_work(page)
    expect(page.locator("#say")).to_have_text("A는 월 87.3만원 나가요")


def test_emptied_box_removes_choice(page):
    # 처음 화면의 칸이 비면 그 순간 지도에서도 지움. 치다 만 글자는 원래 이름으로 돌아옴
    two_homes(page)
    page.click("#logo")
    page.click("#fA")
    page.fill("#fA", "바")
    page.mouse.click(1000, 300)
    expect(page.locator("#fA")).to_have_value("하늘아파트")
    page.click("#fA")
    page.fill("#fA", "")
    expect(page.locator(".pin.A")).to_have_count(0)
    page.click("#fW")
    page.fill("#fW", "")
    expect(page.locator(".pin.W")).to_have_count(0)
    page.mouse.click(1000, 300)
    assert [page.input_value(box) for box in ("#fW", "#fA", "#fB")] == ["", "", "바다 오피스텔"]
    expect(page.locator("#sample")).to_have_text("이 집만 보기")


def test_one_home_fits(page):
    # 한 집만 볼 때와 금액이 없을 때도 한 화면에 들어옴
    two_homes(page)
    page.click("#homeA .x")
    assert check_windows(page, 1200) == []
    page.fill("#depositB", "")
    page.fill("#rentB", "")
    expect(page.locator("#say")).to_have_text("보증금과 월세를 넣어 주세요")
    page.set_viewport_size({"width": 1200, "height": 680})
    assert page.evaluate(BAD_SPOTS) == []


def test_same_building_pins_do_not_overlap(page):
    # 같은 건물이면 B 이름표를 위로 쌓아 둘 다 지울 수 있게
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "하늘")
    expect(page.locator(".pin.B")).to_have_class(re.compile("stack"))


def test_pick_on_map(page):
    # 지도 우클릭 → 그 번지의 실거래 건물까지 이어서 고름
    page.click("#kmap", button="right")
    expect(page.locator("#menu")).to_contain_text("서울 종로구 무악동 89")
    page.click("#menu >> text=A 집으로")
    expect(page.locator("#fA")).to_have_value("무악동 89")
    page.click("#kmap", button="right")
    page.click("#menu >> text=직장으로")
    expect(page.locator("#fW")).to_have_value("서울 종로구 무악동 89")
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("건물 1곳 있음")


def test_menu_opens_where_clicked(page):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.click("#kmap", button="right", position={"x": 60, "y": 30})
    expect(page.locator("#menu")).to_contain_text("무악동 89")
    area, menu = page.locator("#kmap").bounding_box(), page.locator("#menu").bounding_box()
    assert menu["x"] - area["x"] == pytest.approx(60, abs=2) and menu["y"] - area["y"] == pytest.approx(30, abs=2)
    page.keyboard.press("Escape")
    expect(page.locator("#menu")).to_be_hidden()


@pytest.mark.parametrize("sido, city, spot", [("부산", "", [10, 35.18, 129.07]), ("경북", "", [12, 36.57, 128.5]), ("세종", "", [8, 36.48, 127.28]),
                                              ("경기", "성남시 전체", [8, 37.42, 127.12])])
def test_region_moves_map(page, sido, city, spot):
    # 아직 아무것도 고르지 않았을 때만 지역을 따라감
    page.click("#fA")
    page.select_option('.field select[aria-label="시·도"]', sido)
    if city:
        page.select_option('.field select[aria-label="시·군·구"]', label=city)
    page.wait_for_timeout(50)
    assert map_spot(page) == spot
    pick_work(page)
    before = map_spot(page)
    page.click("#fA")
    page.select_option('.field select[aria-label="시·도"]', "대구")
    page.wait_for_timeout(50)
    assert map_spot(page) == before


def test_late_region_answer_is_dropped(page):
    page.evaluate("kakao.waiting = []")
    page.click("#fA")
    page.select_option('.field select[aria-label="시·도"]', "부산")
    page.select_option('.field select[aria-label="시·도"]', "대구")
    page.evaluate("kakao.waiting.reverse().forEach(answer => answer())")          # 부산의 답이 더 늦게 옴
    assert map_spot(page) == [10, 35.87, 128.6]


def test_map_comes_back_after_deals(page):
    # '거래'를 열면 지도 자리까지 쓰고, 닫으면 지도가 크기를 다시 재고 보던 곳과 확대가 그대로 돌아옴
    two_homes(page)
    page.wait_for_timeout(100)
    page.hover("#kmap")
    page.mouse.wheel(0, 100)                              # 사용자가 지도를 움직임
    page.evaluate("""() => { map.setLevel(5); map.setCenter(new kakao.maps.LatLng(37.5, 127.05));
        window.sized = 0; map.relayout = () => { sized += document.getElementById('kmap').offsetWidth > 0 ? 1 : -100; }; }""")
    page.click('[data-p="deal"][data-k="A"]')
    expect(page.locator("#kmap")).to_be_hidden()
    page.evaluate("map.setCenter(new kakao.maps.LatLng(0, 0))")                   # 숨은 동안 가운데가 틀어져도
    page.click(".deals tbody tr >> nth=1")
    page.keyboard.press("Escape")
    expect(page.locator("#kmap")).to_be_visible()
    page.wait_for_function("sized > 0")
    assert map_spot(page) == [5, 37.5, 127.05]


@pytest.mark.parametrize("width, height", [(320, 640), (390, 844), (768, 1024), (1024, 768), (1099, 700), (1200, 680), (1536, 730)])
def test_map_is_visible_on_start(page, width, height):
    # 처음 화면의 지도가 어느 창에서나 보임 (좁은 창에서 지도의 높이가 0이던 적이 있음)
    page.set_viewport_size({"width": width, "height": height})
    assert page.locator(".form h1").inner_text() == "어느 집이 유리할까요?"
    assert page.evaluate("(() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('.form h1')); return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })()") == 1      # 제목이 한 줄
    box, frame = page.locator("#kmap").bounding_box(), page.locator("#map").bounding_box()
    assert box["height"] >= 300 and abs(box["height"] - frame["height"]) <= 2
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("sdk", [None, "window.kakao = { maps: { load() {} } }"], ids=["none", "half"])
def test_works_without_map(page, sdk):
    # 카카오 파일은 둘로 나뉘어 와서 앞의 것만 받을 수도 있음(half). 그때도 첫 화면과 계산은 됨
    page.route("**/dapi.kakao.com/**", lambda asked: asked.fulfill(body=sdk, content_type="text/javascript") if sdk else asked.abort())
    page.reload()
    expect(page.locator("#mapMsg")).to_be_visible()
    expect(page.locator("#mapMsg")).to_have_text("지도를 불러오지 못했어요.")
    expect(page.locator("#condText")).to_contain_text("월급 330만원")
    two_homes(page)
    expect(page.locator("#say")).to_have_text("B가 월 16.6만원 유리해요")


# ---------- 결과, 조건, 대출, 계산 방법 ----------

def test_no_loan_by_default(page):
    # 대출은 넣기 전까지 0. 보증금은 모두 내 돈으로 계산함
    two_homes(page)
    for k in "AB":
        expect(page.locator(f"#loan{k}")).to_have_text("없음")
    row = page.locator("#cost tr", has_text="대출 이자")
    assert row.locator("td").all_inner_texts() == ["0.0", "0.0"]
    page.click('[data-p="loan"][data-k="A"]')
    assert [page.input_value(box) for box in ("#pct", "#amt")] == ["0", "0"]


def test_loan_amount_is_kept(page):
    # 비율을 바꾸면 금액이, 금액을 바꾸면 비율이 바뀜. 먼저 넣은 금액은 나중에 보증금을 넣어도 그대로 (v1.13 까지 비율대로 바꿨음)
    two_homes(page)
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#pct", "80")
    assert page.input_value("#amt") == "8,000"
    page.fill("#amt", "3000")
    assert page.input_value("#pct") == "30"
    page.fill("#depositA", "6000")
    expect(page.locator("#loanA")).to_have_text("50%, 연 3.5%")
    page.fill("#depositA", "")
    page.fill("#depositA", "12000")
    expect(page.locator("#loanA")).to_have_text("25%, 연 3.5%")
    expect(page.locator("#loanText")).to_contain_text("월 8.8만원")


def test_loan_over_deposit(page):
    # 대출은 보증금까지만 계산하므로 비율도 100% 까지만 보여 줌
    two_homes(page)
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#pct", "150")
    expect(page.locator("#loanA")).to_have_text("100%, 연 3.5%")


@pytest.mark.parametrize("panel, box", [("way", "#min"), ("loan", "#pct")])
def test_escape_while_typing(page, panel, box):
    # 칸을 비운 채 Esc 로 닫아도 화면에서 오류가 나지 않음 (page 가 끝날 때 봄)
    two_homes(page)
    page.click(f'[data-p="{panel}"][data-k="A"]')
    page.fill(box, "")
    page.press(box, "Escape")
    expect(page.locator("#panel")).to_be_hidden()
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")


def test_conditions(page):
    # 처음 화면과 결과 화면에서 같은 조건을 고침. 시급으로 바꾸면 그 칸이 나옴
    page.click("#condBtn")
    page.get_by_label("세후 월급 만원").fill("500")
    expect(page.locator("#condText")).to_have_text("월급 500만원, 월 22일 근무")
    two_homes(page)
    before = page.inner_text("#say")
    page.click('[data-p="cond"]')
    assert page.input_value("#income") == "500"
    page.click("#panel .more button")
    page.select_option('#panel select[aria-label="소득 방식"]', "wage")
    expect(page.locator("#wage")).to_have_value("10,700")      # 2027년 최저임금
    page.fill("#wage", "20000")
    expect(page.locator("#vCond")).to_have_text("시급 20,000원, 월 22일")
    expect(page.locator("#panel .hour")).to_contain_text("통근 1시간 = 10,000원 (시급 20,000원의 50%)")
    assert page.inner_text("#say") != before


def work_from_home(page):
    """'조건'의 [월 근무일, 재택근무, 월 출근일]"""
    return [page.input_value("#panel #days"), page.input_value("#panel .wfh select"), page.input_value("#panel #go")]


def test_work_from_home(page):
    # 재택근무와 월 출근일이 서로 따라 바뀜. 시급은 그대로이고 통근 시간과 교통비만 줄어듦. 두 집 요금은 1,650원과 2,800원
    two_homes(page)
    cost = lambda name: page.locator("#cost tr", has_text=name).locator("td").all_inner_texts()
    assert [cost("교통비"), cost("통근 시간")] == [["7.3", "12.3"], ["13.7", "34.3"]]
    page.click('[data-p="cond"]')
    assert work_from_home(page) == ["22", "none", "22"]
    assert page.locator("#panel .wfh option").all_inner_texts() == ["없음", "주 1일", "주 2일", "주 3일", "주 4일", "매일", "직접 입력"]
    for home, days in (("1", "18"), ("3", "9"), ("4", "5"), ("all", "0"), ("2", "13")):      # 주 1일 재택이면 한 달에 4일 덜 나감
        page.select_option("#panel .wfh select", home)
        assert work_from_home(page) == ["22", home, days]
    expect(page.locator("#vCond")).to_have_text("월급 330만원, 월 22일, 13일 출근")
    expect(page.locator("#sub")).to_contain_text("출근하는 날 출퇴근이 1시간 더 걸려요.")
    page.click("#panel .more button")
    expect(page.locator("#panel .hour")).to_contain_text("시급 18,750원")
    page.click('[data-p="cond"]')
    assert [cost("교통비"), cost("통근 시간")] == [["4.3", "7.3"], ["8.1", "20.3"]]


def test_office_days_typed(page):
    # 직접 고치면 '직접 입력', 비우면 '없음'. 근무일보다 많이 나갈 수는 없고, '없음'이면 근무일을 따라감
    two_homes(page)
    page.click('[data-p="cond"]')
    page.fill("#panel #go", "11")
    assert work_from_home(page) == ["22", "self", "11"]
    page.fill("#panel #go", "30")                         # 넘치면 치는 도중에 바로 최대로
    assert work_from_home(page) == ["22", "self", "22"]
    page.fill("#panel #go", "")
    page.press("#panel #go", "Tab")
    assert work_from_home(page) == ["22", "none", "22"]
    page.fill("#panel #days", "20")
    assert work_from_home(page) == ["20", "none", "20"]
    page.select_option("#panel .wfh select", "1")         # 재택을 고른 채 근무일을 바꾸면 출근일도 다시 셈
    page.fill("#panel #days", "26")
    assert work_from_home(page) == ["26", "1", "22"]
    page.fill("#panel #days", "3")
    assert work_from_home(page) == ["3", "1", "0"]
    page.fill("#panel #days", "22")
    assert work_from_home(page) == ["22", "1", "18"]
    page.select_option("#panel .wfh select", "none")
    assert work_from_home(page) == ["22", "none", "22"]
    page.select_option("#panel .wfh select", "self")      # 바로 숫자를 칠 수 있게 옆 칸을 비우고 옮겨 감
    expect(page.locator("#panel #go")).to_be_focused()
    assert work_from_home(page) == ["22", "self", ""]
    page.keyboard.type("12")
    assert work_from_home(page) == ["22", "self", "12"]
    page.select_option("#panel .wfh select", "self")
    page.press("#panel #go", "Tab")                       # 안 넣고 나오면 '없음'
    assert work_from_home(page) == ["22", "none", "22"]
    page.select_option("#panel .wfh select", "none")      # 한 달은 31일까지
    page.fill("#panel #days", "40")
    expect(page.locator("#vCond")).to_have_text("월급 330만원, 월 31일")
    assert work_from_home(page) == ["31", "none", "31"]


def test_fully_remote(page):
    # 출근이 0일이면 직장이 없어도 비교하고, 통근 이야기를 하지 않음
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    page.fill("#rentB", "70")
    expect(page.locator("#note")).to_have_text("직장을 넣으면 통근도 비교해요.")
    page.click('[data-p="cond"]')
    page.fill("#panel #go", "0")
    expect(page.locator("#vCond")).to_have_text("월급 330만원, 월 22일, 0일 출근")
    expect(page.locator("#note")).to_have_text("빈칸은 0원으로 계산했어요.")
    pick_work(page)
    expect(page.locator("#wayB")).to_have_text("대중교통 50분")
    expect(page.locator("#sub")).to_have_text("나가는 돈은 월 10만원 적고, 묶이는 내 돈도 9,000만원 적어요.")
    assert commute(page, "B") == ["50", "0"]
    page.click("#panel .seg >> text=자가용")               # 교통비가 비어도 판정이 나옴
    expect(page.locator("#say")).to_contain_text("유리해요")


def test_typed_fare_stays(page):
    # 직접 넣은 교통비는 출근일을 바꿔도 그대로이고, 그렇다고 알려 줌
    two_homes(page)
    commute(page, "A")
    page.fill("#fare", "10")
    expect(page.locator("#notes")).not_to_contain_text("출근일")
    page.click('[data-p="cond"]')
    page.select_option("#panel .wfh select", "3")
    assert commute(page, "A") == ["20", "10"] and commute(page, "B") == ["50", "5"]
    commute(page, "A")
    expect(page.locator("#notes")).to_contain_text("넣은 교통비는 출근일을 바꿔도 그대로예요.")


def test_changed_conditions_stay_open(page):
    # 처음에는 자주 바꾸는 네 칸만. 접힌 값을 바꿨으면 다음에 열 때 펼쳐져 있음
    page.click("#condBtn")
    rest, more = page.locator("#startCond .rest"), page.locator("#startCond .more button")
    expect(rest).to_be_hidden()
    expect(more).to_have_text("더 보기")
    more.click()
    expect(rest).to_be_visible()
    expect(more).to_have_text("접기")
    two_homes(page)
    page.click('[data-p="cond"]')
    expect(page.locator("#panel .rest")).to_be_hidden()
    page.click("#panel .more button")
    page.fill("#panel #hours", "7")
    page.click('[data-p="cond"]')
    page.click('[data-p="cond"]')
    expect(page.locator("#panel .rest")).to_be_visible()


def test_time_value_is_explained(page):
    # 시간 가치가 무엇의 몇 % 인지, 언제 높게 고르는지. 처음 화면과 결과 화면 모두에서, 값을 바꾸면 따라 바뀜
    page.click("#condBtn")
    page.click("#startCond .more button")
    hour = page.locator(".hour >> visible=true")
    expect(hour).to_contain_text("통근 1시간 = 9,375원 (시급 18,750원의 50%)")
    expect(hour).to_contain_text("출퇴근 시간이 아까울수록 시간 가치를 높게 고르세요.")
    page.select_option('.form select[aria-label="시간 가치"]', "100")
    expect(hour).to_contain_text("통근 1시간 = 18,750원 (시급 18,750원의 100%)")
    expect(page.locator("#startCond")).to_contain_text("하루 근무 시간")
    two_homes(page)
    page.click('[data-p="cond"]')
    expect(hour).to_contain_text("통근 1시간 = 18,750원 (시급 18,750원의 100%)")


def test_my_standard(page):
    # 집을 안 골라도 내 조건만으로 기준을 알려 줌. 조건을 바꾸면 따라 바뀌고, 돈이 안 되는 것은 빠짐
    page.click("#condBtn")
    page.click("#startCond .more button")
    mine = page.locator(".mine >> visible=true")
    expect(mine).to_contain_text("내 기준")
    expect(mine).to_contain_text("편도 10분 멀어지면 월세가 6.9만원 싸야 본전")
    expect(mine).to_contain_text("보증금 1,000만원 늘면 월세가 2.5만원 싸야 본전")
    expect(mine).to_contain_text("환승, 교통비, 대출은 빼고 계산했어요.")
    page.select_option('.form select[aria-label="시간 가치"]', "100")
    expect(mine).to_contain_text("월세가 13.8만원 싸야")
    page.select_option('.form select[aria-label="시간 가치"]', "0")
    expect(mine).not_to_contain_text("편도 10분")
    page.fill("#startCond #saving", "0")
    expect(page.locator(".mine")).to_be_hidden()
    page.fill("#startCond #saving", "3.5")
    two_homes(page)
    page.click('[data-p="cond"]')
    expect(mine).to_contain_text("보증금 1,000만원 늘면 월세가 2.5만원 싸야 본전")


def test_kakao_logo_is_not_covered(page):
    # 진짜 지도는 왼쪽 아래 19px 안에 카카오 로고가 있음. 안내와 내 기준이 그 위에 떠서 로고도 서로도 가리지 않아야 함
    page.click("#condBtn")
    area, hint, mine = [page.locator(s).bounding_box() for s in ("#map", "#mapHint", ".form .mine")]
    assert area["y"] + area["height"] - (hint["y"] + hint["height"]) >= 22
    assert mine["y"] + mine["height"] <= hint["y"] - 8


@pytest.mark.parametrize("width, height", [(1200, 680), (1536, 719), (1536, 720), (1920, 945), (390, 844), (320, 640)])
def test_open_conditions_fit(page, width, height):
    # 처음 화면에서 조건을 펼쳐도 칸 이름이 안 잘리고 옆으로 안 넘침. PC 에서는 스크롤도 안 생김
    page.set_viewport_size({"width": width, "height": height})
    page.click("#condBtn")
    page.click("#startCond .more button")
    assert page.evaluate("[...document.querySelectorAll('#startCond .num > span')].every(x => x.scrollWidth <= x.clientWidth || x.getBoundingClientRect().width <= x.parentElement.clientWidth)")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width >= 1200:
        assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
        box = page.locator("#sample").bounding_box()
        assert box["y"] + box["height"] <= height


@pytest.mark.parametrize("width", [1200, 1280, 1536, 1920])
def test_condition_boxes_are_same_size(page, width):
    # 조건의 여덟 칸은 크기가 모두 같고, 칸 이름과 고르는 칸의 가장 긴 글자가 잘리지 않음. 처음 화면과 결과 화면 모두
    sizes = """where => [...document.querySelectorAll(where + ' :is(.main, .rest) :is(input, select)')].map(x => {
        const r = x.getBoundingClientRect(), name = x.closest('.num').firstElementChild, pen = document.createElement('canvas').getContext('2d'), s = getComputedStyle(x);
        pen.font = s.font;
        const text = x.tagName === 'SELECT' ? Math.max(...[...x.options].map(o => pen.measureText(o.text).width)) : 0;
        const fits = name.scrollWidth <= name.clientWidth && text <= x.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
        return [Math.round(r.width), Math.round(r.height), fits]; })"""
    page.set_viewport_size({"width": width, "height": 730})
    page.click("#condBtn")
    page.click("#startCond .more button")
    for where in ("#startCond", "#panel"):
        if where == "#panel":
            two_homes(page)
            page.click('[data-p="cond"]')
            page.click("#panel .more button")
        boxes = page.evaluate(sizes, where)
        assert len(boxes) == 8 and all(fits for *_, fits in boxes), (where, boxes)
        assert max(w for w, *_ in boxes) - min(w for w, *_ in boxes) <= 1 and len({h for _, h, _ in boxes}) == 1, (where, boxes)


def test_result_says_what_time_was_counted_as(page):
    # 유리하다는 금액에는 추정한 시간 값이 들어 있으므로 1시간을 얼마로 계산했는지 늘 같이 보임. 시간을 안 셌으면 말하지 않음
    basis = page.locator("#basis")
    two_homes(page)
    expect(basis).to_have_text("출퇴근 1시간을 9,375원으로 계산했어요.")
    page.click('[data-p="cond"]')
    page.fill("#income", "660")
    expect(basis).to_have_text("출퇴근 1시간을 18,750원으로 계산했어요.")
    page.click("#homeA .x")
    expect(basis).to_have_text("출퇴근 1시간을 18,750원으로 계산했어요.")
    page.select_option("#panel .wfh select", "all")
    expect(basis).to_have_text("")
    expect(page.locator("#sub")).to_have_text("보증금 이자까지 더하면 62.5만원이에요.")
    page.select_option("#panel .wfh select", "none")
    page.click(".pin.W button")                           # 통근 시간을 모르면 센 것이 없음
    expect(basis).to_have_text("")


def test_result_tells_gain_and_loss(page):
    # 유리하다고 한 집을 고르면 실제로 무엇을 얻고 잃는지. A 는 왕복 40분·보증금 1억, B 는 왕복 100분·보증금 1,000만원이고, 실제 지출은 A 87.3, B 72.3
    two_homes(page)
    expect(page.locator("#say")).to_have_text("B가 월 16.6만원 유리해요")
    expect(page.locator("#sub")).to_have_text("나가는 돈은 월 15만원 적고, 묶이는 내 돈도 9,000만원 적어요.대신 출퇴근이 하루 1시간 더 걸려요.")
    page.fill("#rentB", "76.5")
    expect(page.locator("#say")).to_have_text("두 집이 비슷해요")
    expect(page.locator("#sub")).to_have_text("A는 나가는 돈이 월 1.5만원 적고, 출퇴근도 하루 1시간 덜 걸려요.대신 묶이는 내 돈이 9,000만원 많아요.")
    expect(page.locator("#bars .save")).to_have_count(0)


def read_result(page):
    """결과 문장을 숫자로 되읽음 → {"cash": 나가는 돈(만원), "own": 묶이는 내 돈(만원), "time": 하루 출퇴근(분)}. 적으면 +, 많으면 -"""
    got, text = {}, page.inner_text("#sub")
    number = lambda t: float(t.replace(",", ""))
    for amount, way in re.findall(r"나가는 돈[은이도] 월 ([\d,.]+)만원 ([적많])", text):
        got["cash"] = number(amount) * (1 if way == "적" else -1)
    for eok, man, way in re.findall(r"묶이는 내 돈[이도] (?:([\d,]+)억)? ?(?:([\d,]+)만)?원 ([적많])", text):
        got["own"] = (number(eok or "0") * 10000 + number(man or "0")) * (1 if way == "적" else -1)
    for hours, minutes, way in re.findall(r"출퇴근[이도] (?:하루 )?(?:(\d+)시간)? ?(?:(\d+)분)? (덜|더) 걸려요", text):
        got["time"] = (int(hours or 0) * 60 + int(minutes or 0)) * (1 if way == "덜" else -1)
    return got


def test_result_sentence_matches_the_table(page):
    # 보증금·월세·대출 비율·금리·시간 가치·재택을 바꿔 가며, 문장의 숫자가 늘 화면의 표와 입력칸에서 나온 것인지 봄
    two_homes(page)
    row = lambda name: [float(x.replace("-", "0").replace(",", "")) for x in page.locator("#cost tr", has_text=name).locator("td").all_inner_texts()]
    seen = set()
    for value, wfh in (("50", "none"), ("0", "none"), ("100", "3"), ("70", "all")):
        page.click('[data-p="cond"]')
        page.select_option("#panel .wfh select", wfh)
        if not page.is_visible('#panel select[aria-label="시간 가치"]'):
            page.click("#panel .more button")
        page.select_option('#panel select[aria-label="시간 가치"]', value)
        for a, b in (((10000, 80, 0), (1000, 60, 0)), ((20000, 0, 0), (1000, 80, 0)), ((20000, 0, 80), (1000, 80, 0)), ((50000, 0, 100), (30000, 0, 50)),
                     ((30000, 0, 70), (9000, 0, 0)), ((1000, 50, 0), (1100, 50, 0)), ((1000, 80, 0), (1000, 40, 30)), ((5000, 50, 150), (5000, 50, 0))):
            own = {}
            for k, (deposit, rent, percent) in (("A", a), ("B", b)):
                page.fill(f"#deposit{k}", str(deposit))
                page.fill(f"#rent{k}", str(rent))
                page.click(f'[data-p="loan"][data-k="{k}"]')
                page.fill("#pct", str(percent))
                own[k] = deposit * (1 - min(percent, 100) / 100)
            say, sub = page.inner_text("#say"), page.inner_text("#sub")
            if sub == "나가는 돈이 같아요.":                 # 비슷하고 출퇴근도 안 하면 더 말할 것이 없음
                assert (say, wfh) == ("두 집이 비슷해요", "all") and len(set(row("실제 지출"))) == 1, (say, sub)
                continue
            named = re.search(r"([AB])는 ", sub)
            who = say[0] if "유리해요" in say else named[1]
            assert ("유리해요" in say) != bool(named), (say, sub)
            sign = 1 if who == "A" else -1                 # 표의 차이(B − A)를 말하는 집 쪽에서 본 것으로
            total = [float(x.removesuffix("만원").replace(",", "")) for x in page.locator("#bars strong").all_inner_texts()]
            gap = round((total[1] - total[0]) * sign, 1)
            assert say == f"{who}가 월 {gap:g}만원 유리해요" if "유리해요" in say else abs(gap) < 1, (say, total)
            cash, interest, got = round((row("실제 지출")[1] - row("실제 지출")[0]) * sign, 1), (row("보증금 이자")[1] - row("보증금 이자")[0]) * sign, read_result(page)
            assert got.get("cash", 0) == cash, (say, sub, cash)
            assert got.get("time", 0) == (0 if wfh == "all" else 60 * sign), (say, sub)
            if abs(interest) > .65:                        # 이자로 월 5천원 넘게 다르면 묶이는 돈을 말함 (0.15 는 반올림 몫)
                assert got["own"] == round((own["B"] - own["A"]) * sign), (say, sub, own)
            if abs(interest) < .35:
                assert "own" not in got, (say, sub)
            seen.add(re.sub(r"[\d,.]+", "#", sub))
    assert len(seen) >= 10, seen


def transfer_routes(lat, *rest):
    """A(위도 37.57)는 한 번에 가거나 갈아타고, B 는 한 번 갈아탐"""
    direct, change = route(20, 1650), route(16, 1650, rides=[dict(name="수인분당선", minutes=4), dict(name="2호선", minutes=6)])
    return [direct, change] if lat > 37.5 else [dict(change, minutes=50)]


def test_transfers_are_told(page, monkeypatch):
    # 경로마다 환승 횟수를 보여 주고, 두 집이 다르면 결과에서도 말함. 같아지면 사라짐. 차로 가면 환승이 없음
    monkeypatch.setattr(api, "find_transit_routes", transfer_routes)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#wayB")).to_have_text("대중교통 50분, 환승 1번")
    expect(page.locator("#wayA")).to_have_text("대중교통 20분")
    expect(page.locator("#sub")).to_contain_text("환승도 1번 해야 해요.")          # B 가 싸지만 멀고, 갈아타기까지 함
    page.click('[data-p="way"][data-k="A"]')
    expect(page.locator("#panel .item .v")).to_have_text(["20분, 환승 0번, 1,650원", "16분, 환승 1번, 1,650원"])
    page.locator("#panel .item").nth(1).click()
    expect(page.locator("#wayA")).to_have_text("대중교통 16분, 환승 1번")
    expect(page.locator("#sub")).not_to_contain_text("환승")


def same_rent(page, monkeypatch, near, far):
    """월세가 같은 두 집. near 는 B 의 경로들, far 는 A 의 경로들 [(분, 환승), …]"""
    def ways(rows):
        return [route(m, 1550, rides=[dict(name=f"{i + 1}호선", minutes=1) for i in range(t + 1)]) for m, t in rows]
    monkeypatch.setattr(api, "find_transit_routes", lambda lat, *rest: ways(far) if lat > 37.5 else ways(near))
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    for k in "AB":
        page.fill(f"#deposit{k}", "1000")
        page.fill(f"#rent{k}", "50")
    expect(page.locator("#wayB")).to_contain_text("분")


def test_transfer_can_change_the_answer(page, monkeypatch):
    # 갈아타고 6분(B)과 한 번에 11분(A): 환승을 5분보다 부담스러워하면 A 가 나으므로 딱 잘라 말하지 않음
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [dict(route(6, None), rides=[])])
    say, sub = page.locator("#say"), page.locator("#sub")
    same_rent(page, monkeypatch, near=[(6, 1), (16, 0)], far=[(11, 0)])
    expect(say).to_have_text("환승에 따라 달라요")
    expect(sub).to_have_text("나가는 돈은 같고, B는 출퇴근이 하루 10분 덜 걸려요.대신 환승을 1번 해야 해요.환승 한 번이 5분보다 부담되면 A가 유리해요.")
    page.fill("#rentA", "70")                             # 금액이 크게 다르면 환승으로는 바뀌지 않음
    expect(say).to_contain_text("B가 월 23.4만원 유리해요")
    expect(sub).not_to_contain_text("부담되면")
    page.fill("#rentA", "50")
    page.click('[data-p="way"][data-k="B"]')
    page.locator("#panel .item").nth(1).click()           # 한 번에 가는 길을 직접 고르면 그 길로 계산함
    expect(say).to_have_text("A가 월 3.5만원 유리해요")
    page.click('#panel .seg button:has-text("자가용")')    # 운전의 부담도 안 세므로 자가용이 있으면 환승 이야기로 뒤집지 않음
    expect(page.locator("#wayB")).to_have_text("자가용 6분")
    expect(sub).not_to_contain_text("부담되면")


def test_direct_way_keeps_the_answer(page, monkeypatch):
    # B 에 한 번에 가는 10분짜리 길도 있음 → 환승이 싫어도 B 가 나음. 갈아타는 길을 직접 고르면 그 길만 봄
    say = page.locator("#say")
    same_rent(page, monkeypatch, near=[(6, 1), (10, 0)], far=[(11, 0)])
    expect(say).to_have_text("B가 월 3.4만원 유리해요")
    page.click('[data-p="way"][data-k="B"]')
    page.locator("#panel .item").first.click()
    expect(say).to_have_text("환승에 따라 달라요")
    page.fill("#panel #min", "9")                         # 시간을 고쳐도 그 길로 계산함
    expect(page.locator("#sub")).to_contain_text("환승 한 번이 2분보다 부담되면 A가 유리해요.")
    page.click('[data-p="find"][data-k="B"]')             # 집을 다시 고르면 처음으로 돌아감
    page.fill("#panel .find", "바다")
    page.locator("#panel li button").first.click()
    expect(page.locator("#wayB")).to_have_text("대중교통 6분, 환승 1번")
    page.fill("#depositB", "1000")
    page.fill("#rentB", "50")
    expect(say).to_have_text("B가 월 3.4만원 유리해요")


@pytest.mark.parametrize("width", [1200, 1280, 1366, 1536, 1920])
def test_longest_transfer_sentence_fits(page, monkeypatch, width):
    # 좋은 점, 나쁜 점, 환승까지 네 문장이 다 나와도 한 화면에 들어옴
    same_rent(page, monkeypatch, near=[(95, 2), (130, 2)], far=[(128, 1), (136, 0)])
    page.fill("#rentB", "64.7")
    page.fill("#depositB", "1300")
    expect(page.locator("#sub")).to_have_text(re.compile(r"^B는 출퇴근이 하루 1시간 6분 덜 걸려요\.대신 나가는 돈은 월 14\.7만원 많고, 묶이는 내 돈도 300만원 많아요\.환승도 1번 더 해야 해요\.환승 한 번이 \d+분보다 부담되면, 환승 없이 136분 걸리는 A가 유리해요\.$"))
    assert check_windows(page, width) == []


@pytest.mark.parametrize("width", [1200, 1280, 1366, 1536, 1920])
def test_long_result_fits(page, monkeypatch, width):
    # 문장이 가장 길 때(환승이 있고 1시간이 넘게 다름)도 한 화면에 들어오고, 무엇을 열어도 안 밀림
    monkeypatch.setattr(api, "find_transit_routes", lambda lat, *rest: [route(20, 1650)] if lat > 37.5 else [dict(transfer_routes(37)[0], minutes=95)])
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    page.fill("#rentB", "234.5")
    page.fill("#depositB", "123456")                      # 멀고 비싼 B → A 가 셋 다 나은 것이 가장 긴 한 문장
    expect(page.locator("#sub")).to_have_text(re.compile(r"^나가는 돈은 월 [\d,.]+만원 적고, 묶이는 내 돈도 11억 3,456만원 적고, 출퇴근도 하루 2시간 30분 덜 걸려요\.환승도 없어요\.$"))
    assert check_windows(page, width) == []


def test_parts_add_up(page):
    # 표의 항목을 더하면 늘 소계와 같고, 소계를 더하면 막대의 합계와 같음
    two_homes(page)
    page.fill("#mgmtA", "7.77")
    page.fill("#utilA", "3.33")
    for column in (0, 1):
        v = [float(x.replace("-", "0")) for x in page.locator(f"#cost td:nth-child({column + 2})").all_inner_texts()]
        assert round(sum(v[1:5]), 1) == v[0] and round(sum(v[6:8]), 1) == v[5]
        total = float(page.locator("#bars strong").nth(column).inner_text().removesuffix("만원"))
        assert round(v[0] + v[5], 1) == total


def test_notes_about_blanks(page):
    # 안 넣은 것을 한 줄로 알려 주고, 넣으면(0 도 넣은 것) 사라짐
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    note = page.locator("#note")
    expect(note).to_have_text("직장을 넣으면 통근도 비교해요.")
    page.click('[data-p="work"]')
    page.fill("#panel .find", "우리회사")
    page.press("#panel .find", "Enter")
    expect(note).to_have_text("빈칸은 0원으로 계산했어요.")
    for box in ("mgmtA", "utilA", "mgmtB", "utilB"):
        page.fill(f"#{box}", "0")
    expect(note).to_be_empty()
    expect(page.locator("#size")).to_have_text("A가 10.6평 넓어요")
    color = "s => getComputedStyle(document.querySelector(s)).color"
    assert page.evaluate(color, "#size") == page.evaluate(color, "#note")      # 빈칸 안내와 같은 색


def test_how_it_is_counted(page):
    # 계산 방법: 식, 자료와 수집일, 카카오 표시
    page.click("#howBtn")
    how = page.locator("#how")
    for text in ("대출 이자", "예금리", "기준금리 3.25% + 0.25%p", "통근 1시간을 시급의 몇 %로 볼지 (기본 50%)", "세금 15.4%를 뺀 값", "월세 세액공제", "국토교통부", "카카오맵", "카카오모빌리티"):
        expect(how).to_contain_text(text)
    expect(page.locator("#dataInfo")).to_have_text(re.compile(r"^국토교통부 실거래가, \d+월 \d+일 수집$"))
    page.click("h1 >> visible=true")
    expect(how).to_be_hidden()


@pytest.mark.parametrize("width", [320, 360, 390, 1536])
def test_how_text_stays_inside(page, width):
    # '계산 방법'의 글자가 좁은 휴대폰에서도 상자 밖으로 안 나감
    page.set_viewport_size({"width": width, "height": 800})
    page.click("#howBtn")
    assert page.evaluate("[...document.querySelectorAll('#how span')].every(x => x.scrollWidth <= x.clientWidth)")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_link_preview_and_icon(page):
    for name in ("og:title", "og:description", "og:url"):
        assert page.locator(f'meta[property="{name}"]').get_attribute("content")
    assert page.locator('link[rel="icon"]').get_attribute("href").startswith("data:image/svg+xml")


# ---------- 휴대폰과 키보드 ----------

@pytest.mark.parametrize("width, height", [(390, 844), (768, 1024), (1099, 730)])
def test_phone_stacks_result_first(page, width, height):
    # 좁은 창: 결과 → 표 → 지도 → 넣는 곳 순서로 쌓이고 옆으로 넘치지 않음
    page.set_viewport_size({"width": width, "height": height})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    two_homes(page)
    tops = [page.locator(box).bounding_box()["y"] for box in (".sum", "#tbl", "#kmap", "#homeA", "#homeB")]
    assert tops == sorted(tops)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    out = page.evaluate("""() => [...document.querySelectorAll('.page *')].filter(e => e.getClientRects().length && !e.closest('svg, #map, .cut')
        && e.getBoundingClientRect().right > innerWidth + 1).map(e => e.id || e.className || e.tagName)""")
    assert out == []


@pytest.mark.parametrize("p", ["work", "cond", "find", "deal", "way", "loan"])
def test_phone_opens_from_below(page, p):
    # 연 내용은 화면 아래에서 올라오고, 맨 위에 결과 한 줄이 남음. 바깥을 누르면 닫힘
    page.set_viewport_size({"width": 390, "height": 844})
    two_homes(page)
    row = page.locator(f'[data-p="{p}"]').first
    row.click()
    panel = page.locator("#panel").bounding_box()
    assert panel["y"] + panel["height"] == pytest.approx(844, abs=1) and panel["y"] > 844 * .15
    expect(page.locator("#mini")).to_have_text("B가 월 16.6만원 유리해요")
    expect(page.locator("#tbl")).to_have_count(1)
    assert page.evaluate("(b => b.scrollWidth <= b.clientWidth)(document.getElementById('panel'))")
    page.mouse.click(195, 40)
    expect(page.locator("#panel")).to_be_hidden()


def test_phone_long_name(page):
    page.set_viewport_size({"width": 390, "height": 844})
    database.save_deals([deal(building_name="가" * 60)], api.DB_PATH)
    pick(page, "A", "가가")
    pick(page, "B", "바다")
    expect(page.locator(".sum")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_keyboard_only(page):
    # 마우스 없이: 아래 화살표나 Enter 로 목록에 가서 Enter 로 고름. Esc 로 닫으면 눌렀던 줄로 돌아옴
    page.focus("#fA")
    page.keyboard.type("하늘")
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(page.locator("#fA")).to_have_value("하늘아파트")
    expect(page.locator("#fB")).to_be_focused()           # 다음 빈칸으로
    page.keyboard.type("바다")
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    expect(page.locator(".sum")).to_be_visible()
    row = page.locator('[data-p="deal"][data-k="A"]')
    row.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#panel")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#panel")).to_be_hidden()
    expect(row).to_be_focused()


def test_focus_stays_after_choosing_deal(page):
    # 키보드로 거래를 고른 뒤에도 그 줄에 남아, 이어서 다음 거래를 고를 수 있음
    two_homes(page)
    page.click('[data-p="deal"][data-k="A"]')
    page.locator(".deals tbody button").nth(1).focus()
    page.keyboard.press("Enter")
    assert money(page, "A") == ["5,000", "100"]
    assert page.evaluate("document.activeElement.textContent") == "26.9.1"


def test_typing_commute_while_route_arrives(page):
    # 통근 칸에 글자를 넣는 중에 경로가 도착해도 넣던 글자가 사라지지 않음
    two_homes(page)
    commute(page, "A")
    late = []
    page.route("**/route", late.append)
    page.click("#panel .seg >> text=자가용")
    page.wait_for_timeout(50)
    page.click("#min")
    page.keyboard.type("3")
    late[0].fulfill(status=404, body="{}", content_type="application/json")
    page.wait_for_timeout(100)
    page.keyboard.type("5")
    expect(page.locator("#min")).to_have_value("35")
    expect(page.locator("#wayA")).to_have_text("자가용 35분")


def test_scrollbars_follow_dark_mode(page):
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "light dark"


# ---------- 늦게 온 답과 지도의 세부 동작 ----------

def test_late_search_does_not_reopen(page):
    # 물어본 검색의 답이 오기 전에 다른 칸으로 갔으면, 늦게 온 답이 목록을 다시 열지 않음
    late = []
    page.route("**/buildings?*", late.append)
    with page.expect_request("**/buildings?*"):
        page.fill("#fA", "하늘")
    page.click("h1 >> visible=true")
    expect(page.locator(".field .pop")).to_have_count(0)
    with page.expect_response("**/buildings?*"):
        late[0].fallback()
    page.wait_for_timeout(100)
    expect(page.locator(".field .pop")).to_have_count(0)


@pytest.mark.parametrize("sido, gu, dong, main, sub, shown, code, name", [
    ("세종특별자치시", "세종시", "보람동", "718", "", "세종 보람동 718", "36110", "가온마을"),
    ("전북특별자치도", "전주시 완산구", "서노송동", "568", "1", "전북 전주시 완산구 서노송동 568-1", "52111", "한옥마을"),
])
def test_pick_on_map_where_sido_name_is_long(page, sido, gu, dong, main, sub, shown, code, name):
    # 카카오가 시·도 이름을 길게 주는 곳도 그 번지의 실거래 건물을 그 지역 안에서만 찾음
    database.save_deals([deal(building_name=name, region_code=code, dong=dong, jibun=main + (sub and "-" + sub))], api.DB_PATH)
    city = "" if gu == "세종시" else f"{gu} "
    page.evaluate("spot => { kakao.spot = spot; }", dict(
        address_name=f"{sido} {city}{dong} {main}{sub and '-' + sub}", region_1depth_name=sido, region_2depth_name=gu,
        region_3depth_name=dong, mountain_yn="N", main_address_no=main, sub_address_no=sub))
    page.click("#kmap", button="right")
    expect(page.locator("#menu p")).to_have_text(shown)
    with page.expect_request(lambda r: "/buildings?" in r.url and f"region_code={code}" in r.url):
        page.click("#menu >> text=A 집으로")
    pick(page, "B", "바다")
    expect(page.locator("#dealA")).to_have_text("건물 1곳 있음")


def test_first_place_comes_close(page):
    # 시·도를 골라 멀리 보던 중에 한 곳을 고르면 다가감. 사용자가 맞춰 둔 크기면 그대로
    page.click("#fA")
    page.select_option('.field select[aria-label="시·도"]', "경북")
    page.wait_for_timeout(50)
    assert map_spot(page)[0] == 12
    page.select_option('.field select[aria-label="시·도"]', "")
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    assert map_spot(page) == [8, 37.57, 126.96]
    page.click(".pin.A button")
    page.evaluate("map.setLevel(11)")
    page.hover("#kmap")
    page.mouse.wheel(0, 100)
    page.wait_for_function("mapMoved")
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    assert map_spot(page) == [11, 37.57, 126.96]


# ---------- 전체 검토에서 찾은 것 ----------

def test_logo_and_back_to_result(page):
    # 로고로 처음 화면에 갔다가, 고른 것을 그대로 두고 결과로 돌아올 수 있음. 직장만 바꿔도 결과로 감
    two_homes(page)
    page.click('[data-p="deal"][data-k="A"]')
    page.locator(".deals tbody tr").nth(1).click()
    page.click("#logo")
    expect(page.locator("#sample")).to_have_text("결과 보기")
    page.click("#sample")
    expect(page.locator(".sum")).to_be_visible()
    assert money(page, "A") == ["5,000", "100"]
    page.click("#logo")
    page.fill("#fW", "우리회사")
    page.press("#fW", "Enter")
    expect(page.locator(".sum")).to_be_visible()


def test_missing_fare_is_told(page, monkeypatch):
    # 자가용처럼 교통비를 모르면 0원으로 계산됨. 한 집만 그러면 결론을 내지 않고, 두 집 다 그러면 알려 줌
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [route(41, None, rides=[], walk_minutes=0, toll=0)])
    two_homes(page)
    for box in ("mgmtA", "utilA", "mgmtB", "utilB"):
        page.fill(f"#{box}", "5")
    expect(page.locator("#note")).to_be_empty()
    commute(page, "A")
    page.click("#panel .seg >> text=자가용")
    expect(page.locator("#say")).to_have_text("A 교통비를 넣어 주세요")
    commute(page, "B")
    page.click("#panel .seg >> text=자가용")
    expect(page.locator("#say")).to_contain_text("유리해요")
    page.fill("#mgmtA", "")
    expect(page.locator("#note")).to_have_text("교통비가 빠져 있어요.")          # 관리비보다 먼저 (v2.4.0 에서는 가려졌음)
    page.fill("#fare", "15")
    expect(page.locator("#say")).to_have_text("A 교통비를 넣어 주세요")
    commute(page, "A")
    page.fill("#fare", "15")
    expect(page.locator("#say")).to_contain_text("유리해요")
    expect(page.locator("#note")).to_have_text("A 관리비가 빠져 있어요.")
    page.fill("#mgmtA", "5")
    expect(page.locator("#note")).to_be_empty()


def test_no_fare_question_while_routes_load(page):
    # 시간을 직접 넣어 두고 경로를 기다리는 동안, 곧 채워질 교통비를 넣으라고 하지 않음
    two_homes(page)
    late = []
    page.route("**/route", late.append)
    commute(page, "A")
    page.click("#panel .seg >> text=자가용")
    page.fill("#min", "30")
    expect(page.locator("#say")).to_have_text("통근 경로를 찾고 있어요")


def test_location_limit(page, monkeypatch):
    def over_limit(*building):
        raise KakaoQuotaError("HTTP 429")
    monkeypatch.setattr(api, "find_building_location", over_limit)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    commute(page, "A")
    expect(page.locator("#panel .notes")).to_have_text("오늘 조회를 다 썼어요.")
    expect(page.locator("#panel >> text=다시 시도")).to_have_count(0)


def test_enter_does_not_take_the_old_list(page):
    # 글자를 새로 치고 목록이 바뀌기 전에 누른 Enter 는 앞 글자의 목록을 잡지 않음 (v2.4.0 에서는 두 번 누르면 앞의 집이 골라졌음)
    page.fill("#fA", "하늘")
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.fill("#fA", "바다")
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    expect(page.locator("#fA")).to_be_focused()
    expect(page.locator(".field .pop li")).to_contain_text("바다 오피스텔")
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    expect(page.locator("#fA")).to_have_value("바다 오피스텔")


@pytest.mark.parametrize("box, word", [("#fA", "하늘"), ("#fW", "우리회사")])
def test_enter_that_finishes_hangul_is_ignored(page, box, word):
    # 맥에서는 한글을 조합하는 중의 Enter 가 두 번 옴. 첫 번째(isComposing)는 글자를 마치는 것이라 고르는 데 쓰지 않음
    page.fill(box, word)
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.evaluate("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true }))")
    expect(page.locator(box)).to_be_focused()
    expect(page.locator(".field .pop li")).to_have_count(1)


def test_no_verdict_flashes_while_routes_load(page):
    # 두 집의 경로를 모두 기다리는 동안 통근을 뺀 판정을 보여 주지 않음
    late = []
    page.route("**/route", late.append)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#depositB")).to_have_value("1,000")
    expect(page.locator("#say")).to_have_text("통근 경로를 찾고 있어요")


def test_tells_when_both_commutes_are_missing(page, monkeypatch):
    monkeypatch.setattr(api, "find_building_location", lambda *building: None)
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#note")).to_have_text("통근 시간이 빠져 있어요.")


def test_open_loan_follows_deposit(page):
    # '대출'을 연 채로 카드의 보증금을 바꾸면 열린 칸도 같이 바뀜
    two_homes(page)
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#pct", "50")
    page.fill("#depositA", "40000")
    expect(page.locator("#amt")).to_have_value("20,000")
    page.fill("#amt", "30000")
    page.fill("#depositA", "60000")
    expect(page.locator("#pct")).to_have_value("50")


def test_loan_amount_does_not_follow_to_another_deal(page):
    # 다른 거래로 바꾸면 비율을 따름. 금액을 그대로 두면 보증금이 싼 거래에서 대출 100%가 됨
    two_homes(page)
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#amt", "8000")
    page.click('[data-p="deal"][data-k="A"]')
    page.locator(".deals tbody tr").nth(1).click()
    expect(page.locator("#loanA")).to_have_text("80%, 연 3.5%")


def test_rate_keeps_two_decimals(page):
    two_homes(page)
    page.click('[data-p="loan"][data-k="A"]')
    page.fill("#rate", "3.75")
    page.press("#rate", "Tab")
    assert page.input_value("#rate") == "3.75"
    page.click('[data-p="cond"]')
    page.click("#panel .more button")
    page.fill("#saving", "3.25")
    page.press("#saving", "Tab")
    assert page.input_value("#saving") == "3.25"


@pytest.mark.parametrize("width", [320, 360, 390])
def test_phone_guidance_does_not_overflow(page, width):
    # 금액이나 통근이 아직 없을 때의 큰 안내 글씨도 옆으로 넘치지 않음
    page.set_viewport_size({"width": width, "height": 800})
    pick_work(page)
    page.fill("#fA", "무악동 7")
    page.click(".field .pop li button")
    pick(page, "B", "바다")
    expect(page.locator("#say")).to_have_text("보증금과 월세를 넣어 주세요")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_route_shows_after_leaving_the_box(page, monkeypatch):
    # 칸을 누른 채 기다리는 동안 도착한 경로는, 칸에서 나오면 목록에 나타남
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [route(33, None, rides=[], walk_minutes=33)])
    two_homes(page)
    commute(page, "A")
    late = []
    page.route("**/route", late.append)
    page.click("#panel .seg >> text=도보")
    page.wait_for_timeout(50)
    page.click("#min")
    late[0].fallback()
    expect(page.locator("#wayA")).to_have_text("도보 33분")
    page.click("#say")
    expect(page.locator("#panel .item")).to_have_count(1)
    expect(page.locator("#min")).to_have_value("33")


def test_new_home_is_on_map_after_deals_close(page):
    # 지도를 숨긴 동안 새 집의 위치가 도착하면, 닫았을 때 옛 자리가 아니라 새 집이 보이게 맞춤
    two_homes(page)
    page.hover("#kmap")
    page.mouse.wheel(0, 100)
    page.wait_for_function("mapMoved")
    late = []
    page.route("**/location?*", late.append)
    pick(page, "A", "파도")
    page.click('[data-p="deal"][data-k="A"]')
    page.evaluate("() => { window.fitted = 0; map.setBounds = () => { fitted += 1; }; }")
    late[0].fallback()
    expect(page.locator("#wayA")).to_have_text("대중교통 50분")
    page.keyboard.press("Escape")
    page.wait_for_function("fitted > 0")


def test_area_with_other_kind_only(page):
    # 그 면적에 갱신만 있으면 '0건'이 아니라 '갱신 1건'
    database.save_deals([deal(**dict(SKY, exclusive_area=84.9), deposit=20000, monthly_rent=90, contract_type="갱신")], api.DB_PATH)
    two_homes(page)
    page.click('[data-p="deal"][data-k="A"]')
    expect(page.locator('#panel select[aria-label="면적"] option')).to_have_text(["60㎡, 2건", "85㎡, 갱신 1건"])


def test_field_shows_chosen_home_after_leaving(page):
    # 글자만 고치고 고르지 않은 채 나오면 고른 집의 이름으로 돌아옴. Esc 는 목록만 닫음
    pick(page, "A", "하늘")
    page.fill("#fA", "바다")
    expect(page.locator(".field .pop li")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(page.locator(".field .pop")).to_have_count(0)
    expect(page.locator("#fA")).to_have_value("하늘아파트")
    page.fill("#fA", "바다")
    page.click("h1 >> visible=true")
    expect(page.locator("#fA")).to_have_value("하늘아파트")


def test_workplace_is_asked_once(page, monkeypatch):
    # Enter 를 여러 번 눌러도 카카오에는 한 번만 물어봄. 결과가 나온 뒤의 Enter 는 첫 결과로 감
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [WORK, dict(WORK, name="우리회사 별관")])
    asked = []
    page.on("request", lambda r: r.url.endswith("/geocode") and asked.append(r))
    page.fill("#fW", "우리회사")
    for _ in range(3):
        page.press("#fW", "Enter")
    expect(page.locator(".field .pop li")).to_have_count(2)
    page.press("#fW", "Enter")
    expect(page.locator(".field .pop li button").first).to_be_focused()
    assert len(asked) == 1


def test_workplace_list_comes_while_typing(page, monkeypatch):
    # 집 칸처럼, Enter 를 안 눌러도 글자를 치고 멈추면 목록이 나옴. 치는 동안에는 물어보지 않음
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [WORK, dict(WORK, name="우리회사 별관")])
    asked = []
    page.on("request", lambda r: r.url.endswith("/geocode") and asked.append(r.post_data_json["query"]))
    page.locator("#fW").press_sequentially("우리회사", delay=50)
    expect(page.locator(".field .pop li")).to_have_count(2)
    assert asked == ["우리회사"]
    page.locator(".field .pop li button").nth(1).click()
    expect(page.locator("#fW")).to_have_value("우리회사 별관")


def test_only_workplace_is_not_picked_while_typing(page):
    # 결과가 하나여도 치는 도중에 저절로 골라지지 않음. Enter 를 누르면 고름
    page.fill("#fW", "우리회사")
    expect(page.locator(".field .pop li")).to_contain_text("태평로1가")
    expect(page.locator("#fW")).to_be_focused()
    page.press("#fW", "Enter")
    expect(page.locator('.field[data-f="W"] .pop')).to_have_count(0)
    expect(page.locator("#fA")).to_be_focused()


def test_enter_while_workplace_is_being_asked(page):
    # 저절로 물어보는 중에 Enter 를 눌러도 다시 묻지 않고, 답이 오면 하나뿐인 결과를 고름
    late = []
    page.route("**/geocode", late.append)
    with page.expect_request("**/geocode"):
        page.fill("#fW", "우리회사")
    page.press("#fW", "Enter")
    late[0].fallback()
    expect(page.locator('.field[data-f="W"] .pop')).to_have_count(0)
    expect(page.locator("#fA")).to_be_focused()
    assert len(late) == 1


@pytest.mark.parametrize("names", [("쌍둥이", "쌍둥이"), ("쌍둥이시티", "쌍둥이 시티"), ("쌍둥이쥬얼리", "쌍둥이주얼리")])
def test_same_lot_shows_house_type(page, names):
    # 같은 번지에 아파트와 오피스텔이 있으면 집 종류를 같이 보여 줌. 국토부 이름은 띄어쓰기나 글자가 조금씩 다름. 하나뿐인 집에는 안 붙임
    twin = [dict(DEALS[0], building_name=name, jibun="777", house_type=t) for name, t in zip(names, ("아파트", "오피스텔"))]
    database.save_deals(twin, api.DB_PATH)
    page.fill("#fA", "쌍둥이")
    rows = page.locator(".field .pop li button")
    expect(rows).to_have_count(2)
    assert sorted(re.findall("아파트|오피스텔", " ".join(rows.all_inner_texts()))) == ["아파트", "오피스텔"]
    page.fill("#fA", "하늘")
    expect(rows).to_have_count(1)
    expect(rows).not_to_contain_text(re.compile("아파트 \\d+건"))


def test_filters_wake_up_when_regions_arrive(page):
    late = []
    page.route("**/regions", late.append)
    page.reload(wait_until="commit")
    page.wait_for_selector("#fA")
    page.click("#fA")
    expect(page.locator('.field select[aria-label="시·도"]')).to_be_disabled()
    late[0].fallback()
    expect(page.locator('.field select[aria-label="시·도"]')).to_be_enabled()


def test_list_is_usable_on_low_window(page):
    page.set_viewport_size({"width": 844, "height": 390})
    page.fill("#fB", "하늘")
    row = page.locator(".field .pop li button")
    expect(row).to_have_count(1)
    row.click()
    expect(page.locator("#fB")).to_have_value("하늘아파트")


def test_cost_per_pyeong(page):
    # 면적이 다를 때 볼 평당 비용. 거래가 없는 집은 면적을 몰라 '-'
    two_homes(page)
    expect(page.locator("#cost tr").last).to_contain_text("평당 비용")
    assert page.locator("#cost tr").last.locator("td").all_inner_texts() == ["6.9", "14.4"]


def test_map_menu_keeps_open_search(page):
    # '집 바꾸기'에 글자를 넣는 중에 이름표를 지워도 넣던 글자는 그대로
    two_homes(page)
    box, _ = finder(page, "B")
    box.fill("하늘")
    page.click(".pin.W button")
    expect(box).to_have_value("하늘")
