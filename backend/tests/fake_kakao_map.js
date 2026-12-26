// 화면 시험(test_screen.py)용 가짜 카카오 지도. 이름표와 선 놓기, 옮기기와 확대, 우클릭, 주소 찾기만 흉내 냄 (키와 인터넷 없이 시험하려고)
window.kakao = (() => {
  const lines = new Set();                                // 지금 지도에 그려진 선
  const listeners = {};

  class LatLng {
    constructor(lat, lng) { this.lat = lat; this.lng = lng; }
    getLat() { return this.lat; }
    getLng() { return this.lng; }
  }
  class LatLngBounds { extend() {} }

  class Map {
    constructor(box, { center, level }) {
      this.box = box;
      this.center = center;
      this.level = level;
      box.style.position = 'relative';                    // 진짜 카카오 지도도 이렇게 바꿔서, 자리가 모자라면 옆 칸 위에 그려짐
      box.style.overflow = 'hidden';
      box.style.background = '#dfe8df';
      box.addEventListener('contextmenu', e => listeners.rightclick({ latLng: center, point: { x: e.offsetX, y: e.offsetY } }));
    }
    getCenter() { return this.center; }
    getLevel() { return this.level; }
    setCenter(center) { this.center = center; }
    setBounds() {}
    setLevel(level) { this.level = level; }
    relayout() {}
  }
  class CustomOverlay {                                   // 이름표: 자리는 맞추지 않고 지도 칸 안에 차례로 놓음
    constructor({ content }) { this.content = content; content.style.display = 'inline-block'; }
    setMap(map) { map ? map.box.append(this.content) : this.content.remove(); }
  }
  class Polyline {
    constructor() { lines.add(this); }
    setMap() { lines.delete(this); }                      // 화면은 선을 지울 때만 부름 (setMap(null))
  }

  const Status = { OK: 'OK', ZERO_RESULT: 'ZERO_RESULT', ERROR: 'ERROR' };
  const fake = {
    lines,
    // 어디를 눌러도 나오는 번지. 처음은 '하늘아파트'가 있는 곳이고, 시험에서 kakao.spot 을 바꿀 수 있음
    spot: { address_name: '서울 종로구 무악동 89', region_1depth_name: '서울', region_2depth_name: '종로구',
      region_3depth_name: '무악동', mountain_yn: 'N', main_address_no: '89', sub_address_no: '' },
    // 지역 이름 → 한가운데. 시험에서 kakao.waiting = [] 로 두면 답을 거기에 모아 두고, 나중에 하나씩 보낼 수 있음
    centers: { 부산: [35.18, 129.07], 경북: [36.57, 128.5], 제주: [33.48, 126.49], 세종: [36.48, 127.28], '경기 성남시': [37.42, 127.12], 대구: [35.87, 128.6] },
    waiting: null,
  };
  class Geocoder {
    coord2Address(lng, lat, done) { setTimeout(() => done([{ address: fake.spot }], Status.OK)); }
    addressSearch(name, done) {
      const c = fake.centers[name];
      const answer = () => c ? done([{ y: String(c[0]), x: String(c[1]) }], Status.OK) : done([], Status.ZERO_RESULT);
      fake.waiting ? fake.waiting.push(answer) : setTimeout(answer);
    }
  }
  const event = { addListener: (map, type, listener) => { listeners[type] = listener; } };
  fake.maps = { LatLng, LatLngBounds, Map, CustomOverlay, Polyline, event, services: { Geocoder, Status } };
  return fake;
})();
