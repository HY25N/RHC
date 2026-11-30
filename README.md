# RHC (Real Housing Cost) - 실질 주거비 계산기

월세와 관리비만 비교하는 방식에서 벗어나, **직장까지의 출퇴근 시간을 내 시급으로 환산해 실제 주거비에 합산**하는 비교 계산기입니다.

현재는 **실거래 데이터 파이프라인과 계산기 화면이 연동된 단계(v0.3)** 입니다. 건물을 검색하면 실제 전월세 거래 기록으로 보증금·월세를 채울 수 있습니다.

## 계산 모델

```text
실질 주거비 = 월세 + 관리비 + 공과금 + 보증금 대출 이자 + 통근 기회비용
통근 기회비용 = 통근 시간 가치 + 교통비
통근 시간 가치 = 적용 시급 × 왕복 통근 시간 × 월 근무일
```

관리비, 공과금, 대출 조건, 교통비는 공개 API로 구하기 어려워 사용자가 직접 입력합니다.

## 진행 현황

```mermaid
flowchart TB
    subgraph DONE["완료 (v0.3)"]
        direction LR
        A["수집<br/>molit_parser"] --> B["저장<br/>database"] --> C["지오코딩<br/>kakao_geocoder"] --> D["파이프라인<br/>main.py"] --> E["조회 API<br/>FastAPI"] --> F["계산기 화면<br/>rhc_calculator.html"]
    end
    subgraph TODO["예정"]
        direction LR
        G["지도 · 직장 위치"] --> H["통근 시간 추정"] --> I["배포"]
    end
    DONE --> TODO
    classDef done fill:#d4edda,stroke:#1d7a46,color:#1f2933
    classDef todo fill:#ffffff,stroke:#829ab1,color:#1f2933
    class A,B,C,D,E,F done
    class G,H,I todo
```

- [x] 국토부 아파트 전월세 실거래 수집 (페이지네이션, 지번 포함)
- [x] SQLite 저장, 재실행 시 중복 방지 (UNIQUE + INSERT OR IGNORE)
- [x] 카카오 지오코딩 (동+지번 주소 검색, 건물 단위 1회 조회)
- [x] 수집 → 저장 → 지오코딩 파이프라인 (`main.py`)
- [x] 조회 API (FastAPI): 건물 검색, 건물별 거래 조회
- [x] 최근 3개월 자동 수집, 국토부 API 오류 응답 로그 표시
- [x] 프론트 연동: 매물 A/B 건물 검색, 면적별 최근 거래 목록, 클릭해서 보증금·월세 채우기
- [ ] 지도 표시, 직장 위치 입력, 통근 시간 계산 (직선 거리 추정 → 경로 API)
- [ ] 배포
- [ ] 안정성 보강, 데이터 확장(서울 전체), DB 정규화

## 데이터 파이프라인

```text
국토부 API → molit_parser.py → database.py (SQLite) → kakao_geocoder.py → rhc_database.db
  (수집·파싱)      (저장, 중복 방지)         (좌표 변환)
```

| 파일 | 역할 |
|---|---|
| `backend/molit_parser.py` | 국토부 API 호출, XML 파싱, 페이지 반복 수집 |
| `backend/database.py` | 테이블 생성, 중복을 건너뛰는 저장 |
| `backend/kakao_geocoder.py` | 동+지번 주소로 좌표 조회, DB 갱신 |
| `backend/main.py` | 위 세 단계를 순서대로 실행 |

## 실행 방법

### 1. 설치

```bash
git clone https://github.com/HY25N/RHC.git
cd RHC/backend
pip install -r requirements.txt
```

### 2. API 키 설정

`backend` 폴더에 `.env` 파일을 만들고 키를 넣습니다. 이 파일은 git에 올라가지 않습니다.

```text
MOLIT_API_KEY=공공데이터포털에서 발급받은 키
KAKAO_REST_API_KEY=카카오 개발자 사이트에서 발급받은 REST API 키
```

### 3. 실행

```bash
python main.py
```

- 첫 실행: 거래 데이터를 적재하고 좌표를 채웁니다.
- 두 번째 실행: `신규 0건 적재, N건 중복 스킵`이 나오면 중복 방지가 정상 동작하는 것입니다.
- DB 파일(`rhc_database.db`)은 실행한 폴더에 만들어집니다.

수집 기간은 실행한 날을 기준으로 **최근 3개월(이번 달 포함)** 이 자동으로 정해집니다. 이번 달은 신고 기간(계약 후 30일)이 끝나지 않아 건수가 적을 수 있고, 나중에 다시 실행하면 새 거래만 추가됩니다.

지역은 코드에 고정되어 있습니다. 바꾸려면 `backend/molit_parser.py`의 `lawd_cd`(시군구 코드, 기본 종로구 `11110`)를 수정하세요. 지오코더의 주소 접두어(`서울특별시 종로구`)도 함께 바꿔야 합니다.

### 4. 조회 API 서버 실행

```bash
python -m uvicorn api:app --reload
```

- `http://127.0.0.1:8000/docs`: API 문서 (직접 호출해 볼 수 있음)
- `/buildings?q=건물명`: 건물명 검색 (예: `/buildings?q=경희궁`)
- `/deals?region_code=…&dong=…&jibun=…&building_name=…`: 건물별 거래 조회

서버를 켜기 전에 `python main.py`를 한 번 실행해서 DB(`rhc_database.db`)가 만들어져 있어야 합니다.

### 5. 계산기 화면 실행

API 서버를 켜 둔 상태에서 `frontend/rhc_calculator.html`을 VS Code Live Server로 엽니다(`http://127.0.0.1:5500`). API는 이 주소에서 오는 요청만 허용하도록(CORS) 설정되어 있습니다.

1. 매물 A/B의 **건물 검색** 칸에 건물명을 입력합니다. (예: `경희궁`)
2. 목록에서 건물을 고르면 면적별 최근 거래(최대 20건)가 표로 나오고, 가장 최근 거래로 보증금·월세가 채워집니다.
3. 표에서 다른 거래를 누르거나 값을 직접 고칠 수 있습니다. 통근 시간 등 나머지 값을 입력하면 두 매물의 실질 주거비가 비교됩니다.

## 검증 결과

| 항목 | 개선 전 | 개선 후 |
|---|---|---|
| 수집 건수 (종로구 2023-12) | 10건 | 223건 (페이지네이션) |
| 지오코딩 (2023-12) | 20건 전부 실패 | 201건 전부 성공 (건물명 → 동+지번 검색) |
| 재실행 | 중복 적재 | 신규 0건 |

최신 월 검증 (종로구 2026-10): 135건 수집, 신규 130건 적재(5건은 동일 조건 거래로 중복 처리), 지오코딩 대상 49개 건물 모두 성공.

3개월 수집 검증 (종로구 2026-09~11, 2026-11-30 실행): 360건(9월 126, 10월 134, 11월 100), 검색 가능 건물 50개 → 70개, 좌표 누락 0건.

지오코딩 성공은 카카오가 결과를 돌려줬다는 의미이며, 좌표가 실제 위치와 일치하는지는 전수 검증하지 않았습니다.

## 데이터베이스

테이블 `real_estate_deals` (SQLite)

| 컬럼 | 설명 |
|---|---|
| `region_code`, `dong`, `jibun` | 시군구 코드, 동, 지번 |
| `building_name` | 건물명 |
| `deal_type` | 전세 또는 월세 |
| `deposit`, `monthly_rent` | 보증금, 월세 (만원) |
| `exclusive_area` | 전용면적 (㎡) |
| `deal_year`, `deal_month`, `deal_day` | 계약일 |
| `floor` | 층 |
| `latitude`, `longitude` | 좌표 (지오코딩 후 채워짐) |

지역코드, 동, 건물명, 거래 유형, 금액, 면적, 계약일, 층의 조합이 같으면 같은 거래로 보고 한 번만 저장합니다.

## 알려진 한계

- 지역(종로구)이 코드에 고정되어 있습니다.
- 국토부 API 요청에 timeout은 아직 적용하지 않았습니다. (에러 응답 감지는 적용, 카카오 요청에는 timeout 적용됨)
- 통근 시간은 아직 사용자가 직접 입력합니다. (지도·자동 추정 예정)
- 계산기 화면은 로컬 API(`127.0.0.1:8000`)에 연결되며, 아직 배포되지 않았습니다.
- 국토부 데이터에 호수 정보가 없어, 같은 단지·층·면적·금액·날짜의 거래는 하나로 합쳐집니다.
- 아파트 전월세만 수집합니다.
- `schema.sql`은 실제 테이블 구조와 일치하지 않아 갱신 예정입니다.

## 기술 스택

- Python (requests, python-dotenv, FastAPI, uvicorn)
- HTML · JavaScript, Chart.js (계산기 화면)
- SQLite
- 국토교통부 아파트 전월세 실거래가 API (공공데이터포털)
- 카카오 Local API (지오코딩)

## 개발 방식

`main` ← `develop` ← `feature/*` 브랜치 구조로, 기능 단위 PR로 병합합니다. 한 번에 하나씩 수정하고, 실행해서 확인한 뒤 커밋합니다.