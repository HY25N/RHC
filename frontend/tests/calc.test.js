// rhc_calc.js 계산 테스트 (Node 기본 테스트, 설치할 패키지 없음)
// 실행: 저장소 맨 위에서  node --test "frontend/tests/*.test.js"
// 정답 값은 결과보고서의 '용산' 예시 (월 소득 330만원, 하루 8시간, 22일 → 시급 18,750원)

const test = require('node:test');
const assert = require('node:assert/strict');
const calc = require('../rhc_calc.js');

const near = (actual, expected, tol = 0.01) =>
  assert.ok(Math.abs(actual - expected) <= tol, `${actual} 이(가) ${expected} 와 다름`);

// 보고서 예시 매물 (단위: 만원, 분)
const A = { name: '리마크빌마포', deposit: 12500, loanAmount: 8750, loanRate: 3.5, rent: 43, mgmt: 12, util: 15, commuteMin: 27, fare: 10 };
const B = { name: '잠실엘타워', deposit: 3522, loanAmount: 0, loanRate: 3.5, rent: 11, mgmt: 11, util: 15, commuteMin: 45, fare: 10 };

test('hourly wage from monthly income', () => {
  near(calc.hourlyWage({ mode: 'income', income: 330, hours: 8, days: 22 }), 1.875, 1e-9);
});

test('hourly wage from wage in won', () => {
  near(calc.hourlyWage({ mode: 'wage', wage: 12000, hours: 8, days: 22 }), 1.2, 1e-9);
});

test('hourly wage is 0 when hours or days are 0', () => {
  assert.equal(calc.hourlyWage({ mode: 'income', income: 330, hours: 0, days: 22 }), 0);
  assert.equal(calc.hourlyWage({ mode: 'income', income: 330, hours: 8, days: 0 }), 0);
});

test('commute estimate keeps report values', () => {
  assert.equal(calc.estimateCommute(4.3, 'transit'), 27);
  assert.equal(calc.estimateCommute(8.7, 'transit'), 45);
  assert.equal(calc.estimateCommute(2, 'walk'), 30);
  assert.equal(calc.estimateCommute(40, 'transit'), 170);
  for (const mode of ['transit', 'car', 'walk']) assert.equal(calc.estimateCommute(40.1, mode), null);   // 먼 통근은 추정하지 않음
});

test('distance between two points', () => {
  near(calc.distanceKm(37.5666, 126.9784, 37.5666, 126.9784), 0, 1e-9);
  near(calc.distanceKm(37.0, 127.0, 38.0, 127.0), 111.19, 0.01);   // 위도 1도 ≈ 111.19km
});

// 새 식(v1.1.0): RHC = 고정 주거비 + 보증금 비용(대출 이자 + 예치 이자 손실) + 통근 비용(교통비 + 시간 가치)
const ctx50 = { days: 22, hourly: 330 / 176, timeValue: 50, savingRate: 3.5 };

test('new formula yongsan', () => {
  const a = calc.calcListing(A, ctx50), b = calc.calcListing(B, ctx50);
  near(a.fixed, 70, 1e-9);
  near(a.loanInterest, 25.521, 0.001);
  near(a.depositLoss, 10.9375, 1e-9);
  near(a.timeCost, 18.5625, 1e-9);
  near(a.cash, 105.521, 0.001);
  near(a.hidden, 29.5, 1e-9);
  near(a.total, 135.021, 0.001);
  near(a.nonTime, 116.458, 0.001);
  near(b.cash, 47, 1e-9);
  near(b.depositLoss, 10.2725, 1e-9);
  near(b.hidden, 41.21, 1e-9);
  near(b.total, 88.21, 0.001);
  near(b.commuteHours, 33, 1e-9);
  assert.equal(a.name, '리마크빌마포');
});

test('time value 0 and 100', () => {
  const at = tv => [A, B].map(x => calc.calcListing(x, { ...ctx50, timeValue: tv }).total);
  const [a0, b0] = at(0), [a100, b100] = at(100);
  near(a0, 116.458, 0.001); near(b0, 57.273, 0.001);
  near(a100, 153.583, 0.001); near(b100, 119.148, 0.001);
});

test('loan larger than deposit', () => {
  const r = calc.calcListing({ ...A, deposit: 1000, loanAmount: 2000 }, ctx50);
  assert.equal(r.depositLoss, 0);
  near(r.loanInterest, 1000 * 3.5 / 1200, 1e-9);
});

test('empty inputs give zeros', () => {
  const zero = { name: '', deposit: 0, loanAmount: 0, loanRate: 0, rent: 0, mgmt: 0, util: 0, commuteMin: 0, fare: 0 };
  const r = calc.calcListing(zero, ctx50);
  for (const k of ['fixed', 'loanInterest', 'depositLoss', 'fare', 'commuteHours', 'timeCost', 'cash', 'hidden', 'total', 'nonTime'])
    assert.equal(r[k], 0, k);
});

test('negative numbers do not make negative deposit costs', () => {
  const r = calc.calcListing({ ...A, deposit: -500, loanAmount: -100 }, ctx50);
  assert.equal(r.loanInterest, 0);
  assert.equal(r.depositLoss, 0);
});

test('zero days', () => {
  const hourly = calc.hourlyWage({ mode: 'income', income: 330, hours: 8, days: 0 });
  const r = calc.calcListing(A, { ...ctx50, days: 0, hourly });
  assert.equal(hourly, 0);
  assert.equal(r.commuteHours, 0);
  assert.equal(r.timeCost, 0);
});

test('time value steps and saving rate default', () => {
  assert.deepEqual(calc.TIME_VALUES.map(t => t.value), [0, 30, 50, 70, 100]);
  assert.equal(calc.TIME_VALUES.find(t => t.value === 50).label, '보통 출퇴근(50%)');
  assert.equal(calc.DEFAULT_TIME_VALUE, 50);
  assert.equal(calc.DEFAULT_SAVING_RATE, 3.5);
  assert.equal(calc.SAVING_RATE_NOTE, '기준금리 3.25% + 0.25%p');
});

// 두 매물 비교 · 판정 문구 · 손익분기
const yA = () => calc.calcListing(A, ctx50), yB = () => calc.calcListing(B, ctx50);

test('compare yongsan', () => {
  const c = calc.compareListings(yA(), yB());
  assert.equal(c.winner, 'B');
  near(c.diff, 46.811, 0.001);
  near(c.yearly, 561.73, 0.01);
  assert.equal(c.breakeven.fast, 'A');
  near(c.breakeven.extra, 59.186, 0.001);
  near(c.breakeven.hoursSaved, 13.2, 1e-9);
  assert.equal(c.breakeven.wonPerHour, 44838);
});

test('verdict text yongsan', () => {
  const a = yA(), b = yB();
  const t = calc.verdictText(a, b, calc.compareListings(a, b));
  assert.equal(t.verdict, '매물 B(잠실엘타워)가 한 달에 46.8만원 덜 듭니다. (1년 561.7만원)');
  assert.equal(t.breakeven, '손익분기: 내 시간이 시간당 44,838원보다 비싸면 매물 A가 유리 (월 59.2만원 더 들고 통근 13.2시간 짧음)');
});

test('fast side also cheaper', () => {
  const a = calc.calcListing({ ...B, commuteMin: 10, fare: 5 }, ctx50), b = yB();   // 같은 집인데 A 가 통근도 짧고 교통비도 적음
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, 'A');
  assert.equal(c.breakeven.wonPerHour, null);
  assert.equal(calc.verdictText(a, b, c).breakeven, '매물 A는 돈도 덜 들고 통근도 월 25.7시간 짧습니다.');
});

test('identical listings', () => {
  const a = yA(), b = yA();
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, null);
  assert.equal(c.breakeven, null);
  const t = calc.verdictText(a, b, c);
  assert.equal(t.verdict, '두 매물의 한 달 비용이 거의 같습니다.');
  assert.equal(t.breakeven, '');
});

test('no verdict when only one side lacks the commute time', () => {
  // 통근 시간이 빈칸인 매물은 0분으로 계산돼 엉뚱하게 이기거나 '통근이 짧다'고 나옴 → 어느 쪽이 덜 드는지 말하지 않음
  const blank = calc.calcListing({ ...A, commuteMin: 0, noCommute: true }, ctx50), full = yB();
  const c = calc.compareListings(blank, full);
  assert.equal(c.winner, null);
  assert.equal(c.breakeven, null);
  const t = calc.verdictText(blank, full, c);
  assert.equal(t.verdict, '매물 A의 통근 시간이 있어야 비교할 수 있어요.');
  assert.equal(t.breakeven, '');
  assert.equal(calc.verdictText(full, blank, calc.compareListings(full, blank)).verdict, '매물 B의 통근 시간이 있어야 비교할 수 있어요.');
});

test('verdict stays when both sides lack the commute time', () => {
  // 둘 다 모르면 같은 조건이라 집에 드는 돈끼리 비교할 수 있음 (직장을 아직 안 고른 때)
  const [a, b] = [A, B].map(x => calc.calcListing({ ...x, commuteMin: 0, noCommute: true }, ctx50));
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, 'B');
  assert.match(calc.verdictText(a, b, c).verdict, /^매물 B\(잠실엘타워\)가 한 달에/);
});

test('zero commute that was typed in is a real value', () => {
  const home = calc.calcListing({ ...A, commuteMin: 0, noCommute: false }, ctx50), b = yB();   // 재택: 0분을 직접 넣음
  assert.notEqual(calc.compareListings(home, b).winner, null);
  assert.notEqual(calc.compareListings(home, b).breakeven, null);
});

test('breakeven wage makes both sides cost the same', () => {
  // 무작위 두 집 5,000쌍 (늘 같은 순서): 손익분기 시급이면 두 집 비용이 같고, 그보다 비싸면 통근이 짧은 쪽(fast)이 덜 들어야 함
  let seed = 1;
  const rnd = max => { seed = seed * 48271 % 2147483647; return seed % (max + 1); };
  const home = () => ({ name: '집', deposit: rnd(50000), loanAmount: rnd(50000), loanRate: rnd(60) / 10, rent: rnd(300), mgmt: rnd(40), util: rnd(30), commuteMin: rnd(120), fare: rnd(30) });
  let checked = 0;
  for (let i = 0; i < 5000; i++) {
    const a = home(), b = home();
    const be = calc.compareListings(calc.calcListing(a, ctx50), calc.calcListing(b, ctx50)).breakeven;
    if (!be || be.wonPerHour === null) continue;           // 손익분기가 없는 쌍 (통근이 짧은 쪽이 돈도 덜 듦)
    const gap = wage => {                                  // 내 시간이 시간당 wage 원일 때 fast 가 더 내는 돈
      const ctx = { ...ctx50, timeValue: 100, hourly: calc.hourlyWage({ mode: 'wage', wage }) };
      const d = calc.calcListing(a, ctx).total - calc.calcListing(b, ctx).total;
      return be.fast === 'A' ? d : -d;
    };
    near(gap(be.wonPerHour), 0, be.hoursSaved * 0.5 / 10000 + 1e-6);   // 원 단위 반올림만큼만 다름
    assert.ok(gap(be.wonPerHour + 1000) < 0);
    checked++;
  }
  assert.ok(checked > 2000, `확인한 쌍 ${checked}`);
});

test('default names no parentheses', () => {
  const a = calc.calcListing({ ...A, name: '매물 A' }, ctx50), b = calc.calcListing({ ...B, name: '매물 B' }, ctx50);
  assert.match(calc.verdictText(a, b, calc.compareListings(a, b)).verdict, /^매물 B가 한 달에/);
});

test('zero days gives no breakeven', () => {
  const ctx = { ...ctx50, days: 0, hourly: 0 };
  const a = calc.calcListing(A, ctx), b = calc.calcListing(B, ctx);
  assert.equal(calc.compareListings(a, b).breakeven, null);
});

// 면적 · 평 환산 · 면적 경고 (1평 = 400/121 ㎡ ≈ 3.3058㎡)
const withArea = (x, area) => calc.calcListing({ ...x, area }, ctx50);

test('pyeong', () => {
  near(calc.toPyeong(25), 7.5625, 1e-9);
  near(calc.toPyeong(16), 4.84, 1e-9);
});

test('per pyeong yongsan', () => {
  const a = withArea(A, 25), b = withArea(B, 16);
  near(a.pyeong, 7.5625, 1e-9);
  near(a.perPyeong, 17.854, 0.001);
  near(b.perPyeong, 18.225, 0.001);
});

test('area warning yongsan', () => {
  const a = withArea(A, 25), b = withArea(B, 16);
  const c = calc.compareListings(a, b);
  near(c.areaGap, 0.5625, 1e-9);
  assert.equal(calc.verdictText(a, b, c).areaWarning,
    '면적 차이 56% (A 7.6평 · B 4.8평) · 평당 비용도 보세요');
});

test('area within 20%', () => {
  const a = withArea(A, 25), b = withArea(B, 22);
  const c = calc.compareListings(a, b);
  assert.equal(c.areaGap, null);
  assert.equal(calc.verdictText(a, b, c).areaWarning, '');
});

test('area zero or missing', () => {
  for (const area of [0, undefined, -3]) {
    const a = withArea(A, area);
    assert.equal(a.pyeong, null);
    assert.equal(a.perPyeong, null);
    const c = calc.compareListings(a, withArea(B, 16));
    assert.equal(c.areaGap, null);
    assert.equal(calc.verdictText(a, withArea(B, 16), c).areaWarning, '');
  }
});

test('fmt uses korean digits and one decimal', () => {
  assert.equal(calc.fmt(1234.56), '1,234.6');
  assert.equal(calc.fmt(5), '5');
});

// ---------- 대중교통 경로 글자 (v1.3.0) ----------

test('fareText value / range / none', () => {
  assert.equal(calc.fareText({ fare: 1550, fare_max: null }), '1,550원');
  assert.equal(calc.fareText({ fare: 1500, fare_max: 2500 }), '1,500~2,500원');
  assert.equal(calc.fareText({ fare: null, fare_max: null }), '');
});

test('routeTotal: whole minutes and fare', () => {
  assert.equal(calc.routeTotal({ minutes: 33, fare: 1550, fare_max: null }), '33분 · 1,550원');
  assert.equal(calc.routeTotal({ minutes: 54, fare: 1500, fare_max: 2500 }), '54분 · 1,500~2,500원');
  assert.equal(calc.routeTotal({ minutes: 5, fare: null, fare_max: null }), '5분');
});

test('routeLegs: minutes of each ride, then walking', () => {
  const rides = [{ name: '8호선', minutes: 12 }, { name: '수인분당선', minutes: 9 }, { name: '버스 33', minutes: 5 }];
  assert.deepEqual(calc.routeLegs({ rides, walk_minutes: 12 }), ['8호선(12분)', '수인분당선(9분)', '버스 33(5분)', '도보(12분)']);
  assert.deepEqual(calc.routeLegs({ rides: rides.slice(0, 1), walk_minutes: 0 }), ['8호선(12분)']);
  assert.deepEqual(calc.routeLegs({ rides: [], walk_minutes: 5 }), ['도보(5분)']);                    // 처음부터 끝까지 걷는 경로
});

test('conditionText: my conditions in one line', () => {
  const c = { mode: 'income', income: 330, wage: 12000, hours: 8, days: 22, savingRate: 3.5, workplace: '시청역 1호선' };
  assert.equal(calc.conditionText(c), '월급 330만원 · 하루 8시간 · 월 22일 · 예금리 3.5% · 직장 시청역 1호선');
  assert.equal(calc.conditionText({ ...c, mode: 'wage', workplace: null }), '시급 12,000원 · 하루 8시간 · 월 22일 · 예금리 3.5% · 직장 없음');
});

test('routeNote for each commute mode', () => {
  assert.equal(calc.routeNote('transit', { rides: [], walk_minutes: 13, distance: 9000 }), '대기 시간 제외');
  assert.equal(calc.routeNote('walk', { distance: 1928 }), '카카오 도보 경로 1.9km');
  assert.equal(calc.routeNote('car', { distance: 12345 }, '2026-12-22T08:00'), '12.3km · 12/22(화) 8시 출발 기준 (주차 제외)');
  assert.equal(calc.routeNote('car', { distance: 3306 }, '2027-01-01T08:00'), '3.3km · 1/1(금) 8시 출발 기준 (주차 제외)');
});

test('walkGaps: home to first stop and last stop to work', () => {
  const start = { latitude: 37.569, longitude: 126.966 }, end = { latitude: 37.566, longitude: 126.978 };
  const ride = { walk: false, points: [[37.57, 126.966], [37.566, 126.977]] };          // 집에서 약 111m, 직장까지 약 88m 떨어짐
  assert.deepEqual(calc.walkGaps({ lines: [ride] }, start, end), [
    [start, { latitude: 37.57, longitude: 126.966 }],
    [{ latitude: 37.566, longitude: 126.977 }, end],
  ]);
});

test('walkGaps: nothing within 30m or without points', () => {
  const start = { latitude: 37.569, longitude: 126.966 }, end = { latitude: 37.566, longitude: 126.978 };
  assert.deepEqual(calc.walkGaps({ lines: [{ walk: false, points: [[37.5692, 126.966], [37.566, 126.978]] }] }, start, end), []);   // 약 22m
  assert.deepEqual(calc.walkGaps({ lines: [] }, start, end), []);
});

test('fillInText: only what is still blank', () => {
  assert.equal(calc.fillInText(['통근 시간', '교통비']), '통근 시간과 교통비를 직접 넣어 주세요.');
  assert.equal(calc.fillInText(['통근 시간']), '통근 시간을 직접 넣어 주세요.');
  assert.equal(calc.fillInText(['교통비']), '교통비를 직접 넣어 주세요.');
  assert.equal(calc.fillInText([]), '');
});

test('missingText: what is still missing', () => {
  const commute = '아직 출퇴근 시간이 빠져 있어요. 직장 주소나 편도 통근 시간을 넣으면 더해서 비교해요.';
  assert.equal(calc.missingText(false, { 관리비: [], 공과금: [], 교통비: [] }), '');
  assert.equal(calc.missingText(true, { 관리비: [], 공과금: [], 교통비: [] }), commute);
  assert.equal(calc.missingText(false, { 관리비: ['A', 'B'], 공과금: [], 교통비: ['B'] }), '빈칸은 0원으로 계산했어요: 관리비(A·B) · 교통비(B)');
  assert.equal(calc.missingText(true, { 관리비: ['A'], 공과금: [], 교통비: [] }), `${commute} 빈칸은 0원으로 계산했어요: 관리비(A)`);
});

test('monthlyFare: one-way fare x 2 x days, in 10,000 won, 1 decimal', () => {
  assert.equal(calc.monthlyFare(1550, 22), 6.8);
  assert.equal(calc.monthlyFare(1500, 21), 6.3);
  assert.equal(calc.monthlyFare(1650, 22), 7.3);
  assert.equal(calc.monthlyFare(1550, 0), 0);
  assert.equal(calc.monthlyFare(null, 22), null);
});

test('numberOf: 입력칸 글자를 숫자로. 빈칸·글자·음수는 0', () => {
  assert.equal(calc.numberOf('80'), 80);
  assert.equal(calc.numberOf('6.5'), 6.5);
  assert.equal(calc.numberOf(''), 0);
  assert.equal(calc.numberOf('-'), 0);
  assert.equal(calc.numberOf('-500'), 0);   // 월세 -500 이면 비용이 음수가 되고 엉뚱한 판정이 나왔음
});

test('listingReady: 보증금이나 월세가 있어야 계산할 매물로 봄 (빈 매물은 결과·판정을 숨김)', () => {
  assert.equal(calc.listingReady({ deposit: 0, rent: 0 }), false);
  assert.equal(calc.listingReady({ deposit: 5000, rent: 0 }), true);    // 전세
  assert.equal(calc.listingReady({ deposit: 0, rent: 50 }), true);      // 보증금 없는 월세
});

// ---------- 새 화면(v2)의 결과 문구와 반올림 ----------

test('splitRounded parts add up to the rounded total', () => {
  assert.deepEqual(calc.splitRounded([43.75, 13.0625]), [43.8, 13]);              // 하나씩 반올림하면 43.8 + 13.1 = 56.9 로 합계 56.8 과 어긋남
  assert.deepEqual(calc.splitRounded([]), []);
  for (const parts of [[36.458, 34.375], [10, 0.04, 43.75, 7.26], [0.05, 0.05, 0.05], [33.33, 33.33, 33.34]]) {
    const sum = calc.splitRounded(parts).reduce((a, b) => a + b, 0), total = parts.reduce((a, b) => a + b, 0);
    near(sum, Math.round(total * 10) / 10, 1e-9);
  }
});

const cmp = (kw = {}) => ({ winner: 'A', diff: 57.53, yearly: 690.4, breakeven: null, areaGap: null, noCommute: null, ...kw });
const faster = (fast, wonPerHour) => ({ fast, extra: 1, hoursSaved: 22.7, wonPerHour });

test('resultText: cheaper home is also the faster one', () => {
  assert.deepEqual(calc.resultText(cmp({ breakeven: faster('A', null) }), true), { say: 'A가 월 57.5만원 싸요', sub: ['1년 690만원, 통근 월 23시간을 아껴요.'] });
});

test('resultText: cheaper but farther tells when the other is better', () => {
  assert.deepEqual(calc.resultText(cmp({ breakeven: faster('B', 44838) }), true),
    { say: 'A가 월 57.5만원 싸요', sub: ['1년 690만원을 아껴요.', '1시간이 44,838원보다 귀하면 B가 나아요.'] });
});

test('resultText: faster home wins even though it costs more money', () => {
  // 시간을 뺀 비용은 A 가 더 들지만 시간까지 치면 A 가 쌈 → 시간의 값이 이보다 낮으면 B 가 나음
  assert.deepEqual(calc.resultText(cmp({ breakeven: faster('A', 5000) }), true).sub, ['1년 690만원, 통근 월 23시간을 아껴요.', '1시간이 5,000원보다 귀할 때예요.']);
});

test('resultText: same commute, tie, one commute missing, no money yet', () => {
  assert.deepEqual(calc.resultText(cmp(), true).sub, ['1년 690만원을 아껴요.']);
  assert.deepEqual(calc.resultText(cmp({ winner: null }), true), { say: '두 집이 비슷해요', sub: ['한 달 비용이 거의 같아요.'] });
  assert.deepEqual(calc.resultText(cmp({ winner: null, noCommute: 'B' }), true), { say: 'B 통근 시간을 넣어 주세요', sub: ['한쪽만 있으면 비교할 수 없어요.'] });
  assert.deepEqual(calc.resultText(cmp(), false), { say: '보증금과 월세를 넣어 주세요', sub: [] });
});
