# 새 화면(/v2) 시험: 진짜 브라우저로 열어 사람처럼 고르고 누른 뒤, 보이는 값과 배치가 맞는지 봄
# 서버는 진짜 코드(api.app)에 작은 가짜 DB, 카카오는 가짜 답과 가짜 지도(fake_kakao_map.js) → 키·인터넷·포트가 필요 없음

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error, expect, sync_playwright

import api
import database
from helpers import deal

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
]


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
    """새 화면을 연 브라우저 탭. 시험이 끝나면 화면에서 난 오류가 없었는지도 봄"""
    db = tmp_path / "s.db"
    database.init_db(db)
    database.save_deals(DEALS, db)
    database.mark_collected(db)
    monkeypatch.setattr(api, "DB_PATH", db)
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
    tab.goto(SITE + "/v2")
    yield tab
    tab.close()
    assert errors == []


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
    page.click("#sample")
    expect(page.locator(".sum")).to_be_visible()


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
    two_homes(page)
    assert check_windows(page, width) == []


def test_long_name_is_cut(page):
    # 건물 이름이 아주 길어도 말줄임으로 자르고 배치는 그대로
    page.evaluate("RAW_NAME => BUILDINGS[0].building_name = RAW_NAME", "가" * 60)
    two_homes(page)
    expect(page.locator("#nameA")).to_have_text("가" * 60)
    assert check_windows(page, 1200) == []
