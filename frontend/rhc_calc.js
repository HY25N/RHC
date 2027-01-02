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

// 직선거리가 이보다 멀면(km) 먼 통근: 경로를 못 받아도 추정하지 않고, 대중교통이면 KTX 가 빠졌을 수 있다고 알려 줌
const FAR_KM = 40;

// 통근 시간 가치: 통근 1시간을 내 시급의 몇 %로 볼지 (기본 50% = 미국 교통부 출퇴근 기준)
const TIME_VALUES = [
  { value: 0,   label: '시간 제외(0%)' },
  { value: 30,  label: '30%' },
  { value: 50,  label: '보통 출퇴근(50%)' },
  { value: 70,  label: '70%' },
  { value: 100, label: '근무 시간 비례(100%)' },
];
const DEFAULT_TIME_VALUE = 50;

// 시급 기본값(원): 2027년 최저임금. 해마다 바뀌면 고치기
const DEFAULT_WAGE = 10700;

// 예금리 기본값(연 %): 보증금에 묶인 내 돈을 예금에 넣었다면 받았을 이자. 기준금리가 바뀌면 두 줄 같이 고치기
const DEFAULT_SAVING_RATE = 3.5;
const SAVING_RATE_NOTE = '기준금리 3.25% + 0.25%p';
// 예금 이자에서 떼는 세금(%): 소득세 14% + 지방소득세 1.4%. 월급을 세후로 넣으므로 이자도 손에 쥐는 만큼만 셈
const INTEREST_TAX = 15.4;

// 숫자를 '1,234.5' 처럼 (소수 최대 1자리)
const fmt = n => n.toLocaleString('ko-KR', { maximumFractionDigits: 1 });

// 입력칸 글자를 숫자로. 빈칸·글자·음수와 셀 수 없이 큰 수(1e999)는 0
const numberOf = text => { const n = parseFloat(text); return n > 0 && n < Infinity ? n : 0; };

// 적용 시급(만원/시간): 월급 / 시급 두 가지 방식
// wage 는 원 단위, income 은 만원 단위
function hourlyWage({ mode, income = 0, wage = 0, hours = 0, days = 0 }) {
  if (mode === 'wage') return wage / 10000;
  return hours * days > 0 ? income / (hours * days) : 0;   // 월급 ÷ 월 근무시간
}

// 통근 비용을 셀 출근일: 재택근무를 하면 일하는 날보다 적게 나감. days 는 월 근무일, go 는 월 출근일 칸 (빈칸 '' 이면 근무일마다 출근)
// 시급은 근무일로 나누므로 여기에 안 씀. 근무일을 줄여서 재택을 나타내면 시급이 올라 통근 시간 비용이 그대로였음
function commuteDays(days, go) {
  if (go === '' || days <= go) return days;                  // 일하는 날보다 많이 나갈 수는 없음
  return go;                                                 // 0 도 여기로: 빈칸이 아니라 한 번도 안 나가는 것
}
// 주 며칠 재택 → 한 달 며칠 (한 달은 평균 365 ÷ 7 ÷ 12 = 4.345주): 주 3일이면 13일
const homeDays = week => Math.round(week * 365 / 7 / 12);

// 두 좌표 사이 직선거리(km): 하버사인 공식
function distanceKm(lat1, lng1, lat2, lng2) {
  const R = 6371;                                    // 지구 반지름(km)
  const rad = d => d * Math.PI / 180;
  const dLat = rad(lat2 - lat1), dLng = rad(lng2 - lng1);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

// 편도 통근 시간(분) 추정: 직선거리 ÷ 속도 + 여유 시간. mode 는 COMMUTE_MODES 의 키. 먼 통근은 크게 틀리므로 null (강릉 → 서울이 696분으로 나왔음)
function estimateCommute(km, mode) {
  if (km > FAR_KM) return null;
  const { kmh, buffer } = COMMUTE_MODES[mode];
  return Math.round(km / kmh * 60 + buffer);
}

// 대중교통 경로 요금 글자: '1,550원', 범위면 '1,500~2,500원', 요금이 없으면 ''
// r 은 서버 /route 의 경로 하나 { minutes, rides: [{ name, minutes }], walk_minutes, fare, fare_max }
function fareText(r) {
  if (r.fare == null) return '';
  const won = n => n.toLocaleString('ko-KR');
  return r.fare_max == null ? `${won(r.fare)}원` : `${won(r.fare)}~${won(r.fare_max)}원`;
}

// 통근 칸 아래 근거 문구. r 은 서버 /route 의 경로 하나(distance 는 m), departure 는 자가용 출발 시각 '2026-12-22T08:00'
function routeNote(mode, r, departure) {
  if (mode === 'transit') return '대기 시간 제외';
  const km = `${fmt(r.distance / 1000)}km`;
  if (mode === 'walk') return `카카오 도보 경로 ${km}`;
  const [y, m, d, h] = departure.split(/[-T:]/).map(Number);
  const day = '일월화수목금토'[new Date(y, m - 1, d).getDay()];
  return `${km} · ${m}/${d}(${day}) ${h}시 출발 기준 (주차 제외)`;
}

// 먼 통근의 경로를 못 받았을 때 넣어 달라는 글자. blank 는 아직 빈칸인 것 ['통근 시간', '교통비']. 다 넣었으면 ''
function fillInText(blank) {
  if (blank.length === 0) return '';
  return `${blank.join('과 ')}${blank.includes('교통비') ? '를' : '을'} 직접 넣어 주세요.`;
}

// 대중교통 경로에서 좌표가 빠진 걷는 구간 [[출발, 도착], …]: 집 → 첫 정류장, 마지막 정류장 → 직장 (30m 안이면 뺌)
// 카카오 대중교통 응답에는 이 구간의 길이 없어서, 화면이 도보 경로로 따로 받아 그림. 좌표는 { latitude, longitude }
function walkGaps(r, start, end) {
  if (r.lines.length === 0) return [];
  const spot = ([latitude, longitude]) => ({ latitude, longitude });
  const first = spot(r.lines[0].points[0]), last = spot(r.lines[r.lines.length - 1].points.slice(-1)[0]);
  return [[start, first], [last, end]].filter(([a, b]) => distanceKm(a.latitude, a.longitude, b.latitude, b.longitude) > 0.03);
}

// 월 교통비(만원): 편도 요금(원) × 왕복 2 × 월 출근일, 소수 한 자리 반올림 (1,550원 × 2 × 22일 = 6.8). 요금이 없으면 null
function monthlyFare(fareWon, days) {
  if (fareWon == null) return null;
  return Math.round(fareWon * 2 * days / 1000) / 10;   // 원 → 만원(÷10,000)을 소수 한 자리로: ÷1,000 반올림 후 ÷10
}

// ㎡ → 평 (1평 = 400/121 ㎡ ≈ 3.3058㎡)
const toPyeong = sqm => sqm * 121 / 400;

// 매물 하나의 RHC 계산
// x   = { name, deposit, loanAmount, loanRate, rent, mgmt, util, commuteMin, fare, area }  (금액 만원, 금리 연 %, 통근 편도 분, 전용 면적 ㎡ — 없으면 0)
//       noCommute, noFare = 통근 시간, 교통비가 빈칸인지 (아직 모름. 0을 넣은 것과 구별. 도보의 교통비는 빈칸이어도 0원인 것을 앎)
// ctx = { days, hourly, timeValue, savingRate }  (월 출근일 commuteDays, 시급 만원/시간, 시간 가치 %, 예금리 연 %)
// RHC = ① 고정 주거비 + ② 보증금 비용 + ③ 통근 비용
//     = 실제 지출비(①, 대출 이자, 교통비) + 암묵적 비용(예치 이자 손실, 시간)
function calcListing(x, ctx) {
  const fixed = x.rent + x.mgmt + x.util;                                    // ① 월세 + 관리비 + 공과금
  const loan = Math.max(0, Math.min(x.loanAmount, x.deposit));               // 대출금은 보증금을 넘지 않게
  const loanInterest = loan * x.loanRate / 100 / 12;                          // ② 대출 이자
  const depositLoss = Math.max(0, x.deposit - loan) * ctx.savingRate / 100 / 12 * (1 - INTEREST_TAX / 100);   // ② 예치 이자 손실 (세금을 뺀 값)
  const commuteHours = x.commuteMin * 2 / 60 * ctx.days;                      // 월 통근 시간(왕복)
  const timeCost = commuteHours * ctx.hourly * ctx.timeValue / 100;          // ③ 시간 비용
  const cash = fixed + loanInterest + x.fare;                                 // 실제 지출비
  const hidden = depositLoss + timeCost;                                      // 암묵적 비용
  const total = cash + hidden;                                                // RHC
  const area = x.area > 0 ? x.area : null;                                    // 면적이 없으면 평·평당 표시 안 함
  return {
    name: x.name, fixed, loanInterest, depositLoss, fare: x.fare, commuteHours, dayMinutes: ctx.days > 0 ? Math.round(x.commuteMin * 2) : null, timeCost, noCommute: !!x.noCommute, noFare: !!x.noFare,
    cash, hidden, total,
    own: Math.max(0, x.deposit - loan),                                       // 묶이는 내 돈 (보증금 − 대출)
    area,
    pyeong: area && toPyeong(area),
    perPyeong: area && total / toPyeong(area),                                // 평당 월 비용
  };
}

// 계산할 매물인지: 보증금이나 월세가 있어야 함 (빈 매물은 결과 카드·판정 대신 안내를 보임)
function listingReady(l) {
  return l.deposit > 0 || l.rent > 0;
}

// 화면에 적는 값: 소수 한 자리로 반올림
const tenth = n => Math.round(n * 10) / 10;

// 내 기준: 편도 10분 멀어지거나 보증금이 1,000만원 늘면, 월세가 몇 만원 싸야 본전인지. 결과와 같은 계산(calcListing)으로 구함
function myStandard(ctx) {
  const cost = x => calcListing({ deposit: 0, loanAmount: 0, loanRate: 0, rent: 0, mgmt: 0, util: 0, commuteMin: 0, fare: 0, area: 0, ...x }, ctx).total;
  return { far: cost({ commuteMin: 10 }), deposit: cost({ deposit: 1000 }) };
}
function standardText(ctx) {                                 // 0만원으로 나오는 것은 뺌 (시간 가치 0%, 예금리 0%)
  const { far, deposit } = myStandard(ctx);
  return [['편도 10분 멀어지면', far], ['보증금 1,000만원 늘면', deposit]].filter(([, won]) => tenth(won) > 0).map(([when, won]) => `${when} 월세가 ${fmt(won)}만원 싸야 본전`);
}

// 두 집 비교: 어느 쪽이 덜 드는지, 그 집을 고르면 무엇을 얻고 잃는지. A, B 는 calcListing 결과
// diff = 화면에 적힌 두 합계의 차이. 나머지는 A 가 얼마나 적은지: cash = 표의 '실제 지출'(만원), own = 묶이는 내 돈(만원, 이자로 따져 작은 차이면 0), minutes = 하루 통근(분, 모르거나 출근을 안 하면 null)
const TIE = 1;                                               // 한 달 차이가 이 금액(만원)보다 작으면 비슷한 것으로 봄: 기다리는 시간처럼 빠진 것이 있어 딱 잘라 말할 수 없음
function compareListings(A, B) {
  const only = key => (A[key] === B[key] ? null : (A[key] ? 'A' : 'B'));               // 한쪽만 모르는 집 (둘 다 모르면 같은 조건)
  const noCommute = only('noCommute'), noFare = only('noFare');                      // 한쪽만 모르면 0분, 0원으로 계산된 쪽이 엉뚱하게 이기므로 판정하지 않음
  const gap = key => tenth(tenth(B[key]) - tenth(A[key])), total = gap('total');
  const winner = noCommute || noFare || Math.abs(total) < TIE ? null : (total > 0 ? 'A' : 'B');
  const minutes = A.noCommute || B.noCommute || A.dayMinutes === null ? null : B.dayMinutes - A.dayMinutes;
  // 이자 차이가 월 5천원(TIE 의 절반)을 넘으면 말함. 그러면 말하지 않은 것이 늘 그보다 작아서, 적힌 것만 보고도 왜 유리한지 알 수 있음
  const own = Math.abs(B.depositLoss - A.depositLoss) < TIE / 2 ? 0 : Math.round(B.own - A.own);
  // 면적 차이: 둘 다 면적이 있고 큰 쪽이 작은 쪽보다 20% 넘게 크면 경고
  let areaGap = null;
  if (A.area && B.area) {
    const wider = Math.max(A.area, B.area) / Math.min(A.area, B.area) - 1;
    if (wider > 0.2) areaGap = wider;
  }
  return { winner, diff: Math.abs(total), cash: gap('cash'), own, minutes, areaGap, noCommute, noFare };
}

const minutesText = n => [n >= 60 && `${Math.floor(n / 60)}시간`, (n % 60 || n < 60) && `${n % 60}분`].filter(Boolean).join(' ');
const transferText = n => `환승 ${n}번`;

const wonText = n => [n >= 10000 && `${fmt(Math.floor(n / 10000))}억`, n % 10000 && `${fmt(n % 10000)}만`].filter(Boolean).join(' ') + '원';      // 29000(만원) → 2억 9,000만원

// who 집을 고르면 무엇을 얻고 잃는지: 좋은 점을 먼저, 나쁜 점은 '대신' 뒤에. 큰 글씨는 추정이 든 계산값이므로, 여기에는 실제로 나가고 묶이는 돈과 걸리는 시간만 적음
// cash, own, minutes 는 그 집이 그만큼 적은 것. named 는 큰 글씨에 어느 집인지가 없어서 여기서 말할 때, home 은 재택하는 날이 있을 때(매일이 아니라 '출근하는 날')
function tradeText(who, cash, own, minutes, named, home) {
  const less = n => (n > 0 ? '적' : '많'), size = Math.abs(minutes);
  const items = [                                             // 앞에 다른 말이 있으면 '도'. 출퇴근은 늘 맨 뒤라 '고'로 이을 일이 없음
    { gap: cash, say: (first, name) => `나가는 돈${name ? '이' : '은'} 월 ${fmt(Math.abs(cash))}만원 ${less(cash)}`, end: cash > 0 ? '어요' : '아요' },
    { gap: own, say: first => `묶이는 내 돈${first ? '이' : '도'} ${wonText(Math.abs(own))} ${less(own)}`, end: own > 0 ? '어요' : '아요' },
    { gap: minutes, say: first => `${home ? '출근하는 날 출퇴근' : '출퇴근'}${first ? '이' : '도'} ${home ? '' : '하루 '}${minutesText(size)} ${minutes > 0 ? '덜' : '더'} 걸`, end: '려요' },
  ];
  const join = (list, name = '') => name + list.map((x, i) => x.say(!i, name) + (i === list.length - 1 ? x.end : '고')).join(', ') + '.';
  const good = items.filter(x => x.gap > 0), bad = items.filter(x => x.gap < 0);
  if (!good.length) return [minutes === null ? '나가는 돈이 같아요.' : '나가는 돈도 출퇴근 시간도 같아요.'];
  return [(cash === 0 ? '나가는 돈은 같고, ' : '') + join(good, named ? `${who}는 ` : ''), bad.length ? '대신 ' + join(bad) : minutes === 0 && '출퇴근 시간은 같아요.'].filter(Boolean);
}

// 위 문장에 잇는 환승 이야기. 그 집은 mine 번, 다른 집은 other 번. 횟수가 같거나 모르면(null) 말하지 않음. last 는 바로 앞 문장, same 은 두 집이 똑같아 앞에서 집을 말하지 않았을 때
// 얼마나 싫은지는 사람마다 달라서 돈으로 세지 않고 보여 주기만 함. '대신'은 한 번만 쓰고, 앞말과 좋고 나쁨이 같으면 '도'
function transferNote(who, mine, other, last, same) {
  if (mine === null || other === null || mine === other) return '';
  const name = same ? `${who}는 ` : '', bad = last.startsWith('대신');
  if (mine > other) return `${same ? '다만 ' : bad ? '' : '대신 '}${name}환승${bad ? '도' : '을'} ${mine - other}번 ${other ? '더 ' : ''}해야 해요.`;
  return `${name}환승${same ? '이' : bad || last.startsWith('출퇴근 시간') ? '은' : '도'} ${mine ? `${mine}번뿐이에요` : '없어요'}.`;
}

// 환승의 부담은 사람과 역마다 달라서 금액에 넣지 않고, 환승 1번을 몇 분으로 치면 결과가 바뀌는지만 구함. 걷는 시간은 카카오가 이미 통근 시간에 넣어 줌
// homes = { A, B }: { x: calcListing 에 넣은 값, ways: 그 집에서 갈 수 있는 길 [{ minutes, transfers, fare }] }. 맨 앞이 화면에 보이는 길. 환승을 모르거나 자가용이면 ways 는 null
// 답 { home: 나아지는 집, minutes: 환승 1번의 분, way: 그 집이 화면에 보이는 길이 아닌 다른 길로 이기면 그 길 }. 바뀌지 않으면 null
const TRANSFER_ASK = 10, TRANSFER_MOST = 20;                 // 이 분 안에서 바뀔 때만 말함 · 연구에서 가장 큰 값(분). 여기까지는 다시 뒤집히지 않아야 함
function transferFlip(homes, ctx, winner) {
  if (!winner || !homes.A.ways || !homes.B.ways || !(ctx.days * ctx.hourly * ctx.timeValue > 0)) return null;
  const loser = winner === 'A' ? 'B' : 'A';
  const best = (k, p) => homes[k].ways.map(way => ({ way, total: calcListing({ ...homes[k].x, commuteMin: way.minutes + p * way.transfers, fare: way.fare }, ctx).total }))
    .reduce((a, b) => (b.total < a.total ? b : a));           // 환승이 부담될수록 덜 갈아타는 길을 고름
  let minutes = null;
  for (let p = TRANSFER_MOST; p >= 1 && best(loser, p + .5).total < best(winner, p + .5).total; p--) minutes = p;
  if (minutes === null || minutes > TRANSFER_ASK) return null;
  const { way } = best(loser, minutes + .5);
  return { home: loser, minutes, way: way === homes[loser].ways[0] ? null : way };
}
function flipText({ home, minutes, way }) {
  const how = way ? `, ${way.transfers ? `환승 ${way.transfers}번에` : '환승 없이'} ${way.minutes}분 걸리는` : '';
  return `환승 한 번이 ${minutes}분보다 부담되면${how} ${home}가 유리해요.`;
}

// 결과 문구 { say: 큰 글씨 한 줄, sub: 그 아래 문장들 }. cmp 는 compareListings 의 답, ready 는 두 집 모두 보증금이나 월세가 있는지, transfers 는 두 집의 환승 횟수, flip 은 transferFlip 의 답, home 은 tradeText 에 넘김
function resultText(cmp, ready, { A = null, B = null } = {}, flip = null, home = false) {
  if (!ready) return { say: '보증금과 월세를 넣어 주세요', sub: [] };
  if (cmp.noCommute || cmp.noFare) return { say: cmp.noCommute ? `${cmp.noCommute} 통근 시간을 넣어 주세요` : `${cmp.noFare} 교통비를 넣어 주세요`, sub: ['한쪽만 있으면 비교할 수 없어요.'] };
  const { winner, cash, own, minutes } = cmp;
  const who = winner || ((cash || minutes || own) >= 0 ? 'A' : 'B'), of = n => (n === null || who === 'A' ? n : 0 - n);       // 비슷하면 나가는 돈이 적은 집을, 그것도 같으면 가까운 집을 말함
  const lines = tradeText(who, of(cash), of(own), of(minutes), !winner || !!flip, home), same = !(cash || own || minutes);
  const transfers = minutes === null ? '' : transferNote(who, ...(who === 'A' ? [A, B] : [B, A]), lines[lines.length - 1], same);
  return {
    say: flip ? '환승에 따라 달라요' : winner ? `${winner}가 월 ${fmt(cmp.diff)}만원 유리해요` : '두 집이 비슷해요',
    sub: [...lines, transfers, flip && flipText(flip)].filter(Boolean),
  };
}

// 한 집만 볼 때의 결과 문구. 큰 글씨는 통장에서 나가는 돈(cash)만. 이자와 시간까지 더한 합계(total)는 추정이 들어 있으므로 아래 줄에. 금액은 표에 적힌 값(만원)
// hidden = { interest, time }: 보증금 이자와 통근 시간이 합계에 들어 있는지
function soloText(who, cash, total, hidden) {
  const added = [hidden.interest && '보증금 이자', hidden.time && '출퇴근 시간'].filter(Boolean);
  return { say: `${who}는 월 ${fmt(cash)}만원 나가요`, sub: added.length ? [`${added.join('와 ')}까지 더하면 ${fmt(total)}만원이에요.`] : [] };
}
// 결과 금액에 들어간 시간의 값: 사람마다 다른 추정이라 얼마로 계산했는지 늘 같이 보여 줌. 시간을 돈으로 안 셌으면 ''
function basisText(ctx) {
  const won = Math.round(ctx.hourly * 10000 * ctx.timeValue / 100);
  return ctx.days > 0 && won > 0 ? `출퇴근 1시간을 ${fmt(won)}원으로 계산했어요.` : '';
}

// 결과 옆의 빈칸 안내 한 줄. A, B 는 입력칸 그대로 { deposit, rent, mgmt, util, noFare }. 한 집만 빈 것은 그 집이 싸 보이므로 어느 집인지 말함
function blankNote(A, B) {
  if (A.noFare && B.noFare) return '교통비가 빠져 있어요.';                            // 먼 집일수록 더 들므로 먼저 말함. 한 집만 비었으면 큰 글씨가 말함
  const lacks = (x, y) => ['mgmt', 'util'].filter(key => x[key] === '' && y[key] !== '').map(key => (key === 'mgmt' ? '관리비' : '공과금'));
  for (const [k, names] of [['A', lacks(A, B)], ['B', lacks(B, A)]]) {
    if (names.length) return `${k} ${names.join('와 ')}${names[names.length - 1] === '관리비' ? '가' : '이'} 빠져 있어요.`;
  }
  return [A, B].some(x => ['deposit', 'rent', 'mgmt', 'util'].some(key => x[key] === '')) ? '빈칸은 0원으로 계산했어요.' : '';
}

// 항목을 소수 한 자리로 나눠 적기: 앞에서부터 더해 가며 반올림해서, 적힌 값을 더하면 늘 반올림한 합계와 같음
function splitRounded(parts) {
  let sum = 0, shown = 0;
  return parts.map(x => {
    sum += x;
    const part = tenth(tenth(sum) - shown);
    shown = tenth(sum);
    return part;
  });
}

/* ── 거래 목록 거르기 (신규/갱신 버튼, 면적 목록) ──
   거래 d 는 서버 /deals 의 한 줄 (최신순). d.contract_type 은 '신규' / '갱신' / '' (모름) */
const KINDS = ['신규', '갱신'];
const areaKey = d => d.band || Math.round(d.exclusive_area);     // 84.8 → 85 처럼 1㎡ 단위로 묶음. band 는 아래 townDeals 가 붙인 10㎡ 단위
const otherKind = kind => (kind === '신규' ? '갱신' : '신규');

// 계약 구분이 있는 거래가 하나라도 있는지 (다시 수집하기 전 DB 는 전부 빈칸 → false → 버튼 숨김)
function hasContractInfo(deals) {
  return deals.some(d => KINDS.includes(d.contract_type));
}

// 그 면적·그 종류의 거래 (순서 그대로). kind 가 null 이면 그 면적 전부
function dealsFor(deals, area, kind) {
  return deals.filter(d => areaKey(d) === area && (kind === null || d.contract_type === kind));
}

// 면적마다 신규·갱신·전체 건수 { 85: { 신규: 8, 갱신: 4, 전체: 12 } }
function areaCounts(deals) {
  const count = {};
  deals.forEach(d => {
    const c = count[areaKey(d)] = count[areaKey(d)] || { 신규: 0, 갱신: 0, 전체: 0 };
    if (KINDS.includes(d.contract_type)) c[d.contract_type] += 1;
    c.전체 += 1;
  });
  return count;
}

// 면적 선택칸에 보일 면적 (작은 것부터). 계약 구분이 있는 건물이면 빈칸 거래뿐인 면적은 뺌 (빈 표가 안 생기게)
function areaList(deals) {
  const info = hasContractInfo(deals);
  const count = areaCounts(deals);
  return Object.keys(count).map(Number).filter(a => !info || count[a].신규 + count[a].갱신 > 0).sort((x, y) => x - y);
}

// 면적 목록에 보이는 면적의 거래만. 목록에 없는 면적은 고를 수 없으므로 유형·시작 거래를 정할 때도 빼야 함
function listedDeals(deals) {
  const areas = areaList(deals);
  return deals.filter(d => areas.includes(areaKey(d)));
}

// 건물을 골랐을 때 시작할 종류와 면적: 신규가 있으면 최신 신규, 없으면 최신 갱신. 계약 구분이 없으면 종류 null + 최신 거래 면적
function startPick(deals) {
  const first = deals.find(d => d.contract_type === '신규') || deals.find(d => d.contract_type === '갱신');
  if (first) return { kind: first.contract_type, area: areaKey(first) };
  return { kind: null, area: deals.length ? areaKey(deals[0]) : null };
}

/* ── 다가구 ── 국토부의 단독·다가구 자료에는 건물 이름과 번지가 없어, 내 집이 아니라 같은 동의 거래만 앎 */
const TOWN_TYPE = '단독다가구';                                  // 서버가 부르는 이름. 이 종류는 동 하나가 건물 하나처럼 들어 있음 (번지와 이름은 빈칸)
// 방 크기가 제각각이라 10㎡씩 묶음: 23.1 → 20(㎡대). 10 보다 작으면 10, 100 이 넘으면 모두 100
const townDeals = deals => deals.map(d => ({ ...d, band: Math.max(10, Math.min(100, Math.floor(d.exclusive_area / 10) * 10)) }));
const areaLabel = (area, town) => (!town ? `${area}㎡` : area >= 100 ? '100㎡ 이상' : `${area}㎡대`);

// 같은 동의 거래를 열었을 때 시작할 종류와 면적: 신규가 있으면 신규(없으면 갱신) 가운데 거래가 가장 많은 크기
function townStart(deals) {
  const { kind } = startPick(deals), count = areaCounts(deals), n = a => count[a][kind || '전체'];
  return { kind, area: areaList(deals).reduce((a, b) => (n(b) > n(a) ? b : a)) };
}

// 면적·유형을 바꿨을 때 종류: 그 면적에 지금 종류가 있으면 그대로, 없으면 다른 종류 (빈 표가 안 생기게). 둘 다 없으면 null
function kindForArea(deals, area, kind) {
  const order = kind === '갱신' ? ['갱신', '신규'] : ['신규', '갱신'];
  return order.find(k => dealsFor(deals, area, k).length > 0) || null;
}

/* ── 전세/월세 버튼 ── 거래 d 의 d.deal_type 은 '전세' / '월세' (서버가 월세 0이면 전세) */
const otherType = type => (type === '전세' ? '월세' : '전세');

// 건물을 골랐을 때 시작할 유형: want(다른 매물의 유형)가 이 건물에 있으면 그것, 아니면 최신 신규(없으면 갱신) 거래의 유형
function startType(deals, want) {
  if (deals.some(d => d.deal_type === want)) return want;
  const first = deals.find(d => d.contract_type === '신규') || deals.find(d => d.contract_type === '갱신') || deals[0];
  return first.deal_type;
}

/* ── 건물 이름과 계약 시기 표시 ── */
// 화면에 보일 건물 이름. 국토부 이름이 지번뿐이거나 '.' 이면 '화곡동 70-2' 처럼 동 + 지번 (빌라의 약 18%)
function buildingLabel(b) {
  const onlyJibun = /^[\s().\-\d]*$|^\(?산\s*\d+(-\d+)?\)?$/.test(b.building_name);
  return onlyJibun ? `${b.dong} ${b.jibun}`.trim() : b.building_name;
}

/* ── 집 주소로 위치 찾기 ── */
// 검색어에 숫자(번지·건물번호)가 있는지. 있을 때만 '이 주소로 찾기' 줄을 보여 줌
function hasNumber(q) {
  return /\d/.test(q);
}

// 거래 d 로 채운 뒤 고치지 않은 칸의 이름 (집을 바꾸거나 지우면 이 칸만 비움: 앞 건물의 값이 새 집 값으로 남지 않게)
// now 는 지금 입력칸의 글자 { deposit, rent }. d 가 null 이면(거래로 채운 적 없음) 빈 목록
function dealLeftovers(d, now) {
  if (!d) return [];
  const filled = { deposit: d.deposit, rent: d.monthly_rent };
  return Object.keys(filled).filter(k => now[k] !== '' && Number(now[k]) === filled[k]);
}

/* ── 지도 우클릭으로 고르기 ── */
// 시·도 이름을 지역 목록처럼 짧게 (서버의 short_sido 와 같은 규칙): '전북특별자치도 전주시 …' → '전북 전주시 …'. 이미 짧으면 그대로
function shortSido(address) {
  return address.replace(/^(\S+?)(특별자치도|특별자치시|통합특별시)(?=\s|$)/, '$1');
}

// 카카오 지번 주소 → 번지 { region, dong, jibun } (실거래 자료와 같은 모양, 산 번지는 '산172-4'). 번지를 모르면 null
// region 은 주소 글자에서 동 이름의 앞부분. 카카오의 지역 칸을 이어 붙이면 세종이 '세종특별자치시 세종시'가 되어 자료와 달라짐
function lotOf(address) {
  if (!address.main_address_no) return null;
  const full = shortSido(address.address_name), dong = address.region_3depth_name;
  const sub = address.sub_address_no ? '-' + address.sub_address_no : '';
  return {
    region: full.slice(0, full.indexOf(` ${dong} `)), dong,
    jibun: (address.mountain_yn === 'Y' ? '산' : '') + address.main_address_no + sub,
  };
}

// 건물 b 가 그 번지에 있는지 (서버 검색은 '70-2'에 '70-24'도 주므로 똑같은 것만 남길 때 씀)
function sameLot(b, lot) {
  return b.region === lot.region && b.dong === lot.dong && b.jibun === lot.jibun;
}

// 지도에서 누른 자리 → 직장·매물로 고를 수 있는 장소 { name, address, latitude, longitude, lot }
// address 는 그 자리의 카카오 지번 주소. name 은 짧은 주소: '서울 종로구 홍파동 199' → '홍파동 199'
function placeFromAddress(address, latitude, longitude) {
  const full = shortSido(address.address_name);
  return { name: full.match(/\S+( 산)? \S+$/)[0], address: full, latitude, longitude, lot: lotOf(address) };
}

/* ── 지역 세 칸 (시·도 → 시·군·구 → 구). regions 는 서버 /regions 의 [{ code, sido, name }], name 은 '강남구'·'성남시 분당구', 세종은 '' ── */
// 칸에 넣을 이름들: 시·도(표 순서) / sido 를 주면 그 시·군·구(가나다순) / city 까지 주면 그 구(없는 곳이면 빈 목록)
function regionNames(regions, sido, city) {
  if (!sido) return [...new Set(regions.map(r => r.sido))];
  const parts = regions.filter(r => r.sido === sido && r.name).map(r => r.name.split(' '));
  const names = city ? parts.filter(x => x[0] === city && x[1]).map(x => x[1]) : parts.map(x => x[0]);
  return [...new Set(names)].sort((x, y) => x.localeCompare(y, 'ko'));
}

// 고른 지역 → 서버에 보낼 번호. 여러 곳이면 공통 앞자리 (경기 전체 '41', 성남시 전체 '4113'), 안 골랐으면 ''
function regionCode(regions, sido, city, gu) {
  if (!sido) return '';
  const picked = [sido, city, gu].filter(Boolean).join(' ') + ' ';
  const codes = regions.filter(r => `${r.sido} ${r.name} `.startsWith(picked)).map(r => r.code);
  let n = codes[0].length;
  while (!codes.every(c => c.startsWith(codes[0].slice(0, n)))) n--;
  return codes[0].slice(0, n);
}

// 지역을 골랐을 때 지도의 확대 단계 (클수록 멀리). 시·군·구까지 고르면 8, 시·도만 고르면 통째로 보이는 단계: 특별시·광역시 10, 나머지는 WIDE_LEVELS
const WIDE_LEVELS = { 경기: 12, 강원: 12, 충북: 12, 충남: 12, 전북: 12, 전남광주: 12, 경북: 12, 경남: 12, 제주: 11, 세종: 8 };
function regionLevel(sido, city) {
  return city ? 8 : WIDE_LEVELS[sido] || 10;
}

// 직장 후보를 가까운 곳부터 보여 줄 기준: 고른 매물 → 고른 지역 → 지도 한가운데. /geocode 본문에 같이 보냄
// homes = 매물 A·B { latitude, longitude, … } (안 골랐거나 위치를 못 찾았으면 좌표 없음), codes = A·B 의 지역 번호, center = 지도 한가운데
function workplaceNear(homes, codes, center) {
  const near = c => ({ near: { latitude: c.latitude, longitude: c.longitude } });
  const home = homes.find(h => h && h.latitude != null);
  if (home) return near(home);
  const code = codes.find(Boolean);
  if (code) return { region_code: code };
  const inKorea = center && center.latitude >= 33 && center.latitude <= 39 && center.longitude >= 124 && center.longitude <= 132;
  return inKorea ? near(center) : {};                   // 우리나라 밖이면 서버가 거절하므로(422) 기준 없이 찾음
}

// Node(테스트)에서 불렀을 때만 함수를 내보냄. 브라우저에서는 위 함수들이 그냥 전역으로 쓰임
if (typeof module !== 'undefined') {
  module.exports = { COMMUTE_MODES, FAR_KM, TIME_VALUES, DEFAULT_TIME_VALUE, DEFAULT_WAGE, DEFAULT_SAVING_RATE, SAVING_RATE_NOTE, INTEREST_TAX, fmt, numberOf, hourlyWage, commuteDays, homeDays, distanceKm, estimateCommute, calcListing, myStandard, standardText, listingReady, compareListings, resultText, soloText, basisText, blankNote, transferFlip, transferText, splitRounded, toPyeong, fareText, routeNote, fillInText, walkGaps, monthlyFare,
    TOWN_TYPE, townDeals, townStart, areaLabel, areaKey, otherKind, hasContractInfo, dealsFor, areaCounts, areaList, listedDeals, startPick, kindForArea, otherType, startType, buildingLabel, hasNumber, dealLeftovers,
    shortSido, lotOf, sameLot, placeFromAddress, regionNames, regionCode, regionLevel, workplaceNear };
}
