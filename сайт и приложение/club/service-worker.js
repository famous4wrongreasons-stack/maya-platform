/* service-worker.js — Мужская Эстетика · Клуб (/club/)
 *
 * Правила безопасности и кэширования:
 * 1. Кэшируется ТОЛЬКО статическая оболочка приложения (HTML/CSS/JS/иконки/шрифты) по стратегии network-first.
 * 2. Запросы API (api-proxy.php, /api/*), переписка, досье, зарплаты, отчёты и любые POST-запросы
 *    НИКОГДА не попадают в кэш Service Worker.
 * 3. Web Push открывает актуальное расписание мастера в /club/?tab=schedule.
 */

const SHELL_CACHE = 'me-club-shell-v1';
const SHELL_ASSETS = [
  '/club/',
  '/club/index.html',
  '/club/manifest.json',
  '/club/club.css',
  '/club/qrcode.js',
  '/club/club.js',
  '/club/icons/icon-192.png',
  '/club/icons/icon-512.png',
  '/club/icons/apple-touch-icon.png',
];

function isSensitiveOrApiRequest(request, url) {
  if (request.method !== 'GET') return true;
  const path = url.pathname || '';
  if (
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
  if (p === '/club/' || p === '/club/index.html') return true;
  if (p === '/fonts.css' || p.startsWith('/fonts/')) return true;
  if (p.startsWith('/club/') && /\.(css|js|json|png|svg|ico|woff2)$/i.test(p)) {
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

  // Network-first для оболочки: всегда свежая сборка при наличии сети, офлайн-фолбэк на кэш оболочки
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.ok && res.type === 'basic') {
          const copy = res.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(req, copy)).catch(() => null);
        }
        return res;
      })
      .catch(() =>
        caches.match(req).then((hit) => {
          if (hit) return hit;
          if (req.mode === 'navigate') {
            return caches.match('/club/index.html') || caches.match('/club/');
          }
          return Response.error();
        })
      )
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
  let targetUrl = '/club/?tab=schedule' + dateParam;
  if (payload.url && String(payload.url).startsWith('/club/')) {
    targetUrl = String(payload.url);
  }

  const options = {
    body,
    icon: '/club/icons/icon-192.png',
    badge: '/club/icons/icon-192.png',
    tag: String(payload.tag || ('me-club-' + (payload.record_id || Date.now()))),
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
  const relUrl = data.url || '/club/?tab=schedule';
  const targetUrl = new URL(relUrl, self.location.origin).href;

  event.waitUntil(
    self.clients
      .matchAll({ type: 'window', includeUncontrolled: true })
      .then((windowClients) => {
        for (const client of windowClients) {
          if (client.url && client.url.includes('/club/')) {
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
