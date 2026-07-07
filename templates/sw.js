// Service Worker — Rangxona MES
// Strategy: cache-first FAQAT static assets (/static/).
// HTML sahifalar har doim networkdan — CSRF token muammosi oldini olish uchun.

const CACHE = 'rangxona-v2';

self.addEventListener('install', (e) => {
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  // Eski cache larni o'chirish
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);

  // Faqat /static/ fayllarni cache qilamiz
  if (e.request.method === 'GET' && url.pathname.startsWith('/static/')) {
    e.respondWith(
      caches.match(e.request).then((cached) =>
        cached || fetch(e.request).then((res) => {
          caches.open(CACHE).then((c) => c.put(e.request, res.clone()));
          return res;
        })
      )
    );
    return;
  }

  // Boshqa hamma narsa (HTML, API) — doim network
  // HTML da CSRF token bor, cache qilsa eskiradi → 403 xato
});
