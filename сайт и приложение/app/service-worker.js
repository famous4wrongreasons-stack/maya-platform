/* service-worker.js — Мужская Эстетика (/app/)
 *
 * Правила безопасности и кэширования:
 * 1. Кэшируется ТОЛЬКО статическая оболочка приложения (HTML/CSS/JS/иконки/шрифты) по стратегии network-first.
 * 2. Запросы API (api-proxy.php, /api/*), переписка, досье, зарплаты, отчёты и любые POST-запросы
 *    НИКОГДА не попадают в кэш Service Worker.
 * 3. Web Push открывает актуальное расписание мастера в /app/?tab=schedule.
 */

const SHELL_CACHE = 'me-app-shell-v49.40';
const CORE_ASSETS = [
  '/app/',
  '/app/index.html',
  '/app/fonts.css?v=48',
  '/app/app.css?v=49.40',
  '/app/qrcode.js?v=48',
  '/app/app.js?v=49.39',
];

const EXTRA_ASSETS = [
  '/app/manifest.json?v=49.22',
  '/app/icons/icon-192-ny.png?v=49.22',
  '/app/icons/icon-512-ny.png?v=49.22',
  '/app/icons/apple-touch-icon-ny.png?v=49.22',
];

function isSensitiveOrApiRequest(request, url) {
  if (request.method !== 'GET') return true;
  const path = url.pathname || '';
  if (
    path.endsWith('.php') ||
    path.includes('api-proxy.php') ||
    path.startsWith('/api/') ||
    path.includes('/api/club/')
  ) {
    return true;
  }
  if (
    url.searchParams.has('action') ||
    url.searchParams.has('order_id') ||
    url.searchParams.has('nonce') ||
    request.headers.get('X-Session-Token') ||
    request.headers.get('Authorization')
  ) {
    return true;
  }
  return false;
}

function isStaticShellAsset(url) {
  if (url.origin !== self.location.origin) return false;
  const p = url.pathname;
  if (p.startsWith('/app/android-push/')) return false;
  if (p === '/app/' || p === '/app/index.html') return true;
  if (p === '/fonts.css' || p === '/app/fonts.css' || p.startsWith('/fonts/') || p.startsWith('/app/fonts/')) return true;
  if (p.startsWith('/app/') && /\.(css|js|json|png|jpg|webp|svg|ico|woff2)$/i.test(p)) {
    return !p.endsWith('service-worker.js');
  }
  return false;
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    await cache.addAll(CORE_ASSETS.map(path => new Request(path, {cache:'reload'})));
    await cache.addAll(EXTRA_ASSETS).catch(() => null);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith('me-app-shell-v') && k !== SHELL_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  let url;
  try {
    url = new URL(req.url);
  } catch (_e) {
    return;
  }

  // Персональные ответы API, чат, досье и зарплаты никогда не кэшируем
  if (isSensitiveOrApiRequest(req, url)) {
    return;
  }

  if (!isStaticShellAsset(url)) {
    return;
  }

  // The home screen used to return stale markup even on a successful reload.
  // Keep the last complete installation for offline use and avoid storing query strings.
  if (url.pathname === '/app/' || url.pathname === '/app/index.html') {
    if (url.search) return;
    event.respondWith((async () => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 3500);
      try {
        const res = await fetch(req, {cache:'no-store', signal:controller.signal});
        if (res.ok || res.status < 500) return res;
        return (await caches.match('/app/index.html', {cacheName:SHELL_CACHE})) || res;
      } catch (_) {
        return (await caches.match('/app/index.html', {cacheName:SHELL_CACHE})) || Response.error();
      } finally {
        clearTimeout(timer);
      }
    })());
    return;
  }

  // A slow cover should not block checkout. Keep the previous image while refreshing it.
  const isCover = /^\/app\/gift-(2000|3000|5000)-front\.jpg$/.test(url.pathname);
  const fetchWithTimeout = () => {
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), isCover ? 20000 : 3500) : null;
    return fetch(req, ctrl ? { signal: ctrl.signal } : undefined)
      .then((res) => {
        if (timer) clearTimeout(timer);
        if (res && res.ok && res.type === 'basic') {
          const copy = res.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(req, copy)).catch(() => null);
        }
        return res;
      })
      .catch((err) => {
        if (timer) clearTimeout(timer);
        throw err;
      });
  };

  event.respondWith(
    caches.match(req, {cacheName: SHELL_CACHE}).catch(() => null).then((cachedHit) => {
      const netPromise = fetchWithTimeout();
      if (cachedHit) {
        netPromise.catch(() => null);
        return cachedHit;
      }
      return netPromise.catch(() => {
        if (req.mode === 'navigate') {
          return caches.match('/app/index.html', {cacheName: SHELL_CACHE});
        }
        return Response.error();
      });
    })
  );
});

self.addEventListener('push', (event) => {
  let payload = {};
  if (event.data) {
    try {
      payload = event.data.json() || {};
    } catch (_err) {
      payload = { body: event.data.text() };
    }
  }

  const title = String(payload.title || 'Мужская Эстетика');
  const body = String(payload.body || 'Обновление в вашем расписании');
  const dateParam = payload.date ? '&date=' + encodeURIComponent(String(payload.date).slice(0, 10)) : '';
  let targetUrl = '/app/?tab=schedule' + dateParam;
  if (payload.url && (String(payload.url).startsWith('/app/') || String(payload.url).startsWith('/club/'))) {
    targetUrl = String(payload.url).replace(/^\/club\//, '/app/');
  }

  const options = {
    body,
    icon: '/app/icons/icon-192.png?v=11',
    badge: '/app/icons/icon-192.png?v=11',
    tag: String(payload.tag || ('me-app-' + (payload.record_id || Date.now()))),
    renotify: true,
    data: {
      url: targetUrl,
      maya: payload.event === 'maya.offer',
      date: payload.date ? String(payload.date).slice(0, 10) : '',
      event: payload.event ? String(payload.event) : '',
      chat_mode: payload.chat_mode ? String(payload.chat_mode) : '',
    },
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const data = (event.notification && event.notification.data) || {};
  const relUrl = (data.url || '/app/?tab=schedule').replace(/^\/club\//, '/app/');
  const targetUrl = new URL(relUrl, self.location.origin).href;

  event.waitUntil(
    self.clients
      .matchAll({ type: 'window', includeUncontrolled: true })
      .then((windowClients) => {
        for (const client of windowClients) {
          if (client.url && client.url.includes('/app/') && !client.url.includes('/app/android-push/')) {
            // Route inside the already-open SPA via postMessage without client.navigate()
            // so iOS PWA never flashes html.app-shield (#D2D2D2) or drops in-memory unlock grants.
            try {
              if (typeof client.postMessage === 'function') {
                client.postMessage({
                  type: 'CLUB_PUSH_NAVIGATE',
                  url: relUrl,
                  maya: Boolean(data.maya),
                  date: data.date || '',
                  event: data.event || '',
                  chatMode: data.chat_mode || '',
                });
              }
            } catch (_e) {}
            return typeof client.focus === 'function' ? client.focus().catch(() => client) : client;
          }
        }
        return self.clients.openWindow(targetUrl);
      })
  );
});
