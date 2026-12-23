# backend 폴더에서 실행
# python main.py → 서울 25개 구 전체, 최근 3개월치
# python main.py --full → 서울 25개 구 전체, 12개월
# python main.py 강남구 마포구 → 강남구 마포구 (입력 구만)
# 언제나 아파트·오피스텔·연립다세대 세 종류를 모두 받음

import sys
import time
from database import DB_PATH, init_db, save_deals, delete_old_deals
from molit_parser import HOUSE_TYPES, fetch_real_estate_data, recent_months, DailyLimitError
from regions import SEOUL_GU, gu_name, gu_code

MONTHS_TO_KEEP = 12     # 12개월치 DB
REFRESH_MONTHS = 3      # 재갱신 기간 3개월
FAILED_TO_SHOW = 20     # 끝까지 못 받은 묶음은 앞의 20개까지만 이름을 보여 줌

def parse_gu_args(args):
    """명령어 뒤의 구 이름들 → 구 코드 목록. 없으면 25개 구 전체. 모르는 이름이 있으면 ValueError"""
    if not args:
        return list(SEOUL_GU)
    unknown = [a for a in args if gu_code(a) is None]
    if unknown:
        raise ValueError(f"알 수 없는 구: {', '.join(unknown)}")
    return list(dict.fromkeys(gu_code(a) for a in args))   # 같은 구를 두 번 써도 한 번만

def run_pipeline(codes, months_count=REFRESH_MONTHS, db_path=DB_PATH):
    """구 하나씩, 집 종류마다: 최근 months_count개월 거래 수집 → DB 저장. 결과 요약을 돌려줌 (좌표는 저장하지 않음: 화면에서 고를 때 /location 으로)"""
    init_db(db_path)
    months = recent_months(months_count)   # 이번 달 포함 최근 months_count개월
    print(f"수집 기간: {months[0]} ~ {months[-1]} ({len(months)}개월)")
    start = time.time()
    summary = {"done": 0, "new_deals": 0, "stopped_at": None, "failed": []}    # failed = 끝까지 못 받은 묶음 (구 집종류 달)

    for i, code in enumerate(codes, 1):
        gu_start = time.time()
        print(f"[{i}/{len(codes)}] {gu_name(code)}")
        try:
            for house_type in HOUSE_TYPES:
                for deal_ymd in months:
                    deals, complete = fetch_real_estate_data(deal_ymd, code, house_type)
                    if not complete:
                        summary["failed"].append(f"{gu_name(code)} {house_type} {deal_ymd}")
                    inserted = save_deals(deals, db_path) if deals else 0
                    print(f"  {house_type} {deal_ymd}: {len(deals)}건 → 신규 {inserted}건, 중복 스킵 {len(deals) - inserted}건")
                    summary["new_deals"] += inserted
        except DailyLimitError as e:
            print(f"  국토부 일일 호출 한도 초과({e}) → 수집을 멈춥니다. 내일 다시 실행하세요.")
            summary["stopped_at"] = gu_name(code)
            break

        summary["done"] += 1
        print(f"  ({time.time() - gu_start:.0f}초)")

    oldest = recent_months(MONTHS_TO_KEEP)[0]          # 남겨 둘 가장 오래된 달 (예: 202601)
    deleted = delete_old_deals(oldest, db_path)
    print(f"\n오래된 거래 정리: {oldest} 이전 계약 {deleted}건 삭제 (최근 {MONTHS_TO_KEEP}개월만 보관)")

    failed = summary["failed"]
    if failed:
        more = f" 외 {len(failed) - FAILED_TO_SHOW}개" if len(failed) > FAILED_TO_SHOW else ""
        print(f"\n실패한 묶음 {len(failed)}개: {', '.join(failed[:FAILED_TO_SHOW])}{more}")
        print("받은 거래는 저장했습니다. 잠시 뒤 같은 명령을 다시 실행하면 빠진 거래가 채워집니다.")

    minutes = (time.time() - start) / 60
    if summary["stopped_at"]:
        state = f"중단 (멈춘 구: {summary['stopped_at']})"
    else:
        state = f"실패 {len(failed)}묶음" if failed else "완료"
    print(f"\n=== {state}: {len(codes)}개 구 중 {summary['done']}개 처리, 신규 거래 {summary['new_deals']}건, "
          f"걸린 시간 {minutes:.1f}분 ===")
    return summary

if __name__ == "__main__":
    args = sys.argv[1:]
    full = "--full" in args                       # --full이면 12개월, 없으면 최근 3개월
    try:
        codes = parse_gu_args([a for a in args if a != "--full"])
    except ValueError as e:
        print(e)
        print("가능한 구: " + " ".join(SEOUL_GU.values()))
        sys.exit(1)
    summary = run_pipeline(codes, MONTHS_TO_KEEP if full else REFRESH_MONTHS)
    if summary["stopped_at"] or summary["failed"]:
        sys.exit(1)                               # 끝까지 못 받았으면 실패로 끝냄
