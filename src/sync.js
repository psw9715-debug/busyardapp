// 그날 판을 GitHub 저장소의 inbox 가지에 올려 둔다. 사무실 PC(tools/inbox.py, sctc-copy 안에서
// 돈다)가 받아간다. [인쇄] 를 누르면 인쇄 요청도 함께 올리고, PC 가 남긴 결과를 읽어 온다.
//
// 폰(LTE)과 PC(사내 유선)는 서로 직접 닿을 수 없어서, 둘 다 닿는 GitHub 에 놓고 간다.
// 앱이 배포되는 main 이 아니라 inbox 가지에 쓰므로 올려도 앱이 다시 배포되지 않는다.
// 쓰기에는 토큰이 필요하다. 저장소가 공개라 코드에 넣지 않고 폰에만 둔다.

const API = 'https://api.github.com/repos/psw9715-debug/busyardapp/contents/inbox';
const BRANCH = 'inbox';
const TOKEN_KEY = 'busyard:ghtoken';
const WAIT_MS = 30000;   // 입력이 멎고 이만큼 지나면 올린다

export const getToken = () => localStorage.getItem(TOKEN_KEY) || '';
export function setToken(t) {
  if (t) localStorage.setItem(TOKEN_KEY, t.trim());
  else localStorage.removeItem(TOKEN_KEY);
}

/** 인쇄에 쓰는 것만 추린다 */
export function boardPayload(session, cells = null) {
  const entries = {};
  for (const [n, e] of Object.entries(session.entries)) {
    entries[n] = { plate: e.plate, status: e.status, round: e.round || 1 };
    // 승용차는 전화번호가 알맹이다 — 이것이 빠지면 인쇄물에 아무것도 안 나온다
    if (e.phone) entries[n].phone = e.phone;
  }
  // 자리 번호 → 엑셀 칸 주소. 받는 쪽(A)이 자기 표 대신 이것으로 칸을 찾게 한다 (2026-12-07).
  return { date: session.date, yard: session.yard, layout: session.layout, updatedAt: session.updatedAt, entries,
    ...(cells ? { cells } : {}) };
}

/** GitHub 은 파일 내용을 base64 로 받는다. btoa 는 한글을 못 받으므로 UTF-8 바이트로 바꿔서 */
export function toBase64(text) {
  let bin = '';
  for (const b of new TextEncoder().encode(text)) bin += String.fromCharCode(b);
  return btoa(bin);
}

/**
 * getSession: 올릴 판을 돌려주는 함수
 * onStatus({ state: 'ok'|'fail'|'notoken', at, detail }) — 판 자동 올리기 결과
 */
export function createSync({ getSession, onStatus, getPatrol = () => null, getCells = () => null }) {
  let timer = null;
  let lastRequestAt = 0;   // 사람이 마지막으로 부탁한 때 (곁다리 저장 부탁이 덮지 않게)
  const shaByName = {};   // 같은 파일을 덮어쓰려면 지금 파일의 sha 가 필요하다

  const headers = () => ({ Authorization: `Bearer ${getToken()}`, Accept: 'application/vnd.github+json' });

  async function currentSha(name) {
    const res = await fetch(`${API}/${name}?ref=${BRANCH}`, { headers: headers(), cache: 'no-store' });
    if (res.status === 404) return undefined;
    if (!res.ok) throw new Error(res.status === 401 ? '토큰이 맞지 않음' : `확인 실패 ${res.status}`);
    return (await res.json()).sha;
  }

  // ★ [2026-12-27] 한 번에 하나씩 올린다. 두 개가 겹치면 GitHub 이 409 로 물리쳐,
  //   사람이 부탁한 것(가져오기·엑셀)이 곁다리 때문에 실패할 수 있었다.
  let 줄 = Promise.resolve();
  function put(...args) {
    const 이번 = 줄.then(() => putNow(...args));
    // 전파가 멎어 끝나지 않는 것이 뒤를 막지 않게 20초까지만 기다려 준다
    줄 = Promise.race([이번.catch(() => {}), new Promise((r) => setTimeout(r, 20000))]);
    return 이번;
  }

  /** inbox/<name> 에 obj 를 JSON 으로 쓴다 */
  async function putNow(name, obj, message) {
    if (!getToken()) throw new Error('토큰 없음');
    const body = (sha) => JSON.stringify({
      message, branch: BRANCH, content: toBase64(JSON.stringify(obj)), ...(sha ? { sha } : {}),
    });
    if (!(name in shaByName)) shaByName[name] = await currentSha(name);
    let res = await fetch(`${API}/${name}`, { method: 'PUT', headers: headers(), body: body(shaByName[name]) });
    if (res.status === 409 || res.status === 422) {
      // 다른 곳(PC)에서 먼저 바뀌었다 — 지금 sha 로 한 번만 다시
      shaByName[name] = await currentSha(name);
      res = await fetch(`${API}/${name}`, { method: 'PUT', headers: headers(), body: body(shaByName[name]) });
    }
    if (!res.ok) throw new Error(res.status === 401 ? '토큰이 맞지 않음' : `올리기 실패 ${res.status}`);
    shaByName[name] = (await res.json()).content.sha;
  }

  /**
   * 사진·파일 한 개를 우편함에 올린다 (inbox/files/<날짜>/<시각>-<이름>).
   * 사무실 PC 가 그것을 다운로드 폴더로 내리고 우편함에서 치운다.
   */
  async function putFile(file, base64, date) {
    if (!getToken()) throw new Error('토큰 없음');
    const safe = file.name.replace(/[\\/:*?"<>|]/g, '_').slice(-80);
    const stamp = new Date().toTimeString().slice(0, 8).replace(/:/g, '');
    const name = `files/${date}/${stamp}-${safe}`;
    const res = await fetch(`${API}/${encodeURI(name)}`, {
      method: 'PUT',
      headers: headers(),
      body: JSON.stringify({ message: `${date} 현장 사진 ${safe}`, branch: BRANCH, content: base64 }),
    });
    if (!res.ok) throw new Error(res.status === 401 ? '토큰이 맞지 않음' : `보내기 실패 ${res.status}`);
    return safe;
  }

  // 차고지마다 판이 따로다. 이름에 차고지를 넣지 않으면 서로 덮어쓴다.
  const boardName = (session) => `${session.date}-${session.yard}.json`;

  async function putBoard() {
    const session = getSession();
    await put(boardName(session), boardPayload(session, getCells()), `${session.date} ${session.yard} 순회판`);
  }

  async function upload() {
    timer = null;
    if (!getToken()) { onStatus({ state: 'notoken' }); return; }
    try {
      await putBoard();
      onStatus({ state: 'ok', at: new Date() });
    } catch (err) {
      onStatus({ state: 'fail', detail: err.message || String(err) });
    }
  }

  return {
    /** 입력이 있을 때마다 부른다. 멎고 30초 뒤 한 번 올린다. */
    schedule() {
      clearTimeout(timer);
      timer = setTimeout(upload, WAIT_MS);
    },
    /** 기다리지 않고 바로 올린다 */
    flush() {
      clearTimeout(timer);
      return upload();
    },
    /** 올릴 것이 남아 있는가 (앱이 가려질 때 바로 올리려고) */
    pending: () => timer !== null,

    /**
     * 지금 판을 올리고 PC 에 부탁한다. what 은 'paper'(종이 인쇄) 또는 'excel'(운영관리 엑셀).
     * 요청 id 를 돌려준다. 실패하면 throw.
     */
    async requestPrint(what) {
      clearTimeout(timer);
      timer = null;
      await putBoard();
      onStatus({ state: 'ok', at: new Date() });
      const session = getSession();
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      // 순찰 첫 입력 시각도 함께 — PC 가 순찰 로그에 적는다 (따로 보내지 않는다)
      await put('print.json', { id, date: session.date, at: new Date().toISOString(), what, yard: session.yard,
        순찰: getPatrol(),
        // ★ [2026-11-08] 가져오기(구차고지 2회차)는 A 가 열린 엑셀을 먼저 저장한 뒤 읽는다
        ...(what === 'pull' ? { 저장: true } : {}) },
        `${session.date} ${{ excel: '엑셀 입력', pull: '가져오기' }[what] || '인쇄'} 요청`);
      lastRequestAt = Date.now();
      return id;
    },

    /**
     * 2회차를 시작할 때 조용히 부른다 — PC 가 지금 엑셀에 적힌 것만으로
     * '아직 찾아다닐 차' 를 다시 세어 내려보낸다. 인쇄도 입력도 하지 않는다.
     * 판은 올리지 않는다 (PC 는 엑셀을 보고 세므로 올릴 까닭이 없다).
     */
    async requestCheck() {
      const session = getSession();
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      // ★ [2026-11-08] 저장: A 가 열린 운영관리 엑셀을 먼저 저장한다 — 담당 직원이 넣고 저장하지 않은 것까지
      await put('print.json', { id, date: session.date, at: new Date().toISOString(), what: 'check', yard: session.yard, 저장: true },
        `${session.date} 점검 대상 다시 세기`);
      lastRequestAt = Date.now();
      return id;
    },

    /**
     * 앱을 열 때 한 번 — A 컴퓨터에 '열어 둔 엑셀을 한 번 저장해 두라' 고 조용히 부탁한다.
     * A 컴퓨터는 창을 띄우지 않고, 사무실 PC 는 이 부탁을 그냥 넘긴다.
     * 판은 올리지 않는다 (저장만 부탁하는 것이지 적는 것이 아니다).
     */
    async requestSave() {
      // 우편함(print.json)은 한 칸뿐이다. 사람이 방금 부탁한 것(인쇄·엑셀·점검)을
      // 이 곁다리 부탁이 덮어 그 결과를 잃게 해서는 안 된다. 그럴 참이면 그냥 거른다 —
      // 저장은 해 두면 좋은 것이지 꼭 해야 하는 것이 아니다.
      if (Date.now() - lastRequestAt < 15000) return null;
      const session = getSession();
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      await put('print.json', { id, date: session.date, at: new Date().toISOString(), what: 'save', yard: session.yard },
        `${session.date} A 컴퓨터 엑셀 저장 부탁`);
      return id;
    },

    /** 이 폰이 알림을 받는 곳을 PC 에 알린다 (inbox/push.json). PC 만 가진 열쇠가 있어야 보낼 수 있다. */
    sendPush(sub) {
      return put('push.json', { sub, at: new Date().toISOString() }, '아이폰 알림 등록');
    },

    /** 사진·파일 하나를 PC 다운로드 폴더로 보낸다. 보낸 이름을 돌려준다. */
    sendFile(file, base64) {
      return putFile(file, base64, getSession().date);
    },

    /** PC 가 엑셀에서 읽어 올려 둔 판 {id, yard, date, entries}. 아직 없으면 null */
    async readPulled() {
      const res = await fetch(`${API}/pulled.json?ref=${BRANCH}`, {
        headers: { ...headers(), Accept: 'application/vnd.github.raw+json' }, cache: 'no-store',
      });
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`가져오기 확인 실패 ${res.status}`);
      return res.json();
    },

    /** PC 가 내려보낸 오늘 점검 대상 {id, date, yard, cars[]}. 아직 없으면 null */
    async readChecklist() {
      const res = await fetch(`${API}/checklist.json?ref=${BRANCH}`, {
        headers: { ...headers(), Accept: 'application/vnd.github.raw+json' }, cache: 'no-store',
      });
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`점검 대상 확인 실패 ${res.status}`);
      return res.json();
    },

    /** PC 가 남긴 인쇄 결과 {id, state, msg, at}. 아직 없으면 null */
    async readStatus() {
      const res = await fetch(`${API}/status.json?ref=${BRANCH}`, {
        headers: { ...headers(), Accept: 'application/vnd.github.raw+json' }, cache: 'no-store',
      });
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`결과 확인 실패 ${res.status}`);
      return res.json();
    },
  };
}
