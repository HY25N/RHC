# 화면 시험: 진짜 브라우저(크롬, 없으면 엣지)로 화면을 열어 사람처럼 고르고 누른 뒤, 보이는 값이 맞는지 봄
# 서버는 진짜 코드(api.app)에 작은 가짜 DB, 카카오는 가짜 답과 가짜 지도(fake_kakao_map.js) → 키·인터넷·포트가 필요 없음

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error, expect, sync_playwright

import api
import database
from helpers import deal
from kakao_route import KakaoQuotaError

SITE = "http://rhc.test"                                  # 진짜로 있는 주소가 아님. 모든 요청을 아래 answer 가 대신 받음
FAKE_MAP = (Path(__file__).parent / "fake_kakao_map.js").read_text(encoding="utf-8")

SKY = dict(building_name="하늘아파트", dong="무악동", jibun="89", exclusive_area=59.9)
SEA = dict(building_name="바다 오피스텔", house_type="오피스텔", region_code="41135", dong="정자동", jibun="5", exclusive_area=25.2)
SEJONG = dict(building_name="가온마을", region_code="36110", dong="보람동", jibun="718")
JEONJU = dict(building_name="한옥마을", region_code="52111", dong="서노송동", jibun="568-1")
DEALS = [
    deal(**SKY, deal_month=12, deposit=10000, monthly_rent=80),
    deal(**SKY, deal_month=11, deposit=9000, monthly_rent=70, contract_type="갱신"),
    deal(**SKY, deal_month=10, deposit=50000, monthly_rent=0),
    deal(**SEA, deal_month=12, deposit=1000, monthly_rent=60),
    deal(**SEJONG, deposit=7000), deal(**JEONJU, deposit=3000),
]
SPOTS = {"하늘아파트": (37.57, 126.96), "바다 오피스텔": (37.36, 127.11), "가온마을": (36.48, 127.29), "한옥마을": (35.82, 127.15)}
WORK = dict(name="우리회사", address="서울 중구 태평로1가 31", category="회사", latitude=37.566, longitude=126.978, approx=False)


def route(minutes, fare):
    line = dict(walk=False, points=[[37.57, 126.961], [37.566, 126.977]])
    return dict(minutes=minutes, ride_minutes=minutes - 6, walk_minutes=6, summary="1호선", fare=fare, fare_max=None,
                distance=9000, toll=None, lines=[line])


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


def fill_two_homes(page):
    """건물을 고르지 않고 숫자만 넣어 판정·손익분기·면적 안내가 모두 나오게 함"""
    for box, value in dict(dA=1000, rA=50, tA=20, qmA=60, dB=2000, rB=70, tB=50, qmB=30).items():
        page.fill(f"#{box}", str(value))
    expect(page.locator("#verdict")).to_contain_text("덜 듭니다")


@pytest.mark.parametrize("width, height", [(1536, 600), (1536, 730), (1440, 790), (1920, 945)])
def test_verdict_is_not_covered(page, width, height):
    # 창이 낮아도 판정 글자가 맨 위에 보임 (v1.12.2까지 높이 800px쯤 아래에서는 지도가 덮었음)
    page.set_viewport_size({"width": width, "height": height})
    fill_two_homes(page)
    on_top = """() => { const r = document.getElementById('verdict').getBoundingClientRect();
        return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).id; }"""
    assert page.evaluate(on_top) == "verdict"


def test_left_side_fits_in_laptop_window(page):
    # 1536×730 창에서 지도·판정·결과 카드가 스크롤 없이 한눈에 들어옴
    fill_two_homes(page)
    assert page.evaluate("(side => side.scrollHeight <= side.clientHeight)(document.querySelector('.side'))")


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


def test_long_sido_name_fits_in_one_line(page):
    # 한 화면 배치에서 가장 좁은 창에서도 '전남광주'와 '전남광주 전체'가 두 줄로 꺾이지 않음 (꺾이면 칸이 높아짐)
    page.set_viewport_size({"width": 1440, "height": 790})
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
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#fA")).to_have_value("7.3")
    page.click(".pin.A button")
    assert values(page, "A") == ["", "", "", ""] and page.input_value("#nA") == ""
    expect(page.locator(".pin")).to_have_count(1)         # 직장만 남음


def test_route_limit_uses_estimate(page, monkeypatch):
    # 카카오 하루 한도를 다 쓰면 통근은 직선거리로 추정하고, 요금을 모르는 교통비는 빈칸
    def over_limit(*points):
        raise KakaoQuotaError("HTTP 429")
    monkeypatch.setattr(api, "find_transit_routes", over_limit)
    pick_work(page)
    pick(page, "A", "하늘")
    expect(page.locator("#estA")).to_contain_text("(오늘 경로 한도 끝 → 직선 추정)")
    assert values(page, "A", "t f") == ["17", ""]


def test_works_without_map(page):
    # 카카오 지도를 못 불러와도 검색·통근·판정은 그대로 됨
    page.route("**/dapi.kakao.com/**", lambda asked: asked.abort())
    page.reload()
    expect(page.locator("#mapMsg")).to_contain_text("지도를 불러오지 못했어요")
    pick_work(page)
    pick(page, "A", "하늘")
    pick(page, "B", "바다")
    expect(page.locator("#verdict")).to_contain_text("매물 B(바다 오피스텔)가 한 달에 20.6만원 덜 듭니다.")


def test_link_preview(page):
    # 메신저에 주소를 보냈을 때 같이 나오는 제목과 설명
    for name in ("og:title", "og:description", "og:url"):
        assert page.locator(f'meta[property="{name}"]').get_attribute("content")
