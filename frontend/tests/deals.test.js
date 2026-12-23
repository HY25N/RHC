// rhc_calc.js 거래 거르기 테스트: 신규/갱신 버튼, 면적 목록 (Node 기본 테스트, 설치할 패키지 없음)
// 실행: 저장소 맨 위에서  node --test "frontend/tests/*.test.js"

const test = require('node:test');
const assert = require('node:assert/strict');
const calc = require('../rhc_calc.js');

// 가짜 거래 (서버 /deals 처럼 최신순). area 는 전용 면적, kind 는 계약 구분
const d = (area, kind, deposit = 1000) => ({ exclusive_area: area, contract_type: kind, deposit });

// 59㎡: 갱신(최신) → 신규 → 갱신 / 84㎡: 신규만 / 102㎡: 갱신만 / 120㎡: 계약 구분 빈칸만
const DEALS = [d(59.2, '갱신', 1), d(84.9, '신규', 2), d(59.4, '신규', 3), d(102, '갱신', 4), d(59.0, '갱신', 5), d(120, '', 6), d(84.6, '', 7)];
const OLD_DB = [d(59.2, ''), d(84.9, ''), d(59.4, '')];    // 다시 수집하기 전 DB: 전부 빈칸

test('areaKey groups by 1㎡', () => {
  assert.equal(calc.areaKey(d(84.6, '')), 85);
  assert.equal(calc.areaKey(d(59.4, '')), 59);
});

test('hasContractInfo: true if any 신규/갱신, false for old DB', () => {
  assert.equal(calc.hasContractInfo(DEALS), true);
  assert.equal(calc.hasContractInfo(OLD_DB), false);
  assert.equal(calc.hasContractInfo([]), false);
});

test('otherKind swaps', () => {
  assert.equal(calc.otherKind('신규'), '갱신');
  assert.equal(calc.otherKind('갱신'), '신규');
});

test('dealsFor keeps order and filters by area and kind', () => {
  assert.deepEqual(calc.dealsFor(DEALS, 59, '갱신').map(x => x.deposit), [1, 5]);
  assert.deepEqual(calc.dealsFor(DEALS, 59, '신규').map(x => x.deposit), [3]);
  assert.deepEqual(calc.dealsFor(DEALS, 85, '신규').map(x => x.deposit), [2]);      // 빈칸(7)은 빠짐
  assert.deepEqual(calc.dealsFor(OLD_DB, 59, null).map(x => x.deposit), [1000, 1000]);   // kind null = 그 면적 전부
});

test('areaCounts counts 신규·갱신·전체 per area', () => {
  const c = calc.areaCounts(DEALS);
  assert.deepEqual(c[59], { 신규: 1, 갱신: 2, 전체: 3 });
  assert.deepEqual(c[85], { 신규: 1, 갱신: 0, 전체: 2 });
  assert.deepEqual(c[120], { 신규: 0, 갱신: 0, 전체: 1 });
});

test('areaList: sorted; areas with only blank deals hidden when info exists', () => {
  assert.deepEqual(calc.areaList(DEALS), [59, 85, 102]);              // 120㎡ 은 빈칸뿐이라 숨김
  assert.deepEqual(calc.areaList(OLD_DB), [59, 85]);                  // 옛 DB 는 전부 보여 줌
});

test('startPick: 신규 first, area of latest 신규', () => {
  assert.deepEqual(calc.startPick(DEALS), { kind: '신규', area: 85 });  // 최신 거래(59㎡ 갱신)가 아니라 최신 신규
});

test('startPick: building with only 갱신 starts with 갱신', () => {
  assert.deepEqual(calc.startPick([d(102, '갱신'), d(84, '갱신')]), { kind: '갱신', area: 102 });
});

test('startPick: old DB has no kind, latest area', () => {
  assert.deepEqual(calc.startPick(OLD_DB), { kind: null, area: 59 });
  assert.deepEqual(calc.startPick([]), { kind: null, area: null });
});

test('kindForArea keeps kind if present, else switches, else keeps', () => {
  assert.equal(calc.kindForArea(DEALS, 59, '신규'), '신규');
  assert.equal(calc.kindForArea(DEALS, 102, '신규'), '갱신');         // 102㎡ 은 갱신뿐 → 자동 전환
  assert.equal(calc.kindForArea(DEALS, 85, '갱신'), '신규');
  assert.equal(calc.kindForArea(OLD_DB, 59, null), null);             // 옛 DB 는 그대로 null
});

/* ── 건물 이름과 계약 시기 표시 ── */
const b = building_name => ({ dong: '화곡동', jibun: '70-2', building_name });

test('buildingLabel: name that is only a jibun or a dot → 동 + 지번', () => {
  for (const name of ['(70-2)', '70-2', '(1392)', '(산12-3)', '.', ' ', ''])
    assert.equal(calc.buildingLabel(b(name)), '화곡동 70-2', name);
});

test('buildingLabel: real names stay as they are', () => {
  for (const name of ['현대빌라', '현대빌라(70-2)', '우성 1차', '101동', '산호', 'LG', '(주)동산'])
    assert.equal(calc.buildingLabel(b(name)), name);
});

test('monthsAgoText: calendar months, across years', () => {
  const today = new Date(2026, 11, 22);                               // 2026-12-22 (달은 0부터)
  assert.equal(calc.monthsAgoText(2026, 12, today), '이번 달');
  assert.equal(calc.monthsAgoText(2026, 11, today), '1개월 전');
  assert.equal(calc.monthsAgoText(2026, 5, today), '7개월 전');
  assert.equal(calc.monthsAgoText(2025, 12, new Date(2026, 0, 3)), '1개월 전');   // 작년 12월을 1월에
  assert.equal(calc.monthsAgoText(2027, 1, today), '이번 달');         // PC 날짜가 늦어도 '-1개월 전'이 나오지 않게
});

/* ── 집 주소로 위치 찾기 ── */
test('hasNumber: address row only when the query has a number', () => {
  for (const q of ['화곡동 70-2', '화곡로 100', '래미안2차']) assert.equal(calc.hasNumber(q), true, q);
  for (const q of ['래미안', '화곡동', '', '제일 빌라']) assert.equal(calc.hasNumber(q), false, q);
});

test('dealLeftovers: inputs still holding the deal values', () => {
  const deal = { deposit: 12000, monthly_rent: 0, exclusive_area: 84.9 };
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '12000', area: '85', rent: '0' }), ['deposit', 'area', 'rent']);
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '5000', area: '85', rent: '0' }), ['area', 'rent']);   // 보증금을 고쳤으면 남김
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '', area: '', rent: '' }), []);                       // 전세(월세 0)와 빈칸은 다름
  assert.deepEqual(calc.dealLeftovers(null, { deposit: '12000', area: '85', rent: '0' }), []);               // 거래로 채운 적 없음
});

/* ── 지도 우클릭으로 고르기 ── */
// 가짜 카카오 지번 주소 (좌표 → 주소 결과의 address 칸)
const kakao = (sido, gu, dong, main, sub = '', mountain = 'N') => ({
  address_name: `${sido} ${gu} ${dong} ${mountain === 'Y' ? '산 ' : ''}${main}${sub && '-' + sub}`,
  region_1depth_name: sido, region_2depth_name: gu, region_3depth_name: dong,
  main_address_no: main, sub_address_no: sub, mountain_yn: mountain,
});

test('lotOf: same shape as deal data, Seoul only', () => {
  assert.deepEqual(calc.lotOf(kakao('서울', '종로구', '홍파동', '199')), { gu_name: '종로구', dong: '홍파동', jibun: '199' });
  assert.equal(calc.lotOf(kakao('서울', '강서구', '화곡동', '980', '16')).jibun, '980-16');
  assert.equal(calc.lotOf(kakao('서울', '강서구', '화곡동', '172', '4', 'Y')).jibun, '산172-4');
  assert.equal(calc.lotOf(kakao('인천', '중구', '신흥동1가', '10')), null);     // 서울에도 중구가 있음 → 시 이름까지 봄
  assert.equal(calc.lotOf(kakao('서울', '종로구', '홍파동', '')), null);        // 번지를 모름
});

test('sameLot: exact lot only', () => {
  const lot = { gu_name: '강서구', dong: '화곡동', jibun: '70-2' };
  const b = (gu_name, dong, jibun) => ({ gu_name, dong, jibun, building_name: '현대빌라' });
  assert.equal(calc.sameLot(b('강서구', '화곡동', '70-2'), lot), true);
  for (const x of [b('강서구', '화곡동', '70-24'), b('강서구', '화곡동', '370-2'), b('강서구', '등촌동', '70-2'), b('양천구', '화곡동', '70-2')])
    assert.equal(calc.sameLot(x, lot), false, `${x.gu_name} ${x.dong} ${x.jibun}`);
});

test('placeFromAddress: clicked spot with short name, capital area only', () => {
  assert.deepEqual(calc.placeFromAddress(kakao('서울', '종로구', '홍파동', '199'), 37.57, 126.96), {
    name: '홍파동 199', address: '서울 종로구 홍파동 199', latitude: 37.57, longitude: 126.96,
    lot: { gu_name: '종로구', dong: '홍파동', jibun: '199' },
  });
  assert.equal(calc.placeFromAddress(kakao('경기', '고양시 덕양구', '북한동', '1', '1', 'Y'), 37.6, 126.9).name, '북한동 산 1-1');
  assert.equal(calc.placeFromAddress(kakao('경기', '성남시 분당구', '백현동', '532', '1'), 37.3, 127.1).lot, null);   // 서울 밖: 실거래 자료 없음
  assert.equal(calc.placeFromAddress(kakao('인천', '남동구', '구월동', '1138'), 37.4, 126.7).name, '구월동 1138');
  assert.equal(calc.placeFromAddress(kakao('부산', '연제구', '연산동', '1000'), 35.1, 129.0), null);                  // 수도권 밖
});

test('listedDeals: drops deals in areas the list does not show', () => {
  assert.deepEqual(calc.listedDeals(DEALS).map(x => x.deposit), [1, 2, 3, 4, 5, 7]);   // 빈칸뿐인 120㎡(6)만 빠짐
  assert.equal(calc.listedDeals(OLD_DB).length, 3);                                    // 옛 DB 는 그대로
});

/* ── 전세/월세 버튼 ── */
// 가짜 거래 (최신순). 서버 /deals 는 유형 deal_type 을 같이 줌
const t = (area, type, kind) => ({ exclusive_area: area, deal_type: type, contract_type: kind });
const BOTH = [t(59, '월세', '갱신'), t(59, '월세', '신규'), t(84, '전세', '갱신'), t(84, '월세', '신규')];
const RENT_ONLY = [t(59, '월세', '신규')];

test('otherType swaps', () => {
  assert.equal(calc.otherType('전세'), '월세');
  assert.equal(calc.otherType('월세'), '전세');
});

test('startType: follows the other listing, else the latest 신규 deal', () => {
  assert.equal(calc.startType(BOTH, '전세'), '전세');                     // 다른 매물과 같게 (갱신뿐이어도)
  assert.equal(calc.startType(RENT_ONLY, '전세'), '월세');                // 이 건물에 없으면 있는 유형
  assert.equal(calc.startType(BOTH, null), '월세');                       // 다른 매물이 비었으면 최신 신규의 유형
  assert.equal(calc.startType([t(59, '전세', '갱신')], null), '전세');
});

test('typeNote: says why the type differs from usual', () => {
  assert.equal(calc.typeNote(BOTH, '전세', '매물 A'), '매물 A와 같은 전세');
  assert.equal(calc.typeNote(BOTH, '월세', '매물 A'), '');                 // 원래도 월세
  assert.equal(calc.typeNote(RENT_ONLY, '전세', '매물 B'), '전세가 없어 월세');
  assert.equal(calc.typeNote(BOTH, null, '매물 A'), '');
});

test('kindForArea: picks a kind that exists, null when only blank deals', () => {
  assert.equal(calc.kindForArea([t(84, '전세', '갱신')], 84, '신규'), '갱신');
  assert.equal(calc.kindForArea([t(59, '전세', '')], 59, '신규'), null);
  assert.equal(calc.kindForArea(BOTH, 59, null), '신규');
});
