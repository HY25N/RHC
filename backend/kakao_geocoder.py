import os
import re
import requests
from dotenv import load_dotenv
from regions import REGIONS, region_name, sido_name

load_dotenv()              # .env 파일의 키를 읽음

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY")
KAKAO_TIMEOUT = 5          # 카카오의 답을 기다리는 시간(초). 한 번 더 시도하므로 많아야 10초
session = requests.Session()    # 카카오와 한 번 맺은 연결을 이어 씀. 요청마다 새로 맺으면 싱가포르에 있는 배포 서버에서 느림

class KakaoRequestError(Exception):
    """카카오에 연결하지 못하거나(시간 초과) 오류 응답을 받음 → '주소 없음'과 구별"""

class KakaoQuotaError(KakaoRequestError):
    """카카오 하루 무료 한도를 다 씀 (경로는 대중교통·도보 각 1,000건, 자가용 5,000건 → 화면은 직선 추정으로 대신)"""

def is_quota_error(response):
    """한도 초과 응답인지: 429, 또는 400 + 코드 -10 (카카오가 두 가지로 알려 줌)"""
    if response.status_code == 429:
        return True
    if response.status_code != 400:
        return False
    try:
        return response.json().get("code") == -10
    except ValueError:       # JSON 이 아닌 응답
        return False

def kakao_get(url, params):
    """
    카카오 API 한 번 호출 → 응답 JSON (주소·장소 검색과 경로가 같이 씀)
    키 없음·연결 실패(한 번 더 시도 후)·오류 응답이면 KakaoRequestError, 한도 초과면 KakaoQuotaError
    오류 메시지는 서버 기록에 찍히므로 응답 본문과 주소를 넣지 않음 (좌표가 있을 수 있음)
    """
    if not KAKAO_REST_API_KEY:
        raise KakaoRequestError("KAKAO_REST_API_KEY가 설정되지 않았습니다.")

    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    for attempt in (1, 2):   # 연결이 끊기는 경우 한 번 더
        try:
            response = session.get(url, headers=headers, params=params, timeout=KAKAO_TIMEOUT)
        except requests.RequestException as e:
            if attempt == 2:
                raise KakaoRequestError(f"연결 실패: {type(e).__name__}") from e
            continue
        if is_quota_error(response):
            raise KakaoQuotaError(f"한도 초과 (Status Code {response.status_code})")
        if response.status_code != 200:
            raise KakaoRequestError(f"Status Code {response.status_code}")
        try:
            return response.json()
        except ValueError as e:                        # 200 인데 JSON 이 아님 (점검 안내 화면 등)
            raise KakaoRequestError("JSON 이 아닌 응답") from e

LONG_SIDO = re.compile(r"^(\S+?)(특별자치도|특별자치시|통합특별시)(?=\s|$)")     # 카카오가 길게 주는 시·도 이름 (주소의 맨 앞)

def short_sido(address):
    """시·도 이름을 지역 목록 표처럼 짧게: '전북특별자치도 전주시 덕진구 …' → '전북 전주시 덕진구 …'. 이미 짧으면 그대로"""
    return LONG_SIDO.sub(r"\1", address)

def _kakao_documents(kind, params):
    """
    카카오 로컬 검색 한 번. kind 는 'address'(주소) 또는 'keyword'(장소 이름). 결과 documents 목록을 돌려줌
    주소의 긴 시·도 이름은 받은 자리에서 바로 줄임 → 이 뒤로는 어디서나 짧은 이름만 씀. 오류는 kakao_get 과 같음
    """
    documents = kakao_get(f"https://dapi.kakao.com/v2/local/search/{kind}.json", params).get("documents") or []
    for d in documents:
        for key in ("address_name", "road_address_name"):
            if d.get(key):
                d[key] = short_sido(d[key])
    return documents

EXACT_ADDRESS = ("REGION_ADDR", "ROAD_ADDR")   # 지번 주소·도로명 주소 = 정확한 위치 (REGION·ROAD 는 동네·도로 전체)

def search_address(address):
    """
    주소 문자열 → (위도, 경도) 주소가 없으면(None, None). 동네 전체만 맞으면(번지가 빈칸인 새 아파트) 한가운데라서 쓰지 않음
    연결 실패·오류 응답이면 한 번 더 시도, 실패 시 KakaoRequestError 발생
    """
    documents = [d for d in _kakao_documents("address", {"query": address}) if d.get("address_type") in EXACT_ADDRESS]
    if documents:
        # 첫 번째 검색 결과의 경도(x), 위도(y) 추출
        return float(documents[0]["y"]), float(documents[0]["x"])
    return None, None

# 직장 찾기 설정
PLACE_RESULTS = 5          # 화면에 보여 줄 장소 후보 수 (가까운 곳 5 + 기준 없이 찾은 곳 5)
WORK_ADDRESSES = 10        # 같은 주소가 여러 도시에 있을 때 보여 줄 수
ADDRESS_FETCH = 30         # 걸러 낼 것을 생각해 카카오에는 최대치(30개)를 받음
PLACE_FETCH = 15           # 걸러 낼 것을 생각해 카카오에는 최대치(15개)를 받음
SKIP_CATEGORIES = ("AT4", "PK6")             # 관광명소, 주차장: 직장 후보로 쓸모없음
STATION = "SW8"                              # 지하철역: 출퇴근 기준으로 가장 흔해서 맨 앞에

def region_center(region):
    """지역 이름('경기 성남시') → 한가운데 (위도, 경도). 못 찾으면 None. 직장 후보를 가까운 곳부터 보여 줄 때 씀"""
    docs = _kakao_documents("address", {"query": region})
    return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else None

def search_places(query, near=None):
    """장소 이름 검색 한 번 (관광명소·주차장 빼고, 지하철역 먼저). near(위도, 경도)를 주면 카카오가 가까운 곳을 앞에 줌"""
    params = {"query": query, "size": PLACE_FETCH}
    if near:
        params |= {"y": near[0], "x": near[1]}
    places = [p for p in _kakao_documents("keyword", params) if p.get("category_group_code") not in SKIP_CATEGORIES]
    return sorted(places, key=lambda p: p.get("category_group_code") != STATION)   # 지하철역 먼저 (나머지 순서는 카카오가 준 그대로)

def find_workplace(query, near=None):
    """
    직장 찾기 (/geocode 에서 사용). 결과는 그대로 화면에 보내기만 하고 저장하지 않음 (카카오 정책: 실시간 호출만)
    near = 기준 위치 (위도, 경도): 가까운 곳부터 보여 줌
    1. 주소로 정확히 찾으면 그것만. 같은 주소가 여러 도시에 있으면('중앙로 100') 최대 10개, 가까운 순
    2. 아니면 장소 이름 후보: near 에서 가까운 곳 5개 + 기준 없이 찾은 곳 5개 (겹치면 한 번만)
       가까운 곳만 보여 주면 회사 이름을 쳤을 때 근처 매장에 본사가 밀림
       주소 검색이 동네·도로 단위로만 찾았으면 그 위치를 '대략' 후보로 맨 앞에. 이름이 같은 동네가 여러 도시에 있으면('용산') near 에서 가까운 도시의 것
    결과: [{name, address, category, latitude, longitude, approx}], 못 찾으면 []
    카카오 연결·키·오류 응답이면 KakaoRequestError
    """
    def item(d, name, address, category, approx=False):
        return {"name": name, "address": address, "category": category,
                "latitude": float(d["y"]), "longitude": float(d["x"]), "approx": approx}

    def far(d):        # near 에서 먼 정도. 순서만 정하면 되므로 거리를 어림 (우리나라에서 경도 1도는 위도 1도의 약 0.8배)
        return (float(d["y"]) - near[0]) ** 2 + ((float(d["x"]) - near[1]) * 0.8) ** 2

    docs = _kakao_documents("address", {"query": query, "size": ADDRESS_FETCH})
    exact = [d for d in docs if d.get("address_type") in EXACT_ADDRESS]
    if exact:
        if near:
            exact.sort(key=far)
        return [item(d, d["address_name"], d["address_name"], "주소") for d in exact[:WORK_ADDRESSES]]

    if docs and near:  # 가장 가까운 동네와 같은 시·군·구의 것만 남김. 그중 카카오가 먼저 준 것을 씀 ('정자동'을 쳤는데 '정자2동'이 나오지 않게)
        city = min(docs, key=far)["address_name"].rsplit(" ", 1)[0]
        docs = [d for d in docs if d["address_name"].startswith(city)]
    results = [item(d, d["address_name"], d["address_name"], "지역(대략)", approx=True) for d in docs[:1]]
    places = []
    for center in (near, None) if near else (None,):
        shown = {p["id"] for p in places}
        places += [p for p in search_places(query, center) if p["id"] not in shown][:PLACE_RESULTS]
    for p in places:
        category = p.get("category_group_name") or p.get("category_name", "").split(" > ")[-1]   # '교통,수송 > … > 수도권2호선' → 마지막 칸
        results.append(item(p, p["place_name"], p.get("road_address_name") or p.get("address_name", ""), category))
    return results

# 집 주소 찾기 설정
HOME_RESULTS = 10          # 화면에 보여 줄 주소 후보 수 (이름이 같은 길이 여러 도시에 있을 때)

def short_address(address):
    """화면 이름 칸·지도 이름표에 쓸 짧은 주소: '서울 강서구 화곡동 409-136' → '화곡동 409-136' ('산 5-7', '지하 2'는 앞의 동·길 이름까지)"""
    parts = address.split()
    count = 3 if parts[-2:-1] in (["산"], ["지하"]) else 2
    return " ".join(parts[-count:])

def home_lot(document):
    """주소로 찾은 집의 번지 {region, dong, jibun}. 화면이 그 번지의 실거래 건물이나 같은 동의 다가구 거래를 찾을 때 씀. 지역 목록 표에 없는 곳이거나 번지를 모르면 None"""
    lot = document.get("address")                              # 카카오가 같이 주는 지번 주소 (없으면 None)
    if not lot:
        return None
    region = region_name(lot["b_code"][:5])                    # 법정동 코드의 앞 5자리 = 지역 목록 표의 번호
    if not region or not lot["main_address_no"]:
        return None
    mountain = "산" if lot["mountain_yn"] == "Y" else ""       # 실거래 자료와 같은 모양: 산172-4
    sub = f"-{lot['sub_address_no']}" if lot["sub_address_no"] else ""
    return {"region": region, "dong": lot["region_3depth_name"], "jibun": f"{mountain}{lot['main_address_no']}{sub}"}

ROAD = re.compile(r"\S+(로|길)(\d+\S*)?$")                  # 길 이름 낱말: 동구릉로, 강남구청로5, 중구로12번길

def has_region(query):
    """검색어에 시·군·구 이름이 있는지. 길 이름 속의 글자('동구릉로'의 동구)는 세지 않음"""
    words = [w for w in query.split() if not ROAD.match(w)]
    return any(part in word for word in words for _, _, name in REGIONS for part in name.split())

def find_home(query, region=""):
    """
    집 주소 찾기 (/address 에서 사용). 실거래 검색에 없는 집(다가구 등)의 위치. 결과는 저장하지 않음 (카카오 정책: 실시간 호출만)
    정확한 주소만, 최대 10개. 직장 찾기와 달리 장소 이름은 찾지 않음 (없는 주소를 치면 가게가 집으로 잡히므로)
    region('경기', '경기 성남시', '서울 강서구')을 주면 그 안의 주소만. 검색어에 지역 이름이 없으면 앞에 붙여서 찾음
    결과: [{name, address, latitude, longitude, lot}], 못 찾으면 []. lot 은 그 주소의 번지 (home_lot). 카카오 연결·키·오류 응답이면 KakaoRequestError
    """
    if region and not has_region(query):
        first, _, rest = query.partition(" ")
        typed = sido_name(first)                               # 앞에 친 시·도 이름 (없으면 빈칸)
        if not typed:
            query = f"{region} {query}"
        elif typed == region.split()[0]:                       # '서울 화곡동 …' → '서울 강서구 화곡동 …'. 다른 시·도를 쳤으면 그대로 둠
            query = f"{region} {rest.strip()}"
    results = {}                                               # 주소 → 결과 (같은 주소는 한 번만)
    for d in _kakao_documents("address", {"query": query, "size": ADDRESS_FETCH}):
        address = d["address_name"]
        if d.get("address_type") not in EXACT_ADDRESS:
            continue
        if region and not address.startswith(f"{region} "):
            continue
        results.setdefault(address, {"name": short_address(address), "address": address,
                                     "latitude": float(d["y"]), "longitude": float(d["x"]), "lot": home_lot(d)})
    return list(results.values())[:HOME_RESULTS]

def plain_name(name):
    """이름 비교용: 띄어쓰기·기호를 빼고 영어는 소문자로. '중흥S-클래스 1단지' → '중흥s클래스1단지'"""
    return re.sub(r"\W", "", name).lower()

def get_coordinates_by_keyword(region, dong, building_name):
    """
    주소 검색에 실패한 건물(새 아파트)을 '지역 + 건물명' 키워드로 한 번 더 찾습니다.
    찾은 장소의 주소가 '{지역} {동}'으로 시작하고 이름도 맞을 때만 (위도, 경도)를, 아니면 (None, None)을 반환합니다.
    이름은 띄어쓰기·기호를 빼고 영어 대소문자 구분 없이 비교: 똑같은 곳 먼저, 없으면 한쪽 이름이 다른 쪽에 들어 있는 곳 ('가나자이'와 '가나자이아파트')
    카카오 연결·키·오류 응답이면 KakaoRequestError (주소 검색과 같음)
    """
    documents = _kakao_documents("keyword", {"query": f"{region} {building_name}"})

    # 같은 동 안의 장소만 남김 (이름이 같은 다른 동네 장소를 고르지 않도록, 역촌동 라움 ≠ 신사동 라움)
    prefix = f"{region} {dong} "
    places = [d for d in documents if d.get("address_name", "").startswith(prefix)]

    # 그중 이름이 맞는 장소만 남김 (같은 동의 다른 건물을 고르지 않도록). 빈 이름은 어디에나 들어 있는 것으로 나오므로 뺌
    name = plain_name(building_name)
    named = [(plain_name(d.get("place_name", "")), d) for d in places]
    same = [d for place, d in named if name and place == name]
    similar = [d for place, d in named if name and place and (name in place or place in name)]
    places = same or similar
    if not places:
        return None, None

    # 아파트로 분류된 장소를 우선 (관리사무소·상가보다 단지 자체가 정확)
    apartments = [d for d in places if "아파트" in d.get("category_name", "")]
    best = (apartments or places)[0]          # 카카오가 준 이름·주소는 서버 기록에도 남기지 않음 (카카오 정책: 저장 금지)
    return float(best["y"]), float(best["x"])

def find_building_location(region_code, dong, jibun, building_name):
    """
    건물 하나의 (위도, 경도). 화면에서 건물을 고를 때 /location 이 부름 → 결과는 저장하지 않음 (카카오 정책: 실시간 호출만)
    1. 주소 '경기 성남시 분당구 {동}{지번}' 으로 검색  2. 없으면 '경기 성남시 분당구 {건물명}' 키워드 (같은 동의 이름이 맞는 곳만, 아파트 먼저)
    못 찾거나 모르는 지역 번호면 None. 카카오 연결·키·오류 응답이면 KakaoRequestError
    """
    region = region_name(region_code)
    if not region:                 # regions.py 목록에 없는 번호 → 주소를 만들 수 없음
        return None
    lat, lng = search_address(f"{region} {dong}{jibun}")
    if lat is None:                # 주소로 못 찾으면(새 아파트) 키워드로 한 번 더
        lat, lng = get_coordinates_by_keyword(region, dong, building_name)
    return (lat, lng) if lat is not None else None
