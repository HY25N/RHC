# molit_parser.py 시험: 국토부 응답(XML)에서 거래 칸 읽기, 집 종류마다 다른 API(https), 429면 기다렸다 다시, 끝까지 못 받으면 실패로 알림 (인터넷 안 씀, 가짜 XML)

from types import SimpleNamespace

import pytest

import molit_parser
from molit_parser import DailyLimitError, fetch_real_estate_data, parse_real_estate_xml


def xml(*items):
    """<item> 여러 개를 국토부 응답 모양으로 감쌈"""
    return f"<response><body><items>{''.join(items)}</items></body></response>"


def page(total, *items):
    """전체 건수(totalCount)가 total인 응답의 한 쪽"""
    return xml(*items).replace("</body>", f"<totalCount>{total}</totalCount></body>")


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
    assert d["monthly_rent"] == 120 and d["deal_type"] == "월세"
    assert parse_real_estate_xml(xml(item()))[0]["deal_type"] == "전세"
    assert (d["building_name"], d["dong"], d["jibun"], d["floor"]) == ("경희궁자이(2단지)", "홍파동", "199", "12")


# ---------- 집 종류 (아파트·오피스텔·연립다세대) ----------

@pytest.mark.parametrize("house_type, tag", [("아파트", "aptNm"), ("오피스텔", "offiNm"), ("연립다세대", "mhouseNm")])
def test_parse_name_tag_by_house_type(house_type, tag):
    # 건물 이름이 든 칸만 다르고 나머지 칸은 같음
    [d] = parse_real_estate_xml(xml(item(**{"aptNm": None, tag: "현대빌라"})), house_type)
    assert (d["building_name"], d["house_type"]) == ("현대빌라", house_type)
    assert (d["dong"], d["jibun"], d["deposit"]) == ("홍파동", "199", 80000)


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code, self.text = status_code, text


@pytest.fixture
def molit(monkeypatch):
    """가짜 국토부. answers 에 넣은 응답을 차례로 돌려주고, 부른 주소(urls)와 기다린 시간(waits)을 적어 둠"""
    fake = SimpleNamespace(answers=[], urls=[], waits=[])
    monkeypatch.setenv("MOLIT_API_KEY", "TESTKEY")
    monkeypatch.setattr(molit_parser.requests, "get", lambda url, timeout: fake.urls.append(url) or fake.answers.pop(0))
    monkeypatch.setattr(molit_parser.time, "sleep", fake.waits.append)
    return fake


@pytest.mark.parametrize("house_type, api, tag", [
    ("아파트", "RTMSDataSvcAptRent", "aptNm"),
    ("오피스텔", "RTMSDataSvcOffiRent", "offiNm"),
    ("연립다세대", "RTMSDataSvcRHRent", "mhouseNm"),
])
def test_fetch_calls_api_of_house_type(molit, house_type, api, tag):
    molit.answers = [FakeResponse(text=xml(item(**{"aptNm": None, tag: "현대빌라"})))]
    [d], complete = fetch_real_estate_data("202612", "11500", house_type)
    assert complete
    assert molit.urls[0].startswith(f"https://apis.data.go.kr/1613000/{api}/get{api}?")      # 키가 주소에 들어가므로 꼭 https
    assert "LAWD_CD=11500" in molit.urls[0] and "DEAL_YMD=202612" in molit.urls[0]
    assert (d["building_name"], d["house_type"]) == ("현대빌라", house_type)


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
    monkeypatch.setattr(molit_parser.requests, "get", no_answer)
    assert fetch_real_estate_data("202612", "11110") == ([], False)
    assert "TESTKEY" not in capsys.readouterr().out                         # 화면에 키를 남기지 않음


def test_second_page_failure_keeps_first_page(molit):
    # 1,000건이 넘는 달: 첫 쪽만 받고 실패하면 받은 것은 돌려주되 '끝까지 받음'이 아님
    molit.answers = [FakeResponse(text=page(1500, item())), FakeResponse(500)]
    deals, complete = fetch_real_estate_data("202612", "11110")
    assert len(deals) == 1 and not complete


def test_month_without_deals_is_complete(molit):
    # 거래가 원래 0건인 달은 실패가 아님
    molit.answers = [FakeResponse(text=page(0))]
    assert fetch_real_estate_data("202612", "11110") == ([], True)
