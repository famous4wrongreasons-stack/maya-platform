/* service-worker.js — Мужская Эстетика (/app/)
 *
 * Правила безопасности и кэширования:
 * 1. Кэшируется ТОЛЬКО статическая оболочка приложения (HTML/CSS/JS/иконки/шрифты) по стратегии network-first.
 * 2. Запросы API (api-proxy.php, /api/*), переписка, досье, зарплаты, отчёты и любые POST-запросы
 *    НИКОГДА не попадают в кэш Service Worker.
 * 3. Web Push открывает актуальное расписание мастера в /app/?tab=schedule.
 */

const SHELL_CACHE = 'me-app-shell-v18';
const SHELL_ASSETS = [
  '/app/',
  '/app/index.html',
  '/app/manifest.json?v=18',
  '/app/fonts.css?v=18',
  '/app/app.css?v=18',
  '/app/qrcode.js?v=18',
  '/app/app.js?v=18',
  '/app/icons/icon.svg?v=18',
  '/app/icons/icon-192.png?v=18',
  '/app/icons/icon-512.png?v=18',
  '/app/icons/apple-touch-icon.png?v=18',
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
  if (p === '/app/' || p === '/app/index.html') return true;
  if (p === '/fonts.css' || p === '/app/fonts.css' || p.startsWith('/fonts/') || p.startsWith('/app/fonts/')) return true;
  if (p.startsWith('/app/') && /\.(css|js|json|png|jpg|webp|svg|ico|woff2)$/i.test(p)) {
    return !p.endsWith('service-worker.js');
  }
  return false;
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(SHELL_ASSETS).catch(() => null))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== SHELL_CACHE)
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

  // Stale-While-Revalidate + короткий таймаут сети (3.5с): установленное приложение открывается
  // мгновенно даже без VPN или при переключении сотовой сети, а обновление подтягивается в фоне.
  const fetchWithTimeout = () => {
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 3500) : null;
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
    caches.match(req).then((cachedHit) => {
      const netPromise = fetchWithTimeout();
      if (cachedHit) {
        netPromise.catch(() => null);
        return cachedHit;
      }
      return netPromise.catch(() => {
        if (req.mode === 'navigate') {
          return caches.match('/app/index.html').then((idx) => idx || caches.match('/app/'));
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
      date: payload.date ? String(payload.date).slice(0, 10) : '',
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
          if (client.url && client.url.includes('/app/')) {
            return client
              .navigate(targetUrl)
              .catch(() => client)
              .then((c) => {
                if (c && typeof c.postMessage === 'function') {
                  c.postMessage({ type: 'CLUB_PUSH_OPEN_SCHEDULE', date: data.date || '' });
                }
                return c && typeof c.focus === 'function' ? c.focus() : null;
              });
          }
        }
        return self.clients.openWindow(targetUrl);
      })
  );
});
