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
  assert.equal(calc.estimateCommute(8.7, 'nope'), 45);   // 모르는 수단 → 대중교통
  assert.equal(calc.estimateCommute(2, 'walk'), 30);
});

test('distance between two points', () => {
  near(calc.distanceKm(37.5666, 126.9784, 37.5666, 126.9784), 0, 1e-9);
  near(calc.distanceKm(37.0, 127.0, 38.0, 127.0), 111.19, 0.01);   // 위도 1도 ≈ 111.19km
});

test('old formula keeps v1.0 numbers', () => {
  const ctx = { days: 22, hourly: 330 / 176 };
  const a = calc.calcListing(A, ctx), b = calc.calcListing(B, ctx);
  near(a.total, 142.646);
  near(b.total, 108.875);
  near(a.commuteHours, 19.8, 1e-9);
  assert.equal(a.base, 70);
  assert.equal(a.vals.length, 5);
});

test('fmt uses korean digits and one decimal', () => {
  assert.equal(calc.fmt(1234.56), '1,234.6');
  assert.equal(calc.fmt(5), '5');
});
