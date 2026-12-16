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

// 통근 시간 가치: 통근 1시간을 내 시급의 몇 %로 볼지 (기본 50% = 미국 교통부 출퇴근 기준)
const TIME_VALUES = [
  { value: 0,   label: '0% 돈만' },
  { value: 30,  label: '30% 쉬거나 책 읽음' },
  { value: 50,  label: '50% 기본' },
  { value: 70,  label: '70% 붐비거나 운전' },
  { value: 100, label: '100% 일하는 시간과 같음' },
];
const DEFAULT_TIME_VALUE = 50;

// 예금 금리 기본값(연 %): 보증금에 묶인 내 돈을 예금에 넣었다면 받았을 이자. 기준금리가 바뀌면 두 줄 같이 고치기
const DEFAULT_SAVING_RATE = 3.5;
const SAVING_RATE_NOTE = '한국은행 기준금리 3.25%(2026-11-26) + 0.25%p';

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
// x   = { name, deposit, loanAmount, loanRate, rent, mgmt, util, commuteMin, fare }  (금액 만원, 금리 연 %, 통근 편도 분)
// ctx = { days, hourly, timeValue, savingRate }  (월 근무일, 시급 만원/시간, 시간 가치 %, 예금 금리 연 %)
// RHC = ① 고정 주거비 + ② 보증금 비용 + ③ 통근 비용
//     = 통장에서 나가는 돈(①, 대출 이자, 교통비) + 보이지 않는 비용(내 돈 이자 손실, 시간)
function calcListing(x, ctx) {
  const fixed = x.rent + x.mgmt + x.util;                                    // ① 월세 + 관리비 + 공과금
  const loan = Math.max(0, Math.min(x.loanAmount, x.deposit));               // 대출금은 보증금을 넘지 않게
  const loanInterest = loan * x.loanRate / 100 / 12;                          // ② 대출 이자
  const depositLoss = Math.max(0, x.deposit - loan) * ctx.savingRate / 100 / 12;   // ② 내 돈 이자 손실
  const commuteHours = x.commuteMin * 2 / 60 * ctx.days;                      // 월 통근 시간(왕복)
  const timeCost = commuteHours * ctx.hourly * ctx.timeValue / 100;          // ③ 시간 비용
  const cash = fixed + loanInterest + x.fare;                                 // 통장에서 나가는 돈
  const hidden = depositLoss + timeCost;                                      // 보이지 않는 비용
  return {
    name: x.name, fixed, loan, loanInterest, depositLoss, fare: x.fare, commuteHours, timeCost,
    cash, hidden,
    total: cash + hidden,                                                     // RHC
    nonTime: cash + depositLoss,                                              // 시간을 뺀 비용 (손익분기 계산용)
  };
}

// Node(테스트)에서 불렀을 때만 함수를 내보냄. 브라우저에서는 위 함수들이 그냥 전역으로 쓰임
if (typeof module !== 'undefined') {
  module.exports = { COMMUTE_MODES, TIME_VALUES, DEFAULT_TIME_VALUE, DEFAULT_SAVING_RATE, SAVING_RATE_NOTE, fmt, hourlyWage, distanceKm, estimateCommute, calcListing };
}
