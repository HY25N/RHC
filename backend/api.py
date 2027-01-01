import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from database import DB_PATH
from guard import HideQuery, kakao_limit
from kakao_geocoder import KakaoQuotaError, KakaoRequestError, find_building_location, find_home, find_workplace, region_center
from kakao_route import find_car_routes, find_transit_routes, find_walk_routes, next_workday_8am
from regions import REGIONS, region_name, word_regions

# 배포 서버(Render 가 환경 변수 RENDER 를 넣어 줌)에서는 /docs 를 끔: 아무나 눌러 보면서 카카오 한도를 쓰지 않게
app = FastAPI(title="RHC API", openapi_url=None if os.getenv("RENDER") else "/openapi.json")
logging.getLogger("uvicorn.access").addFilter(HideQuery())     # 접속 기록에 검색어·집 주소가 남지 않게
log = logging.getLogger("uvicorn.error")                       # 서버 기록: uvicorn 이 쓰는 곳에 같이 남겨서 앞에 WARNING 이 붙음 (이름과 달리 오류만 남기는 곳이 아님)
KAKAO = [Depends(kakao_limit)]                                 # 카카오를 부르는 주소 네 곳에 붙임: 한 사람의 하루 횟수 제한

# 로컬 개발용: 계산기 HTML을 Live Server로 열 때의 주소만 허용 (그 외 주소는 브라우저가 막음)
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5500",
    "http://localhost:5500",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],   # POST 는 /route·/geocode (좌표를 주소창 대신 본문으로 받음)
    allow_headers=["*"],
)
# 응답이 1KB를 넘으면 압축해서 보냄 (큰 단지 거래 목록 224KB → 약 11KB)
app.add_middleware(GZipMiddleware, minimum_size=1000)


# 모든 응답에 보안 머리글을 붙임. GZipMiddleware 보다 아래에 둘 것 (위에 두면 작은 응답까지 압축됨)
@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"                         # 파일 종류를 브라우저가 마음대로 짐작하지 않게
    response.headers["X-Frame-Options"] = "DENY"                                   # 다른 사이트가 우리 화면을 자기 안에 끼워 넣지 못하게
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"        # 다른 사이트에는 우리 주소의 앞부분만 알려 줌
    return response


@app.exception_handler(RequestValidationError)
async def bad_request(request, error):
    """값이 빠지거나 틀린 요청의 답(422). 보낸 값은 싣지 않음: 좌표가 들어 있을 수 있고, NaN 을 보내면 답을 만들지 못해 500 이 됨"""
    return JSONResponse({"detail": [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]}, status_code=422)


# 계산기 화면 파일 (backend 옆의 frontend 폴더)
FRONTEND_FILE = Path(__file__).resolve().parent.parent / "frontend" / "rhc_calculator.html"
CALC_FILE = FRONTEND_FILE.parent / "rhc_calc.js"     # 화면이 불러 쓰는 계산 함수 파일
# 화면 파일은 브라우저가 저장해 둔 것을 쓰기 전에 매번 서버에 바뀌었는지 물어보게 함 (배포 직후 옛 화면이 보이지 않게)
NO_CACHE = {"Cache-Control": "no-cache"}

# 집 종류 (molit_parser.HOUSE_TYPES 와 같아야 함). 다른 글자가 오면 422
HouseType = Literal["아파트", "오피스텔", "연립다세대", "단독다가구"]


def get_connection():
    # DB 파일이 없으면 빈 파일을 새로 만들지 않고 안내 (배포 서버는 빌드 때 download_db.py로 받음)
    if not DB_PATH.exists():
        raise HTTPException(status_code=503, detail="DB 파일이 없습니다. backend 폴더에서 python download_db.py를 실행하세요.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # 결과를 컬럼 이름으로 꺼낼 수 있게 함
    return conn


# 건물 이름은 띄어쓰기를 빼고 맞춰 봄: '우성 1차'를 '우성1차'로 붙여 쳐도 찾게 (검색어는 띄어쓰기로 나누므로 낱말에는 띄어쓰기가 없음)
NAME = "REPLACE(building_name, ' ', '')"


def like_pattern(text):
    """검색어를 LIKE 패턴으로 바꿈. %·_ 를 '아무 글자'가 아니라 글자 그대로 찾게 앞에 ! 를 붙임 (SQL의 ESCAPE '!' 와 짝)"""
    escaped = text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


@app.get("/", include_in_schema=False)
def index():
    """계산기 화면. 배포 서버에서는 화면과 API가 같은 주소를 씀"""
    return FileResponse(FRONTEND_FILE, headers=NO_CACHE)


@app.get("/rhc_calc.js", include_in_schema=False)
def calc_js():
    """계산 함수 파일. 화면이 <script src="rhc_calc.js"> 로 불러감 (폴더 전체는 열지 않음)"""
    return FileResponse(CALC_FILE, media_type="text/javascript", headers=NO_CACHE)


@app.get("/health")
async def health():
    """서버가 살아 있는지 확인하는 가장 작은 엔드포인트. async = 다른 요청이 모두 카카오를 기다리는 중이어도 바로 답함"""
    return {"status": "ok"}


@app.get("/regions")
def regions():
    """검색할 때 고를 수 있는 지역 목록 (화면의 지역 세 칸을 채울 때 사용). name 은 시·군·구: '강남구', '성남시 분당구'"""
    return [{"code": code, "sido": sido, "name": name} for code, sido, name in REGIONS]


def word_condition(word, alone):
    """검색어 낱말 하나의 조건: 이름이나 동에 들어 있거나, 지번이 그 글자로 시작하거나, 지역 이름임. alone = 낱말이 하나뿐인지. (SQL, 값 목록)"""
    pattern = like_pattern(word)
    codes = word_regions(word, alone)
    sql = (f"({NAME} LIKE ? ESCAPE '!' OR dong LIKE ? ESCAPE '!' "
           f"OR jibun LIKE ? ESCAPE '!' OR region_code IN ({', '.join('?' * len(codes))}))")
    return sql, [pattern, pattern, pattern[1:], *codes]    # pattern[1:] = 앞의 % 를 뺀 것 → '글자로 시작'


@app.get("/buildings")
def search_buildings(
    q: str = Query(..., min_length=1, max_length=100, description="건물명·동·지번"),
    region_code: str | None = Query(None, description="지역 번호 (예: 11680 강남구). 앞자리만 보내면 그 전체 (41 경기, 4113 성남시). 비우면 모든 지역"),
    house_type: HouseType | None = Query(None, description="집 종류. 비우면 전체"),
):
    """
    건물 목록 (건물 단위로 묶어서 반환). 검색어를 띄어쓰기로 나눠 모든 낱말이 이름·동·지번·지역 중 어딘가에 맞는 건물을 찾음
    순서: 지번이 딱 맞는 건물 → 이름에 맞는 낱말이 많은 건물 → 이름순
    단독다가구는 건물 이름과 번지가 없어(동까지만 앎) 나오지 않음. 거래는 /deals 에 지번과 이름을 빈칸으로 보내 동 전체를 받음
    """
    q = re.sub(r"전남\s+(?=광주(시|광역시)?(\s|$))", "전남", q)     # '전남 광주' → '전남광주' (2026-07에 합쳐진 이름을 띄어 친 것)
    words = list(dict.fromkeys(q.split()))     # 같은 낱말은 한 번만 찾음 (되풀이할수록 느려졌음)
    if not words:                  # 빈칸만 보낸 경우
        return []
    where, params = ["house_type <> '단독다가구'"], []
    for word in words:
        sql, values = word_condition(word, alone=len(words) == 1)
        where.append(sql)
        params += values
    if region_code:
        where.append("region_code BETWEEN ? AND ?")
        params += [region_code, region_code + "~"]         # '~'는 숫자보다 뒤 → 그 앞자리로 시작하는 번호 모두
    if house_type:
        where.append("house_type = ?")
        params.append(house_type)
    marks = ", ".join("?" * len(words))
    name_hits = " + ".join([f"({NAME} LIKE ? ESCAPE '!')"] * len(words))    # 맞으면 1, 아니면 0 을 더함
    sql = f"""
        SELECT region_code, house_type, dong, jibun, building_name,
               (SELECT COUNT(*) FROM deals WHERE building_id = buildings.id) AS deal_count
        FROM buildings
        WHERE {" AND ".join(where)}
        ORDER BY jibun IN ({marks}) DESC, {name_hits} DESC, building_name, dong, region_code, house_type, jibun
        LIMIT 50
    """
    params += words + [like_pattern(w) for w in words]
    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    # 같은 동 이름이 여러 곳에 있으므로(예: 신사동) 지역 이름을 같이 보냄
    return [{**dict(r), "region": region_name(r["region_code"])} for r in rows]


@app.get("/deals")
def building_deals(
    region_code: str = Query(..., description="시군구 코드 (예: 11110)"),
    house_type: HouseType = Query(..., description="집 종류 (지번과 이름이 같아도 종류가 다르면 다른 집)"),
    dong: str = Query(..., description="동 이름"),
    jibun: str = Query(..., description="지번"),
    building_name: str = Query(..., description="건물명"),
):
    """
    건물 하나의 거래 목록 (최신 계약일 순, 최대 10,000건. 가장 많은 단지가 약 3,000건). 건물은 /buildings 결과의 값으로 지정
    같은 날 계약이 여러 건이면 월세가 큰 것 → 보증금이 큰 것 순서 (화면은 맨 앞 거래로 값을 채움)
    """
    sql = """
        SELECT CASE WHEN monthly_rent > 0 THEN '월세' ELSE '전세' END AS deal_type,
               deposit, monthly_rent, exclusive_area, CAST(floor AS TEXT) AS floor,
               deal_ymd / 10000 AS deal_year, deal_ymd / 100 % 100 AS deal_month, deal_ymd % 100 AS deal_day,
               CASE contract WHEN 1 THEN '신규' WHEN 2 THEN '갱신' ELSE '' END AS contract_type
        FROM deals
        WHERE building_id = (SELECT id FROM buildings WHERE region_code = ? AND house_type = ? AND dong = ?
                             AND jibun = ? AND building_name = ?)
        ORDER BY deal_ymd DESC, monthly_rent DESC, deposit DESC, exclusive_area DESC, deals.floor DESC
        LIMIT 10000
    """
    conn = get_connection()
    try:
        rows = conn.execute(sql, (region_code, house_type, dong, jibun, building_name)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def kakao_failed(path, error, service="주소 검색"):
    """카카오 오류를 서버 기록에 남기고 화면에 보낼 오류를 만듦: 하루 한도를 다 썼으면 429, 나머지는 502. error 에는 상태 코드만 있음 (좌표·주소·카카오 응답 본문 없음)"""
    log.warning("%s 카카오 오류: %s", path, error)
    if isinstance(error, KakaoQuotaError):
        return HTTPException(status_code=429, detail=f"오늘 {service} 한도를 다 썼습니다. 내일 다시 시도하세요.")
    return HTTPException(status_code=502, detail=f"{service} 서비스에 연결하지 못했습니다. 잠시 후 다시 시도하세요.")


class Point(BaseModel):
    """좌표 하나 (한국 안만: 위도 33~39, 경도 124~132)"""
    latitude: float = Field(ge=33, le=39)
    longitude: float = Field(ge=124, le=132)


class WorkplaceRequest(BaseModel):
    query: str = Field(max_length=100, description="직장 주소·역·회사 이름")
    near: Point | None = None         # 이 자리에서 가까운 곳부터 (고른 매물이나 지도 한가운데)
    region_code: str | None = None    # near 가 없을 때: 이 지역의 한가운데에서 가까운 곳부터 (41 경기, 4113 성남시)


@app.post("/geocode", dependencies=KAKAO)
def geocode(body: WorkplaceRequest):
    """
    직장 찾기. 정확한 주소면 그 주소(같은 주소가 여러 도시에 있으면 최대 10개), 아니면 장소 후보
    기준 위치가 있으면 가까운 곳부터. 카카오 REST 키는 서버에만 두고 브라우저에는 결과만 보냄
    """
    query, region = body.query.strip(), region_name(body.region_code) if body.region_code else ""
    results = []
    if query:
        try:
            near = (body.near.latitude, body.near.longitude) if body.near else region_center(region) if region else None
            results = find_workplace(query, near)
        except KakaoRequestError as e:
            raise kakao_failed("/geocode", e)
    if not results:
        raise HTTPException(status_code=404, detail="찾지 못했습니다. 주소, 역 이름, 회사 이름으로 입력해 보세요.")
    return {"results": results}


@app.get("/address", dependencies=KAKAO)
def home_address(
    q: str = Query(..., min_length=1, max_length=100, description="집 주소 (동과 번지, 또는 도로명 주소)"),
    region_code: str | None = Query(None, description="지역 번호 (예: 11500 강서구). 앞자리만 보내면 그 전체 (41 경기). 비우면 모든 지역"),
):
    """집 주소로 위치 찾기 (실거래 검색에 없는 다가구 등). 정확한 주소만 최대 10개. 카카오에서 바로 찾아 돌려주고 저장하지 않음"""
    query, region = q.strip(), region_name(region_code) if region_code else ""
    results = []
    if query and (region or not region_code):  # 모르는 지역 번호면 카카오에 묻지 않음
        try:
            results = find_home(query, region)
        except KakaoRequestError as e:
            raise kakao_failed("/address", e)
    if not results:
        raise HTTPException(status_code=404, detail="주소를 찾지 못했습니다. 동과 번지나 도로명 주소로 입력해 보세요.")
    return {"results": results}


@lru_cache(maxsize=1)
def read_data_info(path, changed):
    """/data-info 의 답. 거래를 모두 세느라 느려서 한 번만 하고 기억함. DB 파일 path 와 바뀐 시각 changed 가 달라지면 다시 셈 (오류는 기억하지 않음)"""
    conn = get_connection()
    try:
        count, latest = conn.execute("SELECT COUNT(*), MAX(deal_ymd) FROM deals").fetchone()
        saved = conn.execute("SELECT value FROM meta WHERE key = 'collected_at'").fetchone()
    finally:
        conn.close()
    collected_at = latest_deal = None
    if saved:       # 수집 시각은 SQLite가 UTC로 저장 (예: 2026-12-14 16:30:00) → 한국 시간(+9시간) 날짜
        collected_at = (datetime.strptime(saved[0], "%Y-%m-%d %H:%M:%S") + timedelta(hours=9)).date().isoformat()
    if latest:      # 20261212 → 2026-12-12
        latest_deal = f"{latest // 10000:04d}-{latest // 100 % 100:02d}-{latest % 100:02d}"
    return {"collected_at": collected_at, "latest_deal": latest_deal, "deal_count": count}


@app.get("/data-info")
def data_info():
    """데이터 기준일: 마지막으로 수집한 날(한국 시간)과 가장 늦은 계약일, 거래 수. 거래가 없으면 날짜는 null"""
    return read_data_info(DB_PATH, DB_PATH.stat().st_mtime_ns if DB_PATH.exists() else None)


@app.get("/location", dependencies=KAKAO)
def building_location(
    region_code: str = Query(..., description="지역 번호 (예: 11380)"),
    dong: str = Query(..., max_length=100, description="동 이름"),
    jibun: str = Query(..., max_length=100, description="지번 (없으면 빈칸)"),
    building_name: str = Query(..., max_length=100, description="건물명"),
):
    """건물 하나의 위치. 화면에서 건물을 고를 때마다 카카오에서 바로 찾아 돌려줌 (카카오 정책: 저장하지 않고 실시간 호출만)"""
    try:
        found = find_building_location(region_code, dong, jibun, building_name)
    except KakaoRequestError as e:
        raise kakao_failed("/location", e)
    if found is None:
        raise HTTPException(status_code=404, detail="건물 위치를 찾지 못했습니다.")
    return {"latitude": found[0], "longitude": found[1]}


class RouteRequest(BaseModel):
    start: Point   # 건물
    end: Point     # 직장
    mode: Literal["transit", "walk", "car"] = "transit"   # 통근 수단: 대중교통, 도보, 자가용


@app.post("/route", dependencies=KAKAO)
def commute_route(body: RouteRequest):
    """
    통근 경로: 대중교통은 가장 빠른 경로 + 카카오 추천 3개, 도보·자가용은 1개. 카카오에서 바로 받아 돌려주고 저장하지 않음 (카카오 정책: 실시간 호출만)
    좌표는 주소창(GET)이 아니라 본문(POST)으로 받음: 서버 접속 기록에 좌표가 남지 않게
    departure = 자가용의 출발 시각(다음 평일 아침 8시), 다른 수단은 null
    """
    points = (body.start.latitude, body.start.longitude, body.end.latitude, body.end.longitude)
    departure = next_workday_8am(datetime.now(timezone.utc)) if body.mode == "car" else None
    try:
        if body.mode == "car":
            routes = find_car_routes(*points, departure)
        elif body.mode == "walk":
            routes = find_walk_routes(*points)
        else:
            routes = find_transit_routes(*points)
    except KakaoQuotaError:
        raise HTTPException(status_code=429, detail="오늘 경로 조회 한도를 다 썼습니다. 직선거리로 추정합니다.")
    except KakaoRequestError as e:
        raise kakao_failed("/route", e, "경로")
    if not routes:
        raise HTTPException(status_code=404, detail="경로를 찾지 못했습니다.")
    return {"routes": routes, "departure": departure.strftime("%Y-%m-%dT%H:%M") if departure else None}
