# 개발 문서

[← README](../README.md)

## 파일

| 파일 | 역할 |
|---|---|
| `backend/main.py` | 지역과 집 종류마다 수집 → 저장, 오래된 거래 정리 (지난 12개월과 이번 달만 남김) |
| `backend/molit_parser.py` | 국토부 API 호출, XML 파싱 |
| `backend/database.py` | 건물 표·거래 표 생성, 중복 없이 저장, 오래된 거래 정리 |
| `backend/kakao_geocoder.py`, `kakao_route.py` | 건물·직장·집 주소 위치 찾기, 대중교통·도보·자가용 경로 찾기 |
| `backend/api.py` | 조회 API와 화면 제공 (FastAPI) |
| `backend/guard.py` | 접속 기록에서 검색어 지우기, 한 사람의 하루 카카오 조회 횟수 제한 |
| `backend/download_db.py` | 완성된 DB 받기 |
| `backend/regions.py` | 지역 목록 표 (번호, 시·도, 시·군·구), 지역 이름 찾기 |
| `frontend/rhc_calculator.html` | 계산기 화면 |
| `frontend/rhc_calc.js` | 계산 함수, 거래 거르기 함수 |

## 설계에서 정한 것

- **카카오 결과(좌표·경로)는 저장하지 않습니다.** 카카오 정책에 따라 필요할 때마다 조회하고, 좌표가 서버 기록에 남지 않도록 경로 조회와 직장 찾기는 POST 본문으로 받고, 지도에서 누른 곳의 주소와 고른 지역의 위치는 화면이 카카오에 바로 묻습니다.
- **검색한 주소는 서버 기록에 남기지 않습니다.** 접속 기록에는 접속한 사람의 IP가 함께 적히므로 검색어를 지우고 적습니다. 소득·보증금·대출은 화면에서만 계산하고 서버로 보내지 않습니다.
- **한 사람이 카카오 하루 한도를 다 쓰지 못하게 합니다.** 배포 서버는 카카오를 부르는 기능 네 가지에 각각 한 사람 하루 300번까지만 답합니다.
- **지역은 목록 표 하나로 관리합니다.** 수집·검색·화면의 지역 칸이 모두 `regions.py`의 표를 씁니다. 전국으로 넓힐 때는 이 표에 173줄을 더했고, DB 구조와 계산식은 바꾸지 않았습니다.
- **건물 이름과 주소는 한 번만 저장합니다.** 거래에는 건물 번호만 적어서, 거래마다 되풀이해 적던 때의 115MB가 22MB로 줄고 배포 서버에서 서울 전체 검색이 1.07초에서 0.20초가 되었습니다. (서울 기준, 전국 네 종류는 86MB)
- **다가구는 동 하나를 건물 하나처럼 저장합니다.** 국토부 자료에 건물 이름과 번지가 없어 둘을 빈칸으로 둡니다. 그래서 DB 구조가 그대로이고, 건물 검색에는 나오지 않습니다.
- **DB는 git에 올리지 않습니다.** 자주 바뀌어서 GitHub 릴리스 `data`에 두고, Render가 빌드할 때 받습니다.
- **테스트를 통과한 커밋만 배포합니다.** 실패하면 이전 배포가 그대로 돌아갑니다.

## 실행 방법

### 1. 설치와 DB 받기

Python 3.13 기준입니다.

```bash
git clone https://github.com/HY25N/RHC.git
cd RHC/backend
pip install -r requirements.txt
python download_db.py
```

라이브러리는 모두 정해 둔 버전으로 설치됩니다. (`requirements.txt`, `constraints.txt`) 이미 DB가 있으면 받지 않습니다. `--force`를 붙이면 직접 수집한 DB도 릴리스 파일로 덮어쓰니 주의하세요.

### 2. API 키

RHC 맨 위 폴더에 `.env` 파일을 만듭니다. (git에 올라가지 않음)

```text
KAKAO_REST_API_KEY=카카오 REST API 키 (직장·건물 위치, 통근 경로)
MOLIT_API_KEY=공공데이터포털 키 (직접 수집할 때만)
```

직접 수집하려면 공공데이터포털에서 국토교통부 전월세 실거래가 API 네 개(아파트, 오피스텔, 연립다세대, 단독/다가구)의 활용신청이 필요합니다.

지도를 보려면 카카오 **JavaScript 키**(REST 키와 다름)를 `frontend/rhc_calculator.html` 위쪽 `sdk.js?appkey=` 뒤의 키와 바꾸고(뒤의 `&libraries=services`는 그대로), 카카오 개발자 사이트의 JavaScript SDK 도메인에 `http://127.0.0.1:8000`을 등록합니다. 없으면 지도만 빠지고 계산은 그대로 됩니다.

### 3. 실행

```bash
python -m uvicorn api:app --reload
```

`http://127.0.0.1:8000/`을 열면 계산기가 나옵니다. API 문서는 `/docs`에 있습니다. (배포 서버에서는 꺼 둠) VS Code Live Server(`127.0.0.1:5500`)로 화면을 열어도 이 서버에 연결됩니다.

1. **직장**과 **집 A·B**를 검색하거나 지도를 우클릭해 고릅니다. 월급과 근무일은 '바꾸기'에서 고칩니다.
2. 두 집을 고르면 결과 화면이 나옵니다. 보증금·월세·통근이 자동으로 채워지고 지도에 경로가 그려집니다.
3. 관리비·공과금을 넣고, '거래'·'통근'·'대출'을 눌러 바꿔 가며 비교합니다.

처음이라면 '예시 보기'로 결과부터 볼 수 있습니다.

### 4. 데이터 직접 수집 (선택)

```bash
python main.py
python main.py --full
python main.py 부산 제주 --full
python main.py 강남구 성남시 "서울 중구"
```

- 기본은 모든 지역의 최근 3개월, `--full`은 지난 12개월에 이번 달을 더한 13개월(전국 256곳에 약 40분)입니다. 언제나 네 집 종류를 모두 받습니다.
- 시·도나 시·군·구 이름을 붙이면 그곳만 받습니다. `중구`처럼 여러 도시에 있는 이름은 `"서울 중구"`처럼 시·도와 같이 씁니다.
- 3개월을 다시 받는 이유는 전월세 신고 기한이 계약 후 30일이라 지난달 거래도 늦게 들어오기 때문입니다.
- 다시 실행해도 같은 거래는 한 번만 저장되고, 중간에 멈춰도 그때까지 받은 거래는 남습니다. 화면에 나오는 수집일은 모든 지역을 끝까지 받았을 때만 바뀝니다.
- DB 파일(`rhc_deals.db`)이 없을 때는 `--full`로 시작합니다. v1.9까지 쓰던 `rhc_database.db`는 더 이상 쓰지 않습니다.
- 끝까지 받지 못한 묶음(지역·집 종류·달)이 있으면 마지막에 알려 줍니다. 같은 명령을 다시 실행하면 채워집니다.

### 5. 테스트

`backend` 폴더에서:

```bash
pip install -r requirements-dev.txt
pytest
```

저장소 맨 위 폴더에서 (Node 22 이상):

```bash
node --test "frontend/tests/*.test.js"
```

pytest 635개, Node 80개입니다. 가짜 DB와 가짜 API 응답을 써서 진짜 DB·키·인터넷이 필요 없습니다. pytest 중 162개는 컴퓨터에 설치된 크롬(없으면 엣지)으로 화면을 열어 확인합니다. PR마다, 그리고 `main`·`develop`에 병합될 때 GitHub Actions가 자동으로 돌립니다.

## API

| 주소 | 내용 |
|---|---|
| `GET /buildings?q=&region_code=&house_type=` | 건물명·동·지번·지역 이름 검색 (최대 50건, 지역 번호와 집 종류는 선택. 단독다가구는 나오지 않음) |
| `GET /deals?region_code=&house_type=&dong=&jibun=&building_name=` | 건물의 거래 목록 (최신순, 최대 10,000건). 단독다가구는 지번과 이름을 빈칸으로 보내면 그 동의 거래 |
| `GET /location?region_code=&dong=&jibun=&building_name=` | 건물 위치 |
| `POST /geocode` | 직장 찾기 (`query`: 주소·역·회사 이름. `near`나 `region_code`를 주면 가까운 곳부터) |
| `GET /address?q=&region_code=` | 집 주소로 위치 찾기 (정확한 주소만 최대 10건, 지역 번호는 선택. 번지 `lot`도 줌) |
| `POST /route` | 통근 경로 (`mode`: `transit` 최대 4개, `walk`·`car` 1개. 시간·거리·요금, 탈것마다 걸리는 시간 `rides`, 지도 선 좌표) |
| `GET /data-info` | 데이터 수집일, 가장 최근 계약일, 거래 수 |
| `GET /regions`, `GET /health` | 지역 목록(번호, 시·도, 시·군·구), 서버 상태 |

`/buildings`·`/geocode`·`/address`의 `region_code`는 앞자리만 보내도 됩니다. (`11680` 강남구, `4113` 성남시 전체, `41` 경기 전체) `house_type`은 `아파트`·`오피스텔`·`연립다세대`·`단독다가구` 중 하나입니다. 찾지 못하면 404, 필요한 값이 없거나 틀리면(검색어는 100글자까지) 422, 카카오 하루 한도나 한 사람의 하루 횟수를 넘으면 429, 카카오 연결 문제면 502, DB가 없으면 503을 돌려줍니다.

## 배포

Render 무료 웹 서비스(Singapore)가 `main` 브랜치를 배포합니다. 설정은 `render.yaml`에 기록해 두었습니다. (기록용이라 파일을 고쳐도 Render 설정은 바뀌지 않음) 무료 서버는 15분 동안 요청이 없으면 잠들어서 cron-job.org가 10분마다 `/health`를 부릅니다.

**DB 갱신 (1~2주마다)**: PC에서 `python main.py` → GitHub 릴리스 `data`의 `rhc_deals.db`와 설명 글의 숫자 교체 → Render에서 Manual Deploy. 잘못된 파일이면 빌드가 실패하고 이전 배포가 유지됩니다.

## 브랜치

`main` ← `develop` ← `feature/*`·`docs/*` 구조이며, 기능 단위 PR로 테스트를 통과한 뒤 병합합니다.
