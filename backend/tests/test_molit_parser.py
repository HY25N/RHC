# molit_parser.py 시험: 국토부 응답(XML)에서 거래 칸 읽기 (인터넷 안 씀, 가짜 XML)

from molit_parser import parse_real_estate_xml


def xml(*items):
    """<item> 여러 개를 국토부 응답 모양으로 감쌈"""
    return f"<response><body><items>{''.join(items)}</items></body></response>"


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
