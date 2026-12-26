'use strict';
(() => {
  const title = document.getElementById('heading');
  const text = document.getElementById('text');
  const button = document.getElementById('enable');
  const back = document.getElementById('back');
  const help = document.getElementById('help');
  const status = document.getElementById('status');
  const permission = document.getElementById('permission');
  const params = new URLSearchParams(location.search);
  const valid = value => typeof value === 'string' && /^[A-Za-z0-9_-]{43}$/.test(value);
  // Chrome can reload this tab when a site permission changes. Keep the short-lived
  // handoff in just this history entry, never in a request URL or shared storage.
  const fragment = location.hash.slice(1);
  let handoff = fragment ? {ticket: fragment, until: Date.now() + 300000} : history.state;
  const replace = data => history.replaceState(data, '', location.pathname + location.search);
  const live = () => handoff && valid(handoff.ticket) && Date.now() < handoff.until;
  if (window.top !== window || !live() || params.has('open')) handoff = null;
  replace(handoff);
  window.addEventListener('hashchange', () => {
    if (valid(location.hash.slice(1))) location.reload();
  });

  function show(heading, message, action, withHelp = false) {
    title.textContent = heading;
    text.textContent = message;
    help.hidden = !withHelp;
    button.hidden = !action;
    button.textContent = action || '';
    back.className = 'btn btn-full ' + (action ? 'btn-outline' : 'btn-accent');
  }

  let timer, busy = false, lastPermission, access;
  let reg, key;
  function forget() {
    clearTimeout(timer);
    handoff = null;
    replace(null);
  }
  function expired() {
    forget();
    status.hidden = true;
    show('Подключите заново', 'В приложении откройте Push и нажмите «Подключить через Chrome». Ссылка действует 5 минут.');
  }
  if (params.get('open') === 'schedule') {
    const date = params.get('date') || '';
    const when = /^\d{4}-\d{2}-\d{2}$/.test(date) ? '&date=' + date : '';
    show('График мастера', 'Откройте приложение, чтобы посмотреть запись.');
    back.href = 'intent://malesthetic.pro/app/?native_app=1&tab=schedule' + when + '#Intent;scheme=https;package=pro.malesthetic.twa;end';
    back.textContent = 'Открыть график';
    return;
  }
  if (!live()) return expired();
  if (!navigator.serviceWorker || !window.PushManager || !window.Notification ||
      typeof Notification.requestPermission !== 'function') {
    forget();
    show('Нужен Chrome', 'Обновите Chrome и откройте ссылку в обычной вкладке на Android.');
    return;
  }
  timer = setTimeout(() => { if (!busy && handoff) expired(); }, handoff.until - Date.now());
  back.addEventListener('click', forget);

  function permissionState() {
    const state = Notification.permission;
    // A dismissed prompt is not a permanent denial.
    return state === 'granted' || state === 'denied' ? state : 'default';
  }
  function indicate(state) {
    lastPermission = state;
    status.hidden = false;
    status.dataset.state = state;
    permission.textContent = {granted:'Разрешено', denied:'Запрещено', default:'Нужен запрос'}[state];
  }
  function denied(checked = false) {
    indicate('denied');
    if (checked) {
      show('Chrome отклонил запрос', 'Проверьте в настройках Android, разрешены ли уведомления для сайтов в Chrome. После изменения вернитесь сюда.', 'Проверить снова', true);
      help.open = true;
    } else {
      show('Нужно разрешение Chrome', 'Сейчас браузер сообщает о запрете. Нажмите кнопку ниже. Если появится запрос от malesthetic.pro, выберите «Разрешить».', 'Запросить в Chrome', true);
    }
  }
  function pendingPermission() {
    indicate('default');
    show('Ожидаем разрешения', 'Ответьте на запрос Chrome под адресной строкой или повторите попытку.', 'Повторить', true);
  }
  function refresh(force = false) {
    if (busy || !handoff) return;
    if (!live()) return expired();
    const state = permissionState();
    if (!force && lastPermission === state) return;
    indicate(state);
    if (state === 'denied') return denied();
    if (!reg || !key) return prepare();
    if (state === 'granted') {
      show('Разрешение получено', 'Осталось подключить этот телефон к уведомлениям о записях.', 'Подключить телефон');
    } else {
      show('Уведомления на Android', 'Нажмите «Включить уведомления» и выберите «Разрешить». Chrome будет сообщать о новых записях, переносах и отменах.', 'Включить уведомления');
    }
  }

  async function push(mode, subscription) {
    if (!live()) { expired(); return null; }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 15000);
    try {
      const res = await fetch('/app/api-proxy.php?action=push', {
        method: 'POST', credentials: 'omit', cache: 'no-store',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({mode, ticket: handoff.ticket, subscription}), signal: ctrl.signal
      });
      if (res.status === 403 || res.status === 401) { expired(); return null; }
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error('push');
      return data;
    } finally { clearTimeout(timer); }
  }

  function waitForActivation(registration) {
    const worker = registration.active || registration.waiting || registration.installing;
    if (!worker) throw new Error('worker');
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => finish(false), 12000);
      function finish(ok) {
        clearTimeout(timeout);
        worker.removeEventListener('statechange', changed);
        if (ok) resolve(); else reject(new Error('worker'));
      }
      function changed() {
        if (worker.state === 'activated') finish(true);
        if (worker.state === 'redundant') finish(false);
      }
      worker.addEventListener('statechange', changed);
      changed();
    });
  }

  async function loadRegistration() {
    show('Уведомления на Android', 'Проверяем подключение…');
    const data = await push('android_key');
    if (!data || !handoff) return;
    key = Uint8Array.from(atob(data.public_key.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
    // Separate scope: the installed PWA keeps its own subscription and click target.
    const registration = await navigator.serviceWorker.register('./worker.js', {scope: './', updateViaCache: 'none'});
    await waitForActivation(registration);
    reg = registration;
  }

  async function prepare() {
    if (busy || !live()) return;
    busy = true;
    try {
      await loadRegistration();
    } catch (_err) {
      if (handoff) show('Нет подключения', 'Не удалось подготовить уведомления. Проверьте интернет и повторите попытку.', 'Повторить');
      return;
    } finally { busy = false; }
    refresh(true);
  }

  button.onclick = async () => {
    if (busy || !handoff) return;
    if (!live()) return expired();
    const current = permissionState();
    busy = button.disabled = true;
    let step = 'permission';
    try {
      // Request only on the user's explicit tap, before any network or worker await.
      // Chrome decides whether a prompt is possible. A denial never creates a subscription.
      const result = current === 'granted' ? current : await Notification.requestPermission();
      if (!handoff) return;
      if (result === 'denied') return denied(true);
      if (result !== 'granted') return pendingPermission();
      if (permissionState() === 'denied') return denied(true);
      if (permissionState() !== 'granted') return pendingPermission();
      indicate('granted');
      if (!reg || !key) {
        step = 'prepare';
        await loadRegistration();
        if (!handoff || !live()) return;
        if (permissionState() === 'denied') return denied(true);
        if (permissionState() !== 'granted') return pendingPermission();
      }
      show('Подключаем телефон', 'Регистрируем уведомления в Chrome…');
      step = 'subscribe';
      let sub = await reg.pushManager.getSubscription();
      const old = sub && sub.options && sub.options.applicationServerKey;
      if (old && (old.byteLength !== key.length || new Uint8Array(old).some((b, i) => b !== key[i]))) {
        await sub.unsubscribe();
        sub = null;
      }
      if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key});
      if (!handoff) return;
      if (permissionState() === 'denied') return denied(true);
      if (permissionState() !== 'granted') return pendingPermission();
      step = 'bind';
      const saved = await push('android_bind', sub.toJSON());
      if (!saved || !handoff) return;
      if (!saved.subscribed) throw new Error('bind');
      forget();
      status.hidden = true;
      show('Телефон подключён', 'Вернитесь в приложение и нажмите «Проверить пуш». Уведомления будут приходить через Chrome.');
    } catch (err) {
      if (!handoff) return;
      const state = permissionState();
      if (state === 'denied') return denied(true);
      indicate(state);
      if (step === 'prepare') {
        show('Нет подключения', 'Не удалось подготовить уведомления. Проверьте интернет и повторите попытку.', 'Повторить');
      } else if (step === 'bind') {
        show('Не удалось сохранить подписку', 'Проверьте интернет и повторите попытку. Если ссылка устарела, начните подключение заново в приложении.', 'Повторить');
      } else if (step === 'subscribe') {
        const code = ['NotAllowedError','AbortError','InvalidStateError','NetworkError','NotSupportedError'].includes(err.name) ? err.name : 'PushManager';
        show('Chrome не создал подписку', 'Проверьте уведомления для Chrome в Android и подключение к интернету. Повторите попытку. Код ошибки — ' + code + '.', 'Повторить', true);
      } else {
        show('Запрос не завершён', 'Вернитесь в обычную вкладку Chrome и повторите запрос.', 'Повторить', true);
      }
    } finally {
      busy = button.disabled = false;
      if (handoff && !live()) expired();
    }
  };

  // Chrome may update the permission before or after the activity regains focus.
  function resume() {
    if (document.hidden || !handoff) return;
    refresh();
    setTimeout(() => refresh(), 400);
  }
  window.addEventListener('pageshow', resume);
  window.addEventListener('focus', resume);
  document.addEventListener('visibilitychange', resume);
  if (navigator.permissions && navigator.permissions.query) {
    navigator.permissions.query({name: 'notifications'}).then(result => {
      access = result;
      access.onchange = resume;
      resume();
    }).catch(() => {});
  }
  refresh();
})();
