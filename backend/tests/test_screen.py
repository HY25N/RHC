# 화면 시험: 진짜 브라우저(크롬, 없으면 엣지)로 화면을 열어 사람처럼 고르고 누른 뒤, 보이는 값이 맞는지 봄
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
from kakao_geocoder import KakaoQuotaError

SITE = "http://rhc.test"                                  # 진짜로 있는 주소가 아님. 모든 요청을 아래 answer 가 대신 받음
FAKE_MAP = (Path(__file__).parent / "fake_kakao_map.js").read_text(encoding="utf-8")

SKY = dict(building_name="하늘아파트", dong="무악동", jibun="89", exclusive_area=59.9)
SEA = dict(building_name="바다 오피스텔", house_type="오피스텔", region_code="41135", dong="정자동", jibun="5", exclusive_area=25.2)
SEJONG = dict(building_name="가온마을", region_code="36110", dong="보람동", jibun="718")
JEONJU = dict(building_name="한옥마을", region_code="52111", dong="서노송동", jibun="568-1")
BUSAN = dict(building_name="파도아파트", region_code="26350", dong="우동", jibun="1")
DEALS = [
    deal(**SKY, deal_month=12, deposit=10000, monthly_rent=80),
    deal(**SKY, deal_month=11, deposit=9000, monthly_rent=70, contract_type="갱신"),
    deal(**SKY, deal_month=9, deposit=5000, monthly_rent=100),
    deal(**SKY, deal_month=10, deposit=50000, monthly_rent=0),
    deal(**SEA, deal_month=12, deposit=1000, monthly_rent=60),
    deal(**SEJONG, deposit=7000), deal(**JEONJU, deposit=3000), deal(**BUSAN, deposit=2000),
]
SPOTS = {"하늘아파트": (37.57, 126.96), "바다 오피스텔": (37.36, 127.11), "가온마을": (36.48, 127.29), "한옥마을": (35.82, 127.15),
         "파도아파트": (35.16, 129.16)}
WORK = dict(name="우리회사", address="서울 중구 태평로1가 31", category="회사", latitude=37.566, longitude=126.978, approx=False)


def route(minutes, fare, name="1호선"):
    """가짜 경로: name 을 타고, 6분은 걸음"""
    line = dict(walk=False, points=[[37.57, 126.961], [37.566, 126.977]])
    return dict(minutes=minutes, rides=[dict(name=name, minutes=minutes - 6)], walk_minutes=6, fare=fare, fare_max=None,
                distance=9000, toll=None, lines=[line])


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
    database.mark_collected(db)                           # 화면 위 '실거래 데이터: … 수집' 줄이 나오게
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "find_building_location", lambda code, dong, jibun, name: SPOTS[name])
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [WORK])
    monkeypatch.setattr(api, "find_home", lambda query, region: [
        dict(name="무악동 7", address="서울 종로구 무악동 7", latitude=37.57, longitude=126.95, lot=None)])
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

    tab = browser.new_page(viewport={"width": 1536, "height": 730})     # 1536×864 노트북에서 크롬을 보통으로 연 크기
    errors = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    tab.route("**/*", answer)
    tab.set_default_timeout(5000)
    tab.goto(SITE + "/")
    yield tab
    tab.close()
    assert errors == []


def pick(page, home, word):
    """매물 home('A'·'B')의 검색칸에 word 를 치고 목록의 첫 건물을 고름"""
    page.fill(f"#q{home}", word)
    page.wait_for_function(f"document.querySelector('#res{home} li')")
    page.click(f"#res{home} li >> nth=0")


def pick_work(page):
    if not page.is_visible("#work"):                      # 직장을 고르면 내 조건이 접히므로, 다시 고를 때는 펼침
        page.click(".cond h2")
    page.fill("#work", "우리회사")
    page.click("#workBtn")
    expect(page.locator("#workMsg")).to_contain_text("직장: 우리회사")


def values(page, home, boxes="d r t f"):
    """입력칸의 지금 값. d 보증금, r 월세, t 편도 통근(분), f 월 교통비"""
    return [page.input_value(f"#{box}{home}") for box in boxes.split()]


def test_compare_two_homes(page):
    # 직장과 집 두 곳만 고르면 판정까지 나옴. 금액은 README 의 계산식으로 손으로 계산한 값
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#verdict")).to_have_text("매물 B(바다 오피스텔)가 한 달에 20.6만원 덜 듭니다. (1년 247.5만원)")
    expect(page.locator("#cardA b")).to_have_text("130.2만원 / 월")
    expect(page.locator("#cardB b")).to_have_text("109.6만원 / 월")
    assert values(page, "A") == ["10000", "80", "20", "7.3"] and values(page, "B") == ["1000", "60", "50", "12.3"]
    expect(page.locator(".pin")).to_have_count(3)
    assert page.evaluate("kakao.lines.size") == 2


@pytest.mark.parametrize("width", [1200, 1440, 1536, 1920])
def test_boxes_in_one_line(page, width):
    # 세 칸씩 한 줄에 나란히: 높이와 너비가 같고, 칸 이름이 두 줄로 꺾이지 않음. 계약 유형·계약 구분 단추도 한 줄
    page.set_viewport_size({"width": width, "height": 790})
    pick(page, "A", "하늘")
    expect(page.locator("#kindA")).to_be_visible()
    for boxes in ("inc hrs days", "lA aA yA", "rA mA uA", "cmA tA fA", "lB aB yB", "typeA kindA"):
        spots = page.evaluate("""ids => ids.map(id => {
            const box = document.getElementById(id), r = box.getBoundingClientRect(), name = document.createRange();
            name.selectNodeContents(box.closest('label, .kindrow').firstChild);
            return [r.top, r.width, r.height].map(Math.round).concat(name.getClientRects().length); })""", boxes.split())
        assert spots == [spots[0]] * len(spots) and spots[0][3] == 1, (boxes, spots)
    # 이름은 왼쪽 두 칸 너비, 보증금은 오른쪽 한 칸. 아래의 대출 칸들과 세로로 맞음
    where = {box: page.locator(f"#{box}").bounding_box() for box in ("nA", "dA", "lA", "aA", "yA")}
    ends = {box: (round(r["x"]), round(r["x"] + r["width"])) for box, r in where.items()}
    assert ends["dA"] == ends["yA"] and ends["nA"] == (ends["lA"][0], ends["aA"][1])
    assert where["nA"]["y"] == where["dA"]["y"] < where["lA"]["y"]


def test_income_mode(page):
    # 월급이든 시급이든 첫 칸 자리에 나오고, 시급이면 월 소득을 계산해 보여 줌
    expect(page.locator("#inc")).to_be_visible()
    expect(page.locator("#incCalc")).to_be_hidden()
    page.select_option("#mode", "wage")
    expect(page.locator("#inc")).to_be_hidden()
    expect(page.locator("#wage")).to_be_visible()
    expect(page.locator("#incCalc")).to_have_value("211.2")


def test_conditions_fold(page):
    # 직장을 고르면 저절로 접히면서 넣은 값이 한 줄로 보임. 제목 줄을 누르면 펼쳐지고, 제목 옆의 월급/시급 칸은 눌러도 접히지 않음
    line = page.locator("#condText")
    expect(line).to_be_hidden()
    pick_work(page)
    expect(page.locator("#work")).to_be_hidden()
    expect(page.locator("#mode")).to_be_hidden()
    expect(line).to_have_text("월급 330만원 · 하루 8시간 · 월 22일 · 예금리 3.5% · 직장 우리회사")
    page.click(".cond h2")
    expect(line).to_be_hidden()
    page.click("#mode")
    page.keyboard.press("Escape")
    expect(page.locator("#work")).to_be_visible()


def test_conditions_stay_open_for_rough_workplace(page, monkeypatch):
    # 직장 위치가 대략적이면 '정확한 주소나 역 이름을 넣으면 …' 안내를 볼 수 있게 접지 않음
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [dict(WORK, approx=True)])
    pick_work(page)
    expect(page.locator("#workMsg")).to_be_visible()


def test_loan_ratio_and_amount_follow_each_other(page):
    # 대출 비율을 바꾸면 옆 칸의 금액이, 금액을 바꾸면 비율이 바로 바뀜
    page.fill("#dA", "10000")
    page.fill("#lA", "80")
    assert values(page, "A", "l a") == ["80", "8000"]
    page.fill("#aA", "2000")
    assert values(page, "A", "l a") == ["20", "2000"]


def test_choose_another_deal(page):
    # 고른 거래만 한 줄로 보이고, 누르면 목록이 나옴. 다른 거래를 고르면 그 값으로 채우고 닫힘
    line, box = page.locator("#pickA"), page.locator("#dealBoxA")
    pick(page, "A", "하늘")
    expect(line).to_have_text("2026.12.1 · 10,000 / 80 · 3층")
    expect(box).to_be_hidden()
    line.click()
    expect(box.locator("tbody tr")).to_have_count(2)
    box.locator("tbody tr").nth(1).click()
    expect(box).to_be_hidden()
    expect(line).to_have_text("2026.9.1 · 5,000 / 100 · 3층")
    assert values(page, "A", "d r") == ["5000", "100"]


@pytest.mark.parametrize("close", ["다시 누르기", "바깥 누르기", "Esc"])
def test_deal_list_closes_without_choosing(page, close):
    pick(page, "A", "하늘")
    page.click("#pickA")
    page.select_option("#sortA", "depAsc")                # 목록 안의 정렬 칸은 써도 닫히지 않음
    expect(page.locator("#dealBoxA")).to_be_visible()
    if close == "Esc":
        page.keyboard.press("Escape")
    else:
        page.click("#pickA" if close == "다시 누르기" else "h1")
    expect(page.locator("#dealBoxA")).to_be_hidden()
    assert values(page, "A", "d r") == ["10000", "80"]


def add_many_deals():
    """하늘아파트에 거래 26건을 더함 (목록에는 20건까지 나옴)"""
    database.save_deals([deal(**SKY, deal_month=12, deal_day=day, deposit=10000, monthly_rent=80) for day in range(2, 28)], api.DB_PATH)


def deals_in_sight(page):
    """펼친 거래 목록에서 굴리지 않고 보이는 거래 수"""
    return page.evaluate("""() => { const end = document.getElementById('dealBoxA').getBoundingClientRect().bottom;
        return [...document.querySelectorAll('#dealRowsA tr')].filter(row => row.getBoundingClientRect().bottom <= end).length; }""")


@pytest.mark.parametrize("sort, first, second", [
    ("recent", ["2026.12.27", "10,000", "80"], ["2026.12.26", "10,000", "80"]),
    ("depAsc", ["2026.9.1", "5,000", "100"], ["2026.12.27", "10,000", "80"]),
    ("depDesc", ["2026.8.1", "20,000", "30"], ["2026.12.27", "10,000", "80"]),
    ("rentAsc", ["2026.8.1", "20,000", "30"], ["2026.12.27", "10,000", "80"]),
    ("rentDesc", ["2026.9.1", "5,000", "100"], ["2026.12.27", "10,000", "80"]),
])
def test_sort_looks_at_all_deals(page, sort, first, second):
    # 21번째보다 오래된 거래도 정렬에 들어감 (둘째 줄: 값이 같으면 최근 계약이 위로). 채우는 값은 정렬과 상관없이 최신 거래
    add_many_deals()
    database.save_deals([deal(**SKY, deal_month=8, deposit=20000, monthly_rent=30)], api.DB_PATH)
    pick(page, "A", "하늘")
    page.click("#pickA")
    page.select_option("#sortA", sort)
    rows = page.locator("#dealRowsA tr")
    expect(rows).to_have_count(20)
    top = [rows.nth(i).locator("td").all_inner_texts() for i in range(2)]
    assert [[t[0], t[2], t[3]] for t in top] == [first, second]
    page.click("#kindA")                                  # 갱신 → 다시 신규: 정렬을 바꿔 둔 채로 값을 새로 채움
    expect(page.locator("#pickA")).to_have_text("2026.11.1 · 9,000 / 70 · 3층")
    page.click("#kindA")
    expect(page.locator("#pickA")).to_have_text("2026.12.27 · 10,000 / 80 · 3층")
    assert values(page, "A", "d r") == ["10000", "80"]


@pytest.mark.parametrize("width, height, count", [(1536, 730, 5), (1536, 950, 11), (1200, 730, 9)])
def test_choose_deal_without_scrolling(page, width, height, count):
    # 직장과 건물을 고르면, 오른쪽 칸을 내리지 않아도 거래 줄과 펼친 목록이 한 화면에 들어옴
    add_many_deals()
    page.set_viewport_size({"width": width, "height": height})
    pick_work(page)
    pick(page, "A", "하늘")
    page.click("#pickA")
    expect(page.locator("#dealBoxA")).to_be_in_viewport(ratio=0.99)
    page.wait_for_timeout(300)                            # 저절로 내려간다면 내려갈 시간
    assert page.evaluate("document.querySelector('.inputs-col').scrollTop") == 0
    assert deals_in_sight(page) >= count


@pytest.mark.parametrize("height", [600, 730, 1000])
def test_deal_list_opens_downward(page, height):
    # 내 조건을 펼친 채로도 목록은 늘 아래로 펼쳐지고, 아래 자리가 너무 좁으면 목록이 다 보일 만큼 입력 칸이 내려감. 아래 칸은 밀려나지 않음
    def spots():                                          # [고른 거래 줄, 목록, 이름 칸]의 [위, 아래]. 화면이 내려가는 중에도 서로의 거리가 맞게 한 번에 잼
        return page.evaluate("['pickA', 'dealBoxA', 'nA'].map(id => document.getElementById(id).getBoundingClientRect()).map(r => [r.top, r.bottom])")

    add_many_deals()
    page.set_viewport_size({"width": 1536, "height": height})
    pick(page, "A", "하늘")
    expect(page.locator("#pickA")).to_be_visible()
    line, _, name = spots()
    gap = name[0] - line[0]
    page.click("#pickA")
    expect(page.locator("#dealRowsA tr")).to_have_count(20)
    expect(page.locator("#dealBoxA")).to_be_in_viewport(ratio=0.99)   # 소수점 픽셀 차이는 봐줌
    line, box, name = spots()
    assert box[0] >= line[1] and deals_in_sight(page) >= 5
    assert name[0] - line[0] == pytest.approx(gap, abs=1)


def test_route_box_shows_minutes_of_each_ride(page, monkeypatch):
    # 접힌 경로 칸에는 탈것마다 걸리는 시간, 펼친 목록에는 전체 시간과 요금도 나옴. 경로를 고르면 그 시간과 교통비로 바뀜 (요금이 범위면 최소 요금으로)
    slow = dict(TWO_ROUTES[1], fare_max=2500)
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [TWO_ROUTES[0], slow])
    pick_work(page)
    pick(page, "A", "하늘")
    box, shown = page.locator("#rtA"), page.locator("#rtA selectedcontent")
    expect(shown).to_have_text("1호선(14분) · 도보(6분)", use_inner_text=True)
    expect(page.locator("#feA")).to_have_text("편도 교통비 1,650원 × 2 × 22일")
    expect(page.locator("#estA")).to_have_text("대기 시간 제외")
    box.click()
    expect(box.locator("option b")).to_have_text(["20분 · 1,650원", "26분 · 1,500~2,500원"], use_inner_text=True)
    box.locator("option").nth(1).click()
    expect(shown).to_have_text("버스 470(20분) · 도보(6분)", use_inner_text=True)
    expect(page.locator("#feA")).to_have_text("편도 교통비 1,500원(최소 요금) × 2 × 22일")
    assert values(page, "A", "t f") == ["26", "6.6"]


def test_long_route_breaks_between_rides(page, monkeypatch):
    # 긴 경로는 여러 줄로 나오지만, 탈것 이름과 시간은 늘 같은 줄에 있음
    names = ("버스 3006", "버스 352", "버스 강서구6-1", "부산김해 경전철")
    long = dict(route(84, 3250), rides=[dict(name=name, minutes=17) for name in names], walk_minutes=16)
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [long])
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("14.3")
    for part in ("selectedcontent", "option"):
        lines = page.locator(f"#rtA {part} span").evaluate_all("spans => spans.map(s => [s.getClientRects().length, s.getBoundingClientRect().top])")
        assert [n for n, _ in lines] == [1] * 5 and len({top for _, top in lines}) > 1, (part, lines)
        page.click("#rtA")


def test_edited_commute_is_kept(page):
    # 통근 시간과 교통비는 바로 고칠 수 있고, 거래나 근무일을 바꿔도 고친 값 그대로. 칸을 비우고 나오면 자동 값으로 돌아옴
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("7.3")
    page.fill("#tA", "45")
    page.fill("#fA", "10")
    page.click("#kindA")
    page.click(".cond h2")
    page.fill("#days", "20")
    assert values(page, "A", "t f") == ["45", "10"]
    expect(page.locator("#estA")).to_have_text("경로는 20분 (지우면 돌아와요)")
    expect(page.locator("#feA")).to_have_text("편도 교통비 1,650원 · 자동은 6.6만원 (지우면 돌아와요)")
    for box in ("#tA", "#fA"):
        page.fill(box, "")
        page.press(box, "Tab")
    assert values(page, "A", "t f") == ["20", "6.6"]


@pytest.mark.parametrize("change, expected", [
    ("다른 건물", ["20", "7.3"]), ("집 주소", ["20", "7.3"]), ("직장", ["20", "7.3"]), ("경로", ["26", "6.6"]), ("통근 수단", ["33", ""])])
def test_edited_commute_is_refilled_when_the_way_changes(page, monkeypatch, change, expected):
    # 집·직장·통근 수단·경로를 바꾸면, 고친 값은 앞의 길에 맞춘 것이므로 자동 값으로 다시 채움
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: TWO_ROUTES)
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [dict(route(33, None), rides=[], walk_minutes=33)])
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("7.3")
    page.fill("#tA", "45")
    page.fill("#fA", "10")
    if change == "다른 건물":
        pick(page, "A", "바다")
    elif change == "집 주소":
        page.fill("#qA", "무악동 7")
        page.click("#resA li.addr")
    elif change == "직장":
        pick_work(page)
    elif change == "경로":
        page.select_option("#rtA", index=1)
    else:
        page.select_option("#cmA", "walk")
    expect(page.locator("#tA")).to_have_value(expected[0])
    expect(page.locator("#fA")).to_have_value(expected[1])


def test_typed_commute_without_home_is_kept(page):
    # 건물을 고르지 않고 직접 넣은 통근 시간은 직장을 고르거나 지워도 그대로 (채울 새 시간이 없으므로)
    page.fill("#tB", "30")
    page.fill("#fB", "5")
    pick_work(page)
    assert values(page, "B", "t f") == ["30", "5"]
    page.click(".pin.W button")
    assert values(page, "B", "t f") == ["30", "5"]


def test_car_fare_is_typed(page, monkeypatch):
    # 자가용은 교통비를 모르므로 직접 넣게 하고, 넣은 값은 그대로 둠. 통행료는 보고 넣을 수 있게 계속 보임
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [dict(route(41, None), rides=[], walk_minutes=0, toll=2400)])
    pick_work(page)
    pick(page, "A", "하늘")
    page.select_option("#cmA", "car")
    expect(page.locator("#feA")).to_have_text("통행료 편도 2,400원 · 교통비는 직접 넣어 주세요")
    page.fill("#fA", "15")
    page.click(".cond h2")
    page.fill("#days", "20")
    assert values(page, "A", "t f") == ["41", "15"]
    expect(page.locator("#feA")).to_have_text("통행료 편도 2,400원")


def fill_two_homes(page):
    """면적이 다른 두 건물을 고르고 숫자를 바꿔 판정·손익분기·면적 안내가 모두 나오게 함"""
    for home, word in (("A", "하늘"), ("B", "바다")):
        pick(page, home, word)
        expect(page.locator(f"#pick{home}")).to_be_visible()
    for box, value in dict(dA=1000, rA=50, tA=20, dB=2000, rB=70, tB=50).items():
        page.fill(f"#{box}", str(value))
    expect(page.locator("#verdict")).to_contain_text("덜 듭니다")
    expect(page.locator("#areaWarn")).to_contain_text("면적 차이")


@pytest.mark.parametrize("width, height", [(1280, 585), (1366, 635), (1536, 600), (1536, 730), (1440, 790), (1920, 945)])
def test_verdict_is_not_covered(page, width, height):
    # 창이 낮아도 판정 글자가 맨 위에 보임 (v1.12.2까지 높이 800px쯤 아래에서는 지도가 덮었음)
    page.set_viewport_size({"width": width, "height": height})
    fill_two_homes(page)
    on_top = """() => { const r = document.getElementById('verdict').getBoundingClientRect();
        return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).id; }"""
    assert page.evaluate(on_top) == "verdict"


@pytest.mark.parametrize("width, height", [(1280, 620), (1366, 660), (1536, 730)])
def test_left_side_fits_in_laptop_window(page, width, height):
    # 노트북 창에서 안내 줄이 다 나와도 지도·판정·결과 카드가 스크롤 없이 한눈에 들어옴
    page.set_viewport_size({"width": width, "height": height})
    fill_two_homes(page)
    assert page.evaluate("(side => side.scrollHeight <= side.clientHeight)(document.querySelector('.side'))")
    for box in ("#map", "#verdict", "#cardA", "#cardB"):
        expect(page.locator(box)).to_be_in_viewport(ratio=0.99)


@pytest.mark.parametrize("width, size, side_by_side", [(1536, 1, True), (1440, 1, True), (1280, 0.889, True), (1200, 0.833, True), (1199, 1, False)])
def test_narrow_window_shrinks_screen(page, width, size, side_by_side):
    # 창 폭이 1200~1439px 이면 1440px 짜리 화면을 그만큼 줄여서 보여 줌. 더 좁으면 글자를 읽기 힘들어서 줄이지 않고 한 줄로 쌓음
    page.set_viewport_size({"width": 1000, "height": 730})     # 연 뒤에 창 크기를 바꿔도 따라감
    page.set_viewport_size({"width": width, "height": 730})
    page.wait_for_function("size => Math.abs(document.querySelector('h1').currentCSSZoom - size) < 0.001", arg=size)
    left, right = page.locator(".side").bounding_box(), page.locator(".inputs-col").bounding_box()
    assert (left["x"] + left["width"] < right["x"]) == side_by_side
    scrolls = page.evaluate("document.documentElement.scrollHeight > innerHeight")
    assert scrolls != side_by_side and page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_map_is_not_shrunk(page):
    # 좁은 창에서도 지도 칸은 줄이지 않음: 줄이면 카카오 지도가 누른 자리를 잘못 앎 (진짜 지도에서 재 보니 46px 어긋남). 메뉴도 누른 자리에 나옴
    page.set_viewport_size({"width": 1280, "height": 800})
    assert page.evaluate("document.getElementById('map').currentCSSZoom") == pytest.approx(1)
    page.click("#map", button="right", position={"x": 60, "y": 30})
    expect(page.locator("#mapMenuMsg")).to_have_text("서울 종로구 무악동 89")
    area, menu = page.locator("#map").bounding_box(), page.locator("#mapMenu").bounding_box()
    assert menu["x"] - area["x"] == pytest.approx(60, abs=2) and menu["y"] - area["y"] == pytest.approx(30, abs=2)


@pytest.mark.parametrize("width", [1440, 1200, 390])
def test_card_names_in_one_line(page, width):
    # 결과 카드의 이름과 금액은 금액이 커도 한 줄이고, 카드 밖으로 나가지 않음 (v1.12.3까지 '예치 이자 손/실'처럼 꺾였음)
    page.set_viewport_size({"width": width, "height": 790})
    fill_two_homes(page)
    for box, value in dict(dA=90000, tA=181, dB=90000, tB=181).items():
        page.fill(f"#{box}", str(value))
    expect(page.locator("#cardB")).to_contain_text("통근 132.7시간")
    cells = page.locator(".card td").evaluate_all("""cells => cells.map(cell => {
        const text = document.createRange();
        text.selectNodeContents(cell);
        return [cell.textContent, text.getClientRects().length, text.getBoundingClientRect().right < cell.closest('.card').getBoundingClientRect().right]; })""")
    assert len(cells) == 28 and [cell for cell in cells if cell[1:] != [1, True]] == []


def test_result_fits_on_phone(page):
    # 휴대폰 너비에서는 결과 카드를 위아래로 쌓고, 이름이 아주 길어도 화면이 옆으로 넘치지 않음
    page.set_viewport_size({"width": 390, "height": 800})
    fill_two_homes(page)
    page.fill("#nA", "가" * 40)
    expect(page.locator("#verdict")).to_contain_text("가" * 40)
    a, b = (page.locator(f"#card{home}").bounding_box() for home in "AB")
    assert a["x"] == b["x"] and a["y"] + a["height"] <= b["y"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_verdict_breaks_between_words(page):
    # 판정 글자는 띄어 쓴 곳이나 괄호 앞에서만 줄이 바뀜 (v1.12.3까지 '듭니/다', '공/과금'처럼 낱말 중간에서 바뀌었음)
    fill_two_homes(page)
    broken = page.evaluate("""() => {
        const box = document.querySelector('.verdict'), letter = document.createRange(), broken = [];
        for (let width = 250; width <= 750; width += 5) {
            box.style.width = width + 'px';
            for (const { firstChild: text } of box.querySelectorAll('p')) {
                for (let i = 0, line; i < text.length; i++) {
                    letter.setStart(text, i);
                    letter.setEnd(text, i + 1);
                    const { top } = letter.getBoundingClientRect();
                    if (top > line + 5 && !/ |.[(]/.test(text.data.slice(i - 1, i + 1))) broken.push(text.data.slice(i - 3, i) + '/' + text.data.slice(i, i + 3));
                    line = top;
                }
            }
        }
        return broken; }""")
    assert broken == []


def test_mouse_wheel_keeps_amount(page):
    # 금액 칸을 누른 채 휠을 굴리면 금액은 그대로이고 화면만 내려감 (v1.12.2까지 금액이 바뀌었음)
    page.fill("#dA", "5000")
    page.click("#dA")
    page.mouse.wheel(0, 100)
    page.wait_for_function("document.querySelector('.inputs-col').scrollTop > 0 || document.getElementById('dA').value !== '5000'")
    assert page.input_value("#dA") == "5000"


def test_tells_what_is_missing(page):
    # 안 넣은 것을 알려 주고, 넣으면 사라짐. 0 은 넣은 것으로 봄
    missing = page.locator("#missing")
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(missing).to_have_text("아직 출퇴근 시간이 빠져 있어요. 직장 주소나 편도 통근 시간을 넣으면 더해서 비교해요. "
                                 "빈칸은 0원으로 계산했어요: 관리비(A·B) · 공과금(A·B) · 교통비(A·B)")
    pick_work(page)
    expect(missing).to_have_text("빈칸은 0원으로 계산했어요: 관리비(A·B) · 공과금(A·B)")
    for box in ("mA", "mB", "uA"):
        page.fill(f"#{box}", "0")
    expect(missing).to_have_text("빈칸은 0원으로 계산했어요: 공과금(B)")
    page.fill("#uB", "12")
    expect(missing).to_be_hidden()


def test_one_blank_commute_stops_verdict(page):
    # 한 매물만 통근 시간을 모르면 0분으로 계산해 이기게 하지 않고, 무엇이 필요한지 알려 줌
    pick_work(page)
    pick(page, "A", "하늘")
    page.fill("#rB", "60")
    expect(page.locator("#verdict")).to_have_text("매물 B의 통근 시간이 있어야 비교할 수 있어요.")
    expect(page.locator("#missing")).to_have_text("빈칸은 0원으로 계산했어요: 관리비(A·B) · 공과금(A·B) · 교통비(B)")


def test_shows_when_data_was_collected(page):
    expect(page.locator("#dataInfo")).to_have_text(re.compile(r"^실거래 데이터: \d{4}-\d\d-\d\d 수집 · 최근 계약 2026-12-01 \(국토교통부\)$"))
    expect(page.locator("#dataInfo")).to_be_visible()


def test_new_search_replaces_list(page):
    page.fill("#qA", "마을")
    expect(page.locator("#resA li")).to_have_count(2)
    page.fill("#qA", "하늘")
    expect(page.locator("#resA li")).to_have_count(1)


def test_places_are_sent_in_body(page):
    # 직장 이름과 좌표는 주소가 아니라 본문으로 보냄 (서버 접속 기록에 남지 않게). 집에서는 좌표만 보냄
    asked = []
    page.on("request", lambda r: asked.append((unquote(r.url), r.post_data)))
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    pick_work(page)
    expect(page.locator("#tA")).to_have_value("20")
    home, work = dict(latitude=37.57, longitude=126.96), dict(latitude=37.566, longitude=126.978)
    sent = [(url.removeprefix(SITE), json.loads(body)) for url, body in asked if body]
    assert sent[:2] == [("/geocode", dict(query="우리회사", near=home)), ("/route", dict(start=home, end=work, mode="transit"))]
    assert not [url for url, _ in asked if re.search(r"우리회사|37\.5|126\.9", url)]


@pytest.mark.parametrize("button, shown", [("#resA li", "신규 계약"), ("#resA li.addr", "직접 입력"), (".pin.A button", "")],
                         ids=["건물", "주소", "지우기"])
def test_choosing_stops_waiting_search(page, button, shown):
    # 글자를 고치자마자 고르거나 지우면, 0.3초 뒤에 시작하려던 검색을 그만둠 (그대로 두면 방금 나온 안내가 지워지고 목록이 다시 열림)
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    page.fill("#qA", "무악동 89")
    page.wait_for_selector("#resA li.addr")
    page.evaluate("""button => {
        const box = document.getElementById('qA');
        box.value = '무악동 8';
        box.dispatchEvent(new Event('input'));
        document.querySelector(button).click();
    }""", button)
    page.wait_for_timeout(500)
    expect(page.locator("#resA")).to_be_hidden()
    status = page.inner_text("#sA")
    assert shown in status if shown else status == ""


def test_late_search_result_is_dropped(page):
    # 이미 물어본 검색의 답이 늦게 와도, 그 사이 집을 지웠으면 목록을 열지 않음
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    late = []
    page.route("**/buildings?*", late.append)             # 답을 붙잡아 둠
    with page.expect_request("**/buildings?*"):
        page.fill("#qA", "바다")
    page.click(".pin.A button")
    with page.expect_response("**/buildings?*"):
        late[0].fallback()                                # 이제 답을 보냄
    page.wait_for_timeout(100)
    expect(page.locator("#resA")).to_be_hidden()
    assert page.inner_text("#sA") == ""


def test_choose_with_keyboard(page, monkeypatch):
    # 직장 목록과 건물 목록 모두 Tab 으로 옮겨 가서 Enter 로 고를 수 있음
    lot = "서울 중구 정동 1"
    monkeypatch.setattr(api, "find_workplace", lambda query, near: [WORK, dict(WORK, name=lot, address=lot, category="주소")])
    page.fill("#work", "우리회사")
    page.press("#work", "Enter")
    expect(page.locator("#workRes li")).to_have_text(["우리회사서울 중구 태평로1가 31 · 회사", "서울 중구 정동 1주소"])
    page.press("#workBtn", "Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#workMsg")).to_have_text("직장: 우리회사 (서울 중구 태평로1가 31)")
    expect(page.locator("#workRes")).to_be_hidden()
    page.fill("#qA", "하늘")
    page.wait_for_selector("#resA li")
    page.press("#qA", "Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#nA")).to_have_value("하늘아파트")
    expect(page.locator("#resA")).to_be_hidden()


def test_new_home_clears_old_values(page, monkeypatch):
    # 건물을 바꿨는데 새 거래와 위치를 못 받아도 앞 건물의 값이 남지 않음 (v1.10까지 남았음)
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("7.3")
    monkeypatch.setattr(api, "find_building_location", lambda *building: None)
    page.route("**/deals?*", lambda asked: asked.abort())
    pick(page, "A", "바다")
    expect(page.locator("#estA")).to_contain_text("위치를 찾지 못했어요")
    expect(page.locator("#sA")).to_contain_text("거래를 불러오지 못했어요")
    assert values(page, "A") == ["", "", "", ""]


def test_deal_buttons_fill_that_deal(page):
    # 계약 구분(신규 ⇄ 갱신)과 계약 유형(월세 ⇄ 전세) 단추를 누르면 그 거래의 금액으로 바뀜
    pick(page, "A", "하늘")
    expect(page.locator("#dA")).to_have_value("10000")
    page.click("#kindA")
    assert values(page, "A", "d r") == ["9000", "70"]
    page.click("#typeA")
    assert values(page, "A", "d r") == ["50000", "0"]
    expect(page.locator("#sA")).to_contain_text("전세 갱신이 없어 신규")


def test_pick_home_on_map(page):
    # 지도 우클릭 → 매물 A로 → 그 번지의 실거래 건물을 누르면 금액까지 채움
    page.click("#map", button="right")
    page.click("#mapMenu >> text=매물 A로")
    expect(page.locator("#nA")).to_have_value("무악동 89")
    page.click("#resA li >> text=하늘아파트")
    expect(page.locator("#dA")).to_have_value("10000")


@pytest.mark.parametrize("sido, gu, dong, main, sub, shown, code, name, deposit", [
    ("세종특별자치시", "세종시", "보람동", "718", "", "세종 보람동 718", "36110", "가온마을", "7000"),
    ("전북특별자치도", "전주시 완산구", "서노송동", "568", "1", "전북 전주시 완산구 서노송동 568-1", "52111", "한옥마을", "3000"),
])
def test_pick_home_on_map_where_sido_name_is_long(page, sido, gu, dong, main, sub, shown, code, name, deposit):
    # 카카오가 시·도 이름을 길게 주는 곳(세종·전북 등)을 눌러도 그 번지의 실거래 건물을 찾음. 세종은 주소 글자에 '세종시'가 없음
    city = "" if gu == "세종시" else f"{gu} "
    page.evaluate("spot => { kakao.spot = spot; }", dict(
        address_name=f"{sido} {city}{dong} {main}{sub and '-' + sub}", region_1depth_name=sido, region_2depth_name=gu,
        region_3depth_name=dong, mountain_yn="N", main_address_no=main, sub_address_no=sub))
    page.click("#map", button="right")
    expect(page.locator("#mapMenuMsg")).to_have_text(shown)
    with page.expect_request(lambda r: "/buildings?" in r.url and f"region_code={code}" in r.url):     # 그 지역 안에서만 찾음
        page.click("#mapMenu >> text=매물 A로")
    page.click(f"#resA li >> text={name}")
    expect(page.locator("#dA")).to_have_value(deposit)


def test_sejong_has_no_city_boxes(page):
    # 세종은 시·군·구가 없으므로 둘째·셋째 칸을 '-'로 꺼 둠. 고르면 세종의 건물만 나옴
    page.select_option("#sdA", "세종")
    for box in ("#ctA", "#guA"):
        expect(page.locator(box)).to_be_disabled()
        expect(page.locator(f"{box} option")).to_have_text(["-"])
    page.fill("#qA", "마을")
    expect(page.locator("#resA li")).to_have_text(["가온마을아파트 · 세종 보람동 718 · 거래 1건"])
    page.select_option("#sdA", "경기")                    # 다른 시·도로 바꾸면 다시 켜짐
    expect(page.locator("#ctA")).to_be_enabled()
    expect(page.locator("#guA option")).to_have_text(["구"])


@pytest.mark.parametrize("width", [1440, 1200])
def test_long_sido_name_fits_in_one_line(page, width):
    # 칸이 가장 좁은 창과 가장 많이 줄인 창에서도 '전남광주'와 '전남광주 전체'가 두 줄로 꺾이지 않음 (꺾이면 칸이 높아짐)
    page.set_viewport_size({"width": width, "height": 790})
    heights = []
    for sido in ("서울", "전남광주"):
        page.select_option("#sdA", sido)
        heights.append(page.evaluate("document.getElementById('sdA').offsetHeight"))
    assert heights[0] == heights[1]


@pytest.mark.parametrize("count, hint", [(9, ""), (10, " · 시·구 이름도 넣으면 더 좁혀져요")])
def test_hint_when_ten_places(page, monkeypatch, count, hint):
    # 직장이나 집 주소의 후보가 10곳까지 나오면(더 있을 수 있음) 좁히는 방법을 알려 줌
    places = [dict(WORK, name=f"중앙로 {i}", lot=None) for i in range(count)]
    monkeypatch.setattr(api, "find_workplace", lambda query, near: places)
    monkeypatch.setattr(api, "find_home", lambda query, region: places)
    page.fill("#work", "중앙로 100")
    page.click("#workBtn")
    expect(page.locator("#workMsg")).to_have_text(f"후보 {count}개 · 클릭해서 선택{hint}")
    page.fill("#qA", "중앙로 100")
    page.click("#resA li.addr")
    expect(page.locator("#sA")).to_have_text(f"주소 {count}곳 · 클릭해서 선택{hint}")


def test_area_comes_from_deal(page):
    # 면적은 고른 거래의 값을 씀. 거래가 없는 집(주소로 찾은 집)은 면적을 모르므로 평당 비용이 나오지 않음
    per = page.locator("#cardA .per")
    pick(page, "A", "하늘")
    expect(per).to_contain_text("18.2평")
    page.fill("#qA", "무악동 7")
    page.click("#resA li.addr")
    expect(page.locator("#nA")).to_have_value("무악동 7")
    page.fill("#dA", "10000")
    expect(page.locator("#cardA b")).to_be_visible()
    expect(per).to_be_hidden()


def test_find_home_by_address(page):
    # 실거래에 없는 집을 주소로 고르면 앞 건물의 거래로 채운 값은 비우고, 직접 고친 값은 남김
    pick(page, "A", "하늘")
    expect(page.locator("#dA")).to_have_value("10000")
    page.fill("#rA", "77")
    page.fill("#qA", "무악동 7")
    page.click("#resA li.addr")
    expect(page.locator("#nA")).to_have_value("무악동 7")
    assert values(page, "A", "d r") == ["", "77"]


def test_removing_pin_clears_home(page):
    # 자동으로 채운 값만 비우고, 직접 고친 값(교통비)은 남김
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("7.3")
    page.fill("#fA", "10")
    page.click(".pin.A button")
    assert values(page, "A") == ["", "", "", "10"] and page.input_value("#nA") == ""
    expect(page.locator(".pin")).to_have_count(1)         # 직장만 남음


def test_route_limit_uses_estimate(page, monkeypatch):
    # 카카오 하루 한도를 다 쓰면 통근은 직선거리로 추정하고, 요금을 모르는 교통비는 빈칸
    def over_limit(*points):
        raise KakaoQuotaError("HTTP 429")
    monkeypatch.setattr(api, "find_transit_routes", over_limit)
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#estA")).to_contain_text("(오늘 경로 한도 끝 → 직선 추정)")
    expect(page.locator("#feA")).to_have_text("교통비는 직접 넣어 주세요")
    assert values(page, "A", "t f") == ["17", ""]
    page.fill("#tA", "40")                                # 직접 고친 값은 추정으로 덮지 않음
    assert values(page, "A", "t f") == ["40", ""]
    expect(page.locator("#estA")).to_have_text("대중교통 추정은 약 17분 (오늘 경로 한도 끝 → 직선 추정)")


KTX = "KTX와 고속·시외버스는 빠졌을 수 있어요. 타신다면 통근 시간과 교통비를 고쳐 주세요."


def test_far_commute_tells_about_ktx(page, monkeypatch):
    # 직선 40km 를 넘는 대중교통: 받은 시간을 쓰되 KTX 가 빠졌다고 알려 줌. 시간을 고치거나 자가용으로 바꾸거나 가까워지면 사라짐
    note = page.locator("#farA")
    pick_work(page)
    pick(page, "A", "파도")
    expect(page.locator("#tA")).to_have_value("50")
    expect(note).to_have_text(KTX)
    page.fill("#tA", "160")
    expect(note).to_be_hidden()
    page.fill("#tA", "")
    page.press("#tA", "Tab")
    expect(note).to_have_text(KTX)
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [dict(route(300, None), toll=20000)])
    page.select_option("#cmA", "car")
    expect(page.locator("#tA")).to_have_value("300")
    expect(note).to_be_hidden()
    page.select_option("#cmA", "walk")                    # 걸어갈 길은 없음 → 앞의 300분이 남지 않음
    expect(page.locator("#tA")).to_have_value("")
    page.select_option("#cmA", "transit")
    expect(note).to_have_text(KTX)
    pick(page, "A", "하늘")
    expect(page.locator("#tA")).to_have_value("20")
    expect(note).to_be_hidden()


@pytest.mark.parametrize("mode, limit, why", [("transit", False, "경로를 찾지 못했어요"), ("transit", True, "오늘 경로 한도가 끝났어요"),
                                              ("car", False, "경로를 찾지 못했어요")])
def test_far_commute_without_route_is_left_blank(page, monkeypatch, mode, limit, why):
    # 멀면 직선거리로 추정하지 않고 빈칸으로 둠 (강릉 → 서울이 696분으로 나오던 것). 안내는 넣어야 할 것만 말함
    def no_route(*points):
        if limit:
            raise KakaoQuotaError("HTTP 429")
        return []
    pick_work(page)
    pick(page, "B", "하늘")
    expect(page.locator("#tB")).to_have_value("20")
    monkeypatch.setattr(api, "find_transit_routes", no_route)
    monkeypatch.setattr(api, "find_car_routes", no_route)
    page.select_option("#cmA", mode)
    pick(page, "A", "파도")
    line, todo = page.locator("p.est:has(#estA)"), page.locator("#farA")
    expect(line).to_have_text(why)
    expect(todo).to_have_text("통근 시간과 교통비를 직접 넣어 주세요.")
    assert values(page, "A", "t f") == ["", ""]
    expect(page.locator("#verdict")).to_have_text("매물 A의 통근 시간이 있어야 비교할 수 있어요.")
    page.fill("#tA", "160")
    expect(todo).to_have_text("교통비를 직접 넣어 주세요.")
    page.fill("#fA", "50")
    expect(todo).to_be_hidden()
    expect(line).to_have_text(why)
    assert values(page, "A", "t f") == ["160", "50"]
    expect(page.locator("#verdict")).to_contain_text("덜 듭니다")
    monkeypatch.setattr(api, "find_transit_routes", lambda *points: [route(20, 1650)])          # 가까운 집으로 바꾸면 안내가 사라지고 새 값이 들어감
    monkeypatch.setattr(api, "find_car_routes", lambda *points: [route(20, 1650)])
    pick(page, "A", "하늘")
    expect(page.locator("#tA")).to_have_value("20")
    expect(todo).to_be_hidden()


def test_walk_has_no_fare(page, monkeypatch):
    # 걸으면 교통비가 없으므로 "교통비는 직접 넣어 주세요"를 붙이지 않음. 너무 멀어서 길이 없어도 마찬가지
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [dict(route(40, None), rides=[], walk_minutes=40, distance=2600)])
    line = page.locator("p.est:has(#estA)")
    pick_work(page)
    pick(page, "A", "하늘")
    page.select_option("#cmA", "walk")
    expect(line).to_have_text("카카오 도보 경로 2.6km")
    monkeypatch.setattr(api, "find_walk_routes", lambda *points: [])
    pick(page, "A", "파도")
    expect(line).to_have_text("경로를 찾지 못했어요")
    expect(page.locator("#farA")).to_have_text("통근 시간을 직접 넣어 주세요.")


def map_spot(page):
    """지도의 지금 단계와 한가운데 [단계, 위도, 경도]"""
    return page.evaluate("[map.getLevel(), map.getCenter().getLat(), map.getCenter().getLng()]")


@pytest.mark.parametrize("sido, city, spot", [("부산", "", [10, 35.18, 129.07]), ("경북", "", [12, 36.57, 128.5]), ("제주", "", [11, 33.48, 126.49]),
                                              ("세종", "", [8, 36.48, 127.28]), ("경기", "성남시", [8, 37.42, 127.12])])
def test_region_moves_map(page, sido, city, spot):
    # 지역을 고르면 지도도 그 지역으로. 시·도만 고르면 통째로 보이게 멀리, 시·군·구까지 고르면 가까이
    page.select_option("#sdA", sido)
    if city:
        page.select_option("#ctA", city)
    page.wait_for_timeout(50)
    assert map_spot(page) == spot
    page.select_option("#sdA", "")                        # '전체'로 돌리면 보던 곳 그대로
    page.wait_for_timeout(50)
    assert map_spot(page) == spot


def test_region_does_not_move_map_after_choosing(page):
    # 직장이나 매물을 하나라도 고른 뒤에는 지역을 바꿔도 고른 곳이 그대로 보임. ✕ 로 모두 지우면 다시 움직임
    pick_work(page)
    before = map_spot(page)
    page.select_option("#sdA", "부산")
    page.wait_for_timeout(50)
    assert map_spot(page) == before
    page.click(".pin.W button")
    page.select_option("#sdA", "대구")
    page.wait_for_timeout(50)
    assert map_spot(page) == [10, 35.87, 128.6]
    pick(page, "B", "하늘")
    expect(page.locator(".pin.B")).to_be_visible()
    before = map_spot(page)
    page.select_option("#sdA", "부산")
    page.wait_for_timeout(50)
    assert map_spot(page) == before


def test_late_region_answer_is_dropped(page):
    # 카카오의 답이 늦게 왔는데 그 사이 지역을 또 바꾸거나 매물을 골랐으면 지도를 옮기지 않음
    start = map_spot(page)
    page.evaluate("kakao.waiting = []")
    page.select_option("#sdA", "부산")
    page.select_option("#sdA", "")
    page.evaluate("kakao.waiting.shift()()")
    assert map_spot(page) == start
    page.select_option("#sdA", "부산")
    page.select_option("#sdA", "대구")
    page.evaluate("kakao.waiting.reverse().forEach(answer => answer())")          # 부산의 답이 더 늦게 옴
    assert map_spot(page) == [10, 35.87, 128.6]
    page.evaluate("kakao.waiting = []")
    page.select_option("#sdA", "")
    page.select_option("#sdB", "부산")
    pick(page, "A", "하늘")
    expect(page.locator(".pin.A")).to_be_visible()
    page.evaluate("kakao.waiting.forEach(answer => answer())")
    assert map_spot(page)[1:] == [37.57, 126.96]


def wheel_on_map(page):
    page.hover("#map")
    page.mouse.wheel(0, 100)
    page.wait_for_function("mapMoved")


def test_first_place_comes_close(page, monkeypatch):
    # 시·도를 골라 멀리 보던 중에 한 곳을 고르면 8단계로 다가감. 그보다 가깝거나, 사용자가 휠로 맞춰 둔 크기면 그대로
    monkeypatch.setattr(api, "region_center", lambda region: None)

    def pick_home():
        pick(page, "B", "하늘")
        expect(page.locator(".pin.B")).to_be_visible()
        expect(page.locator("#dB")).to_have_value("10000")
        page.wait_for_timeout(200)                        # 결과 칸이 커지면서 지도가 다시 맞춰질 때까지
        spot = map_spot(page)
        page.click(".pin.B button")
        return spot

    wheel_on_map(page)                                    # 지역을 고르기 전에 움직인 것은 상관없음
    page.select_option("#sdA", "경북")
    page.wait_for_timeout(50)
    assert map_spot(page)[0] == 12
    assert pick_home() == [8, 37.57, 126.96]
    page.evaluate("map.setLevel(5)")
    page.evaluate("mapMoved = false")
    assert pick_home() == [5, 37.57, 126.96]
    page.evaluate("map.setLevel(11)")
    wheel_on_map(page)
    assert pick_home() == [11, 37.57, 126.96]
    page.select_option("#sdA", "제주")                    # 직장 한 곳을 골라도 마찬가지로 다가감
    page.wait_for_timeout(50)
    assert map_spot(page)[0] == 11
    pick_work(page)
    assert map_spot(page) == [8, 37.566, 126.978]


def test_map_does_not_jump_while_waiting(page):
    # 직장이 있을 때 매물을 고르면, 위치를 기다리는 사이에 직장으로 다가갔다가 다시 멀어지지 않음
    pick_work(page)
    page.evaluate("""() => {
        window.levels = [];
        map.setLevel(12);
        map.setLevel = level => { levels.push(level); };
    }""")
    pick(page, "A", "파도")
    expect(page.locator(".pin.A")).to_be_visible()
    assert page.evaluate("levels") == []


def test_scrollbars_follow_dark_mode(page):
    # 이 값이 없으면 어두운 화면에서도 스크롤 막대가 하얗게 보임
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "light dark"


def test_works_without_map(page):
    # 카카오 지도를 못 불러와도 검색·통근·판정은 그대로 됨
    page.route("**/dapi.kakao.com/**", lambda asked: asked.abort())
    page.reload()
    expect(page.locator("#mapMsg")).to_contain_text("지도를 불러오지 못했어요")
    page.select_option("#sdA", "서울")                    # 지역을 골라도 멈추지 않음
    page.select_option("#sdA", "")
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#verdict")).to_contain_text("매물 B(바다 오피스텔)가 한 달에 20.6만원 덜 듭니다.")


def test_link_preview(page):
    # 메신저에 주소를 보냈을 때 같이 나오는 제목과 설명
    for name in ("og:title", "og:description", "og:url"):
        assert page.locator(f'meta[property="{name}"]').get_attribute("content")
