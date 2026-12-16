/*
  RHC 계산 함수 모음 (화면과 상관없는 계산만)
  ─────────────────────────────────────────────
  - 화면(rhc_calculator.html)이 <script src="rhc_calc.js"> 로 불러서 씁니다.
  - 테스트(frontend/tests/calc.test.js)가 Node 로 불러서 검사합니다.
  - 여기서는 화면(document)을 건드리지 않습니다. 숫자를 받아 숫자를 돌려줄 뿐입니다.
  단위: 금액은 모두 "만원/월", 시급은 "만원/시간".
*/

// 통근 수단별 직선거리 기준 속도(km/h)와 여유 시간(분)
const COMMUTE_MODES = {
  transit: { label: '대중교통', kmh: 15, buffer: 10 },   // 역까지 걷기·기다리기 포함
  car:     { label: '자가용',   kmh: 20, buffer: 5  },   // 주차·차까지 걷기 포함
  walk:    { label: '도보',     kmh: 4,  buffer: 0  },
};

// 숫자를 '1,234.5' 처럼 (소수 최대 1자리)
const fmt = n => n.toLocaleString('ko-KR', { maximumFractionDigits: 1 });

// 적용 시급(만원/시간): 월급 / 시급 두 가지 방식
// wage 는 원 단위, income 은 만원 단위
function hourlyWage({ mode, income = 0, wage = 0, hours = 0, days = 0 }) {
  if (mode === 'wage') return wage / 10000;
  return hours * days > 0 ? income / (hours * days) : 0;   // 월급 ÷ 월 근무시간
}

// 두 좌표 사이 직선거리(km): 하버사인 공식
function distanceKm(lat1, lng1, lat2, lng2) {
  const R = 6371;                                    // 지구 반지름(km)
  const rad = d => d * Math.PI / 180;
  const dLat = rad(lat2 - lat1), dLng = rad(lng2 - lng1);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

// 편도 통근 시간(분) 추정: 직선거리 ÷ 속도 + 여유 시간. mode 는 COMMUTE_MODES 의 키
function estimateCommute(km, mode) {
  const m = COMMUTE_MODES[mode] || COMMUTE_MODES.transit;   // 모르는 값이면 대중교통
  return Math.round(km / m.kmh * 60 + m.buffer);
}

// 매물 하나의 RHC 계산
// x   = { name, deposit, loanAmount, loanRate, rent, mgmt, util, commuteMin, fare }
// ctx = { days, hourly }
function calcListing(x, ctx) {
  const interest = Math.min(x.loanAmount, x.deposit) * x.loanRate / 100 / 12;  // 월 대출 이자
  const commuteHours = x.commuteMin * 2 / 60 * ctx.days;                        // 월 통근 시간(왕복)
  const commute = commuteHours * ctx.hourly + x.fare;                           // 시간 가치 + 교통비
  return {
    name: x.name,
    vals: [x.rent, x.mgmt, x.util, interest, commute],   // 화면 LABELS 순서와 동일
    base: x.rent + x.mgmt + x.util,                       // 기본 비용(월세+관리비+공과금)
    total: x.rent + x.mgmt + x.util + interest + commute, // RHC
    commuteHours,
  };
}

// Node(테스트)에서 불렀을 때만 함수를 내보냄. 브라우저에서는 위 함수들이 그냥 전역으로 쓰임
if (typeof module !== 'undefined') {
  module.exports = { COMMUTE_MODES, fmt, hourlyWage, distanceKm, estimateCommute, calcListing };
}
