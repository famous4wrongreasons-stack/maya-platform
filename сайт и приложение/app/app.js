/* app.js — Мобильное PWA-приложение «Мужская Эстетика» (/app/)
 *
 * Архитектура:
 * - Закрытая установка: в обычном браузере показывается ТОЛЬКО экран установки
 *   (Android beforeinstallprompt / меню браузера, iPhone/iPad Safari инструкция, Компьютер QR-код).
 * - Установленный режим определяется строго через display-mode: standalone или navigator.standalone === true.
 * - Вход исключительно через @malesthetic_bot (deep-link + polling + мгновенный подхват при возврате).
 * - Роль определяется ТОЛЬКО сервером (guest | master | owner). Переключателя ролей в сборке нет.
 * - Все даты, слоты, расписания, отчёты и четверговые выплаты работают в Europe/Moscow (₽).
 */
(function () {
  'use strict';

  const CLUB_URL = 'https://malesthetic.pro/app/';
  const BOT_USERNAME = 'malesthetic_bot';
  const STORAGE_KEYS = {
    token: 'me_club_session_token_v1',
    loginPending: 'me_club_login_pending_v1',
    chatDraft: 'me_club_chat_draft_v1',
    chatDraftMsgId: 'me_club_chat_msg_id_v1',
    pendingOrder: 'me_club_pending_order_v1',
  };

  const API_URL = window.__CLUB_API_URL || '/app/api-proxy.php';

  const ROLE_TABS = {
    guest: [
      { id: 'book', label: 'Запись', icon: 'calendar' },
      { id: 'card', label: 'Моя карта', icon: 'card' },
      { id: 'chat', label: 'Чат', icon: 'chat' },
    ],
    master: [
      { id: 'schedule', label: 'Расписание', icon: 'clock' },
      { id: 'salary', label: 'Зарплата', icon: 'ruble' },
      { id: 'notifications', label: 'Уведомления', icon: 'bell' },
    ],
    owner: [
      { id: 'overview', label: 'Обзор', icon: 'chart' },
      { id: 'schedule', label: 'Расписание', icon: 'clock' },
      { id: 'salaries', label: 'Зарплаты', icon: 'ruble' },
      { id: 'shifts', label: 'Смены', icon: 'shifts' },
    ],
  };

  const ROLE_TITLES = {
    guest: 'Гость',
    master: 'Мастер',
    owner: 'Руководитель',
  };

  const MASTER_PHOTOS_BY_ID = {
    1461615: 'https://malesthetic.pro/app/stas-photo.jpg',
    1461618: 'https://malesthetic.pro/app/alexey-photo.jpg',
    1460233: 'https://malesthetic.pro/app/ilya-photo.jpg',
    1461621: 'https://malesthetic.pro/app/max-photo.jpg',
    3278920: 'https://malesthetic.pro/app/alexander-photo.jpg',
  };

  const SERVICE_CATEGORIES = [
    { key: 'all', label: 'Все' },
    { key: 'haircut', label: 'Стрижка' },
    { key: 'beard', label: 'Борода' },
    { key: 'care', label: 'Уход' },
    { key: 'camo', label: 'Камуфляж' },
  ];

  function matchesServiceCategory(title, catKey) {
    if (!catKey || catKey === 'all') return true;
    const t = String(title || '').toLowerCase();
    if (catKey === 'haircut') return /стриж|окантов|машинк|детск|комплекс|отец/.test(t);
    if (catKey === 'beard') return /бород|брить|усы|опасн|королев/.test(t);
    if (catKey === 'care') return /уход|чистк|воск|маск|спа|пилинг|патч|лиц|голов/.test(t);
    if (catKey === 'camo') return /камуфляж|тонир|окраш|седин/.test(t);
    return true;
  }

  // Фирменная монограмма |M| с главного сайта malesthetic.pro
  function monogramSVG(color, size) {
    const fill = color || '#F4F0EB';
    const px = size || 28;
    return (
      '<svg class="brand-monogram" width="' + px + '" height="' + px + '" viewBox="290 330 458 380" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
      '<g fill="' + fill + '">' +
      '<rect x="313" y="346" width="24" height="342"/>' +
      '<rect x="697" y="346" width="24" height="342"/>' +
      '<path d="M398 388 L421 388 L517 555 L613 388 L636 388 L636 615 L612 615 L612 429 L529 576 L505 576 L422 429 L422 615 L398 615 Z"/>' +
      '</g>' +
      '</svg>'
    );
  }

  // Тонкие линейные иконки из дизайн-системы MAYA (stroke 1.5px)
  function navIconSVG(name) {
    switch (name) {
      case 'calendar':
        return '<svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="16" rx="3"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/></svg>';
      case 'card':
        return '<svg viewBox="0 0 24 24"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 14.5h4.5"/></svg>';
      case 'chat':
        return '<svg viewBox="0 0 24 24"><path d="M21 11.5a8.5 8.5 0 0 1-12.3 7.6L3 21l1.9-5.7A8.5 8.5 0 1 1 21 11.5z"/></svg>';
      case 'clock':
        return '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.8"/><path d="M12 7.2v5l3.4 2"/></svg>';
      case 'ruble':
        return '<svg viewBox="0 0 24 24"><path d="M8.2 20.5V4.5h5a3.9 3.9 0 0 1 0 7.8H6.2M6.2 15.8h7.2"/></svg>';
      case 'bell':
        return '<svg viewBox="0 0 24 24"><path d="M6 9.2a6 6 0 1 1 12 0c0 5 2 6.3 2 6.3H4s2-1.3 2-6.3z"/><path d="M10 19.5a2 2 0 0 0 4 0"/></svg>';
      case 'chart':
        return '<svg viewBox="0 0 24 24"><path d="M4 19.5h16M7.5 19.5v-6.5M12 19.5V7.5M16.5 19.5v-9"/></svg>';
      case 'shifts':
        return '<svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="17" r="2"/></svg>';
      case 'user':
        return '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.8"/><path d="M4.8 19.8c1.6-3.8 12.8-3.8 14.4 0"/></svg>';
      case 'bag':
        return '<svg viewBox="0 0 24 24"><path d="M6.2 8.2h11.6l-1 11.8H7.2l-1-11.8z"/><path d="M9 8.2a3 3 0 0 1 6 0"/></svg>';
      case 'spark':
        return '<svg viewBox="0 0 24 24"><path d="M12 3.5v5.2M12 15.3v5.2M3.5 12h5.2M15.3 12h5.2"/><circle cx="12" cy="12" r="2.3"/></svg>';
      case 'pin':
        return '<svg viewBox="0 0 24 24"><path d="M12 20.8c3.8-4.3 6.8-7.4 6.8-10.7a6.8 6.8 0 1 0-13.6 0c0 3.3 3 6.4 6.8 10.7z"/><circle cx="12" cy="10" r="2.4"/></svg>';
      case 'phone':
        return '<svg viewBox="0 0 24 24"><path d="M6.3 3.5h3l1.4 3.9-1.9 1.5a10.8 10.8 0 0 0 4.9 4.9l1.5-1.9 3.9 1.4v3c0 1-.8 1.7-1.8 1.6-6.5-.9-14.2-8.6-14.4-15.1-.1-1 .7-1.8 1.7-1.8z"/></svg>';
      case 'globe':
        return '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.8"/><path d="M3.3 12h17.4"/><path d="M12 3.3c2.5 2.6 3.8 5.7 3.8 8.7s-1.3 6.1-3.8 8.7c-2.5-2.6-3.8-5.7-3.8-8.7s1.3-6.1 3.8-8.7z"/></svg>';
      case 'arrow':
        return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
      default:
        return '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/></svg>';
    }
  }

  function esc(val) {
    return String(val === null || val === undefined ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtRub(val) {
    const n = Math.round(Number(val || 0));
    return n.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' ₽';
  }

  const RU_MONTHS_SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const RU_DOW_SHORT = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];

  function parseISODate(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || '').slice(0, 10));
    if (!m) return null;
    return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  }

  function fmtDateHuman(iso) {
    const d = parseISODate(iso);
    if (!d) return String(iso || '');
    return d.getDate() + ' ' + RU_MONTHS_SHORT[d.getMonth()] + ' ' + d.getFullYear();
  }

  function fmtDateShort(iso) {
    const d = parseISODate(iso);
    if (!d) return { dow: '', day: String(iso || '') };
    return {
      dow: RU_DOW_SHORT[d.getDay()],
      day: d.getDate() + ' ' + RU_MONTHS_SHORT[d.getMonth()],
    };
  }

  function todayMoscowISO() {
    try {
      const parts = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Europe/Moscow',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      }).formatToParts(new Date());
      const y = parts.find((p) => p.type === 'year').value;
      const m = parts.find((p) => p.type === 'month').value;
      const d = parts.find((p) => p.type === 'day').value;
      return y + '-' + m + '-' + d;
    } catch (_e) {
      return new Date().toISOString().slice(0, 10);
    }
  }

  function addDaysISO(iso, delta) {
    const d = parseISODate(iso);
    if (!d) return iso;
    d.setDate(d.getDate() + delta);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return y + '-' + m + '-' + day;
  }

  function fmtTimeMoscow(isoTs) {
    if (!isoTs) return '';
    const s = String(isoTs);
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) {
      return s.slice(11, 16);
    }
    return s.slice(0, 16);
  }

  function newReqId(prefix) {
    const arr = new Uint8Array(12);
    if (window.crypto && window.crypto.getRandomValues) {
      window.crypto.getRandomValues(arr);
    } else {
      for (let i = 0; i < arr.length; i++) arr[i] = Math.floor(Math.random() * 256);
    }
    let hex = '';
    for (let i = 0; i < arr.length; i++) hex += arr[i].toString(16).padStart(2, '0');
    return (prefix || 'req') + '_' + Date.now().toString(36) + '_' + hex;
  }

  function safeStorageGet(k) {
    try {
      return window.localStorage.getItem(k);
    } catch (_e) {
      return null;
    }
  }

  function safeStorageSet(k, v) {
    try {
      if (v === null || v === undefined || v === '') window.localStorage.removeItem(k);
      else window.localStorage.setItem(k, String(v));
    } catch (_e) {}
  }

  // ─── Определение standalone-режима и платформы установки ──────────────────

  function isStandaloneMode() {
    try {
      if (window.navigator && window.navigator.standalone === true) return true;
      if (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) return true;
      if (document.referrer && document.referrer.indexOf('android-app://') === 0) return true;
    } catch (_e) {}
    return false;
  }

  function detectInstallPlatform() {
    const ua = (navigator.userAgent || '').toLowerCase();
    const isAndroid = /android/.test(ua);
    const isIOS =
      /iphone|ipad|ipod/.test(ua) ||
      (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    if (isAndroid) return 'android';
    if (isIOS) return 'ios';
    return 'desktop';
  }

  // ─── Глобальное состояние приложения ──────────────────────────────────────

  const state = {
    standalone: isStandaloneMode(),
    installPlatform: detectInstallPlatform(),
    installPromptTriggered: false,
    keyboardOpen: false,

    authStatus: 'checking', // checking | login | polling | expired | authed | error
    authError: '',
    loginNonce: '',
    loginDeepLink: '',
    loginTgLink: '',

    me: null, // { role, staff_id, display_name, rank, phone_linked, phone_masked, link_phone_url, salon }
    activeTab: '',
    toast: null,
    modal: null, // { type, data }

    // Гость: запись в 3 нажатия (состояние сохраняется при шаге «Назад»)
    booking: {
      step: 1, // 1: мастер, 2: услуга, 3: время, 4: подтверждено
      multiMode: false,
      serviceCategory: 'all',
      masters: [],
      mastersLoading: false,
      mastersError: '',
      selectedMaster: null,
      services: [],
      servicesLoading: false,
      servicesError: '',
      selectedServiceIds: [],
      dates: [],
      selectedDate: '',
      slots: [],
      slotsLoading: false,
      slotsError: '',
      submitting: false,
      activeRequestId: '',
      confirmedVisit: null,
      // Режим переноса существующей записи (PUT по тому же record_id)
      rescheduleRecord: null,
    },

    // Гость: карта, пожелания, покупки ЮKassa
    card: {
      loading: false,
      error: '',
      data: null,
      wishesDraft: null,
      wishesSaving: false,
      wishesSavedAt: '',
      purchaseTab: 'cert', // cert | sub
      purchaseBusy: false,
      purchaseReqId: '',
      orderCheck: null, // { loading, message, isActive, error }
    },

    // Гость: личный чат с живым администратором
    chat: {
      loading: false,
      error: '',
      messages: [],
      draft: safeStorageGet(STORAGE_KEYS.chatDraft) || '',
      pendingMsgId: safeStorageGet(STORAGE_KEYS.chatDraftMsgId) || '',
      sending: false,
      sendError: '',
    },

    // Мастер: расписание и досье
    masterSchedule: {
      date: todayMoscowISO(),
      staffId: null,
      loading: false,
      error: '',
      data: null,
    },
    dossier: {
      open: false,
      recordId: null,
      loading: false,
      error: '',
      data: null,
      noteDraft: '',
      noteSaving: false,
      noteSavedMsg: '',
    },
    masterSalary: {
      cycle: 'default',
      loading: false,
      error: '',
      data: null,
    },
    masterPush: {
      permission: typeof Notification !== 'undefined' ? Notification.permission : 'unsupported',
      subscribed: false,
      busy: false,
      error: '',
      info: '',
    },

    // Руководитель: обзор, зарплаты, смены
    ownerOverview: {
      period: 'day', // day | week | month
      date: todayMoscowISO(),
      loading: false,
      error: '',
      data: null,
    },
    ownerSalaries: {
      period: 'pay_cycle', // pay_cycle | prev_pay_cycle | open_pay_cycle | week | month
      loading: false,
      error: '',
      data: null,
      confirmBusySid: null,
    },
    ownerShifts: {
      dateFrom: todayMoscowISO(),
      loading: false,
      error: '',
      data: null,
      editor: null, // { staff_id, master_name, date, dayOff, workStart, workEnd, preview, busy, error, appliedMsg }
    },
  };

  let loginPollTimer = null;
  let chatPollTimer = null;
  let toastTimer = null;

  function showToast(msg, isError) {
    state.toast = { text: msg, error: Boolean(isError) };
    if (toastTimer) clearTimeout(toastTimer);
    render();
    toastTimer = setTimeout(() => {
      state.toast = null;
      render();
    }, 4200);
  }

  // ─── Сетевой слой с защитой сессии и заголовками ──────────────────────────

  async function api(action, payload) {
    const token = safeStorageGet(STORAGE_KEYS.token) || '';
    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    if (token) {
      headers['X-Session-Token'] = token;
    }
    const url = API_URL + (API_URL.includes('?') ? '&' : '?') + 'action=' + encodeURIComponent(action);
    let resp;
    try {
      resp = await fetch(url, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload || {}),
        cache: 'no-store',
      });
    } catch (_netErr) {
      const err = new Error('Нет соединения с сервером. Проверьте интернет и повторите.');
      err.code = 'network_error';
      throw err;
    }

    let data = {};
    try {
      data = await resp.json();
    } catch (_parseErr) {
      data = { ok: false, error: 'bad_json', message: 'Некорректный ответ сервера.' };
    }

    if (resp.status === 401 && action !== 'poll' && action !== 'login') {
      handleSessionExpired();
      const err = new Error(data.message || 'Сессия истекла. Войдите через @malesthetic_bot.');
      err.code = 'unauthorized';
      err.status = 401;
      throw err;
    }

    if (!resp.ok || data.ok === false || data.success === false) {
      const err = new Error(data.message || data.error || 'Ошибка запроса (' + resp.status + ')');
      err.code = data.error || data.code || 'api_error';
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function handleSessionExpired() {
    safeStorageSet(STORAGE_KEYS.token, '');
    state.me = null;
    state.authStatus = 'login';
    state.authError = 'Сессия завершена или истекла. Войдите снова через @malesthetic_bot.';
    stopChatPolling();
  }

  // ─── Авторизация через @malesthetic_bot ───────────────────────────────────

  function loadPendingLogin() {
    const raw = safeStorageGet(STORAGE_KEYS.loginPending);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.nonce || !parsed.ts) return null;
      if (Date.now() - Number(parsed.ts) > 10 * 60 * 1000) {
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        return null;
      }
      return parsed;
    } catch (_e) {
      return null;
    }
  }

  async function startTelegramLogin() {
    stopLoginPolling();
    state.authError = '';
    const nonce = newReqId('club').replace(/[^A-Za-z0-9_-]/g, '').slice(0, 44);
    try {
      const res = await api('login', { nonce });
      const actualNonce = res.nonce || nonce;
      const deepLink = res.deep_link || ('https://t.me/' + BOT_USERNAME + '?start=app_' + actualNonce);
      const tgLink = res.tg_link || ('tg://resolve?domain=' + BOT_USERNAME + '&start=app_' + actualNonce);
      state.loginNonce = actualNonce;
      state.loginDeepLink = deepLink;
      state.loginTgLink = tgLink;
      state.authStatus = 'polling';
      safeStorageSet(
        STORAGE_KEYS.loginPending,
        JSON.stringify({ nonce: actualNonce, deepLink, tgLink, ts: Date.now() })
      );
      render();
      openExternalTelegramLink(deepLink);
      startLoginPolling();
    } catch (err) {
      state.authStatus = 'login';
      state.authError = err.message || 'Не удалось начать вход. Попробуйте ещё раз.';
      render();
    }
  }

  function openExternalTelegramLink(url) {
    try {
      const win = window.open(url, '_blank', 'noopener');
      if (!win) {
        window.location.href = url;
      }
    } catch (_e) {
      window.location.href = url;
    }
  }

  function startLoginPolling() {
    stopLoginPolling();
    loginPollTimer = setInterval(() => {
      pollTelegramLoginOnce();
    }, 2000);
  }

  function stopLoginPolling() {
    if (loginPollTimer) {
      clearInterval(loginPollTimer);
      loginPollTimer = null;
    }
  }

  let pollInFlight = false;
  async function pollTelegramLoginOnce() {
    if (pollInFlight || state.authStatus !== 'polling' || !state.loginNonce) return;
    pollInFlight = true;
    try {
      const res = await api('poll', { nonce: state.loginNonce });
      if (res.status === 'ready' && res.token) {
        stopLoginPolling();
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        safeStorageSet(STORAGE_KEYS.token, res.token);
        await bootstrapSession();
      } else if (res.status === 'expired') {
        stopLoginPolling();
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        state.authStatus = 'expired';
        render();
      }
    } catch (_err) {
      // Временный обрыв сети при переключении из Telegram не сбрасывает ожидание
    } finally {
      pollInFlight = false;
    }
  }

  async function performLogout() {
    state.modal = null;
    let endpoint = '';
    try {
      if ('serviceWorker' in navigator && 'PushManager' in window) {
        const reg = await navigator.serviceWorker.getRegistration('/app/');
        if (reg && reg.pushManager) {
          const sub = await reg.pushManager.getSubscription();
          if (sub) {
            endpoint = sub.endpoint || '';
            await sub.unsubscribe().catch(() => null);
          }
        }
      }
    } catch (_e) {}

    try {
      await api('logout', { endpoint });
    } catch (_e) {}

    safeStorageSet(STORAGE_KEYS.token, '');
    safeStorageSet(STORAGE_KEYS.loginPending, '');
    safeStorageSet(STORAGE_KEYS.pendingOrder, '');
    stopChatPolling();
    state.me = null;
    state.card.data = null;
    state.chat.messages = [];
    state.masterSchedule.data = null;
    state.masterSalary.data = null;
    state.masterPush.subscribed = false;
    state.ownerOverview.data = null;
    state.ownerSalaries.data = null;
    state.ownerShifts.data = null;
    state.authStatus = 'login';
    state.authError = '';
    render();
  }

  // ─── Инициализация сессии и ролевой маршрутизации ─────────────────────────

  async function bootstrapSession() {
    if (!state.standalone) {
      render();
      return;
    }

    const token = safeStorageGet(STORAGE_KEYS.token);
    if (!token) {
      const pending = loadPendingLogin();
      if (pending) {
        state.loginNonce = pending.nonce;
        state.loginDeepLink = pending.deepLink;
        state.loginTgLink = pending.tgLink;
        state.authStatus = 'polling';
        render();
        pollTelegramLoginOnce();
        startLoginPolling();
        return;
      }
      state.authStatus = 'login';
      render();
      return;
    }

    state.authStatus = 'checking';
    render();
    try {
      const me = await api('me', {});
      state.me = me;
      if (me.salon && /^\d{4}-\d{2}-\d{2}$/.test(String(me.salon.today || ''))) {
        state.masterSchedule.date = me.salon.today;
        state.ownerOverview.date = me.salon.today;
        state.ownerShifts.dateFrom = me.salon.today;
      }
      state.authStatus = 'authed';
      const roleTabs = ROLE_TABS[me.role] || ROLE_TABS.guest;

      // Проверяем URL-параметры возврата из ЮKassa или клика по Web Push
      const params = new URLSearchParams(window.location.search);
      const urlTab = params.get('tab');
      const urlDate = params.get('date');
      const orderType = params.get('order_type');
      const orderId = params.get('order_id');

      if ((me.role === 'master' || me.role === 'owner') && urlTab === 'schedule') {
        state.activeTab = 'schedule';
        if (urlDate && /^\d{4}-\d{2}-\d{2}$/.test(urlDate)) {
          state.masterSchedule.date = urlDate;
        }
      } else if (me.role === 'guest' && orderType && orderId) {
        state.activeTab = 'card';
      } else if (!roleTabs.some((t) => t.id === state.activeTab)) {
        state.activeTab = roleTabs[0].id;
      }

      render();
      onTabActivated(state.activeTab);

      if (me.role === 'guest') {
        loadGuestCard(true);
        if (orderType && orderId) {
          cleanOrderQueryParams();
          checkReturnedOrder(orderType, orderId);
        } else {
          const savedOrder = safeStorageGet(STORAGE_KEYS.pendingOrder);
          if (savedOrder) {
            try {
              const parsed = JSON.parse(savedOrder);
              if (parsed && parsed.orderType && parsed.orderId) {
                checkReturnedOrder(parsed.orderType, parsed.orderId);
              }
            } catch (_e) {}
          }
        }
      }
    } catch (err) {
      if (err.code === 'unauthorized') {
        state.authStatus = 'login';
      } else {
        state.authStatus = 'error';
        state.authError = err.message || 'Не удалось проверить сессию.';
      }
      render();
    }
  }

  function cleanOrderQueryParams() {
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete('order_type');
      url.searchParams.delete('order_id');
      window.history.replaceState({}, '', url.pathname + (url.search ? url.search : ''));
    } catch (_e) {}
  }

  function switchTab(tabId) {
    if (!state.me) return;
    const allowed = ROLE_TABS[state.me.role] || [];
    if (!allowed.some((t) => t.id === tabId)) return;
    state.activeTab = tabId;
    if (tabId !== 'chat') stopChatPolling();
    render();
    onTabActivated(tabId);
  }

  function onTabActivated(tabId) {
    if (!state.me) return;
    const role = state.me.role;
    if (role === 'guest') {
      if (tabId === 'book') {
        if (!state.booking.masters.length && !state.booking.mastersLoading) {
          loadBookingMasters();
        }
        if (!state.card.data && !state.card.loading) {
          loadGuestCard(true);
        }
      } else if (tabId === 'card') {
        loadGuestCard(false);
      } else if (tabId === 'chat') {
        loadChatMessages(false);
        startChatPolling();
      }
    } else if (role === 'master') {
      if (tabId === 'schedule') {
        loadMasterSchedule();
      } else if (tabId === 'salary') {
        loadMasterSalary();
      } else if (tabId === 'notifications') {
        syncMasterPushStatus();
      }
    } else if (role === 'owner') {
      if (tabId === 'overview') {
        loadOwnerOverview();
      } else if (tabId === 'schedule') {
        if (!state.masterSchedule.staffId && state.me && state.me.staff_id) {
          state.masterSchedule.staffId = Number(state.me.staff_id);
        }
        loadMasterSchedule();
        syncMasterPushStatus();
      } else if (tabId === 'salaries') {
        loadOwnerSalaries();
      } else if (tabId === 'shifts') {
        loadOwnerShifts();
      }
    }
  }

  // ─── Сценарии ГОСТЯ: Запись в 3 нажатия, Повтор, Перенос, Отмена ─────────

  async function loadBookingMasters() {
    state.booking.mastersLoading = true;
    state.booking.mastersError = '';
    render();
    try {
      const res = await api('masters', {});
      state.booking.masters = res.masters || [];
    } catch (err) {
      state.booking.mastersError = err.message || 'Не удалось загрузить мастеров.';
    } finally {
      state.booking.mastersLoading = false;
      render();
    }
  }

  async function selectMasterForBooking(masterId) {
    const master = state.booking.masters.find((m) => Number(m.id) === Number(masterId));
    if (!master) return;
    const changed = !state.booking.selectedMaster || Number(state.booking.selectedMaster.id) !== Number(master.id);
    state.booking.selectedMaster = master;
    state.booking.rescheduleRecord = null;
    state.booking.confirmedVisit = null;
    state.booking.step = 2;
    if (changed) {
      state.booking.selectedServiceIds = [];
      state.booking.dates = [];
      state.booking.selectedDate = '';
      state.booking.slots = [];
      await loadServicesForMaster(master.id);
    } else if (!state.booking.services.length) {
      await loadServicesForMaster(master.id);
    } else {
      render();
    }
  }

  async function loadServicesForMaster(staffId) {
    state.booking.servicesLoading = true;
    state.booking.servicesError = '';
    render();
    try {
      const res = await api('services', { staff_id: staffId });
      state.booking.services = res.services || [];
    } catch (err) {
      state.booking.servicesError = err.message || 'Не удалось загрузить услуги из YClients.';
    } finally {
      state.booking.servicesLoading = false;
      render();
    }
  }

  async function tapServiceInWizard(serviceId) {
    const sid = Number(serviceId);
    if (state.booking.multiMode) {
      const idx = state.booking.selectedServiceIds.indexOf(sid);
      if (idx >= 0) state.booking.selectedServiceIds.splice(idx, 1);
      else state.booking.selectedServiceIds.push(sid);
      state.booking.activeRequestId = '';
      render();
      return;
    }
    // Основной путь в 3 нажатия: Нажатие 2 (Услуга) сразу открывает первую доступную дату!
    state.booking.selectedServiceIds = [sid];
    state.booking.activeRequestId = '';
    await proceedToSlotsStep();
  }

  async function proceedToSlotsStep() {
    if (!state.booking.selectedMaster || !state.booking.selectedServiceIds.length) return;
    state.booking.step = 3;
    state.booking.slotsLoading = true;
    state.booking.slotsError = '';
    render();
    try {
      const res = await api('dates', {
        staff_id: state.booking.selectedMaster.id,
        service_ids: state.booking.selectedServiceIds,
      });
      const dates = res.dates || [];
      state.booking.dates = dates;
      const keepDate =
        state.booking.selectedDate && dates.includes(state.booking.selectedDate)
          ? state.booking.selectedDate
          : (res.first_available_date || dates[0] || '');
      state.booking.selectedDate = keepDate;
      if (!keepDate) {
        state.booking.slots = [];
      } else if (keepDate === res.first_available_date && Array.isArray(res.first_date_slots)) {
        state.booking.slots = res.first_date_slots;
      } else {
        const slRes = await api('slots', {
          staff_id: state.booking.selectedMaster.id,
          date: keepDate,
          service_ids: state.booking.selectedServiceIds,
        });
        state.booking.slots = slRes.slots || [];
      }
    } catch (err) {
      state.booking.slotsError = err.message || 'Не удалось получить свободные окна.';
    } finally {
      state.booking.slotsLoading = false;
      render();
    }
  }

  async function selectBookingDate(dateStr) {
    if (!state.booking.selectedMaster || !dateStr) return;
    state.booking.selectedDate = dateStr;
    state.booking.activeRequestId = '';
    state.booking.slotsLoading = true;
    state.booking.slotsError = '';
    render();
    const svcIds = state.booking.rescheduleRecord
      ? state.booking.rescheduleRecord.service_ids
      : state.booking.selectedServiceIds;
    try {
      const res = await api('slots', {
        staff_id: state.booking.selectedMaster.id,
        date: dateStr,
        service_ids: svcIds,
      });
      state.booking.slots = res.slots || [];
    } catch (err) {
      state.booking.slotsError = err.message || 'Не удалось загрузить время на выбранную дату.';
    } finally {
      state.booking.slotsLoading = false;
      render();
    }
  }

  async function tapSlotToCommit(timeStr) {
    if (state.booking.submitting || !state.booking.selectedMaster || !state.booking.selectedDate) return;
    state.booking.submitting = true;
    if (!state.booking.activeRequestId) {
      state.booking.activeRequestId = newReqId(state.booking.rescheduleRecord ? 'move' : 'book');
    }
    render();

    if (state.booking.rescheduleRecord) {
      const rec = state.booking.rescheduleRecord;
      try {
        const res = await api('move', {
          record_id: rec.record_id,
          date: state.booking.selectedDate,
          time: timeStr,
          request_id: state.booking.activeRequestId,
        });
        state.booking.submitting = false;
        state.booking.activeRequestId = '';
        state.booking.rescheduleRecord = null;
        state.booking.confirmedVisit = {
          kind: 'moved',
          record_id: res.record_id,
          master_name: rec.master_name,
          date: res.date || state.booking.selectedDate,
          time: res.time || timeStr,
          services_label: (rec.services || []).map((s) => s.title).join(', '),
          total_cost: rec.total_cost,
        };
        state.booking.step = 4;
        showToast('Запись перенесена с сохранением состава услуг и стоимости.');
        loadGuestCard(true);
      } catch (err) {
        state.booking.submitting = false;
        state.booking.activeRequestId = '';
        if (err.data && Array.isArray(err.data.available_slots)) {
          state.booking.slots = err.data.available_slots;
        }
        state.booking.slotsError = err.message || 'Не удалось перенести запись. Исходный визит сохранён.';
        render();
      }
      return;
    }

    try {
      const res = await api('book', {
        staff_id: state.booking.selectedMaster.id,
        service_ids: state.booking.selectedServiceIds,
        date: state.booking.selectedDate,
        time: timeStr,
        request_id: state.booking.activeRequestId,
      });
      const chosenSvcs = state.booking.services.filter((s) =>
        state.booking.selectedServiceIds.includes(Number(s.id))
      );
      const total = chosenSvcs.reduce((acc, s) => acc + Number(s.price_min || 0), 0);
      state.booking.submitting = false;
      state.booking.activeRequestId = '';
      state.booking.confirmedVisit = {
        kind: 'booked',
        record_id: res.record_id,
        master_name: state.booking.selectedMaster.name,
        date: res.date || state.booking.selectedDate,
        time: res.time || timeStr,
        services_label: chosenSvcs.map((s) => s.title).join(', '),
        total_cost: total,
      };
      state.booking.step = 4;
      showToast('Запись подтверждена и добавлена в вашу карту.');
      loadGuestCard(true);
    } catch (err) {
      state.booking.submitting = false;
      state.booking.activeRequestId = '';
      if (err.code === 'slot_taken' && err.data && Array.isArray(err.data.available_slots)) {
        state.booking.slots = err.data.available_slots;
        state.booking.slotsError = 'Этот слот успел занять другой гость — список свободного времени обновлён.';
      } else {
        state.booking.slotsError = err.message || 'Не удалось оформить запись.';
      }
      render();
    }
  }

  async function startRepeatVisit(visitItem) {
    if (!visitItem || !visitItem.staff_id || !visitItem.service_ids || !visitItem.service_ids.length) return;
    state.activeTab = 'book';
    state.booking.rescheduleRecord = null;
    state.booking.confirmedVisit = null;
    if (!state.booking.masters.length) {
      await loadBookingMasters();
    }
    const master = state.booking.masters.find((m) => Number(m.id) === Number(visitItem.staff_id));
    if (!master) {
      showToast('Мастер из истории сейчас недоступен для онлайн-записи.', true);
      return;
    }
    state.booking.selectedMaster = master;
    await loadServicesForMaster(master.id);
    const availIds = new Set(state.booking.services.map((s) => Number(s.id)));
    const matched = visitItem.service_ids.map(Number).filter((id) => availIds.has(id));
    if (!matched.length) {
      state.booking.step = 2;
      showToast('Услуга из прошлого визита обновилась — выберите актуальный вариант.', false);
      render();
      return;
    }
    state.booking.selectedServiceIds = matched;
    state.booking.multiMode = matched.length > 1;
    state.booking.selectedDate = '';
    await proceedToSlotsStep();
  }

  async function startRescheduleVisit(visitItem) {
    if (!visitItem || !visitItem.record_id || !visitItem.staff_id) return;
    state.activeTab = 'book';
    state.booking.confirmedVisit = null;
    if (!state.booking.masters.length) {
      await loadBookingMasters();
    }
    const master =
      state.booking.masters.find((m) => Number(m.id) === Number(visitItem.staff_id)) || {
        id: visitItem.staff_id,
        name: visitItem.master_name,
        rank: visitItem.master_rank || '',
        photo: visitItem.master_photo || '',
        initials: visitItem.master_initials || 'МЭ',
      };
    state.booking.selectedMaster = master;
    state.booking.rescheduleRecord = visitItem;
    state.booking.selectedServiceIds = (visitItem.service_ids || []).map(Number);
    state.booking.step = 3;
    state.booking.slotsLoading = true;
    state.booking.slotsError = '';
    render();
    try {
      const res = await api('dates', {
        staff_id: master.id,
        service_ids: state.booking.selectedServiceIds,
      });
      state.booking.dates = res.dates || [];
      const firstDate = res.first_available_date || state.booking.dates[0] || '';
      state.booking.selectedDate = firstDate;
      state.booking.slots = firstDate === res.first_available_date && res.first_date_slots ? res.first_date_slots : [];
      if (firstDate && !state.booking.slots.length) {
        const slRes = await api('slots', {
          staff_id: master.id,
          date: firstDate,
          service_ids: state.booking.selectedServiceIds,
        });
        state.booking.slots = slRes.slots || [];
      }
    } catch (err) {
      state.booking.slotsError = err.message || 'Не удалось загрузить свободное время для переноса.';
    } finally {
      state.booking.slotsLoading = false;
      render();
    }
  }

  function openCancelConfirmModal(visitItem) {
    state.modal = {
      type: 'cancel_visit',
      data: {
        visit: visitItem,
        busy: false,
        reqId: newReqId('cancel'),
        error: '',
      },
    };
    render();
  }

  async function confirmCancelVisit() {
    if (!state.modal || state.modal.type !== 'cancel_visit' || state.modal.data.busy) return;
    const mData = state.modal.data;
    mData.busy = true;
    mData.error = '';
    render();
    try {
      await api('cancel', {
        record_id: mData.visit.record_id,
        request_id: mData.reqId,
      });
      state.modal = null;
      showToast('Запись отменена.');
      await loadGuestCard(false);
      if (state.booking.selectedMaster && state.booking.selectedDate && state.booking.step === 3) {
        selectBookingDate(state.booking.selectedDate);
      }
    } catch (err) {
      mData.busy = false;
      mData.error = err.message || 'Не удалось отменить запись.';
      render();
    }
  }

  // ─── Сценарии ГОСТЯ: Моя карта, Пожелания, ЮKassa и Чат ──────────────────

  async function loadGuestCard(silent) {
    if (!silent) {
      state.card.loading = true;
      state.card.error = '';
      render();
    }
    try {
      const data = await api('card', {});
      state.card.data = data;
      if (state.card.wishesDraft === null) {
        state.card.wishesDraft = (data.wishes && data.wishes.wishes) || '';
      }
      if (state.me && data.profile) {
        state.me.phone_linked = Boolean(data.profile.phone_linked);
        state.me.phone_masked = data.profile.phone_masked || state.me.phone_masked;
      }
    } catch (err) {
      state.card.error = err.message || 'Не удалось загрузить карту гостя.';
    } finally {
      state.card.loading = false;
      render();
    }
  }

  async function saveGuestWishes() {
    if (state.card.wishesSaving) return;
    state.card.wishesSaving = true;
    render();
    try {
      const res = await api('wishes', { wishes: state.card.wishesDraft || '' });
      state.card.wishesDraft = res.wishes || '';
      state.card.wishesSavedAt = res.updated_at || '';
      if (state.card.data) {
        state.card.data.wishes = { wishes: res.wishes || '', updated_at: res.updated_at };
      }
      showToast('Пожелания сохранены — мастер увидит их в досье.');
    } catch (err) {
      showToast(err.message || 'Не удалось сохранить пожелания.', true);
    } finally {
      state.card.wishesSaving = false;
      render();
    }
  }

  async function purchaseCertificate(amount) {
    if (state.card.purchaseBusy) return;
    state.card.purchaseBusy = true;
    const reqId = state.card.purchaseReqId || newReqId('cert');
    state.card.purchaseReqId = reqId;
    render();
    try {
      const returnUrl = window.location.origin + '/app/';
      const res = await api('cert', {
        mode: 'create',
        amount: Number(amount),
        expected_price: Number(amount),
        return_url: returnUrl,
        request_id: reqId,
      });
      state.card.purchaseReqId = '';
      safeStorageSet(
        STORAGE_KEYS.pendingOrder,
        JSON.stringify({ orderType: 'cert', orderId: res.order_id || res.code })
      );
      if (res.confirmation_url) {
        window.location.href = res.confirmation_url;
        return;
      }
    } catch (err) {
      state.card.purchaseReqId = '';
      showToast(err.message || 'Не удалось создать заказ сертификата.', true);
    } finally {
      state.card.purchaseBusy = false;
      render();
    }
  }

  async function purchaseSubscription(planCode, tier, expectedPrice) {
    if (state.card.purchaseBusy) return;
    state.card.purchaseBusy = true;
    const reqId = state.card.purchaseReqId || newReqId('sub');
    state.card.purchaseReqId = reqId;
    render();
    try {
      const returnUrl = window.location.origin + '/app/';
      const res = await api('subscription', {
        mode: 'create',
        plan: planCode,
        tier: tier,
        expected_price: Number(expectedPrice),
        return_url: returnUrl,
        request_id: reqId,
      });
      state.card.purchaseReqId = '';
      safeStorageSet(
        STORAGE_KEYS.pendingOrder,
        JSON.stringify({ orderType: 'subscription', orderId: res.order_id || res.subscription_id })
      );
      if (res.confirmation_url) {
        window.location.href = res.confirmation_url;
        return;
      }
    } catch (err) {
      state.card.purchaseReqId = '';
      showToast(err.message || 'Не удалось оформить абонемент.', true);
    } finally {
      state.card.purchaseBusy = false;
      render();
    }
  }

  async function checkReturnedOrder(orderType, orderId) {
    state.card.orderCheck = {
      loading: true,
      orderType,
      orderId,
      message: 'Проверяем статус оплаты заказа в ЮKassa…',
      isActive: false,
      error: '',
    };
    render();
    try {
      const action = orderType === 'subscription' ? 'subscription' : 'cert';
      const payload =
        orderType === 'subscription'
          ? { mode: 'status', subscription_id: orderId }
          : { mode: 'status', code: orderId };
      const res = await api(action, payload);
      if (res.is_active) {
        safeStorageSet(STORAGE_KEYS.pendingOrder, '');
        state.card.orderCheck = {
          loading: false,
          orderType,
          orderId,
          isActive: true,
          message:
            orderType === 'subscription'
              ? 'Оплата подтверждена! Абонемент «' + (res.title || '') + '» активирован в вашей карте.'
              : 'Оплата подтверждена! Сертификат ' + (res.code || '') + ' на ' + fmtRub(res.amount) + ' активен.',
          error: '',
        };
        await loadGuestCard(true);
      } else if (res.status === 'canceled' || res.status === 'refunded') {
        safeStorageSet(STORAGE_KEYS.pendingOrder, '');
        state.card.orderCheck = {
          loading: false,
          orderType,
          orderId,
          isActive: false,
          message: 'Оплата была отменена. Продукт не выпущен.',
          error: 'canceled',
        };
      } else {
        state.card.orderCheck = {
          loading: false,
          orderType,
          orderId,
          isActive: false,
          message: 'Платёж ещё обрабатывается ЮKassa. Продукт появится в карте после подтверждения оплаты.',
          error: '',
        };
      }
    } catch (err) {
      state.card.orderCheck = {
        loading: false,
        orderType,
        orderId,
        isActive: false,
        message: '',
        error: err.message || 'Не удалось проверить заказ.',
      };
    }
    render();
  }

  async function loadChatMessages(incremental) {
    if (!incremental) {
      state.chat.loading = true;
      state.chat.error = '';
      render();
    }
    const lastId =
      incremental && state.chat.messages.length
        ? state.chat.messages[state.chat.messages.length - 1].id
        : 0;
    try {
      const res = await api('messages', { since_id: lastId });
      const incoming = res.messages || [];
      if (incremental && lastId > 0) {
        if (incoming.length) {
          const existingIds = new Set(state.chat.messages.map((m) => m.id));
          for (const m of incoming) {
            if (!existingIds.has(m.id)) state.chat.messages.push(m);
          }
          render();
          scrollChatToBottom();
        }
      } else {
        state.chat.messages = incoming;
        state.chat.loading = false;
        render();
        scrollChatToBottom();
      }
    } catch (err) {
      if (!incremental) {
        state.chat.loading = false;
        state.chat.error = err.message || 'Не удалось загрузить историю диалога.';
        render();
      }
    }
  }

  function startChatPolling() {
    stopChatPolling();
    chatPollTimer = setInterval(() => {
      if (state.me && state.me.role === 'guest' && state.activeTab === 'chat' && !document.hidden) {
        loadChatMessages(true);
      }
    }, 4500);
  }

  function stopChatPolling() {
    if (chatPollTimer) {
      clearInterval(chatPollTimer);
      chatPollTimer = null;
    }
  }

  function scrollChatToBottom() {
    requestAnimationFrame(() => {
      const box = document.getElementById('club-chat-messages');
      if (box) box.scrollTop = box.scrollHeight;
    });
  }

  async function sendChatMessage() {
    const text = (state.chat.draft || '').trim();
    if (!text || state.chat.sending) return;
    state.chat.sending = true;
    state.chat.sendError = '';
    // Защита от дубля при повторной отправке после сбоя: используем один и тот же client_msg_id до успеха
    const msgId = state.chat.pendingMsgId || newReqId('cmsg');
    state.chat.pendingMsgId = msgId;
    safeStorageSet(STORAGE_KEYS.chatDraftMsgId, msgId);
    render();
    try {
      const res = await api('send', { text, client_msg_id: msgId });
      if (res.message) {
        const exists = state.chat.messages.some((m) => Number(m.id) === Number(res.message.id));
        if (!exists) state.chat.messages.push(res.message);
      }
      state.chat.draft = '';
      state.chat.pendingMsgId = '';
      safeStorageSet(STORAGE_KEYS.chatDraft, '');
      safeStorageSet(STORAGE_KEYS.chatDraftMsgId, '');
      state.chat.sending = false;
      render();
      scrollChatToBottom();
    } catch (err) {
      // Черновик и client_msg_id сохранены для безопасного повтора без потери текста и без дубля
      state.chat.sending = false;
      state.chat.sendError = err.message || 'Сбой отправки. Черновик сохранён — нажмите «Отправить» для повтора.';
      render();
    }
  }

  // ─── Сценарии МАСТЕРА: Расписание, Досье + Заметка, Зарплата, Push ────────

  async function loadMasterSchedule(newDate, newStaffId) {
    if (newDate) state.masterSchedule.date = newDate;
    if (newStaffId) state.masterSchedule.staffId = Number(newStaffId);
    state.masterSchedule.loading = true;
    state.masterSchedule.error = '';
    render();
    try {
      const payload = { date: state.masterSchedule.date };
      if (state.me && state.me.role === 'owner' && state.masterSchedule.staffId) {
        payload.staff_id = Number(state.masterSchedule.staffId);
      }
      const res = await api('schedule', payload);
      state.masterSchedule.data = res;
    } catch (err) {
      state.masterSchedule.error = err.message || 'Не удалось загрузить расписание из YClients.';
    } finally {
      state.masterSchedule.loading = false;
      render();
    }
  }

  async function openClientDossier(recordId) {
    state.dossier = {
      open: true,
      recordId,
      loading: true,
      error: '',
      data: null,
      noteDraft: '',
      noteSaving: false,
      noteSavedMsg: '',
    };
    render();
    try {
      const res = await api('dossier', { record_id: recordId });
      state.dossier.data = res;
      state.dossier.noteDraft = (res.personal_note && res.personal_note.note) || '';
    } catch (err) {
      state.dossier.error = err.message || 'Не удалось открыть досье клиента.';
    } finally {
      state.dossier.loading = false;
      render();
    }
  }

  async function saveMasterPersonalNote() {
    if (!state.dossier.open || !state.dossier.recordId || state.dossier.noteSaving) return;
    state.dossier.noteSaving = true;
    state.dossier.noteSavedMsg = '';
    render();
    try {
      const res = await api('note', {
        record_id: state.dossier.recordId,
        note: state.dossier.noteDraft || '',
      });
      state.dossier.noteDraft = res.note || '';
      state.dossier.noteSavedMsg = 'Сохранено (' + fmtTimeMoscow(res.updated_at) + ') · видно только вам';
      if (state.dossier.data) {
        state.dossier.data.personal_note = { note: res.note || '', updated_at: res.updated_at };
      }
    } catch (err) {
      showToast(err.message || 'Не удалось сохранить заметку.', true);
    } finally {
      state.dossier.noteSaving = false;
      render();
    }
  }

  async function loadMasterSalary(cycleKey) {
    if (cycleKey) state.masterSalary.cycle = cycleKey;
    state.masterSalary.loading = true;
    state.masterSalary.error = '';
    render();
    try {
      const res = await api('my_salary', { cycle: state.masterSalary.cycle });
      state.masterSalary.data = res;
    } catch (err) {
      state.masterSalary.data = null;
      state.masterSalary.error = err.message || 'Сбой YClients CRM при расчёте зарплаты.';
    } finally {
      state.masterSalary.loading = false;
      render();
    }
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    const rawData = window.atob(base64);
    const out = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; i++) out[i] = rawData.charCodeAt(i);
    return out;
  }

  async function syncMasterPushStatus() {
    state.masterPush.permission =
      typeof Notification !== 'undefined' ? Notification.permission : 'unsupported';
    state.masterPush.error = '';
    try {
      if ('serviceWorker' in navigator && 'PushManager' in window) {
        const reg = await navigator.serviceWorker.getRegistration('/app/');
        const sub = reg && reg.pushManager ? await reg.pushManager.getSubscription() : null;
        if (sub && sub.endpoint) {
          const st = await api('push', { mode: 'status', endpoint: sub.endpoint });
          state.masterPush.subscribed = Boolean(st.subscribed);
        } else {
          state.masterPush.subscribed = false;
        }
      }
    } catch (_e) {
      state.masterPush.subscribed = false;
    }
    render();
  }

  async function enableMasterPushByClick() {
    if (state.masterPush.busy) return;
    if (typeof Notification === 'undefined' || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      state.masterPush.error = 'Web Push не поддерживается в этом окружении. Откройте установленное приложение с экрана «Домой».';
      render();
      return;
    }
    state.masterPush.busy = true;
    state.masterPush.error = '';
    state.masterPush.info = '';
    render();
    try {
      // Разрешение запрашивается СТРОГО по нажатию мастера
      const perm = await Notification.requestPermission();
      state.masterPush.permission = perm;
      if (perm !== 'granted') {
        state.masterPush.subscribed = false;
        state.masterPush.info = 'Push-уведомления отключены. Ваше расписание остаётся полностью доступным во вкладке «Расписание».';
        state.masterPush.busy = false;
        render();
        return;
      }
      const keyRes = await api('push_key', {});
      if (!keyRes.public_key) {
        throw new Error('На сервере не настроен VAPID-ключ для Web Push.');
      }
      const reg = await navigator.serviceWorker.register('/app/service-worker.js', { scope: '/app/' });
      await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) {
        sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(keyRes.public_key),
        });
      }
      await api('push', { mode: 'subscribe', subscription: sub.toJSON() });
      state.masterPush.subscribed = true;
      state.masterPush.info = 'Устройство подключено: уведомления о новой записи, переносе и отмене будут открывать ваше расписание.';
    } catch (err) {
      state.masterPush.error = err.message || 'Не удалось подключить Web Push.';
    } finally {
      state.masterPush.busy = false;
      render();
    }
  }

  async function disableMasterPush() {
    if (state.masterPush.busy) return;
    state.masterPush.busy = true;
    render();
    try {
      let endpoint = '';
      const reg = await navigator.serviceWorker.getRegistration('/app/');
      const sub = reg && reg.pushManager ? await reg.pushManager.getSubscription() : null;
      if (sub) {
        endpoint = sub.endpoint || '';
        await sub.unsubscribe().catch(() => null);
      }
      await api('push', { mode: 'unsubscribe', endpoint });
      state.masterPush.subscribed = false;
      state.masterPush.info = 'Подписка этого устройства отключена.';
    } catch (err) {
      state.masterPush.error = err.message || 'Не удалось отключить подписку.';
    } finally {
      state.masterPush.busy = false;
      render();
    }
  }

  // ─── Сценарии РУКОВОДИТЕЛЯ: Обзор, Зарплаты, Смены ────────────────────────

  async function loadOwnerOverview(period, dateStr) {
    if (period) state.ownerOverview.period = period;
    if (dateStr) state.ownerOverview.date = dateStr;
    state.ownerOverview.loading = true;
    state.ownerOverview.error = '';
    render();
    try {
      const res = await api('report', {
        period: state.ownerOverview.period,
        date: state.ownerOverview.date,
      });
      state.ownerOverview.data = res;
    } catch (err) {
      state.ownerOverview.data = null;
      state.ownerOverview.error = err.message || 'Не удалось загрузить отчёт из YClients.';
    } finally {
      state.ownerOverview.loading = false;
      render();
    }
  }

  async function loadOwnerSalaries(period) {
    if (period) state.ownerSalaries.period = period;
    state.ownerSalaries.loading = true;
    state.ownerSalaries.error = '';
    render();
    try {
      const res = await api('report', { period: state.ownerSalaries.period });
      state.ownerSalaries.data = res;
    } catch (err) {
      state.ownerSalaries.data = null;
      state.ownerSalaries.error = err.message || 'Не удалось рассчитать зарплаты из YClients.';
    } finally {
      state.ownerSalaries.loading = false;
      render();
    }
  }

  async function confirmOwnerPayout(staffId, startIso, endIso) {
    if (state.ownerSalaries.confirmBusySid) return;
    state.ownerSalaries.confirmBusySid = staffId;
    render();
    try {
      await api('report', {
        mode: 'confirm_payout',
        staff_id: staffId,
        start: startIso,
        end: endIso,
      });
      showToast('Фактическая выплата подтверждена.');
      await loadOwnerSalaries();
    } catch (err) {
      showToast(err.message || 'Не удалось сохранить подтверждение выплаты.', true);
    } finally {
      state.ownerSalaries.confirmBusySid = null;
      render();
    }
  }

  async function loadOwnerShifts(newDateFrom) {
    if (newDateFrom) state.ownerShifts.dateFrom = newDateFrom;
    state.ownerShifts.loading = true;
    state.ownerShifts.error = '';
    render();
    try {
      const dTo = addDaysISO(state.ownerShifts.dateFrom, 6);
      const res = await api('shift', {
        mode: 'view',
        date_from: state.ownerShifts.dateFrom,
        date_to: dTo,
      });
      state.ownerShifts.data = res;
    } catch (err) {
      state.ownerShifts.data = null;
      state.ownerShifts.error = err.message || 'Не удалось загрузить график смен из YClients.';
    } finally {
      state.ownerShifts.loading = false;
      render();
    }
  }

  function openShiftEditor(staffId, masterName, dayObj) {
    const firstSlot = (dayObj.slots && dayObj.slots[0]) || { from: '10:00', to: '21:00' };
    const lastSlot = (dayObj.slots && dayObj.slots[dayObj.slots.length - 1]) || firstSlot;
    state.ownerShifts.editor = {
      staff_id: staffId,
      master_name: masterName,
      date: dayObj.date,
      currentSlots: dayObj.slots || [],
      bookings: dayObj.bookings || [],
      dayOff: !dayObj.is_working,
      workStart: firstSlot.from || '10:00',
      workEnd: lastSlot.to || '21:00',
      preview: null,
      busy: false,
      error: '',
      appliedMsg: '',
    };
    render();
  }

  async function previewShiftChange() {
    const ed = state.ownerShifts.editor;
    if (!ed || ed.busy) return;
    ed.busy = true;
    ed.error = '';
    ed.preview = null;
    ed.appliedMsg = '';
    render();
    try {
      const res = await api('shift', {
        mode: 'preview',
        staff_id: ed.staff_id,
        date: ed.date,
        shift_action: ed.dayOff ? 'close_day' : 'set_hours',
        work_start: ed.dayOff ? '' : ed.workStart,
        work_end: ed.dayOff ? '' : ed.workEnd,
      });
      ed.preview = res;
    } catch (err) {
      ed.error = err.message || 'Изменение конфликтует с записями.';
    } finally {
      ed.busy = false;
      render();
    }
  }

  async function applyShiftChange() {
    const ed = state.ownerShifts.editor;
    if (!ed || ed.busy || !ed.preview) return;
    ed.busy = true;
    ed.error = '';
    render();
    try {
      const res = await api('shift', {
        mode: 'apply',
        staff_id: ed.staff_id,
        date: ed.date,
        shift_action: ed.dayOff ? 'close_day' : 'set_hours',
        work_start: ed.dayOff ? '' : ed.workStart,
        work_end: ed.dayOff ? '' : ed.workEnd,
      });
      const slotsCount = Array.isArray(res.available_guest_slots) ? res.available_guest_slots.length : 0;
      state.ownerShifts.editor = null;
      showToast(
        res.is_working
          ? 'Смена сохранена и перечитана из YClients (свободных слотов для гостей: ' + slotsCount + ').'
          : 'Назначен выходной — график перечитан из YClients.'
      );
      await loadOwnerShifts();
    } catch (err) {
      ed.busy = false;
      ed.error = err.message || 'Не удалось сохранить смену в YClients.';
      render();
    }
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  РЕНДЕРИНГ ИНТЕРФЕЙСА
  // ═══════════════════════════════════════════════════════════════════════════

  function renderInstallGate() {
    const platform = state.installPlatform;
    let bodyHTML = '';

    if (platform === 'android') {
      const hasPrompt = Boolean(window.__clubDeferredPrompt);
      bodyHTML =
        '<div class="card card-accent-border">' +
        '<p class="eyebrow">Android · Закрытое приложение</p>' +
        '<h2 class="section-title">Установите на главный экран</h2>' +
        (hasPrompt
          ? '<p class="gate-lead" style="margin-bottom:14px;">Нажмите кнопку ниже, чтобы добавить «Мужскую Эстетику» на главный экран телефона и войти через @malesthetic_bot.</p>' +
            '<button type="button" class="btn btn-accent btn-full" data-act="android-install">Установить приложение</button>'
          : '<p class="gate-lead" style="margin-bottom:10px;">Установите приложение через меню вашего браузера, затем откройте его с иконки на главном экране:</p>' +
            '<div class="install-steps">' +
            '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Откройте меню браузера <strong>⋮</strong> в правом верхнем углу экрана.</div></div>' +
            '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите <strong>«Установить приложение»</strong> или <strong>«Добавить на гл. экран»</strong>.</div></div>' +
            '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Запустите «Мужскую Эстетику» с новой иконки на экране телефона.</div></div>' +
            '</div>') +
        '</div>';
    } else if (platform === 'ios') {
      bodyHTML =
        '<div class="card card-accent-border">' +
        '<p class="eyebrow">iPhone и iPad · Safari</p>' +
        '<h2 class="section-title">Добавьте на экран «Домой»</h2>' +
        '<p class="gate-lead">Личный кабинет открывается только с установленной иконки на экране «Домой».</p>' +
        '<div class="install-steps">' +
        '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Откройте эту страницу в <strong>Safari</strong> и нажмите кнопку <strong>«Поделиться»</strong> в нижней панели.</div></div>' +
        '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите пункт <strong>«На экран «Домой»»</strong>.</div></div>' +
        '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Нажмите <strong>«Добавить»</strong> в правом верхнем углу и откройте приложение с иконки <strong>|M|</strong>.</div></div>' +
        '</div>' +
        '</div>';
    } else {
      const qrSvg = window.ClubQR
        ? window.ClubQR.toSVG(CLUB_URL, { size: 176, dark: '#111111', light: '#F4F0EB', margin: 2 })
        : '';
      bodyHTML =
        '<div class="qr-box">' +
        '<p class="eyebrow">Мобильное приложение</p>' +
        '<h2 class="section-title" style="margin-bottom:6px;">Откройте на телефоне</h2>' +
        '<p class="gate-lead" style="max-width:320px;">Наведите камеру смартфона на QR-код, чтобы открыть страницу установки на iPhone или Android.</p>' +
        '<div class="qr-frame">' + qrSvg + '</div>' +
        '<div class="qr-url">' + esc(CLUB_URL) + '</div>' +
        '</div>';
    }

    return (
      '<div class="app-shell">' +
      '<header class="topbar">' +
      '<div class="brand-lockup">' +
      monogramSVG('#F4F0EB', 28) +
      '<div class="brand-titles">' +
      '<div class="brand-name">Мужская Эстетика</div>' +
      '<div class="brand-sub">Ставрополь</div>' +
      '</div></div>' +
      '</header>' +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' +
      '<div class="gate-hero">' +
      '<div class="gate-monogram-box">' + monogramSVG('#07070A', 34) + '</div>' +
      '<p class="eyebrow">Барбершоп · Ставрополь</p>' +
      '<h1 class="gate-title">Мужская Эстетика</h1>' +
      '<p class="gate-lead">Запись к вашему мастеру в три нажатия, карта постоянного гостя и личный чат с администратором салона.</p>' +
      '</div>' +
      '<div style="margin-top:12px;">' + bodyHTML + '</div>' +
      '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;padding-top:8px;">Ежедневно 10:00–21:00 · Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  function renderAuthScreen() {
    let content = '';
    if (state.authStatus === 'checking') {
      content =
        '<div class="state-box">' +
        '<p class="state-title">Проверяем сессию…</p>' +
        '<p class="state-desc">Подключаемся к «Мужской Эстетике».</p>' +
        '</div>';
    } else if (state.authStatus === 'polling') {
      content =
        '<div class="maya-hero-card has-accent">' +
        '<p class="eyebrow">Ожидание подтверждения</p>' +
        '<div class="maya-hero-display" style="font-size:24px;">Подтвердите в Telegram</div>' +
        '<p class="maya-hero-sub" style="margin-bottom:18px;">Нажмите <strong>«Запустить / Start»</strong> в боте <strong>@malesthetic_bot</strong> и вернитесь в приложение — кабинет откроется автоматически.</p>' +
        '<a class="btn btn-accent btn-full" href="' + esc(state.loginDeepLink) + '" target="_blank" rel="noopener" style="margin-bottom:8px;">Открыть @malesthetic_bot ' + navIconSVG('arrow') + '</a>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="poll-now" style="margin-bottom:8px;">Я подтвердил — проверить</button>' +
        '<button type="button" class="btn btn-outline btn-full btn-sm" data-act="cancel-login">Начать заново</button>' +
        '</div>';
    } else if (state.authStatus === 'expired') {
      content =
        '<div class="maya-hero-card">' +
        '<p class="eyebrow">Время ожидания истекло</p>' +
        '<div class="maya-hero-display" style="font-size:24px;">Повторите вход</div>' +
        '<p class="maya-hero-sub" style="margin-bottom:18px;">Ссылка авторизации действует 10 минут. Создайте новую и подтвердите её в @malesthetic_bot.</p>' +
        '<button type="button" class="btn btn-accent btn-full" data-act="start-login">Войти через @malesthetic_bot ' + navIconSVG('arrow') + '</button>' +
        '</div>';
    } else if (state.authStatus === 'error') {
      content =
        '<div class="state-box error">' +
        '<p class="state-title">Нет связи с сервером</p>' +
        '<p class="state-desc">' + esc(state.authError) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="retry-session">Повторить</button>' +
        '</div>';
    } else {
      content =
        (state.authError ? '<div class="banner banner-error">' + esc(state.authError) + '</div>' : '') +
        '<div class="maya-hero-card">' +
        '<p class="eyebrow">Авторизация</p>' +
        '<div class="maya-hero-display" style="font-size:25px;">Вход в кабинет</div>' +
        '<p class="maya-hero-sub" style="margin-bottom:18px;">Вход через официального Telegram-бота салона <strong>@malesthetic_bot</strong> без паролей и SMS-кодов.</p>' +
        '<button type="button" class="btn btn-accent btn-full" data-act="start-login">Войти через @malesthetic_bot ' + navIconSVG('arrow') + '</button>' +
        '</div>';
    }

    return (
      '<div class="app-shell">' +
      '<header class="topbar">' +
      '<div class="brand-lockup">' +
      monogramSVG('#F4F0EB', 28) +
      '<div class="brand-titles">' +
      '<div class="brand-name">Мужская Эстетика</div>' +
      '<div class="brand-sub">Ставрополь</div>' +
      '</div></div>' +
      '</header>' +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' +
      '<div class="gate-hero" style="margin-bottom:10px;">' +
      '<div class="gate-monogram-box">' + monogramSVG('#07070A', 34) + '</div>' +
      '<p class="eyebrow">Мобильное приложение</p>' +
      '<h1 class="gate-title">Добро пожаловать</h1>' +
      '<p class="gate-lead">Ежедневно с 10:00 до 21:00 · Ставрополь, ул. Лермонтова, 343.</p>' +
      '</div>' +
      content +
      '</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  // ─── Вспомогательные карточки ГОСТЯ ───────────────────────────────────────

  function renderPhoneLinkBanner() {
    if (!state.me || state.me.role !== 'guest' || state.me.phone_linked) return '';
    const link = (state.me && state.me.link_phone_url) || ('https://t.me/' + BOT_USERNAME + '?start=linkphone');
    return (
      '<div class="banner banner-accent">' +
      '<div style="font-weight:600;margin-bottom:4px;">Привяжите номер к карте YClients</div>' +
      '<div style="color:var(--ink-dim);margin-bottom:10px;">Для записи в три нажатия и загрузки вашей истории посещений подтвердите номер телефона кнопкой контакта в боте.</div>' +
      '<a href="' + esc(link) + '" target="_blank" rel="noopener" class="btn btn-accent btn-sm btn-full">Подтвердить номер в @malesthetic_bot</a>' +
      '</div>'
    );
  }

  function renderMasterAvatar(photo, initials, name) {
    if (photo) {
      return (
        '<div class="master-avatar">' +
        '<img src="' + esc(photo) + '" alt="' + esc(name || '') + '" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'block\';">' +
        '<span class="master-initials" style="display:none;">' + esc(initials || 'МЭ') + '</span>' +
        '</div>'
      );
    }
    return '<div class="master-avatar"><span class="master-initials">' + esc(initials || 'МЭ') + '</span></div>';
  }

  function renderUpcomingVisitCard(v, idx) {
    const svcs = (v.services || []).map((s) => s.title).join(', ');
    return (
      '<div class="card ' + (idx === 0 ? 'card-accent-border' : '') + '">' +
      '<div class="visit-card-head">' +
      '<div>' +
      '<div class="eyebrow" style="margin-bottom:2px;">Ближайший визит</div>' +
      '<div class="visit-datetime">' + esc(fmtDateHuman(v.date)) + ' · ' + esc(v.time) + '</div>' +
      '</div>' +
      '<div class="visit-cost">' + esc(fmtRub(v.total_cost)) + '</div>' +
      '</div>' +
      '<div class="visit-master-row">' +
      renderMasterAvatar(v.master_photo, v.master_initials, v.master_name) +
      '<div>' +
      '<div style="font-weight:600;font-size:14px;">' + esc(v.master_name) + '</div>' +
      '<div class="mono" style="font-size:11px;color:var(--ink-dim);">' + esc(v.master_rank || 'Мастер') + '</div>' +
      '</div>' +
      '</div>' +
      '<div class="visit-services">' + esc(svcs) + '</div>' +
      '<div class="visit-actions">' +
      '<button type="button" class="btn btn-surface btn-sm" data-act="start-move" data-rid="' + esc(v.record_id) + '">Перенести</button>' +
      '<button type="button" class="btn btn-danger btn-sm" data-act="ask-cancel" data-rid="' + esc(v.record_id) + '">Отменить</button>' +
      '</div>' +
      '</div>'
    );
  }

  // ─── Вкладка ГОСТЯ 1: Запись (композиция 3D-экрана MAYA + 3 нажатия) ───────

  function findUsualMaster() {
    const cd = state.card.data;
    const masters = state.booking.masters || [];
    if (!cd || !masters.length) return null;
    const upcoming = cd.upcoming || [];
    if (upcoming.length > 0 && upcoming[0].staff_id) {
      const m = masters.find((x) => Number(x.id) === Number(upcoming[0].staff_id));
      if (m) return m;
    }
    const hist = cd.history || [];
    for (const h of hist) {
      if (h.status !== 'cancelled' && h.staff_id) {
        const m = masters.find((x) => Number(x.id) === Number(h.staff_id));
        if (m) return m;
      }
    }
    return null;
  }

  function renderServiceCategoryChips() {
    const cur = state.booking.serviceCategory || 'all';
    let out = '<div class="chip-row scroll-x">';
    for (const cat of SERVICE_CATEGORIES) {
      out +=
        '<button type="button" class="maya-chip ' + (cur === cat.key ? 'active' : '') + '" data-act="filter-svc-cat" data-cat="' + esc(cat.key) + '">' +
        esc(cat.label) +
        '</button>';
    }
    out += '</div>';
    return out;
  }

  function renderGuestBookTab() {
    const b = state.booking;
    const cd = state.card.data;
    const upcoming = (cd && cd.upcoming) || [];
    let html = renderPhoneLinkBanner();

    // На шаге 1 показываем композицию с 3D-телефона на сайте:
    // 1) Hero-карточка «Ближайшее окно / Ближайший визит» + пилюля CTA «Записаться →»
    // 2) Пилюли категорий «Услуги» (Стрижка / Борода / Уход / Камуфляж)
    // 3) Карточка «Ваш мастер» (если есть история) + список 5 мастеров
    // 4) Полоса лояльности «БАЛЛЫ · КЭШБЭК 5%» + 4 быстрые плитки
    if (!b.rescheduleRecord && b.step === 1) {
      if (upcoming.length > 0) {
        const v = upcoming[0];
        const svcs = (v.services || []).map((s) => s.title).join(', ');
        html +=
          '<div class="maya-hero-card has-accent">' +
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
          '<div class="eyebrow" style="margin:0;">Ближайший визит</div>' +
          '<span class="mono" style="font-size:13px;color:var(--ink);">' + esc(fmtRub(v.total_cost)) + '</span>' +
          '</div>' +
          '<div class="maya-hero-display">' + esc(fmtDateHuman(v.date)) + ', ' + esc(v.time) + '</div>' +
          '<div style="display:flex;align-items:center;gap:10px;margin:10px 0 12px;">' +
          renderMasterAvatar(v.master_photo, v.master_initials, v.master_name) +
          '<div style="min-width:0;">' +
          '<div style="font-weight:500;font-size:14px;color:var(--ink);">' + esc(v.master_name) + '</div>' +
          '<div style="font-size:12px;color:var(--ink-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(svcs || v.master_rank || 'Запись подтверждена') + '</div>' +
          '</div></div>' +
          '<div style="display:flex;gap:8px;margin-bottom:10px;">' +
          '<button type="button" class="btn btn-surface btn-sm" style="flex:1;" data-act="start-move" data-rid="' + esc(v.record_id) + '">Перенести</button>' +
          '<button type="button" class="btn btn-danger btn-sm" style="flex:1;" data-act="ask-cancel" data-rid="' + esc(v.record_id) + '">Отменить</button>' +
          '</div>' +
          '<a href="#club-book-wizard" class="btn btn-accent btn-full" data-act="focus-book">Записаться ещё ' + navIconSVG('arrow') + '</a>' +
          '</div>';
      } else {
        html +=
          '<div class="maya-hero-card">' +
          '<div class="eyebrow">Ближайшее окно</div>' +
          '<div class="maya-hero-display">Сегодня, 10:00–21:00</div>' +
          '<p class="maya-hero-sub">Онлайн-запись к мастеру в три нажатия</p>' +
          '<a href="#club-book-wizard" class="btn btn-accent btn-full" style="margin-top:18px;" data-act="focus-book">Записаться ' + navIconSVG('arrow') + '</a>' +
          '</div>';
      }

      html +=
        '<div class="section-head-row" style="margin-top:4px;margin-bottom:10px;">' +
        '<span class="section-label">Услуги</span>' +
        '</div>' +
        renderServiceCategoryChips();

      const usualMaster = findUsualMaster();
      if (usualMaster) {
        html +=
          '<button type="button" class="master-card usual-master" data-act="pick-master" data-mid="' + esc(usualMaster.id) + '">' +
          renderMasterAvatar(usualMaster.photo, usualMaster.initials, usualMaster.name) +
          '<div class="master-info">' +
          '<div class="master-name">' + esc(usualMaster.name) + ' <span class="master-usual-tag">· ваш мастер</span></div>' +
          '<div class="master-rank">Постоянный мастер · рейтинг 5.0</div>' +
          '</div>' +
          '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
          '</button>';
      }

      if (cd && cd.loyalty) {
        const bal = Math.max(0, Math.round(Number(cd.loyalty.balance || 0)));
        const rate = Number(cd.loyalty.rate_pct || 5);
        const pct = bal > 0 ? Math.max(10, Math.min(100, Math.round((bal / 1500) * 100))) : 8;
        html +=
          '<button type="button" class="loyalty-strip" data-act="go-tab" data-tab="card">' +
          '<span class="loyalty-track"><span class="loyalty-fill" style="width:' + pct + '%;"></span></span>' +
          '<span class="loyalty-caption">' + esc(fmtRub(bal)) + ' · кэшбэк ' + esc(rate) + '%</span>' +
          '</button>';
      }
    }

    html += '<div id="club-book-wizard">';
    if (b.rescheduleRecord) {
      const rr = b.rescheduleRecord;
      html +=
        '<div class="banner banner-accent">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;">' +
        '<strong>Перенос записи #' + esc(rr.record_id) + '</strong>' +
        '<button type="button" class="back-btn" data-act="cancel-reschedule">Отмена переноса</button>' +
        '</div>' +
        '<div style="color:var(--ink-dim);">Мастер: ' + esc(rr.master_name) + ' · ' +
        esc((rr.services || []).map((s) => s.title).join(', ')) + ' · ' + esc(fmtRub(rr.total_cost)) +
        ' (состав услуг и скидка сохраняются).</div>' +
        '</div>';
    } else {
      html +=
        '<div class="section-head-row" style="margin-top:8px;">' +
        '<h2 class="section-label">Команда мастеров</h2>' +
        '<span class="section-rule"></span>' +
        '<span class="mono" style="font-size:10px;color:var(--ink-faint);">10:00–21:00 МСК</span>' +
        '</div>' +
        '<div class="stepper">' +
        '<button type="button" class="stepper-item ' + (b.step === 1 ? 'active' : 'done') + '" data-act="book-step" data-step="1">01 Мастер</button>' +
        '<button type="button" class="stepper-item ' + (b.step === 2 ? 'active' : (b.step > 2 ? 'done' : '')) + '" data-act="book-step" data-step="2" ' + (!b.selectedMaster ? 'disabled' : '') + '>02 Услуга</button>' +
        '<button type="button" class="stepper-item ' + (b.step === 3 ? 'active' : '') + '" data-act="book-step" data-step="3" ' + (!b.selectedServiceIds.length ? 'disabled' : '') + '>03 Время</button>' +
        '</div>';
    }

    if (b.step === 1 && !b.rescheduleRecord) {
      if (b.mastersLoading) {
        html += '<div class="state-box"><p class="state-title">Загружаем мастеров…</p></div>';
      } else if (b.mastersError) {
        html +=
          '<div class="state-box error">' +
          '<p class="state-title">Ошибка загрузки</p>' +
          '<p class="state-desc">' + esc(b.mastersError) + '</p>' +
          '<button type="button" class="btn btn-primary btn-sm" data-act="reload-masters">Повторить</button>' +
          '</div>';
      } else {
        html += '<div class="master-list">';
        for (const m of b.masters) {
          const isSel = b.selectedMaster && Number(b.selectedMaster.id) === Number(m.id);
          const photoUrl = m.photo || MASTER_PHOTOS_BY_ID[Number(m.id)] || '';
          html +=
            '<button type="button" class="master-card ' + (isSel ? 'selected' : '') + '" data-act="pick-master" data-mid="' + esc(m.id) + '">' +
            renderMasterAvatar(photoUrl, m.initials, m.name) +
            '<div class="master-info">' +
            '<div class="master-name">' + esc(m.name) + '</div>' +
            '<div class="master-rank">' + esc(m.rank) + ' · рейтинг 5.0</div>' +
            '</div>' +
            '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
            '</button>';
        }
        html += '</div>';
      }

      // 4 быстрые плитки MAYA (как на 3D-экране сайта)
      html +=
        '<div class="quick-tiles-grid">' +
        '<button type="button" class="quick-tile" data-act="go-tab" data-tab="card">' +
        navIconSVG('user') +
        '<span class="quick-tile-label">Карта</span>' +
        '</button>' +
        '<button type="button" class="quick-tile" data-act="jump-card-section" data-target="guest-shop-section">' +
        navIconSVG('bag') +
        '<span class="quick-tile-label">Магазин</span>' +
        '</button>' +
        '<button type="button" class="quick-tile" data-act="jump-card-section" data-target="guest-wishes-section">' +
        navIconSVG('spark') +
        '<span class="quick-tile-label">Пожелания</span>' +
        '</button>' +
        '<button type="button" class="quick-tile" data-act="open-contacts">' +
        navIconSVG('pin') +
        '<span class="quick-tile-label">Контакты</span>' +
        '</button>' +
        '</div>';
    } else if (b.step === 2 && !b.rescheduleRecord) {
      const m = b.selectedMaster;
      const mPhoto = (m && (m.photo || MASTER_PHOTOS_BY_ID[Number(m.id)])) || '';
      html +=
        '<div class="back-row">' +
        '<button type="button" class="back-btn" data-act="book-back" data-to="1">[ ← Мастера ]</button>' +
        '<button type="button" class="back-btn" data-act="toggle-multi">' +
        (b.multiMode ? '✓ Несколько услуг' : '+ Несколько услуг') +
        '</button>' +
        '</div>' +
        '<div class="card-subtle" style="display:flex;align-items:center;gap:12px;padding:11px 14px;">' +
        renderMasterAvatar(mPhoto, m.initials, m.name) +
        '<div><div style="font-weight:600;">' + esc(m.name) + '</div><div style="font-size:11.5px;color:var(--ink-dim);">' + esc(m.rank) + '</div></div>' +
        '</div>' +
        renderServiceCategoryChips();

      if (b.servicesLoading) {
        html += '<div class="state-box"><p class="state-title">Загружаем услуги из YClients…</p></div>';
      } else if (b.servicesError) {
        html +=
          '<div class="state-box error">' +
          '<p class="state-title">Не удалось загрузить прайс</p>' +
          '<p class="state-desc">' + esc(b.servicesError) + '</p>' +
          '<button type="button" class="btn btn-primary btn-sm" data-act="reload-services">Повторить</button>' +
          '</div>';
      } else if (!b.services.length) {
        html += '<div class="state-box"><p class="state-title">Услуги для онлайн-записи не найдены</p></div>';
      } else {
        const filteredSvcs = b.services.filter((s) => matchesServiceCategory(s.title, b.serviceCategory));
        const visibleSvcs = filteredSvcs.length ? filteredSvcs : b.services;
        if (!filteredSvcs.length && b.serviceCategory !== 'all') {
          html += '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:8px;">В выбранной категории нет отдельных позиций — показан весь прайс мастера:</div>';
        }
        html += '<div class="service-list">';
        for (const s of visibleSvcs) {
          const isSel = b.selectedServiceIds.includes(Number(s.id));
          html +=
            '<button type="button" class="service-card ' + (isSel ? 'selected' : '') + '" data-act="pick-service" data-sid="' + esc(s.id) + '">' +
            '<div>' +
            '<div class="service-title">' + (isSel ? '✓ ' : '') + esc(s.title) + '</div>' +
            '<div class="service-meta">' + esc(s.duration_min) + ' мин</div>' +
            '</div>' +
            '<div class="service-price">' + esc(fmtRub(s.price_min)) + '</div>' +
            '</button>';
        }
        html += '</div>';
        if (b.multiMode && b.selectedServiceIds.length > 0) {
          const selSvcs = b.services.filter((s) => b.selectedServiceIds.includes(Number(s.id)));
          const sum = selSvcs.reduce((a, x) => a + Number(x.price_min || 0), 0);
          html +=
            '<div style="margin-top:14px;">' +
            '<button type="button" class="btn btn-accent btn-full" data-act="proceed-multi">Выбрать время · ' +
            esc(selSvcs.length) + ' усл. · ' + esc(fmtRub(sum)) + ' ' + navIconSVG('arrow') +
            '</button></div>';
        }
      }
    } else if (b.step === 3) {
      const m = b.selectedMaster;
      const chosenSvcs = b.rescheduleRecord
        ? (b.rescheduleRecord.services || [])
        : b.services.filter((s) => b.selectedServiceIds.includes(Number(s.id)));
      const sumCost = b.rescheduleRecord
        ? b.rescheduleRecord.total_cost
        : chosenSvcs.reduce((a, x) => a + Number(x.price_min || 0), 0);

      html +=
        '<div class="back-row">' +
        (b.rescheduleRecord
          ? '<button type="button" class="back-btn" data-act="cancel-reschedule">[ ← Отмена переноса ]</button>'
          : '<button type="button" class="back-btn" data-act="book-back" data-to="2">[ ← Услуги ]</button>') +
        '<span class="mono" style="font-size:13px;font-weight:500;color:var(--ink);">' + esc(fmtRub(sumCost)) + '</span>' +
        '</div>' +
        '<div class="card-subtle" style="padding:11px 14px;">' +
        '<div style="font-weight:600;margin-bottom:2px;">' + esc(m ? m.name : '') + '</div>' +
        '<div style="font-size:12px;color:var(--ink-dim);">' + esc(chosenSvcs.map((s) => s.title).join(', ')) + '</div>' +
        '</div>' +
        '<div class="instant-book-notice">' +
        '<span class="instant-book-dot"></span>' +
        '<span>' +
        (b.rescheduleRecord
          ? 'Нажатие на свободный слот сразу переносит вашу запись'
          : 'Нажатие на свободный слот сразу оформляет запись') +
        '</span>' +
        '</div>';

      if (b.dates.length > 0) {
        html += '<div class="date-strip">';
        for (const ds of b.dates) {
          const parts = fmtDateShort(ds);
          const act = ds === b.selectedDate ? 'active' : '';
          html +=
            '<button type="button" class="date-chip ' + act + '" data-act="pick-date" data-date="' + esc(ds) + '">' +
            '<span class="date-chip-dow">' + esc(parts.dow) + '</span>' +
            '<span class="date-chip-day">' + esc(parts.day) + '</span>' +
            '</button>';
        }
        html += '</div>';
      }

      if (b.slotsError) {
        html += '<div class="banner banner-error">' + esc(b.slotsError) + '</div>';
      }

      if (b.slotsLoading) {
        html += '<div class="state-box"><p class="state-title">Ищем свободные слоты по графику мастера…</p></div>';
      } else if (!b.dates.length) {
        html +=
          '<div class="state-box">' +
          '<p class="state-title">Свободных дат в ближайшие 30 дней нет</p>' +
          '<p class="state-desc">Попробуйте выбрать другого мастера или напишите администратору в чат.</p>' +
          '</div>';
      } else if (!b.slots.length) {
        html +=
          '<div class="state-box">' +
          '<p class="state-title">На ' + esc(fmtDateHuman(b.selectedDate)) + ' свободных окон нет</p>' +
          '<p class="state-desc">Выберите другую дату в ленте выше.</p>' +
          '</div>';
      } else {
        html += '<div class="slots-grid">';
        for (const sl of b.slots) {
          html +=
            '<button type="button" class="slot-btn" data-act="commit-slot" data-time="' + esc(sl) + '" ' +
            (b.submitting ? 'disabled' : '') + '>' +
            esc(sl) +
            '</button>';
        }
        html += '</div>';
      }
    } else if (b.step === 4 && b.confirmedVisit) {
      const cv = b.confirmedVisit;
      html +=
        '<div class="card card-accent-border">' +
        '<p class="eyebrow">' + (cv.kind === 'moved' ? 'Перенос выполнен' : 'Запись подтверждена') + '</p>' +
        '<h3 class="section-title" style="margin-bottom:8px;">Ждём вас в салоне</h3>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Дата и время</span><span class="mono">' + esc(fmtDateHuman(cv.date)) + ' · ' + esc(cv.time) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Мастер</span><span>' + esc(cv.master_name) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги</span><span>' + esc(cv.services_label) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Стоимость</span><span class="mono">' + esc(fmtRub(cv.total_cost)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Адрес</span><span>ул. Лермонтова, 343</span></div>' +
        '<div style="display:flex;gap:8px;margin-top:14px;">' +
        '<button type="button" class="btn btn-accent" style="flex:1;" data-act="go-tab" data-tab="card">Моя карта</button>' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="new-booking">Ещё запись</button>' +
        '</div>' +
        '</div>';
    }

    html += '</div>';
    return html;
  }

  // ─── Вкладка ГОСТЯ 2: Моя карта ───────────────────────────────────────────

  function renderGuestCardTab() {
    let html = renderPhoneLinkBanner();

    if (state.card.orderCheck) {
      const oc = state.card.orderCheck;
      html +=
        '<div class="banner ' + (oc.isActive ? 'banner-accent' : (oc.error ? 'banner-error' : '')) + '">' +
        '<div style="font-weight:600;margin-bottom:4px;">Статус заказа ЮKassa</div>' +
        '<div>' + esc(oc.error && !oc.message ? oc.error : oc.message) + '</div>' +
        (!oc.isActive && !oc.loading && oc.error !== 'canceled'
          ? '<button type="button" class="btn btn-surface btn-sm" style="margin-top:8px;" data-act="recheck-order">Проверить ещё раз</button>'
          : '') +
        '</div>';
    }

    if (state.card.loading && !state.card.data) {
      return html + '<div class="state-box"><p class="state-title">Загружаем карту гостя…</p></div>';
    }
    if (state.card.error && !state.card.data) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка загрузки карты</p>' +
        '<p class="state-desc">' + esc(state.card.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-card">Повторить</button>' +
        '</div>'
      );
    }

    const d = state.card.data;
    if (!d) return html;
    const p = d.profile || {};
    const isRegular = p.status_code === 'regular';

    // Фирменная каменная карта гостя (#D2D2D2 с сайта malesthetic.pro)
    html +=
      '<div class="club-pass">' +
      '<div class="club-pass-top">' +
      '<div class="club-pass-brand">' +
      monogramSVG('#181818', 28) +
      '<div>' +
      '<div class="club-pass-brand-title">Мужская Эстетика</div>' +
      '<div class="club-pass-brand-sub">Карта гостя · Ставрополь</div>' +
      '</div></div>' +
      '<span class="club-status-pill ' + (isRegular ? 'is-regular' : '') + '">' + esc(p.status_label || 'Новенький') + '</span>' +
      '</div>' +
      '<h2 class="club-pass-owner">' + esc(p.name || 'Гость') + '</h2>' +
      '<div class="club-pass-metrics">' +
      '<div>' +
      '<div class="club-pass-metric-label">Завершённых визитов</div>' +
      '<div class="club-pass-metric-val">' + esc(p.completed_visits || 0) + '</div>' +
      '<div class="club-pass-metric-note">' + (isRegular ? 'Статус «Постоянник»' : 'Со 2-го визита — «Постоянник»') + '</div>' +
      '</div>' +
      '<div>' +
      '<div class="club-pass-metric-label">Бонусный баланс</div>' +
      '<div class="club-pass-metric-val">' + esc(fmtRub((d.loyalty && d.loyalty.balance) || 0)) + '</div>' +
      '<div class="club-pass-metric-note">Кэшбэк ' + esc((d.loyalty && d.loyalty.rate_pct) || 5) + '% с оплаты</div>' +
      '</div>' +
      '</div>' +
      '</div>';

    // Ближайшие записи
    html += '<div class="section-head-row"><h3 class="section-label">Ближайшие записи</h3><span class="section-rule"></span></div>';
    if (!d.upcoming || !d.upcoming.length) {
      html +=
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
        '<span style="color:var(--ink-dim);font-size:13px;">Предстоящих записей нет</span>' +
        '<button type="button" class="btn btn-accent btn-sm" data-act="go-tab" data-tab="book">Записаться</button>' +
        '</div>';
    } else {
      d.upcoming.forEach((v, idx) => {
        html += renderUpcomingVisitCard(v, idx);
      });
    }

    // Пожелания клиента (видны мастеру в досье)
    html +=
      '<div id="guest-wishes-section" class="section-head-row"><h3 class="section-label">Пожелания к визиту</h3><span class="section-rule"></span><span class="mono" style="font-size:10px;color:var(--ink-faint);">Видит мастер</span></div>' +
      '<div class="card">' +
      '<textarea id="club-wishes-input" class="textarea" maxlength="1000" placeholder="Например: минимум разговоров, средний фейд, укладка матовой глиной…">' +
      esc(state.card.wishesDraft !== null ? state.card.wishesDraft : ((d.wishes && d.wishes.wishes) || '')) +
      '</textarea>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;">' +
      '<span class="mono" style="font-size:10px;color:var(--ink-faint);">' +
      (d.wishes && d.wishes.updated_at ? 'Обновлено: ' + esc(String(d.wishes.updated_at).slice(0, 16).replace('T', ' ')) : 'Сохраняется в досье') +
      '</span>' +
      '<button type="button" class="btn btn-primary btn-sm" data-act="save-wishes" ' + (state.card.wishesSaving ? 'disabled' : '') + '>' +
      (state.card.wishesSaving ? 'Сохранение…' : 'Сохранить') +
      '</button>' +
      '</div></div>';

    // Действующие сертификаты и абонементы гостя
    html += '<div class="section-head-row"><h3 class="section-label">Мои сертификаты и абонементы</h3><span class="section-rule"></span></div>';
    if ((!d.certificates || !d.certificates.length) && (!d.subscriptions || !d.subscriptions.length)) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">Активных сертификатов и абонементов пока нет.</div>';
    } else {
      for (const s of (d.subscriptions || [])) {
        let bars = '';
        for (let i = 0; i < s.visits_total; i++) {
          bars += '<span class="sub-bar ' + (i < s.visits_remaining ? 'filled' : '') + '"></span>';
        }
        html +=
          '<div class="card">' +
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">' +
          '<div><div style="font-weight:600;">Абонемент «' + esc(s.title) + '»</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);">' + esc(s.tier_label) + ' · до ' + esc(fmtDateHuman(s.expires_at)) + '</div></div>' +
          '<span class="badge ' + (s.status === 'active' ? 'badge-accent' : '') + '">' + esc(s.status_label) + '</span>' +
          '</div>' +
          '<div class="sub-bars">' + bars + '</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Использовано: ' + esc(s.visits_used) + ' · Осталось: ' + esc(s.visits_remaining) + ' из ' + esc(s.visits_total) + '</div>' +
          '</div>';
      }
      for (const c of (d.certificates || [])) {
        html +=
          '<div class="card">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span style="font-weight:600;">Сертификат ' + esc(fmtRub(c.amount)) + '</span>' +
          '<span class="badge ' + (c.status === 'active' ? 'badge-accent' : '') + '">' + esc(c.status_label) + '</span>' +
          '</div>' +
          '<div class="mono" style="font-size:12px;color:var(--ink);">Код: ' + esc(c.code) + '</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:3px;">Действует до ' + esc(fmtDateHuman(c.expires_at)) + '</div>' +
          '</div>';
      }
    }

    // Витрина покупки ЮKassa (строго по каталогу салона)
    const cat = d.catalog || { certificates: [], subscriptions: [] };
    html +=
      '<div id="guest-shop-section" class="section-head-row"><h3 class="section-label">Покупка онлайн · ЮKassa</h3><span class="section-rule"></span></div>' +
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (state.card.purchaseTab === 'cert' ? 'active' : '') + '" data-act="purchase-tab" data-ptab="cert">Сертификаты</button>' +
      '<button type="button" class="seg-tab ' + (state.card.purchaseTab === 'sub' ? 'active' : '') + '" data-act="purchase-tab" data-ptab="sub">Абонементы</button>' +
      '</div>';

    if (state.card.purchaseTab === 'cert') {
      html += '<div class="card"><div style="font-size:12px;color:var(--ink-dim);margin-bottom:10px;">Электронный сертификат действует 12 месяцев и появляется в карте сразу после подтверждения оплаты в ЮKassa.</div><div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;">';
      for (const item of (cat.certificates || [])) {
        html +=
          '<button type="button" class="btn btn-surface" style="flex-direction:column;padding:12px 6px;" data-act="buy-cert" data-amount="' + esc(item.amount) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
          '<span class="mono" style="font-size:13px;">' + esc(fmtRub(item.amount)) + '</span>' +
          '<span style="font-size:9px;color:var(--ink-dim);margin-top:2px;">Купить</span>' +
          '</button>';
      }
      html += '</div></div>';
    } else {
      for (const subItem of (cat.subscriptions || [])) {
        html +=
          '<div class="card" style="display:flex;align-items:center;justify-content:space-between;gap:12px;">' +
          '<div>' +
          '<div style="font-weight:600;font-size:14px;">' + esc(subItem.title) + ' · ' + esc(subItem.visits_total) + ' визита</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);">' + esc(subItem.tier_label) + ' · ' + esc(subItem.duration_days) + ' дней</div>' +
          '</div>' +
          '<button type="button" class="btn btn-surface btn-sm mono" data-act="buy-sub" data-plan="' + esc(subItem.plan) + '" data-tier="' + esc(subItem.tier) + '" data-price="' + esc(subItem.price_rub) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
          esc(fmtRub(subItem.price_rub)) +
          '</button>' +
          '</div>';
      }
    }

    // Полная история посещений от новых к старым
    html +=
      '<div class="section-head-row">' +
      '<h3 class="section-label">История посещений</h3>' +
      '<span class="mono" style="font-size:11px;color:var(--ink-faint);">' + esc((d.history || []).length) + ' зап.</span>' +
      '</div>';

    if (!d.history || !d.history.length) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">История посещений появится после первого визита в салон.</div>';
    } else {
      for (const h of d.history) {
        const svcs = (h.services || []).map((s) => s.title).join(', ');
        const stBadge =
          h.status === 'cancelled'
            ? '<span class="badge" style="color:var(--danger);border-color:rgba(226,109,100,0.35);">Отменён</span>'
            : (h.status === 'completed' ? '<span class="badge badge-ok">Завершён</span>' : '<span class="badge">Архив</span>');
        html +=
          '<div class="card">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span class="mono" style="font-size:12px;color:var(--ink-dim);">' + esc(fmtDateHuman(h.date)) + ' · ' + esc(h.time) + '</span>' +
          stBadge +
          '</div>' +
          '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
          '<span style="font-weight:600;">' + esc(h.master_name) + '</span>' +
          '<span class="mono" style="font-size:13px;">' + esc(fmtRub(h.total_cost)) + '</span>' +
          '</div>' +
          '<div style="font-size:12px;color:var(--ink-dim);margin-bottom:10px;">' + esc(svcs) + '</div>' +
          (h.can_repeat
            ? '<button type="button" class="btn btn-outline btn-sm btn-full" data-act="repeat-visit" data-rid="' + esc(h.record_id) + '">Повторить визит</button>'
            : '') +
          '</div>';
      }
    }

    return html;
  }

  // ─── Вкладка ГОСТЯ 3: Личный чат с живым администратором ──────────────────

  function renderGuestChatTab() {
    let msgsHTML = '';
    if (state.chat.loading && !state.chat.messages.length) {
      msgsHTML = '<div class="state-box"><p class="state-title">Загружаем переписку…</p></div>';
    } else if (state.chat.error && !state.chat.messages.length) {
      msgsHTML =
        '<div class="state-box error">' +
        '<p class="state-title">Нет связи с чатом</p>' +
        '<p class="state-desc">' + esc(state.chat.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-chat">Повторить</button>' +
        '</div>';
    } else if (!state.chat.messages.length) {
      msgsHTML =
        '<div class="state-box" style="margin-top:12px;">' +
        '<p class="state-title">Онлайн-администратор салона</p>' +
        '<p class="state-desc" style="margin-bottom:0;">Напишите любой вопрос по записи, парковке, сертификатам или переносу визита — живой администратор ответит вам прямо в этот диалог.</p>' +
        '</div>';
    } else {
      for (const m of state.chat.messages) {
        const side = m.sender_role === 'admin' ? 'admin' : 'guest';
        const author = side === 'admin' ? (m.sender_name || 'Администратор') : 'Вы';
        msgsHTML +=
          '<div class="chat-bubble-wrap ' + side + '">' +
          '<div class="chat-sender">' + esc(author) + '</div>' +
          '<div class="chat-bubble">' + esc(m.text) + '</div>' +
          '<div class="chat-time">' + esc(fmtTimeMoscow(m.created_at)) + '</div>' +
          '</div>';
      }
    }

    return (
      '<div class="chat-viewport">' +
      '<div id="club-chat-messages" class="chat-messages">' +
      msgsHTML +
      (state.chat.sendError ? '<div class="banner banner-error">' + esc(state.chat.sendError) + '</div>' : '') +
      '</div>' +
      '<form id="club-chat-form" class="chat-composer">' +
      '<div class="chat-composer-pill">' +
      '<textarea id="club-chat-input" class="chat-input" rows="1" maxlength="2000" placeholder="Сообщение администратору…">' +
      esc(state.chat.draft) +
      '</textarea>' +
      '<button type="submit" class="chat-send-btn" ' + (state.chat.sending ? 'disabled' : '') + '>' +
      (state.chat.sending ? '…' : 'Отправить') +
      '</button>' +
      '</div>' +
      '</form>' +
      '</div>'
    );
  }

  // ─── КАБИНЕТ МАСТЕРА: Расписание, Зарплата, Уведомления ───────────────────

  const OWNER_SCHEDULE_STAFF_LIST = [
    { id: 1461615, short: 'Моё · Стас' },
    { id: 1460233, short: 'Илья' },
    { id: 1461618, short: 'Алексей' },
    { id: 1461621, short: 'Максим' },
    { id: 3278920, short: 'Александр' },
  ];

  function renderMasterScheduleTab() {
    const ms = state.masterSchedule;
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    const ownSid = Number((state.me && state.me.staff_id) || 1461615);
    const activeSid = isOwner ? Number(ms.staffId || ownSid) : ownSid;
    const today = (state.me && state.me.salon && state.me.salon.today) || todayMoscowISO();
    const stripDates = [];
    for (let i = -1; i <= 5; i++) stripDates.push(addDaysISO(today, i));
    if (!stripDates.includes(ms.date)) stripDates.unshift(ms.date);

    let topCard = '';
    if (isOwner) {
      const mp = state.masterPush;
      const pushBtn = mp.subscribed
        ? '<button type="button" class="btn btn-surface btn-sm" data-act="disable-push" ' + (mp.busy ? 'disabled' : '') + '>Push вкл · Откл.</button>'
        : '<button type="button" class="btn btn-accent btn-sm" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>' + (mp.busy ? '…' : 'Включить push') + '</button>';
      topCard =
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 13px;margin-bottom:10px;">' +
        '<div><div class="eyebrow" style="margin-bottom:2px;">Руководитель · Мастер</div>' +
        '<div style="font-size:13px;">' + (mp.subscribed ? 'Push о ваших записях активны' : 'Уведомления о ваших личных записях') + '</div></div>' +
        pushBtn +
        '</div>' +
        (mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '') +
        (mp.info ? '<div class="banner banner-accent">' + esc(mp.info) + '</div>' : '') +
        '<div class="date-strip" style="margin-bottom:10px;">' +
        OWNER_SCHEDULE_STAFF_LIST.map((st) =>
          '<button type="button" class="seg-tab ' + (activeSid === st.id ? 'active' : '') + '" style="flex:0 0 auto;" data-act="owner-sched-staff" data-sid="' + st.id + '">' +
          esc(st.short) +
          '</button>'
        ).join('') +
        '</div>';
    } else {
      topCard =
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 13px;">' +
        '<div><div class="eyebrow" style="margin-bottom:2px;">Четверговые выплаты</div><div style="font-size:13px;">Расчёт начислений и текущий цикл</div></div>' +
        '<button type="button" class="btn btn-accent btn-sm" data-act="go-tab" data-tab="salary">Зарплата →</button>' +
        '</div>';
    }

    let html =
      topCard +
      '<div class="section-head-row">' +
      '<h2 class="section-label">' + (isOwner && activeSid === ownSid ? 'Моё расписание · ' : 'Расписание · ') + esc(fmtDateHuman(ms.date)) + '</h2>' +
      '<input type="date" id="master-date-picker" class="input mono" style="width:auto;padding:5px 8px;font-size:11px;" value="' + esc(ms.date) + '">' +
      '</div>' +
      '<div class="date-strip">';

    for (const ds of stripDates) {
      const p = fmtDateShort(ds);
      html +=
        '<button type="button" class="date-chip ' + (ds === ms.date ? 'active' : '') + '" data-act="master-date" data-date="' + esc(ds) + '">' +
        '<span class="date-chip-dow">' + esc(ds === today ? 'сег' : p.dow) + '</span>' +
        '<span class="date-chip-day">' + esc(p.day) + '</span>' +
        '</button>';
    }
    html += '</div>';

    if (ms.loading) {
      return html + '<div class="state-box"><p class="state-title">Загружаем расписание…</p></div>';
    }
    if (ms.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Нет связи с YClients</p>' +
        '<p class="state-desc">' + esc(ms.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-master-schedule">Повторить</button>' +
        '</div>'
      );
    }

    const d = ms.data;
    if (!d) return html;
    const shiftText =
      d.is_working && d.shift_slots && d.shift_slots.length
        ? 'Смена: ' + d.shift_slots.map((s) => s.from + '–' + s.to).join(', ')
        : 'Выходной по графику';

    html +=
      '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:10px;">' +
      esc(shiftText) + ' · Записей: ' + esc((d.records || []).length) +
      '</div>';

    if (!d.records || !d.records.length) {
      html += '<div class="state-box"><p class="state-title">На выбранный день записей нет</p></div>';
    } else {
      for (const r of d.records) {
        const isReg = r.guest_status_code === 'regular';
        html +=
          '<button type="button" class="schedule-row" data-act="open-dossier" data-rid="' + esc(r.record_id) + '">' +
          '<div class="schedule-time">' + esc(r.time) + '</div>' +
          '<div class="schedule-main">' +
          '<div class="schedule-client">' + esc(r.client_name) + '</div>' +
          '<div class="schedule-service">' + esc(r.services_label) + '</div>' +
          '</div>' +
          '<span class="badge ' + (isReg ? 'badge-accent' : '') + '">' + esc(r.guest_status_label) + '</span>' +
          '</button>';
      }
    }
    return html;
  }

  function renderMasterSalaryTab() {
    const ms = state.masterSalary;
    if (ms.loading && !ms.data) {
      return '<div class="state-box"><p class="state-title">Рассчитываем зарплату по оплатам YClients…</p></div>';
    }
    if (ms.error) {
      return (
        '<div class="state-box error">' +
        '<p class="state-title">Сбой загрузки из YClients CRM</p>' +
        '<p class="state-desc">' + esc(ms.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-my-salary">Повторить загрузку</button>' +
        '</div>'
      );
    }

    const d = ms.data;
    if (!d) return '';
    const cycles = d.available_cycles || [];
    let html = '<div class="seg-tabs">';
    for (const c of cycles) {
      html +=
        '<button type="button" class="seg-tab ' + (d.cycle === c.key ? 'active' : '') + '" data-act="salary-cycle" data-cycle="' + esc(c.key) + '">' +
        esc(c.label) +
        '</button>';
    }
    html += '</div>';

    html +=
      '<div class="maya-hero-card ' + (d.is_payout_today ? 'has-accent' : '') + '">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
      '<span class="eyebrow" style="margin:0;">' + esc(d.cycle_title) + '</span>' +
      '<span class="badge ' + (d.payout_confirmed ? 'badge-ok' : (d.is_payout_today ? 'badge-accent' : '')) + '">' +
      esc(d.payout_status_label) +
      '</span>' +
      '</div>' +
      '<div class="maya-hero-display" style="color:' + (d.is_payout_today ? 'var(--accent)' : 'var(--ink)') + ';margin-bottom:14px;">' +
      esc(fmtRub(d.salary)) +
      '</div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Период (Чт–Ср, МСК)</span><span class="mono">' + esc(fmtDateHuman(d.start)) + ' — ' + esc(fmtDateHuman(d.end)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Дата выплаты</span><span class="mono">' + esc(fmtDateHuman(d.payday)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Оплаченные услуги (после скидок)</span><span class="mono">' + esc(fmtRub(d.gross)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Личный процент</span><span class="mono">' + esc(d.percent) + '%</span></div>' +
      (d.payout_confirmed && d.payout_confirmed_at
        ? '<div class="data-row"><span style="color:var(--ink-dim);">Подтверждение перевода</span><span class="mono" style="color:var(--ok);">' + esc(String(d.payout_confirmed_at).slice(0, 16).replace('T', ' ')) + '</span></div>'
        : '') +
      '</div>';

    // В четверг начисления нового четверга показываем отдельно с датой следующей выплаты
    if (d.is_thursday && d.new_thursday && d.cycle !== 'current') {
      const nt = d.new_thursday;
      html +=
        '<div class="card-subtle">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">' +
        '<span class="eyebrow" style="margin:0;">Начисления нового четверга</span>' +
        '<span class="mono" style="font-size:11px;color:var(--ink-dim);">След. выплата ' + esc(fmtDateHuman(nt.payday)) + '</span>' +
        '</div>' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;">' +
        '<span style="font-size:13px;color:var(--ink-dim);">Выручка сегодня: <strong class="mono" style="color:var(--ink);">' + esc(fmtRub(nt.gross)) + '</strong> (' + esc(nt.percent) + '%)</span>' +
        '<span class="mono" style="font-size:18px;font-weight:500;">' + esc(fmtRub(nt.salary)) + '</span>' +
        '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-faint);margin-top:6px;">Новый период: ' + esc(fmtDateHuman(nt.start)) + ' — ' + esc(fmtDateHuman(nt.end)) + '</div>' +
        '</div>';
    }

    if (d.gross === 0) {
      html += '<div class="mono" style="font-size:11px;color:var(--ink-faint);text-align:center;margin-top:8px;">Подтверждено по YClients: за выбранный период проведённых оплат услуг нет.</div>';
    }
    return html;
  }

  function renderMasterNotificationsTab() {
    const mp = state.masterPush;
    return (
      '<div class="section-head-row" style="margin-top:0;"><h2 class="section-label">Web Push уведомления</h2></div>' +
      '<div class="card">' +
      '<p class="eyebrow">Мгновенные оповещения</p>' +
      '<div style="font-size:13px;color:var(--ink-dim);line-height:1.55;margin-bottom:14px;">' +
      'Получайте уведомления о <strong>новой записи</strong>, <strong>переносе</strong> и <strong>отмене</strong> ваших визитов. Нажатие на уведомление сразу открывает актуальное расписание. При выходе из аккаунта подписка устройства автоматически отвязывается.' +
      '</div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Разрешение браузера</span><span class="mono">' + esc(mp.permission) + '</span></div>' +
      '<div class="data-row" style="margin-bottom:14px;"><span style="color:var(--ink-dim);">Статус устройства</span><span class="badge ' + (mp.subscribed ? 'badge-ok' : '') + '">' + (mp.subscribed ? 'Подключено' : 'Не подключено') + '</span></div>' +
      (mp.subscribed
        ? '<button type="button" class="btn btn-outline btn-full" data-act="disable-push" ' + (mp.busy ? 'disabled' : '') + '>Отключить уведомления на устройстве</button>'
        : '<button type="button" class="btn btn-accent btn-full" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>Включить Web Push уведомления</button>') +
      '</div>' +
      (mp.info ? '<div class="banner">' + esc(mp.info) + '</div>' : '') +
      (mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '') +
      (mp.permission === 'denied'
        ? '<div class="banner">Разрешение на push отклонено в настройках браузера. Вкладка «Расписание» работает в штатном режиме без ограничений.</div>'
        : '')
    );
  }

  // ─── КАБИНЕТ РУКОВОДИТЕЛЯ: Обзор, Зарплаты, Смены ─────────────────────────

  function renderOwnerOverviewTab() {
    const ov = state.ownerOverview;
    let html =
      '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 13px;margin-bottom:12px;">' +
      '<div><div class="eyebrow" style="margin-bottom:2px;">Личный приём · Стас Мосин</div><div style="font-size:13px;">Ваши записи клиентов и досье на сегодня</div></div>' +
      '<button type="button" class="btn btn-accent btn-sm" data-act="go-tab" data-tab="schedule">Расписание →</button>' +
      '</div>' +
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (ov.period === 'day' ? 'active' : '') + '" data-act="owner-period" data-period="day">День</button>' +
      '<button type="button" class="seg-tab ' + (ov.period === 'week' ? 'active' : '') + '" data-act="owner-period" data-period="week">Неделя (Пн–Вс)</button>' +
      '<button type="button" class="seg-tab ' + (ov.period === 'month' ? 'active' : '') + '" data-act="owner-period" data-period="month">Месяц</button>' +
      '</div>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">' +
      '<span class="mono" style="font-size:11px;color:var(--ink-dim);">Опорная дата (МСК):</span>' +
      '<input type="date" id="owner-overview-date" class="input mono" style="width:auto;padding:5px 8px;font-size:11px;" value="' + esc(ov.date) + '">' +
      '</div>';

    if (ov.loading && !ov.data) {
      return html + '<div class="state-box"><p class="state-title">Собираем финансовый отчёт и загрузку из YClients…</p></div>';
    }
    if (ov.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка YClients CRM</p>' +
        '<p class="state-desc">' + esc(ov.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-owner-overview">Повторить</button>' +
        '</div>'
      );
    }

    const d = ov.data;
    if (!d) return html;
    const util = d.utilization || {};

    html +=
      '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:10px;">Период: ' +
      esc(fmtDateHuman(d.start)) + (d.start !== d.end ? ' — ' + esc(fmtDateHuman(d.end)) : '') +
      '</div>' +
      '<div class="kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-label">Общая выручка</div><div class="kpi-val accent">' + esc(fmtRub(d.total_revenue)) + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-label">Загрузка салона</div><div class="kpi-val">' + esc(util.utilization_label || 'Смен за период нет') + '</div></div>' +
      '</div>' +
      '<div class="card-subtle">' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Услуги (оплачено)</span><span class="mono">' + esc(fmtRub(d.service_revenue)) + '</span></div>' +
      (d.other_revenue && (d.other_revenue.goods || d.other_revenue.abonements || d.other_revenue.certificates)
        ? '<div class="data-row"><span style="color:var(--ink-dim);">Товары / Абонементы / Сертификаты</span><span class="mono">' +
          esc(fmtRub((d.other_revenue.goods || 0) + (d.other_revenue.abonements || 0) + (d.other_revenue.certificates || 0))) +
          '</span></div>'
        : '') +
      '<div class="data-row"><span style="color:var(--ink-dim);">Занято / доступно минут</span><span class="mono">' + esc(util.busy_minutes || 0) + ' / ' + esc(util.available_minutes || 0) + ' мин</span></div>' +
      '</div>';

    html += '<div class="section-head-row"><h3 class="section-label">Разбивка по мастерам</h3><span class="section-rule"></span></div>';
    const maxGross = Math.max(1, ...(d.masters || []).map((x) => Number(x.gross || 0)));
    for (const m of (d.masters || [])) {
      const mu = m.utilization || {};
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      const barPct = m.gross > 0 ? Math.max(6, Math.round((Number(m.gross) / maxGross) * 100)) : 0;
      html +=
        '<div class="card">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">' +
        '<div style="display:flex;align-items:center;gap:10px;min-width:0;">' +
        (mPhoto
          ? '<img src="' + esc(mPhoto) + '" alt="" loading="lazy" style="width:36px;height:36px;border-radius:50%;object-fit:cover;border:1px solid var(--line-strong);flex-shrink:0;" onerror="this.style.display=\'none\';">'
          : '') +
        '<div style="min-width:0;">' +
        '<div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(m.name) + (m.is_owner ? ' · Владелец' : '') + '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Загрузка: ' + esc(mu.utilization_label || 'Смен за период нет') + '</div>' +
        '</div></div>' +
        '<div style="text-align:right;flex-shrink:0;">' +
        '<div class="mono" style="font-size:14px;font-weight:500;">' + esc(fmtRub(m.gross)) + '</div>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-faint);">' + esc(mu.busy_minutes || 0) + '/' + esc(mu.available_minutes || 0) + ' мин</div>' +
        '</div></div>' +
        '<div class="metric-bar-track"><div class="metric-bar-fill ' + (m.is_owner ? 'accent' : '') + '" style="width:' + barPct + '%;"></div></div>' +
        '</div>';
    }

    // Отдельная строка для оплат услуг, которые нельзя уверенно связать с мастером
    html +=
      '<div class="card-subtle">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<span style="font-size:12px;color:var(--ink-dim);">Оплаты услуг без привязки к мастеру</span>' +
      '<span class="mono" style="font-size:13px;color:' + (d.unassigned_service_gross > 0 ? 'var(--accent)' : 'var(--ink-dim)') + ';">' +
      esc(fmtRub(d.unassigned_service_gross || 0)) +
      '</span>' +
      '</div></div>';

    return html;
  }

  function renderOwnerSalariesTab() {
    const os = state.ownerSalaries;
    let html =
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (os.period === 'pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="pay_cycle">Чт–Ср (к выплате)</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'open_pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="open_pay_cycle">Текущий Чт–Ср</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'prev_pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="prev_pay_cycle">Прошлый Чт–Ср</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'month' ? 'active' : '') + '" data-act="owner-sal-period" data-period="month">Месяц</button>' +
      '</div>';

    if (os.loading && !os.data) {
      return html + '<div class="state-box"><p class="state-title">Сверяем ведомость зарплат…</p></div>';
    }
    if (os.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка загрузки ведомости</p>' +
        '<p class="state-desc">' + esc(os.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-owner-salaries">Повторить</button>' +
        '</div>'
      );
    }

    const d = os.data;
    if (!d) return html;

    html +=
      '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:10px;">' +
      'Период: ' + esc(fmtDateHuman(d.start)) + ' — ' + esc(fmtDateHuman(d.end)) +
      (d.payday ? ' · Выплата: ' + esc(fmtDateHuman(d.payday)) : '') +
      '</div>' +
      '<div class="kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-label">Фонд выплат мастерам</div><div class="kpi-val accent">' + esc(fmtRub(d.hired_salary_total)) + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-label">Выручка мастеров</div><div class="kpi-val">' + esc(fmtRub(d.hired_gross_total)) + '</div></div>' +
      '</div>';

    html += '<div class="section-head-row"><h3 class="section-label">Наёмные мастера</h3></div>';
    for (const m of (d.hired_masters || [])) {
      const canConfirm = (os.period === 'pay_cycle' || os.period === 'prev_pay_cycle') && !m.payout_confirmed && m.salary > 0;
      html +=
        '<div class="card">' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:6px;">' +
        '<span style="font-weight:600;">' + esc(m.name) + '</span>' +
        '<span class="mono" style="font-size:16px;font-weight:500;color:var(--accent);">' + esc(fmtRub(m.salary)) + '</span>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги после скидок</span><span class="mono">' + esc(fmtRub(m.gross)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Ставка</span><span class="mono">' + esc(m.percent) + '%</span></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;">' +
        '<span class="badge ' + (m.payout_confirmed ? 'badge-ok' : '') + '">' + (m.payout_confirmed ? 'Выплата подтверждена' : 'Рассчитано') + '</span>' +
        (canConfirm
          ? '<button type="button" class="btn btn-surface btn-sm" data-act="confirm-payout" data-sid="' + esc(m.staff_id) + '" data-start="' + esc(d.start) + '" data-end="' + esc(d.end) + '" ' + (os.confirmBusySid === m.staff_id ? 'disabled' : '') + '>Подтвердить перевод</button>'
          : '') +
        '</div>' +
        '</div>';
    }

    // Личная выручка Стаса Мосина (100%) строго отдельно от зарплат наёмных мастеров
    if (d.owner_personal) {
      const op = d.owner_personal;
      html +=
        '<div class="section-head-row"><h3 class="section-label">Личная выручка владельца (отдельно от ФОТ)</h3></div>' +
        '<div class="card-subtle">' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
        '<span style="font-weight:600;">' + esc(op.name) + '</span>' +
        '<span class="mono" style="font-size:16px;font-weight:500;">' + esc(fmtRub(op.salary)) + '</span>' +
        '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);">100% личной выручки по оплаченным услугам (' + esc(fmtRub(op.gross)) + ')</div>' +
        '</div>';
    }

    if (d.unassigned_service_gross > 0) {
      html +=
        '<div class="banner">' +
        'Оплаты услуг без привязки к мастеру за период: <strong class="mono">' + esc(fmtRub(d.unassigned_service_gross)) + '</strong> (в личные начисления не включены).' +
        '</div>';
    }
    return html;
  }

  function renderOwnerShiftsTab() {
    const sh = state.ownerShifts;
    let html =
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:12px;">' +
      '<button type="button" class="back-btn" data-act="shifts-nav" data-delta="-7">← −7 дн</button>' +
      '<input type="date" id="owner-shifts-date" class="input mono" style="width:auto;padding:5px 8px;font-size:11px;" value="' + esc(sh.dateFrom) + '">' +
      '<button type="button" class="back-btn" data-act="shifts-nav" data-delta="7">+7 дн →</button>' +
      '</div>';

    if (sh.loading && !sh.data) {
      return html + '<div class="state-box"><p class="state-title">Читаем график мастеров из YClients…</p></div>';
    }
    if (sh.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка YClients</p>' +
        '<p class="state-desc">' + esc(sh.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-owner-shifts">Повторить</button>' +
        '</div>'
      );
    }

    const d = sh.data;
    if (!d) return html;

    for (const m of (d.masters || [])) {
      html +=
        '<div class="card">' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;">' +
        '<span style="font-weight:600;">' + esc(m.name) + '</span>' +
        '<span class="mono" style="font-size:10px;color:var(--ink-dim);">' + esc(m.rank) + '</span>' +
        '</div>' +
        '<div class="date-strip" style="margin-bottom:0;">';

      for (const day of (m.days || [])) {
        const p = fmtDateShort(day.date);
        const hrs = day.is_working && day.slots.length
          ? day.slots[0].from + '–' + day.slots[day.slots.length - 1].to
          : 'Вых';
        html +=
          '<button type="button" class="date-chip" style="min-width:78px;border-color:' + (day.is_working ? 'var(--line-strong)' : 'var(--line)') + ';" data-act="edit-shift" data-sid="' + esc(m.staff_id) + '" data-date="' + esc(day.date) + '">' +
          '<span class="date-chip-dow">' + esc(p.dow) + ' ' + esc(p.day) + '</span>' +
          '<span class="mono" style="font-size:11px;color:' + (day.is_working ? 'var(--ink)' : 'var(--ink-faint)') + ';margin-top:2px;">' + esc(hrs) + '</span>' +
          (day.bookings_count > 0
            ? '<span class="mono" style="font-size:9px;color:var(--accent);margin-top:2px;">' + esc(day.bookings_count) + ' зап.</span>'
            : '') +
          '</button>';
      }
      html += '</div></div>';
    }
    return html;
  }

  // ─── Модальные шторки: Отмена визита, Досье клиента, Редактор смены, Выход ─

  function renderModalLayer() {
    if (state.dossier.open) {
      const ds = state.dossier;
      let inner = '';
      if (ds.loading) {
        inner = '<div class="state-box"><p class="state-title">Загружаем досье гостя…</p></div>';
      } else if (ds.error) {
        inner =
          '<div class="state-box error"><p class="state-title">Доступ закрыт или ошибка связи</p><p class="state-desc">' +
          esc(ds.error) + '</p></div>';
      } else if (ds.data) {
        const c = ds.data.client || {};
        const rec = ds.data.record || {};
        const wishes = (ds.data.wishes && ds.data.wishes.wishes) || '';
        inner =
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:12px;">' +
          '<div>' +
          '<div class="eyebrow">Досье гостя · ' + esc(fmtDateHuman(rec.date)) + ' ' + esc(rec.time) + '</div>' +
          '<h3 style="margin:0;font-size:18px;font-weight:600;">' + esc(c.name) + '</h3>' +
          '</div>' +
          '<span class="badge ' + (c.status_code === 'regular' ? 'badge-accent' : '') + '">' + esc(c.status_label) + ' (' + esc(c.completed_visits) + ')</span>' +
          '</div>' +
          (c.previous_masters && c.previous_masters.length
            ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:12px;">Предыдущие мастера: ' + esc(c.previous_masters.join(', ')) + '</div>'
            : '') +
          '<div class="card-subtle">' +
          '<div class="field-label">Пожелания самого гостя</div>' +
          '<div style="font-size:13px;color:' + (wishes ? 'var(--ink)' : 'var(--ink-faint)') + ';">' +
          (wishes ? esc(wishes) : 'Гость пока не оставил пожеланий в карте.') +
          '</div></div>' +
          '<div class="card">' +
          '<label class="field-label" for="master-note-textarea">Личная заметка мастера (видна только вам)</label>' +
          '<textarea id="master-note-textarea" class="textarea" maxlength="2000" placeholder="Насадки, особенности роста волос, формула стрижки…">' +
          esc(ds.noteDraft) +
          '</textarea>' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;">' +
          '<span class="mono" style="font-size:10px;color:var(--ok);">' + esc(ds.noteSavedMsg || 'Доступна только вашему аккаунту') + '</span>' +
          '<button type="button" class="btn btn-accent btn-sm" data-act="save-master-note" ' + (ds.noteSaving ? 'disabled' : '') + '>' +
          (ds.noteSaving ? '…' : 'Сохранить заметку') +
          '</button>' +
          '</div></div>' +
          '<div class="field-label" style="margin-top:14px;">История визитов в салоне (' + esc((ds.data.history || []).length) + ')</div>';

        if (!ds.data.history || !ds.data.history.length) {
          inner += '<div class="card-subtle" style="font-size:12px;color:var(--ink-dim);">Завершённых визитов в истории ещё нет.</div>';
        } else {
          for (const h of ds.data.history) {
            inner +=
              '<div class="card-subtle" style="padding:10px 12px;margin-bottom:6px;">' +
              '<div style="display:flex;justify-content:space-between;font-size:11px;color:var(--ink-dim);" class="mono">' +
              '<span>' + esc(fmtDateHuman(h.date)) + '</span><span>' + esc(h.master_name) + '</span>' +
              '</div>' +
              '<div style="font-size:13px;margin-top:3px;">' + esc((h.services || []).join(', ')) + '</div>' +
              '</div>';
          }
        }
      }
      return (
        '<div class="modal-backdrop" data-act="close-dossier-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:flex-end;margin-bottom:8px;">' +
        '<button type="button" class="back-btn" data-act="close-dossier">[ Закрыть ✕ ]</button>' +
        '</div>' +
        inner +
        '</div></div>'
      );
    }

    if (state.ownerShifts.editor) {
      const ed = state.ownerShifts.editor;
      const curDesc = ed.currentSlots && ed.currentSlots.length
        ? ed.currentSlots.map((s) => s.from + '–' + s.to).join(', ')
        : 'Выходной';
      const propDesc = ed.preview && ed.preview.proposed_slots
        ? (ed.preview.proposed_slots.length
            ? ed.preview.proposed_slots.map((s) => s.from + '–' + s.to).join(', ')
            : 'Выходной')
        : '';

      return (
        '<div class="modal-backdrop" data-act="close-shift-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">' +
        '<div><div class="eyebrow">Изменение смены</div><div style="font-weight:600;font-size:16px;">' + esc(ed.master_name) + ' · ' + esc(fmtDateHuman(ed.date)) + '</div></div>' +
        '<button type="button" class="back-btn" data-act="close-shift">✕</button>' +
        '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:12px;">Текущий график в YClients: ' + esc(curDesc) + '</div>' +
        (ed.bookings && ed.bookings.length
          ? '<div class="banner">На этот день есть записи клиентов: <strong class="mono">' +
            esc(ed.bookings.map((b) => b.time + '–' + b.end_time + ' (' + b.client_name + ')').join(', ')) +
            '</strong></div>'
          : '') +
        '<div class="seg-tabs">' +
        '<button type="button" class="seg-tab ' + (!ed.dayOff ? 'active' : '') + '" data-act="shift-mode" data-off="0">Рабочая смена</button>' +
        '<button type="button" class="seg-tab ' + (ed.dayOff ? 'active' : '') + '" data-act="shift-mode" data-off="1">Назначить выходной</button>' +
        '</div>' +
        (!ed.dayOff
          ? '<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;">' +
            '<div><label class="field-label" for="shift-start-inp">Начало смены</label><input id="shift-start-inp" type="time" class="input mono" value="' + esc(ed.workStart) + '"></div>' +
            '<div><label class="field-label" for="shift-end-inp">Конец смены</label><input id="shift-end-inp" type="time" class="input mono" value="' + esc(ed.workEnd) + '"></div>' +
            '</div>'
          : '') +
        (ed.error ? '<div class="banner banner-error">' + esc(ed.error) + '</div>' : '') +
        (ed.preview
          ? '<div class="banner banner-accent">' +
            '<div style="font-weight:600;margin-bottom:4px;">Проверка пройдена: конфликтов с записями нет</div>' +
            '<div class="mono" style="font-size:11px;">Было: ' + esc(curDesc) + ' → Станет: ' + esc(propDesc) + '</div>' +
            '</div>'
          : '') +
        '<div style="display:flex;gap:8px;margin-top:10px;">' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="preview-shift" ' + (ed.busy ? 'disabled' : '') + '>Проверить изменения</button>' +
        (ed.preview
          ? '<button type="button" class="btn btn-accent" style="flex:1;" data-act="apply-shift" ' + (ed.busy ? 'disabled' : '') + '>Сохранить в YClients</button>'
          : '') +
        '</div>' +
        '</div></div>'
      );
    }

    if (!state.modal) return '';

    if (state.modal.type === 'contacts') {
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">' +
        '<div><p class="eyebrow" style="margin:0 0 2px;">Мужская Эстетика</p><h3 class="section-title" style="margin:0;font-size:18px;">Контакты салона</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<a class="contact-row" href="tel:+79624476747">' +
        '<span class="contact-icon-circle">' + navIconSVG('phone') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:500;">+7 962 447-67-47</div><div style="font-size:11.5px;color:var(--ink-dim);">Ежедневно 10:00–21:00</div></div>' +
        '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://yandex.com/maps/org/cuts_shaves/20695024342/" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle">' + navIconSVG('pin') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:500;">Ставрополь, ул. Лермонтова, 343</div><div style="font-size:11.5px;color:var(--ink-dim);">Открыть на Яндекс Картах</div></div>' +
        '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://malesthetic.pro/" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle">' + navIconSVG('globe') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:500;">malesthetic.pro</div><div style="font-size:11.5px;color:var(--ink-dim);">Официальный сайт салона</div></div>' +
        '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        (state.me && state.me.role === 'guest'
          ? '<button type="button" class="contact-row" data-act="contacts-open-chat">' +
            '<span class="contact-icon-circle">' + navIconSVG('chat') + '</span>' +
            '<div style="flex:1;min-width:0;"><div style="font-weight:500;">Написать администратору</div><div style="font-size:11.5px;color:var(--ink-dim);">Личный чат в приложении</div></div>' +
            '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
            '</button>'
          : '') +
        '</div></div>'
      );
    }

    if (state.modal.type === 'cancel_visit') {
      const v = state.modal.data.visit;
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<p class="eyebrow">Подтверждение отмены</p>' +
        '<h3 class="section-title" style="margin-bottom:10px;">Отменить запись?</h3>' +
        '<div class="card-subtle">' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Дата и время</span><span class="mono">' + esc(fmtDateHuman(v.date)) + ' · ' + esc(v.time) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Мастер</span><span>' + esc(v.master_name) + '</span></div>' +
        '</div>' +
        (state.modal.data.error ? '<div class="banner banner-error">' + esc(state.modal.data.error) + '</div>' : '') +
        '<div style="display:flex;gap:8px;margin-top:12px;">' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="close-modal" ' + (state.modal.data.busy ? 'disabled' : '') + '>Оставить</button>' +
        '<button type="button" class="btn btn-danger" style="flex:1;" data-act="confirm-cancel-visit" ' + (state.modal.data.busy ? 'disabled' : '') + '>' +
        (state.modal.data.busy ? 'Отмена…' : 'Отменить визит') +
        '</button>' +
        '</div></div></div>'
      );
    }

    if (state.modal.type === 'logout') {
      const me = state.me || {};
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<p class="eyebrow">Профиль · ' + esc(ROLE_TITLES[me.role] || 'Аккаунт') + '</p>' +
        '<h3 class="section-title" style="margin-bottom:6px;">' + esc(me.display_name || 'Мужская Эстетика') + '</h3>' +
        (me.phone_masked ? '<div class="mono" style="font-size:12px;color:var(--ink-dim);margin-bottom:12px;">' + esc(me.phone_masked) + '</div>' : '') +
        '<p class="state-desc" style="text-align:left;margin-bottom:16px;">При выходе сессия на этом устройстве будет закрыта, а push-уведомления отвязаны от вашего профиля.</p>' +
        '<div style="display:flex;gap:8px;">' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="close-modal">Закрыть</button>' +
        '<button type="button" class="btn btn-danger" style="flex:1;" data-act="confirm-logout">Выйти</button>' +
        '</div></div></div>'
      );
    }

    return '';
  }

  function renderUserTopbarAvatar(me) {
    const sid = Number(me && me.staff_id);
    const photo = sid && MASTER_PHOTOS_BY_ID[sid] ? MASTER_PHOTOS_BY_ID[sid] : '';
    const initial = String((me && me.display_name) || 'М').trim().charAt(0).toUpperCase() || 'М';
    if (photo) {
      return (
        '<button type="button" class="user-avatar-btn" data-act="ask-logout" title="Профиль и выход" aria-label="Профиль и выход">' +
        '<img src="' + esc(photo) + '" alt="' + esc(me.display_name || '') + '" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'inline\';">' +
        '<span style="display:none;">' + esc(initial) + '</span>' +
        '</button>'
      );
    }
    return (
      '<button type="button" class="user-avatar-btn" data-act="ask-logout" title="Профиль и выход" aria-label="Профиль и выход">' +
      esc(initial) +
      '</button>'
    );
  }

  function renderAuthedApp() {
    const me = state.me;
    const role = me.role;
    const tabs = ROLE_TABS[role] || ROLE_TABS.guest;
    const isChat = role === 'guest' && state.activeTab === 'chat';

    let mainInner = '';
    if (role === 'guest') {
      if (state.activeTab === 'book') mainInner = renderGuestBookTab();
      else if (state.activeTab === 'card') mainInner = renderGuestCardTab();
      else mainInner = renderGuestChatTab();
    } else if (role === 'master') {
      if (state.activeTab === 'schedule') mainInner = renderMasterScheduleTab();
      else if (state.activeTab === 'salary') mainInner = renderMasterSalaryTab();
      else mainInner = renderMasterNotificationsTab();
    } else if (role === 'owner') {
      if (state.activeTab === 'overview') mainInner = renderOwnerOverviewTab();
      else if (state.activeTab === 'schedule') mainInner = renderMasterScheduleTab();
      else if (state.activeTab === 'salaries') mainInner = renderOwnerSalariesTab();
      else mainInner = renderOwnerShiftsTab();
    }

    let navHTML =
      '<div class="bottom-dock-wrap">' +
      '<nav class="bottom-nav" style="--nav-cols:' + tabs.length + ';" aria-label="Основная навигация">';
    for (const t of tabs) {
      const act = t.id === state.activeTab ? 'active' : '';
      navHTML +=
        '<button type="button" class="nav-tab ' + act + '" data-act="go-tab" data-tab="' + esc(t.id) + '">' +
        navIconSVG(t.icon) +
        '<span class="nav-tab-label">' + esc(t.label) + '</span>' +
        '</button>';
    }
    navHTML += '</nav></div>';

    const topSubtitle =
      role === 'guest'
        ? ('Ставрополь · ' + (me.display_name || 'Гость'))
        : (me.display_name || 'Личный кабинет');

    return (
      '<div class="app-shell ' + (state.keyboardOpen ? 'kbd-open' : '') + '">' +
      '<header class="topbar">' +
      '<div class="brand-lockup">' +
      monogramSVG('#F4F0EB', 28) +
      '<div class="brand-titles">' +
      '<div class="brand-name">Мужская Эстетика</div>' +
      '<div class="brand-sub">' + esc(topSubtitle) + '</div>' +
      '</div></div>' +
      '<div class="topbar-right">' +
      '<span class="role-chip">' + esc(ROLE_TITLES[role] || 'Гость') + '</span>' +
      renderUserTopbarAvatar(me) +
      '</div>' +
      '</header>' +
      (isChat ? mainInner : '<main class="screen-scroll">' + mainInner + '</main>') +
      navHTML +
      renderModalLayer() +
      '</div>'
    );
  }

  function render() {
    window.__clubBusy = Boolean(
      state.booking.submitting ||
      state.card.purchaseBusy ||
      state.chat.sending ||
      state.dossier.noteSaving ||
      (state.ownerShifts.editor && state.ownerShifts.editor.busy)
    );
    const root = document.getElementById('app');
    if (!root) return;

    // Сохраняем фокус и курсор текстовых полей при фоновом перерендере
    const activeEl = document.activeElement;
    const activeId = activeEl && activeEl.id ? activeEl.id : '';
    let selStart = null;
    let selEnd = null;
    if (activeId && (activeEl.tagName === 'TEXTAREA' || activeEl.tagName === 'INPUT')) {
      try {
        selStart = activeEl.selectionStart;
        selEnd = activeEl.selectionEnd;
      } catch (_e) {}
    }

    let html = '';
    if (!state.standalone) {
      html = renderInstallGate();
    } else if (state.authStatus !== 'authed' || !state.me) {
      html = renderAuthScreen();
    } else {
      html = renderAuthedApp();
    }

    if (state.toast) {
      html +=
        '<div class="toast ' + (state.toast.error ? 'error' : '') + '" role="status">' +
        esc(state.toast.text) +
        '</div>';
    }

    root.innerHTML = html;

    if (activeId) {
      const restored = document.getElementById(activeId);
      if (restored) {
        restored.focus({ preventScroll: true });
        if (selStart !== null && selEnd !== null) {
          try {
            restored.setSelectionRange(selStart, selEnd);
          } catch (_e) {}
        }
      }
    }
  }

  // ─── Делегирование событий интерфейса ─────────────────────────────────────

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');

    if (act === 'android-install') {
      const promptEvent = window.__clubDeferredPrompt;
      if (promptEvent) {
        promptEvent.prompt();
        try {
          await promptEvent.userChoice;
        } catch (_e) {}
        window.__clubDeferredPrompt = null;
        render();
      }
      return;
    }

    if (act === 'start-login') {
      startTelegramLogin();
    } else if (act === 'poll-now') {
      pollTelegramLoginOnce();
    } else if (act === 'cancel-login') {
      stopLoginPolling();
      safeStorageSet(STORAGE_KEYS.loginPending, '');
      state.authStatus = 'login';
      render();
    } else if (act === 'retry-session') {
      bootstrapSession();
    } else if (act === 'ask-logout') {
      state.modal = { type: 'logout', data: {} };
      render();
    } else if (act === 'confirm-logout') {
      performLogout();
    } else if (act === 'close-modal' || (act === 'close-modal-bg' && e.target === btn)) {
      state.modal = null;
      render();
    } else if (act === 'go-tab') {
      switchTab(btn.getAttribute('data-tab'));
    } else if (act === 'open-contacts') {
      state.modal = { type: 'contacts', data: {} };
      render();
    } else if (act === 'contacts-open-chat') {
      state.modal = null;
      switchTab('chat');
    } else if (act === 'jump-card-section') {
      const targetId = btn.getAttribute('data-target') || '';
      switchTab('card');
      if (targetId) {
        setTimeout(() => {
          const el = document.getElementById(targetId);
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 120);
      }
    } else if (act === 'filter-svc-cat') {
      const catKey = btn.getAttribute('data-cat') || 'all';
      state.booking.serviceCategory = catKey;
      render();
      if (state.booking.step === 1 && catKey !== 'all') {
        const el = document.getElementById('club-book-wizard');
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    } else if (act === 'focus-book') {
      e.preventDefault();
      const el = document.getElementById('club-book-wizard');
      if (el) el.scrollIntoView({ behavior: 'smooth' });
    } else if (act === 'reload-masters') {
      loadBookingMasters();
    } else if (act === 'pick-master') {
      selectMasterForBooking(btn.getAttribute('data-mid'));
    } else if (act === 'reload-services') {
      if (state.booking.selectedMaster) loadServicesForMaster(state.booking.selectedMaster.id);
    } else if (act === 'toggle-multi') {
      state.booking.multiMode = !state.booking.multiMode;
      render();
    } else if (act === 'pick-service') {
      tapServiceInWizard(btn.getAttribute('data-sid'));
    } else if (act === 'proceed-multi') {
      proceedToSlotsStep();
    } else if (act === 'book-back') {
      // Переход назад сохраняет выбранного мастера, услуги и дату!
      const toStep = Number(btn.getAttribute('data-to') || 1);
      state.booking.step = toStep;
      state.booking.slotsError = '';
      render();
    } else if (act === 'book-step') {
      const s = Number(btn.getAttribute('data-step') || 1);
      if (s === 1) {
        state.booking.step = 1;
        render();
      } else if (s === 2 && state.booking.selectedMaster) {
        state.booking.step = 2;
        render();
      } else if (s === 3 && state.booking.selectedServiceIds.length) {
        proceedToSlotsStep();
      }
    } else if (act === 'pick-date') {
      selectBookingDate(btn.getAttribute('data-date'));
    } else if (act === 'commit-slot') {
      tapSlotToCommit(btn.getAttribute('data-time'));
    } else if (act === 'new-booking') {
      state.booking.confirmedVisit = null;
      state.booking.step = 1;
      render();
    } else if (act === 'cancel-reschedule') {
      state.booking.rescheduleRecord = null;
      state.booking.step = 1;
      state.booking.slotsError = '';
      render();
    } else if (act === 'start-move') {
      const rid = Number(btn.getAttribute('data-rid'));
      const upcoming = (state.card.data && state.card.data.upcoming) || [];
      const found = upcoming.find((x) => Number(x.record_id) === rid);
      if (found) startRescheduleVisit(found);
    } else if (act === 'ask-cancel') {
      const rid = Number(btn.getAttribute('data-rid'));
      const upcoming = (state.card.data && state.card.data.upcoming) || [];
      const found = upcoming.find((x) => Number(x.record_id) === rid);
      if (found) openCancelConfirmModal(found);
    } else if (act === 'confirm-cancel-visit') {
      confirmCancelVisit();
    } else if (act === 'repeat-visit') {
      const rid = Number(btn.getAttribute('data-rid'));
      const hist = (state.card.data && state.card.data.history) || [];
      const found = hist.find((x) => Number(x.record_id) === rid);
      if (found) startRepeatVisit(found);
    } else if (act === 'reload-card') {
      loadGuestCard(false);
    } else if (act === 'save-wishes') {
      saveGuestWishes();
    } else if (act === 'purchase-tab') {
      state.card.purchaseTab = btn.getAttribute('data-ptab') || 'cert';
      render();
    } else if (act === 'buy-cert') {
      purchaseCertificate(btn.getAttribute('data-amount'));
    } else if (act === 'buy-sub') {
      purchaseSubscription(
        btn.getAttribute('data-plan'),
        btn.getAttribute('data-tier'),
        btn.getAttribute('data-price')
      );
    } else if (act === 'recheck-order') {
      if (state.card.orderCheck) {
        checkReturnedOrder(state.card.orderCheck.orderType, state.card.orderCheck.orderId);
      }
    } else if (act === 'reload-chat') {
      loadChatMessages(false);
    } else if (act === 'master-date') {
      loadMasterSchedule(btn.getAttribute('data-date'));
    } else if (act === 'owner-sched-staff') {
      loadMasterSchedule(null, Number(btn.getAttribute('data-sid')));
    } else if (act === 'reload-master-schedule') {
      loadMasterSchedule();
    } else if (act === 'open-dossier') {
      openClientDossier(Number(btn.getAttribute('data-rid')));
    } else if (act === 'close-dossier' || (act === 'close-dossier-bg' && e.target === btn)) {
      state.dossier.open = false;
      render();
    } else if (act === 'save-master-note') {
      saveMasterPersonalNote();
    } else if (act === 'salary-cycle') {
      loadMasterSalary(btn.getAttribute('data-cycle'));
    } else if (act === 'reload-my-salary') {
      loadMasterSalary();
    } else if (act === 'enable-push') {
      enableMasterPushByClick();
    } else if (act === 'disable-push') {
      disableMasterPush();
    } else if (act === 'owner-period') {
      loadOwnerOverview(btn.getAttribute('data-period'));
    } else if (act === 'reload-owner-overview') {
      loadOwnerOverview();
    } else if (act === 'owner-sal-period') {
      loadOwnerSalaries(btn.getAttribute('data-period'));
    } else if (act === 'reload-owner-salaries') {
      loadOwnerSalaries();
    } else if (act === 'confirm-payout') {
      confirmOwnerPayout(
        Number(btn.getAttribute('data-sid')),
        btn.getAttribute('data-start'),
        btn.getAttribute('data-end')
      );
    } else if (act === 'shifts-nav') {
      const delta = Number(btn.getAttribute('data-delta') || 0);
      loadOwnerShifts(addDaysISO(state.ownerShifts.dateFrom, delta));
    } else if (act === 'reload-owner-shifts') {
      loadOwnerShifts();
    } else if (act === 'edit-shift') {
      const sid = Number(btn.getAttribute('data-sid'));
      const dt = btn.getAttribute('data-date');
      const masters = (state.ownerShifts.data && state.ownerShifts.data.masters) || [];
      const m = masters.find((x) => Number(x.staff_id) === sid);
      const day = m && (m.days || []).find((x) => x.date === dt);
      if (m && day) openShiftEditor(sid, m.name, day);
    } else if (act === 'close-shift' || (act === 'close-shift-bg' && e.target === btn)) {
      state.ownerShifts.editor = null;
      render();
    } else if (act === 'shift-mode') {
      if (state.ownerShifts.editor) {
        state.ownerShifts.editor.dayOff = btn.getAttribute('data-off') === '1';
        state.ownerShifts.editor.preview = null;
        state.ownerShifts.editor.error = '';
        render();
      }
    } else if (act === 'preview-shift') {
      previewShiftChange();
    } else if (act === 'apply-shift') {
      applyShiftChange();
    }
  });

  document.addEventListener('input', (e) => {
    const t = e.target;
    if (!t) return;
    if (t.id === 'club-wishes-input') {
      state.card.wishesDraft = t.value;
    } else if (t.id === 'club-chat-input') {
      state.chat.draft = t.value;
      safeStorageSet(STORAGE_KEYS.chatDraft, t.value);
      // Если пользователь изменил текст после ошибки — создаём новый ключ идемпотентности
      if (state.chat.sendError) {
        state.chat.sendError = '';
        state.chat.pendingMsgId = '';
        safeStorageSet(STORAGE_KEYS.chatDraftMsgId, '');
      }
    } else if (t.id === 'master-note-textarea') {
      state.dossier.noteDraft = t.value;
    } else if (t.id === 'shift-start-inp' && state.ownerShifts.editor) {
      state.ownerShifts.editor.workStart = t.value;
      state.ownerShifts.editor.preview = null;
    } else if (t.id === 'shift-end-inp' && state.ownerShifts.editor) {
      state.ownerShifts.editor.workEnd = t.value;
      state.ownerShifts.editor.preview = null;
    }
  });

  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!t) return;
    if (t.id === 'master-date-picker' && t.value) {
      loadMasterSchedule(t.value);
    } else if (t.id === 'owner-overview-date' && t.value) {
      loadOwnerOverview(null, t.value);
    } else if (t.id === 'owner-shifts-date' && t.value) {
      loadOwnerShifts(t.value);
    }
  });

  document.addEventListener('submit', (e) => {
    if (e.target && e.target.id === 'club-chat-form') {
      e.preventDefault();
      sendChatMessage();
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.target && e.target.id === 'club-chat-input' && e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendChatMessage();
    }
  });

  // ─── Адаптация высоты под экранную клавиатуру телефона (visualViewport) ───

  let baseFullHeight = window.innerHeight || document.documentElement.clientHeight || 0;

  function isTextEntryFocused() {
    const el = document.activeElement;
    if (!el) return false;
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const tp = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(tp);
    }
    return Boolean(el.isContentEditable);
  }

  function syncViewportMetrics() {
    const root = document.getElementById('app');
    const vv = window.visualViewport;
    const winH = window.innerHeight || document.documentElement.clientHeight || 0;
    baseFullHeight = Math.max(baseFullHeight, winH, vv ? Math.round(vv.height) : 0);

    if (!vv) {
      if (root) root.classList.remove('kbd-active');
      return;
    }

    const vvH = Math.round(vv.height);
    const vvTop = Math.max(0, Math.round(vv.offsetTop || 0));
    // Включаем фиксированную подстройку высоты ТОЛЬКО при реально открытой клавиатуре в поле ввода,
    // чтобы на iOS Home Screen (iPhone Pro Max viewport-fit=cover) оболочка inset:0 всегда шла от края до края без обрезки!
    const kbdNow = isTextEntryFocused() && (baseFullHeight - vvH > 120);

    if (kbdNow) {
      document.documentElement.style.setProperty('--club-vvh', vvH + 'px');
      document.documentElement.style.setProperty('--club-vvt', vvTop + 'px');
    } else {
      document.documentElement.style.removeProperty('--club-vvh');
      document.documentElement.style.removeProperty('--club-vvt');
    }
    if (root) root.classList.toggle('kbd-active', kbdNow);

    if (kbdNow !== state.keyboardOpen) {
      state.keyboardOpen = kbdNow;
      const shell = document.querySelector('.app-shell');
      if (shell) shell.classList.toggle('kbd-open', kbdNow);
      if (kbdNow && state.activeTab === 'chat') scrollChatToBottom();
    }
    if (kbdNow) window.scrollTo(0, 0);
  }

  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncViewportMetrics);
    window.visualViewport.addEventListener('scroll', syncViewportMetrics);
  }
  window.addEventListener('resize', () => {
    if (!isTextEntryFocused()) {
      baseFullHeight = Math.max(baseFullHeight, window.innerHeight || 0);
    }
    syncViewportMetrics();
  });
  window.addEventListener('orientationchange', () => {
    setTimeout(() => {
      baseFullHeight = window.innerHeight || 0;
      syncViewportMetrics();
    }, 180);
  });
  document.addEventListener('focusin', (e) => {
    if (e.target && (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT')) {
      let ticks = 0;
      const timer = setInterval(() => {
        syncViewportMetrics();
        ticks++;
        if (ticks > 16) clearInterval(timer);
      }, 75);
    }
  });
  document.addEventListener('focusout', () => {
    setTimeout(syncViewportMetrics, 120);
  });

  // ─── Возврат из Telegram / ЮKassa и Service Worker ────────────────────────

  function onAppResume() {
    const nowStandalone = isStandaloneMode();
    if (nowStandalone !== state.standalone) {
      state.standalone = nowStandalone;
      bootstrapSession();
      return;
    }
    if (!state.standalone) return;
    if (state.authStatus === 'polling') {
      pollTelegramLoginOnce();
    } else if (state.authStatus === 'authed' && state.me) {
      if (state.me.role === 'guest' && !state.me.phone_linked) {
        api('me', {})
          .then((me) => {
            const becameLinked = !state.me.phone_linked && me.phone_linked;
            state.me = me;
            if (becameLinked) {
              showToast('Номер телефона подтверждён — карта гостя синхронизирована.');
              loadGuestCard(false);
            } else {
              render();
            }
          })
          .catch(() => null);
      }
      if (state.me.role === 'guest' && state.activeTab === 'chat') {
        loadChatMessages(true);
      }
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) onAppResume();
  });
  window.addEventListener('focus', onAppResume);
  window.addEventListener('pageshow', onAppResume);
  window.addEventListener('club:installprompt', () => {
    if (!state.standalone) render();
  });
  window.addEventListener('appinstalled', () => {
    window.__clubDeferredPrompt = null;
    render();
  });

  if (window.matchMedia) {
    try {
      window.matchMedia('(display-mode: standalone)').addEventListener('change', (e) => {
        state.standalone = Boolean(e.matches) || window.navigator.standalone === true;
        bootstrapSession();
      });
    } catch (_e) {}
  }

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/app/service-worker.js', { scope: '/app/' }).catch(() => null);
    navigator.serviceWorker.addEventListener('message', (event) => {
      const msg = event.data || {};
      if (msg.type === 'CLUB_PUSH_OPEN_SCHEDULE' && state.me && (state.me.role === 'master' || state.me.role === 'owner')) {
        state.activeTab = 'schedule';
        if (state.me.role === 'owner' && state.me.staff_id) {
          state.masterSchedule.staffId = Number(state.me.staff_id);
        }
        loadMasterSchedule(msg.date || todayMoscowISO());
      }
    });
  }

  syncViewportMetrics();
  bootstrapSession();
})();
