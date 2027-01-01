# molit_parser.py 시험: 국토부 응답(XML)에서 거래 칸 읽기, 집 종류마다 다른 API(https), 연결 이어 쓰기, 429면 기다렸다 다시, 끝까지 못 받으면 실패로 알림 (인터넷 안 씀, 가짜 XML)

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

import molit_parser
from molit_parser import DailyLimitError, fetch_real_estate_data, parse_real_estate_xml


def page(total, *items):
    """전체 건수(totalCount)가 total인 국토부 응답의 한 쪽. items 는 <item> 여러 개"""
    return ("<response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header>"
            f"<body><items>{''.join(items)}</items><totalCount>{total}</totalCount></body></response>")


def xml(*items):
    """한 쪽에 모두 들어 있는 응답"""
    return page(len(items), *items)


def item(**kw):
    """거래 하나 (필요한 칸만 바꿔서 씀). 값이 None이면 그 태그를 아예 뺌"""
    d = dict(aptNm="경희궁자이(2단지)", sggCd="11110", umdNm="홍파동", jibun="199", deposit="80,000",
             monthlyRent="0", excluUseAr="84.9", dealYear="2026", dealMonth="12", dealDay="3", floor="12",
             contractType="신규")
    d.update(kw)
    return "<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in d.items() if v is not None) + "</item>"


def test_parse_reads_contract_type():
    deals = parse_real_estate_xml(xml(item(), item(contractType="갱신"), item(contractType=" ")))
    assert [d["contract_type"] for d in deals] == ["신규", "갱신", ""]      # 공백 한 칸은 빈 값


def test_parse_without_contract_type_tag():
    deals = parse_real_estate_xml(xml(item(contractType=None)))
    assert deals[0]["contract_type"] == ""


def test_parse_existing_fields_unchanged():
    d = parse_real_estate_xml(xml(item(monthlyRent="120")))[0]
    assert d["deposit"] == 80000                                            # 쉼표 제거
    assert d["monthly_rent"] == 120
    assert (d["building_name"], d["dong"], d["jibun"], d["floor"]) == ("경희궁자이(2단지)", "홍파동", "199", "12")


# ---------- 집 종류 (아파트·오피스텔·연립다세대·단독다가구) ----------

@pytest.mark.parametrize("house_type, tag", [("아파트", "aptNm"), ("오피스텔", "offiNm"), ("연립다세대", "mhouseNm")])
def test_parse_name_tag_by_house_type(house_type, tag):
    # 건물 이름이 든 칸만 다르고 나머지 칸은 같음
    [d] = parse_real_estate_xml(xml(item(**{"aptNm": None, tag: "현대빌라"})), house_type)
    assert (d["building_name"], d["house_type"]) == ("현대빌라", house_type)
    assert (d["dong"], d["jibun"], d["deposit"]) == ("홍파동", "199", 80000)


def test_parse_multi_household():
    # 단독·다가구는 건물 이름, 번지, 층이 없고 면적 칸 이름이 다름 → 동까지만 앎
    [d] = parse_real_estate_xml(xml(item(aptNm=None, jibun=None, excluUseAr=None, floor=None, houseType="다가구", totalFloorAr="23.14", monthlyRent="50")), "단독다가구")
    assert (d["building_name"], d["jibun"], d["floor"]) == ("", "", "")
    assert (d["house_type"], d["dong"], d["exclusive_area"], d["monthly_rent"]) == ("단독다가구", "홍파동", 23.14, 50)


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code, self.text = status_code, text


@pytest.fixture
def molit(monkeypatch):
    """가짜 국토부. answers 에 넣은 응답을 차례로 돌려주고, 부른 주소(urls)와 기다린 시간(waits)을 적어 둠"""
    fake = SimpleNamespace(answers=[], urls=[], waits=[])
    monkeypatch.setenv("MOLIT_API_KEY", "TESTKEY")
    monkeypatch.setattr(molit_parser.session, "get", lambda url, timeout: fake.urls.append(url) or fake.answers.pop(0))
    monkeypatch.setattr(molit_parser.time, "sleep", fake.waits.append)
    return fake


@pytest.mark.parametrize("house_type, api, tag", [
    ("아파트", "RTMSDataSvcAptRent", "aptNm"),
    ("오피스텔", "RTMSDataSvcOffiRent", "offiNm"),
    ("연립다세대", "RTMSDataSvcRHRent", "mhouseNm"),
    ("단독다가구", "RTMSDataSvcSHRent", None),
])
def test_fetch_calls_api_of_house_type(molit, house_type, api, tag):
    molit.answers = [FakeResponse(text=xml(item(**({"aptNm": None, tag: "현대빌라"} if tag else {"aptNm": None}))))]
    [d], complete = fetch_real_estate_data("202612", "11500", house_type)
    assert complete
    assert molit.urls[0].startswith(f"https://apis.data.go.kr/1613000/{api}/get{api}?")      # 키가 주소에 들어가므로 꼭 https
    assert "LAWD_CD=11500" in molit.urls[0] and "DEAL_YMD=202612" in molit.urls[0]
    assert (d["building_name"], d["house_type"]) == ("현대빌라" if tag else "", house_type)


def test_429_waits_and_tries_again(molit, capsys):
    molit.answers = [FakeResponse(429), FakeResponse(429), FakeResponse(text=xml(item()))]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1 and complete                                     # 그 달을 건너뛰지 않음
    assert molit.waits == [10, 30]
    assert "TESTKEY" not in capsys.readouterr().out


def test_429_again_and_again_stops_collection(molit):
    molit.answers = [FakeResponse(429)] * 4
    with pytest.raises(DailyLimitError):                                    # main.py가 받아서 수집을 멈춤
        fetch_real_estate_data("202612", "11110")
    assert molit.waits == [10, 30, 60]


# ---------- 끝까지 받았는지 (못 받은 묶음은 main.py가 마지막에 알림) ----------

GATEWAY_ERROR = "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg><returnReasonCode>04</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"
MOLIT_ERROR = "<response><header><resultCode>99</resultCode><resultMsg>ERROR</resultMsg></header></response>"


@pytest.mark.parametrize("answer", [FakeResponse(403), FakeResponse(500), FakeResponse(text=GATEWAY_ERROR),
                                    FakeResponse(text=MOLIT_ERROR), FakeResponse(text="점검 중입니다")],
                         ids=["403", "500", "gateway_error", "molit_error", "not_xml"])
def test_failed_request_is_not_complete(molit, answer, capsys):
    molit.answers = [answer]
    assert fetch_real_estate_data("202612", "11110") == ([], False)
    assert "TESTKEY" not in capsys.readouterr().out


def test_no_answer_twice_is_not_complete(monkeypatch, capsys):
    def no_answer(url, timeout):
        raise molit_parser.requests.ConnectionError(url)                    # 오류 글에 키가 든 주소가 있어도
    monkeypatch.setenv("MOLIT_API_KEY", "TESTKEY")
    monkeypatch.setattr(molit_parser.session, "get", no_answer)
    assert fetch_real_estate_data("202612", "11110") == ([], False)
    assert "TESTKEY" not in capsys.readouterr().out                         # 화면에 키를 남기지 않음


def test_no_answer_once_tries_again(monkeypatch, molit):
    # 한 번 끊겨도 다시 불러서 받으면 실패가 아님
    molit.answers = [molit_parser.requests.ConnectionError(), FakeResponse(text=xml(item()))]

    def get(url, timeout):
        answer = molit.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(molit_parser.session, "get", get)
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1 and complete and molit.answers == []


def test_second_page_failure_keeps_first_page(molit):
    # 1,000건이 넘는 달: 첫 쪽만 받고 실패하면 받은 것은 돌려주되 '끝까지 받음'이 아님
    molit.answers = [FakeResponse(text=page(1500, item())), FakeResponse(500)]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1 and not complete


@pytest.mark.parametrize("text", ["<response><body/></response>", "<html><body>busy</body></html>",
                                  page(0).replace("000", "")], ids=["no_header", "html", "blank_code"])
def test_answer_without_result_code_is_not_complete(molit, text):
    # 정상이라는 표시(000)가 없으면 거래가 0건인 달로 보지 않음 (v2.4.0 까지는 수집일까지 오늘로 바뀌었음)
    molit.answers = [FakeResponse(text=text)]
    assert fetch_real_estate_data("202612", "11110") == ([], False)


def test_fewer_deals_than_total_is_not_complete(molit, capsys):
    # 국토부가 500건이라고 하고 1건만 주면 받은 것은 저장하되 '끝까지 받음'이 아님
    molit.answers = [FakeResponse(text=page(500, item()))]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1 and not complete
    assert "500건 중 1건" in capsys.readouterr().out


def test_all_pages_are_counted_together(molit):
    molit.answers = [FakeResponse(text=page(1001, *[item()] * 1000)), FakeResponse(text=page(1001, item()))]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1001 and complete


def test_broken_deal_is_skipped(molit, capsys):
    # 날짜가 비거나 면적이 숫자가 아닌 거래 때문에 같이 온 1,000건을 모두 버리지 않음. 다시 받아도 같으므로 실패로 치지 않고 알리기만 함
    molit.answers = [FakeResponse(text=xml(item(), item(dealDay=""), item(excluUseAr="-"), item(jibun="200")))]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert [d["jibun"] for d in deals] == ["199", "200"] and complete
    assert "값이 잘못된 거래 2건" in capsys.readouterr().out


def test_month_without_deals_is_complete(molit):
    # 거래가 원래 0건인 달은 실패가 아님
    molit.answers = [FakeResponse(text=page(0))]
    assert fetch_real_estate_data("202612", "11110") == ([], True)


# ---------- 연결 이어 쓰기 (요청마다 새로 연결하면 4배쯤 느림) ----------

@pytest.fixture
def web(monkeypatch):
    """내 컴퓨터 안의 작은 서버. connections = 새로 맺은 연결 수, cut = True면 답한 뒤 말없이 연결을 끊음"""
    state = SimpleNamespace(connections=0, cut=False)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"                                       # 답한 뒤에도 연결을 열어 둠

        def setup(self):
            state.connections += 1
            super().setup()

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            self.close_connection = state.cut

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    state.url = f"http://127.0.0.1:{server.server_port}/"
    yield state
    molit_parser.session.close()                                            # 열어 둔 연결을 다음 시험에 남기지 않음
    server.shutdown()
    server.server_close()


def test_requests_share_one_connection(web):
    assert [molit_parser.request_with_retry(web.url).text for _ in range(5)] == ["ok"] * 5
    assert web.connections == 1


def test_cut_connection_is_made_again(web):
    # 국토부가 쉬는 사이 연결을 끊어도 다음 요청은 새로 연결해서 됨
    web.cut = True
    assert [molit_parser.request_with_retry(web.url).text for _ in range(3)] == ["ok"] * 3
    assert web.connections == 3
