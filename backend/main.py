# backend 폴더에서 실행
# python main.py → 모든 지역(regions.py의 목록 표), 최근 3개월치
# python main.py --full → 모든 지역, 지난 12개월 + 이번 달
# python main.py 경기 인천 --full → 경기·인천만, 지난 12개월 + 이번 달
# python main.py 강남구 성남시 "수원시 영통구" → 쓴 곳만 (성남시는 세 구 모두)
# python main.py "서울 중구" → 중구처럼 여러 도시에 있는 이름은 시·도와 같이 씀 (중구만 쓰면 다섯 도시 모두)
# 언제나 아파트·오피스텔·연립다세대·단독다가구 네 종류를 모두 받음

import sys
import time
from database import DB_PATH, init_db, save_deals, mark_collected, delete_old_deals
from molit_parser import HOUSE_TYPES, fetch_real_estate_data, recent_months, DailyLimitError
from regions import REGIONS, region_codes, region_name

MONTHS_TO_KEEP = 13     # 지난 12개월 + 이번 달 (이번 달은 아직 덜 찼으므로 따로 셈)
REFRESH_MONTHS = 3      # 재갱신 기간 3개월
FAILED_TO_SHOW = 20     # 끝까지 못 받은 묶음은 앞의 20개까지만 이름을 보여 줌

def parse_region_args(args):
    """명령어 뒤의 지역 이름들 → 번호 목록. 없으면 모든 지역. 모르는 이름이 있으면 ValueError"""
    if not args:
        return [code for code, _, _ in REGIONS]
    unknown = [a for a in args if not region_codes(a)]
    if unknown:
        raise ValueError(f"알 수 없는 지역: {', '.join(unknown)}")
    return list(dict.fromkeys(code for a in args for code in region_codes(a)))   # 겹쳐 써도 한 번만

def run_pipeline(codes, months_count=REFRESH_MONTHS, db_path=DB_PATH):
    """지역 하나씩, 집 종류마다: 최근 months_count개월 거래 수집 → DB 저장. 결과 요약을 돌려줌 (좌표는 저장하지 않음: 화면에서 고를 때 /location 으로)"""
    init_db(db_path)
    months = recent_months(months_count)   # 이번 달 포함 최근 months_count개월
    print(f"수집 기간: {months[0]} ~ {months[-1]} ({len(months)}개월)")
    start = time.time()
    summary = {"done": 0, "new_deals": 0, "stopped_at": None, "failed": []}    # failed = 끝까지 못 받은 묶음 (지역 집종류 달)

    for i, code in enumerate(codes, 1):
        region_start = time.time()
        print(f"[{i}/{len(codes)}] {region_name(code)}")
        try:
            for house_type in HOUSE_TYPES:
                for deal_ymd in months:
                    deals, complete = fetch_real_estate_data(deal_ymd, code, house_type)
                    if not complete:
                        summary["failed"].append(f"{region_name(code)} {house_type} {deal_ymd}")
                    inserted = save_deals(deals, db_path) if deals else 0
                    print(f"  {house_type} {deal_ymd}: {len(deals)}건 → 신규 {inserted}건, 중복 스킵 {len(deals) - inserted}건")
                    summary["new_deals"] += inserted
        except DailyLimitError as e:
            print(f"  국토부 일일 호출 한도 초과({e}) → 수집을 멈춥니다. 내일 다시 실행하세요.")
            summary["stopped_at"] = region_name(code)
            break

        summary["done"] += 1
        print(f"  ({time.time() - region_start:.0f}초)")

    oldest = recent_months(MONTHS_TO_KEEP)[0]          # 남겨 둘 가장 오래된 달 (예: 202601)
    deleted = delete_old_deals(oldest, db_path)
    print(f"\n오래된 거래 정리: {oldest} 이전 계약 {deleted}건 삭제 (최근 {MONTHS_TO_KEEP}개월만 보관)")

    failed = summary["failed"]
    every_region = set(codes) == {code for code, _, _ in REGIONS}
    if every_region and not failed and not summary["stopped_at"]:
        mark_collected(db_path)                        # 모든 지역을 끝까지 받았을 때만 화면의 수집일이 오늘로 바뀜
    if failed:
        more = f" 외 {len(failed) - FAILED_TO_SHOW}개" if len(failed) > FAILED_TO_SHOW else ""
        print(f"\n실패한 묶음 {len(failed)}개: {', '.join(failed[:FAILED_TO_SHOW])}{more}")
        print("받은 거래는 저장했습니다. 잠시 뒤 같은 명령을 다시 실행하면 빠진 거래가 채워집니다.")

    minutes = (time.time() - start) / 60
    if summary["stopped_at"]:
        state = f"중단 (멈춘 지역: {summary['stopped_at']})"
    else:
        state = f"실패 {len(failed)}묶음" if failed else "완료"
    print(f"\n=== {state}: {len(codes)}개 지역 중 {summary['done']}개 처리, 신규 거래 {summary['new_deals']}건, "
          f"걸린 시간 {minutes:.1f}분 ===")
    return summary

if __name__ == "__main__":
    args = sys.argv[1:]
    full = "--full" in args                       # --full이면 남겨 두는 기간 모두, 없으면 최근 3개월
    try:
        codes = parse_region_args([a for a in args if a != "--full"])
    except ValueError as e:
        print(e)
        print("쓸 수 있는 이름 (시·도 이름만 써도 됨):")
        for sido in dict.fromkeys(sido for _, sido, _ in REGIONS):
            print(f"{sido}: " + ", ".join(name or "세종시" for _, s, name in REGIONS if s == sido))   # 세종은 표의 시·군·구가 빈칸
        sys.exit(1)
    summary = run_pipeline(codes, MONTHS_TO_KEEP if full else REFRESH_MONTHS)
    if summary["stopped_at"] or summary["failed"]:
        sys.exit(1)                               # 끝까지 못 받았으면 실패로 끝냄
