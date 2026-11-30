import os
import requests
import xml.etree.ElementTree as ET
from datetime import date
from dotenv import load_dotenv
from database import init_db, save_deals

load_dotenv()

def parse_real_estate_xml(xml_data):
    root = ET.fromstring(xml_data)
    items = root.findall(".//item")
    
    parsed_list = []
    for item in items:
        deposit_str = item.findtext("deposit", "0").strip().replace(",", "")
        monthly_rent_str = item.findtext("monthlyRent", "0").strip().replace(",", "")
        
        area_str = item.findtext("excluUseAr", "0").strip()
        
        deal_info = {
            "building_name": item.findtext("aptNm", "").strip(),
            "region_code": item.findtext("sggCd", "").strip(),
            "dong": item.findtext("umdNm", "").strip(),
            "jibun": item.findtext("jibun", "").strip(),
            "deposit": int(deposit_str) if deposit_str.isdigit() else 0,
            "monthly_rent": int(monthly_rent_str) if monthly_rent_str.isdigit() else 0,
            "exclusive_area": float(area_str) if area_str else 0.0,
            "deal_year": int(item.findtext("dealYear", "0")),
            "deal_month": int(item.findtext("dealMonth", "0")),
            "deal_day": int(item.findtext("dealDay", "0")),
            "floor": item.findtext("floor", "").strip()
        }
        
        deal_info["deal_type"] = "월세" if deal_info["monthly_rent"] > 0 else "전세"
        parsed_list.append(deal_info)
        
    return parsed_list

def recent_months(n=3, today=None):
    """이번 달을 포함한 최근 n개월을 'YYYYMM' 문자열 목록으로 반환 (오래된 달부터)"""
    today = today or date.today()
    y, m = today.year, today.month
    months = []
    for _ in range(n):
        months.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:          # 1월에서 한 달 빼면 작년 12월
            y, m = y - 1, 12
    return months[::-1]

def fetch_real_estate_data(deal_ymd):
    api_key = os.getenv("MOLIT_API_KEY")
    base_url = "http://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
    lawd_cd = "11110"   # 종로구
    num_of_rows = 1000  # 한 페이지당 요청 건수 (미지정 시 API 기본값 10건)

    print(f"국토부 API 데이터 수집 및 파싱 시작... (계약월 {deal_ymd})")

    all_deals = []
    page = 1
    failed = False      # 호출 중 오류가 났는지 (마지막 안내 문구를 다르게 출력)
    
    try:
        while True:
            url = (f"{base_url}?serviceKey={api_key}&LAWD_CD={lawd_cd}&DEAL_YMD={deal_ymd}"
            f"&pageNo={page}&numOfRows={num_of_rows}")
            response = requests.get(url)
        
            if response.status_code != 200:
                print(f"API 호출 실패 (상태 코드: {response.status_code})")
                failed = True
                break

            root = ET.fromstring(response.text)

            # 공공데이터포털 게이트웨이 오류 (예: HTTP_ERROR 04, 인증키 오류 30 등)
            err_msg = root.findtext(".//errMsg")
            if err_msg:
                reason = root.findtext(".//returnReasonCode", "?")
                print(f"API 오류: {err_msg} (코드 {reason}) - {root.findtext('.//returnAuthMsg', '')}")
                failed = True
                break

            # 국토부 API 자체 오류 (정상 코드는 000 또는 00)
            result_code = root.findtext(".//resultCode", "")
            if result_code and result_code not in ("000", "00"):
                print(f"API 오류: {root.findtext('.//resultMsg', '')} (resultCode {result_code})")
                failed = True
                break

            all_deals.extend(parse_real_estate_xml(response.text))

            # 전체 건수(totalCount)만큼 가져왔으면 종료
            total_count = int(root.findtext(".//totalCount", "0"))
            if page * num_of_rows >= total_count:
                break
            page += 1

        if failed:
            print(f"수집 중단: 오류 전까지 {len(all_deals)}건만 가져왔습니다.\n")
        else:
            print(f"총 {len(all_deals)}건의 거래 데이터를 성공적으로 파싱했습니다.\n")
            
        for i, data in enumerate(all_deals[:3], 1):
            print(f"[{i}] {data['building_name']} ({data['dong']})")
            print(f"    - 구분: {data['deal_type']} (보증금: {data['deposit']}만원 / 월세: {data['monthly_rent']}만원)")
            print(f"    - 면적: {data['exclusive_area']}㎡ ({data['floor']}층)")
            print(f"    - 계약일: {data['deal_year']}-{data['deal_month']}-{data['deal_day']}\n")
            
        return all_deals
        
    except Exception as e:
        print(f"데이터 파싱 에러: {e}")
        return []

if __name__ == "__main__":
    init_db()  # DB 및 테이블 초기화
    for deal_ymd in recent_months(3):
        deals = fetch_real_estate_data(deal_ymd)
        if deals:
            saved_count = save_deals(deals)
            print(f"[{deal_ymd}] DB 저장 완료: 신규 {saved_count}건이 rhc_database.db에 적재되었습니다.")