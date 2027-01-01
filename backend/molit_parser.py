import os
import time
import requests
import xml.etree.ElementTree as ET
from datetime import date
from dotenv import load_dotenv

load_dotenv()

REQUEST_TIMEOUT = 10    # 국토부 응답을 기다리는 최대 시간(초). 없으면 응답이 안 올 때 끝없이 기다림
LIMIT_WAITS = (10, 30, 60)      # 국토부가 '요청이 너무 많음'(HTTP 429)이라고 하면 기다렸다 다시 부르는 시간(초)

# 집 종류 → (국토부 API 이름, 응답에서 건물 이름이 든 칸, 면적이 든 칸). 나머지 칸은 네 API가 같음
# 단독다가구에는 건물 이름·번지·층이 없음 → 이름과 번지를 빈칸으로 두어, DB에서 동 하나가 건물 하나가 됨
HOUSE_TYPES = {
    "아파트": ("RTMSDataSvcAptRent", "aptNm", "excluUseAr"),
    "오피스텔": ("RTMSDataSvcOffiRent", "offiNm", "excluUseAr"),
    "연립다세대": ("RTMSDataSvcRHRent", "mhouseNm", "excluUseAr"),
    "단독다가구": ("RTMSDataSvcSHRent", None, "totalFloorAr"),
}

session = requests.Session()    # 연결을 한 번 맺어 계속 씀 (요청마다 새로 맺으면 4배쯤 느림)

class DailyLimitError(Exception):
    """공공데이터포털 호출 한도 초과 (하루 한도, 또는 기다려도 계속 HTTP 429)"""

def parse_real_estate_xml(xml_data, house_type="아파트"):
    """국토부 응답(XML)의 거래 목록. 날짜가 비거나 면적이 숫자가 아닌 거래는 빼고 건수를 알림 (같이 온 거래까지 버리지 않게)"""
    _, name_tag, area_tag = HOUSE_TYPES[house_type]
    root = ET.fromstring(xml_data)
    items = root.findall(".//item")

    parsed_list, broken = [], 0
    for item in items:
        deposit_str = item.findtext("deposit", "0").strip().replace(",", "")
        monthly_rent_str = item.findtext("monthlyRent", "0").strip().replace(",", "")
        area_str = item.findtext(area_tag, "0").strip().replace(",", "")

        try:
            area = float(area_str) if area_str else 0.0
            year, month, day = (int(item.findtext(tag, "0")) for tag in ("dealYear", "dealMonth", "dealDay"))
        except ValueError:
            broken += 1
            continue

        parsed_list.append({
            "building_name": item.findtext(name_tag, "").strip() if name_tag else "",
            "house_type": house_type,
            "region_code": item.findtext("sggCd", "").strip(),
            "dong": item.findtext("umdNm", "").strip(),
            "jibun": item.findtext("jibun", "").strip(),
            "deposit": int(deposit_str) if deposit_str.isdigit() else 0,
            "monthly_rent": int(monthly_rent_str) if monthly_rent_str.isdigit() else 0,
            "exclusive_area": area,
            "deal_year": year,
            "deal_month": month,
            "deal_day": day,
            "floor": item.findtext("floor", "").strip(),
            "contract_type": item.findtext("contractType", "").strip()      # 신규 / 갱신 / 빈 값
        })

    if broken:
        print(f"  값이 잘못된 거래 {broken}건은 뺐습니다.")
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

def request_with_retry(url):
    """국토부 요청. 응답이 없거나(timeout) 연결이 끊기면 한 번만 다시 시도"""
    try:
        return session.get(url, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        print(f"  요청 실패({type(e).__name__}), 한 번 더 시도합니다...")
        return session.get(url, timeout=REQUEST_TIMEOUT)    # 두 번째도 실패하면 오류가 위로 올라감

def request_with_wait(url):
    """국토부 요청. '요청이 너무 많음'(HTTP 429)이면 기다렸다 다시, 그래도 계속 429면 DailyLimitError"""
    for wait in LIMIT_WAITS:
        response = request_with_retry(url)
        if response.status_code != 429:
            return response
        print(f"  요청이 너무 많다고 합니다(HTTP 429). {wait}초 기다렸다 다시 시도합니다...")
        time.sleep(wait)
    response = request_with_retry(url)      # 마지막 한 번
    if response.status_code == 429:
        raise DailyLimitError("기다려도 계속 HTTP 429")
    return response

def fetch_real_estate_data(deal_ymd, lawd_cd, house_type="아파트"):
    """
    구(lawd_cd) 하나의 한 달(deal_ymd) 거래를 집 종류 하나만 모두 가져옴
    돌려주는 값: (거래 목록, 끝까지 받았는지). 오류가 나면 (그 전까지 가져온 것, False)
    """
    api_key = os.getenv("MOLIT_API_KEY")
    api_name = HOUSE_TYPES[house_type][0]
    base_url = f"https://apis.data.go.kr/1613000/{api_name}/get{api_name}"
    num_of_rows = 1000  # 한 페이지당 요청 건수 (미지정 시 API 기본값 10건)

    all_deals = []
    received = 0        # 받은 거래 수 (값이 잘못되어 뺀 것도 셈). 국토부가 말한 전체 건수와 견줌
    page = 1
    failed = False      # 호출 중 오류가 났는지 (마지막 안내 문구를 다르게 출력)

    try:
        while True:
            url = (f"{base_url}?serviceKey={api_key}&LAWD_CD={lawd_cd}&DEAL_YMD={deal_ymd}"
                   f"&pageNo={page}&numOfRows={num_of_rows}")
            try:
                response = request_with_wait(url)
            except requests.RequestException as e:
                print(f"  API 호출 실패: 두 번 모두 응답 없음 ({type(e).__name__})")
                failed = True
                break

            if response.status_code != 200:
                print(f"  API 호출 실패 (상태 코드: {response.status_code})")
                failed = True
                break

            root = ET.fromstring(response.text)

            # 공공데이터포털 게이트웨이 오류 (예: HTTP_ERROR 04, 인증키 오류 30 등)
            err_msg = root.findtext(".//errMsg")
            if err_msg:
                reason = root.findtext(".//returnReasonCode", "?")
                if reason == "22":  # 일일 호출 한도 초과 → 수집 전체를 멈춤
                    raise DailyLimitError(f"{err_msg} (코드 22)")
                print(f"  API 오류: {err_msg} (코드 {reason}) - {root.findtext('.//returnAuthMsg', '')}")
                failed = True
                break

            # 국토부 API 자체 오류 (정상 코드는 000 또는 00). 코드가 없는 답도 거래가 0건인 달로 보지 않음
            result_code = root.findtext(".//resultCode", "없음")
            if result_code not in ("000", "00"):
                print(f"  API 오류: {root.findtext('.//resultMsg', '')} (resultCode {result_code})")
                failed = True
                break

            all_deals.extend(parse_real_estate_xml(response.text, house_type))
            received += len(root.findall(".//item"))

            # 전체 건수(totalCount)만큼 가져왔으면 종료
            total_count = int(root.findtext(".//totalCount", "0"))
            if page * num_of_rows >= total_count:
                if received < total_count:
                    print(f"  전체 {total_count}건 중 {received}건만 받았습니다.")
                    failed = True
                break
            page += 1

        if failed:
            print(f"  [{deal_ymd}] 수집 중단: 오류 전까지 {len(all_deals)}건만 가져왔습니다.")
        return all_deals, not failed

    except DailyLimitError:
        raise               # 한도 초과는 여기서 삼키지 않고 main.py까지 올려 보냄
    except Exception as e:
        print(f"  데이터 파싱 에러: {e}")
        return all_deals, False     # 오류 전까지 가져온 것은 버리지 않음
