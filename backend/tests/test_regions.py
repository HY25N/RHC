# regions.py 시험: 지역 목록 표(번호·시·도·시·군·구)가 빠지거나 겹치지 않는지, 번호 ↔ 이름 바꾸기, 검색어의 지역 이름 알아듣기

import re
from collections import Counter

import pytest

from regions import REGIONS, SIDOS, region_codes, region_name, sido_name, word_regions


# 시·도 → (번호 앞 두 자리, 시·군·구 수). 화면의 시·도 칸에 이 차례로 나옴
SIDO_TABLE = {
    "서울": ("11", 25), "경기": ("41", 47), "인천": ("28", 11),
    "부산": ("26", 16), "대구": ("27", 9), "대전": ("30", 5), "울산": ("31", 5), "세종": ("36", 1),
    "강원": ("51", 18), "충북": ("43", 14), "충남": ("44", 16), "전북": ("52", 15), "전남광주": ("12", 27),
    "경북": ("47", 23), "경남": ("48", 22), "제주": ("50", 2),
}


def test_region_table_is_complete():
    assert SIDOS == tuple(SIDO_TABLE)
    assert Counter(sido for _, sido, _ in REGIONS) == {sido: count for sido, (_, count) in SIDO_TABLE.items()}
    assert len({code for code, _, _ in REGIONS}) == 256                         # 같은 번호가 두 번 없음
    assert len({(sido, name) for _, sido, name in REGIONS}) == 256              # 같은 이름도 두 번 없음


def test_region_table_shape():
    for code, sido, name in REGIONS:
        assert re.fullmatch(r"\d{5}", code) and code.startswith(SIDO_TABLE[sido][0]), name
        if sido == "세종":
            assert name == ""                                                   # 카카오 주소에도 세종은 시·군·구가 없음
        else:
            assert re.fullmatch(r"\S+[시군구]|\S+시 \S+구", name), name         # 강남구 · 가평군 · 성남시 분당구


def test_first_digits_belong_to_one_place():
    # 화면은 '경기 전체'를 41, '성남시 전체'를 4113 으로 보냄 → 앞자리가 다른 곳과 섞이면 안 됨
    for code, sido, name in REGIONS:
        assert {s for c, s, _ in REGIONS if c.startswith(code[:2])} == {sido}
        if " " in name:
            assert {n.split()[0] for c, _, n in REGIONS if c.startswith(code[:4])} == {name.split()[0]}, name


def test_cities_with_gu_have_no_row_of_their_own():
    # 국토부는 '성남시 전체' 번호로는 거래를 주지 않음 → 구가 있는 시는 구마다 한 줄
    cities = {name.split()[0] for _, _, name in REGIONS if " " in name}
    assert cities == {"수원시", "성남시", "안양시", "부천시", "안산시", "고양시", "용인시", "화성시",
                      "청주시", "천안시", "전주시", "포항시", "창원시"}
    assert not cities & {name for _, _, name in REGIONS}


@pytest.mark.parametrize("code, name", [
    ("11680", "서울 강남구"), ("41135", "경기 성남시 분당구"), ("41820", "경기 가평군"),
    ("41597", "경기 화성시 동탄구"), ("28125", "인천 제물포구"), ("28155", "인천 영종구"), ("28275", "인천 서해구"), ("28290", "인천 검단구"),
    ("41", "경기"), ("11", "서울"), ("28", "인천"),                             # 앞 두 자리 = 시·도
    ("4113", "경기 성남시"), ("4159", "경기 화성시"), ("4119", "경기 부천시"),  # 앞 네 자리 = 구가 있는 시
    ("26350", "부산 해운대구"), ("27720", "대구 군위군"), ("48125", "경남 창원시 마산합포구"), ("4812", "경남 창원시"),
    ("12240", "전남광주 서구"), ("12", "전남광주"), ("501", "제주"),            # 제주시·서귀포시의 공통 앞자리는 세 자리
    ("36110", "세종"), ("36", "세종"),                                          # 세종은 시·군·구가 빈칸
    ("28260", ""), ("41590", ""), ("29110", ""), ("46110", ""), ("42110", ""),  # 없어진 번호 (옛 인천 서구·화성시·광주 동구·목포시·춘천시)
    ("99999", ""), ("", ""),                                                    # 없는 번호
])
def test_region_name(code, name):
    assert region_name(code) == name


@pytest.mark.parametrize("text, codes", [
    ("강남구", ["11680"]),
    ("분당구", ["41135"]),
    ("성남시", ["41131", "41133", "41135"]),                                    # 구가 있는 시는 구 모두
    ("성남시 분당구", ["41135"]),                                               # 낱말이 모두 맞는 곳만
    ("경기 광주시", ["41610"]), ("광주 동구", ["12210"]), ("전남 목포시", ["12110"]), ("전남광주 목포시", ["12110"]),
    ("서구", ["26140", "27170", "30170", "12240"]),                             # 이름이 같은 구가 있는 네 도시 모두
    ("고성군", ["51820", "48820"]), ("경남 고성군", ["48820"]),
    ("세종", ["36110"]), ("세종시", ["36110"]), ("세종특별자치시", ["36110"]),
    ("제주시", ["50110"]), ("제주 제주시", ["50110"]),                          # 제주 전체가 아니라 시 하나
    ("서울 분당구", []), ("인천 서구", []), ("강남", []), ("", []),             # 정확한 이름만. '강남'처럼 '구'를 빼면 못 찾음
])
def test_region_codes(text, codes):
    assert region_codes(text) == codes


@pytest.mark.parametrize("words, count", [
    ("서울 서울시 서울특별시", 25), ("경기 경기도", 47), ("인천 인천시 인천광역시", 11), ("부산 부산시 부산광역시", 16),
    ("강원 강원도 강원특별자치도", 18), ("충북 충청북도", 14), ("충남 충청남도", 16), ("전북 전라북도 전북특별자치도", 15),
    ("경북 경상북도", 23), ("경남 경상남도", 22), ("제주 제주도 제주특별자치도", 2),
    ("전남광주 전남광주통합특별시", 27), ("광주 광주광역시", 5), ("전남 전라남도", 22),     # 2026-07에 합쳐진 두 곳은 옛 이름으로도
])
def test_region_codes_of_sido(words, count):
    for word in words.split():
        assert len(region_codes(word)) == count, word


def test_old_gwangju_is_gu_and_old_jeonnam_is_the_rest():
    assert [region_name(c) for c in region_codes("광주")] == [f"전남광주 {gu}" for gu in ("동구", "서구", "남구", "북구", "광산구")]
    assert sorted(region_codes("광주") + region_codes("전남")) == sorted(region_codes("전남광주"))


def test_sido_name():
    assert [sido_name(w) for w in ("경기", "경기도", "서울특별시", "인천시", "전북특별자치도", "충청북도", "세종시", "전남광주통합특별시")] \
        == ["경기", "경기", "서울", "인천", "전북", "충북", "세종", "전남광주"]
    assert [sido_name(w) for w in ("경기광주", "서울숲", "부산역", "강남구", "제주시", "")] == [""] * 6


# ---------- 검색어의 지역 이름 알아듣기 ----------

def names(word, alone=False):
    return [region_name(c) for c in word_regions(word, alone)]


@pytest.mark.parametrize("word, expected", [
    ("강남구", ["서울 강남구"]), ("분당구", ["경기 성남시 분당구"]), ("가평군", ["경기 가평군"]),
    ("중구", ["서울 중구", "부산 중구", "대구 중구", "대전 중구", "울산 중구"]),                                   # 여러 도시에 있으면 모두
    ("남구", ["부산 남구", "대구 남구", "울산 남구", "전남광주 남구", "경북 포항시 남구"]),
    ("과천시", ["경기 과천시"]), ("세종시", ["세종"]), ("제주시", ["제주 제주시"]),
])
def test_exact_name_is_always_a_region(word, expected):
    assert names(word) == names(word, alone=True) == expected


@pytest.mark.parametrize("word, expected", [
    ("분당", ["경기 성남시 분당구"]), ("강남", ["서울 강남구"]), ("고성", ["강원 고성군", "경남 고성군"]),
    ("일산", ["경기 고양시 일산동구", "경기 고양시 일산서구"]),
    ("성남", ["경기 성남시 수정구", "경기 성남시 중원구", "경기 성남시 분당구"]),
    ("부산진", ["부산 부산진구"]), ("서귀포", ["제주 서귀포시"]), ("세종", ["세종"]),
    ("중", []), ("70-2", []), ("정자동", []), ("강남구청", []),
])
def test_short_name_is_a_region_only_with_other_words(word, expected):
    # '강남 자이'의 강남은 강남구. '강남' 하나만 치면 지금처럼 이름·동에서만 찾음 ('수정'·'상록'처럼 건물 이름에 흔한 말도 있어서)
    assert names(word) == expected
    assert names(word, alone=True) == []


def test_sido_word_only_with_other_words():
    assert len(word_regions("경기도", False)) == 47 and len(word_regions("인천", False)) == 11
    assert len(word_regions("제주", False)) == 2 and len(word_regions("전남광주", False)) == 27 and len(word_regions("전남", False)) == 22
    for word in ("서울", "제주", "세종", "광주", "전남", "충청북도"):
        assert word_regions(word, True) == [], word


def test_gwangju_means_both_cities():
    # '광주 자이'가 경기 광주시인지 옛 광주광역시인지 알 수 없으므로 둘 다. '광주광역시'면 옛 광주만
    old = [f"전남광주 {gu}" for gu in ("동구", "서구", "남구", "북구", "광산구")]
    assert names("광주") == names("광주시") == ["경기 광주시", *old]
    assert names("광주광역시") == old
    assert names("광주시", alone=True) == ["경기 광주시"]                        # 하나만 치면 시·군·구 이름만
