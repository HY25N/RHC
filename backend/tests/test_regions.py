# regions.py 시험: 지역 목록 표(번호·시·도·시·군·구)가 빠지거나 겹치지 않는지, 번호 ↔ 이름 바꾸기

import re
from collections import Counter

import pytest

from regions import REGIONS, region_codes, region_name


def test_region_table_is_complete():
    assert Counter(sido for _, sido, _ in REGIONS) == {"서울": 25, "경기": 47, "인천": 11}
    assert len({code for code, _, _ in REGIONS}) == 83                          # 같은 번호가 두 번 없음
    assert len({(sido, name) for _, sido, name in REGIONS}) == 83               # 같은 이름도 두 번 없음


def test_region_table_shape():
    first_two = {"서울": "11", "경기": "41", "인천": "28"}
    for code, sido, name in REGIONS:
        assert re.fullmatch(r"\d{5}", code) and code.startswith(first_two[sido]), name
        assert re.fullmatch(r"\S+[시군구]|\S+시 \S+구", name), name             # 강남구 · 가평군 · 성남시 분당구


def test_cities_with_gu_have_no_row_of_their_own():
    # 국토부는 '성남시 전체' 번호로는 거래를 주지 않음 → 구가 있는 시는 구마다 한 줄
    cities = {name.split()[0] for _, _, name in REGIONS if " " in name}
    assert cities == {"수원시", "성남시", "안양시", "부천시", "안산시", "고양시", "용인시", "화성시"}
    assert not cities & {name for _, _, name in REGIONS}


@pytest.mark.parametrize("code, name", [
    ("11680", "서울 강남구"), ("41135", "경기 성남시 분당구"), ("41820", "경기 가평군"),
    ("41597", "경기 화성시 동탄구"), ("28125", "인천 제물포구"), ("28155", "인천 영종구"), ("28275", "인천 서해구"), ("28290", "인천 검단구"),
    ("28260", ""), ("41590", ""), ("99999", ""),                                # 없어진 번호(옛 인천 서구, 옛 화성시)와 없는 번호
])
def test_region_name(code, name):
    assert region_name(code) == name


@pytest.mark.parametrize("text, codes", [
    ("강남구", ["11680"]),
    ("분당구", ["41135"]),
    ("성남시", ["41131", "41133", "41135"]),                                    # 구가 있는 시는 구 모두
    ("성남시 분당구", ["41135"]),                                               # 낱말이 모두 맞는 곳만
    ("경기 광주시", ["41610"]),
    ("서울 분당구", []), ("강남", []), ("서구", []), ("", []),                  # 정확한 이름만. '강남'처럼 '구'를 빼면 못 찾음
])
def test_region_codes(text, codes):
    assert region_codes(text) == codes


@pytest.mark.parametrize("text, count", [("서울", 25), ("서울시", 25), ("서울특별시", 25), ("경기", 47), ("경기도", 47),
                                         ("인천", 11), ("인천시", 11), ("인천광역시", 11)])
def test_region_codes_of_sido(text, count):
    assert len(region_codes(text)) == count
