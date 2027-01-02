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
  near(a.depositLoss, 9.253125, 1e-9);          // 3,750만원 × 3.5% ÷ 12 에서 세금 15.4%를 뺌
  near(a.timeCost, 18.5625, 1e-9);
  near(a.cash, 105.521, 0.001);
  near(a.hidden, 27.815625, 1e-9);
  near(a.total, 133.336, 0.001);
  near(a.own, 3750, 1e-9);                      // 보증금에서 대출을 뺀, 묶이는 내 돈
  near(b.cash, 47, 1e-9);
  near(b.depositLoss, 8.690535, 1e-9);
  near(b.hidden, 39.628035, 1e-9);
  near(b.total, 86.628, 0.001);
  near(b.commuteHours, 33, 1e-9);
  assert.equal(a.name, '리마크빌마포');
});

test('time value 0 and 100', () => {
  const at = tv => [A, B].map(x => calc.calcListing(x, { ...ctx50, timeValue: tv }).total);
  const [a0, b0] = at(0), [a100, b100] = at(100);
  near(a0, 114.774, 0.001); near(b0, 55.691, 0.001);
  near(a100, 151.899, 0.001); near(b100, 117.566, 0.001);
});

test('tax comes off deposit interest but not loan interest', () => {
  // 월급을 세후로 넣으므로 예금 이자도 손에 쥐는 만큼만. 대출 이자는 낸 만큼 그대로
  const base = { ...A, deposit: 1200, rent: 0, mgmt: 0, util: 0, fare: 0, commuteMin: 0, loanRate: 5 };
  assert.equal(calc.INTEREST_TAX, 15.4);
  near(calc.calcListing({ ...base, loanAmount: 0 }, { ...ctx50, savingRate: 5 }).total, 4.23, 1e-9);       // 5만원 − 0.77만원
  near(calc.calcListing({ ...base, loanAmount: 1200 }, { ...ctx50, savingRate: 5 }).total, 5, 1e-9);
});

test('loan larger than deposit', () => {
  const r = calc.calcListing({ ...A, deposit: 1000, loanAmount: 2000 }, ctx50);
  assert.equal(r.depositLoss, 0);
  near(r.loanInterest, 1000 * 3.5 / 1200, 1e-9);
});

test('empty inputs give zeros', () => {
  const zero = { name: '', deposit: 0, loanAmount: 0, loanRate: 0, rent: 0, mgmt: 0, util: 0, commuteMin: 0, fare: 0 };
  const r = calc.calcListing(zero, ctx50);
  for (const k of ['fixed', 'loanInterest', 'depositLoss', 'fare', 'commuteHours', 'timeCost', 'cash', 'hidden', 'total'])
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

// 두 집 비교 · 결과 문구
const yA = () => calc.calcListing(A, ctx50), yB = () => calc.calcListing(B, ctx50);

test('compare yongsan', () => {
  const c = calc.compareListings(yA(), yB());
  assert.equal(c.winner, 'B');
  near(c.diff, 46.7, 1e-9);                       // 화면에 적힌 두 합계 133.3 과 86.6 의 차이
  near(c.cash, -58.5, 1e-9);                      // 표의 '실제 지출'은 A 가 105.5, B 가 47.0
  assert.equal(c.own, -228);                      // 묶이는 내 돈은 A 가 3,750만원, B 가 3,522만원
  assert.equal(c.minutes, 36);                    // 왕복 54분과 90분 → 하루에 A 가 36분 덜 걸림
});

test('fast side also cheaper', () => {
  const a = calc.calcListing({ ...B, commuteMin: 10, fare: 5 }, ctx50), b = yB();   // 같은 집인데 A 가 통근도 짧고 교통비도 적음
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, 'A');
  assert.ok(c.cash > 0 && c.minutes > 0);
});

test('identical listings', () => {
  const a = yA(), b = yA();
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, null);
  assert.deepEqual([c.diff, c.cash, c.own, c.minutes], [0, 0, 0, 0]);
});

test('less than 10,000 won a month apart is a tie', () => {
  // 기다리는 시간처럼 빠진 것이 있어서 1만원보다 작은 차이는 어느 쪽이 싸다고 하지 않음
  const at = rent => calc.compareListings(calc.calcListing({ ...B, rent }, ctx50), calc.calcListing({ ...B, rent: 50 }, ctx50));
  assert.equal(at(50.9).winner, null);
  assert.equal(at(51).winner, 'B');
  assert.equal(at(49).winner, 'A');
});

test('no verdict when only one side lacks the commute time', () => {
  // 통근 시간이 빈칸인 매물은 0분으로 계산돼 엉뚱하게 이기거나 '통근이 짧다'고 나옴 → 어느 쪽이 덜 드는지 말하지 않음
  const blank = calc.calcListing({ ...A, commuteMin: 0, noCommute: true }, ctx50), full = yB();
  const c = calc.compareListings(blank, full);
  assert.equal(c.winner, null);
  assert.equal(c.noCommute, 'A');
  assert.equal(calc.compareListings(full, blank).noCommute, 'B');
});

test('verdict stays when both sides lack the commute time', () => {
  // 둘 다 모르면 같은 조건이라 집에 드는 돈끼리 비교할 수 있음 (직장을 아직 안 고른 때)
  const [a, b] = [A, B].map(x => calc.calcListing({ ...x, commuteMin: 0, noCommute: true }, ctx50));
  const c = calc.compareListings(a, b);
  assert.equal(c.winner, 'B');
  assert.equal(c.noCommute, null);
  assert.equal(c.minutes, null);                  // 통근을 모르므로 시간 이야기는 하지 않음
});

test('no verdict when only one side lacks the fare', () => {
  // 교통비가 빈칸이면 0원으로 계산됨 → 똑같은 집인데 한쪽만 자가용(기름값을 모름)이면 그쪽이 유리하다고 나왔음 (v2.4.0)
  const [blank, full] = [{ ...A, fare: 0, noFare: true }, A].map(x => calc.calcListing(x, ctx50));
  const c = calc.compareListings(blank, full);
  assert.equal(c.winner, null);
  assert.equal(c.noFare, 'A');
  assert.equal(calc.compareListings(full, blank).noFare, 'B');
  const both = calc.compareListings(blank, calc.calcListing({ ...B, fare: 0, noFare: true }, ctx50));
  assert.equal(both.noFare, null);                // 둘 다 모르면 같은 조건이라 비교함
  assert.equal(both.winner, 'B');
});

test('blankNote: says which home lacks what', () => {
  const full = { deposit: '1000', rent: '50', mgmt: '8', util: '5', noFare: false };
  const note = (a, b) => calc.blankNote({ ...full, ...a }, { ...full, ...b });
  assert.equal(note({}, {}), '');
  assert.equal(note({ mgmt: '0', rent: 0 }, {}), '');                                       // 0 을 넣은 것은 빈칸이 아님
  assert.equal(note({ noFare: true, mgmt: '' }, { noFare: true }), '교통비가 빠져 있어요.');      // 거리에 따라 크게 다르므로 먼저 말함
  assert.equal(note({ mgmt: '' }, {}), 'A 관리비가 빠져 있어요.');
  assert.equal(note({}, { util: '' }), 'B 공과금이 빠져 있어요.');
  assert.equal(note({}, { mgmt: '', util: '' }), 'B 관리비와 공과금이 빠져 있어요.');
  assert.equal(note({ mgmt: '', util: '' }, { mgmt: '' }), 'A 공과금이 빠져 있어요.');             // 둘 다 빈 관리비는 같은 조건
  assert.equal(note({ mgmt: '', util: '' }, { mgmt: '', util: '' }), '빈칸은 0원으로 계산했어요.');
  assert.equal(note({ rent: '' }, {}), '빈칸은 0원으로 계산했어요.');                            // 전세를 직접 넣을 때 월세를 비워 둘 수 있음
});

test('zero commute that was typed in is a real value', () => {
  const home = calc.calcListing({ ...A, commuteMin: 0, noCommute: false }, ctx50), b = yB();   // 재택: 0분을 직접 넣음
  assert.notEqual(calc.compareListings(home, b).winner, null);
  assert.equal(calc.compareListings(home, b).minutes, 90);
});

test('own money is told only when its interest matters', () => {
  // 묶이는 내 돈(보증금 - 대출)의 차이는 이자로 월 5천원 넘게 다를 때만 말함. 1만원이면 대출 없이 405만원, 5천원이면 203만원
  const at = (a, b) => calc.compareListings(...[a, b].map(x => calc.calcListing({ ...B, ...x }, ctx50))).own;
  assert.equal(at({ deposit: 1000 }, { deposit: 1200 }), 0);
  assert.equal(at({ deposit: 1000 }, { deposit: 1300 }), 300);
  assert.equal(at({ deposit: 1300 }, { deposit: 1000 }), -300);
  assert.equal(at({ deposit: 20000, loanAmount: 20000 }, { deposit: 3000 }), 3000);          // 보증금은 커도 모두 대출이면 내 돈은 안 묶임
  assert.equal(at({ deposit: 20000, loanAmount: 30000 }, { deposit: 3000 }), 3000);          // 대출을 보증금보다 크게 넣어도
});

// 문장을 숫자로 되읽음. 못 읽는 말이 하나라도 있으면 실패 → 새 문구가 생기면 여기도 고쳐야 함
function readBack(sub) {
  const won = t => { const m = /^(?:([\d,]+)억)?\s*(?:([\d,]+)만)?원$/.exec(t); assert.ok(m && (m[1] || m[2]), t); return Number((m[1] || '0').replace(/,/g, '')) * 10000 + Number((m[2] || '0').replace(/,/g, '')); };
  const mins = t => { const m = /^(?:(\d+)시간)?\s*(?:(\d+)분)?$/.exec(t); assert.ok(m && (m[1] || m[2]), t); assert.ok(!m[2] || Number(m[2]) < 60, t); return Number(m[1] || 0) * 60 + Number(m[2] || 0); };
  const got = { who: null, cash: null, own: null, minutes: null, order: [] };
  const put = (key, value, bad) => { assert.equal(got[key], null, '같은 말을 두 번: ' + sub.join(' ')); got[key] = value; got.order.push(bad ? '-' : value ? '+' : '0'); };
  for (let line of sub) {
    const but = line.startsWith('대신 ');
    line = line.replace(/^대신 /, '').replace(/^나가는 돈은 같고, /, () => { put('cash', 0); return ''; }).replace(/^([AB])는 /, (_, k) => { got.who = k; return ''; });
    for (const part of line.replace(/\.$/, '').split(', ')) {
      let m;
      if (m = /^나가는 돈[은이] 월 ([\d,.]+)만원 (적|많)(고|아요|어요)$/.exec(part)) put('cash', Number(m[1].replace(/,/g, '')) * (m[2] === '적' ? 1 : -1), but);
      else if (m = /^묶이는 내 돈[이도] (.+?) (적|많)(고|아요|어요)$/.exec(part)) put('own', won(m[1]) * (m[2] === '적' ? 1 : -1), but);
      else if (m = /^출퇴근[이도] 하루 (.+) (덜|더) 걸려요$/.exec(part)) put('minutes', mins(m[1]) * (m[2] === '덜' ? 1 : -1), but);
      else if (part === '출퇴근 시간은 같아요') put('minutes', 0);
      else assert.fail('못 읽는 말: ' + part + ' ← ' + sub.join(' '));
      if (m) assert.equal(/적어요|많아요|걸려요|적고|많고/.test(part), true, part);              // '적아요', '많어요' 같은 말이 없음
    }
  }
  return got;
}

test('the sentences say exactly what the numbers say', () => {
  // 무작위 두 집 40,000쌍 (늘 같은 순서). 정답은 calcListing 을 안 쓰고 여기서 따로 계산함: 문장의 숫자·방향이 맞고, 적힌 것만으로 왜 유리한지 알 수 있어야 함
  let seed = 7;
  const rnd = max => { seed = seed * 48271 % 2147483647; return seed % (max + 1); }, one = list => list[rnd(list.length - 1)], r1 = n => Math.round(n * 10) / 10;
  const home = () => {
    const jeonse = rnd(2) === 0, deposit = jeonse ? rnd(600) * 100 : rnd(150) * 100;
    return { name: '집', deposit, loanAmount: deposit * one([0, 0, 0, 30, 50, 75, 80, 100, 120]) / 100, loanRate: one([0, 2, 3.5, 4.2, 6]), rent: jeonse ? 0 : rnd(150), mgmt: rnd(25), util: rnd(15), commuteMin: rnd(110), fare: rnd(300) / 10, area: 0 };
  };
  const seen = {}, count = key => { seen[key] = (seen[key] || 0) + 1; };
  for (let i = 0; i < 40000; i++) {
    const ctx = { days: one([22, 22, 20, 13, 9, 1]), hourly: one([1.07, 1.875, 3.2]), timeValue: one([0, 30, 50, 70, 100]), savingRate: one([0, 2, 3.5, 5]) };
    const x = { A: home(), B: home() };
    if (rnd(9) === 0) x.B = { ...x.A, rent: x.A.rent + rnd(2) };                                      // 거의 같은 두 집
    if (rnd(9) === 0) x.B.commuteMin = x.A.commuteMin;
    if (rnd(9) === 0) x.B = { ...x.A, commuteMin: x.B.commuteMin };
    if (rnd(19) === 0) x.B = { ...x.A, deposit: x.A.deposit + rnd(400), loanAmount: 0 };
    const t = {};
    for (const k of 'AB') {
      const h = x[k], loan = Math.min(h.loanAmount, h.deposit), half = v => Math.abs(v * 10 % 1 - .5) < 1e-6;
      const interest = (h.deposit - loan) * ctx.savingRate / 1200 * .846, time = h.commuteMin / 30 * ctx.days * ctx.hourly * ctx.timeValue / 100;
      const cash = () => h.rent + h.mgmt + h.util + h.fare + loan * h.loanRate / 1200;
      while (half(cash()) || half(cash() + interest + time)) h.rent += .02;                          // 딱 x.x5 는 더하는 차례에 따라 반올림이 갈림(컴퓨터의 소수 오차)
      t[k] = { cash: cash(), interest, time, own: h.deposit - loan, minutes: h.commuteMin * 2, total: cash() + interest + time };
    }
    const cmp = calc.compareListings(calc.calcListing(x.A, ctx), calc.calcListing(x.B, ctx)), { say, sub } = calc.resultText(cmp, true);
    const gap = r1(r1(t.B.total) - r1(t.A.total)), win = Math.abs(gap) < 1 ? null : gap > 0 ? 'A' : 'B', where = JSON.stringify({ x, ctx, say, sub });
    assert.equal(say, win ? `${win}가 월 ${Math.abs(gap).toLocaleString('ko-KR')}만원 유리해요` : '두 집이 비슷해요', where);
    if (!win && /^(나가는 돈도 출퇴근 시간도 같아요\.)$/.test(sub.join(' '))) { assert.ok(r1(t.A.cash) === r1(t.B.cash) && t.A.minutes === t.B.minutes, where); count('모두 같음'); continue; }
    const got = readBack(sub), who = win || got.who;
    assert.ok(who && (win ? got.who === null : true), where);                                       // 큰 글씨에 집이 없으면 아래 줄에서 말함
    const w = t[who], o = t[who === 'A' ? 'B' : 'A'], cash = r1(r1(o.cash) - r1(w.cash)), own = Math.round(o.own - w.own), minutes = o.minutes - w.minutes, interest = o.interest - w.interest;
    assert.equal(got.cash === null ? 0 : got.cash, cash, where);
    assert.equal(got.minutes === null ? 0 : got.minutes, minutes, where);
    if (got.own !== null) assert.equal(got.own, own, where);
    else assert.ok(Math.abs(interest) < .56, where);                                                // 말하지 않은 이자는 월 5천원쯤보다 작음 (0.1 은 반올림)
    if (got.own !== null) assert.ok(Math.abs(interest) > .44, where);
    assert.match(got.order.join(''), /^0?\+*0?-*$/, where);                                           // 좋은 점 먼저, 나쁜 점은 '대신' 뒤에
    for (const [v, said] of [[cash, got.cash], [own, got.own], [minutes, got.minutes]]) if (said) assert.equal(said > 0, v > 0, where);
    assert.ok(sub.filter(s => s.startsWith('대신 ')).length === (Math.min(got.cash, got.own, got.minutes) < 0 ? 1 : 0), where);
    if (win) assert.ok((got.cash > 0 && cash > 0) || (got.minutes > 0 && w.time < o.time) || (got.own > 0 && interest > 0), '왜 유리한지 안 보임 ' + where);
    count(got.order.join('') + (win ? '' : ' 비슷'));
  }
  assert.ok(Object.keys(seen).length >= 12 && Object.values(seen).every(n => n >= 3), JSON.stringify(seen));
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
  near(a.perPyeong, 17.631, 0.001);
  near(b.perPyeong, 17.898, 0.001);
});

test('area warning yongsan', () => {
  const a = withArea(A, 25), b = withArea(B, 16);
  const c = calc.compareListings(a, b);
  near(c.areaGap, 0.5625, 1e-9);
});

test('area within 20%', () => {
  const a = withArea(A, 25), b = withArea(B, 22);
  const c = calc.compareListings(a, b);
  assert.equal(c.areaGap, null);
  assert.equal(calc.compareListings(withArea(A, 50), withArea(B, 60)).areaGap, null);
  near(calc.compareListings(withArea(A, 50), withArea(B, 61)).areaGap, 0.22, 1e-9);
});

test('area zero or missing', () => {
  for (const area of [0, undefined, -3]) {
    const a = withArea(A, area);
    assert.equal(a.pyeong, null);
    assert.equal(a.perPyeong, null);
    const c = calc.compareListings(a, withArea(B, 16));
    assert.equal(c.areaGap, null);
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
  assert.equal(calc.numberOf('1e999'), 0);  // 셀 수 없이 큰 수. ∞만원이라고 나왔음
  assert.equal(calc.numberOf('-500'), 0);   // 월세 -500 이면 비용이 음수가 되고 엉뚱한 판정이 나왔음
});

test('listingReady: 보증금이나 월세가 있어야 계산할 매물로 봄 (빈 매물은 결과·판정을 숨김)', () => {
  assert.equal(calc.listingReady({ deposit: 0, rent: 0 }), false);
  assert.equal(calc.listingReady({ deposit: 5000, rent: 0 }), true);    // 전세
  assert.equal(calc.listingReady({ deposit: 0, rent: 50 }), true);      // 보증금 없는 월세
});

// ---------- 결과 문구와 반올림 ----------

test('splitRounded parts add up to the rounded total', () => {
  assert.deepEqual(calc.splitRounded([43.75, 13.0625]), [43.8, 13]);              // 하나씩 반올림하면 43.8 + 13.1 = 56.9 로 합계 56.8 과 어긋남
  assert.deepEqual(calc.splitRounded([]), []);
  for (const parts of [[36.458, 34.375], [10, 0.04, 43.75, 7.26], [0.05, 0.05, 0.05], [33.33, 33.33, 33.34]]) {
    const sum = calc.splitRounded(parts).reduce((a, b) => a + b, 0), total = parts.reduce((a, b) => a + b, 0);
    near(sum, Math.round(total * 10) / 10, 1e-9);
  }
});

// cash: 나가는 돈이 A 가 그만큼 적음(만원), own: 묶이는 내 돈이 A 가 그만큼 적음(만원, 이자가 작으면 0), minutes: 하루 통근이 A 가 그만큼 짧음(분)
const cmp = (kw = {}) => ({ winner: 'A', diff: 17.6, cash: -3.7, own: 0, minutes: 62, areaGap: null, noCommute: null, ...kw });
const sub = (kw, transfers, flip, home) => calc.resultText(cmp(kw), true, transfers, flip, home).sub.join(' ');

test('resultText: good points first, then what it costs', () => {
  assert.deepEqual(calc.resultText(cmp(), true), { say: 'A가 월 17.6만원 유리해요', sub: ['출퇴근이 하루 1시간 2분 덜 걸려요.', '대신 나가는 돈은 월 3.7만원 많아요.'] });
  // B 가 이기면 숫자의 방향이 뒤집힘
  assert.equal(sub({ winner: 'B', cash: -15, own: -9000, minutes: 60 }), '나가는 돈은 월 15만원 적고, 묶이는 내 돈도 9,000만원 적어요. 대신 출퇴근이 하루 1시간 더 걸려요.');
  assert.equal(sub({ winner: 'B', cash: 25, own: -29000, minutes: 60 }), '묶이는 내 돈이 2억 9,000만원 적어요. 대신 나가는 돈은 월 25만원 많고, 출퇴근도 하루 1시간 더 걸려요.');
});

test('resultText: every mix of better and worse', () => {
  const all = (cash, own, minutes) => sub({ cash, own, minutes });
  const C = '나가는 돈은 월 10만원', M = '하루 40분';
  assert.equal(all(10, 500, 40), `${C} 적고, 묶이는 내 돈도 500만원 적고, 출퇴근도 ${M} 덜 걸려요.`);
  assert.equal(all(10, 500, -40), `${C} 적고, 묶이는 내 돈도 500만원 적어요. 대신 출퇴근이 ${M} 더 걸려요.`);
  assert.equal(all(10, -500, 40), `${C} 적고, 출퇴근도 ${M} 덜 걸려요. 대신 묶이는 내 돈이 500만원 많아요.`);
  assert.equal(all(10, -500, -40), `${C} 적어요. 대신 묶이는 내 돈이 500만원 많고, 출퇴근도 ${M} 더 걸려요.`);
  assert.equal(all(-10, 500, 40), `묶이는 내 돈이 500만원 적고, 출퇴근도 ${M} 덜 걸려요. 대신 ${C} 많아요.`);
  assert.equal(all(-10, 500, -40), `묶이는 내 돈이 500만원 적어요. 대신 ${C} 많고, 출퇴근도 ${M} 더 걸려요.`);
  assert.equal(all(-10, -500, 40), `출퇴근이 ${M} 덜 걸려요. 대신 ${C} 많고, 묶이는 내 돈도 500만원 많아요.`);
  assert.equal(all(10, 0, 40), `${C} 적고, 출퇴근도 ${M} 덜 걸려요.`);
  assert.equal(all(10, 0, -40), `${C} 적어요. 대신 출퇴근이 ${M} 더 걸려요.`);
});

test('resultText: something is the same', () => {
  assert.equal(sub({ cash: 0, minutes: 10 }), '나가는 돈은 같고, 출퇴근이 하루 10분 덜 걸려요.');
  assert.equal(sub({ cash: 0, own: 500, minutes: -10 }), '나가는 돈은 같고, 묶이는 내 돈이 500만원 적어요. 대신 출퇴근이 하루 10분 더 걸려요.');
  assert.equal(sub({ cash: 10, minutes: 0 }), '나가는 돈은 월 10만원 적어요. 출퇴근 시간은 같아요.');
  assert.equal(sub({ cash: 80, own: -19000, minutes: 0 }), '나가는 돈은 월 80만원 적어요. 대신 묶이는 내 돈이 1억 9,000만원 많아요.');
  assert.equal(sub({ cash: 10, minutes: null }), '나가는 돈은 월 10만원 적어요.');                       // 직장을 아직 안 넣었거나 모두 재택: 출퇴근은 말하지 않음
  assert.equal(sub({ cash: 80, own: -19000, minutes: null }), '나가는 돈은 월 80만원 적어요. 대신 묶이는 내 돈이 1억 9,000만원 많아요.');
});

test('resultText: amounts and times are easy to read', () => {
  const own = n => /내 돈이 (.+) 많/.exec(sub({ cash: 99, own: -n }))[1], time = n => /하루 (.+) 덜/.exec(sub({ minutes: n }))[1];
  assert.deepEqual([203, 9999, 10000, 10001, 29000, 120000].map(own), ['203만원', '9,999만원', '1억원', '1억 1만원', '2억 9,000만원', '12억원']);
  assert.deepEqual([1, 59, 60, 61, 120].map(time), ['1분', '59분', '1시간', '1시간 1분', '2시간']);
});

test('resultText: a tie says which home it talks about', () => {
  const tie = (cash, minutes, own = 0) => calc.resultText(cmp({ winner: null, diff: 0.8, cash, own, minutes }), true);
  assert.deepEqual(tie(13, -40), { say: '두 집이 비슷해요', sub: ['A는 나가는 돈이 월 13만원 적어요.', '대신 출퇴근이 하루 40분 더 걸려요.'] });
  const text = (...x) => tie(...x).sub.join(' ');
  assert.equal(text(-13, 40), 'B는 나가는 돈이 월 13만원 적어요. 대신 출퇴근이 하루 40분 더 걸려요.');          // 나가는 돈이 적은 집을 말함
  assert.equal(text(0.4, 1), 'A는 나가는 돈이 월 0.4만원 적고, 출퇴근도 하루 1분 덜 걸려요.');
  assert.equal(text(0, -2), '나가는 돈은 같고, B는 출퇴근이 하루 2분 덜 걸려요.');
  assert.equal(text(0.8, 0), 'A는 나가는 돈이 월 0.8만원 적어요. 출퇴근 시간은 같아요.');
  assert.equal(text(0.8, null), 'A는 나가는 돈이 월 0.8만원 적어요.');
  assert.equal(text(-5, 0, 2000), 'B는 나가는 돈이 월 5만원 적어요. 대신 묶이는 내 돈이 2,000만원 많아요.');
  assert.equal(text(0, 0, -300), '나가는 돈은 같고, B는 묶이는 내 돈이 300만원 적어요. 출퇴근 시간은 같아요.');
  assert.equal(text(0, 0), '나가는 돈도 출퇴근 시간도 같아요.');
  assert.equal(text(0, null), '나가는 돈이 같아요.');
});

test('resultText: transfers follow the last sentence', () => {
  // 줄마다: 말하는 집(A)의 환승이 B 보다 많음(B 는 0번) · 많음(B 도 있음) · 0번 · 적음
  const counts = [{ A: 1, B: 0 }, { A: 2, B: 1 }, { A: 0, B: 1 }, { A: 1, B: 2 }];
  const all = kw => counts.map(x => calc.resultText(cmp(kw), true, x).sub.slice(-1)[0]);
  const good = ['대신 환승을 1번 해야 해요.', '대신 환승을 1번 더 해야 해요.', '환승도 없어요.', '환승도 1번뿐이에요.'];           // 앞이 좋은 점으로 끝남
  const bad = ['환승도 1번 해야 해요.', '환승도 1번 더 해야 해요.', '환승은 없어요.', '환승은 1번뿐이에요.'];                       // 앞이 '대신 …'으로 끝남 → '대신'을 두 번 쓰지 않음
  const same = [good[0], good[1], bad[2], bad[3]];                                                    // 앞이 '출퇴근 시간은 같아요'로 끝남
  for (const tie of [{}, { winner: null, diff: .8 }]) {
    assert.deepEqual(all({ ...tie, cash: 10, minutes: 40 }), good);
    assert.deepEqual(all({ ...tie, cash: 0, minutes: 40 }), good);
    assert.deepEqual(all({ ...tie, cash: 10, minutes: -40 }), bad);
    assert.deepEqual(all({ ...tie, cash: 10, own: -500, minutes: 40 }), bad);
    assert.deepEqual(all({ ...tie, cash: 10, own: -500, minutes: 0 }), bad);
    assert.deepEqual(all({ ...tie, cash: 10, minutes: 0 }), same);
  }
  assert.deepEqual(all({}), bad);
  assert.deepEqual(all({ winner: null, cash: 0, minutes: 0 }), ['다만 A는 환승을 1번 해야 해요.', '다만 A는 환승을 1번 더 해야 해요.', 'A는 환승이 없어요.', 'A는 환승이 1번뿐이에요.']);      // 두 집이 똑같아 어느 집인지 아직 안 말함
});

test('resultText: transfers of the home being told, only when they differ', () => {
  const lines = (transfers, kw) => calc.resultText(cmp(kw), true, transfers).sub;
  assert.equal(lines({ A: 0, B: 1 }, { winner: 'B', cash: 0, minutes: -10 }).slice(-1)[0], '대신 환승을 1번 해야 해요.');
  assert.equal(lines({ A: 0, B: 1 }, { winner: null, cash: -13, minutes: 40 }).slice(-1)[0], '환승도 1번 해야 해요.');
  for (const same of [{ A: 0, B: 0 }, { A: 1, B: 1 }, { A: null, B: 1 }, { A: 1, B: null }, undefined]) assert.equal(lines(same).join('').includes('환승'), false);
  assert.equal(lines({ A: 1, B: 0 }, { cash: 10, minutes: null }).join('').includes('환승'), false);      // 출근을 안 하면 환승도 없음
});

test('resultText: one commute missing, no money yet', () => {
  assert.deepEqual(calc.resultText(cmp({ winner: null, noCommute: 'B' }), true), { say: 'B 통근 시간을 넣어 주세요', sub: ['한쪽만 있으면 비교할 수 없어요.'] });
  assert.deepEqual(calc.resultText(cmp({ winner: null, noFare: 'A' }), true), { say: 'A 교통비를 넣어 주세요', sub: ['한쪽만 있으면 비교할 수 없어요.'] });
  assert.equal(calc.resultText(cmp({ winner: null, noCommute: 'B', noFare: 'B' }), true).say, 'B 통근 시간을 넣어 주세요');
  assert.deepEqual(calc.resultText(cmp(), false), { say: '보증금과 월세를 넣어 주세요', sub: [] });
});

// 다가구: 번지가 없어 같은 동의 거래만 앎. 방 크기가 제각각이라 10㎡씩 묶음
const room = (area, type = '월세', contract = '신규') => ({ exclusive_area: area, deal_type: type, contract_type: contract });

test('townDeals: rooms are grouped by 10㎡', () => {
  const rooms = calc.townDeals([room(9.5), room(18), room(23.14), room(29.9), room(30), room(99.9), room(240)]);
  assert.deepEqual(rooms.map(calc.areaKey), [10, 10, 20, 20, 30, 90, 100]);
  assert.equal(calc.areaKey(room(23.5)), 24);                                // 건물의 거래는 전처럼 1㎡씩
  assert.deepEqual(calc.areaList(rooms), [10, 20, 30, 90, 100]);
  assert.equal(calc.dealsFor(rooms, 20, '신규').length, 2);
  assert.equal(calc.areaLabel(20, true), '20㎡대');
  assert.equal(calc.areaLabel(100, true), '100㎡ 이상');
  assert.equal(calc.areaLabel(85, false), '85㎡');
});

test('townStart: opens on the most common size', () => {
  const rooms = calc.townDeals([room(45), room(12), room(21), room(25), room(18, '월세', '갱신'), room(19, '월세', '갱신'), room(14, '월세', '갱신')]);
  assert.deepEqual(calc.townStart(rooms), { kind: '신규', area: 20 });        // 신규만 셈
  assert.deepEqual(calc.townStart(calc.townDeals([room(18, '월세', '갱신'), room(33, '월세', '')])), { kind: '갱신', area: 10 });
  assert.deepEqual(calc.townStart(calc.townDeals([room(33, '월세', '')])), { kind: null, area: 30 });
});

// 환승의 부담: 돈으로 세지 않고, 환승 1번을 몇 분으로 치면 결과가 바뀌는지만 구함
// way(분, 환승, 월 교통비): 집에서 직장까지 가는 길 하나. 맨 앞이 지금 화면에 보이는 길
const way = (minutes, transfers, fare = 6.8) => ({ minutes, transfers, fare });
const flip = (waysA, waysB, kw = {}, ctx = ctx50) => {
  const home = (ways, x) => ({ ways, x: { deposit: 1000, loanAmount: 0, loanRate: 0, rent: 50, mgmt: 0, util: 0, commuteMin: ways ? ways[0].minutes : 0, fare: ways ? ways[0].fare : 0, area: 0, ...x } });
  const homes = { A: home(waysA, kw.A), B: home(waysB, kw.B) };
  return calc.transferFlip(homes, ctx, calc.compareListings(calc.calcListing(homes.A.x, ctx), calc.calcListing(homes.B.x, ctx)).winner);
};

test('transferFlip: how many minutes a transfer must weigh to change the answer', () => {
  assert.deepEqual(flip([way(11, 0)], [way(6, 1)]), { home: 'A', minutes: 5, way: null });          // 한 번에 11분 대 갈아타고 6분
  assert.deepEqual(flip([way(6, 1)], [way(11, 0)]), { home: 'B', minutes: 5, way: null });          // A, B 를 바꿔도 같음
  assert.deepEqual(flip([way(26, 0)], [way(6, 2)]), { home: 'A', minutes: 10, way: null });         // 환승 2번이 20분 빠름 → 1번에 10분
  assert.deepEqual(flip([way(8, 0)], [way(6, 2)]), { home: 'A', minutes: 1, way: null });
  assert.equal(flip([way(28, 0)], [way(6, 2)]), null);                                              // 11분이라 말하지 않음
  assert.equal(flip([way(11, 1)], [way(6, 1)]), null);                                              // 환승이 같음
  assert.equal(flip([way(11, 1)], [way(6, 0)]), null);                                              // 이긴 집이 덜 갈아탐
  assert.equal(flip([way(11, 0)], [way(6, 1)], { A: { rent: 70 } }), null);                         // 월세가 20만원 비싸면 환승으로는 안 바뀜
  assert.deepEqual(flip([way(11, 0)], [way(6, 1)], { A: { rent: 52 } }), { home: 'A', minutes: 8, way: null });   // 2만원이면 3분쯤 더 부담돼야 함
});

test('transferFlip: every way to work counts, not only the one on screen', () => {
  assert.equal(flip([way(11, 0)], [way(6, 1), way(10, 0)]), null);                                  // 이긴 집에도 한 번에 가는 10분짜리가 있음
  assert.deepEqual(flip([way(11, 0)], [way(6, 1), way(16, 0)]), { home: 'A', minutes: 5, way: null });            // 한 번에 가면 16분이라 그래도 바뀜
  assert.deepEqual(flip([way(51, 2), way(57, 0)], [way(41, 2), way(60, 0)]), { home: 'A', minutes: 8, way: way(57, 0) });   // 진 집의 다른 길이 이김 → 그 길을 알려 줌
  assert.equal(flip([way(9, 1)], [way(6, 2), way(13, 0)]), null);                                   // 3~4분 사이에서만 잠깐 바뀌었다가 돌아옴
});

test('transferFlip: cannot tell', () => {
  assert.equal(flip(null, [way(6, 1)]), null);                                                      // 자가용이거나 환승을 모름
  assert.equal(flip([way(6, 0)], [way(6, 1)]), null);                                               // 두 집이 비슷함
  assert.equal(flip([way(11, 0)], [way(6, 1)], { A: { rent: 52 } }, { ...ctx50, timeValue: 0 }), null);           // 시간을 0원으로 봄
  assert.equal(flip([way(11, 1, 10), way(20, 0, 5)], [way(6, 1)], {}, { ...ctx50, timeValue: 0 }), null);              // 요금만 싼 길이 있어도 환승 탓이 아님
  assert.equal(flip([way(11, 0)], [way(6, 1)], { A: { rent: 52 } }, { ...ctx50, days: 0 }), null);
});

test('transferFlip: what it says is true for random homes', () => {
  let seed = 7, found = 0;
  const rnd = n => (seed = seed * 48271 % 2147483647) % n;
  const ways = () => { const first = way(5 + rnd(60), rnd(4)); return [first, ...[1, 2, 3].map(() => way(first.minutes + rnd(20), rnd(3), 5 + rnd(6))).filter(w => w.transfers < first.transfers)]; };
  const best = (ws, x, p) => Math.min(...ws.map(w => calc.calcListing({ ...x, commuteMin: w.minutes + p * w.transfers, fare: w.fare }, ctx50).total));
  for (let i = 0; i < 4000; i++) {
    const [wa, wb] = [ways(), ways()], x = { deposit: 1000, loanAmount: 0, loanRate: 0, mgmt: 0, util: 0, area: 0 }, a = { ...x, rent: 50 }, b = { ...x, rent: 45 + rnd(11) };
    const f = flip(wa, wb, { A: a, B: b });
    if (!f) continue;
    found += 1;
    assert.ok(f.minutes >= 1 && f.minutes <= 10 && Number.isInteger(f.minutes));
    for (let p = f.minutes + 0.5; p <= 20; p += 1) assert.ok((best(wa, a, p) < best(wb, b, p)) === (f.home === 'A'), `${i} ${p}`);   // 그보다 부담되면 늘 그 집이 나음
  }
  assert.ok(found > 200, String(found));
});

test('resultText: transfers could change the answer', () => {
  const say = (f, kw, transfers = { A: 1, B: 0 }) => calc.resultText(cmp({ cash: 0, minutes: 10, ...kw }), true, transfers, f);
  assert.deepEqual(say({ home: 'B', minutes: 5, way: null }), { say: '환승에 따라 달라요',                    // 큰 글씨에 집이 없으므로 아래 줄에서 어느 집인지 말함
    sub: ['나가는 돈은 같고, A는 출퇴근이 하루 10분 덜 걸려요.', '대신 환승을 1번 해야 해요.', '환승 한 번이 5분보다 부담되면 B가 유리해요.'] });
  assert.deepEqual(say({ home: 'B', minutes: 5, way: null }, { cash: -3, minutes: 40 }).sub.slice(0, 2), ['A는 출퇴근이 하루 40분 덜 걸려요.', '대신 나가는 돈은 월 3만원 많아요.']);
  const last = (...x) => say(...x).sub.slice(-1)[0];
  assert.equal(last({ home: 'B', minutes: 8, way: way(57, 0) }, {}, { A: 2, B: 2 }), '환승 한 번이 8분보다 부담되면, 환승 없이 57분 걸리는 B가 유리해요.');
  assert.equal(last({ home: 'B', minutes: 8, way: way(57, 1) }, {}, { A: 2, B: 2 }), '환승 한 번이 8분보다 부담되면, 환승 1번에 57분 걸리는 B가 유리해요.');
  assert.equal(say(null).say, 'A가 월 17.6만원 유리해요');
});

test('resultText: every combination reads well', () => {
  // 돈·묶이는 돈·시간·환승·재택의 모든 조합: '대신'은 한 번만, 큰 글씨에 집이 없으면 아래 줄에서 한 번 말하고, 깨진 글자가 없음
  let n = 0;
  for (const winner of ['A', 'B', null]) for (const cash of [-12.3, 0, 12.3]) for (const own of [-10500, 0, 300]) for (const minutes of [-61, 0, 40, null])
    for (const ways of [{}, { A: 1, B: 1 }, { A: 2, B: 0 }, { A: 0, B: 2 }, { A: 2, B: 1 }, { A: 1, B: 2 }]) for (const home of [false, true]) for (const flips of [false, true]) {
      const flip = flips && winner ? { home: winner === 'A' ? 'B' : 'A', minutes: 5, way: null } : null, side = winner === 'B' ? -1 : 1;
      if (winner && !(cash * side > 0 || own * side > 0 || minutes * side > 0)) continue;                 // 좋은 점이 없는 집은 이길 수 없음 (위의 무작위 검사)
      const { say, sub } = calc.resultText(cmp({ winner, cash, own, minutes }), true, ways, flip, home), text = sub.join(' '), body = flip ? sub.slice(0, -1).join(' ') : text, where = JSON.stringify({ winner, cash, own, minutes, ways, home, text });
      assert.ok(sub.length >= 1 && sub.length <= 4, where);
      assert.ok((text.match(/대신/g) || []).length <= 1, where);
      assert.doesNotMatch(say + text, /undefined|NaN|null|false|  |\.\.|,\.|-\d/, where);
      assert.ok(sub.every(x => /^\S.*요\.$/.test(x)), where);
      assert.ok(!text.includes('나가는 돈이') || /는 나가는 돈이|^나가는 돈이 같아요/.test(text), where);              // '돈이'는 'A는' 바로 뒤에서만. '대신 나가는 돈이'는 어색함
      const same = !cash && !own && !minutes, named = (body.match(/[AB]는 /g) || []).length;
      assert.equal(named, same ? (body.includes('환승') ? 1 : 0) : /[AB]가/.test(say) ? 0 : 1, where);
      assert.equal(body.includes('환승'), minutes !== null && ways.A !== undefined && ways.A !== ways.B, where);
      assert.equal(text.includes('출근하는 날'), home && !!minutes, where);
      n += 1;
    }
  assert.ok(n > 1500, String(n));
});

test('transferText', () => {
  assert.equal(calc.transferText(0), '환승 0번');          // '1번'과 너비가 같아 목록에서 줄이 맞음
  assert.equal(calc.transferText(2), '환승 2번');
});

test('my standard: how much cheaper the rent must be', () => {
  const ctx = { days: 22, hourly: 1.875, timeValue: 50, savingRate: 3.5 };
  const m = calc.myStandard(ctx);
  near(m.far, 6.875, 1e-9);                                          // 왕복 20분 × 22일 = 7.33시간 × 시급 1.875 × 50%
  near(m.deposit, 2.4675, 1e-9);                                     // 1,000 × 3.5% ÷ 12 × (1 − 15.4%)
  assert.deepEqual(calc.standardText(ctx), ['편도 10분 멀어지면 월세가 6.9만원 싸야 본전', '보증금 1,000만원 늘면 월세가 2.5만원 싸야 본전']);
});

test('my standard really breaks even in the comparison', () => {
  for (const timeValue of [30, 50, 100]) {
    const ctx = { days: 20, hourly: 2.3, timeValue, savingRate: 2.9 }, m = calc.myStandard(ctx), here = { ...B, loanAmount: 0 };
    const total = x => calc.calcListing({ ...here, ...x }, ctx).total;
    near(total({ commuteMin: here.commuteMin + 10, rent: here.rent - m.far }), total({}), 1e-9);
    near(total({ deposit: here.deposit + 1000, rent: here.rent - m.deposit }), total({}), 1e-9);
  }
});

test('my standard leaves out what costs nothing', () => {
  const ctx = { days: 22, hourly: 1.875, timeValue: 50, savingRate: 3.5 };
  assert.deepEqual(calc.standardText({ ...ctx, timeValue: 0 }), ['보증금 1,000만원 늘면 월세가 2.5만원 싸야 본전']);
  assert.deepEqual(calc.standardText({ ...ctx, savingRate: 0 }), ['편도 10분 멀어지면 월세가 6.9만원 싸야 본전']);
  assert.deepEqual(calc.standardText({ ...ctx, hourly: 0, savingRate: 0 }), []);
});

/* ── 재택근무: 시급은 월 근무일로, 통근은 월 출근일로 ── */
test('commuteDays: blank means every working day, 0 means fully remote', () => {
  assert.equal(calc.commuteDays(22, ''), 22);
  assert.equal(calc.commuteDays(22, 13), 13);
  assert.equal(calc.commuteDays(22, 0), 0);        // 0 은 빈칸이 아님: 한 번도 안 나감
  assert.equal(calc.commuteDays(10, 17), 10);      // 일하는 날보다 많이 나갈 수는 없음
  assert.equal(calc.commuteDays(22, 22), 22);
});

test('homeDays: days a week to days a month', () => {
  assert.deepEqual([1, 2, 3, 4, 5].map(calc.homeDays), [4, 9, 13, 17, 22]);
});

test('working from home: fewer trips, same hourly wage', () => {
  // 월세 63만·28분·1,550원과 52만·59분·3,200원. 덜 나갈수록 먼 집이 나아지고, 한 달 5일이면 뒤집힘
  const near1 = { deposit: 1000, loanAmount: 0, loanRate: 0, rent: 63, mgmt: 0, util: 0, commuteMin: 28, area: 0 }, far = { ...near1, rent: 52, commuteMin: 59 };
  const hourly = calc.hourlyWage({ mode: 'income', income: 330, hours: 8, days: 22 });
  const nearWins = go => {                          // 가까운 집이 몇 만원 덜 드는지 (반올림 전)
    const ctx = { ...ctx50, hourly, days: calc.commuteDays(22, go) }, total = (x, won) => calc.calcListing({ ...x, fare: calc.monthlyFare(won, ctx.days) }, ctx).total;
    return total(far, 3200) - total(near1, 1550);
  };
  near(nearWins(''), 17.61); near(nearWins(13), 5.89); near(nearWins(9), 0.72); near(nearWins(5), -4.56);
});

test('fully remote: the commute is left out of the answer', () => {
  const ctx = { ...ctx50, days: 0 }, x = { deposit: 0, loanAmount: 0, loanRate: 0, rent: 50, mgmt: 0, util: 0, commuteMin: 20, fare: 0, area: 0 };
  const cmp = calc.compareListings(calc.calcListing(x, ctx), calc.calcListing({ ...x, rent: 60, commuteMin: 50 }, ctx));
  assert.equal(cmp.minutes, null);
  assert.deepEqual(calc.resultText(cmp, true, { A: 1, B: 0 }), { say: 'A가 월 10만원 유리해요', sub: ['나가는 돈은 월 10만원 적어요.'] });
});

test('resultText: some days at home, so not every day', () => {
  assert.equal(sub({}, {}, null, true), '출근하는 날 출퇴근이 1시간 2분 덜 걸려요. 대신 나가는 돈은 월 3.7만원 많아요.');
  assert.equal(sub({ cash: 10 }, {}, null, true), '나가는 돈은 월 10만원 적고, 출근하는 날 출퇴근도 1시간 2분 덜 걸려요.');
  assert.equal(sub({ cash: 10, minutes: -40 }, {}, null, true), '나가는 돈은 월 10만원 적어요. 대신 출근하는 날 출퇴근이 40분 더 걸려요.');
});

test('soloText: what leaves the account comes first, the rest is an estimate', () => {
  const say = (interest, time) => calc.soloText('B', 72.3, 109.1, { interest, time });
  assert.deepEqual(say(true, true), { say: 'B는 월 72.3만원 나가요', sub: ['보증금 이자와 출퇴근 시간까지 더하면 109.1만원이에요.'] });
  assert.deepEqual(say(true, false).sub, ['보증금 이자까지 더하면 109.1만원이에요.']);
  assert.deepEqual(say(false, true).sub, ['출퇴근 시간까지 더하면 109.1만원이에요.']);
  assert.deepEqual(say(false, false).sub, []);
});

test('basisText: what an hour of commuting was counted as', () => {
  assert.equal(calc.basisText(ctx50), '출퇴근 1시간을 9,375원으로 계산했어요.');
  for (const none of [{ timeValue: 0 }, { days: 0 }, { hourly: 0 }]) assert.equal(calc.basisText({ ...ctx50, ...none }), '');      // 시간을 돈으로 안 셌으면 말하지 않음
});
