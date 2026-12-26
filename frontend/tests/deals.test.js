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

test('dealText: the chosen deal in one line', () => {
  const deal = { deal_year: 2026, deal_month: 12, deal_day: 3, deposit: 80000, monthly_rent: 200, floor: 1 };
  assert.equal(calc.dealText(deal), '2026.12.3 · 80,000 / 200 · 1층');
  assert.equal(calc.dealText({ ...deal, monthly_rent: 0, floor: -1 }), '2026.12.3 · 전세 80,000 · -1층');
});

/* ── 집 주소로 위치 찾기 ── */
test('hasNumber: address row only when the query has a number', () => {
  for (const q of ['화곡동 70-2', '화곡로 100', '래미안2차']) assert.equal(calc.hasNumber(q), true, q);
  for (const q of ['래미안', '화곡동', '', '제일 빌라']) assert.equal(calc.hasNumber(q), false, q);
});

test('dealLeftovers: inputs still holding the deal values', () => {
  const deal = { deposit: 12000, monthly_rent: 0 };
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '12000', rent: '0' }), ['deposit', 'rent']);
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '5000', rent: '0' }), ['rent']);        // 보증금을 고쳤으면 남김
  assert.deepEqual(calc.dealLeftovers(deal, { deposit: '', rent: '' }), []);                   // 전세(월세 0)와 빈칸은 다름
  assert.deepEqual(calc.dealLeftovers(null, { deposit: '12000', rent: '0' }), []);             // 거래로 채운 적 없음
});

/* ── 지도 우클릭으로 고르기 ── */
test('shortSido: same names as the region table', () => {
  assert.equal(calc.shortSido('전북특별자치도 전주시 완산구 서노송동 568-1'), '전북 전주시 완산구 서노송동 568-1');
  assert.equal(calc.shortSido('세종특별자치시 보람동 718'), '세종 보람동 718');
  assert.equal(calc.shortSido('전남광주통합특별시 서구 치평동 1200'), '전남광주 서구 치평동 1200');
  assert.equal(calc.shortSido('대전충남통합특별시 서구'), '대전충남 서구');          // 앞으로 합쳐질 곳이 또 생겨도 됨
  assert.equal(calc.shortSido('서울 종로구 홍파동 199'), '서울 종로구 홍파동 199');
});

// 가짜 카카오 지번 주소 (좌표 → 주소 결과의 address 칸). 세종은 시·군·구 칸에 '세종시'가 오지만 주소 글자에는 없음
const kakao = (sido, gu, dong, main, sub = '', mountain = 'N') => ({
  address_name: `${sido} ${gu === '세종시' ? '' : gu + ' '}${dong} ${mountain === 'Y' ? '산 ' : ''}${main}${sub && '-' + sub}`,
  region_1depth_name: sido, region_2depth_name: gu, region_3depth_name: dong,
  main_address_no: main, sub_address_no: sub, mountain_yn: mountain,
});

test('lotOf: same shape as deal data', () => {
  assert.deepEqual(calc.lotOf(kakao('서울', '종로구', '홍파동', '199')), { region: '서울 종로구', dong: '홍파동', jibun: '199' });
  assert.equal(calc.lotOf(kakao('서울', '강서구', '화곡동', '980', '16')).jibun, '980-16');
  assert.equal(calc.lotOf(kakao('서울', '강서구', '화곡동', '172', '4', 'Y')).jibun, '산172-4');
  assert.deepEqual(calc.lotOf(kakao('경기', '가평군', '가평읍 읍내리', '481')), { region: '경기 가평군', dong: '가평읍 읍내리', jibun: '481' });
  assert.deepEqual(calc.lotOf(kakao('세종특별자치시', '세종시', '보람동', '718')), { region: '세종', dong: '보람동', jibun: '718' });
  assert.deepEqual(calc.lotOf(kakao('전북특별자치도', '전주시 완산구', '서노송동', '568', '1')), { region: '전북 전주시 완산구', dong: '서노송동', jibun: '568-1' });
  assert.equal(calc.lotOf(kakao('서울', '종로구', '홍파동', '')), null);        // 번지를 모름
});

test('sameLot: exact lot only', () => {
  const lot = { region: '서울 강서구', dong: '화곡동', jibun: '70-2' };
  const b = (region, dong, jibun) => ({ region, dong, jibun, building_name: '현대빌라' });
  assert.equal(calc.sameLot(b('서울 강서구', '화곡동', '70-2'), lot), true);
  for (const x of [b('서울 강서구', '화곡동', '70-24'), b('서울 강서구', '화곡동', '370-2'), b('서울 강서구', '등촌동', '70-2'),
    b('서울 양천구', '화곡동', '70-2'), b('부산 강서구', '화곡동', '70-2')])   // 이름이 같은 구가 여러 도시에 있음 → 시·도까지 봄
    assert.equal(calc.sameLot(x, lot), false, `${x.region} ${x.dong} ${x.jibun}`);
});

test('placeFromAddress: clicked spot with short name', () => {
  assert.deepEqual(calc.placeFromAddress(kakao('서울', '종로구', '홍파동', '199'), 37.57, 126.96), {
    name: '홍파동 199', address: '서울 종로구 홍파동 199', latitude: 37.57, longitude: 126.96,
    lot: { region: '서울 종로구', dong: '홍파동', jibun: '199' },
  });
  const mountain = calc.placeFromAddress(kakao('경기', '고양시 덕양구', '북한동', '1', '1', 'Y'), 37.6, 126.9);
  assert.deepEqual([mountain.name, mountain.lot.region, mountain.lot.jibun], ['북한동 산 1-1', '경기 고양시 덕양구', '산1-1']);
  const sejong = calc.placeFromAddress(kakao('세종특별자치시', '세종시', '보람동', '718'), 36.48, 127.29);
  assert.deepEqual([sejong.name, sejong.address], ['보람동 718', '세종 보람동 718']);          // 화면에 보이는 주소도 짧은 이름
});

/* ── 지역 세 칸 (시·도 → 시·군·구 → 구) ── */
const REGIONS = [['11680', '서울', '강남구'], ['11110', '서울', '종로구'], ['41131', '경기', '성남시 수정구'], ['41135', '경기', '성남시 분당구'],
  ['41360', '경기', '남양주시'], ['41570', '경기', '김포시'], ['41630', '경기', '양주시'], ['41820', '경기', '가평군'], ['28710', '인천', '강화군'], ['28125', '인천', '제물포구'],
  ['36110', '세종', ''], ['50110', '제주', '제주시'], ['50130', '제주', '서귀포시']]
  .map(([code, sido, name]) => ({ code, sido, name }));

test('regionNames: what each box shows', () => {
  assert.deepEqual(calc.regionNames(REGIONS), ['서울', '경기', '인천', '세종', '제주']);    // 표에 적힌 순서 그대로
  assert.deepEqual(calc.regionNames(REGIONS, '세종'), []);                                   // 시·군·구가 없음 → 둘째 칸도 꺼짐
  assert.deepEqual(calc.regionNames(REGIONS, '경기'), ['가평군', '김포시', '남양주시', '성남시', '양주시']);   // 가나다순, 성남시는 한 번만
  assert.deepEqual(calc.regionNames(REGIONS, '경기', '성남시'), ['분당구', '수정구']);
  assert.deepEqual(calc.regionNames(REGIONS, '경기', '김포시'), []);                         // 구가 없는 시 → 셋째 칸은 꺼짐
  assert.deepEqual(calc.regionNames(REGIONS, '서울', '강남구'), []);
  assert.deepEqual(calc.regionNames([]), []);                                                // 목록을 못 받음
});

test('regionCode: code for the picked boxes, first digits when several places', () => {
  assert.equal(calc.regionCode(REGIONS, '', '', ''), '');                                    // 전체
  assert.equal(calc.regionCode(REGIONS, '경기', '', ''), '41');
  assert.equal(calc.regionCode(REGIONS, '인천', '', ''), '28');
  assert.equal(calc.regionCode(REGIONS, '세종', '', ''), '36110');
  assert.equal(calc.regionCode(REGIONS, '제주', '', ''), '501');
  assert.equal(calc.regionCode(REGIONS, '경기', '성남시', ''), '4113');                      // 성남시 전체
  assert.equal(calc.regionCode(REGIONS, '경기', '성남시', '분당구'), '41135');
  assert.equal(calc.regionCode(REGIONS, '경기', '김포시', ''), '41570');
  assert.equal(calc.regionCode(REGIONS, '경기', '양주시', ''), '41630');                      // '남양주시'와 헷갈리지 않음
  assert.equal(calc.regionCode(REGIONS, '서울', '강남구', ''), '11680');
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

/* ── 직장 찾기의 기준 위치 ── */
test('regionLevel: whole province, whole city, one district', () => {
  assert.equal(calc.regionLevel('경북', ''), 12);
  assert.equal(calc.regionLevel('제주', ''), 11);
  assert.equal(calc.regionLevel('부산', ''), 10);
  assert.equal(calc.regionLevel('세종', ''), 8);                    // 세종은 시·군·구가 없음
  assert.equal(calc.regionLevel('경북', '포항시'), 8);
});

test('workplaceNear: home first, then picked region, then map center', () => {
  const at = (latitude, longitude) => ({ latitude, longitude });
  const A = { building_name: '가', ...at(37.36, 127.1) }, B = { building_name: '나', ...at(37.5, 126.9) }, center = at(37.57, 126.98);
  const point = c => ({ near: at(c.latitude, c.longitude) });                                 // 건물 이름 같은 것은 보내지 않음
  assert.deepEqual(calc.workplaceNear([A, B], ['11680', '41'], center), point(A));            // 매물이 둘이면 A
  assert.deepEqual(calc.workplaceNear([{ building_name: '위치를 못 찾은 집' }, B], ['11680', ''], center), point(B));
  assert.deepEqual(calc.workplaceNear([null, null], ['', '4113'], center), { region_code: '4113' });
  assert.deepEqual(calc.workplaceNear([null, null], ['', ''], center), point(center));
  assert.deepEqual(calc.workplaceNear([null, null], ['', ''], null), {});                     // 지도를 못 불러옴
  for (const c of [at(39.5, 127), at(32.9, 127), at(37, 123.9), at(37, 132.1)])
    assert.deepEqual(calc.workplaceNear([null, null], ['', ''], c), {});                      // 우리나라 밖: 서버가 거절하므로 안 보냄
});
