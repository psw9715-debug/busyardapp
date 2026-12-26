// 오프라인 캐싱 — 차고지에서 전파가 약해도 앱 자체는 뜨게 한다.
// 버전을 올리면 다음 실행 때 새 파일을 받아간다.

const CACHE = 'busyard-202612270220';
const ASSETS = [
  './',
  './index.html',
  './manifest.json',
  './version.json',
  './src/app.css',
  './src/app.js',
  './src/plate.js',
  './src/voice.js',
  './src/store.js',
  './src/sync.js',
  './src/result.js',
  './src/patrol-log.js',
  './src/dupes.js',
  './src/walk-order.js',
  './src/yard-data.js',
  './src/yard-old-data.js',
  './src/build.js',
  './guide/index.html',
  './guide/manifest.json',
  './src/guide/guide.css',
  './src/guide/ui.js',
  './src/guide/assign.js',
  './src/guide/session.js',
  './src/guide/yard12-data.js',
  './src/guide/source.js',
  './icons/icon-180.png',
  './icons/icon-192.png',
  './icons/icon-512.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      // 이 도메인에는 /daywork/ 앱의 캐시도 함께 있다. 'busyard-' 가 아닌 것은
      // 남의 것이므로 건드리지 않는다 (예전에는 전부 지워 버렸다).
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith('busyard-') && k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

// ★ [2026-12-01] PC 가 보낸 알림 (HDD 복사 완료). 아이폰은 받으면 반드시 알림을 띄워야 한다.
self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data.json(); } catch (_) { /* 글이 없어도 알림은 띄운다 */ }
  e.waitUntil(self.registration.showNotification(d.title || '차고지', {
    body: d.body || '', icon: './icons/icon-192.png',
  }));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window' })
    .then((list) => (list[0] ? list[0].focus() : self.clients.openWindow('./'))));
});

// 네트워크 우선, 실패하면 캐시 (배포 직후 새 버전을 바로 받도록)
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  if (new URL(e.request.url).origin !== self.location.origin) return;   // GitHub 올리기 등은 건드리지 않는다
  // 새 판이 있나 보는 파일은 갈무리한 것으로 대답하면 안 된다 (전파가 없으면 없다고 해야 한다)
  if (new URL(e.request.url).pathname.endsWith('/version.json')) return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {});
        return res;
      })
      // 미리 받아 둔 파일에는 ?v= 가 없다 — 똑같은 주소가 없으면 ?v= 를 떼고 찾는다.
      // (전에는 못 찾으면 코드 자리에 index.html 을 주어 전파 없는 곳에서 앱이 안 떴다)
      .catch(() => caches.match(e.request)
        .then((r) => r || caches.match(e.request, { ignoreSearch: true }))
        .then((r) => r || caches.match('./index.html')))
  );
});
