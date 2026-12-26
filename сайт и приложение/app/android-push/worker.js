'use strict';
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

self.addEventListener('push', event => {
  let payload = {};
  try { payload = event.data.json() || {}; } catch (_e) {}
  const date = String(payload.date || '').slice(0, 10);
  event.waitUntil(self.registration.showNotification(String(payload.title || 'Мужская Эстетика'), {
    body: String(payload.body || 'Изменение в графике'),
    icon: '/app/icons/icon-192.png',
    tag: String(payload.tag || 'me-' + Date.now()),
    renotify: true,
    data: {date: /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : ''}
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const date = (event.notification.data || {}).date;
  const page = new URL('./?open=schedule', self.registration.scope);
  if (date) page.searchParams.set('date', date);
  event.waitUntil(self.clients.openWindow(page.href));
});
