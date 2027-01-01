# main.py 시험: 명령어(지역 이름, --full)에 따른 수집 범위, 세 집 종류 수집, 실패한 묶음 알리기, 수집일 바꾸기, 오래된 거래 정리, 시험 DB만 쓰는지
# 국토부(fetch_real_estate_data)는 가짜로 바꾸고, 카카오는 부르면 기록만 함 (수집은 카카오를 부르지 않아야 함)

import runpy
import sys
from datetime import date

import pytest

import database
import kakao_geocoder
import molit_parser
from helpers import BACKEND, deal, q
from regions import SIDOS


def run_main(monkeypatch, tmp_path, argv, deals=(), failed=()):
    """main.py를 명령어로 실행한 것처럼 돌림. DB는 tmp_path/test.db. failed = 끝까지 못 받은 것으로 할 (지역, 집 종류) 목록
    돌려주는 값: (국토부에 요청한 (달, 지역, 집 종류) 목록, 카카오에 요청한 목록, 시험 DB 경로)"""
    db = tmp_path / "test.db"
    monkeypatch.setattr(database, "DB_PATH", db)            # main.py가 다시 실행되며 이 경로를 가져감
    monkeypatch.chdir(tmp_path)
    calls, kakao_calls = [], []
    monkeypatch.setattr(molit_parser, "fetch_real_estate_data",
                        lambda ymd, code, house_type: calls.append((ymd, code, house_type))
                        or (list(deals), (code, house_type) not in failed))
    monkeypatch.setattr(kakao_geocoder, "_kakao_documents",
                        lambda kind, params: kakao_calls.append((kind, params)) or [])
    monkeypatch.setattr(sys, "argv", ["main.py", *argv])
    runpy.run_path(str(BACKEND / "main.py"), run_name="__main__")
    return calls, kakao_calls, db


def test_default_is_3_months_all_regions(monkeypatch, tmp_path, capsys):
    calls, _, _ = run_main(monkeypatch, tmp_path, [])
    assert sorted({m for m, _, _ in calls}) == molit_parser.recent_months(3)
    assert len({c for _, c, _ in calls}) == 256
    assert "(3개월)" in capsys.readouterr().out


def test_full_is_12_months_and_this_month(monkeypatch, tmp_path, capsys):
    # 이번 달은 아직 덜 찼으므로 따로 셈 (12개월만 받으면 1월 1일에는 11개월치뿐이었음)
    calls, _, _ = run_main(monkeypatch, tmp_path, ["--full"])
    months = sorted({m for m, _, _ in calls})
    assert months == molit_parser.recent_months(13)
    assert int(months[-1]) - int(months[0]) == 100                      # 작년 이번 달부터
    assert len({c for _, c, _ in calls}) == 256
    assert "(13개월)" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["강남구", "--full"], ["--full", "강남구"]], ids=["gu_first", "full_first"])
def test_gu_with_full_any_order(monkeypatch, tmp_path, argv):
    calls, _, _ = run_main(monkeypatch, tmp_path, argv)
    assert {c for _, c, _ in calls} == {"11680"}
    assert len(calls) == 13 * 4                                         # 13개월 × 집 종류 4개


def test_gu_only_is_3_months(monkeypatch, tmp_path):
    calls, _, _ = run_main(monkeypatch, tmp_path, ["강남구", "마포구"])
    assert {c for _, c, _ in calls} == {"11680", "11440"}
    assert len(calls) == 2 * 3 * 4                                      # 구 2개 × 3개월 × 집 종류 4개


@pytest.mark.parametrize("argv, codes", [
    (["성남시"], ["41131", "41133", "41135"]),
    (["성남시 분당구"], ["41135"]),                                     # 따옴표로 묶어 쓴 것 (한 덩어리로 들어옴)
    (["분당구", "강남구"], ["41135", "11680"]),                         # 쓴 순서대로
    (["분당구", "성남시"], ["41135", "41131", "41133"]),                # 겹쳐도 한 번만
    (["서울 중구"], ["11140"]),                                         # '중구'만 쓰면 다섯 도시
    (["세종"], ["36110"]),
], ids=["city", "quoted", "two", "overlap", "same_name", "sejong"])
def test_region_words(monkeypatch, tmp_path, argv, codes):
    calls, _, _ = run_main(monkeypatch, tmp_path, argv)
    assert list(dict.fromkeys(c for _, c, _ in calls)) == codes
    assert len(calls) == len(codes) * 3 * 4                             # 같은 곳을 두 번 받지 않음


def test_sido_with_full(monkeypatch, tmp_path):
    # 처음 한 번: 이미 있는 수도권은 두고 나머지만 전 기간. 하루 한도는 집 종류마다 10,000번
    others = "부산 대구 대전 울산 세종 강원 충북 충남 전북 전남광주 경북 경남 제주".split()
    calls, _, _ = run_main(monkeypatch, tmp_path, [*others, "--full"])
    codes = {c for _, c, _ in calls}
    assert len(codes) == 173 and not any(c.startswith(("11", "41", "28")) for c in codes)
    assert len(calls) == 173 * 13 * 4


def test_collects_every_house_type(monkeypatch, tmp_path, capsys):
    calls, _, _ = run_main(monkeypatch, tmp_path, ["종로구"])
    months = molit_parser.recent_months(3)
    for house_type in ("아파트", "오피스텔", "연립다세대", "단독다가구"):
        assert [m for m, _, h in calls if h == house_type] == months
    out = capsys.readouterr().out
    assert f"  오피스텔 {months[0]}: 0건" in out                        # 어느 집 종류인지 화면에 보임


def test_limit_stops_all_house_types(monkeypatch, tmp_path, capsys):
    # 한도 초과면 다음 달·다음 집 종류·다음 지역으로 넘어가지 않음
    db, calls = tmp_path / "test.db", []

    def limited(ymd, code, house_type):
        calls.append((ymd, code, house_type))
        raise molit_parser.DailyLimitError("HTTP 429")

    monkeypatch.setattr(database, "DB_PATH", db)
    monkeypatch.setattr(molit_parser, "fetch_real_estate_data", limited)
    monkeypatch.setattr(sys, "argv", ["main.py", "종로구", "중구"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(BACKEND / "main.py"), run_name="__main__")
    assert e.value.code == 1
    assert len(calls) == 1
    assert "=== 중단 (멈춘 지역: 서울 종로구)" in capsys.readouterr().out


def test_failed_batches_are_listed(monkeypatch, tmp_path, capsys):
    # 하나라도 끝까지 못 받으면 '완료'라고 하지 않고, 어느 묶음인지 마지막에 모아서 알림. 받은 거래는 저장함
    this_month = molit_parser.recent_months(1)[0]
    new = deal(deal_year=int(this_month[:4]), deal_month=int(this_month[4:]))
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, tmp_path, ["종로구", "서울 중구"], deals=[new], failed=[("11140", "오피스텔")])
    assert e.value.code == 1
    out = capsys.readouterr().out
    months = molit_parser.recent_months(3)
    assert "실패한 묶음 3개: " + ", ".join(f"서울 중구 오피스텔 {m}" for m in months) in out
    assert "다시 실행" in out
    last = out.strip().splitlines()[-1]
    assert last.startswith("=== 실패 3묶음: 2개 지역 중 2개 처리, 신규 거래 1건") and "완료" not in out
    assert q(tmp_path / "test.db", "SELECT COUNT(*) FROM deals") == [(1,)]


def test_many_failed_batches_are_shortened(monkeypatch, tmp_path, capsys):
    # 전부 실패하면 목록은 앞의 20개까지만. 실패한 묶음도 받은 데까지는 저장함
    this_month = molit_parser.recent_months(1)[0]
    new = deal(deal_year=int(this_month[:4]), deal_month=int(this_month[4:]))
    every = [(code, h) for code in ("11110", "11140", "11170") for h in molit_parser.HOUSE_TYPES]
    with pytest.raises(SystemExit):
        run_main(monkeypatch, tmp_path, ["종로구", "중구", "용산구"], deals=[new], failed=every)
    out = capsys.readouterr().out
    [line] = [x for x in out.splitlines() if x.startswith("실패한 묶음")]
    assert line.startswith("실패한 묶음 36개: 서울 종로구 아파트 ") and line.endswith(" 외 16개") and line.count(", ") == 19
    assert q(tmp_path / "test.db", "SELECT COUNT(*) FROM deals") == [(1,)]


def collected_at(tmp_path):
    """시험 DB에 적힌 수집 시각. 적힌 적이 없으면 []"""
    return [value for value, in q(tmp_path / "test.db", "SELECT value FROM meta WHERE key = 'collected_at'")]


@pytest.mark.parametrize("argv", [[], ["--full"], list(SIDOS)], ids=["3_months", "12_months", "every_sido"])
def test_collected_at_changes_after_all_regions(monkeypatch, tmp_path, argv):
    # 256곳을 끝까지 받았으면 새 거래가 하나도 없어도 수집일이 바뀜
    run_main(monkeypatch, tmp_path, argv)
    [value] = collected_at(tmp_path)
    assert value > "2026"


def test_collected_at_stays_when_only_some_regions(monkeypatch, tmp_path):
    # 일부 지역만 받으면 거래가 새로 들어와도 화면의 수집일은 그대로 (다른 지역은 그날 자료가 아니므로)
    this_month = molit_parser.recent_months(1)[0]
    new = deal(deal_year=int(this_month[:4]), deal_month=int(this_month[4:]))
    run_main(monkeypatch, tmp_path, ["종로구", "부산", "--full"], deals=[new])
    assert q(tmp_path / "test.db", "SELECT COUNT(*) FROM deals") == [(1,)]
    assert collected_at(tmp_path) == []


def test_collected_at_stays_when_a_batch_failed(monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        run_main(monkeypatch, tmp_path, [], failed=[("50130", "연립다세대")])
    assert collected_at(tmp_path) == []


def test_collected_at_stays_when_limit_stops(monkeypatch, tmp_path):
    # 마지막 지역의 마지막 묶음에서 한도에 걸려도 그대로
    def limited(ymd, code, house_type):
        if (code, house_type, ymd) == ("50130", "연립다세대", molit_parser.recent_months(1)[0]):
            raise molit_parser.DailyLimitError("HTTP 429")
        return [], True

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(molit_parser, "fetch_real_estate_data", limited)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    with pytest.raises(SystemExit):
        runpy.run_path(str(BACKEND / "main.py"), run_name="__main__")
    assert collected_at(tmp_path) == []


def test_typo_option_stops(monkeypatch, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, tmp_path, ["--ful"])
    assert e.value.code == 1
    assert "알 수 없는 지역: --ful" in capsys.readouterr().out


def test_unknown_region_shows_names(monkeypatch, tmp_path, capsys):
    # 하나라도 모르는 이름이면 아무것도 받지 않고, 쓸 수 있는 이름을 시·도마다 보여 줌
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, tmp_path, ["강남구", "강남", "인천 서구"])
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "알 수 없는 지역: 강남, 인천 서구" in out
    assert "\n서울: 종로구, 중구, " in out and ", 성남시 분당구, " in out and "\n인천: 제물포구, " in out
    assert "\n세종: 세종시\n" in out                                    # 표에는 시·군·구가 빈칸이지만 쓸 수 있는 이름을 보여 줌
    assert not (tmp_path / "test.db").exists()


def test_recent_12_months_crosses_year():
    assert molit_parser.recent_months(12, date(2026, 12, 14)) == [f"2026{m:02d}" for m in range(1, 13)]
    got = molit_parser.recent_months(12, date(2027, 3, 1))
    assert got[0] == "202604" and got[-1] == "202703" and len(got) == 12


def test_main_prints_cleanup_and_deletes(monkeypatch, tmp_path, capsys):
    db = tmp_path / "test.db"
    database.init_db(db)
    database.save_deals([deal(deal_year=2024, deal_month=5)], db)       # 언제 돌려도 남겨 두는 기간보다 오래된 거래
    run_main(monkeypatch, tmp_path, ["종로구"])
    out = capsys.readouterr().out
    oldest = molit_parser.recent_months(13)[0]                          # 오늘 기준 (예: 202601)
    assert f"오래된 거래 정리: {oldest} 이전 계약 1건 삭제 (최근 13개월만 보관)" in out
    assert q(db, "SELECT COUNT(*) FROM deals") == [(0,)]
    assert out.index("오래된 거래 정리") < out.index("=== 완료")


def test_main_uses_given_path_not_real_db(monkeypatch, tmp_path, capsys):
    this_month = molit_parser.recent_months(1)[0]
    new = deal(deal_year=int(this_month[:4]), deal_month=int(this_month[4:]))
    _, _, db = run_main(monkeypatch, tmp_path, ["종로구"], deals=[new])
    assert q(db, "SELECT COUNT(*) FROM deals") == [(1,)]
    assert not (tmp_path / "rhc_deals.db").exists()                  # 실행한 폴더에 DB를 만들지 않음
    assert "=== 완료" in capsys.readouterr().out


def test_collection_never_calls_kakao(monkeypatch, tmp_path, capsys):
    # 카카오 결과는 저장하면 안 되므로 수집은 카카오를 한 번도 부르지 않음 (좌표는 화면에서 고를 때 /location 으로)
    this_month = molit_parser.recent_months(1)[0]
    new = deal(deal_year=int(this_month[:4]), deal_month=int(this_month[4:]))
    _, kakao_calls, _ = run_main(monkeypatch, tmp_path, ["종로구"], deals=[new])
    assert kakao_calls == []
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("=== 완료: 1개 지역 중 1개 처리, 신규 거래 1건, 걸린 시간 ")
    assert "좌표" not in last
