import os
import sqlite3
import requests
from dotenv import load_dotenv
from regions import SIDO, gu_name

# .env 파일에서 환경변수 로드 (.env 위치에 맞게 설정)
load_dotenv()
# backend/.env 에 있는 경우: load_dotenv(dotenv_path='backend/.env')

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY")
MAX_FAILS_IN_A_ROW = 20     # 연속 실패 시 키·한도 문제로 보고 좌표 찾기 중단

def get_coordinates(address):
    """
    주소 문자열을 받아 카카오 Local API를 통해 (위도, 경도) 튜플을 반환합니다.
    """
    if not KAKAO_REST_API_KEY:
        print("Error: KAKAO_REST_API_KEY가 설정되지 않았습니다.")
        return None, None

    url = "https://dapi.kakao.com/v2/local/search/address.json"
    headers = {
        "Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"
    }
    params = {
        "query": address
    }

    try:
        response = requests.get(url, headers=headers, params=params, timeout=10)
        if response.status_code == 200:
            data = response.json()
            documents = data.get("documents")
            
            if documents:
                # 첫 번째 검색 결과의 경도(x), 위도(y) 추출
                longitude = float(documents[0]["x"])
                latitude = float(documents[0]["y"])
                return latitude, longitude
            else:
                print(f"주소 검색 결과 없음: {address}")
                return None, None
        else:
            print(f"API 요청 실패 (Status Code: {response.status_code}): {response.text}")
            return None, None

    except Exception as e:
        print(f"지오코딩 처리 중 오류 발생: {e}")
        return None, None

def get_coordinates_by_keyword(gu, building_name):
    """
    주소 검색에 실패한 건물(새 아파트)을 '구 + 건물명' 키워드로 한 번 더 찾습니다.
    찾은 장소의 주소가 '서울 {구}'로 시작할 때만 (위도, 경도)를, 아니면 (None, None)을 반환합니다.
    """
    if not KAKAO_REST_API_KEY:
        return None, None

    url = "https://dapi.kakao.com/v2/local/search/keyword.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    params = {"query": f"{gu} {building_name}"}

    try:
        response = requests.get(url, headers=headers, params=params, timeout=10)
        if response.status_code != 200:
            print(f"키워드 검색 실패 (Status Code: {response.status_code}): {response.text}")
            return None, None

        # 같은 구 안의 장소만 남김 (이름이 같은 다른 동네 장소를 고르지 않도록)
        prefix = f"서울 {gu} "
        places = [d for d in response.json().get("documents", [])
                  if d.get("address_name", "").startswith(prefix)
                  or d.get("road_address_name", "").startswith(prefix)]
        if not places:
            return None, None

        # 아파트로 분류된 장소를 우선 (관리사무소·상가보다 단지 자체가 정확)
        apartments = [d for d in places if "아파트" in d.get("category_name", "")]
        best = (apartments or places)[0]
        print(f"  [보완] 키워드로 찾음: {building_name} → {best.get('place_name', '')} ({best.get('address_name', '')})")
        return float(best["y"]), float(best["x"])

    except Exception as e:
        print(f"키워드 검색 중 오류 발생: {e}")
        return None, None

def update_db_coordinates(db_path = "rhc_database.db", region_code = None):
    """좌표가 없는 건물의 좌표를 찾아 저장. region_code를 주면 그 구만. (성공 수, 실패 수)를 돌려줌"""
    if not os.path.exists(db_path) and os.path.exists("backend/rhc_database.db"):
        db_path = "backend/rhc_database.db"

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
            lat, lng = get_coordinates(search_query)
            if not (lat and lng):   # 주소로 못 찾으면(새 아파트) '구 + 건물명' 키워드로 한 번 더
                lat, lng = get_coordinates_by_keyword(gu, building_name)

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