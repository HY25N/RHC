# regions.py 시험: 지역 목록 표(번호·시·도·시·군·구)가 빠지거나 겹치지 않는지, 번호 ↔ 이름 바꾸기

import re
from collections import Counter

import pytest

from regions import REGIONS, SIDOS, region_codes, region_name, sido_name, word_regions


def test_region_table_is_complete():
    assert Counter(sido for _, sido, _ in REGIONS) == {"서울": 25, "경기": 47, "인천": 11}
    assert len({code for code, _, _ in REGIONS}) == 83                          # 같은 번호가 두 번 없음
    assert len({(sido, name) for _, sido, name in REGIONS}) == 83               # 같은 이름도 두 번 없음


def test_region_table_shape():
    first_two = {"서울": "11", "경기": "41", "인천": "28"}
    for code, sido, name in REGIONS:
        assert re.fullmatch(r"\d{5}", code) and code.startswith(first_two[sido]), name
        assert re.fullmatch(r"\S+[시군구]|\S+시 \S+구", name), name             # 강남구 · 가평군 · 성남시 분당구


def test_first_digits_belong_to_one_place():
    # 화면은 '경기 전체'를 41, '성남시 전체'를 4113 으로 보냄 → 앞자리가 다른 곳과 섞이면 안 됨
    for code, sido, name in REGIONS:
        city = name.split()[0]
        assert {s for c, s, _ in REGIONS if c.startswith(code[:2])} == {sido}
        if " " in name:
            assert {n.split()[0] for c, _, n in REGIONS if c.startswith(code[:4])} == {city}, name


def test_cities_with_gu_have_no_row_of_their_own():
    # 국토부는 '성남시 전체' 번호로는 거래를 주지 않음 → 구가 있는 시는 구마다 한 줄
    cities = {name.split()[0] for _, _, name in REGIONS if " " in name}
    assert cities == {"수원시", "성남시", "안양시", "부천시", "안산시", "고양시", "용인시", "화성시"}
    assert not cities & {name for _, _, name in REGIONS}


@pytest.mark.parametrize("code, name", [
    ("11680", "서울 강남구"), ("41135", "경기 성남시 분당구"), ("41820", "경기 가평군"),
    ("41597", "경기 화성시 동탄구"), ("28125", "인천 제물포구"), ("28155", "인천 영종구"), ("28275", "인천 서해구"), ("28290", "인천 검단구"),
    ("41", "경기"), ("11", "서울"), ("28", "인천"),                             # 앞 두 자리 = 시·도
    ("4113", "경기 성남시"), ("4159", "경기 화성시"), ("4119", "경기 부천시"),  # 앞 네 자리 = 구가 있는 시
    ("28260", ""), ("41590", ""), ("99999", ""), ("", ""),                      # 없어진 번호(옛 인천 서구, 옛 화성시)와 없는 번호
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


def test_sido_name():
    assert SIDOS == ("서울", "경기", "인천")
    assert [sido_name(w) for w in ("경기", "경기도", "서울특별시", "인천시")] == ["경기", "경기", "서울", "인천"]
    assert [sido_name(w) for w in ("경기광주", "서울숲", "부산", "강남구", "")] == [""] * 5


# ---------- 검색어의 지역 이름 알아듣기 ----------

def names(word, alone=False):
    return [region_name(c) for c in word_regions(word, alone)]


@pytest.mark.parametrize("word, expected", [
    ("강남구", ["서울 강남구"]), ("분당구", ["경기 성남시 분당구"]), ("가평군", ["경기 가평군"]), ("중구", ["서울 중구"]),
    ("과천시", ["경기 과천시"]),
])
def test_exact_name_is_always_a_region(word, expected):
    assert names(word) == names(word, alone=True) == expected


@pytest.mark.parametrize("word, expected", [
    ("분당", ["경기 성남시 분당구"]), ("강남", ["서울 강남구"]), ("광주", ["경기 광주시"]),
    ("일산", ["경기 고양시 일산동구", "경기 고양시 일산서구"]),
    ("성남", ["경기 성남시 수정구", "경기 성남시 중원구", "경기 성남시 분당구"]),
    ("중", []), ("70-2", []), ("정자동", []), ("강남구청", []), ("서구", []),
])
def test_short_name_is_a_region_only_with_other_words(word, expected):
    # '강남 자이'의 강남은 강남구. '강남' 하나만 치면 지금처럼 이름·동에서만 찾음 ('수정'·'상록'처럼 건물 이름에 흔한 말도 있어서)
    assert names(word) == expected
    assert names(word, alone=True) == []


def test_sido_word_only_with_other_words():
    assert len(word_regions("경기도", False)) == 47 and len(word_regions("인천", False)) == 11
    assert word_regions("서울", True) == []
