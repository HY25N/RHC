import os
import sqlite3
import requests
from dotenv import load_dotenv
from database import DB_PATH
from regions import SIDO, gu_name

# .env 파일에서 환경변수 로드 (.env 위치에 맞게 설정)
load_dotenv()
# backend/.env 에 있는 경우: load_dotenv(dotenv_path='backend/.env')

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY")
MAX_FAILS_IN_A_ROW = 20     # 연속 실패 시 키·한도 문제로 보고 좌표 찾기 중단

class KakaoRequestError(Exception):
    """카카오에 연결하지 못하거나(시간 초과) 오류 응답을 받음 → '주소 없음'과 구별"""

def _kakao_documents(kind, params):
    """
    카카오 로컬 검색 한 번. kind 는 'address'(주소) 또는 'keyword'(장소 이름). 결과 documents 목록을 돌려줌
    연결 실패면 한 번 더 시도, 그래도 실패하거나 오류 응답·키 없음이면 KakaoRequestError 발생
    """
    if not KAKAO_REST_API_KEY:
        raise KakaoRequestError("KAKAO_REST_API_KEY가 설정되지 않았습니다.")

    url = f"https://dapi.kakao.com/v2/local/search/{kind}.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}

    for attempt in (1, 2):   # 연결이 끊기는 경우 한 번 더
        try:
            response = requests.get(url, headers=headers, params=params, timeout=10)
        except requests.RequestException as e:
            if attempt == 2:
                raise KakaoRequestError(f"연결 실패: {type(e).__name__}") from e
            continue
        if response.status_code != 200:
            raise KakaoRequestError(f"Status Code {response.status_code}: {response.text}")
        return response.json().get("documents") or []

def search_address(address):
    """
    주소 문자열 → (위도, 경도) 주소가 없으면(None, None)
    연결 실패·오류 응답이면 한 번 더 시도, 실패 시 KakaoRequestError 발생
    """
    documents = _kakao_documents("address", {"query": address})
    if documents:
        # 첫 번째 검색 결과의 경도(x), 위도(y) 추출
        return float(documents[0]["y"]), float(documents[0]["x"])
    print(f"주소 검색 결과 없음: {address}")
    return None, None

# 직장 찾기 설정
PLACE_RESULTS = 5          # 화면에 보여 줄 장소 후보 수
PLACE_FETCH = 15           # 걸러 낼 것을 생각해 카카오에는 최대치(15개)를 받음
CAPITAL_AREA = ("서울", "경기", "인천")      # 매일 출퇴근할 범위 = 수도권 (매물이 서울뿐)
CAPITAL_RECT = "124.5,36.8,127.9,38.3"       # 수도권을 덮는 사각형 (경도·위도: 왼쪽 아래 → 오른쪽 위). 강원·충청 일부도 걸려서 주소로 한 번 더 거름
SKIP_CATEGORIES = ("AT4", "PK6")             # 관광명소, 주차장: 직장 후보로 쓸모없음
STATION = "SW8"                              # 지하철역: 출퇴근 기준으로 가장 흔해서 맨 앞에
EXACT_ADDRESS = ("REGION_ADDR", "ROAD_ADDR")   # 지번 주소·도로명 주소 = 정확한 위치 (REGION·ROAD 는 동네·도로 전체)

def in_capital_area(address):
    return address.startswith(CAPITAL_AREA)

def find_workplace(query):
    """
    직장 찾기 (/geocode 에서 사용). 결과는 그대로 화면에 보내기만 하고 저장하지 않음 (카카오 정책: 실시간 호출만)
    1. 주소로 정확히 찾으면 그것 하나만
    2. 아니면 장소 이름 후보 최대 5개 (수도권만, 관광명소·주차장 빼고, 지하철역 먼저).
       주소 검색이 동네·도로 단위로만 찾았으면 그 위치를 '대략' 후보로 맨 앞에
    결과: [{name, address, category, latitude, longitude, approx}], 못 찾으면 []
    카카오 연결·키·오류 응답이면 KakaoRequestError
    """
    results = []
    docs = [d for d in _kakao_documents("address", {"query": query}) if in_capital_area(d["address_name"])]
    if docs:
        d = docs[0]
        exact = d.get("address_type") in EXACT_ADDRESS
        item = {"name": d["address_name"], "address": d["address_name"], "category": "주소" if exact else "지역(대략)",
                "latitude": float(d["y"]), "longitude": float(d["x"]), "approx": not exact}
        if exact:
            return [item]
        results.append(item)

    places = _kakao_documents("keyword", {"query": query, "size": PLACE_FETCH, "rect": CAPITAL_RECT})
    places = [p for p in places
              if p.get("category_group_code") not in SKIP_CATEGORIES and in_capital_area(p.get("address_name", ""))]
    places.sort(key=lambda p: p.get("category_group_code") != STATION)   # 지하철역 먼저 (나머지 순서는 카카오 정확도순 그대로)
    for p in places[:PLACE_RESULTS]:
        category = p.get("category_group_name") or p.get("category_name", "").split(" > ")[-1]   # '교통,수송 > … > 수도권2호선' → 마지막 칸
        results.append({"name": p["place_name"], "address": p.get("road_address_name") or p.get("address_name", ""),
                        "category": category, "latitude": float(p["y"]), "longitude": float(p["x"]), "approx": False})
    return results

def get_coordinates_by_keyword(gu, dong, building_name):
    """
    주소 검색에 실패한 건물(새 아파트)을 '구 + 건물명' 키워드로 한 번 더 찾습니다.
    찾은 장소의 주소가 '서울 {구} {동}'으로 시작할 때만 (위도, 경도)를, 아니면 (None, None)을 반환합니다.
    카카오 연결·키·오류 응답이면 KakaoRequestError (주소 검색과 같음)
    """
    documents = _kakao_documents("keyword", {"query": f"{gu} {building_name}"})

    # 같은 동 안의 장소만 남김 (이름이 같은 다른 동네 장소를 고르지 않도록, 역촌동 라움 ≠ 신사동 라움)
    prefix = f"서울 {gu} {dong} "
    places = [d for d in documents if d.get("address_name", "").startswith(prefix)]
    if not places:
        return None, None

    # 아파트로 분류된 장소를 우선 (관리사무소·상가보다 단지 자체가 정확)
    apartments = [d for d in places if "아파트" in d.get("category_name", "")]
    best = (apartments or places)[0]
    print(f"  [보완] 키워드로 찾음: {building_name} → {best.get('place_name', '')} ({best.get('address_name', '')})")
    return float(best["y"]), float(best["x"])

def find_building_location(region_code, dong, jibun, building_name):
    """
    건물 하나의 (위도, 경도). 화면에서 건물을 고를 때 /location 이 부름 → 결과는 저장하지 않음 (카카오 정책: 실시간 호출만)
    1. 주소 '서울특별시 {구} {동}{지번}' 으로 검색  2. 없으면 '{구} {건물명}' 키워드 (같은 동만, 아파트 먼저)
    못 찾거나 모르는 구 코드면 None. 카카오 연결·키·오류 응답이면 KakaoRequestError
    """
    gu = gu_name(region_code)
    if not gu:                     # regions.py 목록에 없는 구 코드 → 주소를 만들 수 없음
        return None
    lat, lng = search_address(f"{SIDO} {gu} {dong}{jibun}")
    if lat is None:                # 주소로 못 찾으면(새 아파트) 키워드로 한 번 더
        lat, lng = get_coordinates_by_keyword(gu, dong, building_name)
    return (lat, lng) if lat is not None else None

def update_db_coordinates(db_path = DB_PATH, region_code = None):
    """좌표가 없는 건물의 좌표를 찾아 저장. region_code를 주면 그 구만. (성공 수, 실패 수)를 돌려줌"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 좌표가 없는 건물 조회 (region_code가 있으면 그 구만)
    sql = """
        SELECT DISTINCT region_code, dong, jibun, building_name
        FROM real_estate_deals
        WHERE (latitude IS NULL OR longitude IS NULL)
    """
    params = ()
    if region_code:
        sql += " AND region_code = ?"
        params = (region_code,)
    rows = cursor.execute(sql, params).fetchall()

    if not rows:
        print("  좌표: 찾을 건물 없음")
        conn.close()
        return 0, 0

    success, fail, fails_in_a_row = 0, 0, 0
    try:
        for rc, dong, jibun, building_name in rows:
            gu = gu_name(rc)
            if not gu:   # regions.py 목록에 없는 구 코드 → 주소를 만들 수 없음
                print(f"  [실패] 목록에 없는 구 코드 {rc}: {building_name}")
                fail += 1
                continue

            # 건물명은 주소 검색(address.json)에 안 잡히므로 '시 + 구 + 동 + 지번'으로 검색
            search_query = f"{SIDO} {gu} {dong}{jibun}"
            try:
                lat, lng = search_address(search_query)
                if not (lat and lng):   # 주소로 못 찾으면(새 아파트) '구 + 동 + 건물명'으로 한 번 더
                    lat, lng = get_coordinates_by_keyword(gu, dong, building_name)
            except KakaoRequestError as e:
                # 연결 오류는 '주소 없음'이 아님 → 다음 실행 때 재시도
                print(f"  [건너뜀] 카카오 연결 오류({e}): {building_name} → 다음 실행 때 다시 찾습니다")
                lat = lng = None

            if lat and lng:
                cursor.execute("""
                    UPDATE real_estate_deals
                    SET latitude = ?, longitude = ?
                    WHERE region_code = ? AND dong = ? AND jibun = ? AND building_name = ?
                """, (lat, lng, rc, dong, jibun, building_name))
                conn.commit()   # 건물마다 바로 저장 → 중간에 멈춰도 찾은 좌표는 남음
                success += 1
                fails_in_a_row = 0
            else:
                print(f"  [실패] 좌표 변환 불가: {building_name} ({search_query})")
                fail += 1
                fails_in_a_row += 1
                if fails_in_a_row >= MAX_FAILS_IN_A_ROW:
                    print(f"  {MAX_FAILS_IN_A_ROW}번 연속 실패 → 좌표 찾기를 멈춥니다. 카카오 키와 무료 한도를 확인하세요.")
                    break
    finally:
        conn.close()

    print(f"  좌표: 찾을 건물 {len(rows)}개 → 성공 {success}, 실패 {fail}")
    return success, fail
    
if __name__ == "__main__":
    update_db_coordinates()