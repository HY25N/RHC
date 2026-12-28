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

// 직선거리가 이보다 멀면(km) 먼 통근: 경로를 못 받아도 추정하지 않고, 대중교통이면 KTX_NOTE 를 보여 줌
const FAR_KM = 40;
const KTX_NOTE = 'KTX와 고속·시외버스는 빠졌을 수 있어요. 타신다면 통근 시간과 교통비를 고쳐 주세요.';   // 카카오 대중교통 경로에 없는 것

// 통근 시간 가치: 통근 1시간을 내 시급의 몇 %로 볼지 (기본 50% = 미국 교통부 출퇴근 기준)
const TIME_VALUES = [
  { value: 0,   label: '시간 제외(0%)' },
  { value: 30,  label: '30%' },
  { value: 50,  label: '보통 출퇴근(50%)' },
  { value: 70,  label: '70%' },
  { value: 100, label: '근무 시간 비례(100%)' },
];
const DEFAULT_TIME_VALUE = 50;

// 예금리 기본값(연 %): 보증금에 묶인 내 돈을 예금에 넣었다면 받았을 이자. 기준금리가 바뀌면 두 줄 같이 고치기
const DEFAULT_SAVING_RATE = 3.5;
const SAVING_RATE_NOTE = '기준금리 3.25% + 0.25%p';

// 숫자를 '1,234.5' 처럼 (소수 최대 1자리)
const fmt = n => n.toLocaleString('ko-KR', { maximumFractionDigits: 1 });

// 입력칸 글자를 숫자로. 빈칸·글자·음수는 0
const numberOf = text => Math.max(0, parseFloat(text) || 0);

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

// 내 조건을 접었을 때 보여 줄 한 줄. workplace 는 고른 직장 이름 (없으면 null)
function conditionText(c) {
  const pay = c.mode === 'wage' ? `시급 ${fmt(c.wage)}원` : `월급 ${fmt(c.income)}만원`;
  return `${pay} · 하루 ${c.hours}시간 · 월 ${c.days}일 · 예금리 ${c.savingRate}% · 직장 ${c.workplace || '없음'}`;
}

// 경로 고르기 칸의 글자 두 가지. 전체: '33분 · 1,550원' (요금이 없으면 요금은 뺌), 탈것마다: '버스 33(5분) · 1호선(15분) · 도보(13분)'
function routeTotal(r) {
  return [`${r.minutes}분`, fareText(r)].filter(Boolean).join(' · ');
}
function routeLegs(r) {
  const legs = r.walk_minutes ? [...r.rides, { name: '도보', minutes: r.walk_minutes }] : r.rides;
  return legs.map(leg => `${leg.name}(${leg.minutes}분)`);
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

// 아직 안 넣은 값 안내: 빠진 채로 계산돼 실제보다 싸게 보이는 것을 알려 줌. 다 넣었으면 ''
// noCommute 는 두 매물 모두 통근 시간이 빈칸인지, blank 는 빈칸인 매물 { 관리비: ['A', 'B'], 공과금: [], 교통비: ['B'] }
function missingText(noCommute, blank) {
  const costs = Object.keys(blank).filter(name => blank[name].length).map(name => `${name}(${blank[name].join('·')})`);
  return [
    noCommute ? '아직 출퇴근 시간이 빠져 있어요. 직장 주소나 편도 통근 시간을 넣으면 더해서 비교해요.' : '',
    costs.length ? `빈칸은 0원으로 계산했어요: ${costs.join(' · ')}` : '',
  ].filter(Boolean).join(' ');
}

// 월 교통비(만원): 편도 요금(원) × 왕복 2 × 월 근무일, 소수 한 자리 반올림 (1,550원 × 2 × 22일 = 6.8). 요금이 없으면 null
function monthlyFare(fareWon, days) {
  if (fareWon == null) return null;
  return Math.round(fareWon * 2 * days / 1000) / 10;   // 원 → 만원(÷10,000)을 소수 한 자리로: ÷1,000 반올림 후 ÷10
}

// ㎡ → 평 (1평 = 400/121 ㎡ ≈ 3.3058㎡)
const toPyeong = sqm => sqm * 121 / 400;

// 매물 하나의 RHC 계산
// x   = { name, deposit, loanAmount, loanRate, rent, mgmt, util, commuteMin, fare, area }  (금액 만원, 금리 연 %, 통근 편도 분, 전용 면적 ㎡ — 없으면 0)
//       noCommute = 통근 시간이 빈칸인지 (아직 모름. 0을 넣은 것과 구별)
// ctx = { days, hourly, timeValue, savingRate }  (월 근무일, 시급 만원/시간, 시간 가치 %, 예금리 연 %)
// RHC = ① 고정 주거비 + ② 보증금 비용 + ③ 통근 비용
//     = 실제 지출비(①, 대출 이자, 교통비) + 암묵적 비용(예치 이자 손실, 시간)
function calcListing(x, ctx) {
  const fixed = x.rent + x.mgmt + x.util;                                    // ① 월세 + 관리비 + 공과금
  const loan = Math.max(0, Math.min(x.loanAmount, x.deposit));               // 대출금은 보증금을 넘지 않게
  const loanInterest = loan * x.loanRate / 100 / 12;                          // ② 대출 이자
  const depositLoss = Math.max(0, x.deposit - loan) * ctx.savingRate / 100 / 12;   // ② 예치 이자 손실
  const commuteHours = x.commuteMin * 2 / 60 * ctx.days;                      // 월 통근 시간(왕복)
  const timeCost = commuteHours * ctx.hourly * ctx.timeValue / 100;          // ③ 시간 비용
  const cash = fixed + loanInterest + x.fare;                                 // 실제 지출비
  const hidden = depositLoss + timeCost;                                      // 암묵적 비용
  const total = cash + hidden;                                                // RHC
  const area = x.area > 0 ? x.area : null;                                    // 면적이 없으면 평·평당 표시 안 함
  return {
    name: x.name, fixed, loanInterest, depositLoss, fare: x.fare, commuteHours, timeCost, noCommute: !!x.noCommute,
    cash, hidden, total,
    nonTime: cash + depositLoss,                                              // 시간을 뺀 비용 (손익분기 계산용)
    area,
    pyeong: area && toPyeong(area),
    perPyeong: area && total / toPyeong(area),                                // 평당 월 비용
  };
}

// 계산할 매물인지: 보증금이나 월세가 있어야 함 (빈 매물은 결과 카드·판정 대신 안내를 보임)
function listingReady(l) {
  return l.deposit > 0 || l.rent > 0;
}

// 두 매물 비교: 어느 쪽이 덜 드는지 + 손익분기
// A, B 는 calcListing 결과. 차이가 0.05만원 미만이면 winner 는 null (거의 같음)
// 손익분기: 통근이 짧은 쪽(fast)이 시간 말고 더 내는 돈(extra) ÷ 아끼는 시간 = 시간 1시간의 값(원)
function compareListings(A, B) {
  const noCommute = A.noCommute === B.noCommute ? null : (A.noCommute ? 'A' : 'B');   // 한쪽만 통근 시간을 모름 → 0분으로 계산된 쪽이 엉뚱하게 이기므로 판정하지 않음 (둘 다 모르면 같은 조건)
  const diff = Math.abs(A.total - B.total);
  const winner = noCommute || diff < 0.05 ? null : (A.total <= B.total ? 'A' : 'B');
  const dh = A.commuteHours - B.commuteHours;
  let breakeven = null;
  if (!noCommute && Math.abs(dh) >= 0.05) {                  // 통근 시간이 거의 같으면 손익분기 없음
    const fast = dh < 0 ? 'A' : 'B';
    const [F, S] = fast === 'A' ? [A, B] : [B, A];
    const extra = F.nonTime - S.nonTime, hoursSaved = Math.abs(dh);
    breakeven = { fast, extra, hoursSaved, wonPerHour: extra > 0 ? Math.round(extra / hoursSaved * 10000) : null };
  }
  // 면적 차이: 둘 다 면적이 있고 큰 쪽이 작은 쪽보다 20% 넘게 크면 경고
  let areaGap = null;
  if (A.area && B.area) {
    const gap = Math.max(A.area, B.area) / Math.min(A.area, B.area) - 1;
    if (gap > 0.2) areaGap = gap;
  }
  return { winner, diff, yearly: diff * 12, breakeven, areaGap, noCommute };
}

// 판정 문구 (비용만 말함. '유리'는 손익분기에서만) + 면적 경고
function verdictText(A, B, cmp) {
  let verdict = '두 매물의 한 달 비용이 거의 같습니다.';
  if (cmp.noCommute) verdict = `매물 ${cmp.noCommute}의 통근 시간이 있어야 비교할 수 있어요.`;
  if (cmp.winner) {
    const name = (cmp.winner === 'A' ? A : B).name, plain = `매물 ${cmp.winner}`;
    const label = name === plain ? plain : `${plain}(${name})`;   // 이름이 기본값이면 괄호 생략
    verdict = `${label}가 한 달에 ${fmt(cmp.diff)}만원 덜 듭니다. (1년 ${fmt(cmp.yearly)}만원)`;
  }
  const be = cmp.breakeven;
  let breakeven = '';
  if (be && be.wonPerHour === null) {
    breakeven = `매물 ${be.fast}는 돈도 덜 들고 통근도 월 ${fmt(be.hoursSaved)}시간 짧습니다.`;
  } else if (be) {
    breakeven = `손익분기: 내 시간이 시간당 ${be.wonPerHour.toLocaleString('ko-KR')}원보다 비싸면 매물 ${be.fast}가 유리 (월 ${fmt(be.extra)}만원 더 들고 통근 ${fmt(be.hoursSaved)}시간 짧음)`;
  }
  const areaWarning = cmp.areaGap === null ? '' :
    `면적 차이 ${Math.round(cmp.areaGap * 100)}% (A ${fmt(A.pyeong)}평 · B ${fmt(B.pyeong)}평) · 평당 비용도 보세요`;
  return { verdict, breakeven, areaWarning };
}

// 새 화면의 결과 문구 { say: 큰 글씨 한 줄, sub: 그 아래 문장들 }. cmp 는 compareListings 의 답, ready 는 두 집 모두 보증금이나 월세가 있는지
function resultText(cmp, ready) {
  if (!ready) return { say: '보증금과 월세를 넣어 주세요', sub: [] };
  if (cmp.noCommute) return { say: `${cmp.noCommute} 통근 시간을 넣어 주세요`, sub: ['한쪽만 있으면 비교할 수 없어요.'] };
  if (!cmp.winner) return { say: '두 집이 비슷해요', sub: ['한 달 비용이 거의 같아요.'] };
  const w = cmp.winner, be = cmp.breakeven, year = `1년 ${fmt(Math.round(cmp.yearly))}만원`, value = be && be.wonPerHour && `1시간이 ${fmt(be.wonPerHour)}원보다 귀`;
  const sub = be && be.fast === w ? [`${year}, 통근 월 ${fmt(Math.round(be.hoursSaved))}시간을 아껴요.`, value && `${value}할 때예요.`]
    : [`${year}을 아껴요.`, value && `${value}하면 ${be.fast}가 나아요.`];
  return { say: `${w}가 월 ${fmt(cmp.diff)}만원 싸요`, sub: sub.filter(Boolean) };
}

// 항목을 소수 한 자리로 나눠 적기: 앞에서부터 더해 가며 반올림해서, 적힌 값을 더하면 늘 반올림한 합계와 같음
function splitRounded(parts) {
  const tenth = n => Math.round(n * 10) / 10;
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
const areaKey = d => Math.round(d.exclusive_area);     // 84.8 → 85 처럼 1㎡ 단위로 묶음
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

// 다른 매물(name)을 따라 유형이 달라졌거나 따라갈 수 없을 때의 안내. 그 밖에는 ''
function typeNote(deals, want, name) {
  if (!want) return '';
  const type = startType(deals, want);
  if (type !== want) return `${want}가 없어 ${type}`;
  return startType(deals, null) === want ? '' : `${name}와 같은 ${want}`;
}

/* ── 건물 이름과 계약 시기 표시 ── */
// 화면에 보일 건물 이름. 국토부 이름이 지번뿐이거나 '.' 이면 '화곡동 70-2' 처럼 동 + 지번 (빌라의 약 18%)
function buildingLabel(b) {
  const onlyJibun = /^[\s().\-\d]*$|^\(?산\s*\d+(-\d+)?\)?$/.test(b.building_name);
  return onlyJibun ? `${b.dong} ${b.jibun}`.trim() : b.building_name;
}

// 고른 거래 한 줄: '2026.12.23 · 80,000 / 200 · 1층' (보증금 / 월세, 만원), 전세면 '전세 80,000'
function dealText(d) {
  const money = d.monthly_rent ? `${fmt(d.deposit)} / ${fmt(d.monthly_rent)}` : `전세 ${fmt(d.deposit)}`;
  return `${d.deal_year}.${d.deal_month}.${d.deal_day} · ${money} · ${d.floor}층`;
}

// 계약한 달이 오늘부터 몇 개월 전인지 (날짜는 안 보고 달만 셈)
function monthsAgoText(year, month, today = new Date()) {
  const months = (today.getFullYear() - year) * 12 + today.getMonth() + 1 - month;
  return months > 0 ? `${months}개월 전` : '이번 달';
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
  module.exports = { COMMUTE_MODES, FAR_KM, KTX_NOTE, TIME_VALUES, DEFAULT_TIME_VALUE, DEFAULT_SAVING_RATE, SAVING_RATE_NOTE, fmt, numberOf, hourlyWage, distanceKm, estimateCommute, calcListing, listingReady, compareListings, verdictText, resultText, splitRounded, toPyeong, conditionText, fareText, routeTotal, routeLegs, routeNote, fillInText, walkGaps, missingText, monthlyFare,
    areaKey, otherKind, hasContractInfo, dealsFor, areaCounts, areaList, listedDeals, startPick, kindForArea, otherType, startType, typeNote, buildingLabel, dealText, monthsAgoText, hasNumber, dealLeftovers,
    shortSido, lotOf, sameLot, placeFromAddress, regionNames, regionCode, regionLevel, workplaceNear };
}
