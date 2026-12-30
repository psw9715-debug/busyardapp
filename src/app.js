import { YARD as YARD_NEW } from './yard-data.js?v=202612310627';
import { YARD_OLD } from './yard-old-data.js?v=202612310627';
import { BUILD } from './build.js?v=202612310627';
import { toKoreanSino, announceText } from './plate.js?v=202612310627';
import { WALK_ORDER } from './walk-order.js?v=202612310627';
import { createVoice, isSupported, beep, speak, speakDigit, digitSpeaking, primeAudio } from './voice.js?v=202612310627';
import {
  loadSession, setEntry, countFilled, workDate, clearSession, dropSession,
  saveLog, listLogs, readLog, deleteLog, restoreLog, mergeLegacyRound2,
  countRound, ROUNDS, upgradeSession, onSave, deleteLogs,
} from './store.js?v=202612310627';
import { createSync, getToken, setToken } from './sync.js?v=202612310627';
import { findStatus, resultSpeech, pendingList } from './result.js?v=202612310627';
import { markFirst } from './patrol-log.js?v=202612310627';
import { findDuplicates, dupKey } from './dupes.js?v=202612310627';

// ---------------------------------------------------------------- 상태

// 차고지는 둘이다. 바꾸면 판도 커서도 따로 간다(저장 키에 차고지가 들어 있다).
// 바꿀 때는 화면을 다시 열어 처음부터 그 차고지로 세운다 — 반쯤 갈아 끼우다 어긋나지 않게.
const YARD = localStorage.getItem('busyard:yard') === 'old' ? YARD_OLD : YARD_NEW;
const OLD_YARD = YARD.id === 'old';

const spots = YARD.cells.filter((c) => c.kind === 'spot').sort((a, b) => a.spot - b.spot);
const ALL = spots.length;
// 걷는 순서에 든 자리 수. 그 뒤 번호는 예비 칸 — 눌러서 손으로만 적는다.
const TOTAL = spots.filter((c) => !c.extra).length;

// 걷는 차례는 자리 번호와 다르다. 신차고지 쉼터 셋은 눈앞에 나란히 있는데 번호가
// 21·132·133 으로 떨어져 있고, 구차고지는 인쇄 시트에 적힌 차례가 따로 있다.
// 순서표가 정하는 것은 **걷는 차례뿐**이다 — 자리 번호도, 엑셀 칸 짝짓기도 그대로다.
const ROUTE = spots.filter((c) => !c.extra)
  .map((c) => ({ spot: c.spot, at: (WALK_ORDER[YARD.id] || {})[c.spot] ?? c.spot }))
  .sort((a, b) => a.at - b.at)
  .map((c) => c.spot);
const AT = new Map(ROUTE.map((n, i) => [n, i]));   // 자리 번호 -> 몇 번째로 걷나
const FIRST = ROUTE[0];
const LAST = ROUTE[ROUTE.length - 1];
const onRoute = (n) => AT.has(Number(n));
const stepOf = (n) => (AT.has(n) ? AT.get(n) : -1);
const spotAt = (i) => ROUTE[Math.max(0, Math.min(i, ROUTE.length - 1))];
const nextOf = (n) => (AT.has(n) ? spotAt(AT.get(n) + 1) : FIRST);
const prevOf = (n) => (AT.has(n) ? spotAt(AT.get(n) - 1) : FIRST);

const routeFilled = () => Object.keys(session.entries).filter(onRoute).length;
const SPOT = new Map(spots.map((c) => [c.spot, c]));
const SPOT_BY_XL = Object.fromEntries(spots.map((c) => [c.xl, c.spot]));

/** 순회 순번 -> 엑셀에 적힌 이름 ("B5-10", "1-3-1") */
const spotName = (n) => (SPOT.get(n) ? SPOT.get(n).label : String(n));

// 구차고지는 적힌 이름과 부르는 이름이 다르다. 구두로 "1차고지 3열" 이라고 하므로
// 화면과 음성 모두 그렇게 부른다.
const ZONE = {
  '1-1': '1차고지 1열', '1-2': '1차고지 2열', '1-3': '1차고지 3열',
  '2-1': '2차고지 1열', '2-2': '2차고지 2열', '2-3': '2차고지 3열',
  '조': '조신병', '한노': '한노', '예비': '예비',
};

/** 자리가 속한 구역의 부르는 이름 ("1차고지 3열", "B5") */
function spotZone(n) {
  const label = spotName(n);
  const zone = label.slice(0, label.lastIndexOf('-'));
  return ZONE[zone] || zone;
}

// ★ [2026-11-01] 귀로 듣는 구역 이름을 **짧게** 한다.
//   구차고지는 걷는 길이 1열↔2열 지그재그라 89자리를 도는 동안 구역이 **51번** 바뀐다.
//   그때마다 "1차고지 3열 구역"(9음절)을 말하니, 에어팟에서는 말 한 마디 시작할 때마다
//   붙는 연결 시간까지 쌓여 숫자를 다다다닥 넣는 속도를 못 따라왔다.
//   '1차고지' 는 같은 차고지 안에서 계속 되풀이되는 말이다 — 바뀌는 열만 읽으면 된다.
//   차고지 자체가 넘어갈 때(1차고지→2차고지)는 그때만 온전히 읽는다.
let 말한앞머리 = null;        // 방금 읽어 준 구역의 앞머리 ("1차고지")

/** 귀로 들려줄 구역 이름. 앞머리가 같으면 뒤쪽만 ("1차고지 3열" -> "3열") */
function 짧은구역(n) {
  const 온전 = spotZone(n);
  const 칸 = String(온전).split(' ');
  if (칸.length < 2) { 말한앞머리 = null; return 온전; }
  const 짧게 = 칸[0] === 말한앞머리;
  말한앞머리 = 칸[0];
  return 짧게 ? 칸.slice(1).join(' ') : 온전;
}

/** 귀로 들려줄 자리 이름. 구역 이름은 이미 센 것을 받아 쓴다 ("3열 12번") */
function 짧은자리(n, 구역) {
  const label = spotName(n);
  const num = label.slice(label.lastIndexOf('-') + 1);
  return OLD_YARD ? `${구역} ${num}번` : `${label.replace('-', ' ')}번`;
}

/** 안내 음성용 — "B5-10" 은 "B5 10번", "1-3-1" 은 "1차고지 3열 1번" */
function spotSay(n) {
  const label = spotName(n);
  const num = label.slice(label.lastIndexOf('-') + 1);
  return OLD_YARD ? `${spotZone(n)} ${num}번` : `${label.replace('-', ' ')}번`;
}

// 회차는 "지금 무엇으로 적는가" 일 뿐이다. 순회 판은 하루에 하나이고
// 입력마다 회차 표시가 붙는다. 2회차는 1회차에 비어 있던 자리를 채우러 가는 것이라
// 기존 입력이 지워지면 안 된다.
// 회차는 그날 판에만 딸린다. 어제 2회차로 끝냈다고 오늘 첫 순찰이 2회차로 적히면 안 된다.
// 회차는 차고지마다 따로다 — 구차고지를 2회차로 돌다 신차고지로 건너가면
// 거기는 아직 1회차일 수 있다.
// [최신 버전 받기] 로 받으러 간 판 번호. 새로 뜬 뒤 "받았다/못 받았다" 를 알리는 데 쓴다.
const GOT_KEY = 'busyard:받을판';
const ROUND_KEY = `busyard:round:${YARD.id}`;
const ROUND_DATE_KEY = `busyard:roundDate:${YARD.id}`;
let round = ROUNDS.includes(Number(localStorage.getItem(ROUND_KEY)))
  && localStorage.getItem(ROUND_DATE_KEY) === workDate()
  ? Number(localStorage.getItem(ROUND_KEY)) : 1;
let session = upgradeSession(mergeLegacyRound2(loadSession(YARD.id, workDate(), 1)), SPOT_BY_XL);
let cursor = startSpot();
let voice = null;

// 판이 바뀌면 입력이 멎고 30초 뒤 GitHub 에 올려 둔다. 사무실 PC 가 받아서 인쇄한다.
let syncState = { state: getToken() ? 'idle' : 'notoken' };
// 차고지·회차별 첫 입력 시각 — 엑셀 넣기·종이 인쇄를 부탁할 때 함께 보낸다 (2026-11-03)
const PATROL_KEY = 'busyard:patrol';
const loadPatrol = () => { try { return JSON.parse(localStorage.getItem(PATROL_KEY)); } catch (_) { return null; } };
function markPatrol() {
  try {
    const v = markFirst(loadPatrol(), workDate(), YARD.id, round, new Date().toISOString());
    localStorage.setItem(PATROL_KEY, JSON.stringify(v));
  } catch (_) { /* 시각을 못 적어도 순찰은 그대로 */ }
}

const sync = createSync({
  getSession: () => session,
  getCells: () => Object.fromEntries(spots.map((c) => [c.spot, c.xl])),   // A 가 칸을 번호 아닌 주소로 찾게
  getPatrol: () => { const v = loadPatrol(); return v && v.date === workDate() ? v.기록 : null; },
  onStatus: (st) => { syncState = st; if (!$('diagSheet').hidden) openDiag(); },
});
onSave(() => sync.schedule());
let wakeLock = null;
const heardLog = [];

const $ = (id) => document.getElementById(id);
const cellEls = new Map();   // spot 번호 -> DOM

/**
 * 2회차에 다시 들러야 하는 자리인가.
 * 공차는 "차가 없었다"는 뜻이라 그 사이에 새로 들어왔을 수 있다.
 * 아직 안 적은 칸과 똑같이 취급해서 건너뛰지 않는다.
 */
function isOpen(n) {
  const e = session.entries[n];
  if (!e) return true;
  return round === 2 && e.status === 'vacant';
}

/**
 * 앱을 다시 열었을 때 시작할 자리.
 * 2회차 확인은 걷는 순서 첫 자리부터 한 칸씩 도는 것이라 1번에서 시작하고,
 * 돌던 중에 껐으면 그 자리에서 이어받는다.
 */
function startSpot() {
  try {
    const c = JSON.parse(localStorage.getItem('busyard:cursor') || 'null');
    if (c && c.date === session.date && c.round === round && onRoute(c.spot)) return c.spot;
  } catch (_) { /* 깨졌으면 처음부터 */ }
  return round === 2 ? FIRST : firstEmptySpot();
}

function saveCursor() {
  localStorage.setItem('busyard:cursor', JSON.stringify({ date: session.date, round, spot: cursor }));
}

function firstEmptySpot() {
  for (const n of ROUTE) if (isOpen(n)) return n;
  return LAST;
}

function openCount() {
  let c = 0;
  for (const n of ROUTE) if (isOpen(n)) c += 1;
  return c;
}

// ---------------------------------------------------------------- 배치도

function buildMap(container, cls) {
  container.innerHTML = '';
  for (const c of YARD.cells) {
    const el = document.createElement('div');
    el.className = 'cell ' + c.kind;
    el.style.gridColumn = `${c.col} / span ${c.colspan}`;
    el.style.gridRow = `${c.row} / span ${c.rowspan}`;

    // 테두리는 원본의 굵기 차이를 따르지 않고 전부 같은 얇은 선으로 긋는다.

    if (c.kind === 'spot') {
      el.dataset.spot = c.spot;
      // 순회 번호는 화면에서만 쓴다. 인쇄물은 지금 쓰는 종이와 똑같이
      // 번호 없는 빈 칸에 차량번호만 찍혀야 한다 (CSS에서 숨김).
      // 칸이 좁아 "에디슨-13" 이 다 안 들어간다. 한글 구역은 첫 글자만 남긴다 (에13).
      // 예비 칸은 번호를 찍지 않는다.
      // 칸이 좁다. 신차고지는 구역 첫 글자만(에13), 구차고지는 번호만 남긴다(줄은 배치로 안다).
      const short = c.extra ? ''
        : OLD_YARD ? c.label.slice(c.label.lastIndexOf('-') + 1)
          : c.label.replace(/^([가-힣])[가-힣]*-/, '$1');
      el.innerHTML = `<span class="no">${short}</span><span class="plate"></span>`;
      if (cls === 'live') {
        // 두 번 톡(확대)의 첫 번째 톡일 수 있으므로 잠깐 기다렸다 연다
        el.addEventListener('click', () => {
          clearTimeout(tapTimer);
          tapTimer = setTimeout(() => openSpotSheet(c.spot), DOUBLE_TAP_MS);
        });
        cellEls.set(c.spot, el);
      }
    } else if (c.kind === 'label' || c.kind === 'paint') {
      el.textContent = c.text;
      if (c.kind === 'label' && c.rowspan >= 4) el.classList.add('tall');
    }
    container.appendChild(el);
  }
}

function paintSpot(n) {
  const el = cellEls.get(n);
  if (!el) return;
  const e = session.entries[n];
  const plateEl = el.querySelector('.plate');

  el.classList.remove('filled', 'vacant', 'car', 'corrected', 'current', 'target', 'k-cctv', 'k-key', 'r1', 'r2');
  if (e && e.status === 'car') {
    el.classList.add('car');
    plateEl.textContent = '승용차';
  } else if (e && e.status === 'vacant') {
    el.classList.add('vacant');
    plateEl.textContent = '공차';
  } else if (e) {
    // 회차마다 색이 달라야 2회차에 무엇이 바뀌었는지 눈에 들어온다.
    // 음성이든 키패드든 같은 회차면 같은 색이다.
    el.classList.add('filled', 'r' + (e.round || 1));
    if (e.confidence === 'corrected' || e.confidence === 'assumed') el.classList.add('corrected');
    const kind = targetKind(e.plate);
    if (kind) el.classList.add('target', 'k-' + kind);
    plateEl.textContent = e.plate;
  } else {
    plateEl.textContent = '';
  }
  if (n === cursor) el.classList.add('current');
}

function repaintAll() {
  for (const n of SPOT.keys()) paintSpot(n);
}

// ---------------------------------------------------------------- 배치도 확대

// 화면이 작아 칸을 손가락으로 짚기 어렵다. 두 손가락으로 벌리면 커진다.
// transform 대신 폭을 늘리는 방식이라, 커진 만큼 스크롤도 그대로 따라온다.
const ZOOM_MIN = 1;
const ZOOM_MAX = 4;
const TAP_ZOOM = 2.5;        // 두 번 톡 쳤을 때 배율
const DOUBLE_TAP_MS = 300;
let tapTimer = null;         // 칸 한 번 톡 — 두 번째 톡이 오면 취소
let zoom = Number(localStorage.getItem('busyard:zoom')) || 1;

// 확대하지 않았을 때의 배치도 크기. 폭만 늘리면 세로가 따라오지 않아
// 비율이 깨지므로, 통째로 배율을 걸고 담는 상자를 그만큼 키운다.
let natW = 0;
let natH = 0;

function measureNatural() {
  const box = $('mapZoom');
  const map = $('map');
  map.style.transform = 'none';
  map.style.width = '100%';
  box.style.width = '';
  box.style.height = '';
  natW = map.offsetWidth;
  natH = map.offsetHeight;
}

function applyZoom(next, anchor) {
  const wrap = $('mapwrap');
  const box = $('mapZoom');
  const map = $('map');
  if (!natW) measureNatural();

  const k = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, next));

  // 손가락 사이 지점이 제자리에 있도록 스크롤을 맞춘다
  const a = anchor || { x: wrap.clientWidth / 2, y: wrap.clientHeight / 2 };
  const rx = (wrap.scrollLeft + a.x) / (natW * zoom || 1);
  const ry = (wrap.scrollTop + a.y) / (natH * zoom || 1);

  zoom = k;
  localStorage.setItem('busyard:zoom', String(k));

  map.style.width = `${natW}px`;
  map.style.transformOrigin = '0 0';
  map.style.transform = `scale(${k})`;
  box.style.width = `${natW * k}px`;
  box.style.height = `${natH * k}px`;

  wrap.scrollLeft = rx * natW * k - a.x;
  wrap.scrollTop = ry * natH * k - a.y;

  const chip = $('zoomChip');
  chip.textContent = `${k.toFixed(1)}×`;
  chip.hidden = k <= 1.001;
}

function setupZoom() {
  const wrap = $('mapwrap');
  let start = null;
  const gap = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);

  // 두 번 톡 — 대략 짚은 곳을 가운데로 크게, 커진 상태면 원래대로
  let tap = null;       // 손가락 하나로 짚고 움직이지 않은 톡
  let lastTap = null;

  wrap.addEventListener('touchstart', (e) => {
    tap = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
    if (e.touches.length !== 2) { start = null; return; }
    const r = wrap.getBoundingClientRect();
    start = {
      d: gap(e.touches),
      z: zoom,
      anchor: {
        x: (e.touches[0].clientX + e.touches[1].clientX) / 2 - r.left,
        y: (e.touches[0].clientY + e.touches[1].clientY) / 2 - r.top,
      },
    };
  }, { passive: true });

  wrap.addEventListener('touchmove', (e) => {
    if (tap && Math.hypot(e.touches[0].clientX - tap.x, e.touches[0].clientY - tap.y) > 10) tap = null;
    if (e.touches.length !== 2 || !start) return;
    e.preventDefault();                       // 사파리가 페이지째 확대하는 것을 막는다
    applyZoom(start.z * (gap(e.touches) / start.d), start.anchor);
  }, { passive: false });

  wrap.addEventListener('touchend', (e) => {
    start = null;
    if (!tap || e.touches.length) { lastTap = null; return; }
    const now = Date.now();
    const t = { at: now, x: tap.x, y: tap.y };
    tap = null;
    if (!lastTap || now - lastTap.at > DOUBLE_TAP_MS || Math.hypot(t.x - lastTap.x, t.y - lastTap.y) > 40) {
      lastTap = t;
      return;
    }
    lastTap = null;
    e.preventDefault();                       // 두 번째 톡이 칸을 누른 것으로 가지 않게
    clearTimeout(tapTimer);
    const r = wrap.getBoundingClientRect();
    const a = { x: t.x - r.left, y: t.y - r.top };
    if (zoom > 1.001) { applyZoom(1, a); return; }
    applyZoom(TAP_ZOOM, a);
    wrap.scrollLeft += a.x - wrap.clientWidth / 2;
    wrap.scrollTop += a.y - wrap.clientHeight / 2;
  }, { passive: false });

  $('zoomChip').addEventListener('click', () => applyZoom(1));

  // 화면이 돌아가거나 크기가 바뀌면 기준 크기를 다시 잰다
  window.addEventListener('resize', () => {
    const k = zoom;
    measureNatural();
    zoom = 1;
    applyZoom(k);
  });

  measureNatural();
  applyZoom(zoom);
}

// ---------------------------------------------------------------- 안내판

function renderHud(flash) {
  $('hudSpot').textContent = spotName(cursor);
  if (OLD_YARD) $('hudUnit').textContent = spotZone(cursor);
  const done = routeFilled();
  $('hudCount').textContent = `${done} / ${TOTAL}`;
  $('progressFill').style.width = `${(done / TOTAL) * 100}%`;

  const plateEl = $('hudPlate');
  plateEl.className = 'hud-plate';

  const e = flash || session.entries[cursor];
  if (e && e.status === 'car') {
    plateEl.textContent = phoneText(e.phone);
    plateEl.classList.add('car');
  } else if (flash) {
    if (flash.status === 'vacant') { plateEl.textContent = '공차'; plateEl.classList.add('vacant'); }
    else { plateEl.textContent = flash.plate; if (flash.confidence !== 'high') plateEl.classList.add('corrected'); }
  } else if (e) {
    if (e.status === 'vacant') { plateEl.textContent = '공차'; plateEl.classList.add('vacant'); }
    else { plateEl.textContent = e.plate; if (e.confidence !== 'high') plateEl.classList.add('corrected'); }
  } else {
    plateEl.innerHTML = '<span class="ph">– – – –</span>';
  }
}

/** 01012345678 -> 010-1234-5678 */
const phoneText = (p) => (p ? `${p.slice(0, 3)}-${p.slice(3, 7)}-${p.slice(7)}` : '');

function note(text, kind) {
  const el = $('hudNote');
  el.textContent = text;
  el.className = 'hud-note' + (kind ? ' ' + kind : '');
}

// ---------------------------------------------------------------- 입력 반영

/**
 * 다음에 갈 자리 — 걷는 순서 그대로 한 칸.
 * 2회차도 모든 칸을 지나간다. 적힌 번호가 눈앞의 차와 같으면 "확인" 한 번으로
 * 바로 넘어가고, 차가 바뀌었거나 빠진 칸에만 손을 댄다.
 */
function nextSpotAfter(spot) {
  return nextOf(spot);
}

/** 2회차 확인 — 적힌 그대로 두고 다음 칸으로 */
function confirmSpot() {
  if (cursor === LAST) {
    note('마지막 자리입니다', 'warn');
    beep('done');
    return;
  }
  beep('ok');
  markPatrol();
  const from = cursor;
  cursor = nextSpotAfter(cursor);
  saveCursor();
  paintSpot(from);
  paintSpot(cursor);
  renderHud();
  note('');
  if (!$('padSheet').hidden) padFollowCursor(); else revealCursor();
  announceCursor();
}

function commit(spot, entry, { announce = true } = {}) {
  const 전 = session.entries[spot];     // 적기 전에 있던 것 — 2회차에 견줘 봐야 한다
  markPatrol();
  setEntry(session, spot, { ...entry, round });
  paintSpot(spot);

  // 예비 칸은 걷는 순서 밖이라 커서를 움직이지 않는다
  const isLast = spot === LAST;
  if (onRoute(spot)) cursor = isLast ? LAST : nextSpotAfter(spot);
  // ★ [2026-10-28] 커서를 **옮긴 뒤에** 적는다. 전에는 옮기기 전에 적어서, 손으로
  //    B2-1 을 눌러 넣어도 저장된 자리는 B5 에 그대로 있었다. 폰은 화면이 꺼졌다
  //    켜지며 앱이 다시 뜨는 일이 흔해서, 그때마다 돌던 B5 로 되돌아갔다.
  saveCursor();
  if ($('padSheet').hidden) revealCursor();
  paintSpot(spot);
  paintSpot(cursor);
  renderHud(entry);

  if (entry.confidence === 'corrected') {
    note(`"${entry.heard}"로 들려서 ${entry.plate}로 맞췄습니다`, 'warn');
    beep('warn');
  } else if (entry.confidence === 'assumed') {
    note(`앞자리 1을 붙여 ${entry.plate}로 넣었습니다`, 'warn');
    beep('warn');
  } else if (entry.status === 'vacant') {
    vacantRun += 1;
    note(vacantRun > 1 ? `공차 처리 (연속 ${vacantRun})` : '공차 처리');
    beep('vacant', vacantRun - 1);      // 누를 때마다 반음씩 올라간다
  } else {
    vacantRun = 0;                      // 번호를 적었으니 연속 세기를 다시 센다
    note('');
    beep('ok');
  }

  renderTargetBadge();
  renderMissing();          // 적을 때마다 "아직 못 본 차" 를 다시 센다

  // 찾던 차량이면 다른 안내보다 먼저, 확실하게 알린다
  const hitKind = entry.status === 'filled' ? targetKind(entry.plate) : null;
  if (hitKind) {
    announceTarget(entry.plate, spot, hitKind);
    return;
  }

  // ★ [2026-11-01] 2회차에 **적힌 것과 견줘 한 마디로 알려 준다.**
  //    2회차 확인은 [확인] 을 누르며 눈으로 보는 것이 빠를 때도 있지만, 세 자리만
  //    누르면 되니 그냥 다시 치는 것이 빠를 때도 있다. 그때 같은 번호면 "확인",
  //    다른 번호면 "바뀜" 이라고 해 주면 **자리를 잘못 눌렀는지 그 자리에서 안다.**
  //    [2026-11-01 둘째] **회차를 가리지 않는다.** 2회차일 때만 대답하게 해 두어,
  //    구차고지에서 2회차로 바꾸지 않은 채 돌면 같은 번호를 넣어도 아무 말이 없었다.
  //    "이미 적혀 있던 칸에 번호를 다시 넣었다" 는 것 자체가 견줄 일이다 —
  //    두 차고지가 같은 규칙으로 움직인다.
  let 앞말 = null;
  if (전 && 전.status === 'filled' && entry.status === 'filled'
      && entry.method !== 'next') {
    if (String(전.plate) === String(entry.plate)) {
      앞말 = '확인';
      note('확인 — 적혀 있던 것과 같습니다');
    } else {
      앞말 = '바뀜';
      note(`${전.plate} → ${entry.plate} 로 바뀌었습니다`, 'warn');
      beep('warn');
    }
  }

  if (isLast && routeFilled() >= TOTAL) {
    note(`${TOTAL}자리 전부 입력 완료`, 'warn');
    beep('done');
    // 한 바퀴를 끝낸 한 마디다. 안내를 꺼 두었으면 1회차에서는 소리 없이 끝낸다.
    if (announce && (ttsOn || round === 2)) announceSpeak('순회 완료');
    return;
  }
  if (announce) announceCursor(앞말);
}

function goBack() {
  // 이번 회차에 방금 넣은 것을 되돌린다. 지난 회차 기록은 건드리지 않는다.
  // ★ [2026-12-27] 번호가 아니라 **걷는 차례**로 거슬러 간다. 구차고지는 1열↔2열 지그재그라
  //   번호로 하나 빼면 91자리 중 49자리에서 엉뚱한 칸으로 갔다.
  let i = stepOf(cursor) - 1;
  if (round === 2) {
    while (i >= 0 && !(session.entries[ROUTE[i]] && (session.entries[ROUTE[i]].round || 1) === 2)) i -= 1;
    if (i < 0) {
      note('되돌릴 2회차 입력이 없습니다', 'warn');
      beep('error');
      return;
    }
  }
  let n = spotAt(i);

  // "다음" 으로 한꺼번에 공차 처리한 칸은 한꺼번에 되돌린다
  const e = session.entries[n];
  if (e && e.method === 'next') {
    for (let j = stepOf(e.from); j >= 0 && j < ROUTE.length; j++) {
      const k = ROUTE[j];
      if (session.entries[k] && session.entries[k].from === e.from) setEntry(session, k, null);
      else if (j > stepOf(n)) break;
    }
    n = e.from;
  } else {
    setEntry(session, n, null);
  }

  cursor = n;
  repaintAll();
  renderHud();
  note(`${spotName(cursor)}번 자리로 되돌렸습니다`);
  beep('back');
  saveCursor();
  if (voice) voice.reset();
  saidSeg = null;   // 되돌아온 자리가 어느 구역인지 다시 알려 준다
  announceCursor();
}

function markVacant() {
  commit(cursor, { plate: null, status: 'vacant', confidence: 'high', method: 'manual' });
}

/**
 * 이 구역에 더 볼 차가 없을 때 다음 구역 첫 자리로 건너뛴다 (B0-10 에서 B2-1 로).
 * 1회차는 남은 칸을 공차로 채운다 — 차가 없어 넘어간 것이니 공차가 맞고,
 * 그래야 2회차에 다시 들를 자리로 남는다. 2회차는 빈 자리만 찾아갈 뿐 적지 않는다.
 */
function goNext() {
  const seg = SPOT.get(cursor).seg;
  let i = stepOf(cursor);
  while (i < ROUTE.length && SPOT.get(ROUTE[i]).seg === seg) i += 1;
  const to = i < ROUTE.length ? ROUTE[i] : null;   // null 이면 뒤에 남은 구역이 없다

  if (round === 1) {
    const from = cursor;
    for (let k = stepOf(from); k < (to === null ? ROUTE.length : stepOf(to)); k++) {
      const n = ROUTE[k];
      if (session.entries[n]) continue;
      setEntry(session, n, { plate: null, status: 'vacant', confidence: 'high', method: 'next', from, round });
    }
  }
  if (to === null) {
    if (round === 1) cursor = LAST;
    repaintAll();
    renderHud();
    note(round === 1 ? '마지막 구역입니다 — 남은 칸을 공차로 채웠습니다' : '뒤에 남은 빈 자리가 없습니다', 'warn');
    beep('done');
    return;
  }

  cursor = to;
  repaintAll();
  renderHud();
  note(`다음 구역 — ${spotName(cursor)}번 자리`);
  beep('next');
  saveCursor();
  if (voice) voice.reset();
  saidSeg = null;   // 구역이 바뀌었으니 자리 이름부터 읽는다
  announceCursor();
}

/** 안내 음성. 말하는 동안 자기 목소리가 다시 인식되지 않게 막는다. */
function announceSpeak(text, { 서둘러 = false } = {}) {
  if (!text) return;
  // 숫자를 읽고 있는 중이면 끊지 않고 그 뒤에 붙인다. 세 자리째를 누르는 순간
  // 그 자리가 채워지고 다음 자리 안내가 이어지는데, 그 안내가 방금 누른 마지막
  // 숫자를 끊어 먹어서 "제대로 눌렀나" 를 눈으로 확인해야 했다.
  const 기다림 = digitSpeaking();
  const 빠르기 = 서둘러 ? Math.min(2, rate.say * 1.2) : rate.say;
  const ms = speak(text, { rate: 빠르기, interrupt: !기다림 });
  if (voice) voice.muteFor(ms + (기다림 ? 700 : 0) + 250);
}

// 방금 읽어 준 자리의 구역. 구역이 바뀐 첫 칸에서만 자리 이름을 읽는다.
let saidSeg = null;
let vacantRun = 0;        // 공차를 잇달아 누른 횟수 — 소리의 높이로 알려 준다

// ── 오늘 점검해야 할 차 (1차 순찰 때 PC 가 내려보낸다)
const CHECK_KEY = () => `busyard:check:${session.date}`;

function loadCheck() {
  try { return JSON.parse(localStorage.getItem(CHECK_KEY())) || null; } catch (_) { return null; }
}

/** 점검 대상 가운데 아직 판에 없는 차들 */
function missingCars() {
  const list = loadCheck();
  // 빈 목록도 뜻이 있다 — "이제 찾을 차가 없다" 는 말이므로 감추지 않는다.
  if (!list || !Array.isArray(list.cars)) return null;
  const seen = new Set();
  const 넣기 = (entries) => {
    for (const e of Object.values(entries || {})) {
      if (e && e.status === 'filled' && e.plate) seen.add(String(e.plate));
    }
  };
  넣기(session.entries);
  // ★ [2026-12-14] 다른 차고지에 적은 차도 본 차다. 신차고지만 보고 세어 1차고지에서 본 11대가
  //   '못 본 차' 로 남았다.
  for (const y of [YARD_NEW.id, YARD_OLD.id]) {
    for (const r of [1, 2]) 넣기(loadSession(y, session.date, r).entries);
  }
  return { all: list.cars, miss: list.cars.filter((p) => !seen.has(String(p))) };
}

/** 윗줄 [못 봄] 배지와 인쇄 시트의 한 줄을 다시 그린다 */
function renderMissing() {
  const got = missingCars();
  const btn = $('btnMiss');
  const line = $('printMiss');
  if (!got) {
    btn.hidden = true;
    line.hidden = true;
    return;
  }
  btn.hidden = false;
  btn.classList.toggle('warn', got.miss.length > 0);
  $('missBadge').textContent = got.miss.length ? ` ${got.miss.length}` : ' 0';
  line.hidden = false;
  if (!got.miss.length) {
    line.className = 'print-miss ok';
    line.textContent = got.all.length
      ? `점검 대상 ${got.all.length}대 — 모두 확인했습니다`
      : '찾아다닐 차가 없습니다';
  } else {
    line.className = 'print-miss no';
    const head = got.miss.slice(0, 12).join(', ');
    const more = got.miss.length > 12 ? ` 외 ${got.miss.length - 12}대` : '';
    line.textContent = `아직 못 본 차 ${got.miss.length}대 — ${head}${more}`;
  }
}

/** PC 가 내려보낸 점검 대상을 받아 둔다 */
async function fetchCheck() {
  if (!getToken()) return;
  let got = null;
  try { got = await sync.readChecklist(); } catch (_) { return; }
  if (!got || got.date !== session.date) return;
  localStorage.setItem(CHECK_KEY(), JSON.stringify(got));
  renderMissing();
}

/**
 * 2회차를 시작할 때 뒤에서 조용히 '아직 찾을 차' 를 다시 받아 온다.
 *
 * 1차고지에서 본 차도, 신차고지 1차에 적은 차도 엑셀에 이미 들어가 있으므로,
 * 그 시점에 다시 세면 목록이 한두 대로 줄어든다. 화면에는 아무것도 띄우지 않는다 —
 * 주머니에 넣고 걷는 중이고, 결과는 [못 봄] 배지에 그냥 반영된다.
 */
async function refreshCheck() {
  if (!getToken()) return;
  let id = null;
  try { id = await sync.requestCheck(); } catch (_) { return; }   // 안 되면 전에 받은 목록 그대로
  for (let i = 0; i < 24; i += 1) {   // PC 가 가져오기를 먼저 하므로 5초씩 2분까지 기다린다
    await new Promise((r) => setTimeout(r, 5000));
    let got = null;
    try { got = await sync.readChecklist(); } catch (_) { continue; }
    if (got && got.id === id && got.date === session.date) {
      localStorage.setItem(CHECK_KEY(), JSON.stringify(got));
      renderMissing();
      return;
    }
  }
}

/** 커서가 선 자리를 읽어 준다 (무엇을 읽을지는 plate.js 의 announceText 가 정한다) */
function announceCursor(앞말) {
  const cell = SPOT.get(cursor);
  const newSeg = !cell || cell.seg !== saidSeg;
  saidSeg = cell ? cell.seg : null;
  const e = session.entries[cursor];
  const target = round === 2 && e && e.status === 'filled' ? targetKind(e.plate) : null;
  if (newSeg && cell) beep('next');   // 구역이 바뀌었다 — 말소리를 꺼 두어도 알게
  if (target) beep('alert');     // 귀로도 한 번 더 — 그냥 지나치면 안 되는 자리다
  // 구역 이름은 **한 번만** 센다 — 짧은구역()은 '방금 읽어 준 앞머리' 를 고쳐 놓는다
  const 구역 = 짧은구역(cursor);
  const 말 = announceText({
    round, newSeg, ttsOn, spotSay: 짧은자리(cursor, 구역), zoneSay: 구역, entry: e, target,
  });
  // 앞말('확인'·'바뀜')은 방금 적은 것에 대한 대답이다. 다음 자리 안내 앞에 붙인다.
  // 쉼표는 떼고 한 숨에 붙여 읽는다 — 세 자리를 다다다닥 넣는 걸음에서 쉼표 한 번이
  // 다음 칸 번호를 그만큼 늦췄다. 앞말이 붙은 말은 한 단 빠르게 읽는다. (2026-11-01)
  announceSpeak(앞말 ? (말 ? `${앞말} ${말}` : 앞말) : 말, { 서둘러: Boolean(앞말) });
}

// 2회차 확인은 적힌 번호를 귀로 듣는 것이 핵심이라 기본 켜짐
let ttsOn = localStorage.getItem('busyard:tts') !== '0';
// 키패드에서 누른 숫자를 바로 읽어준다 ("7" -> "칠"). 기본 켜짐.
let keyTtsOn = localStorage.getItem('busyard:keytts') !== '0';

// 말이 멎고 얼마 만에 확정할지. 짧을수록 다음 자리로 빨리 넘어가지만,
// 번호를 중간에 끊어 말하면 두 개로 쪼개질 수 있다.
// 다 부른 번호("천칠백이십사")는 이 값과 무관하게 거의 바로 넘어간다.
const SETTLE = [
  { ms: 120, label: '번개' },
  { ms: 200, label: '아주 빠름' },
  { ms: 300, label: '빠름' },
  { ms: 450, label: '보통' },
  { ms: 700, label: '느림' },
];
/**
 * 읽어 주는 속도 — 소리마다 하는 일이 달라 알맞은 빠르기도 다르다.
 * 숫자 하나는 또박또박, 자리 안내는 그보다 빠르게. 각각 진단에서 따로 고른다.
 */
const RATES = {
  say:   { steps: [0.9, 1, 1.25, 1.6, 2], def: 1.25, key: 'busyard:sayrate' },
  digit: { steps: [0.6, 0.75, 1, 1.3], def: 0.75, key: 'busyard:digitrate' },
};
const rate = {};
for (const [name, r] of Object.entries(RATES)) {
  const saved = Number(localStorage.getItem(r.key));
  rate[name] = r.steps.includes(saved) ? saved : r.def;
}

/** 다음 단계로 돌린다 (마지막 다음은 처음으로) */
function cycleRate(name) {
  const r = RATES[name];
  rate[name] = r.steps[(r.steps.indexOf(rate[name]) + 1) % r.steps.length];
  localStorage.setItem(r.key, String(rate[name]));
  return rate[name];
}

const savedSettle = Number(localStorage.getItem('busyard:settlems'));
let settleIdx = SETTLE.findIndex((s) => s.ms === savedSettle);
if (settleIdx < 0) settleIdx = 1;   // 기본 아주 빠름

// ---------------------------------------------------------------- 음성

function handleToken(t) {
  if (t.type === 'plate') {
    commit(cursor, {
      plate: t.plate, status: 'filled',
      confidence: t.confidence, heard: t.heard, method: 'voice',
    });
  } else if (t.type === 'skip') {
    commit(cursor, { plate: null, status: 'vacant', confidence: 'high', method: 'voice' });
  } else if (t.type === 'back') {
    goBack();
  } else if (t.type === 'next') {
    goNext();
  } else if (t.type === 'car') {
    // 전화번호는 여덟 자리라 말로 받으면 한 자리만 틀려도 못 쓴다. 키패드로 받는다.
    openPad(cursor);
    padPhone = true;
    padDigits = '';
    renderPad();
    beep('warn');
  } else if (t.type === 'confirm') {
    if (round === 2) confirmSpot();
    else beep('warn');   // 1회차에는 확인할 것이 없다
  }
}

function handleInterim(text) {
  if (!text) return;
  heardLog.unshift(`${new Date().toLocaleTimeString('ko-KR')} · ${text}`);
  heardLog.length = Math.min(heardLog.length, 10);
}

function handleStatus(state, detail) {
  const mic = $('btnMic');
  const label = mic.querySelector('.mic-label');

  if (state === 'listening') {
    mic.classList.add('on'); label.textContent = '듣는 중 — 누르면 멈춤';
    note('');
  } else if (state === 'starting') {
    mic.classList.add('on'); label.textContent = '마이크 준비 중…';
  } else if (state === 'idle') {
    mic.classList.remove('on'); label.textContent = '음성 입력 시작';
  } else if (state === 'denied') {
    mic.classList.remove('on'); label.textContent = '음성 입력 시작';
    note('마이크 권한이 거부됐습니다. 설정 > Safari에서 허용해 주세요.', 'err');
    beep('error');
  } else if (state === 'network') {
    note('전파가 약해 음성 인식이 안 됩니다. 키패드를 쓰세요.', 'err');
  } else if (state === 'unsupported') {
    mic.classList.remove('on');
    note('이 브라우저는 음성 인식을 지원하지 않습니다. 키패드를 쓰세요.', 'err');
  } else if (state === 'error') {
    note(`음성 오류: ${detail}`, 'err');
  }
}

function ensureVoice() {
  if (!voice) {
    voice = createVoice({
      onToken: handleToken,
      onInterim: handleInterim,
      onStatus: handleStatus,
      settleMs: SETTLE[settleIdx].ms,
    });
  }
  return voice;
}

function toggleMic() {
  primeAudio();
  const v = ensureVoice();
  if (v.isOn()) { v.stop(); releaseWakeLock(); }
  else { v.start(); requestWakeLock(); }
}

// ---------------------------------------------------------------- 화면 꺼짐 방지

async function requestWakeLock() {
  try {
    if ('wakeLock' in navigator) wakeLock = await navigator.wakeLock.request('screen');
  } catch (_) { /* 지원 안 하면 그냥 넘어감 */ }
}
function releaseWakeLock() {
  if (wakeLock) { try { wakeLock.release(); } catch (_) {} wakeLock = null; }
}
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && voice && voice.isOn()) requestWakeLock();
});

// ---------------------------------------------------------------- 키패드

let padSpot = null;
let padDigits = '';
// 승용차 전화번호를 받는 중인가. 앞 010 은 고정이라 나머지 여덟 자리만 받는다.
let padPhone = false;
// 번호 한 대를 넣으면 키패드를 닫을지. 닫으면 지도에서 다음 자리가 어디인지 바로 보인다.
let closePadOn = localStorage.getItem('busyard:closepad') === '1';

function openPad(spot) {
  primeAudio();
  // 1회차에 키패드를 쓰는 동안 마이크가 켜져 있으면 숫자 읽는 소리까지 받아 적는다.
  // 닫아도 다시 켜지 않는다 — 음성으로 돌아갈 때 직접 누르면 된다.
  // 2회차 확인은 이 화면을 켜 둔 채 "확인" 이라고 말하며 도는 것이라 마이크를 끄지 않는다.
  if (round === 1 && voice && voice.isOn()) { voice.stop(); releaseWakeLock(); }

  // ★ [2026-11-01] **키패드를 연 자리가 곧 지금 자리다.**
  //    전에는 판에서 B0-1 을 눌러 키패드를 열어도 커서는 돌던 자리(B5-3)에 남아 있었다.
  //    그 자리에서 [확인] 을 누르면 confirmSpot 이 커서를 보므로 B5-4 를 불러 주었다 —
  //    "뜬금없이 다른 구역으로 건너뛴다" 가 이것이었다.
  //    손으로 자리를 눌렀다는 것은 **내 몸이 거기 있다**는 뜻이므로 커서가 따라가야 한다.
  let 옮겼다 = false;
  if (onRoute(spot) && cursor !== spot) {
    cursor = spot;
    saveCursor();
    saidSeg = null;            // 건너온 자리가 어느 구역인지 다시 알려 준다
    옮겼다 = true;
  }
  padSpot = spot; padDigits = ''; padPhone = false;
  $('padTitle').textContent = padTitleOf(spot);
  renderPad();
  $('padSheet').hidden = false;
  document.body.classList.add('pad-open');
  revealCursor();
  // 자리를 옮겨 왔으면 판과 윗 안내판도 그 자리를 가리키게 한다.
  // **키패드를 띄운 뒤에** 그린다 — 띄우기 전에 다시 그리면 그 사이 다른 화면(인쇄 결과
  // 알림 등)의 흐름을 흔들었다 (2026-11-01 시험에서 잡혔다).
  if (옮겼다) { repaintAll(); renderHud(); }
}

/** 입력·이전·다음 뒤에 커서가 간 자리를 이어서 받는다 */
function padFollowCursor() {
  padSpot = cursor; padDigits = ''; padPhone = false;
  $('padTitle').textContent = padTitleOf(padSpot);
  renderPad();
  revealCursor();
}

function closePad() {
  $('padSheet').hidden = true;
  document.body.classList.remove('pad-open');
}
function renderPad() {
  if (padPhone) {
    $('padDisplay').className = 'pad-display phone';
    const d = padDigits.padEnd(8, '_');
    $('padPhone').textContent = `010-${d.slice(0, 4)}-${d.slice(4)}`;
    return;
  }
  // 아직 아무것도 안 눌렀으면 이미 적혀 있는 번호를 크게 보여 준다.
  // 2회차에 눈앞의 차와 맞춰 보는 것이 이 화면이 하는 일이다.
  const e = padDigits ? null : session.entries[padSpot];
  $('padDisplay').className = 'pad-display' + (e ? ' kept' : '');
  $('padKept').textContent = !e ? ''
    : e.status === 'vacant' ? '공차'
      : e.status === 'car' ? '승용차'            // 전화번호는 자리를 눌러 본다
        : e.plate;
  document.querySelectorAll('#padDisplay .slot').forEach((el, i) => {
    const ch = padDigits[i];
    el.textContent = ch || '_';
    el.classList.toggle('set', Boolean(ch));
  });
}
/** 키패드가 덮고 있어도 지금 자리는 배치도에서 보이게 밀어 올린다 */
function revealCursor() {
  const el = cellEls.get(cursor);
  if (!el) return;
  // 키패드 위에 남는 띠가 좁다. 가운데가 아니라 맨 위에 붙여야 그 띠 안에 들어온다.
  try { el.scrollIntoView({ block: 'start', inline: 'center' }); } catch (_) { /* 옛 사파리 */ }
}

/** 키패드 머리에 쓰는 자리 이름 */
const padTitleOf = (spot) => (OLD_YARD ? `${spotZone(spot)} ${spotName(spot).split('-').pop()}번 자리`
  : `${spotName(spot)}번 자리`);

function padKey(k) {
  primeAudio();
  if (k === 'car') {
    // 버스 자리에 승용차가 서 있다 — 그 차 주인의 전화번호를 받는다
    padPhone = true;
    padDigits = '';
    renderPad();
    beep('warn');
    return;
  }
  if (k === 'ok') {
    confirmSpot();
    return;
  }
  if (k === 'back' && padDigits) {
    // 누르던 숫자가 있으면 그것부터 지운다. 없을 때만 앞 자리로 되돌린다.
    padDigits = padDigits.slice(0, -1);
    renderPad();
    beep('back');
    return;
  }
  if (k === 'vacant') {
    commit(padSpot, { plate: null, status: 'vacant', confidence: 'high', method: 'keypad' });
    padFollowCursor();
    return;
  }
  if (k === 'back' || k === 'next') {
    // 시트를 자리 탭으로 연 경우도 있으니 커서를 그 자리에 맞춘 뒤 움직인다
    if (onRoute(padSpot)) cursor = padSpot;
    if (k === 'back') goBack(); else goNext();
    padFollowCursor();
    return;
  }
  const room = padPhone ? 8 : 3;
  if (padDigits.length >= room) return;
  padDigits += k;
  renderPad();
  if (keyTtsOn) speakDigit(k, rate.digit);   // 무엇을 눌렀는지 귀로 확인
  if (padDigits.length < room) return;

  if (padPhone) {
    const phone = '010' + padDigits;
    commit(padSpot, { plate: null, phone, status: 'car', confidence: 'high', method: 'keypad' });
    note(`승용차 ${phoneText(phone)}`);
  } else {
    // 누를 때마다 숫자를 하나씩 읽어 줬으니 넣은 번호를 또 읽어 줄 것은 없다.
    // 다만 다음 자리는 불러 준다 — 2회차 확인은 그 소리를 따라 걷는다.
    const plate = '1' + padDigits;
    commit(padSpot, { plate, status: 'filled', confidence: 'high', method: 'keypad' });
  }
  if (closePadOn) {
    // 한 대 넣고 시트를 닫으면 뒤에 있던 지도와 주황 칸이 바로 보인다.
    // 2회차처럼 "확인하다 가끔 고치는" 걸음에 맞는 방식이다.
    closePad();
    revealCursor();
  } else {
    // 이어서 다음 자리를 계속 찍을 수 있게 시트를 열어 둔다
    padFollowCursor();
  }
}

// ---------------------------------------------------------------- 자리 탭 시트

let sheetSpot = null;
function openSpotSheet(spot) {
  sheetSpot = spot;
  const e = session.entries[spot];
  // 승용차는 전화번호가 알맹이다. 종이에는 안 찍고 여기서 눌러 보게 한다.
  const what = !e ? '' : e.status === 'vacant' ? ' — 공차'
    : e.status === 'car' ? ` — 승용차 ${phoneText(e.phone)}`
      : ` — ${e.plate}`;
  $('spotTitle').textContent = `${spotName(spot)}번 자리${what}`;
  $('spotClear').hidden = !e;
  $('spotGoto').hidden = !onRoute(spot);
  $('spotSheet').hidden = false;
}

// ---------------------------------------------------------------- 찾을 차량

const MAX_TARGETS = 40;     // CCTV·KEY 합쳐서. 10대였는데 많은 날 넘쳐 빠졌다 (2026-11-30)

// 회수해야 하는 것이 무엇이냐에 따라 나뉜다. 색과 안내 음성이 다르다.
const KINDS = {
  cctv: { label: 'CCTV', say: '비디오' },
  key:  { label: 'KEY',  say: '열쇠' },
};

function loadTargets() {
  try {
    const v = JSON.parse(localStorage.getItem('busyard:targets') || '[]');
    if (!Array.isArray(v)) return [];
    // 예전에는 번호만 문자열로 담았다. 그때 것은 CCTV로 본다.
    return v.slice(0, MAX_TARGETS).map((t) =>
      (typeof t === 'string' ? { plate: t, kind: 'cctv' }
        : { plate: t.plate, kind: KINDS[t.kind] ? t.kind : 'cctv' }));
  } catch (_) { return []; }
}
let targets = loadTargets();

function saveTargets() {
  localStorage.setItem('busyard:targets', JSON.stringify(targets));
  renderTargetBadge();
}

/** 이 번호가 찾을 차량이면 그 종류를 돌려준다 */
function targetKind(plate) {
  if (!plate) return null;
  const t = targets.find((x) => x.plate === plate);
  return t ? t.kind : null;
}

function foundCount() {
  return targets.filter((t) =>
    Object.values(session.entries).some((e) => e.plate === t.plate)).length;
}

function renderTargetBadge() {
  const badge = $('targetBadge');
  const found = foundCount();
  badge.hidden = targets.length === 0;
  badge.textContent = targets.length ? `${found}/${targets.length}` : '';
  badge.classList.toggle('all', targets.length > 0 && found === targets.length);
}

/** 찾던 차를 만났을 때 — 소리와 음성으로 알리고 화면에 남긴다 */
function announceTarget(plate, spot, kind) {
  const k = KINDS[kind] || KINDS.cctv;
  beep('alert');
  const ms = speak(`${k.say}, ${toKoreanSino(plate)}, ${spotSay(spot)} 자리`, { rate: 1.1 });
  if (voice) voice.muteFor(ms + 300);
  note(`★ ${k.label} ${plate} — ${spotName(spot)}번 자리`, 'warn');
}

function renderTargetList() {
  const ul = $('targetList');
  $('targetCount').textContent = `${targets.length}/${MAX_TARGETS}`;
  if (!targets.length) {
    ul.innerHTML = '<li class="target-empty">아직 없습니다</li>';
    return;
  }
  ul.innerHTML = targets.map((t) => {
    const spot = Object.keys(session.entries).find((n) => session.entries[n].plate === t.plate);
    const where = spot ? `<span class="target-at">${spotName(Number(spot))}번 자리</span>` : '<span class="target-wait">아직</span>';
    return `<li class="k-${t.kind}"><span class="target-kind">${KINDS[t.kind].label}</span>`
      + `<b>${t.plate}</b>${where}<button data-plate="${t.plate}" aria-label="빼기">✕</button></li>`;
  }).join('');
}

// ---------------------------------------------------------------- 찾기

/** 뒤 세 자리로 시작하는 차량이 있는 자리들 */
function findSpots(digits) {
  const out = [];
  for (const [n, e] of Object.entries(session.entries)) {
    if (e.status !== 'filled' || !e.plate) continue;
    if (e.plate.slice(1).startsWith(digits)) out.push({ spot: Number(n), plate: e.plate });
  }
  return out.sort((a, b) => a.spot - b.spot);
}

function highlightSpot(n) {
  cellEls.forEach((el) => el.classList.remove('found'));
  const el = cellEls.get(n);
  if (!el) return;
  el.classList.add('found');
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
}

// ---------------------------------------------------------------- 회차

const 차고지말 = { new: '신', old: '구' };

// 엑셀을 잘 받아 판에 다 깔았다는 표시 {date, at, n}. 이것이 있으면 다시 받지 않는다 —
// 또 받으면 아직 엑셀에 안 넣은 2회차 입력이 엑셀 내용으로 덮인다 (2026-12-30).
const PULLED_KEY = (yard) => `busyard:pulled:${yard}`;
function pulledInfo(yard = YARD.id) {
  try {
    const v = JSON.parse(localStorage.getItem(PULLED_KEY(yard)) || 'null');
    return v && v.date === session.date ? v : null;
  } catch (_) { return null; }
}
let pulling = false;
let pullSeq = 0;          // 올리면 기다리던 가져오기는 결과를 버린다

/** 그 차고지가 지금 몇 회차인가 (날이 바뀌었으면 1회차) */
const roundOf = (yard) => (yard === YARD.id ? round
  : localStorage.getItem(`busyard:roundDate:${yard}`) === workDate()
    && localStorage.getItem(`busyard:round:${yard}`) === '2' ? 2 : 1);

function renderRound() {
  for (const [id, yard] of [['btnYardOld', 'old'], ['btnYardNew', 'new']]) {
    const b = $(id);
    const 여기 = yard === YARD.id, 둘 = roundOf(yard) === 2, 받는중 = 여기 && pulling;
    b.classList.toggle('on', 여기);
    b.classList.toggle('two', 둘);
    b.classList.toggle('busy', 받는중);
    b.classList.toggle('fail', 둘 && !받는중 && !pulledInfo(yard));
    b.setAttribute('aria-label', `${차고지말[yard]}차고지 ${둘 ? 2 : 1}회차`);
  }
  // 2회차에는 1회차 기록을 죽여서, 아직 차가 안 들어온 자리가 도드라지게 한다
  document.body.classList.toggle('round2', round === 2);
}

/** 차고지 단추 — 안 보던 쪽이면 건너가기만, 보던 쪽이면 1→2회차. 2회차에서 또 누르면 묻는다 */
function tapYard(yard) {
  if (yard !== YARD.id) {
    // 차고지를 바꾸면 판·커서·배치도가 전부 그 차고지 것으로 바뀐다.
    // 반쯤 갈아 끼우다 어긋나지 않게 화면을 처음부터 다시 세운다.
    localStorage.setItem('busyard:yard', yard);
    location.reload();
    return;
  }
  if (round === 1) switchRound(2);
  else openRoundSheet();
}

function openRoundSheet() {
  const 받음 = pulledInfo();
  $('roundTitle').textContent = `${차고지말[YARD.id]}차고지 2회차 — ${
    pulling ? '엑셀 받는 중' : 받음 ? `${받음.at}에 ${받음.n}대 받음` : '엑셀을 아직 못 받음'}`;
  $('roundPull').hidden = pulling;
  $('roundPull').textContent = '엑셀 다시 받기';
  $('roundPull').classList.remove('danger');
  $('roundSheet').hidden = false;
}

/** 2회차에 적은 것이 있으면 한 번 더 눌러야 받는다 — 엑셀 내용으로 덮이기 때문이다 */
function tapPullAgain() {
  const b = $('roundPull');
  const n = countRound(session.entries, 2);
  if (n && !b.classList.contains('danger')) {
    b.classList.add('danger');
    b.textContent = `2회차에 적은 ${n}칸이 엑셀 내용으로 바뀝니다 — 한 번 더 누르면 받기`;
    return;
  }
  $('roundSheet').hidden = true;
  pullFromExcel();
}

/**
 * 회차를 바꾼다. 순회 판은 그대로 두고 "지금 무엇으로 적는가" 만 바뀐다.
 * 2회차는 1회차에 비어 있던 자리를 채우러 가는 것이므로, 앞서 적은 것은
 * 1회차 색 그대로 남고 커서만 첫 빈 칸으로 간다.
 */
function switchRound(next) {
  if (!ROUNDS.includes(next) || next === round) return;
  if (voice && voice.isOn()) voice.stop();
  pullSeq += 1; pulling = false;     // 받던 중에 1회차로 가면 그 결과는 버린다

  round = next;
  localStorage.setItem(ROUND_KEY, String(round));
  localStorage.setItem(ROUND_DATE_KEY, workDate());
  cursor = round === 2 ? FIRST : firstEmptySpot();   // 확인은 걷는 순서 첫 자리부터
  saveCursor();
  saidSeg = null;

  renderRound();
  repaintAll();
  renderHud();

  note(round === 2
    ? `2회차 확인 — ${spotName(cursor)}번부터 한 칸씩 (채울 칸 ${openCount()})`
    : `1회차로 돌아왔습니다`);
  beep('back');

  // 2회차는 사무실 엑셀을 받아다 깔고 그 위에서 고치고 더한다 (구차고지는 1차 뒤에 들어온
  // 차를 사무실이 적어 두므로, 신차고지는 [운영관리에 넣기] 가 제대로 들어갔는지 보려고 — 2026-12-07).
  // 이미 잘 받았으면 그것을 그대로 쓴다. 못 받은 채 적어 둔 것이 있으면 덮기 전에 묻는다.
  if (round === 2 && !pulledInfo()) {
    if (countRound(session.entries, 2)) openRoundSheet(); else pullFromExcel();
    return;
  }

  // 2회차 확인은 손가락을 [확인] 에 올려 두고 도는 걸음이다. 키패드를 열어 두고
  // 첫 자리의 적힌 번호부터 읽어 준다.
  if (round === 2) startConfirmWalk();
  else closePad();
}

/**
 * 오늘 것을 전부 지우고 처음 상태로 되돌린다.
 *
 * "초기화" 라고 하면 1회차 첫 자리에서 다시 시작하는 것이다. 판만 비우고
 * 회차·커서를 2회차에 둔 채로 두면, 지운 뒤에 적는 것이 2회차 기록이 되어
 * 인쇄물에서 혼자 진하게 나온다. 설정(음성·속도 등)은 오늘 것이 아니므로 둔다.
 */
function resetToday() {
  clearSession(session);
  targets = [];              // 찾을 차량도 함께 비운다 — "전부" 는 전부여야 한다
  saveTargets();
  // ★ [2026-11-01] PC 가 내려보낸 '오늘 점검 대상' 도 함께 비운다.
  //    이것을 남겨 두어 지운 뒤에도 [대상]·[못 봄] 배지가 그대로 떠 있었다.
  //    초기화는 진짜 초기화여야 한다 (사용자 지적).
  try { localStorage.removeItem(CHECK_KEY()); } catch (_) { /* 꽉 찼거나 막혀도 그냥 간다 */ }
  // ★ [2026-11-01 둘째] **다른 차고지 판도 함께 지운다.** 지우는 때는 그날 일이
  //    끝난 때다. 보고 있는 쪽만 지우면 남은 쪽이 다음 날까지 살아남는다.
  const 저쪽 = OLD_YARD ? 'new' : 'old';
  dropSession(저쪽, session.date);
  localStorage.removeItem(`busyard:round:${저쪽}`);
  localStorage.removeItem(`busyard:roundDate:${저쪽}`);
  for (const y of ['old', 'new']) localStorage.removeItem(PULLED_KEY(y));
  pullSeq += 1; pulling = false;     // 지운 뒤에 받던 것이 뒤늦게 깔리지 않게

  round = 1;
  localStorage.removeItem(ROUND_KEY);
  localStorage.removeItem(ROUND_DATE_KEY);

  cursor = FIRST;
  saveCursor();              // 앱을 껐다 켜도 걷는 순서 첫 자리부터
  saidSeg = null;            // 다음 안내는 구역 이름부터

  closePad();                // 2회차라 열려 있던 키패드를 닫는다
  if (voice) voice.reset();  // 지우기 전에 들린 말이 뒤늦게 들어오지 않게

  renderRound();
  repaintAll();
  renderHud();
  renderTargetBadge();
  renderMissing();           // [못 봄] 배지도 함께 사라져야 한다
}

/** 2회차 확인 걸음을 시작한다 — 키패드를 열고 첫 자리를 불러 준다 */
function startConfirmWalk() {
  openPad(cursor);
  announceCursor();
}

/** 가져오는 동안 단추를 깜빡이고, 끝나면 받음/못 받음 색으로 바꾼다 */
async function pullFromExcel() {
  const seq = ++pullSeq;
  pulling = true;
  renderRound();
  try { await pullOnce(seq); } finally {
    if (seq === pullSeq) { pulling = false; renderRound(); }
  }
}

/** PC 에게 원본 엑셀의 지금 자리들을 받아다 판에 깐다. 그 사이 seq 가 바뀌면 그만둔다 */
async function pullOnce(seq) {
  // 못 받아 와도 걸음은 시작한다 — 폰에 있는 것만으로라도 돌 수 있어야 한다
  if (!getToken()) {
    note('토큰이 없습니다 — [진단] → PC 전송에서 넣으세요', 'warn');
    startConfirmWalk();
    return;
  }
  note('PC가 엑셀에서 가져오는 중…');
  let id;
  try {
    id = await sync.requestPrint('pull');
  } catch (err) {
    if (seq !== pullSeq) return;
    note(`가져오기를 보내지 못했습니다: ${err.message}`, 'warn');
    beep('error');
    refreshCheck();
    startConfirmWalk();
    return;
  }
  // ★ [2026-12-27] '아직 찾을 차' 는 가져오기를 보낸 **다음에** 부탁한다. 먼저 보내면 PC 가
  //   그것부터 하느라 A 저장을 두 번 시켜, 서서 기다리는 가져오기가 그만큼 늦었다.
  refreshCheck();

  const until = Date.now() + 300000;
  while (Date.now() < until) {
    await new Promise((r) => setTimeout(r, 3000));
    let got = null;
    if (seq !== pullSeq) return;
    try { got = await sync.readPulled(); } catch (_) { continue; }
    if (seq !== pullSeq) return;
    if (!got || got.id !== id) continue;
    $('aOff').hidden = !got['A꺼짐'];      // 받기는 됐어도 넣을 때 막힌다 — 돌기 전에 알린다
    // 한 대도 없으면 잘못 읽은 것이다 — 깔면 폰에 있던 판이 통째로 비워진다
    if (!Object.keys(got.entries || {}).length) {
      note('엑셀에서 한 대도 못 받았습니다 — 폰에 있던 것을 그대로 둡니다', 'warn');
      beep('warn');
      startConfirmWalk();
      return;
    }

    // [2026-12-07] 임시 저장 — 엑셀로 덮기 전에 폰에 있던 1회차를 따로 남겨 둔다.
    // 사무실에서 손으로 넣다 틀렸거나 엉뚱한 칸을 건드렸으면 이것과 견주어 드러난다.
    // 처음 한 번만 남긴다 (다시 가져와도 원래 1회차가 기준이다).
    if (!session.sent) {
      session.sent = {};
      for (const [spot, e] of Object.entries(session.entries)) {
        if (e && e.plate) session.sent[spot] = e.plate;
      }
    }
    const 다른곳 = [];
    for (const [spot, plate] of Object.entries(session.sent)) {
      const x = got.entries[spot] && got.entries[spot].plate;
      if (x !== plate) 다른곳.push(`${spotName(Number(spot))} 폰 ${plate}→엑셀 ${x || '비었음'}`);
    }

    // ★ [2026-12-07] 엑셀이 기준이다 — 합치지 않고 바꾼다. 폰에 있던 번호가 엑셀엔 다른 자리에 있으면
    //   합칠 때 한 대가 두 자리에 남아 그대로 다시 넣으면 중복이 쏟아졌다. 번호 있는 칸만 지운다
    //   (공차·승용차 표시는 엑셀에 안 적으므로 그대로 둔다).
    for (const [spot, e] of Object.entries(session.entries)) {
      if (e && e.plate && !(spot in got.entries)) setEntry(session, spot, null);
    }

    // 받아 온 것은 밑바탕이다 — 1회차로 깔아 두면 인쇄물에서 흐리게 나오고,
    // 지금부터 고치거나 더하는 것만 2회차로 진하게 나온다.
    for (const [spot, e] of Object.entries(got.entries)) {
      setEntry(session, spot, { ...e, round: 1, method: 'excel' });
    }
    localStorage.setItem(PULLED_KEY(YARD.id), JSON.stringify({
      date: session.date, at: new Date().toTimeString().slice(0, 5), n: Object.keys(got.entries).length,
    }));
    cursor = FIRST;
    saveCursor();
    saidSeg = null;
    repaintAll();
    renderHud();
    note(`엑셀에서 ${Object.keys(got.entries).length}대를 받았습니다 — ${spotName(cursor)}번부터`);
    if (다른곳.length) {
      const 앞 = 다른곳.slice(0, 5).join(' · ');
      note(`⚠ 엑셀이 내가 보낸 것과 다른 곳 ${다른곳.length}곳: ${앞}${다른곳.length > 5 ? ' 외' : ''}`, 'warn');
      beep('warn');
    } else {
      beep('done');
    }
    startConfirmWalk();
    return;
  }
  note('PC 응답이 없습니다 — sctc-copy 가 켜져 있는지 확인하세요', 'warn');
  beep('warn');
  startConfirmWalk();
}

// ---------------------------------------------------------------- 일지 보관

/**
 * 일지 목록. 쌓이면 한없이 길어지므로 **연 > 월** 로 접어서 보여 준다.
 * 최근 것부터 보도록 연도도 달도 내림차순이고, 이번 달만 펼쳐 둔다.
 * 묶음마다 지우기를 두어 지난 달 것을 한 번에 치울 수 있다.
 */
function renderLogList() {
  const ul = $('logList');
  const logs = listLogs();
  if (!logs.length) {
    ul.innerHTML = '<li class="log-empty">저장된 일지가 없습니다</li>';
    return;
  }

  const byYear = new Map();
  for (const l of logs) {
    const [year, month] = [l.date.slice(0, 4), l.date.slice(0, 7)];
    if (!byYear.has(year)) byYear.set(year, new Map());
    const months = byYear.get(year);
    if (!months.has(month)) months.set(month, []);
    months.get(month).push(l);
  }

  const desc = (a, b) => (a < b ? 1 : a > b ? -1 : 0);
  const thisMonth = workDate().slice(0, 7);

  const dayRow = (l) => {
    const time = new Date(l.savedAt).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' });
    const today = l.date === workDate() ? '<span class="log-today">오늘</span>' : '';
    const day = Number(l.date.slice(8));
    return `<li>
      <div class="log-when"><b>${day}일</b>${today}
        <span class="log-meta">${time} 저장 · 1회차 ${l.counts[0]}대 · 2회차 ${l.counts[1]}대 · 대상 ${l.targets}대</span></div>
      <button class="log-load" data-date="${l.date}">불러오기</button>
      <button class="log-del" data-del="${l.date}" aria-label="지우기">✕</button>
    </li>`;
  };

  ul.innerHTML = [...byYear.keys()].sort(desc).map((year) => {
    const months = byYear.get(year);
    const count = [...months.values()].reduce((n, days) => n + days.length, 0);
    const inner = [...months.keys()].sort(desc).map((month) => {
      const days = months.get(month).sort((a, b) => desc(a.date, b.date));
      return `<details class="log-month"${month === thisMonth ? ' open' : ''}>
        <summary>${Number(month.slice(5))}월 <span class="log-meta">${days.length}일치</span>
          <button class="log-del-many" data-del-many="${month}" aria-label="${month} 전부 지우기">묶음 지우기</button>
        </summary>
        <ul class="log-days">${days.map(dayRow).join('')}</ul>
      </details>`;
    }).join('');
    return `<li><details class="log-year" open>
      <summary>${year}년 <span class="log-meta">${count}일치</span>
        <button class="log-del-many" data-del-many="${year}" aria-label="${year}년 전부 지우기">묶음 지우기</button>
      </summary>${inner}</details></li>`;
  }).join('');
}

function doSaveLog() {
  const counts = ROUNDS.map((r) => countRound(session.entries, r));
  if (!counts.some(Boolean)) {
    $('logSaveNote').textContent = '입력된 자리가 없어 저장할 것이 없습니다.';
    beep('error');
    return;
  }
  // 지우기는 두 차고지를 함께 지우므로 남기는 것도 둘 다 남긴다
  saveLog(session, targets, workDate(), loadSession(OLD_YARD ? 'new' : 'old', session.date, 1));
  sync.flush();
  // 일지를 저장했다는 것은 오늘을 마무리했다는 뜻이다. 다만 지우는 것은 되돌릴 수 없으니 묻는다.
  $('logReset').hidden = false;
  $('logSaveNote').textContent =
    `${workDate()} 저장 완료 — 1회차 ${counts[0]}대 · 2회차 ${counts[1]}대 · 대상 ${targets.length}대`;
  renderLogList();
  beep('done');
}

/** 저장해 둔 날짜의 배치와 대상 목록을 지금 화면으로 되살린다 */
function doLoadLog(date) {
  const rec = readLog(date);
  if (!rec) return;

  if (!restoreLog(rec, session, SPOT_BY_XL)) {
    // 다른 차고지 번호를 이 배치도에 깔면 전부 엉뚱한 칸이 된다
    $('logSaveNote').textContent = `${date} 일지에는 ${차고지말[YARD.id]}차고지 판이 없습니다 — 차고지를 바꾼 뒤 불러오세요.`;
    renderLogList();
    beep('error');
    return;
  }
  targets = (rec.targets || []).map((t) =>
    (typeof t === 'string' ? { plate: t, kind: 'cctv' } : t));
  saveTargets();

  cursor = firstEmptySpot();
  saveCursor();
  repaintAll();
  renderHud();
  renderTargetBadge();
  $('logSheet').hidden = true;
  note(`${date} 일지를 불러왔습니다 — 모두 ${countFilled(session)}대`);
  beep('ok');
}

// ---------------------------------------------------------------- 진단

/** 속도를 한 단계 돌리고(소리로 들려주고) 화면을 새 값으로 다시 그린다 */
function openDiagAfter(change) {
  change();
  openDiag();
}

function syncText() {
  const st = syncState;
  if (st.state === 'notoken') return '토큰 없음 — 눌러서 넣기';
  if (st.state === 'fail') return `실패: ${st.detail} — 눌러서 다시`;
  if (st.state === 'ok') {
    const t = `${String(st.at.getHours()).padStart(2, '0')}:${String(st.at.getMinutes()).padStart(2, '0')}`;
    return `${t} 올림 — 눌러서 지금 올리기`;
  }
  return '아직 안 올림 — 눌러서 지금 올리기';
}

function openDiag() {
  const rows = [
    ['음성 인식 지원', isSupported(), isSupported() ? '사용 가능' : '미지원'],
    ['보안 연결(HTTPS)', window.isSecureContext, window.isSecureContext ? '정상' : '마이크 사용 불가'],
    ['음성 넘어가는 속도', true, `${SETTLE[settleIdx].label} (${SETTLE[settleIdx].ms}ms) — 눌러서 바꾸기`, 'settle'],
    ['키패드 숫자 읽기', keyTtsOn, keyTtsOn ? '켜짐 — 눌러서 끄기' : '꺼짐 — 눌러서 켜기', 'keytts'],
    ['└ 숫자 읽는 속도', true, `${rate.digit}배 — 눌러서 바꾸기`, 'digitrate'],
    ['1회차 구역 안내 음성', ttsOn, ttsOn ? '켜짐 — 눌러서 끄기' : '꺼짐 — 눌러서 켜기', 'tts'],
    ['└ 자리·번호 읽는 속도', true, `${rate.say}배 — 눌러서 바꾸기`, 'sayrate'],
    ['번호 넣으면 키패드 닫기', closePadOn, closePadOn ? '닫음 — 지도가 바로 보임' : '열어 둠 — 계속 입력',
     'closepad'],
    ['화면 꺼짐 방지', 'wakeLock' in navigator, 'wakeLock' in navigator ? '지원' : '미지원'],
    ['홈화면 설치 상태', window.navigator.standalone === true, window.navigator.standalone ? '설치됨' : '사파리 탭'],
    ['네트워크', navigator.onLine, navigator.onLine ? '온라인' : '오프라인 — 음성 불가'],
    ['PC 전송', syncState.state === 'ok' || syncState.state === 'idle', syncText(), 'sync'],
  ];
  $('diagBody').innerHTML = rows.map(([k, ok, v, act]) => {
    const sub = k.startsWith('└') ? ' sub' : '';
    return `<div class="diag-row${act ? ' toggle' : ''}${sub}"${act ? ` data-act="${act}"` : ''}>`
      + `<b>${k}</b><span class="${ok ? 'ok' : 'no'}">${v}</span></div>`;
  }).join('') +
  `<div class="diag-row"><b>저장된 순회</b><span>${workDate()} · ${countFilled(session)}건</span></div>`;

  $('diagLog').innerHTML = heardLog.length
    ? heardLog.map((l) => `<li>${l.replace(/</g, '&lt;')}</li>`).join('')
    : '<li>아직 인식된 내용이 없습니다</li>';

  $('diagBuild').textContent = BUILD;
  $('diagSheet').hidden = false;
}

/**
 * 새 버전이 올라왔는지 확인하고, 올라왔으면 알아서 새로 받는다.
 *
 * 사파리는 옛 파일을 꽤 오래 붙잡고 있어서 새로고침만으로는 풀리지 않는다.
 * version.json 만 캐시를 완전히 건너뛰고 받아와 지금 돌고 있는 것과 비교한다.
 * 같은 버전으로 두 번 새로 받는 일이 없도록 한 번 시도한 것은 기억해 둔다.
 */
async function checkForUpdate() {
  let remote;
  try {
    const res = await fetch(`version.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) return;
    remote = (await res.json()).build;
  } catch (_) {
    return;   // 전파가 없으면 그냥 지금 것으로 쓴다
  }
  if (!remote || remote === BUILD) return;

  if (sessionStorage.getItem('busyard:tried') === remote) {
    // 이미 받아봤는데도 그대로다. 무한 새로고침 대신 사용자에게 알린다.
    note('새 버전이 있습니다 — 진단에서 "최신 버전 받기"', 'warn');
    return;
  }
  sessionStorage.setItem('busyard:tried', remote);
  try { sessionStorage.setItem(GOT_KEY, remote); } catch (_) { /* 꽉 찼어도 받기는 한다 */ }
  await forceUpdate();
}

/**
 * 사파리와 서비스 워커가 옛 파일을 붙잡고 있을 때 쓴다.
 * 캐시와 서비스 워커를 전부 지우고 주소에 새 값을 붙여 다시 받는다.
 * 입력해 둔 순회 데이터(localStorage)는 건드리지 않는다.
 */
/**
 * [최신 버전 받기] 를 눌렀을 때.
 *
 * ★ [2026-11-01 둘째] 전에는 바로 캐시를 지우고 다시 받았다. 이미 최신이어도
 *   화면이 한 번 껌벅이고 돌아올 뿐이라, 받은 것인지 받을 것이 없는 것인지
 *   알 수가 없었다 ("눌러도 그냥 메인으로 빠져나온다"). 이제 먼저 알아보고 글로
 *   대답한다. 새 것이 있을 때만 받으러 가고, 돌아오면 받았다고 알려 준다.
 */
async function 판올림누르기() {
  const btn = $('diagUpdate');
  const 글 = (말, 꼴) => {
    const el = $('diagUpdateMsg');
    if (el) { el.textContent = 말; el.className = 'diag-update-msg' + (꼴 ? ' ' + 꼴 : ''); }
  };
  const 되돌리기 = () => { btn.textContent = '최신 버전 받기'; btn.disabled = false; };
  btn.textContent = '알아보는 중…';
  btn.disabled = true;
  글('');

  let remote = null;
  try {
    const res = await fetch(`version.json?t=${Date.now()}`, { cache: 'no-store' });
    if (res.ok) remote = (await res.json()).build;
  } catch (_) { /* 전파가 없다 */ }

  if (!remote) {
    글('전파가 닿지 않습니다 — 지금 것을 그대로 씁니다.', 'no');
    되돌리기();
    return;
  }
  if (remote === BUILD) {
    글(`이미 최신입니다 (${BUILD}).`, 'ok');
    되돌리기();
    return;
  }
  글(`새 버전 ${remote} 을 받습니다…`);
  try { sessionStorage.setItem(GOT_KEY, remote); } catch (_) { /* 꽉 찼어도 받기는 한다 */ }
  await forceUpdate();
}

/** 받고 돌아왔는지 알려 준다 — 새로 뜬 뒤 한 번 */
function 받은결과알리기() {
  let 받을것 = null;
  try { 받을것 = sessionStorage.getItem(GOT_KEY); } catch (_) { return; }
  if (!받을것) return;
  try { sessionStorage.removeItem(GOT_KEY); } catch (_) { /* 지우지 못해도 그냥 간다 */ }
  if (받을것 === BUILD) note(`새 버전 ${BUILD} 을 받았습니다.`);
  else note(`${받을것} 을 받지 못했습니다 — 지금은 ${BUILD} 입니다. 다시 눌러 보세요.`, 'warn');
}

async function forceUpdate() {
  const btn = $('diagUpdate');
  if (btn) { btn.textContent = '받는 중…'; btn.disabled = true; }
  try {
    if ('serviceWorker' in navigator) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map((r) => r.unregister()));
    }
    if (window.caches) {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    }
  } catch (_) { /* 지우기에 실패해도 아래 재요청은 해본다 */ }

  const url = new URL(location.href);
  url.searchParams.set('v', Date.now().toString(36));
  location.replace(url.toString());
}

// ---------------------------------------------------------------- 인쇄

// 인쇄도 엑셀 입력도 사무실 PC 가 한다. 폰은 판과 요청을 GitHub 에 올리고,
// PC(sctc-copy 안의 tools/inbox.py)가 받아 종이로 뽑거나 운영관리 엑셀에 넣고 결과를 남긴다.
//
//   종이 인쇄 — 원본 엑셀에 채워 기본 프린터로
//   엑셀 입력 — 그날 "입출차 운영관리" 의 6차고지 칸에 그대로 (손으로 옮겨 적던 일)
// 종이는 금방 나오지만, 운영관리 엑셀은 파일이 무거워 여는 데만 30초가 넘는다
const WAIT_MS = { paper: 90000, excel: 300000, final: 300000 };
let dupAcked = '';          // 그대로 보내겠다고 한 번 더 누른 중복
let printing = false;   // 보낸 요청의 결과를 기다리는 중

function printMsg(text, kind) {
  $('printMsg').textContent = text;
  $('printMsg').className = 'print-msg' + (kind ? ' ' + kind : '');
}

/** 인쇄 시트를 연다. 무엇을 할지는 시트 안에서 고른다. */
function openPrint() {
  const done = countFilled(session);
  if (done === 0) { note('입력된 자리가 없습니다', 'warn'); beep('error'); return; }
  const r2 = countRound(session.entries, 2);
  $('printCount').textContent = r2 > 0
    ? `모두 ${done}자리 — 2회차 ${r2}자리는 진하게, 1회차는 흐리게`
    : `${done}자리 입력됨 · ${ALL - done}자리 비어 있음`;
  if (!printing) printMsg(getToken() ? '' : '토큰이 없습니다 — [진단] → PC 전송에서 넣으세요',
    getToken() ? '' : 'no');
  renderMissing();
  // 2회차에서는 엑셀에 넣으면서 인쇄까지 한 번에 간다. 단추 이름도 그렇게 적어
  // 두 번 누를 일이 없게 한다.
  $('printExcel').textContent = round === 2
    ? '운영관리 엑셀에 넣고 인쇄까지'
    : '운영관리 엑셀에 넣기';
  $('printSheet').hidden = false;
}

// ---------------------------------------------------------------- 사진 보내기

// 사진은 찍힌 그대로 보낸다. 파손 자리를 확대해서 봐야 하므로 줄이지 않는다.

/** 바이트를 GitHub 이 받는 base64 로. 큰 파일에서 한 번에 펼치면 스택이 넘친다. */
async function toBase64(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let bin = '';
  for (let i = 0; i < bytes.length; i += 8192) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
  }
  return btoa(bin);
}

function fileMsg(text, kind) {
  $('fileMsg').textContent = text;
  $('fileMsg').className = 'send-msg' + (kind ? ' ' + kind : '');
}

let sending = false;
let picked = [];            // 고른 것 — [보내기] 를 누를 때까지 쥐고 있는다

const sizeText = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`);

/** 고른 목록을 보여 준다. state[i] 는 'ok' 보냄 / 'no' 못 보냄 */
function renderPicked(state = {}) {
  const ul = $('fileList');
  ul.innerHTML = '';
  for (const [i, f] of picked.entries()) {
    const li = document.createElement('li');
    const nm = document.createElement('span');
    nm.className = 'nm';
    nm.textContent = f.name;
    const sz = document.createElement('span');
    sz.className = 'sz';
    sz.textContent = sizeText(f.size);
    const st = document.createElement('span');
    st.className = 'st' + (state[i] ? ' ' + state[i] : '');
    st.textContent = { ok: '보냄', no: '못 보냄' }[state[i]] || '';
    li.append(nm, sz, st);
    ul.appendChild(li);
  }
  $('fileSend').disabled = sending || picked.length === 0;
  $('fileSend').textContent = picked.length ? `${picked.length}개 보내기` : '보내기';
}

/** 사진 보내기 시트를 연다 */
function openFiles() {
  picked = [];
  renderPicked();
  fileMsg(getToken() ? '' : '토큰이 없습니다 — [진단] → PC 전송에서 넣으세요',
    getToken() ? '' : 'no');
  $('fileSheet').hidden = false;
}

/** 쥐고 있던 것을 하나씩, 찍힌 그대로 PC 다운로드 폴더로 보낸다 */
async function sendFiles() {
  if (sending || !picked.length) return;
  if (!getToken()) {
    fileMsg('토큰이 없습니다 — [진단] → PC 전송에서 넣으세요', 'no');
    beep('error');
    return;
  }
  sending = true;
  const state = {};
  let sent = 0;
  renderPicked(state);
  try {
    for (const [i, file] of picked.entries()) {
      fileMsg(`보내는 중 ${i + 1}/${picked.length} — ${file.name} (${sizeText(file.size)})`);
      await sync.sendFile(file, await toBase64(file));
      state[i] = 'ok';
      sent += 1;
      renderPicked(state);
    }
    fileMsg(`${sent}개를 PC 다운로드 폴더로 보냈습니다`, 'ok');
    beep('done');
  } catch (err) {
    state[sent] = 'no';
    fileMsg(`${sent}개까지 보냈습니다 — ${err.message}`, 'no');
    beep('error');
  } finally {
    sending = false;
    renderPicked(state);
  }
}

const PRINT_LABEL = {
  paper: ['인쇄했습니다', 'PC가 인쇄하는 중…', '인쇄를 보냈습니다'],
  excel: ['엑셀에 넣었습니다', 'PC가 엑셀에 넣는 중…', '엑셀에 넣으라고 보냈습니다'],
  final: ['최종 인쇄했습니다', 'PC가 엑셀에 넣고 그대로 뽑는 중…', '최종 인쇄를 보냈습니다'],
};

// 보낸 것을 적어 둔다. 폰을 닫아도 PC 는 하던 일을 마치고, 다음에 앱을 열면
// 그때 결과를 찾아서 보여 준다 — 손에 들고 기다리지 않아도 된다.
const SENT_KEY = 'busyard:sent';

// ★ [2026-11-03] 엑셀 넣기와 종이 인쇄를 연달아 누를 수 있다 — 보낸 것을 목록으로 쥔다.
const loadSent = () => { try { return pendingList(JSON.parse(localStorage.getItem(SENT_KEY))); } catch (_) { return []; } };
const saveSent = (list) => { if (list.length) localStorage.setItem(SENT_KEY, JSON.stringify(list)); else localStorage.removeItem(SENT_KEY); };
const addSent = (s) => saveSent([...loadSent().filter((x) => x.id !== s.id), s]);
const dropSent = (id) => saveSent(loadSent().filter((x) => x.id !== id));
const isSent = (id) => loadSent().some((x) => x.id === id);

// ---------------------------------------------------------------- PC 알림 (HDD 복사 완료)

// ★ [2026-12-01] 앱이 닫혀 있어도 PC 가 알릴 수 있게 이 폰을 등록한다. 보내는 쪽은 sctc-copy\아이폰알림.py.
//   아래는 공개 열쇠라 코드에 있어도 된다 (보내는 데 필요한 비밀 열쇠는 PC 에만 있다).
const PUSH_KEY = 'BHq3idXOGO0EzNSE2pD220ccAzHzP6OGmEQXlaTqJQo2rMOabYr1sEZuBUigEBB3eUkT1xo-n0FJBNh0NRqY9Z0';

function pushMsg(text, kind) {
  $('pushMsg').textContent = text;
  $('pushMsg').className = 'diag-update-msg' + (kind ? ' ' + kind : '');
}

async function enablePush() {
  try {
    if (!('PushManager' in window) || !('Notification' in window)) {
      pushMsg('이 화면에서는 안 됩니다 — 홈 화면에 추가한 차고지 앱에서 누르세요 (iOS 16.4 이상)', 'no');
      return;
    }
    if (!getToken()) { pushMsg('토큰이 없습니다 — 먼저 PC 전송에서 넣으세요', 'no'); return; }
    // 권한 묻기는 누른 손길 바로 뒤여야 한다
    if (await Notification.requestPermission() !== 'granted') {
      pushMsg('알림이 거절되어 있습니다 — 아이폰 설정 → 알림 → 차고지 에서 켜 주세요', 'no');
      return;
    }
    pushMsg('등록하는 중…');
    const reg = await navigator.serviceWorker.ready;
    const key = Uint8Array.from(atob(PUSH_KEY.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    await sync.sendPush(sub.toJSON());
    pushMsg('켰습니다 — HDD 복사가 끝나면 알림이 옵니다 (무음 스위치면 소리는 안 납니다)', 'ok');
  } catch (err) {
    pushMsg(`켜지 못했습니다: ${err.message || err}`, 'no');
  }
}

/** 화면이 꺼져 있거나 다른 앱을 보고 있을 때 — 알림으로 띄운다 (허락한 경우만) */
async function notifyResult(title, body, tag) {
  try {
    if (!document.hidden || !('Notification' in window) || Notification.permission !== 'granted') return;
    const reg = await navigator.serviceWorker?.ready;
    if (reg) await reg.showNotification(title, { body, tag, vibrate: [200, 100, 200], renotify: true });
  } catch (_) { /* 알림을 못 띄워도 화면 결과는 그대로다 */ }
}

/** 결과를 화면·소리·말·진동으로. "차찾아" 가 있으면 눈에 띄게 (다시 나가야 하므로) */
function showResult(what, st, id) {
  const label = (PRINT_LABEL[what] || PRINT_LABEL.paper)[0];
  const 말 = resultSpeech(what, st);
  if (st.state !== 'done') {
    printMsg(`PC가 하지 못했습니다: ${st.msg}`, 'no');
    beep('error');
    navigator.vibrate?.([400, 150, 400]);
  } else {
    const hunt = (st.msg || '').includes('차찾아') && !(st.msg || '').includes('차찾아 없음');
    const bad = hunt || (st.msg || '').includes('인쇄 못 함');
    printMsg(`${label} — ${st.msg}`, bad ? 'no' : 'ok');
    beep(bad ? 'warn' : 'done');
    navigator.vibrate?.(bad ? [200, 100, 200, 100, 200] : [150]);
  }
  setTimeout(() => speak(말, { interrupt: false }), 450);   // 삑 소리 뒤에 말로
  notifyResult(st.state === 'done' ? '✅ 차고지 결과' : '⚠ 차고지 결과', 말, id);
}

/** 보내 둔 것이 있으면 결과를 찾아본다 (앱을 열 때, 그리고 화면을 다시 켤 때) */
async function checkSent({ quiet = false } = {}) {
  // 하루가 지난 것은 잊는다 — 그 결과는 이미 PC 쪽에서 끝난 일이다
  const list = loadSent().filter((s) => Date.now() - s.at <= 86400000);
  saveSent(list);
  if (!list.length) return;
  let st = null;
  try { st = await sync.readStatus(); } catch (_) { return; }
  let 받음 = false;
  for (const sent of list) {
    const 결과 = findStatus(st, sent.id);
    if (!결과) {
      if (!quiet) printMsg(`${(PRINT_LABEL[sent.what] || PRINT_LABEL.paper)[1]}`);
      continue;                     // 아직 하는 중 — 그대로 둔다
    }
    dropSent(sent.id);
    $('printSheet').hidden = false;
    showResult(sent.what, 결과, sent.id);
    받음 = true;
  }
  if (받음) fetchCheck();          // 넣고 나면 점검 대상도 새로 받는다
}

async function doPrint(what) {
  if (printing) return;   // 이미 보낸 것을 기다리는 중 — 두 번 하지 않는다
  // 2회차가 끝나면 어차피 인쇄를 한다. 엑셀에 넣고 또 인쇄를 누르면 그 긴 길을
  // 두 번 가는 셈이라, 2회차에서는 한 번에 넣고 뽑는다 ('final' 이 그 일을 한다).
  if (what === 'excel' && round === 2) what = 'final';
  if (!getToken()) {
    printMsg('토큰이 없습니다 — [진단] → PC 전송에서 넣으세요', 'no');
    beep('error');
    return;
  }

  // ★ [2026-11-08] 같은 번호가 두 자리에 있으면 보내기 전에 긴급하게 알린다 (B5 와 B2 에 1351).
  //   고친 뒤 다시 누르면 보낸다. 그대로 보내야 하면 같은 중복에서 한 번 더 누르면 보낸다.
  const dups = findDuplicates(session.entries, spotName);
  if (dups.length && dupKey(dups) !== dupAcked) {
    dupAcked = dupKey(dups);
    const 글 = dups.map((d) => `${d.plate} (${d.spots.join(', ')})`).join(' · ');
    printMsg(`⚠ 같은 번호가 두 자리에 있습니다: ${글} — 고친 뒤 다시 누르세요. 그대로 보내려면 한 번 더 누르세요`, 'no');
    beep('error');
    setTimeout(() => beep('error'), 350);
    navigator.vibrate?.([300, 120, 300, 120, 300]);
    speak(`중복 번호가 있습니다. ${dups.map((d) => d.spots.join(' 과 ')).join(', ')}`, { interrupt: true });
    return;
  }

  // 아직 못 본 차가 있으면 보내기 전에 짚어 준다. 막지는 않는다 — 판단은 사람이 한다.
  const got = missingCars();
  if (got && got.miss.length) {
    const head = got.miss.slice(0, 12).join(', ');
    const more = got.miss.length > 12 ? ` 외 ${got.miss.length - 12}대` : '';
    printMsg(`아직 못 본 차 ${got.miss.length}대 — ${head}${more}`, 'no');
    beep('warn');
  }

  // 화면을 끈 사이 결과가 오면 알림으로 — 처음 한 번만 묻는다 (누른 손길이 있을 때 물어야 한다)
  try { if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission(); } catch (_) { /* 묻지 못해도 그만 */ }

  printing = true;
  if (!(got && got.miss.length)) printMsg('PC로 보내는 중…');
  let id;
  try {
    id = await sync.requestPrint(what);
  } catch (err) {
    printing = false;
    printMsg(`보내지 못했습니다: ${err.message} — 다시 누르세요`, 'no');
    beep('error');
    return;
  }
  printing = false;
  addSent({ id, what, at: Date.now() });
  printMsg(`${PRINT_LABEL[what][2]} — 폰을 닫으셔도 됩니다. PC가 알아서 마칩니다.`, 'ok');
  beep('ok');                 // 보냈다는 소리 — 결과(done) 소리와 다르게

  // 화면을 보고 있는 동안에는 결과가 오면 바로 보여 준다. 꺼도 그만이다.
  const until = Date.now() + WAIT_MS[what];
  while (Date.now() < until) {
    await new Promise((r) => setTimeout(r, 3000));
    if (!isSent(id)) return;                       // 다른 곳에서 이미 받아 보여 줬다
    let st = null;
    try { st = await sync.readStatus(); } catch (_) { continue; }
    const 결과 = findStatus(st, id);
    if (!결과) continue;
    dropSent(id);
    showResult(what, 결과, id);
    return;
  }
}

// ---------------------------------------------------------------- 시작

function init() {
  document.body.classList.toggle('yard-old', OLD_YARD);
  if (OLD_YARD) $('hudUnit').textContent = spotZone(cursor);
  renderRound();

  buildMap($('map'), 'live');
  setupZoom();
  repaintAll();
  renderHud();
  renderTargetBadge();
  if (countFilled(session) > 0) note(`이어서 ${spotName(cursor)}번부터 입력합니다`);
  받은결과알리기();   // 새 버전을 받으러 갔다 돌아온 길이면 그 결과를 알려 준다

  if (round === 2) {
    // 2회차 도중에 앱이 다시 뜨는 일이 있다 (화면을 오래 꺼 두거나 새 버전을 받을 때).
    // 그때도 돌던 자리에서 확인 걸음을 이어 간다 — 키패드를 손으로 다시 열 일이 없게.
    startConfirmWalk();
    if (!pulledInfo()) note(`엑셀을 아직 못 받았습니다 — [${차고지말[YARD.id]}] 를 눌러 받으세요`, 'warn');
  }

  $('btnYardOld').addEventListener('click', () => { primeAudio(); tapYard('old'); });
  $('btnYardNew').addEventListener('click', () => { primeAudio(); tapYard('new'); });
  $('aOff').addEventListener('click', () => { $('aOff').hidden = true; });
  $('roundClose').addEventListener('click', () => { $('roundSheet').hidden = true; });
  $('roundStay').addEventListener('click', () => {
    primeAudio();
    $('roundSheet').hidden = true;
    if (!pulling) startConfirmWalk();
  });
  $('roundPull').addEventListener('click', () => { primeAudio(); tapPullAgain(); });
  $('roundFirst').addEventListener('click', () => { $('roundSheet').hidden = true; switchRound(1); });
  $('btnMic').addEventListener('click', toggleMic);
  $('btnBack').addEventListener('click', () => { primeAudio(); goBack(); });
  $('btnVacant').addEventListener('click', () => { primeAudio(); markVacant(); });
  $('btnNext').addEventListener('click', () => { primeAudio(); goNext(); });
  $('btnPad').addEventListener('click', () => openPad(cursor));
  $('btnPrint').addEventListener('click', openPrint);
  $('printPaper').addEventListener('click', () => doPrint('paper'));
  $('printExcel').addEventListener('click', () => doPrint('excel'));
  $('printFinal').addEventListener('click', () => doPrint('final'));
  $('btnDiag').addEventListener('click', openDiag);
  $('btnPush').addEventListener('click', enablePush);
  // ---- 차량번호 찾기 ----
  let findDigits = '';
  const renderFind = () => {
    document.querySelectorAll('#findDisplay .slot').forEach((el, i) => {
      el.textContent = findDigits[i] || '_';
      el.classList.toggle('set', Boolean(findDigits[i]));
    });
    const box = $('findResults');
    if (!findDigits) {
      box.innerHTML = '<div class="find-none">숫자를 누르면 찾습니다</div>';
      return;
    }
    const hits = findSpots(findDigits);
    box.innerHTML = hits.length
      ? hits.map((h) => `<button class="find-hit" data-spot="${h.spot}"><b>${h.plate}</b><span>${spotName(h.spot)}번 자리</span></button>`).join('')
      : '<div class="find-none">입력된 차량 중에 없습니다</div>';
  };
  $('btnFind').addEventListener('click', () => {
    primeAudio();
    if (voice && voice.isOn()) voice.stop();
    findDigits = ''; renderFind();
    $('findSheet').hidden = false;
  });
  $('findClose').addEventListener('click', () => { $('findSheet').hidden = true; });
  $('findKeys').addEventListener('click', (ev) => {
    const k = ev.target.dataset.k;
    if (!k) return;
    if (k === 'clear') findDigits = '';
    else if (k === 'del') findDigits = findDigits.slice(0, -1);
    else if (findDigits.length < 3) findDigits += k;
    renderFind();
  });
  $('findResults').addEventListener('click', (ev) => {
    const btn = ev.target.closest('.find-hit');
    if (!btn) return;
    const n = Number(btn.dataset.spot);
    $('findSheet').hidden = true;
    highlightSpot(n);
    note(`${spotName(n)}번 자리 — ${session.entries[n].plate}`);
  });

  // ---- 일지 보관 ----
  $('btnLog').addEventListener('click', () => {
    primeAudio();
    $('logSaveNote').textContent = '';
    $('logReset').hidden = true;          // 저장한 뒤에만 묻는다
    renderLogList();
    $('diagSheet').hidden = true;   // [일지] 는 진단 안에 있다 — 겹쳐 뜨지 않게 닫는다
    $('logSheet').hidden = false;
  });
  $('logClose').addEventListener('click', () => { $('logSheet').hidden = true; });
  $('logSave').addEventListener('click', doSaveLog);

  // 일지에 남겼으니 오늘 것은 지워도 된다. 그래도 되돌릴 수 없는 일이라 한 번 더 누르게 한다.
  let resetArmed = false;
  const RESET_LABEL = $('logReset').textContent;
  $('logReset').addEventListener('click', () => {
    if (!resetArmed) {
      resetArmed = true;
      $('logReset').textContent = '정말 지울까요? 한 번 더 누르세요';
      setTimeout(() => {
        if (!resetArmed) return;
        resetArmed = false;
        $('logReset').textContent = RESET_LABEL;
      }, 4000);
      return;
    }
    resetArmed = false;
    $('logReset').textContent = RESET_LABEL;
    $('logReset').hidden = true;
    resetToday();
    $('logSheet').hidden = true;
    note(`일지에 남기고 전부 지웠습니다 — 1회차 ${spotName(FIRST)}번 자리부터 시작합니다.`);
  });

  // 불러오기는 지금 입력을 덮어쓰므로 한 번 더 묻는다
  let loadArmed = null;
  let delManyArmed = null;
  $('logList').addEventListener('click', (ev) => {
    const many = ev.target.dataset.delMany;
    if (many) {
      // 묶음 지우기는 여러 날을 한 번에 날린다. 한 번 더 눌러야 실행한다.
      ev.preventDefault();       // <summary> 안에 있어 그냥 두면 접혔다 펴진다
      if (delManyArmed !== many) {
        delManyArmed = many;
        ev.target.textContent = `${many} 전부 지울까요? 한 번 더`;
        ev.target.classList.add('armed');
        setTimeout(() => { if (delManyArmed === many) { delManyArmed = null; renderLogList(); } }, 4000);
        return;
      }
      delManyArmed = null;
      const n = deleteLogs(many);
      renderLogList();
      $('logSaveNote').textContent = `${many} 일지 ${n}일치를 지웠습니다.`;
      beep('back');
      return;
    }
    const del = ev.target.dataset.del;
    if (del) {
      deleteLog(del);
      renderLogList();
      return;
    }
    const date = ev.target.dataset.date;
    if (!date) return;
    if (loadArmed !== date) {
      renderLogList();
      loadArmed = date;
      const btn = $('logList').querySelector(`[data-date="${date}"]`);
      btn.textContent = '덮어씁니다. 한 번 더';
      btn.classList.add('armed');
      setTimeout(() => { if (loadArmed === date) { loadArmed = null; renderLogList(); } }, 4000);
      return;
    }
    loadArmed = null;
    doLoadLog(date);
  });

  // ---- 찾을 차량 ----
  let targetKindPick = 'cctv';
  $('kindPick').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button');
    if (!btn) return;
    targetKindPick = btn.dataset.kind;
    $('kindPick').querySelectorAll('button').forEach((b) =>
      b.classList.toggle('on', b.dataset.kind === targetKindPick));
  });

  let targetDigits = '';
  const renderTargetPad = () => {
    document.querySelectorAll('#targetDisplay .slot').forEach((el, i) => {
      el.textContent = targetDigits[i] || '_';
      el.classList.toggle('set', Boolean(targetDigits[i]));
    });
  };
  $('btnTargets').addEventListener('click', () => {
    primeAudio();
    targetDigits = ''; renderTargetPad(); renderTargetList();
    $('targetSheet').hidden = false;
  });
  $('targetClose').addEventListener('click', () => { $('targetSheet').hidden = true; });
  $('targetKeys').addEventListener('click', (ev) => {
    const k = ev.target.dataset.k;
    if (!k) return;
    if (k === 'clear') { targetDigits = ''; renderTargetPad(); beep('back'); return; }
    if (k === 'del') { targetDigits = targetDigits.slice(0, -1); renderTargetPad(); beep('back'); return; }
    if (targetDigits.length >= 3) return;
    targetDigits += k;
    renderTargetPad();
    if (keyTtsOn) speakDigit(k, rate.digit);   // 여기서도 무엇을 눌렀는지 귀로 확인
    if (targetDigits.length === 3) {
      const plate = '1' + targetDigits;
      if (targets.length >= MAX_TARGETS) {
        note(`찾을 차량은 ${MAX_TARGETS}대까지입니다`, 'warn');
        beep('error');
      } else if (targets.some((t) => t.plate === plate)) {
        beep('warn');
      } else {
        targets.push({ plate, kind: targetKindPick });
        saveTargets();
        repaintAll();
        beep('ok');
      }
      targetDigits = ''; renderTargetPad(); renderTargetList();
    }
  });
  $('targetList').addEventListener('click', (ev) => {
    const plate = ev.target.dataset.plate;
    if (!plate) return;
    targets = targets.filter((t) => t.plate !== plate);
    saveTargets();
    renderTargetList();
    repaintAll();
  });

  $('printClose').addEventListener('click', () => { $('printSheet').hidden = true; });

  $('btnMiss').addEventListener('click', () => {
    renderMissing();
    $('printSheet').hidden = false;
  });
  $('btnFiles').addEventListener('click', openFiles);
  $('fileClose').addEventListener('click', () => { $('fileSheet').hidden = true; });
  $('fileSend').addEventListener('click', () => sendFiles());

  $('filePick').addEventListener('change', (ev) => {
    // 고른 것을 더한다 — 사진 보관함과 파일을 나눠 골라 함께 보낼 수 있어야 한다
    picked = [...picked, ...ev.target.files];
    ev.target.value = '';          // 같은 사진을 다시 고를 수 있게 비운다
    fileMsg('');
    renderPicked();
  });

  $('padClose').addEventListener('click', closePad);
  // 찾기·대상 시트도 같은 .pad-keys 를 쓰므로 반드시 이 시트 안으로 한정한다
  // click 은 손을 뗄 때 오고, 빨리 연달아 치면 사파리가 두 번 톡으로 묶어 삼키기도 한다.
  // 닿는 순간 받아야 한 자리도 빠지지 않는다.
  document.querySelectorAll('#padSheet .pad-keys button').forEach((b) =>
    b.addEventListener('pointerdown', (ev) => { ev.preventDefault(); padKey(b.dataset.k); }));

  $('spotClose').addEventListener('click', () => { $('spotSheet').hidden = true; });
  $('spotGoto').addEventListener('click', () => {
    cursor = sheetSpot; saveCursor(); repaintAll(); renderHud();
    $('spotSheet').hidden = true;
    if (voice) voice.reset();
    note(`${spotName(cursor)}번 자리부터 입력합니다`);
  });
  $('spotPad').addEventListener('click', () => { $('spotSheet').hidden = true; openPad(sheetSpot); });
  $('spotVacant').addEventListener('click', () => {
    commit(sheetSpot, { plate: null, status: 'vacant', confidence: 'high', method: 'manual' }, { announce: false });
    $('spotSheet').hidden = true;
  });
  $('spotClear').addEventListener('click', () => {
    setEntry(session, sheetSpot, null);
    cursor = firstEmptySpot();
    saveCursor();
    repaintAll(); renderHud();
    $('spotSheet').hidden = true;
  });

  $('diagClose').addEventListener('click', () => { $('diagSheet').hidden = true; });
  $('diagUpdate').addEventListener('click', 판올림누르기);

  // 되돌릴 수 없는 일이라 두 번 눌러야 지워진다
  let clearArmed = false;
  // 되돌릴 라벨은 HTML 에 적힌 것을 그대로 쓴다 — 두 군데 적어 두면 어긋난다
  const CLEAR_LABEL = $('diagClear').textContent;
  const disarmClear = () => {
    clearArmed = false;
    $('diagClear').textContent = CLEAR_LABEL;
    $('diagClear').classList.remove('armed');
  };
  $('diagClear').addEventListener('click', () => {
    if (!clearArmed) {
      clearArmed = true;
      $('diagClear').textContent = '정말 지울까요? 한 번 더 누르세요';
      $('diagClear').classList.add('armed');
      setTimeout(() => {
        if (clearArmed) disarmClear();
      }, 4000);
      return;
    }
    disarmClear();
    resetToday();
    $('diagSheet').hidden = true;
    note(`전부 지웠습니다 — 1회차 ${spotName(FIRST)}번 자리부터 다시 시작합니다.`);
    beep('back');
  });
  $('diagBody').addEventListener('click', (ev) => {
    const row = ev.target.closest('.diag-row');
    if (!row || !row.dataset.act) return;
    primeAudio();

    // 속도는 바꾸는 즉시 그 속도로 들려준다 — 귀로 고르는 것이 빠르다
    if (row.dataset.act === 'tts') {
      ttsOn = !ttsOn;
      localStorage.setItem('busyard:tts', ttsOn ? '1' : '0');
      openDiag();
      if (ttsOn) speak('구역이 바뀔 때 자리를 읽어 드립니다', { rate: rate.say });
    } else if (row.dataset.act === 'keytts') {
      keyTtsOn = !keyTtsOn;
      localStorage.setItem('busyard:keytts', keyTtsOn ? '1' : '0');
      openDiag();
      if (keyTtsOn) speakDigit('7', rate.digit);
    } else if (row.dataset.act === 'sayrate') {
      openDiagAfter(() => speak(toKoreanSino('1734'), { rate: cycleRate('say') }));
    } else if (row.dataset.act === 'digitrate') {
      openDiagAfter(() => speakDigit('7', cycleRate('digit')));
    } else if (row.dataset.act === 'closepad') {
      closePadOn = !closePadOn;
      localStorage.setItem('busyard:closepad', closePadOn ? '1' : '0');
      openDiag();
    } else if (row.dataset.act === 'settle') {
      settleIdx = (settleIdx + 1) % SETTLE.length;
      localStorage.setItem('busyard:settlems', String(SETTLE[settleIdx].ms));
      if (voice) voice.setSettle(SETTLE[settleIdx].ms);
      openDiag();
    } else if (row.dataset.act === 'sync') {
      if (!getToken() || (syncState.detail || '').includes('토큰')) {
        const t = prompt('GitHub 토큰을 붙여 넣으세요 (PC 인쇄용 판 올리기)', '');
        if (t === null) return;
        setToken(t);
      }
      syncState = { state: 'idle' };
      openDiag();
      sync.flush();
    }
  });

  // 주머니에 넣느라 화면이 꺼지면 30초를 기다리지 않고 바로 올린다.
  // 다시 꺼내 볼 때는 새 버전이 올라왔는지도 본다 — 앱을 켜 둔 채 며칠을 보내면
  // 켤 때 한 번 하는 확인만으로는 옛 코드가 계속 돈다.
  let lastCheck = Date.now();
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (sync.pending()) sync.flush();
      return;
    }
    // ★ [2026-12-27] 앱을 켜 둔 채 날이 바뀌면 어제 판에 이어 적고 어제 날짜로 보냈다 — 오늘 판으로 다시 연다
    if (session.date !== workDate()) { location.reload(); return; }
    checkSent({ quiet: true });        // 주머니에 넣어 둔 사이에 PC 가 끝냈는지 본다
    if (Date.now() - lastCheck < 300000) return;
    lastCheck = Date.now();
    checkForUpdate();
  });

  [$('padSheet'), $('spotSheet'), $('diagSheet')].forEach((bg) =>
    bg.addEventListener('click', (ev) => {
      if (ev.target !== bg) return;
      if (bg.id === 'padSheet') closePad(); else bg.hidden = true;
    }));

  if (!isSupported()) handleStatus('unsupported');

  if ('serviceWorker' in navigator) {
    // updateViaCache:'none' — 서비스 워커 파일만은 사파리 캐시를 거치지 않게 한다
    navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' })
      .then((reg) => reg.update().catch(() => {}))
      .catch(() => {});
  }
  checkForUpdate();
  checkSent({ quiet: true });   // 지난번에 보내 둔 것이 끝났으면 그 결과를 보여 준다
  renderMissing();
  fetchCheck();                 // 1차 순찰 때 PC 가 내려보낸 "점검 대상" 을 받아 둔다
  // 2026-10-27: 앱을 열 때 A 에 '엑셀 한 번 저장' 을 부탁하던 것을 껐다.
  // 그 부탁은 쪽지를 남기지 않아, A 가 그 자리에서 멈춰도 아무도 모른다. 실제로
  // 01:41:50 에 그 부탁을 건넨 뒤 A 가 응답을 멈췄고, 11분 뒤 엑셀 입력이 3분을
  // 기다리다 실패했다. 꼭 필요한 일이 아니므로 뺀다 (askSaveOnce 는 남겨 둔다).
}

/**
 * 앱을 열면 A 컴퓨터에 '열어 둔 엑셀을 한 번 저장해 두라' 고 뒤에서 부탁한다.
 *
 * 사람이 A 컴퓨터에서 엑셀을 손으로 고쳐 두고 저장하지 않았으면, 사무실 PC 가 그
 * 파일을 읽을 때 옛 값을 본다 (저장될 때 함께 적히는 수식 결과를 읽기 때문이다).
 * 차찾아·점검 대상이 그 값을 쓰므로 순찰을 시작하는 참에 한 번 맞춰 둔다.
 *
 * 화면에는 아무것도 띄우지 않고, A 컴퓨터에도 창이 뜨지 않는다. 안 되면 그냥 넘어간다.
 */
function askSaveOnce() {
  if (!getToken()) return;
  // 지난번에 보내 둔 것의 결과를 아직 기다리는 중이면 건드리지 않는다 —
  // 같은 우편함(print.json)을 덮어써서 그 결과를 잃지 않게.
  if (loadSent().length) return;
  sync.requestSave().catch(() => {});
}

init();
