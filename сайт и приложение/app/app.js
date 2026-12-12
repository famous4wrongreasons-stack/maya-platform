/* app.js — Единое мобильное PWA-приложение «Мужская Эстетика» (/app/)
 *
 * Архитектура:
 * - Единое приложение для всех ролей в эталонном светлом дизайне MAYA
 *   в палитре и шрифтах сайта https://malesthetic.pro/ (#D6D6D4, #242424, #181818, #DFFF00,
 *   Montserrat + IBM Plex Mono), растянутое на 100% физического экрана от края до края
 *   без нижней чёрной полосы на всех моделях iPhone (включая iPhone 17 Pro Max) и Android.
 * - Гость: Запись, Моя карта, Чат.
 * - Мастер: те же единые разделы + личный График (в привычной сетке YClients + досье + Push) и Зарплата.
 * - Руководитель: полный доступ ко всему — единые разделы + многоколоночная сетка YClients по всем мастерам
 *   и личному приёму, Обзор (выручка и загрузка), Зарплаты (Чт–Ср + личная выручка отдельно от ФОТ) и Смены.
 */
(function () {
  'use strict';

  const APP_URL = 'https://malesthetic.pro/app/';
  const MAIN_SITE_URL = 'https://malesthetic.pro/';
  const BOT_USERNAME = 'malesthetic_bot';
  const STORAGE_KEYS = {
    token: 'me_club_session_token_v1',
    loginPending: 'me_club_login_pending_v1',
    chatDraft: 'me_club_chat_draft_v1',
    chatDraftMsgId: 'me_club_chat_msg_id_v1',
    pendingOrder: 'me_club_pending_order_v1',
    standaloneInstalled: 'me_club_standalone_installed_v1',
  };

  const API_URL = window.__CLUB_API_URL || '/app/api-proxy.php';

  // Единое нижнее меню Главной для ВСЕХ ролей — в точности как в исходном приложении (Запись · Чат · Записи · Профиль)
  const MAIN_BOTTOM_TABS = [
    { id: 'book', label: 'Запись', icon: 'calendar' },
    { id: 'chat', label: 'Чат', icon: 'chat' },
    { id: 'records', label: 'Записи', icon: 'records' },
    { id: 'card', label: 'Профиль', icon: 'user' },
  ];

  const WORKSPACE_VIEWS = ['schedule', 'salary', 'overview', 'salaries', 'shifts', 'notifications'];

  const ROLE_ALLOWED_VIEWS = {
    guest: ['book', 'chat', 'records', 'card'],
    admin: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'shifts'],
    master: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'notifications'],
    owner: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'overview', 'salaries', 'shifts', 'notifications'],
  };

  const ROLE_TITLES = {
    guest: 'Гость',
    admin: 'Администратор',
    master: 'Мастер',
    owner: 'Руководитель',
  };

  const STAFF_CATALOG = [
    { id: 1461615, name: 'Стас Мосин', short: 'Стас', rank: 'Мужской мастер', initials: 'СМ' },
    { id: 1460233, name: 'Илья Третьяков', short: 'Илья', rank: 'Мужской мастер', initials: 'ИТ' },
    { id: 1461618, name: 'Алексей Дарма', short: 'Алексей', rank: 'Мужской мастер', initials: 'АД' },
    { id: 1461621, name: 'Максим Чурсинов', short: 'Максим', rank: 'Мужской мастер', initials: 'МЧ' },
    { id: 3278920, name: 'Александр Киянский', short: 'Александр', rank: 'Мужской мастер', initials: 'АК' },
  ];

  function normalizeMasterRank(raw) {
    const s = String(raw || '').trim();
    if (!s) return 'Мужской мастер';
    if (/топ[- ]?(барбер|мастер)|старш(ий|его)[- ]?(барбер|мастер)|^барбер$/i.test(s)) {
      return 'Мужской мастер';
    }
    return s
      .replace(/топ[- ]?(барбер|мастер)/gi, 'Мужской мастер')
      .replace(/старш(ий|его)[- ]?(барбер|мастер)/gi, 'Мужской мастер');
  }

  // Нативная тактильная отдача (iOS Taptic Engine + нативный Android APK мост + Web Vibration fallback)
  function triggerHaptic(style) {
    const kind = style || 'light';
    try {
      if (
        window.webkit &&
        window.webkit.messageHandlers &&
        window.webkit.messageHandlers.haptic &&
        typeof window.webkit.messageHandlers.haptic.postMessage === 'function'
      ) {
        window.webkit.messageHandlers.haptic.postMessage(kind);
        return;
      }
      if (
        window.MalestheticAndroid &&
        typeof window.MalestheticAndroid.haptic === 'function'
      ) {
        window.MalestheticAndroid.haptic(kind);
        return;
      }
    } catch (_e) {}
    try {
      if (navigator.vibrate) {
        if (kind === 'error') navigator.vibrate([16, 40, 16]);
        else if (kind === 'success') navigator.vibrate([10, 30, 14]);
        else if (kind === 'heavy' || kind === 'medium') navigator.vibrate(12);
        else navigator.vibrate(6);
      }
    } catch (_e2) {}
  }
  window.meHaptic = triggerHaptic;

  const MASTER_PHOTOS_BY_ID = {
    1461615: '/app/stas-photo.jpg',
    1461618: '/app/alexey-photo.jpg',
    1460233: '/app/ilya-photo.jpg',
    1461621: '/app/max-photo.jpg',
    3278920: '/app/alexander-photo.jpg',
  };

  const DONUT_PALETTE = ['#181818', '#DFFF00', '#6E6E6A', '#9E9E99', '#BDBDB8'];

  const HOME_SERVICE_CHIPS = [
    { key: 'haircut', label: 'Стрижка' },
    { key: 'beard', label: 'Борода' },
    { key: 'care', label: 'Уход' },
    { key: 'camo', label: 'Камуфляж' },
  ];

  // Реальные студийные работы из каталога malesthetic.pro/designs (30 форм)
  const AUTH_LOOKBOOK_CUTS = [
    { id: 'f2', num: '05', style: 'Фейд', shape: 'Текстурный кроп', transition: 'низкий фейд', src: '/app/cuts/f2.webp?v=17', pos: '50% 18%' },
    { id: 'c1', num: '01', style: 'Классика', shape: 'Помпадур', transition: 'средний фейд', src: '/app/cuts/c1.webp?v=17', pos: '50% 20%' },
    { id: 'f5', num: '14', style: 'Фейд', shape: 'Текстурный кроп', transition: 'скин-фейд', src: '/app/cuts/f5.webp?v=17', pos: '48% 18%' },
    { id: 't3', num: '09', style: 'Текстура', shape: 'Вулф-кат', transition: 'рваные слои', src: '/app/cuts/t3.webp?v=17', pos: '50% 20%' },
    { id: 't7', num: '21', style: 'Текстура', shape: 'Текстурный вулф', transition: 'живая фактура', src: '/app/cuts/t7.webp?v=17', pos: '50% 18%' },
    { id: 'c7', num: '19', style: 'Классика', shape: 'Андеркат', transition: 'высокий фейд', src: '/app/cuts/c7.webp?v=17', pos: '50% 18%' },
    { id: 'c8', num: '22', style: 'Классика', shape: 'Сайд-парт', transition: 'средний фейд', src: '/app/cuts/c8.webp?v=17', pos: '50% 18%' },
    { id: 't2', num: '06', style: 'Текстура', shape: 'Английский кроп', transition: 'высокий фейд', src: '/app/cuts/t2.webp?v=17', pos: '50% 16%' },
    { id: 'f9', num: '26', style: 'Фейд', shape: 'Креативный кроп', transition: 'средний фейд', src: '/app/cuts/f9.webp?v=17', pos: '50% 18%' },
  ];

  const AUTH_LOOKBOOK_FILTERS = [
    { key: 'all', label: 'Все' },
    { key: 'Фейд', label: 'Фейд' },
    { key: 'Классика', label: 'Классика' },
    { key: 'Текстура', label: 'Текстура' },
  ];

  const SERVICE_CATEGORIES = [
    { key: 'all', label: 'Все' },
    { key: 'haircut', label: 'Стрижка' },
    { key: 'beard', label: 'Борода' },
    { key: 'care', label: 'Уход' },
    { key: 'camo', label: 'Камуфляж' },
  ];

  const RU_MONTHS_SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const RU_MONTHS_GEN = [
    'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
    'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря',
  ];
  const RU_MONTHS_FULL = [
    'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
  ];
  const RU_DOW_SHORT = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
  const RU_DOW_FULL = ['воскресенье', 'понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота'];
  const RU_CAL_HEAD = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

  function matchesServiceCategory(title, catKey) {
    if (!catKey || catKey === 'all') return true;
    const t = String(title || '').toLowerCase();
    if (catKey === 'haircut') return /стриж|окантов|машинк|детск|комплекс|отец/.test(t);
    if (catKey === 'beard') return /бород|брить|усы|опасн|королев/.test(t);
    if (catKey === 'care') return /уход|чистк|воск|маск|спа|пилинг|патч|лиц|голов/.test(t);
    if (catKey === 'camo') return /камуфляж|тонир|окраш|седин/.test(t);
    return true;
  }

  function shortServiceLabel(s) {
    return String(s || '')
      .replace('Мужская стрижка', 'Мужская')
      .replace('Детская стрижка', 'Детская')
      .replace('Моделирование бороды', 'Борода')
      .replace('Восковая коррекция', 'Воск');
  }

  // Фирменная монограмма |M| с сайта malesthetic.pro
  function monogramSVG(color, size) {
    const fill = color || 'currentColor';
    const px = size || 24;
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

  function navIconSVG(name) {
    switch (name) {
      case 'calendar':
        return '<svg viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="16" rx="3"/><path d="M3.5 9.5h17M8 3v4M16 3v4M12 13v4M10 15h4"/></svg>';
      case 'records':
        return '<svg viewBox="0 0 24 24"><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 14l2 2 4-4"/></svg>';
      case 'switch':
        return '<svg viewBox="0 0 24 24"><path d="M17 4l3 3-3 3"/><path d="M20 7H9a5 5 0 0 0-5 5"/><path d="M7 20l-3-3 3-3"/><path d="M4 17h11a5 5 0 0 0 5-5"/></svg>';
      case 'card':
        return '<svg viewBox="0 0 24 24"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 14.5h4.5"/></svg>';
      case 'chat':
        return '<svg viewBox="0 0 24 24"><path d="M21 11.5a8.5 8.5 0 0 1-12.3 7.6L3 21l1.9-5.7A8.5 8.5 0 1 1 21 11.5z"/><path d="M8.5 11.5h7M8.5 14.5h4.5"/></svg>';
      case 'chat-fab':
        return '<svg viewBox="0 0 24 24"><path d="M4.5 5.5h15v10.5H9.5L5 19.5V16H4.5z" stroke-linejoin="round"/></svg>';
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
      case 'gift':
        return '<svg viewBox="0 0 24 24"><rect x="3.5" y="9" width="17" height="11.5" rx="2"/><path d="M12 9v11.5M3.5 13h17M12 9H8.5a2.3 2.3 0 1 1 0-4.6C10.8 4.4 12 9 12 9zm0 0h3.5a2.3 2.3 0 1 0 0-4.6C13.2 4.4 12 9 12 9z"/></svg>';
      case 'pin':
        return '<svg viewBox="0 0 24 24"><path d="M12 20.8c3.8-4.3 6.8-7.4 6.8-10.7a6.8 6.8 0 1 0-13.6 0c0 3.3 3 6.4 6.8 10.7z"/><circle cx="12" cy="10" r="2.4"/></svg>';
      case 'phone':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6.3 3.5h3l1.4 3.9-1.9 1.5a10.8 10.8 0 0 0 4.9 4.9l1.5-1.9 3.9 1.4v3c0 1-.8 1.7-1.8 1.6-6.5-.9-14.2-8.6-14.4-15.1-.1-1 .7-1.8 1.7-1.8z"/></svg>';
      case 'globe':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.8"/><path d="M3.3 12h17.4"/><path d="M12 3.3c2.5 2.6 3.8 5.7 3.8 8.7s-1.3 6.1-3.8 8.7c-2.5-2.6-3.8-5.7-3.8-8.7s1.3-6.1 3.8-8.7z"/></svg>';
      case 'arrow':
        return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
      case 'check':
        return '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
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

  function fmtDateJournalHeader(iso) {
    const d = parseISODate(iso);
    if (!d) return String(iso || '');
    return d.getDate() + ' ' + RU_MONTHS_GEN[d.getMonth()] + ', ' + RU_DOW_FULL[d.getDay()];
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

  function currentMoscowMinutes() {
    try {
      const parts = new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Europe/Moscow',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      }).formatToParts(new Date());
      const hh = Number((parts.find((p) => p.type === 'hour') || {}).value || 0);
      const mm = Number((parts.find((p) => p.type === 'minute') || {}).value || 0);
      return hh * 60 + mm;
    } catch (_e) {
      return 12 * 60;
    }
  }

  function parseHHMMToMin(hhmm) {
    const m = /^(\d{1,2}):(\d{2})/.exec(String(hhmm || '').trim());
    if (!m) return null;
    return Number(m[1]) * 60 + Number(m[2]);
  }

  function minToHHMM(totalMin) {
    const hh = Math.floor(totalMin / 60);
    const mm = totalMin % 60;
    return String(hh).padStart(2, '0') + ':' + String(mm).padStart(2, '0');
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

  function shiftMonthYM(ym, delta) {
    const m = /^(\d{4})-(\d{2})$/.exec(String(ym || ''));
    const base = m ? new Date(Number(m[1]), Number(m[2]) - 1 + delta, 1) : new Date();
    return base.getFullYear() + '-' + String(base.getMonth() + 1).padStart(2, '0');
  }

  function fmtTimeMoscow(isoTs) {
    if (!isoTs) return '';
    const s = String(isoTs);
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) {
      return s.slice(11, 16);
    }
    return s.slice(0, 16);
  }

  function firstNameOf(fullName, fallback) {
    const clean = String(fullName || '').trim();
    if (!clean) return fallback || 'Гость';
    return clean.split(/\s+/)[0];
  }

  function recWord(n) {
    const a = Math.abs(n) % 10;
    const b = Math.abs(n) % 100;
    if (a === 1 && b !== 11) return 'запись';
    if (a >= 2 && a <= 4 && (b < 12 || b > 14)) return 'записи';
    return 'записей';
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
      const ua = String((window.navigator && window.navigator.userAgent) || '');
      const nativeBridge = Boolean(
        (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.haptic) ||
        window.MalestheticAndroid ||
        window.__MALESTHETIC_NATIVE_ANDROID ||
        window.__MALESTHETIC_NATIVE_IOS ||
        /MalestheticAndroid|MalestheticIOS/i.test(ua)
      );
      let nativeQuery = false;
      try {
        nativeQuery = new URLSearchParams(window.location.search).get('native_app') === '1';
      } catch (_e2) {}
      const standaloneNow = Boolean(
        nativeBridge ||
        nativeQuery ||
        (window.navigator && window.navigator.standalone === true) ||
        (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
        (document.referrer && document.referrer.indexOf('android-app://') === 0)
      );
      if (standaloneNow) {
        safeStorageSet(STORAGE_KEYS.standaloneInstalled, '1');
        return true;
      }
      // Сохраняем признак установленной TWA/PWA при возврате с внешнего редиректа Яндекс ID или ЮKassa
      if (safeStorageGet(STORAGE_KEYS.standaloneInstalled) === '1' && detectInstallPlatform() !== 'desktop') {
        return true;
      }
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
    keyboardOpen: false,
    navShrunk: false,
    authLookbookFilter: 'all',
    authLookbookHeroId: 'f2',

    authStatus: 'checking', // checking | login | polling | expired | authed | error
    authError: '',
    loginNonce: '',
    loginDeepLink: '',
    loginTgLink: '',
    loginProvider: '', // 'yandex' | 'tg_oauth' | 'telegram'
    loginBusy: false,
    loginAwaitingPhone: false,
    oauthReturnStatus: '', // '' | 'verifying' | 'done' | 'error'
    oauthReturnError: '',
    phonePromptShownOnce: false,
    watchingTgPhone: false,

    me: null,
    activeTab: '',
    toast: null,
    modal: null,

    // Единый главный экран + запись в 3 нажатия
    booking: {
      wizardOpen: false,
      showAllMastersOnHome: false,
      nearestLabel: '',
      nearestLoading: false,
      step: 1,
      multiMode: false,
      serviceCategory: 'all',
      calendarOpen: false,
      calendarMonth: todayMoscowISO().slice(0, 7),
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
      rescheduleRecord: null,
    },

    // Моя карта, пожелания, ЮKassa
    card: {
      loading: false,
      error: '',
      data: null,
      wishesDraft: null,
      wishesSaving: false,
      wishesSavedAt: '',
      purchaseTab: 'cert',
      purchaseBusy: false,
      purchaseReqId: '',
      orderCheck: null,
      certForm: {
        amount: 3000,
        channel: 'telegram', // 'telegram' | 'whatsapp' | 'email'
        contact: '',
        recipientName: '',
        receiptContact: '',
        error: '',
      },
    },

    // Чат: AI-ассистент салона MAYA (консультация и запись в YClients)
    chat: {
      channel: 'ai',
      aiMode: 'client', // 'client' (запись и консультация) | 'staff' (рабочий AI для мастера/руководителя)
      aiLoading: false,
      aiLoadedMode: '',
      aiError: '',
      aiMessages: [],
      needsConsent: false,
      consentBusy: false,
      loading: false,
      error: '',
      messages: [],
      draft: safeStorageGet(STORAGE_KEYS.chatDraft) || '',
      pendingMsgId: safeStorageGet(STORAGE_KEYS.chatDraftMsgId) || '',
      sending: false,
      sendError: '',
    },

    // График в стиле сетки YClients (для мастера — его колонка, для руководителя — все мастера в смене + фильтр по мастеру)
    masterSchedule: {
      date: todayMoscowISO(),
      staffFilter: 'all', // 'all' (для owner) либо конкретный staff_id (число)
      viewMode: 'grid', // grid | list
      loading: false,
      error: '',
      data: null,
      columns: [], // [{ staff_id, master_name, short_name, photo, initials, is_working, shift_slots, records }]
      adminsDay: [], // [{ staff_id, name, shift_rate_rub, is_working, shift_slots }]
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
      moveOpen: false,
      moveStaffId: 0,
      moveDate: '',
      moveTime: '',
      moveSlots: [],
      moveSlotsLoading: false,
      moveBusy: false,
      moveError: '',
      cancelConfirmOpen: false,
      cancelBusy: false,
    },
    staffBook: {
      open: false,
      staffId: 0,
      date: todayMoscowISO(),
      time: '12:00',
      clientName: '',
      clientPhone: '',
      comment: '',
      services: [],
      servicesLoading: false,
      selectedServiceIds: [],
      slots: [],
      slotsLoading: false,
      busy: false,
      reqId: '',
      error: '',
    },
    staffAccess: {
      open: false,
      loading: false,
      items: [],
      admins: [],
      editingSid: 0,
      phoneDraft: '',
      emailDraft: '',
      adminPhoneDraft: '+7',
      adminLabelDraft: 'Виктория',
      adminRateDraft: '2500',
      adminBusy: false,
      busy: false,
      error: '',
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
      devicesCount: 0,
      busy: false,
      testBusy: false,
      error: '',
      info: '',
    },

    // Руководитель: обзор, зарплаты, смены
    ownerOverview: {
      period: 'day',
      date: todayMoscowISO(),
      loading: false,
      error: '',
      data: null,
    },
    ownerSalaries: {
      period: 'pay_cycle',
      date: todayMoscowISO(),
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
      editor: null,
    },
  };

  let loginPollTimer = null;
  let chatPollTimer = null;
  let toastTimer = null;
  let lastViewKey = '';

  function showToast(msg, isError) {
    triggerHaptic(isError ? 'error' : 'success');
    state.toast = { text: msg, error: Boolean(isError) };
    if (toastTimer) clearTimeout(toastTimer);
    render();
    toastTimer = setTimeout(() => {
      state.toast = null;
      render();
    }, 4200);
  }

  // ─── Сетевой слой с защитой сессии ────────────────────────────────────────

  const RETRYABLE_READ_ACTIONS = new Set([
    'me', 'poll', 'masters', 'services', 'dates', 'slots',
    'card', 'schedule', 'dossier', 'push_key', 'my_salary', 'report', 'chat_history',
  ]);

  function fetchWithTimeout(url, opts, timeoutMs) {
    if (typeof AbortController === 'undefined') {
      return fetch(url, opts);
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    return fetch(url, Object.assign({}, opts, { signal: ctrl.signal }))
      .then((res) => {
        clearTimeout(timer);
        return res;
      })
      .catch((err) => {
        clearTimeout(timer);
        throw err;
      });
  }

  async function api(action, payload) {
    const token = safeStorageGet(STORAGE_KEYS.token) || '';
    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    if (token) {
      headers['X-Session-Token'] = token;
    }
    const bodyObj = Object.assign({}, payload || {});
    if (token && !bodyObj.session_token) {
      bodyObj.session_token = token;
    }
    const url = API_URL + (API_URL.includes('?') ? '&' : '?') + 'action=' + encodeURIComponent(action);
    const timeoutMs = (action === 'chat' || action === 'book' || action === 'move') ? 32000 : 12000;
    const reqOpts = {
      method: 'POST',
      headers,
      body: JSON.stringify(bodyObj),
      cache: 'no-store',
    };
    let resp;
    try {
      resp = await fetchWithTimeout(url, reqOpts, timeoutMs);
    } catch (_firstErr) {
      if (RETRYABLE_READ_ACTIONS.has(action)) {
        await new Promise((r) => setTimeout(r, 350));
        try {
          resp = await fetchWithTimeout(url, reqOpts, timeoutMs);
        } catch (_secondErr) {
          const err = new Error('Нет соединения с сервером. Проверьте интернет и повторите.');
          err.code = 'network_error';
          throw err;
        }
      } else {
        const err = new Error('Нет соединения с сервером. Проверьте интернет и повторите.');
        err.code = 'network_error';
        throw err;
      }
    }

    let data = {};
    try {
      data = await resp.json();
    } catch (_parseErr) {
      data = { ok: false, error: 'bad_json', message: 'Некорректный ответ сервера.' };
    }

    if (
      resp.status === 401 &&
      action !== 'poll' &&
      action !== 'login' &&
      action !== 'yandex_auth' &&
      action !== 'yandex_start'
    ) {
      handleSessionExpired();
      const err = new Error(data.message || 'Сессия истекла. Войдите снова.');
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

  let phoneLinkWatchTimer = null;

  function isNativeTgCapableDevice() {
    return Boolean(
      state.standalone ||
      state.installPlatform === 'ios' ||
      state.installPlatform === 'android' ||
      (typeof navigator !== 'undefined' && navigator.maxTouchPoints > 1)
    );
  }

  function stopPhoneLinkWatcher() {
    if (phoneLinkWatchTimer) {
      clearInterval(phoneLinkWatchTimer);
      phoneLinkWatchTimer = null;
    }
    state.watchingTgPhone = false;
  }

  async function checkPhoneLinkedOnce() {
    if (!state.me || state.me.phone_linked) {
      stopPhoneLinkWatcher();
      return;
    }
    try {
      const me = await api('me', {});
      const becameLinked = !state.me.phone_linked && me.phone_linked;
      state.me = me;
      if (becameLinked) {
        stopPhoneLinkWatcher();
        if (state.modal && state.modal.type === 'link_phone') {
          state.modal = null;
        }
        showToast('Номер телефона определён через Telegram!');
        loadGuestCard(false);
        render();
      }
    } catch (_e) {}
  }

  function startTelegramPhoneLinkOneTap() {
    const tgUrl = (state.me && state.me.link_phone_tg) || ('tg://resolve?domain=' + BOT_USERNAME + '&start=linkphone');
    const webUrl = (state.me && state.me.link_phone_url) || ('https://t.me/' + BOT_USERNAME + '?start=linkphone');
    stopPhoneLinkWatcher();
    state.watchingTgPhone = true;
    render();
    let ticks = 0;
    phoneLinkWatchTimer = setInterval(() => {
      ticks++;
      if (ticks > 75) {
        stopPhoneLinkWatcher();
        render();
        return;
      }
      checkPhoneLinkedOnce();
    }, 1200);
    const targetUrl = isNativeTgCapableDevice() ? tgUrl : webUrl;
    openExternalTelegramLink(targetUrl, webUrl);
  }

  function decodeBase64Utf8Json(b64Raw) {
    const norm = String(b64Raw || '').trim().replace(/-/g, '+').replace(/_/g, '/');
    if (!norm) return null;
    const pad = norm.length % 4 === 0 ? '' : '='.repeat(4 - (norm.length % 4));
    const bin = atob(norm + pad);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const jsonStr = typeof TextDecoder !== 'undefined'
      ? new TextDecoder('utf-8').decode(bytes)
      : decodeURIComponent(escape(bin));
    return JSON.parse(jsonStr);
  }

  function cleanOAuthUrlParams() {
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete('code');
      url.searchParams.delete('state');
      url.searchParams.delete('error');
      url.searchParams.delete('error_description');
      url.searchParams.delete('cid');
      url.searchParams.delete('tg_nonce');
      if (url.hash && url.hash.indexOf('tgAuthResult=') !== -1) {
        url.hash = '';
      }
      const next = url.pathname + (url.search ? url.search : '') + (url.hash ? url.hash : '');
      window.history.replaceState({}, document.title, next);
    } catch (_e) {}
  }

  let oauthCallbackHandled = false;
  async function handleIncomingOAuthCallback() {
    if (oauthCallbackHandled) return false;
    let params;
    try {
      params = new URLSearchParams(window.location.search || '');
    } catch (_e) {
      return false;
    }

    const hashRaw = String(window.location.hash || '');
    const tgMatch = /(?:^|[#&?])tgAuthResult=([^&]+)/.exec(hashRaw);
    const yaCode = params.get('code') || '';
    const yaState = params.get('state') || '';
    const yaErr = params.get('error') || '';
    const isYaCallback = /^yw_/.test(yaState) && Boolean(yaCode || yaErr);
    const isTgOAuthCallback = Boolean(tgMatch && tgMatch[1]);

    if (!isYaCallback && !isTgOAuthCallback) {
      return false;
    }
    oauthCallbackHandled = true;

    const tgNonce = params.get('tg_nonce') || (loadPendingLogin() || {}).nonce || '';
    cleanOAuthUrlParams();

    if (isYaCallback && yaErr) {
      const yaErrDesc = params.get('error_description') || '';
      state.oauthReturnStatus = state.standalone ? '' : 'error';
      state.oauthReturnError = yaErr === 'access_denied'
        ? 'Вход через Яндекс ID был отменён.'
        : ('Яндекс ID вернул ошибку' + (yaErrDesc ? (': ' + yaErrDesc) : (' (' + yaErr + ')')) + '. Попробуйте ещё раз.');
      state.authError = state.oauthReturnError;
      state.authStatus = 'login';
      render();
      return !state.standalone;
    }

    state.oauthReturnStatus = 'verifying';
    state.oauthReturnError = '';
    render();

    try {
      let res = null;
      if (isYaCallback) {
        res = await api('yandex_auth', {
          code: yaCode,
          state: yaState,
          redirect_uri: APP_URL,
        });
      } else if (isTgOAuthCallback) {
        const parsedAuth = decodeBase64Utf8Json(decodeURIComponent(tgMatch[1]));
        if (!parsedAuth || !parsedAuth.id || !parsedAuth.hash) {
          throw new Error('Не удалось прочитать ответ авторизации Telegram.');
        }
        res = await api('login', {
          mode: 'tg_oauth',
          auth_data: parsedAuth,
          nonce: tgNonce,
        });
      }

      if (!res || !res.token) {
        throw new Error((res && res.message) || 'Не удалось завершить вход. Попробуйте ещё раз.');
      }

      stopLoginPolling();
      safeStorageSet(STORAGE_KEYS.loginPending, '');
      safeStorageSet(STORAGE_KEYS.token, res.token);

      if (state.standalone) {
        state.oauthReturnStatus = '';
        return false; // Продолжить обычный bootstrapSession() сразу в кабинет
      }

      // Внутри iOS SFSafariViewController (открытого поверх Home Screen PWA):
      // сервер уже передал токен основному приложению по state/nonce.
      state.oauthReturnStatus = 'done';
      render();
      try {
        window.close();
      } catch (_e) {}
      return true;
    } catch (err) {
      const msg = (err && err.message) || 'Ошибка при проверке входа. Попробуйте ещё раз.';
      if (state.standalone) {
        state.oauthReturnStatus = '';
        state.authStatus = 'login';
        state.authError = msg;
        render();
        return true;
      }
      state.oauthReturnStatus = 'error';
      state.oauthReturnError = msg;
      render();
      return true;
    }
  }

  async function startYandexLogin() {
    if (state.loginBusy) return;
    stopLoginPolling();
    stopPhoneLinkWatcher();
    state.authError = '';
    state.loginAwaitingPhone = false;
    state.loginBusy = true;
    if (state.modal && state.modal.type === 'link_phone') {
      state.modal = null;
    }
    render();

    const yState = ('yw_' + newReqId('ya').replace(/[^A-Za-z0-9_-]/g, '')).slice(0, 44);
    try {
      const res = await api('yandex_start', {
        state: yState,
        redirect_uri: APP_URL,
      });
      state.loginBusy = false;
      if (!res || !res.ok || !res.auth_url) {
        const notCfg = res && res.error === 'yandex_not_configured';
        const msg = notCfg
          ? 'Вход через Яндекс ID подключается на сервере. Попробуйте через минуту или используйте Telegram.'
          : ((res && res.message) || 'Не удалось открыть Яндекс ID.');
        if (state.me) {
          showToast(msg, true);
        } else {
          state.authStatus = 'login';
          state.authError = msg;
        }
        render();
        return;
      }

      state.loginNonce = yState;
      state.loginDeepLink = res.auth_url;
      state.loginTgLink = res.auth_url;
      state.loginProvider = 'yandex';
      if (!state.me) {
        state.authStatus = 'polling';
      }
      safeStorageSet(
        STORAGE_KEYS.loginPending,
        JSON.stringify({
          nonce: yState,
          deepLink: res.auth_url,
          tgLink: res.auth_url,
          provider: 'yandex',
          ts: Date.now(),
        })
      );
      render();
      startLoginPolling();
      window.location.assign(res.auth_url);
    } catch (err) {
      state.loginBusy = false;
      const msg = (err && err.message) || 'Не удалось открыть Яндекс ID.';
      if (state.me) {
        showToast(msg, true);
      } else {
        state.authStatus = 'login';
        state.authError = msg;
      }
      render();
    }
  }

  async function startTelegramOAuthLogin() {
    if (state.loginBusy) return;
    stopLoginPolling();
    state.authError = '';
    state.loginAwaitingPhone = false;
    state.loginBusy = true;
    render();

    const nonce = newReqId('app').replace(/[^A-Za-z0-9_-]/g, '').slice(0, 44);
    try {
      const res = await api('login', { nonce });
      state.loginBusy = false;
      const actualNonce = res.nonce || nonce;
      const oauthUrl = res.tg_oauth_url || '';
      const deepLink = oauthUrl || res.deep_link || ('https://t.me/' + BOT_USERNAME + '?start=app_' + actualNonce);
      const tgLink = oauthUrl || (isNativeTgCapableDevice()
        ? (res.tg_link || ('tg://resolve?domain=' + BOT_USERNAME + '&start=app_' + actualNonce))
        : deepLink);

      state.loginNonce = actualNonce;
      state.loginDeepLink = deepLink;
      state.loginTgLink = tgLink;
      state.loginProvider = oauthUrl ? 'tg_oauth' : 'telegram';
      state.authStatus = 'polling';
      safeStorageSet(
        STORAGE_KEYS.loginPending,
        JSON.stringify({
          nonce: actualNonce,
          deepLink,
          tgLink,
          provider: state.loginProvider,
          ts: Date.now(),
        })
      );
      render();
      startLoginPolling();
      if (oauthUrl) {
        window.location.assign(oauthUrl);
      } else {
        openExternalTelegramLink(tgLink, deepLink);
      }
    } catch (err) {
      state.loginBusy = false;
      state.authStatus = 'login';
      state.authError = err.message || 'Не удалось начать вход. Попробуйте ещё раз.';
      render();
    }
  }

  async function startTelegramLogin() {
    return startTelegramOAuthLogin();
  }

  function openExternalTelegramLink(primaryUrl, fallbackUrl) {
    try {
      if (String(primaryUrl || '').indexOf('tg://') === 0) {
        window.location.href = primaryUrl;
        return;
      }
      const win = window.open(primaryUrl, '_blank', 'noopener');
      if (!win) {
        window.location.href = fallbackUrl || primaryUrl;
      }
    } catch (_e) {
      window.location.href = fallbackUrl || primaryUrl;
    }
  }

  function startLoginPolling() {
    stopLoginPolling();
    loginPollTimer = setInterval(() => {
      pollTelegramLoginOnce();
    }, 950);
  }

  function stopLoginPolling() {
    if (loginPollTimer) {
      clearInterval(loginPollTimer);
      loginPollTimer = null;
    }
  }

  let pollInFlight = false;
  async function pollTelegramLoginOnce() {
    if (pollInFlight || !state.loginNonce) return;
    if (state.authStatus !== 'polling' && !(state.me && !state.me.phone_linked)) return;
    pollInFlight = true;
    try {
      const res = await api('poll', { nonce: state.loginNonce });
      if (res.status === 'ready' && res.token) {
        stopLoginPolling();
        state.loginAwaitingPhone = false;
        state.loginNonce = '';
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        safeStorageSet(STORAGE_KEYS.token, res.token);
        await bootstrapSession();
      } else if (res.status === 'awaiting_phone') {
        if (!state.loginAwaitingPhone) {
          state.loginAwaitingPhone = true;
          render();
        }
      } else if (res.status === 'expired' && state.authStatus === 'polling') {
        stopLoginPolling();
        state.loginAwaitingPhone = false;
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        state.authStatus = 'expired';
        render();
      }
    } catch (_err) {
      // Временный обрыв сети при возврате из браузера / OAuth не сбрасывает ожидание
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
    stopPhoneLinkWatcher();
    state.me = null;
    state.loginAwaitingPhone = false;
    state.phonePromptShownOnce = false;
    state.watchingTgPhone = false;
    state.card.data = null;
    state.chat.messages = [];
    state.chat.aiMessages = [];
    state.chat.aiLoadedMode = '';
    state.chat.needsConsent = false;
    state.masterSchedule.data = null;
    state.masterSchedule.columns = [];
    state.masterSalary.data = null;
    state.masterPush.subscribed = false;
    state.ownerOverview.data = null;
    state.ownerSalaries.data = null;
    state.ownerShifts.data = null;
    state.authStatus = 'login';
    state.authError = '';
    render();
  }

  // ─── Инициализация единой сессии и маршрутизация ──────────────────────────

  async function bootstrapSession() {
    const handledInSheet = await handleIncomingOAuthCallback();
    if (handledInSheet) {
      return;
    }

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
        state.loginProvider = pending.provider || 'tg_oauth';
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
        state.booking.calendarMonth = me.salon.today.slice(0, 7);
      }
      if (me.role === 'master' && me.staff_id) {
        state.masterSchedule.staffFilter = Number(me.staff_id);
      } else if (me.role === 'owner' || me.role === 'admin') {
        state.masterSchedule.staffFilter = 'all';
      }

      state.authStatus = 'authed';
      const allowedViews = ROLE_ALLOWED_VIEWS[me.role] || ROLE_ALLOWED_VIEWS.guest;

      const params = new URLSearchParams(window.location.search);
      const urlTab = params.get('tab') || params.get('panel');
      const urlDate = params.get('date');
      const orderType = params.get('order_type');
      const orderId = params.get('order_id');

      if ((me.role === 'master' || me.role === 'owner' || me.role === 'admin') && urlTab === 'schedule') {
        state.activeTab = 'schedule';
        if (urlDate && /^\d{4}-\d{2}-\d{2}$/.test(urlDate)) {
          state.masterSchedule.date = urlDate;
        }
      } else if (orderType && orderId) {
        state.activeTab = 'card';
      } else if (urlTab && allowedViews.includes(urlTab)) {
        state.activeTab = urlTab;
      } else if (!allowedViews.includes(state.activeTab)) {
        // Единый стартовый главный экран для всех («Ближайшее окно · Записаться»)
        state.activeTab = 'book';
      }

      // Если у текущей сессии (включая старый вход руководителя/мастера/гостя) ещё не определён номер — сразу предлагаем определить его в 1 касание
      if (!me.phone_linked && !state.phonePromptShownOnce && !(orderType && orderId)) {
        state.phonePromptShownOnce = true;
        state.modal = { type: 'link_phone', data: {} };
      }

      render();
      onTabActivated(state.activeTab);

      // Подгружаем карту для всех ролей в фоне, чтобы на главном экране отображались баллы, ваш мастер и ближайший визит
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
    const allowed = ROLE_ALLOWED_VIEWS[state.me.role] || ROLE_ALLOWED_VIEWS.guest;
    if (!allowed.includes(tabId)) return;
    state.activeTab = tabId;
    if (tabId !== 'chat') stopChatPolling();
    render();
    onTabActivated(tabId);
  }

  function onTabActivated(tabId) {
    if (!state.me) return;
    const role = state.me.role;

    if (tabId === 'book') {
      if (!state.booking.masters.length && !state.booking.mastersLoading) {
        loadBookingMasters();
      }
      if (!state.card.data && !state.card.loading) {
        loadGuestCard(true);
      }
      return;
    }
    if (tabId === 'card' || tabId === 'records') {
      loadGuestCard(false);
      return;
    }
    if (tabId === 'chat') {
      stopChatPolling();
      loadAiChatHistory(false);
      return;
    }

    if (role === 'master' || role === 'owner' || role === 'admin') {
      if (tabId === 'schedule') {
        loadMasterSchedule();
        if (role !== 'admin') syncMasterPushStatus();
      } else if (tabId === 'salary') {
        loadMasterSalary();
      } else if (tabId === 'notifications' && role !== 'admin') {
        syncMasterPushStatus();
      }
    }
    if (role === 'owner' || role === 'admin') {
      if (tabId === 'shifts') {
        loadOwnerShifts();
      }
    }
    if (role === 'owner') {
      if (tabId === 'overview') {
        loadOwnerOverview();
      } else if (tabId === 'salaries') {
        loadOwnerSalaries();
      }
    }
  }

  // ─── Единый раздел ЗАПИСЬ: ближайшее окно YClients + 3 нажатия + перенос ──

  async function loadBookingMasters() {
    state.booking.mastersLoading = true;
    state.booking.mastersError = '';
    render();
    try {
      const res = await api('masters', {});
      state.booking.masters = (res.masters || []).map((m) => Object.assign({}, m, {
        rank: normalizeMasterRank(m.rank || m.specialization),
        specialization: normalizeMasterRank(m.specialization || m.rank),
      }));
      refreshNearestWindowHint();
    } catch (err) {
      state.booking.mastersError = err.message || 'Не удалось загрузить мастеров.';
    } finally {
      state.booking.mastersLoading = false;
      render();
    }
  }

  async function refreshNearestWindowHint() {
    if (state.booking.nearestLoading || state.booking.nearestLabel) return;
    const masters = state.booking.masters || [];
    if (!masters.length) return;
    const usual = findUsualMaster();
    const targetMaster = usual || masters[0];
    if (!targetMaster) return;
    state.booking.nearestLoading = true;
    try {
      const sRes = await api('services', { staff_id: targetMaster.id });
      const svcs = sRes.services || [];
      const firstSvc = svcs[0];
      if (!firstSvc) return;
      const dRes = await api('dates', {
        staff_id: targetMaster.id,
        service_ids: [Number(firstSvc.id)],
      });
      const fDate = dRes.first_available_date || (dRes.dates && dRes.dates[0]) || '';
      const fSlot = (Array.isArray(dRes.first_date_slots) && dRes.first_date_slots[0]) || '';
      if (fDate) {
        const today = (state.me && state.me.salon && state.me.salon.today) || todayMoscowISO();
        const tomorrow = addDaysISO(today, 1);
        let dayWord = fmtDateShort(fDate).day;
        if (fDate === today) dayWord = 'Сегодня';
        else if (fDate === tomorrow) dayWord = 'Завтра';
        state.booking.nearestLabel = fSlot ? (dayWord + ', ' + fSlot) : dayWord;
        render();
      }
    } catch (_e) {
      // Фолбэк «Сегодня, 10:00–21:00» остаётся без ошибки
    } finally {
      state.booking.nearestLoading = false;
    }
  }

  async function selectMasterForBooking(masterId) {
    const master = state.booking.masters.find((m) => Number(m.id) === Number(masterId));
    if (!master) return;
    const changed = !state.booking.selectedMaster || Number(state.booking.selectedMaster.id) !== Number(master.id);
    state.booking.wizardOpen = true;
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
    state.booking.selectedServiceIds = [sid];
    state.booking.activeRequestId = '';
    await proceedToSlotsStep();
  }

  async function proceedToSlotsStep() {
    if (!state.booking.selectedMaster || !state.booking.selectedServiceIds.length) return;
    state.booking.wizardOpen = true;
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
      if (keepDate) {
        state.booking.calendarMonth = keepDate.slice(0, 7);
      }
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
    state.booking.calendarMonth = dateStr.slice(0, 7);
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
    state.booking.wizardOpen = true;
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
    state.booking.wizardOpen = true;
    state.booking.confirmedVisit = null;
    if (!state.booking.masters.length) {
      await loadBookingMasters();
    }
    const master =
      state.booking.masters.find((m) => Number(m.id) === Number(visitItem.staff_id)) || {
        id: visitItem.staff_id,
        name: visitItem.master_name,
        rank: normalizeMasterRank(visitItem.master_rank || ''),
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
      if (firstDate) {
        state.booking.calendarMonth = firstDate.slice(0, 7);
      }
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

  // ─── Моя карта, Пожелания, ЮKassa и Чат ───────────────────────────────────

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
      if (state.booking.masters.length && !state.booking.nearestLabel) {
        refreshNearestWindowHint();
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

  function openShopCertCheckout(amount) {
    if (!state.card.data && !state.card.loading) {
      loadGuestCard(true);
    }
    const cf = state.card.certForm;
    if (amount && [2000, 3000, 5000].includes(Number(amount))) {
      cf.amount = Number(amount);
    }
    cf.error = '';
    state.modal = { type: 'shop', data: {} };
    render();
  }

  async function purchaseCertificate(amountOverride) {
    if (state.card.purchaseBusy) return;
    const cf = state.card.certForm;
    const amount = Number(amountOverride || cf.amount || 3000);
    const channel = cf.channel || 'telegram';
    const contact = String(cf.contact || '').trim();
    const recipientName = String(cf.recipientName || '').trim();
    const receiptContact = String(cf.receiptContact || '').trim();

    cf.error = '';
    if (!contact) {
      cf.error =
        channel === 'email'
          ? 'Укажите E-mail, куда отправить электронный сертификат.'
          : (channel === 'whatsapp'
              ? 'Укажите номер телефона WhatsApp (+7...), куда отправить сертификат.'
              : 'Укажите @username или номер телефона в Telegram для отправки сертификата.');
      triggerHaptic('warning');
      render();
      return;
    }
    if (channel === 'email' && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(contact)) {
      cf.error = 'Проверьте формат E-mail (например, name@mail.ru).';
      triggerHaptic('warning');
      render();
      return;
    }
    if (channel === 'whatsapp') {
      const digits = contact.replace(/\D/g, '');
      if (digits.length < 10 || digits.length > 15) {
        cf.error = 'Введите корректный номер WhatsApp (+7 9XX XXX-XX-XX).';
        triggerHaptic('warning');
        render();
        return;
      }
    }
    if (channel === 'telegram') {
      const digits = contact.replace(/\D/g, '');
      const isPhone = digits.length === 11 && (digits[0] === '7' || digits[0] === '8');
      const isTgUser = /^@?[A-Za-z][A-Za-z0-9_]{3,31}$/.test(contact);
      if (!isPhone && !isTgUser) {
        cf.error = 'Для Telegram укажите @username или российский номер (+7 9XX XXX-XX-XX).';
        triggerHaptic('warning');
        render();
        return;
      }
      const hasLinkedPhone = Boolean(state.me && state.me.phone_linked);
      if (!isPhone && !hasLinkedPhone && !receiptContact) {
        cf.error = 'Укажите ваш телефон (+7...) или E-mail для отправки фискального чека ЮKassa (54-ФЗ).';
        triggerHaptic('warning');
        render();
        return;
      }
    }

    state.card.purchaseBusy = true;
    const reqId = state.card.purchaseReqId || newReqId('cert');
    state.card.purchaseReqId = reqId;
    render();
    try {
      const returnUrl = window.location.origin + '/app/';
      const res = await api('cert', {
        mode: 'create',
        amount: amount,
        expected_price: amount,
        delivery_channel: channel,
        delivery_contact: contact,
        recipient_name: recipientName,
        receipt_contact: receiptContact,
        return_url: returnUrl,
        request_id: reqId,
      });
      state.card.purchaseReqId = '';
      safeStorageSet(
        STORAGE_KEYS.pendingOrder,
        JSON.stringify({ orderType: 'cert', orderId: res.order_id || res.code })
      );
      if (res.confirmation_url) {
        triggerHaptic('medium');
        window.location.href = res.confirmation_url;
        return;
      }
    } catch (err) {
      state.card.purchaseReqId = '';
      cf.error = err.message || 'Не удалось создать счёт в ЮKassa.';
      showToast(cf.error, true);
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

  async function loadAiChatHistory(forceReload) {
    const mode = state.chat.aiMode || 'client';
    if (!forceReload && state.chat.aiLoadedMode === mode && state.chat.aiMessages.length > 0 && !state.chat.aiError) {
      render();
      scrollChatToBottom();
      return;
    }
    state.chat.aiLoading = true;
    state.chat.aiError = '';
    render();
    try {
      const res = await api('chat_history', { mode });
      state.chat.aiMessages = Array.isArray(res.messages) ? res.messages : [];
      state.chat.aiLoadedMode = mode;
      state.chat.needsConsent = false;
      state.chat.aiLoading = false;
      render();
      scrollChatToBottom();
    } catch (err) {
      state.chat.aiLoading = false;
      if (err && err.code === 'needs_consent') {
        state.chat.needsConsent = true;
        state.chat.aiError = '';
      } else {
        state.chat.aiError = (err && err.message) || 'Не удалось подключиться к AI-ассистенту.';
      }
      render();
    }
  }

  async function acceptChatConsent() {
    if (state.chat.consentBusy) return;
    state.chat.consentBusy = true;
    state.chat.aiError = '';
    render();
    try {
      const me = await api('me', { accept_pdn: true });
      if (me && me.ok) {
        state.me = me;
      }
      state.chat.needsConsent = false;
      state.chat.consentBusy = false;
      await loadAiChatHistory(true);
    } catch (err) {
      state.chat.consentBusy = false;
      state.chat.aiError = (err && err.message) || 'Не удалось сохранить согласие.';
      render();
    }
  }

  async function sendAiChatMessage() {
    const text = (state.chat.draft || '').trim();
    if (!text || state.chat.sending) return;
    state.chat.sending = true;
    state.chat.sendError = '';
    const tempUserId = 'tmp_u_' + Date.now();
    state.chat.aiMessages.push({
      id: tempUserId,
      role: 'user',
      text,
      pending: true,
    });
    state.chat.draft = '';
    safeStorageSet(STORAGE_KEYS.chatDraft, '');
    render();
    scrollChatToBottom();

    try {
      const mode = state.chat.aiMode || 'client';
      const res = await api('chat', { message: text, mode });
      const idx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId);
      if (idx >= 0) {
        state.chat.aiMessages[idx] = {
          id: res.user_message_id || tempUserId,
          role: 'user',
          text,
        };
      }
      const replyText = String(res.reply || '').trim() || 'Готово.';
      state.chat.aiMessages.push({
        id: res.id || res.message_id || ('bot_' + Date.now()),
        role: 'bot',
        text: replyText,
        action: res.action || null,
        widget: res.widget || '',
        widget_data: res.widget_data || null,
      });
      state.chat.aiLoadedMode = mode;
      state.chat.sending = false;
      render();
      scrollChatToBottom();

      // Если ассистент MAYA оформил, перенёс или отменил запись в YClients — сразу синхронизируем визиты клиента
      if (res.contact_request || /записал|запись оформлена|запись подтверждена|перенес|отмен/i.test(replyText)) {
        loadGuestCard(true);
      }
    } catch (err) {
      const idx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId);
      if (idx >= 0) state.chat.aiMessages.splice(idx, 1);
      state.chat.draft = text;
      safeStorageSet(STORAGE_KEYS.chatDraft, text);
      state.chat.sending = false;
      if (err && err.code === 'needs_consent') {
        state.chat.needsConsent = true;
      } else {
        state.chat.sendError = (err && err.message) || 'Не удалось получить ответ MAYA. Текст сохранён — нажмите отправку для повтора.';
      }
      render();
    }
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
      if (state.me && state.activeTab === 'chat' && state.chat.channel === 'admin' && !document.hidden) {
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
      if (box) {
        box.__programmaticScrollUntil = Date.now() + 240;
        box.scrollTop = box.scrollHeight;
      }
    });
  }

  async function sendChatMessage() {
    return sendAiChatMessage();
  }

  // ─── Сетка расписания YClients (одна колонка у мастера / все колонки у руководителя) ─

  function normalizeScheduleColumn(res, fallbackMeta) {
    const sid = Number((res && res.staff_id) || (fallbackMeta && fallbackMeta.id) || 0);
    const cat = STAFF_CATALOG.find((x) => x.id === sid) || fallbackMeta || {};
    return {
      staff_id: sid,
      master_name: (res && res.master_name) || cat.name || 'Мастер',
      short_name: cat.short || firstNameOf((res && res.master_name) || cat.name, 'Мастер'),
      initials: cat.initials || 'МЭ',
      photo: MASTER_PHOTOS_BY_ID[sid] || '',
      is_working: Boolean(res && res.is_working),
      shift_slots: (res && res.shift_slots) || [],
      records: (res && res.records) || [],
    };
  }

  async function loadMasterSchedule(newDate, newFilter) {
    if (newDate) state.masterSchedule.date = newDate;
    if (newFilter !== undefined && newFilter !== null) {
      state.masterSchedule.staffFilter = newFilter === 'all' ? 'all' : Number(newFilter);
    }
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    const dateStr = state.masterSchedule.date;

    state.masterSchedule.loading = true;
    state.masterSchedule.error = '';
    render();

    try {
      if (canManageAll) {
        // Руководителю и администратору загружаем сразу всех 5 мастеров филиала параллельно для многоколоночной сетки YClients + смену админа
        const results = await Promise.all(
          STAFF_CATALOG.map((st, idx) => api('schedule', { date: dateStr, staff_id: st.id, include_admin: idx === 0 }))
        );
        const cols = results.map((res, idx) => normalizeScheduleColumn(res, STAFF_CATALOG[idx]));
        state.masterSchedule.columns = cols;
        state.masterSchedule.adminsDay = (results[0] && Array.isArray(results[0].admins_day)) ? results[0].admins_day : [];
        const ownSid = Number((state.me && state.me.staff_id) || 1461615);
        const chosenSid = state.masterSchedule.staffFilter === 'all' ? ownSid : Number(state.masterSchedule.staffFilter);
        state.masterSchedule.data = results.find((r) => Number(r.staff_id) === chosenSid) || results[0] || null;
      } else {
        const res = await api('schedule', { date: dateStr });
        const col = normalizeScheduleColumn(res, null);
        state.masterSchedule.columns = [col];
        state.masterSchedule.adminsDay = [];
        state.masterSchedule.data = res;
      }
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
      moveOpen: false,
      moveStaffId: 0,
      moveDate: '',
      moveTime: '',
      moveSlots: [],
      moveSlotsLoading: false,
      moveBusy: false,
      moveError: '',
      cancelConfirmOpen: false,
      cancelBusy: false,
    };
    render();
    try {
      const res = await api('dossier', { record_id: recordId });
      state.dossier.data = res;
      state.dossier.noteDraft = (res.personal_note && res.personal_note.note) || '';
      const rec = (res && res.record) || {};
      state.dossier.moveStaffId = Number(rec.staff_id || (state.me && state.me.staff_id) || 1461615);
      state.dossier.moveDate = rec.date || state.masterSchedule.date || todayMoscowISO();
      state.dossier.moveTime = rec.time || '12:00';
    } catch (err) {
      state.dossier.error = err.message || 'Не удалось открыть досье клиента.';
    } finally {
      state.dossier.loading = false;
      render();
    }
  }

  async function loadDossierMoveSlots() {
    const ds = state.dossier;
    if (!ds.open || !ds.moveStaffId || !ds.moveDate) return;
    ds.moveSlotsLoading = true;
    render();
    try {
      const rec = (ds.data && ds.data.record) || {};
      const svcIds = Array.isArray(rec.service_ids) ? rec.service_ids : [];
      const res = await api('slots', {
        staff_id: Number(ds.moveStaffId),
        date: ds.moveDate,
        service_ids: svcIds,
      });
      ds.moveSlots = Array.isArray(res.slots) ? res.slots : [];
    } catch (_e) {
      ds.moveSlots = [];
    } finally {
      ds.moveSlotsLoading = false;
      render();
    }
  }

  function toggleDossierMove() {
    const ds = state.dossier;
    ds.moveOpen = !ds.moveOpen;
    ds.cancelConfirmOpen = false;
    ds.moveError = '';
    render();
    if (ds.moveOpen) {
      loadDossierMoveSlots();
    }
  }

  async function submitDossierMove() {
    const ds = state.dossier;
    if (!ds.open || !ds.recordId || ds.moveBusy) return;
    if (!ds.moveDate || !ds.moveTime) {
      ds.moveError = 'Укажите дату и новое время записи.';
      render();
      return;
    }
    ds.moveBusy = true;
    ds.moveError = '';
    render();
    try {
      const res = await api('schedule', {
        mode: 'staff_move',
        record_id: ds.recordId,
        date: ds.moveDate,
        time: ds.moveTime,
        target_staff_id: Number(ds.moveStaffId || 0) || undefined,
      });
      ds.open = false;
      showToast('Запись перенесена на ' + fmtDateHuman(res.date) + ' · ' + res.time + ' (' + (res.master_name || 'YClients') + ').');
      await loadMasterSchedule();
    } catch (err) {
      ds.moveBusy = false;
      ds.moveError = err.message || 'Не удалось перенести запись. Исходный визит сохранён.';
      render();
    }
  }

  async function submitDossierCancel() {
    const ds = state.dossier;
    if (!ds.open || !ds.recordId || ds.cancelBusy) return;
    ds.cancelBusy = true;
    ds.moveError = '';
    render();
    try {
      await api('schedule', {
        mode: 'staff_cancel',
        record_id: ds.recordId,
      });
      ds.open = false;
      showToast('Запись отменена в YClients.');
      await loadMasterSchedule();
    } catch (err) {
      ds.cancelBusy = false;
      ds.moveError = err.message || 'Не удалось отменить запись.';
      render();
    }
  }

  // ─── Создание новой записи прямо из сетки графика YClients ────────────────

  async function loadStaffBookCatalog(staffId, dateStr, selectedSvcIds) {
    const sb = state.staffBook;
    sb.servicesLoading = true;
    sb.slotsLoading = true;
    render();
    try {
      const svcRes = await api('services', { staff_id: Number(staffId) });
      sb.services = Array.isArray(svcRes.services) ? svcRes.services : [];
      const validIds = new Set(sb.services.map((s) => Number(s.id)));
      sb.selectedServiceIds = (selectedSvcIds || sb.selectedServiceIds || []).filter((id) => validIds.has(Number(id)));
      if (!sb.selectedServiceIds.length && sb.services.length) {
        const defaultHaircut = sb.services.find((s) => /стрижк/i.test(s.title)) || sb.services[0];
        if (defaultHaircut) sb.selectedServiceIds = [Number(defaultHaircut.id)];
      }
    } catch (err) {
      sb.services = [];
      sb.error = err.message || 'Не удалось загрузить услуги мастера.';
    } finally {
      sb.servicesLoading = false;
    }

    await refreshStaffBookSlots();
  }

  async function refreshStaffBookSlots() {
    const sb = state.staffBook;
    if (!sb.staffId || !sb.date) {
      sb.slotsLoading = false;
      render();
      return;
    }
    sb.slotsLoading = true;
    render();
    try {
      const slRes = await api('slots', {
        staff_id: Number(sb.staffId),
        date: sb.date,
        service_ids: sb.selectedServiceIds,
      });
      sb.slots = Array.isArray(slRes.slots) ? slRes.slots : [];
      if (sb.slots.length && (!sb.time || !/^\d{2}:\d{2}$/.test(sb.time))) {
        sb.time = sb.slots[0];
      }
    } catch (_e) {
      sb.slots = [];
    } finally {
      sb.slotsLoading = false;
      render();
    }
  }

  function openStaffBookModal(prefillStaffId, prefillTime, prefillDate) {
    if (!state.me || (state.me.role !== 'master' && state.me.role !== 'owner' && state.me.role !== 'admin')) return;
    const canManageAll = state.me.role === 'owner' || state.me.role === 'admin';
    const ownSid = Number(state.me.staff_id || 1461615);
    let sid = ownSid;
    if (canManageAll) {
      if (prefillStaffId && STAFF_CATALOG.some((s) => s.id === Number(prefillStaffId))) {
        sid = Number(prefillStaffId);
      } else if (state.masterSchedule.staffFilter !== 'all' && Number(state.masterSchedule.staffFilter)) {
        sid = Number(state.masterSchedule.staffFilter);
      } else if (state.masterSchedule.columns && state.masterSchedule.columns.length) {
        const wCol = state.masterSchedule.columns.find((c) => c.is_working) || state.masterSchedule.columns[0];
        sid = Number(wCol.staff_id || ownSid);
      }
    }
    const dt = prefillDate || state.masterSchedule.date || todayMoscowISO();
    const tm = prefillTime && /^\d{2}:\d{2}$/.test(prefillTime) ? prefillTime : '12:00';
    state.staffBook = {
      open: true,
      staffId: sid,
      date: dt,
      time: tm,
      clientName: '',
      clientPhone: '+7',
      comment: '',
      services: [],
      servicesLoading: true,
      selectedServiceIds: [],
      slots: [],
      slotsLoading: true,
      busy: false,
      reqId: newReqId('sbook'),
      error: '',
    };
    triggerHaptic('light');
    render();
    loadStaffBookCatalog(sid, dt, []);
  }

  async function submitStaffBook() {
    const sb = state.staffBook;
    if (!sb.open || sb.busy) return;
    sb.error = '';
    if (!sb.clientName || sb.clientName.trim().length < 2) {
      sb.error = 'Введите имя клиента.';
      triggerHaptic('warning');
      render();
      return;
    }
    const phDigits = String(sb.clientPhone || '').replace(/\D/g, '');
    if (phDigits.length !== 11 || (phDigits[0] !== '7' && phDigits[0] !== '8')) {
      sb.error = 'Введите корректный телефон клиента (+7 9XX XXX-XX-XX).';
      triggerHaptic('warning');
      render();
      return;
    }
    if (!sb.selectedServiceIds.length) {
      sb.error = 'Выберите хотя бы одну услугу.';
      triggerHaptic('warning');
      render();
      return;
    }
    if (!sb.date || !sb.time) {
      sb.error = 'Выберите дату и время записи.';
      triggerHaptic('warning');
      render();
      return;
    }
    sb.busy = true;
    render();
    try {
      const res = await api('schedule', {
        mode: 'staff_book',
        staff_id: Number(sb.staffId),
        date: sb.date,
        time: sb.time,
        service_ids: sb.selectedServiceIds,
        client_name: sb.clientName.trim(),
        client_phone: sb.clientPhone.trim(),
        comment: sb.comment.trim(),
        request_id: sb.reqId || newReqId('sbook'),
      });
      sb.open = false;
      showToast('Клиент ' + (res.client_name || sb.clientName.trim()) + ' записан на ' + fmtDateHuman(res.date) + ' · ' + res.time + '!');
      await loadMasterSchedule(res.date);
    } catch (err) {
      sb.busy = false;
      sb.reqId = newReqId('sbook');
      sb.error = err.message || 'Не удалось создать запись в YClients.';
      render();
    }
  }

  function openGridShiftEditorForColumn(staffId) {
    if (!state.me || (state.me.role !== 'owner' && state.me.role !== 'admin')) return;
    const ms = state.masterSchedule;
    const cols = ms.columns || [];
    const targetSid = Number(staffId) || (ms.staffFilter !== 'all' ? Number(ms.staffFilter) : Number(state.me.staff_id || 1461615));
    const admItem = (ms.adminsDay || []).find((a) => Number(a.staff_id) === targetSid);
    if (admItem) {
      if (state.me.role !== 'owner') return;
      openShiftEditor(targetSid, admItem.name || 'Администратор', {
        date: ms.date,
        is_working: Boolean(admItem.is_working),
        slots: admItem.shift_slots || [],
        bookings: [],
      });
      return;
    }
    const col = cols.find((c) => Number(c.staff_id) === targetSid);
    const cat = STAFF_CATALOG.find((x) => x.id === targetSid) || { name: 'Мастер' };
    openShiftEditor(targetSid, (col && col.master_name) || cat.name, {
      date: ms.date,
      is_working: Boolean(col && col.is_working),
      slots: (col && col.shift_slots) || [],
      bookings: ((col && col.records) || []).map((r) => ({
        record_id: r.record_id,
        time: r.time,
        end_time: r.end_time,
        client_name: r.client_name,
      })),
    });
  }

  async function openStaffAccessModal() {
    if (!state.me || state.me.role !== 'owner') return;
    state.staffAccess = {
      open: true,
      loading: true,
      items: [],
      admins: [],
      editingSid: 0,
      phoneDraft: '',
      emailDraft: '',
      adminPhoneDraft: '+7',
      adminLabelDraft: 'Виктория',
      adminRateDraft: '2500',
      adminBusy: false,
      busy: false,
      error: '',
    };
    render();
    try {
      const res = await api('shift', { mode: 'staff_access_list' });
      state.staffAccess.items = Array.isArray(res.masters) ? res.masters : [];
      state.staffAccess.admins = Array.isArray(res.admins) ? res.admins : [];
      if (state.staffAccess.admins.length) {
        const firstAdm = state.staffAccess.admins[0];
        if (firstAdm.shift_rate_rub) state.staffAccess.adminRateDraft = String(firstAdm.shift_rate_rub);
      }
    } catch (err) {
      state.staffAccess.error = err.message || 'Не удалось загрузить доступы сотрудников.';
    } finally {
      state.staffAccess.loading = false;
      render();
    }
  }

  async function saveStaffAccessItem() {
    const sa = state.staffAccess;
    if (!sa.open || !sa.editingSid || sa.busy) return;
    sa.busy = true;
    sa.error = '';
    render();
    try {
      const res = await api('shift', {
        mode: 'staff_access_save',
        staff_id: sa.editingSid,
        phone: sa.phoneDraft,
        email: sa.emailDraft,
      });
      showToast('Данные для входа мастера ' + (res.master_name || '') + ' сохранены.');
      const listRes = await api('shift', { mode: 'staff_access_list' });
      sa.items = Array.isArray(listRes.masters) ? listRes.masters : [];
      sa.admins = Array.isArray(listRes.admins) ? listRes.admins : [];
      sa.editingSid = 0;
    } catch (err) {
      sa.error = err.message || 'Не удалось сохранить контакты мастера.';
    } finally {
      sa.busy = false;
      render();
    }
  }

  async function saveAdminAccessItem() {
    const sa = state.staffAccess;
    if (!sa.open || sa.adminBusy) return;
    sa.adminBusy = true;
    sa.error = '';
    render();
    try {
      await api('shift', {
        mode: 'admin_access_save',
        phone: sa.adminPhoneDraft,
        label: sa.adminLabelDraft || 'Администратор',
        shift_rate_rub: Number(sa.adminRateDraft || 2500),
      });
      showToast('Доступ и ставка администратора сохранены.');
      const listRes = await api('shift', { mode: 'staff_access_list' });
      sa.items = Array.isArray(listRes.masters) ? listRes.masters : [];
      sa.admins = Array.isArray(listRes.admins) ? listRes.admins : [];
      sa.adminPhoneDraft = '+7';
    } catch (err) {
      sa.error = err.message || 'Не удалось сохранить администратора.';
    } finally {
      sa.adminBusy = false;
      render();
    }
  }

  async function deleteAdminAccessItem(adminId) {
    const sa = state.staffAccess;
    if (!sa.open || !adminId || sa.adminBusy) return;
    sa.adminBusy = true;
    sa.error = '';
    render();
    try {
      await api('shift', { mode: 'admin_access_delete', id: Number(adminId) });
      showToast('Доступ администратора отключён.');
      const listRes = await api('shift', { mode: 'staff_access_list' });
      sa.items = Array.isArray(listRes.masters) ? listRes.masters : [];
      sa.admins = Array.isArray(listRes.admins) ? listRes.admins : [];
    } catch (err) {
      sa.error = err.message || 'Не удалось удалить администратора.';
    } finally {
      sa.adminBusy = false;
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
      let endpoint = '';
      if ('serviceWorker' in navigator && 'PushManager' in window) {
        const reg = await navigator.serviceWorker.getRegistration('/app/');
        const sub = reg && reg.pushManager ? await reg.pushManager.getSubscription() : null;
        if (sub && sub.endpoint) {
          endpoint = sub.endpoint;
        }
      }
      const st = await api('push', { mode: 'status', endpoint });
      state.masterPush.devicesCount = Number(st.devices_count || 0);
      state.masterPush.subscribed = Boolean(st.subscribed) || (!endpoint && state.masterPush.devicesCount > 0);
    } catch (_e) {
      state.masterPush.subscribed = false;
    }
    render();
  }

  async function sendTestMasterPush() {
    if (state.masterPush.testBusy) return;
    state.masterPush.testBusy = true;
    state.masterPush.error = '';
    state.masterPush.info = '';
    render();
    try {
      const res = await api('push', { mode: 'test' });
      state.masterPush.info = 'Тестовое уведомление отправлено на ваши устройства (' + (res.sent || 1) + '). Проверьте баннер на экране телефона!';
      showToast('Тестовый Push отправлен!');
    } catch (err) {
      state.masterPush.error = err.message || 'Не удалось отправить тестовое уведомление.';
    } finally {
      state.masterPush.testBusy = false;
      render();
    }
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
      const perm = await Notification.requestPermission();
      state.masterPush.permission = perm;
      if (perm !== 'granted') {
        state.masterPush.subscribed = false;
        state.masterPush.info = 'Push-уведомления отключены. График остаётся полностью доступным.';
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
      state.masterPush.info = 'Устройство подключено: уведомления о новой записи, переносе и отмене открывают ваш график.';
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

  // ─── Руководитель: Обзор, Зарплаты, Смены ─────────────────────────────────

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

  async function loadOwnerSalaries(period, dateStr) {
    if (period) state.ownerSalaries.period = period;
    if (dateStr) state.ownerSalaries.date = dateStr;
    state.ownerSalaries.loading = true;
    state.ownerSalaries.error = '';
    render();
    try {
      const payload = { period: state.ownerSalaries.period };
      if (state.ownerSalaries.period === 'day' && state.ownerSalaries.date) {
        payload.date = state.ownerSalaries.date;
      }
      const res = await api('report', payload);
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
    if (!ed || ed.busy) return;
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
      const isMasterStaff = STAFF_CATALOG.some((s) => s.id === Number(ed.staff_id));
      const slotsCount = Array.isArray(res.available_guest_slots) ? res.available_guest_slots.length : 0;
      state.ownerShifts.editor = null;
      showToast(
        res.is_working
          ? (isMasterStaff
              ? 'Смена сохранена в YClients (свободных слотов: ' + slotsCount + ').'
              : 'Смена администратора сохранена в YClients.')
          : 'Назначен выходной — график обновлён в YClients.'
      );
      if (state.activeTab === 'schedule') {
        await loadMasterSchedule();
      }
      if (state.activeTab === 'shifts' || state.ownerShifts.data) {
        await loadOwnerShifts();
      }
      if (state.ownerSalaries.data) {
        loadOwnerSalaries();
      }
      if (state.ownerOverview.data) {
        loadOwnerOverview();
      }
    } catch (err) {
      ed.busy = false;
      ed.error = err.message || 'Не удалось сохранить смену в YClients.';
      render();
    }
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ШАПКА, СКРЫТАЯ УСТАНОВКА И ЭКРАН ВХОДА
  // ═══════════════════════════════════════════════════════════════════════════

  function renderTopbar(me) {
    const subLine = me ? 'Ставрополь' : 'Ставрополь · Лермонтова, 343';
    let rightHTML = '';
    if (me) {
      const staffPhoto = me.staff_id ? MASTER_PHOTOS_BY_ID[Number(me.staff_id)] : '';
      const cleanName = String(me.display_name || 'Гость').trim();
      const initial = (cleanName.charAt(0) || 'М').toUpperCase();
      const roleBadge =
        me.role === 'owner'
          ? '<span class="role-pill-tag">Руководитель</span>'
          : (me.role === 'master'
              ? '<span class="role-pill-tag">Мастер</span>'
              : (me.role === 'admin' ? '<span class="role-pill-tag">Админ</span>' : ''));
      const avatarInner = staffPhoto
        ? '<img src="' + esc(staffPhoto) + '" alt="" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'inline\';">' +
          '<span style="display:none;">' + esc(initial) + '</span>'
        : esc(initial);
      rightHTML =
        '<div class="topbar-right">' +
        roleBadge +
        '<button type="button" class="avatar-btn" data-act="ask-logout" title="Профиль и выход" aria-label="Профиль">' +
        avatarInner +
        '</button>' +
        '</div>';
    } else {
      rightHTML =
        '<a class="role-pill-tag" href="' + esc(MAIN_SITE_URL) + '">malesthetic.pro</a>';
    }

    return (
      '<header class="app-topbar">' +
      '<div class="brand-lockup">' +
      '<span class="brand-logo-tile">' + monogramSVG('#141414', 20) + '</span>' +
      '<div class="brand-titles">' +
      '<div class="brand-title">Мужская Эстетика</div>' +
      '<div class="brand-city">' + esc(subLine) + '</div>' +
      '</div>' +
      '</div>' +
      rightHTML +
      '</header>'
    );
  }

  function renderInstallGate() {
    let isTgReturn = false;
    try {
      isTgReturn = new URLSearchParams(window.location.search).get('tg_return') === '1';
    } catch (_e) {}

    if (isTgReturn) {
      try { window.close(); } catch (_e) {}
      return (
        '<div class="app-shell">' +
        renderTopbar(null) +
        '<main class="screen-scroll no-nav">' +
        '<div class="gate-wrap">' +
        '<div>' +
        '<div style="text-align:center;margin:12px 0 18px;">' +
        '<div class="gate-monogram-tile">' + monogramSVG('#141414', 32) + '</div>' +
        '<p class="eyebrow">Авторизация подтверждена</p>' +
        '</div>' +
        '<div class="atile strong card-accent-border" style="text-align:center;">' +
        '<h2 class="page-title" style="margin-bottom:8px;">Вход выполнен</h2>' +
        '<p style="font-size:13.5px;color:var(--ink-dim);margin:0 0 14px;line-height:1.5;">Приложение «Мужская Эстетика» на вашем телефоне уже открыло профиль. Нажмите <strong>«◀ М. Эстетика»</strong> в левом верхнем углу экрана или кнопку <strong>«Готово»</strong>.</p>' +
        '</div>' +
        '</div>' +
        '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · ул. Лермонтова, 343</div>' +
        '</div>' +
        '</main>' +
        '</div>'
      );
    }

    const platform = state.installPlatform;
    let bodyHTML = '';

    if (platform === 'android') {
      const hasPrompt = Boolean(window.__clubDeferredPrompt);
      bodyHTML =
        '<div class="atile strong card-accent-border">' +
        '<p class="eyebrow">Android · Установка приложения</p>' +
        '<h2 class="page-title" style="margin-top:8px;">На главный экран</h2>' +
        (hasPrompt
          ? '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 16px;">Добавьте «Мужскую Эстетику» на экран телефона, чтобы открыть вход через @malesthetic_bot.</p>' +
            '<button type="button" class="hero-cta-pill" data-act="android-install">Установить приложение <span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></button>'
          : '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 10px;">Установите приложение через меню браузера и откройте его с иконки:</p>' +
            '<div class="install-steps">' +
            '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Откройте меню браузера <strong>⋮</strong> в правом верхнем углу экрана.</div></div>' +
            '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите <strong>«Установить приложение»</strong> или <strong>«Добавить на гл. экран»</strong>.</div></div>' +
            '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Откройте «Мужскую Эстетику» с новой иконки <strong>|M|</strong>.</div></div>' +
            '</div>') +
        '</div>';
    } else if (platform === 'ios') {
      bodyHTML =
        '<div class="atile strong card-accent-border">' +
        '<p class="eyebrow">iPhone и iPad · Safari</p>' +
        '<h2 class="page-title" style="margin-top:8px;">На экран «Домой»</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0;">Добавьте приложение на экран «Домой», чтобы оно открывалось на весь экран:</p>' +
        '<div class="install-steps">' +
        '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Нажмите кнопку <strong>«Поделиться»</strong> в нижней панели Safari.</div></div>' +
        '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите пункт <strong>«На экран «Домой»»</strong>.</div></div>' +
        '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Нажмите <strong>«Добавить»</strong> и откройте приложение с иконки <strong>|M|</strong>.</div></div>' +
        '</div>' +
        '</div>';
    } else {
      const qrSvg = window.ClubQR
        ? window.ClubQR.toSVG(APP_URL, { size: 176, dark: '#181818', light: '#FFFFFF', margin: 2 })
        : '';
      bodyHTML =
        '<div class="atile strong qr-box">' +
        '<p class="eyebrow">Мобильное приложение</p>' +
        '<h2 class="page-title" style="margin:8px 0;">Откройте на телефоне</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);max-width:320px;margin:0;">Наведите камеру смартфона на QR-код, чтобы установить «Мужскую Эстетику» на iPhone или Android.</p>' +
        '<div class="qr-frame">' + qrSvg + '</div>' +
        '<div class="qr-url">' + esc(APP_URL) + '</div>' +
        '</div>';
    }

    return (
      '<div class="app-shell">' +
      renderTopbar(null) +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' +
      '<div style="text-align:center;margin:6px 0 18px;">' +
      '<div class="gate-monogram-tile">' + monogramSVG('#141414', 32) + '</div>' +
      '<p class="eyebrow">Барбершоп · Ставрополь</p>' +
      '<p style="font-size:13px;color:var(--ink-dim);max-width:330px;margin:8px auto 0;">Онлайн-запись к мастеру за минуту, карта постоянного гостя и AI-ассистент MAYA.</p>' +
      '</div>' +
      bodyHTML +
      '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · ул. Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  function renderYandexBadgeHTML() {
    return '<span style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;background:#141414;color:#DFFF00;font-weight:700;font-size:13px;line-height:1;flex-shrink:0;">Я</span>';
  }

  function renderTelegramIconHTML() {
    return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;" aria-hidden="true"><path d="M21.5 4.5L2.8 11.7c-.8.3-.8 1.4.1 1.7l4.7 1.5 1.8 5.5c.3.8 1.3 1 1.9.4l2.7-2.7 4.8 3.5c.7.5 1.7.1 1.9-.8L22.9 5.8c.2-.9-.6-1.6-1.4-1.3z"/><path d="M8.3 14.9l9.8-7.4"/></svg>';
  }

  function renderOAuthReturnBridge() {
    let box = '';
    if (state.oauthReturnStatus === 'verifying') {
      box =
        '<div class="hero-window-card">' +
        '<p class="eyebrow"><span class="awaiting-pulse-dot"></span>Авторизация</p>' +
        '<div class="hero-window-title" style="font-size:26px;">Завершаем вход…</div>' +
        '<p class="hero-window-sub">Синхронизируем ваш профиль и карту клиента YClients.</p>' +
        '</div>';
    } else if (state.oauthReturnStatus === 'done') {
      box =
        '<div class="hero-window-card">' +
        '<p class="eyebrow">Вход подтверждён</p>' +
        '<div class="hero-window-title" style="font-size:26px;">Готово — вернитесь в приложение</div>' +
        '<p class="hero-window-sub">Нажмите кнопку <strong>«Готово»</strong> (или закройте это окно в верхнем углу) — ваш кабинет в приложении «Мужская Эстетика» уже открыт.</p>' +
        '</div>';
    } else {
      box =
        '<div class="hero-window-card">' +
        '<p class="eyebrow">Не удалось войти</p>' +
        '<div class="hero-window-title" style="font-size:24px;">Повторите попытку</div>' +
        '<p class="hero-window-sub">' + esc(state.oauthReturnError || 'Закройте окно и попробуйте войти снова.') + '</p>' +
        '</div>';
    }
    return (
      '<div class="app-shell">' +
      renderTopbar(null) +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' + box + '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · Ставрополь, ул. Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  function renderAuthButtonsStack() {
    return (
      '<button type="button" class="hero-cta-pill" data-act="start-yandex-login" style="margin-bottom:10px;gap:10px;" ' + (state.loginBusy ? 'disabled' : '') + '>' +
      renderYandexBadgeHTML() +
      '<span>' + (state.loginBusy ? 'Открываем…' : 'Войти через Яндекс ID') + '</span>' +
      '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
      '</button>' +
      '<div style="display:flex;align-items:center;gap:10px;margin:2px 4px 10px;">' +
      '<span style="flex:1;height:1px;background:var(--line-strong);"></span>' +
      '<span class="mono" style="font-size:9.5px;letter-spacing:0.18em;color:var(--ink-dim);text-transform:uppercase;">или</span>' +
      '<span style="flex:1;height:1px;background:var(--line-strong);"></span>' +
      '</div>' +
      '<button type="button" class="btn btn-primary btn-full" data-act="start-tg-oauth" style="min-height:50px;border-radius:999px;gap:9px;" ' + (state.loginBusy ? 'disabled' : '') + '>' +
      renderTelegramIconHTML() +
      '<span>Войти через Telegram</span>' +
      '</button>'
    );
  }

  function renderAuthLookbookCollage() {
    const activeFilter = state.authLookbookFilter || 'all';
    const matching = activeFilter === 'all'
      ? AUTH_LOOKBOOK_CUTS.slice()
      : AUTH_LOOKBOOK_CUTS.filter((c) => c.style === activeFilter);
    const rest = activeFilter === 'all'
      ? []
      : AUTH_LOOKBOOK_CUTS.filter((c) => c.style !== activeFilter);
    const orderedPool = matching.concat(rest);

    let hero = orderedPool.find((c) => c.id === state.authLookbookHeroId);
    if (!hero || (activeFilter !== 'all' && hero.style !== activeFilter)) {
      hero = orderedPool[0];
      state.authLookbookHeroId = hero.id;
    }

    const heroIdxInAll = Math.max(0, AUTH_LOOKBOOK_CUTS.findIndex((c) => c.id === hero.id));
    const rotated = AUTH_LOOKBOOK_CUTS.slice(heroIdxInAll + 1).concat(AUTH_LOOKBOOK_CUTS.slice(0, heroIdxInAll));
    const prioritizedTiles = (activeFilter === 'all'
      ? rotated
      : rotated.filter((c) => c.style === activeFilter).concat(rotated.filter((c) => c.style !== activeFilter))
    ).slice(0, 4);

    const pillsHTML = AUTH_LOOKBOOK_FILTERS.map((f) => (
      '<button type="button" class="auth-cut-pill ' + (activeFilter === f.key ? 'active' : '') + '" data-act="filter-auth-cuts" data-cut-filter="' + esc(f.key) + '">' +
      esc(f.label) +
      '</button>'
    )).join('');

    const tilts = ['tilt-a', 'tilt-b', 'tilt-c', 'tilt-d'];
    const tileBtn = (cut, idx) => {
      if (!cut) return '';
      return (
        '<button type="button" class="cuts-tile-frame ' + tilts[idx] + '" data-act="pick-auth-cut" data-cid="' + esc(cut.id) + '" aria-label="' + esc(cut.shape + ', ' + cut.transition) + '">' +
        '<img src="' + esc(cut.src) + '" alt="' + esc(cut.shape) + '" style="object-position:' + esc(cut.pos) + ';" decoding="async">' +
        '<span class="cuts-tile-num">' + esc(cut.num) + '</span>' +
        '</button>'
      );
    };

    return (
      '<section class="auth-cuts-showcase" aria-label="Дизайны стрижек Мужской Эстетики">' +
      '<div class="auth-cuts-head">' +
      '<span class="auth-cuts-kicker"><span class="auth-cuts-plus">+</span>Дизайны</span>' +
      '<div class="auth-cuts-filters">' + pillsHTML + '</div>' +
      '</div>' +
      '<div class="cuts-collage-stage">' +
      '<span class="cuts-collage-cross tl" aria-hidden="true"></span>' +
      '<span class="cuts-collage-cross br" aria-hidden="true"></span>' +
      '<button type="button" class="cuts-hero-frame" data-act="shuffle-auth-cuts" aria-label="Следующий дизайн стрижки">' +
      '<img src="' + esc(hero.src) + '" alt="' + esc(hero.shape + ', ' + hero.transition) + '" style="object-position:' + esc(hero.pos) + ';" decoding="async">' +
      '<span class="cuts-hero-scrim" aria-hidden="true"></span>' +
      '<span class="cuts-hero-badge"><span class="cuts-hero-dot"></span>' + esc(hero.num + ' · ' + hero.style) + '</span>' +
      '<span class="cuts-hero-caption">' +
      '<div class="cuts-hero-title">' + esc(hero.shape) + '</div>' +
      '<div class="cuts-hero-sub">' + esc(hero.transition) + '</div>' +
      '</span>' +
      '</button>' +
      '<div class="cuts-mosaic-col">' +
      '<div class="cuts-mosaic-row row-top">' +
      tileBtn(prioritizedTiles[0], 0) +
      tileBtn(prioritizedTiles[1], 1) +
      '</div>' +
      '<div class="cuts-mosaic-row row-bot">' +
      tileBtn(prioritizedTiles[2], 2) +
      tileBtn(prioritizedTiles[3], 3) +
      '</div>' +
      '</div>' +
      '<button type="button" class="cuts-collage-seal" data-act="shuffle-auth-cuts" title="Листать дизайны стрижек" aria-label="Листать дизайны">' +
      monogramSVG('#DFFF00', 17) +
      '</button>' +
      '</div>' +
      '<div class="cuts-spec-strip">' +
      '<div class="cuts-spec-main"><span class="cuts-spec-dot"></span><span>' + esc(hero.num + '/30 · ' + hero.shape + ' — ' + hero.transition) + '</span></div>' +
      '<span class="cuts-spec-hint">Нажмите фото</span>' +
      '</div>' +
      '</section>'
    );
  }

  function renderAuthScreen() {
    let content = '';
    const isYa = state.loginProvider === 'yandex';
    const isTgWeb = state.loginProvider === 'tg_oauth';
    const openLink = state.loginDeepLink || state.loginTgLink || APP_URL;
    const showCollage = state.authStatus !== 'checking' && state.authStatus !== 'polling' && state.authStatus !== 'error';
    if (state.authStatus === 'checking') {
      content =
        '<div class="state-box">' +
        '<p class="state-title">Проверяем сессию…</p>' +
        '<p class="state-desc">Подключаемся к «Мужской Эстетике».</p>' +
        '</div>';
    } else if (state.authStatus === 'polling') {
      const waitPhone = Boolean(state.loginAwaitingPhone);
      const provTitle = isYa
        ? 'Подтвердите вход в Яндекс ID'
        : (waitPhone ? 'Поделитесь номером' : 'Подтвердите вход в Telegram');
      const provSub = isYa
        ? 'Выберите свой аккаунт на странице <strong>Яндекс ID</strong> — приложение автоматически получит ваш номер телефона, синхронизирует карту YClients и откроет кабинет без VPN.'
        : (isTgWeb
          ? 'Нажмите <strong>«Принять»</strong> в окне авторизации Telegram (без перехода в чат с ботом) — ваш кабинет откроется автоматически.'
          : 'Подтвердите вход — кабинет откроется автоматически.');
      const reopenLabel = isYa ? 'Открыть Яндекс ID' : 'Открыть окно входа Telegram';
      content =
        '<div class="hero-window-card">' +
        '<p class="eyebrow"><span class="awaiting-pulse-dot"></span>Ожидание подтверждения</p>' +
        '<div class="hero-window-title" style="font-size:25px;">' + provTitle + '</div>' +
        '<p class="hero-window-sub">' + provSub + '</p>' +
        '<a class="hero-cta-pill" href="' + esc(openLink) + '" style="margin-bottom:9px;">' + reopenLabel + ' <span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></a>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="poll-now" style="margin-bottom:8px;">Я подтвердил — проверить</button>' +
        '<button type="button" class="btn btn-outline btn-full btn-sm" data-act="cancel-login">Выбрать другой способ</button>' +
        '</div>';
    } else if (state.authStatus === 'expired') {
      content =
        '<div class="hero-window-card" style="margin-bottom:8px;">' +
        '<p class="eyebrow">Время ожидания истекло</p>' +
        '<div class="hero-window-title" style="font-size:26px;">Повторите вход</div>' +
        '<p class="hero-window-sub">Выберите удобный способ входа. Яндекс ID работает без VPN и сразу определяет ваш номер.</p>' +
        renderAuthButtonsStack() +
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
        '<div class="hero-window-card" style="margin-bottom:8px;">' +
        '<p class="eyebrow">Быстрый вход · Без SMS</p>' +
        '<div class="hero-window-title" style="font-size:28px;">Добро пожаловать</div>' +
        '<p class="hero-window-sub">Войдите в 1 касание через <strong>Яндекс ID</strong> (работает без VPN и сразу определяет ваш номер и карту YClients) или через авторизацию Telegram.</p>' +
        renderAuthButtonsStack() +
        '</div>';
    }

    return (
      '<div class="app-shell">' +
      renderTopbar(null) +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' + content + '</div>' +
      (showCollage ? renderAuthLookbookCollage() : '') +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · Ставрополь, ул. Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ЕДИНЫЙ ГЛАВНЫЙ ЭКРАН (по эталонному скриншоту) + ЗАПИСЬ В 3 НАЖАТИЯ
  // ═══════════════════════════════════════════════════════════════════════════

  function renderPhoneLinkBanner() {
    if (!state.me || state.me.phone_linked) return '';
    return (
      '<div class="banner banner-accent" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
      '<div style="min-width:0;">' +
      '<div style="font-weight:600;font-size:12.5px;">Определите ваш номер телефона</div>' +
      '<div style="color:var(--ink-dim);font-size:11.5px;margin-top:2px;">В 1 касание для записи через MAYA и синхронизации с YClients.</div>' +
      '</div>' +
      '<button type="button" class="btn btn-primary btn-sm" style="flex-shrink:0;" data-act="open-link-phone">Подтвердить</button>' +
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

  function findUsualMaster() {
    const cd = state.card.data;
    const masters = state.booking.masters || [];
    if (!masters.length) return null;
    if (cd) {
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
    }
    if (state.me && state.me.staff_id) {
      const selfM = masters.find((x) => Number(x.id) === Number(state.me.staff_id));
      if (selfM) return selfM;
    }
    return null;
  }

  function renderUpcomingVisitCard(v, idx) {
    const svcs = (v.services || []).map((s) => s.title).join(', ');
    const photoUrl = v.master_photo || MASTER_PHOTOS_BY_ID[Number(v.staff_id)] || '';
    return (
      '<div class="atile ' + (idx === 0 ? 'strong card-accent-border' : '') + '">' +
      '<div class="visit-card-head">' +
      '<div>' +
      '<p class="eyebrow">Ваш ближайший визит</p>' +
      '<div class="visit-datetime">' + esc(fmtDateHuman(v.date)) + ' · ' + esc(v.time) + '</div>' +
      '</div>' +
      '<div class="visit-cost">' + esc(fmtRub(v.total_cost)) + '</div>' +
      '</div>' +
      '<div class="visit-master-row">' +
      renderMasterAvatar(photoUrl, v.master_initials, v.master_name) +
      '<div style="min-width:0;">' +
      '<div style="font-weight:600;font-size:14px;">' + esc(v.master_name) + '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);">' + esc(v.master_rank || 'Мастер') + '</div>' +
      '</div>' +
      '</div>' +
      (svcs ? '<div class="visit-services">' + esc(svcs) + '</div>' : '') +
      '<div class="visit-actions">' +
      '<button type="button" class="btn btn-surface btn-sm" data-act="start-move" data-rid="' + esc(v.record_id) + '">Перенести</button>' +
      '<button type="button" class="btn btn-danger btn-sm" data-act="ask-cancel" data-rid="' + esc(v.record_id) + '">Отменить</button>' +
      '</div>' +
      '</div>'
    );
  }

  function renderMasterListCards(b, usualId) {
    if (b.mastersLoading) {
      return '<div class="state-box"><p class="state-title">Загружаем мастеров…</p></div>';
    }
    if (b.mastersError) {
      return (
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка загрузки</p>' +
        '<p class="state-desc">' + esc(b.mastersError) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-masters">Повторить</button>' +
        '</div>'
      );
    }
    let out = '<div class="master-list">';
    for (const m of b.masters) {
      const mid = Number(m.id);
      const isSel = b.selectedMaster && Number(b.selectedMaster.id) === mid;
      const isUsual = usualId && Number(usualId) === mid;
      const photoUrl = m.photo || MASTER_PHOTOS_BY_ID[mid] || '';
      out +=
        '<button type="button" class="master-card ' + (isSel ? 'selected' : '') + '" data-act="pick-master" data-mid="' + esc(m.id) + '">' +
        renderMasterAvatar(photoUrl, m.initials, m.name) +
        '<div class="master-info">' +
        '<div class="master-name">' + esc(m.name) + (isUsual ? ' <span class="master-usual-tag">· ваш мастер</span>' : '') + '</div>' +
        '<div class="master-rank">' + esc(m.rank) + ' · рейтинг 5.0</div>' +
        '</div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>';
    }
    out += '</div>';
    return out;
  }

  function renderMonthlyCalendarCard(b) {
    const availSet = new Set(b.dates || []);
    const ym = /^\d{4}-\d{2}$/.test(b.calendarMonth || '')
      ? b.calendarMonth
      : ((b.selectedDate || todayMoscowISO()).slice(0, 7));
    const parts = ym.split('-');
    const year = Number(parts[0]);
    const monthIdx = Number(parts[1]) - 1;
    const firstDay = new Date(year, monthIdx, 1);
    const daysInMonth = new Date(year, monthIdx + 1, 0).getDate();
    const startOffset = (firstDay.getDay() + 6) % 7;

    let cells = '';
    for (let i = 0; i < startOffset; i++) {
      cells += '<span class="calendar-day" aria-hidden="true"></span>';
    }
    for (let day = 1; day <= daysInMonth; day++) {
      const iso = year + '-' + String(monthIdx + 1).padStart(2, '0') + '-' + String(day).padStart(2, '0');
      const isSel = iso === b.selectedDate;
      const isAvail = availSet.has(iso);
      if (isAvail) {
        cells +=
          '<button type="button" class="calendar-day avail ' + (isSel ? 'selected' : '') + '" data-act="pick-date" data-date="' + esc(iso) + '">' +
          day +
          '</button>';
      } else {
        cells += '<span class="calendar-day">' + day + '</span>';
      }
    }

    return (
      '<div class="calendar-card">' +
      '<div class="calendar-nav">' +
      '<button type="button" class="calendar-nav-btn" data-act="cal-month" data-delta="-1" aria-label="Предыдущий месяц">‹</button>' +
      '<div class="calendar-month-title">' + esc(RU_MONTHS_FULL[monthIdx] + ' ' + year) + '</div>' +
      '<button type="button" class="calendar-nav-btn" data-act="cal-month" data-delta="1" aria-label="Следующий месяц">›</button>' +
      '</div>' +
      '<div class="calendar-weekdays">' +
      RU_CAL_HEAD.map((w) => '<span class="calendar-wd">' + w + '</span>').join('') +
      '</div>' +
      '<div class="calendar-days">' + cells + '</div>' +
      '</div>'
    );
  }

  function renderBookingWizard(b) {
    let html = '';
    const usual = findUsualMaster();

    if (!b.rescheduleRecord && b.step <= 3) {
      const s = b.step;
      html +=
        '<div class="booking-breadcrumb">' +
        '<button type="button" class="booking-crumb ' + (s === 1 ? 'active' : 'done') + '" data-act="book-step" data-step="1">01 Мастер</button>' +
        '<span class="booking-crumb">›</span>' +
        '<button type="button" class="booking-crumb ' + (s === 2 ? 'active' : (s > 2 ? 'done' : '')) + '" data-act="book-step" data-step="2" ' + (!b.selectedMaster ? 'disabled' : '') + '>02 Услуга</button>' +
        '<span class="booking-crumb">›</span>' +
        '<span class="booking-crumb ' + (s === 3 ? 'active' : '') + '">03 Время</span>' +
        '</div>';
    }

    if (b.step === 1 && !b.rescheduleRecord) {
      html +=
        '<div class="book-head">' +
        '<button type="button" class="book-back-circle" data-act="close-book-wizard" aria-label="На главную">←</button>' +
        '<div class="book-head-main">' +
        '<div class="book-head-lbl">Онлайн-запись · 3 нажатия</div>' +
        '<div class="book-head-val">Выберите мастера</div>' +
        '</div>' +
        '</div>' +
        renderMasterListCards(b, usual && usual.id);
      return html;
    }

    if (b.step === 2 && !b.rescheduleRecord) {
      const m = b.selectedMaster || {};
      const mPhoto = m.photo || MASTER_PHOTOS_BY_ID[Number(m.id)] || '';
      html +=
        '<div class="book-head">' +
        '<button type="button" class="book-back-circle" data-act="book-back" data-to="1" aria-label="Назад к мастерам">←</button>' +
        renderMasterAvatar(mPhoto, m.initials, m.name) +
        '<div class="book-head-main">' +
        '<div class="book-head-lbl">' + esc(m.rank || 'Мастер') + '</div>' +
        '<div class="book-head-val">' + esc(m.name || '') + '</div>' +
        '</div>' +
        '<button type="button" class="back-btn" data-act="toggle-multi">' +
        (b.multiMode ? '✓ Несколько' : '+ Несколько') +
        '</button>' +
        '</div>' +
        '<div class="chip-row">' +
        SERVICE_CATEGORIES.map((cat) =>
          '<button type="button" class="service-pill-chip ' + (b.serviceCategory === cat.key ? 'active' : '') + '" data-act="filter-svc-cat" data-cat="' + esc(cat.key) + '">' +
          esc(cat.label) +
          '</button>'
        ).join('') +
        '</div>';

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
            '<button type="button" class="hero-cta-pill" data-act="proceed-multi">Выбрать время · ' +
            esc(selSvcs.length) + ' усл. · ' + esc(fmtRub(sum)) + ' <span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
            '</button></div>';
        }
      }
      return html;
    }

    if (b.step === 3) {
      const m = b.selectedMaster || {};
      const chosenSvcs = b.rescheduleRecord
        ? (b.rescheduleRecord.services || [])
        : b.services.filter((s) => b.selectedServiceIds.includes(Number(s.id)));
      const sumCost = b.rescheduleRecord
        ? b.rescheduleRecord.total_cost
        : chosenSvcs.reduce((a, x) => a + Number(x.price_min || 0), 0);

      html +=
        '<div class="book-head">' +
        (b.rescheduleRecord
          ? '<button type="button" class="book-back-circle" data-act="cancel-reschedule" aria-label="Отменить перенос">←</button>'
          : '<button type="button" class="book-back-circle" data-act="book-back" data-to="2" aria-label="Назад к услугам">←</button>') +
        '<div class="book-head-main">' +
        '<div class="book-head-lbl">' + esc(b.rescheduleRecord ? ('Перенос записи #' + b.rescheduleRecord.record_id) : (m.name || 'Выбор времени')) + '</div>' +
        '<div class="book-head-val">' + esc(chosenSvcs.map((s) => s.title).join(', ') || (m.name || '')) + '</div>' +
        '</div>' +
        '<span class="mono" style="font-size:13.5px;font-weight:600;">' + esc(fmtRub(sumCost)) + '</span>' +
        '</div>';

      if (b.rescheduleRecord) {
        html +=
          '<div class="banner banner-accent">' +
          'Мастер <strong>' + esc(b.rescheduleRecord.master_name) + '</strong>, состав услуг и фактическая стоимость со скидкой сохраняются.' +
          '</div>';
      }

      html +=
        '<div class="instant-book-notice">' +
        '<span class="instant-book-dot"></span>' +
        '<span>' +
        (b.rescheduleRecord
          ? 'Нажатие на свободный слот сразу переносит вашу запись'
          : 'Нажатие на свободный слот сразу оформляет запись') +
        '</span>' +
        '</div>';

      if (b.dates.length > 0) {
        html +=
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">' +
          '<span class="section-label">Дата · ' + esc(fmtDateHuman(b.selectedDate)) + '</span>' +
          '<button type="button" class="back-btn" data-act="toggle-calendar">' + (b.calendarOpen ? 'Скрыть календарь' : 'Календарь') + '</button>' +
          '</div>' +
          '<div class="date-strip">';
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
        if (b.calendarOpen) {
          html += renderMonthlyCalendarCard(b);
        }
      }

      if (b.slotsError) {
        html += '<div class="banner banner-error">' + esc(b.slotsError) + '</div>';
      }

      if (b.slotsLoading) {
        html += '<div class="state-box"><p class="state-title">Загружаем свободные окна по графику мастера…</p></div>';
      } else if (!b.dates.length) {
        html +=
          '<div class="state-box">' +
          '<p class="state-title">Свободных дат в ближайшие 30 дней нет</p>' +
          '<p class="state-desc">Выберите другого мастера или спросите ассистента MAYA в чате.</p>' +
          '</div>';
      } else if (!b.slots.length) {
        html +=
          '<div class="state-box">' +
          '<p class="state-title">На ' + esc(fmtDateHuman(b.selectedDate)) + ' свободных окон нет</p>' +
          '<p class="state-desc">Выберите другую дату выше.</p>' +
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
      return html;
    }

    if (b.step === 4 && b.confirmedVisit) {
      const cv = b.confirmedVisit;
      return (
        '<div class="atile strong card-accent-border">' +
        '<div class="confirm-celebration">' +
        '<div class="confirm-check-circle">' + navIconSVG('check') + '</div>' +
        '<p class="eyebrow">' + (cv.kind === 'moved' ? 'Перенос выполнен' : 'Запись подтверждена') + '</p>' +
        '<h2 class="page-title" style="margin-bottom:4px;">Ждём вас в салоне</h2>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Дата и время</span><span class="mono">' + esc(fmtDateHuman(cv.date)) + ' · ' + esc(cv.time) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Мастер</span><span>' + esc(cv.master_name) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги</span><span>' + esc(cv.services_label) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Стоимость</span><span class="mono">' + esc(fmtRub(cv.total_cost)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Адрес</span><span>Ставрополь, ул. Лермонтова, 343</span></div>' +
        '<div style="display:flex;gap:8px;margin-top:14px;">' +
        '<button type="button" class="btn btn-primary" style="flex:1;" data-act="go-tab" data-tab="records">Мои записи</button>' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="new-booking">На главную</button>' +
        '</div>' +
        '</div>'
      );
    }

    return html;
  }

  function renderUnifiedHomeTab() {
    const b = state.booking;
    const cd = state.card.data;
    const upcoming = (cd && cd.upcoming) || [];
    const role = (state.me && state.me.role) || 'guest';
    let html = renderPhoneLinkBanner();

    if (b.wizardOpen || b.step > 1 || b.rescheduleRecord) {
      return html + renderBookingWizard(b);
    }

    // 1. Карточка «БЛИЖАЙШЕЕ ОКНО» с капсулой «ЗАПИСАТЬСЯ →» (в точности по эталонному скрину)
    const windowTitle = b.nearestLabel || 'Сегодня, 10:00–21:00';
    html +=
      '<div class="hero-window-card">' +
      '<p class="eyebrow">Ближайшее окно</p>' +
      '<div class="hero-window-title">' + esc(windowTitle) + '</div>' +
      '<p class="hero-window-sub">Онлайн-запись за минуту</p>' +
      '<button type="button" class="hero-cta-pill" data-act="open-book-wizard">' +
      '<span>Записаться</span>' +
      '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
      '</button>' +
      '</div>';

    // Если есть предстоящая запись — сразу показываем под карточкой записи
    if (upcoming.length > 0) {
      html += renderUpcomingVisitCard(upcoming[0], 0);
    }

    // 2. Пилюли «УСЛУГИ» (Стрижка / Борода / Уход / Камуфляж)
    html +=
      '<div class="section-head-row" style="margin-top:6px;">' +
      '<span class="section-label">Услуги</span>' +
      '</div>' +
      '<div class="chip-row">';
    for (const ch of HOME_SERVICE_CHIPS) {
      html +=
        '<button type="button" class="service-pill-chip" data-act="home-service-chip" data-cat="' + esc(ch.key) + '">' +
        esc(ch.label) +
        '</button>';
    }
    html += '</div>';

    // 3. Карточка «Ваш мастер» + разворот всех 5 мастеров для записи в 3 нажатия
    const usual = findUsualMaster();
    if (usual && !b.showAllMastersOnHome) {
      const uPhoto = usual.photo || MASTER_PHOTOS_BY_ID[Number(usual.id)] || '';
      html +=
        '<button type="button" class="master-card" data-act="pick-master" data-mid="' + esc(usual.id) + '">' +
        renderMasterAvatar(uPhoto, usual.initials, usual.name) +
        '<div class="master-info">' +
        '<div class="master-name">' + esc(usual.name) + ' <span class="master-usual-tag">· ваш мастер</span></div>' +
        '<div class="master-rank">Постоянный мастер · рейтинг 5.0</div>' +
        '</div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>' +
        '<div style="display:flex;justify-content:flex-end;margin:6px 4px 2px;">' +
        '<button type="button" class="section-action" data-act="toggle-home-masters">Все мастера (5) →</button>' +
        '</div>';
    } else {
      html +=
        '<div class="section-head-row" style="margin-top:6px;">' +
        '<span class="section-label">Команда мастеров</span>' +
        (usual
          ? '<button type="button" class="section-action" data-act="toggle-home-masters">Свернуть</button>'
          : '<span class="section-action">5 мастеров</span>') +
        '</div>' +
        renderMasterListCards(b, usual && usual.id);
    }

    // 4. Полоса бонусов и кэшбэка 5% (в точности по эталонному скрину)
    const bal = Math.max(0, Math.round(Number((cd && cd.loyalty && cd.loyalty.balance) || 0)));
    const rate = Number((cd && cd.loyalty && cd.loyalty.rate_pct) || 5);
    const pct = bal > 0 ? Math.max(10, Math.min(100, Math.round((bal / 2000) * 100))) : 12;
    html +=
      '<button type="button" class="home-loyalty-row" data-act="go-tab" data-tab="card">' +
      '<span class="home-loyalty-track"><span class="home-loyalty-fill" style="width:' + pct + '%;"></span></span>' +
      '<span class="home-loyalty-text">' + esc(fmtRub(bal)) + ' · кэшбэк ' + esc(rate) + '%</span>' +
      '</button>';

    // 5. Ряд из 4 контурных быстрых карточек (Кабинет / Магазин / Друзья / Контакты — как на эталонном скрине)
    const cabinetTargetTab = (role === 'master' || role === 'owner' || role === 'admin') ? 'schedule' : 'card';
    html +=
      '<div class="quick-4-grid">' +
      '<button type="button" class="quick-4-tile" data-act="go-tab" data-tab="' + esc(cabinetTargetTab) + '">' +
      navIconSVG('user') +
      '<span class="quick-4-label">Кабинет</span>' +
      '</button>' +
      '<button type="button" class="quick-4-tile" data-act="open-shop">' +
      navIconSVG('bag') +
      '<span class="quick-4-label">Магазин</span>' +
      '</button>' +
      '<button type="button" class="quick-4-tile" data-act="open-friends">' +
      navIconSVG('gift') +
      '<span class="quick-4-label">Друзья</span>' +
      '</button>' +
      '<button type="button" class="quick-4-tile" data-act="open-contacts">' +
      navIconSVG('pin') +
      '<span class="quick-4-label">Контакты</span>' +
      '</button>' +
      '</div>';

    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ВКЛАДКА «ЗАПИСИ» (предстоящие визиты, перенос, отмена, история и повтор)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderRecordsTab() {
    const role = (state.me && state.me.role) || 'guest';
    let html = renderPhoneLinkBanner();

    if (role === 'master' || role === 'owner' || role === 'admin') {
      html +=
        '<div class="atile" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
        '<div>' +
        '<p class="eyebrow">' + ((role === 'owner' || role === 'admin') ? 'Журнал салона · 5 мастеров' : 'Рабочая смена') + '</p>' +
        '<div style="font-weight:600;font-size:13.5px;margin-top:2px;">Сетка расписания YClients</div>' +
        '</div>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="schedule">Открыть график →</button>' +
        '</div>';
    }

    if (state.card.loading && !state.card.data) {
      return html + '<div class="state-box"><p class="state-title">Загружаем ваши записи…</p></div>';
    }
    if (state.card.error && !state.card.data) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка загрузки записей</p>' +
        '<p class="state-desc">' + esc(state.card.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-card">Повторить</button>' +
        '</div>'
      );
    }

    const d = state.card.data || {};
    const upcoming = d.upcoming || [];
    const history = d.history || [];

    html +=
      '<div class="section-head-row">' +
      '<h3 class="section-label">Предстоящие визиты</h3>' +
      '<span class="section-rule"></span>' +
      '<button type="button" class="section-action" data-act="start-book-from-records">+ Записаться</button>' +
      '</div>';

    if (!upcoming.length) {
      html +=
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
        '<span style="color:var(--ink-dim);font-size:13px;">Активных записей пока нет</span>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="start-book-from-records">Записаться</button>' +
        '</div>';
    } else {
      upcoming.forEach((v, idx) => {
        html += renderUpcomingVisitCard(v, idx);
      });
    }

    html +=
      '<div class="section-head-row" style="margin-top:14px;">' +
      '<h3 class="section-label">История посещений</h3>' +
      '<span class="section-rule"></span>' +
      '<span class="section-action">' + esc(history.length) + ' зап.</span>' +
      '</div>';

    if (!history.length) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">История посещений появится после первого визита в салон.</div>';
    } else {
      for (const h of history) {
        const svcs = (h.services || []).map((s) => s.title).join(', ');
        const stBadge =
          h.status === 'cancelled'
            ? '<span class="badge" style="color:var(--danger);border-color:var(--danger-border);">Отменён</span>'
            : (h.status === 'completed' ? '<span class="badge badge-ok">Завершён</span>' : '<span class="badge">Архив</span>');
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span class="mono" style="font-size:11.5px;color:var(--ink-dim);">' + esc(fmtDateHuman(h.date)) + ' · ' + esc(h.time) + '</span>' +
          stBadge +
          '</div>' +
          '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
          '<span style="font-weight:600;">' + esc(h.master_name) + '</span>' +
          '<span class="mono" style="font-size:13px;">' + esc(fmtRub(h.total_cost)) + '</span>' +
          '</div>' +
          (svcs ? '<div style="font-size:12px;color:var(--ink-dim);margin-bottom:10px;">' + esc(svcs) + '</div>' : '') +
          (h.can_repeat
            ? '<button type="button" class="btn btn-outline btn-sm btn-full" data-act="repeat-visit" data-rid="' + esc(h.record_id) + '">Повторить визит</button>'
            : '') +
          '</div>';
      }
    }
    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  МОЯ КАРТА И МАГАЗИН ЮKASSA (доступны всем ролям в едином приложении)
  // ═══════════════════════════════════════════════════════════════════════════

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
      return html + '<div class="state-box"><p class="state-title">Загружаем карту…</p></div>';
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
    const balance = Math.max(0, Math.round(Number((d.loyalty && d.loyalty.balance) || 0)));
    const ratePct = Number((d.loyalty && d.loyalty.rate_pct) || 5);

    // Фирменная графитовая карта гостя с лаймовым статусом
    html +=
      '<div class="club-pass">' +
      '<div class="club-pass-top">' +
      '<div class="club-pass-brand">' +
      monogramSVG('#F4F0EB', 26) +
      '<div>' +
      '<div class="club-pass-brand-title">Мужская Эстетика</div>' +
      '<div class="club-pass-brand-sub">Карта гостя · Ставрополь</div>' +
      '</div></div>' +
      '<span class="club-status-pill ' + (isRegular ? 'is-regular' : '') + '">' + esc(p.status_label || 'Новенький') + '</span>' +
      '</div>' +
      '<h2 class="club-pass-owner">' + esc(p.name || (state.me && state.me.display_name) || 'Гость') + '</h2>' +
      '<div class="club-pass-phone">' + esc(p.phone_masked || (state.me && state.me.phone_masked) || 'Ставрополь · ул. Лермонтова, 343') + '</div>' +
      '<div class="club-pass-metrics">' +
      '<div>' +
      '<div class="club-pass-metric-label">Завершённых визитов</div>' +
      '<div class="club-pass-metric-val">' + esc(p.completed_visits || 0) + '</div>' +
      '<div class="club-pass-metric-note">' + (isRegular ? 'Статус «Постоянник»' : 'Со 2-го визита — «Постоянник»') + '</div>' +
      '</div>' +
      '<div>' +
      '<div class="club-pass-metric-label">Бонусный баланс</div>' +
      '<div class="club-pass-metric-val">' + esc(fmtRub(balance)) + '</div>' +
      '<div class="club-pass-metric-note">Кэшбэк ' + esc(ratePct) + '% с оплаты</div>' +
      '</div>' +
      '</div>' +
      '</div>';

    // Рабочий доступ в профиле для Мастера и Руководителя
    const curRole = (state.me && state.me.role) || 'guest';
    if (curRole === 'master') {
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Рабочий кабинет мастера</p><div style="font-weight:600;font-size:13.5px;margin-top:2px;">График YClients, зарплата и Push</div></div>' +
        '<span class="badge badge-accent">Мастер</span>' +
        '</div>' +
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;">' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="schedule">График</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="salary">Зарплата</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="notifications">Push</button>' +
        '</div>' +
        '</div>';
    } else if (curRole === 'admin') {
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Кабинет администратора</p><div style="font-weight:600;font-size:13.5px;margin-top:2px;">Сетка YClients, личная ЗП и смены</div></div>' +
        '<span class="badge badge-accent">Админ</span>' +
        '</div>' +
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;">' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="schedule">График</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="salary">Зарплата</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="shifts">Смены</button>' +
        '</div>' +
        '</div>';
    } else if (curRole === 'owner') {
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Кабинет руководителя</p><div style="font-weight:600;font-size:13.5px;margin-top:2px;">График YClients, касса, ЗП и смены</div></div>' +
        '<span class="badge badge-accent">Полный доступ</span>' +
        '</div>' +
        '<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;">' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="schedule">Сетка YClients</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="overview">Обзор и касса</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="salaries">Зарплаты Чт–Ср</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="shifts">Смены мастеров</button>' +
        '</div>' +
        '</div>';
    }

    // Ближайшие записи
    html += '<div class="section-head-row"><h3 class="section-label">Ближайшие записи</h3><span class="section-rule"></span></div>';
    if (!d.upcoming || !d.upcoming.length) {
      html +=
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
        '<span style="color:var(--ink-dim);font-size:13px;">Предстоящих записей нет</span>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="book">Записаться</button>' +
        '</div>';
    } else {
      d.upcoming.forEach((v, idx) => {
        html += renderUpcomingVisitCard(v, idx);
      });
    }

    // Пожелания к визиту
    html +=
      '<div id="guest-wishes-section" class="section-head-row"><h3 class="section-label">Пожелания к визиту</h3><span class="section-rule"></span><span class="section-action">Видит мастер</span></div>' +
      '<div class="atile">' +
      '<textarea id="club-wishes-input" class="textarea" maxlength="1000" placeholder="Например: минимум разговоров, средний фейд, укладка матовой глиной…">' +
      esc(state.card.wishesDraft !== null ? state.card.wishesDraft : ((d.wishes && d.wishes.wishes) || '')) +
      '</textarea>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;">' +
      '<span class="mono" style="font-size:10px;color:var(--ink-faint);">' +
      (d.wishes && d.wishes.updated_at ? 'Обновлено: ' + esc(String(d.wishes.updated_at).slice(0, 16).replace('T', ' ')) : 'Сохраняется в досье мастера') +
      '</span>' +
      '<button type="button" class="btn btn-primary btn-sm" data-act="save-wishes" ' + (state.card.wishesSaving ? 'disabled' : '') + '>' +
      (state.card.wishesSaving ? 'Сохранение…' : 'Сохранить') +
      '</button>' +
      '</div></div>';

    // Реферальная программа «Приведи друга»
    const refInfo = d.referral || {};
    html +=
      '<div class="atile" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
      '<div>' +
      '<p class="eyebrow">Реферальная программа</p>' +
      '<div style="font-weight:600;font-size:13.5px;margin-top:2px;">Приведи друга · −' + esc(refInfo.discount_percent || 15) + '% обоим</div>' +
      '</div>' +
      '<button type="button" class="btn btn-primary btn-sm" data-act="open-friends">Открыть →</button>' +
      '</div>';

    // Подарочные сертификаты клиента (без абонементов)
    html += '<div class="section-head-row"><h3 class="section-label">Мои сертификаты</h3><span class="section-rule"></span></div>';
    if (!d.certificates || !d.certificates.length) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">Активных подарочных сертификатов пока нет.</div>';
    } else {
      for (const c of (d.certificates || [])) {
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span style="font-weight:600;">Сертификат ' + esc(fmtRub(c.amount)) + '</span>' +
          '<span class="badge ' + (c.status === 'active' ? 'badge-accent' : '') + '">' + esc(c.status_label) + '</span>' +
          '</div>' +
          '<div class="mono" style="font-size:12px;">Код: ' + esc(c.code) + '</div>' +
          (c.delivery_channel && c.delivery_contact
            ? '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);margin-top:3px;">Отправка: ' +
              esc(c.delivery_channel === 'email' ? 'Почта' : (c.delivery_channel === 'whatsapp' ? 'WhatsApp' : 'Telegram')) +
              ' · ' + esc(c.delivery_contact) + '</div>'
            : '') +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:3px;">Действует до ' + esc(fmtDateHuman(c.expires_at)) + '</div>' +
          '</div>';
      }
    }

    // Магазин онлайн · ЮKassa (электронные подарочные сертификаты с выбором доставки)
    const cat = d.catalog || { certificates: [] };
    html +=
      '<div id="guest-shop-section" class="section-head-row"><h3 class="section-label">Магазин · Сертификаты</h3><span class="section-rule"></span></div>' +
      '<div class="atile">' +
      '<div style="font-size:12.5px;color:var(--ink-dim);margin-bottom:12px;">Электронный подарочный сертификат действует 12 месяцев. Оплата через <strong>ЮKassa</strong> (Карта / СБП / T-Pay / SberPay) с доставкой на <strong>Почту</strong>, <strong>WhatsApp</strong> или <strong>Telegram</strong>.</div>' +
      '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;">';
    for (const item of (cat.certificates || [])) {
      html +=
        '<button type="button" class="btn btn-surface" style="flex-direction:column;padding:12px 6px;border-radius:16px;min-height:58px;" data-act="open-cert-checkout" data-amount="' + esc(item.amount) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
        '<span class="mono" style="font-size:13px;font-weight:600;">' + esc(fmtRub(item.amount)) + '</span>' +
        '<span style="font-size:8.5px;color:var(--ink-dim);margin-top:3px;">Оформить</span>' +
        '</button>';
    }
    html += '</div></div>';

    // История посещений
    html +=
      '<div class="section-head-row">' +
      '<h3 class="section-label">История посещений</h3>' +
      '<span class="section-rule"></span>' +
      '<span class="section-action">' + esc((d.history || []).length) + ' зап.</span>' +
      '</div>';

    if (!d.history || !d.history.length) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">История посещений появится после первого визита в салон.</div>';
    } else {
      for (const h of d.history) {
        const svcs = (h.services || []).map((s) => s.title).join(', ');
        const stBadge =
          h.status === 'cancelled'
            ? '<span class="badge" style="color:var(--danger);border-color:var(--danger-border);">Отменён</span>'
            : (h.status === 'completed' ? '<span class="badge badge-ok">Завершён</span>' : '<span class="badge">Архив</span>');
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span class="mono" style="font-size:11.5px;color:var(--ink-dim);">' + esc(fmtDateHuman(h.date)) + ' · ' + esc(h.time) + '</span>' +
          stBadge +
          '</div>' +
          '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
          '<span style="font-weight:600;">' + esc(h.master_name) + '</span>' +
          '<span class="mono" style="font-size:13px;">' + esc(fmtRub(h.total_cost)) + '</span>' +
          '</div>' +
          (svcs ? '<div style="font-size:12px;color:var(--ink-dim);margin-bottom:10px;">' + esc(svcs) + '</div>' : '') +
          (h.can_repeat
            ? '<button type="button" class="btn btn-outline btn-sm btn-full" data-act="repeat-visit" data-rid="' + esc(h.record_id) + '">Повторить визит</button>'
            : '') +
          '</div>';
      }
    }

    html +=
      '<div style="margin-top:16px;">' +
      '<button type="button" class="btn btn-outline btn-full" data-act="ask-logout">Выйти из аккаунта</button>' +
      '</div>';

    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ЧАТ: ТОЛЬКО AI-АССИСТЕНТ MAYA (ЗАПИСЬ И КОНСУЛЬТАЦИИ В YCLIENTS)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderChatActionBtn(m) {
    const act = m.action || null;
    const widget = m.widget || '';
    const actType = (act && act.type) || '';
    if (actType === 'link_phone') {
      return '<button type="button" class="chat-action-btn" data-act="open-link-phone">' + esc((act && act.label) || '📱 Подтвердить номер в 1 касание') + '</button>';
    }
    if (actType === 'open_certs' || widget === 'certs' || widget === 'shop') {
      return '<button type="button" class="chat-action-btn" data-act="open-shop">' + esc((act && act.label) || 'Подарочные сертификаты →') + '</button>';
    }
    if (actType === 'open_booking' || widget === 'book' || widget === 'repeat_booking') {
      return '<button type="button" class="chat-action-btn" data-act="chat-act-book">' + esc((act && act.label) || 'Выбрать время →') + '</button>';
    }
    if (widget === 'history') {
      return '<button type="button" class="chat-action-btn" data-act="go-tab" data-tab="records">Мои записи →</button>';
    }
    if (widget === 'referral') {
      return '<button type="button" class="chat-action-btn" data-act="open-friends">Приведи друга →</button>';
    }
    return '';
  }

  function renderGuestChatTab() {
    const role = (state.me && state.me.role) || 'guest';
    const isStaffOrOwner = role === 'master' || role === 'owner';
    let msgsHTML = '';

    if (state.chat.needsConsent) {
      msgsHTML =
        '<div class="atile strong card-accent-border" style="margin-top:8px;">' +
        '<p class="eyebrow" style="margin-bottom:6px;">152-ФЗ · Персональный ассистент</p>' +
        '<div style="font-weight:600;font-size:15px;margin-bottom:6px;">AI-ассистент MAYA</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">MAYA подберёт свободное время у мастеров, проконсультирует по стрижкам и уходу и запишет вас в салон прямо в чате.</p>' +
        '<button type="button" class="hero-cta-pill" data-act="accept-chat-consent" ' + (state.chat.consentBusy ? 'disabled' : '') + '>' +
        '<span>' + (state.chat.consentBusy ? 'Подключаем…' : 'Открыть чат с MAYA') + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>' +
        '</div>';
    } else if (state.chat.aiLoading && !state.chat.aiMessages.length) {
      msgsHTML = '<div class="state-box"><p class="state-title">Подключаем MAYA…</p></div>';
    } else if (state.chat.aiError && !state.chat.aiMessages.length) {
      msgsHTML =
        '<div class="state-box error">' +
        '<p class="state-title">Нет связи с MAYA</p>' +
        '<p class="state-desc">' + esc(state.chat.aiError) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-chat">Повторить</button>' +
        '</div>';
    } else if (!state.chat.aiMessages.length) {
      const isWorkAi = isStaffOrOwner && state.chat.aiMode === 'staff';
      msgsHTML =
        '<div class="atile" style="margin-top:6px;">' +
        '<p class="eyebrow" style="margin-bottom:6px;">AI-ассистент · MAYA</p>' +
        '<div style="font-weight:600;font-size:15px;margin-bottom:6px;">' +
        (isWorkAi ? 'Рабочий помощник салона' : 'Запись и консультация 24/7') +
        '</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">' +
        (isWorkAi
          ? 'Спросите MAYA про график мастеров, записи на сегодня, выручку или сводку по филиалу.'
          : 'Напишите, к какому мастеру и на какое время хотите записаться, или спросите про стрижку, бороду, уход и цены — MAYA проверит график YClients и сразу оформит запись.') +
        '</p>' +
        '<div class="chip-row" style="margin-bottom:0;">' +
        (isWorkAi
          ? '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Кто из мастеров работает сегодня и завтра?">Кто в смене</button>' +
            '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Покажи сводку по салону за сегодня">Сводка сегодня</button>'
          : '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Какие свободные окна есть на сегодня?">Окна сегодня</button>' +
            '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Хочу записаться на мужскую стрижку завтра">Записаться завтра</button>' +
            '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Сколько стоит стрижка и моделирование бороды?">Цены и услуги</button>' +
            '<button type="button" class="service-pill-chip" data-act="chat-quick" data-text="Кто из мастеров работает завтра?">Кто работает</button>') +
        '</div>' +
        '</div>';
    } else {
      for (const m of state.chat.aiMessages) {
        const isBot = m.role === 'bot' || m.role === 'assistant';
        const side = isBot ? 'admin' : 'guest';
        const author = isBot ? 'MAYA' : 'Вы';
        const actBtn = isBot ? renderChatActionBtn(m) : '';
        msgsHTML +=
          '<div class="chat-bubble-wrap ' + side + '">' +
          '<div class="chat-sender">' + esc(author) + '</div>' +
          '<div class="chat-bubble">' + esc(m.text) + (actBtn ? '<div>' + actBtn + '</div>' : '') + '</div>' +
          '</div>';
      }
      if (state.chat.sending) {
        msgsHTML +=
          '<div class="chat-bubble-wrap admin">' +
          '<div class="chat-sender">MAYA</div>' +
          '<div class="chat-bubble"><span class="chat-typing-dots">MAYA проверяет расписание YClients…</span></div>' +
          '</div>';
      }
    }

    const staffAiBar = isStaffOrOwner
      ? '<div class="chat-channel-pills">' +
        '<button type="button" class="chat-channel-pill ' + (state.chat.aiMode !== 'staff' ? 'active' : '') + '" data-act="chat-ai-mode" data-mode="client">Клиент</button>' +
        '<button type="button" class="chat-channel-pill ' + (state.chat.aiMode === 'staff' ? 'active' : '') + '" data-act="chat-ai-mode" data-mode="staff">По работе</button>' +
        '</div>'
      : '';

    const placeholder = isStaffOrOwner && state.chat.aiMode === 'staff'
      ? 'Спросите MAYA по работе…'
      : 'Напишите MAYA…';

    return (
      '<div class="chat-viewport">' +
      '<div class="chat-subhead">' +
      '<div style="display:flex;align-items:center;gap:8px;min-width:0;">' +
      '<span class="chat-online-dot"></span>' +
      '<div style="min-width:0;">' +
      '<div style="font-weight:600;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">AI-ассистент · MAYA</div>' +
      '<div class="mono" style="font-size:9.5px;color:var(--ink-dim);">Консультация и онлайн-запись 24/7</div>' +
      '</div>' +
      '</div>' +
      staffAiBar +
      '</div>' +
      '<div id="club-chat-messages" class="chat-messages">' +
      msgsHTML +
      (state.chat.sendError ? '<div class="banner banner-error">' + esc(state.chat.sendError) + '</div>' : '') +
      '</div>' +
      '<form id="club-chat-form" class="chat-composer">' +
      '<div class="chat-composer-pill">' +
      '<textarea id="club-chat-input" class="chat-input" rows="1" maxlength="2000" placeholder="' + esc(placeholder) + '">' +
      esc(state.chat.draft) +
      '</textarea>' +
      '<button type="submit" class="chat-send-circle" aria-label="Отправить" ' + ((state.chat.sending || state.chat.needsConsent) ? 'disabled' : '') + '>' +
      (state.chat.sending ? '…' : '↑') +
      '</button>' +
      '</div>' +
      '</form>' +
      '</div>'
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  СЕТКА РАСПИСАНИЯ В ПРИВЫЧНОМ СТИЛЕ ЖУРНАЛА YCLIENTS (10:00–21:00)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderYClientsJournalGrid(visibleCols, isToday) {
    const START_H = 10;
    const END_H = 21;
    const HOUR_PX = 66;
    const GUTTER_PX = 46;
    const startMin = START_H * 60;
    const endMin = END_H * 60;
    const canvasH = (END_H - START_H) * HOUR_PX + 20;
    const nCols = Math.max(1, visibleCols.length);
    const minColPx = nCols === 1 ? 260 : 114;
    const innerMinW = GUTTER_PX + nCols * minColPx;

    // 1. Шапка колонок мастеров (у руководителя и администратора нажатие открывает изменение графика смены мастера)
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    let colHeadersHTML = '<div class="yc-col-headers">';
    for (const col of visibleCols) {
      const shiftHrs =
        col.is_working && col.shift_slots && col.shift_slots.length
          ? col.shift_slots[0].from + '–' + col.shift_slots[col.shift_slots.length - 1].to
          : 'Выходной';
      const avInner = col.photo
        ? '<img src="' + esc(col.photo) + '" alt="" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'inline\';"><span style="display:none;">' + esc(col.initials) + '</span>'
        : esc(col.initials);
      const headTag = canManageAll ? 'button type="button"' : 'div';
      const headClose = canManageAll ? 'button' : 'div';
      const headAct = canManageAll
        ? ' data-act="grid-edit-shift" data-sid="' + esc(col.staff_id) + '" title="Изменить смену мастера"'
        : '';
      colHeadersHTML +=
        '<' + headTag + ' class="yc-col-head ' + (nCols === 1 ? 'single ' : '') + (canManageAll ? 'is-editable' : '') + '"' + headAct + '>' +
        '<span class="yc-col-avatar">' + avInner + '</span>' +
        '<div class="yc-col-meta">' +
        '<div class="yc-col-name">' + esc(nCols === 1 ? col.master_name : col.short_name) + '</div>' +
        '<div class="yc-col-hours">' + esc(shiftHrs) + (canManageAll ? ' ✎' : '') + ' · ' + esc((col.records || []).length) + ' зап.</div>' +
        '</div>' +
        '</' + headClose + '>';
    }
    colHeadersHTML += '</div>';

    // 2. Часовая шкала слева + часовые и получасовые линии YClients
    let canvasInner = '<div class="yc-gutter-bg"></div>';
    for (let h = START_H; h <= END_H; h++) {
      const top = 10 + (h - START_H) * HOUR_PX;
      const lbl = String(h).padStart(2, '0') + ':00';
      canvasInner +=
        '<div class="yc-hour-label" style="top:' + top + 'px;">' + lbl + '</div>' +
        '<div class="yc-hour-line" style="top:' + top + 'px;"></div>';
      if (h < END_H) {
        const halfTop = Math.round(top + HOUR_PX / 2);
        canvasInner += '<div class="yc-half-line" style="top:' + halfTop + 'px;"></div>';
      }
    }

    // 3. Колонки мастеров с штриховкой нерабочих часов, свободными окнами и карточками записей YClients
    visibleCols.forEach((col, cIdx) => {
      const colLeftCalc = 'calc(' + GUTTER_PX + 'px + (100% - ' + GUTTER_PX + 'px) * ' + cIdx + ' / ' + nCols + ')';
      const colWidthCalc = 'calc((100% - ' + GUTTER_PX + 'px) / ' + nCols + ')';
      let trackInner = '';

      // Штриховка до начала смены и после конца смены
      if (col.is_working && col.shift_slots && col.shift_slots.length) {
        const wStart = Math.max(startMin, parseHHMMToMin(col.shift_slots[0].from) || startMin);
        const wEnd = Math.min(endMin, parseHHMMToMin(col.shift_slots[col.shift_slots.length - 1].to) || endMin);
        if (wStart > startMin) {
          const hPx = Math.round(((wStart - startMin) / 60) * HOUR_PX);
          trackInner += '<div class="yc-off-band" style="top:10px;height:' + hPx + 'px;"></div>';
        }
        if (wEnd < endMin) {
          const tPx = Math.round(10 + ((wEnd - startMin) / 60) * HOUR_PX);
          const hPx = Math.round(((endMin - wEnd) / 60) * HOUR_PX);
          trackInner += '<div class="yc-off-band" style="top:' + tPx + 'px;height:' + hPx + 'px;"></div>';
        }
      }

      const intervals = [];
      for (const r of (col.records || [])) {
        const sMin = parseHHMMToMin(r.time);
        if (sMin === null) continue;
        let eMin = parseHHMMToMin(r.end_time);
        if (eMin === null || eMin <= sMin) eMin = sMin + 60;
        intervals.push({
          rec: r,
          sMin: Math.max(startMin, Math.min(endMin - 15, sMin)),
          eMin: Math.max(startMin + 20, Math.min(endMin, eMin)),
        });
      }
      intervals.sort((a, b) => a.sMin - b.sMin);

      // Пунктирные свободные окна >= 45 мин внутри рабочей смены (нажатие сразу открывает запись на это время)
      if (col.is_working) {
        const wFrom = col.shift_slots && col.shift_slots.length
          ? Math.max(startMin, parseHHMMToMin(col.shift_slots[0].from) || startMin)
          : startMin;
        const wTo = col.shift_slots && col.shift_slots.length
          ? Math.min(endMin, parseHHMMToMin(col.shift_slots[col.shift_slots.length - 1].to) || endMin)
          : endMin;
        let cursor = wFrom;
        for (const iv of intervals) {
          if (iv.eMin <= wFrom || iv.sMin >= wTo) continue;
          if (iv.sMin - cursor >= 45) {
            const gTop = Math.round(10 + ((cursor - startMin) / 60) * HOUR_PX + 2);
            const gH = Math.max(22, Math.round(((iv.sMin - cursor) / 60) * HOUR_PX - 4));
            const startHH = minToHHMM(cursor);
            trackInner +=
              '<button type="button" class="yc-free-gap is-clickable" style="top:' + gTop + 'px;height:' + gH + 'px;" data-act="open-staff-book" data-sid="' + esc(col.staff_id) + '" data-time="' + esc(startHH) + '">' +
              (nCols <= 2 ? ('+ Свободно ' + startHH + '–' + minToHHMM(iv.sMin)) : ('+ ' + startHH)) +
              '</button>';
          }
          cursor = Math.max(cursor, iv.eMin);
        }
        if (wTo - cursor >= 45) {
          const gTop = Math.round(10 + ((cursor - startMin) / 60) * HOUR_PX + 2);
          const gH = Math.max(22, Math.round(((wTo - cursor) / 60) * HOUR_PX - 4));
          const startHH = minToHHMM(cursor);
          trackInner +=
            '<button type="button" class="yc-free-gap is-clickable" style="top:' + gTop + 'px;height:' + gH + 'px;" data-act="open-staff-book" data-sid="' + esc(col.staff_id) + '" data-time="' + esc(startHH) + '">' +
            (nCols <= 2 ? ('+ Свободно ' + startHH + '–' + minToHHMM(wTo)) : ('+ ' + startHH)) +
            '</button>';
        }
      }

      // Блоки записей YClients (клик открывает досье гостя)
      for (const iv of intervals) {
        const r = iv.rec;
        const isReg = r.guest_status_code === 'regular';
        const isAtt = Number(r.attendance) === 1;
        const top = Math.round(10 + ((iv.sMin - startMin) / 60) * HOUR_PX + 1);
        const height = Math.max(38, Math.round(((iv.eMin - iv.sMin) / 60) * HOUR_PX - 3));
        const showSvc = height >= 48;
        const timeText = nCols <= 2 && r.end_time ? (r.time + '–' + r.end_time) : r.time;
        const badgeShort = nCols > 2 ? (isReg ? 'Пост.' : 'Нов.') : (r.guest_status_label || 'Новенький');

        trackInner +=
          '<button type="button" class="yc-appt ' + (isReg ? 'is-regular ' : '') + (isAtt ? 'is-attended' : '') + '" style="top:' + top + 'px;height:' + height + 'px;" data-act="open-dossier" data-rid="' + esc(r.record_id) + '">' +
          '<div class="yc-appt-top">' +
          '<span class="yc-appt-time">' + esc(timeText) + '</span>' +
          '<span class="yc-appt-tag ' + (isReg ? 'regular' : '') + '">' + esc(badgeShort) + '</span>' +
          '</div>' +
          '<div class="yc-appt-client">' + esc(r.client_name) + '</div>' +
          (showSvc ? '<div class="yc-appt-svc">' + esc(shortServiceLabel(r.services_label)) + '</div>' : '') +
          '</button>';
      }

      canvasInner +=
        '<div class="yc-col-track ' + (!col.is_working ? 'off-day' : '') + '" style="left:' + colLeftCalc + ';width:' + colWidthCalc + ';" data-track-sid="' + esc(col.staff_id) + '" data-track-working="' + (col.is_working ? '1' : '0') + '">' +
        trackInner +
        '</div>';
    });

    // 4. Красная линия текущего времени как в журнале YClients
    if (isToday) {
      const nowMin = currentMoscowMinutes();
      if (nowMin >= startMin && nowMin <= endMin) {
        const nowTop = Math.round(10 + ((nowMin - startMin) / 60) * HOUR_PX);
        canvasInner +=
          '<div class="yc-now-line" style="top:' + nowTop + 'px;">' +
          '<span class="yc-now-badge">' + esc(minToHHMM(nowMin)) + '</span>' +
          '</div>';
      }
    }

    return (
      '<div class="yc-journal-shell">' +
      '<div class="yc-grid-scroll">' +
      '<div class="yc-grid-inner" style="min-width:' + innerMinW + 'px;">' +
      colHeadersHTML +
      '<div class="yc-canvas" style="height:' + canvasH + 'px;">' +
      canvasInner +
      '</div>' +
      '</div>' +
      '</div>' +
      '</div>'
    );
  }

  function renderMasterScheduleTab() {
    const ms = state.masterSchedule;
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    const hasPersonalPush = Boolean(state.me && (state.me.role === 'master' || state.me.role === 'owner'));
    const ownSid = Number((state.me && state.me.staff_id) || 1461615);
    const today = (state.me && state.me.salon && state.me.salon.today) || todayMoscowISO();
    const mp = state.masterPush;

    const allCols = ms.columns || [];
    let visibleCols = allCols;
    if (canManageAll) {
      if (ms.staffFilter === 'all') {
        const workingCols = allCols.filter((c) => c.is_working || (c.records && c.records.length > 0));
        visibleCols = workingCols.length ? workingCols : allCols;
      } else {
        visibleCols = allCols.filter((c) => Number(c.staff_id) === Number(ms.staffFilter));
      }
    }

    const totalRecs = visibleCols.reduce((sum, c) => sum + ((c.records || []).length), 0);
    const workingCount = allCols.filter((c) => c.is_working).length;
    const subSummary = canManageAll && ms.staffFilter === 'all'
      ? (workingCount + ' в смене · ' + totalRecs + ' ' + recWord(totalRecs))
      : (totalRecs + ' ' + recWord(totalRecs) + ' · YClients');

    let html =
      '<div class="yc-toolbar">' +
      '<div class="yc-date-nav">' +
      '<button type="button" class="yc-arrow-btn" data-act="master-date" data-date="' + esc(addDaysISO(ms.date, -1)) + '" aria-label="Предыдущий день">‹</button>' +
      '<div class="yc-date-center">' +
      '<div class="yc-date-title">' + esc(fmtDateJournalHeader(ms.date)) + '</div>' +
      '<div class="yc-date-sub">' + esc(subSummary) + '</div>' +
      '</div>' +
      '<button type="button" class="yc-arrow-btn" data-act="master-date" data-date="' + esc(addDaysISO(ms.date, 1)) + '" aria-label="Следующий день">›</button>' +
      '</div>' +
      '<button type="button" class="back-btn" data-act="master-date" data-date="' + esc(today) + '">Сегодня</button>' +
      '</div>';

    // Полоса выбора даты + Push + вид Сетка / Список
    const stripDates = [];
    for (let i = -1; i <= 5; i++) stripDates.push(addDaysISO(today, i));
    if (!stripDates.includes(ms.date)) stripDates.unshift(ms.date);

    html += '<div class="date-strip" style="margin-bottom:9px;">';
    for (const ds of stripDates) {
      const p = fmtDateShort(ds);
      html +=
        '<button type="button" class="date-chip ' + (ds === ms.date ? 'active' : '') + '" data-act="master-date" data-date="' + esc(ds) + '">' +
        '<span class="date-chip-dow">' + esc(ds === today ? 'сег' : p.dow) + '</span>' +
        '<span class="date-chip-day">' + esc(p.day) + '</span>' +
        '</button>';
    }
    html += '</div>';

    // Для руководителя и администратора: фильтр «Все в смене (многоколоночная сетка YClients)» либо конкретный мастер
    if (canManageAll) {
      html +=
        '<div class="chip-row" style="margin-bottom:9px;">' +
        '<button type="button" class="service-pill-chip ' + (ms.staffFilter === 'all' ? 'active' : '') + '" data-act="owner-sched-filter" data-filter="all">Все в смене</button>' +
        STAFF_CATALOG.map((st) => {
          const label = (isOwner && st.id === ownSid) ? ('Моё · ' + st.short) : st.short;
          const act = Number(ms.staffFilter) === st.id ? 'active' : '';
          return '<button type="button" class="service-pill-chip ' + act + '" data-act="owner-sched-filter" data-filter="' + st.id + '">' + esc(label) + '</button>';
        }).join('') +
        '</div>';

      if (Array.isArray(ms.adminsDay) && ms.adminsDay.length) {
        for (const admD of ms.adminsDay) {
          const admSlots = admD.shift_slots || [];
          const admHrs = admD.is_working && admSlots.length
            ? (admSlots[0].from + '–' + admSlots[admSlots.length - 1].to)
            : 'Выходной';
          html +=
            '<div class="card-subtle" style="padding:8px 11px;margin-bottom:9px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:7px;min-width:0;">' +
            '<span style="width:7px;height:7px;border-radius:50%;flex-shrink:0;background:' + (admD.is_working ? 'var(--accent)' : 'var(--ink-faint)') + ';border:1px solid ' + (admD.is_working ? 'var(--ink-strong)' : 'var(--line-strong)') + ';"></span>' +
            '<span style="font-size:12px;font-weight:600;color:var(--ink-strong);">Админ: ' + esc(admD.name || 'Виктория') + '</span>' +
            '<span class="mono" style="font-size:11px;color:' + (admD.is_working ? 'var(--ink-strong)' : 'var(--ink-dim)') + ';">' + esc(admHrs) + '</span>' +
            '</div>' +
            (isOwner
              ? '<div style="display:flex;align-items:center;gap:5px;">' +
                '<button type="button" class="back-btn" style="padding:3px 8px;font-size:10.5px;" data-act="grid-edit-shift" data-sid="' + esc(admD.staff_id) + '">✎ Смена админа</button>' +
                '<button type="button" class="back-btn" style="padding:3px 8px;font-size:10.5px;" data-act="go-tab" data-tab="salaries">ЗП →</button>' +
                '</div>'
              : '') +
            '</div>';
        }
      }
    }

    // Компактная панель: + Записать, График смены, Сетка / Список, календарь и Web Push
    html +=
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:10px;flex-wrap:wrap;">' +
      '<div style="display:flex;gap:5px;flex-wrap:wrap;">' +
      '<button type="button" class="back-btn" style="background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:700;" data-act="open-staff-book">+ Записать</button>' +
      (canManageAll
        ? '<button type="button" class="back-btn" data-act="grid-edit-shift" data-sid="' + esc(ms.staffFilter === 'all' ? (visibleCols[0] ? visibleCols[0].staff_id : ownSid) : ms.staffFilter) + '">✎ Смена</button>'
        : '') +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'grid' ? 'background:var(--pill-dark);color:var(--pill-dark-ink);border-color:var(--pill-dark);' : '') + '" data-act="sched-view" data-mode="grid">Сетка</button>' +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'list' ? 'background:var(--pill-dark);color:var(--pill-dark-ink);border-color:var(--pill-dark);' : '') + '" data-act="sched-view" data-mode="list">Список</button>' +
      '</div>' +
      '<div style="display:flex;align-items:center;gap:6px;">' +
      (hasPersonalPush
        ? (mp.subscribed
            ? '<button type="button" class="back-btn" data-act="go-tab" data-tab="notifications">🔔 Вкл</button>'
            : '<button type="button" class="back-btn" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>🔔 Push</button>')
        : '') +
      '<input type="date" id="master-date-picker" class="input mono" style="width:auto;padding:5px 8px;font-size:10.5px;border-radius:999px;" value="' + esc(ms.date) + '">' +
      '</div>' +
      '</div>' +
      (hasPersonalPush && mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '') +
      (hasPersonalPush && mp.info ? '<div class="banner banner-accent">' + esc(mp.info) + '</div>' : '');

    if (ms.loading) {
      return html + '<div class="state-box"><p class="state-title">Загружаем сетку журнала YClients…</p></div>';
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

    if (!visibleCols.length) {
      return html + '<div class="state-box"><p class="state-title">Нет данных по сменам на выбранный день</p></div>';
    }

    if (ms.viewMode === 'grid') {
      html += renderYClientsJournalGrid(visibleCols, ms.date === today);
    } else {
      let anyRecs = false;
      for (const col of visibleCols) {
        if (!col.records || !col.records.length) continue;
        anyRecs = true;
        if (visibleCols.length > 1) {
          html += '<div class="section-head-row" style="margin-top:10px;"><span class="section-label">' + esc(col.master_name) + '</span><span class="section-rule"></span></div>';
        }
        for (const r of col.records) {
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
      if (!anyRecs) {
        html += '<div class="state-box"><p class="state-title">На выбранный день записей нет</p></div>';
      }
    }

    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ЛИЧНАЯ ЗАРПЛАТА МАСТЕРА И ОПОВЕЩЕНИЯ
  // ═══════════════════════════════════════════════════════════════════════════

  function renderMasterSalaryTab() {
    const ms = state.masterSalary;
    let html =
      '<p class="eyebrow">Четверговые выплаты · МСК</p>' +
      '<h1 class="page-title">Личная зарплата</h1>';

    if (ms.loading && !ms.data) {
      return html + '<div class="state-box"><p class="state-title">Рассчитываем зарплату по данным YClients…</p></div>';
    }
    if (ms.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Сбой загрузки из YClients CRM</p>' +
        '<p class="state-desc">' + esc(ms.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-my-salary">Повторить загрузку</button>' +
        '</div>'
      );
    }

    const d = ms.data;
    if (!d) return html;
    const isShiftFixed = d.payment_model === 'shift_fixed';
    const cycles = d.available_cycles || [];
    html += '<div class="seg-tabs">';
    for (const c of cycles) {
      html +=
        '<button type="button" class="seg-tab ' + (d.cycle === c.key ? 'active' : '') + '" data-act="salary-cycle" data-cycle="' + esc(c.key) + '">' +
        esc(c.label) +
        '</button>';
    }
    html += '</div>';

    html +=
      '<div class="atile strong ' + (d.is_payout_today ? 'card-accent-border' : '') + '">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<span class="eyebrow">' + esc(d.cycle_title) + '</span>' +
      '<span class="badge ' + (d.payout_confirmed ? 'badge-ok' : (d.is_payout_today ? 'badge-accent' : '')) + '">' +
      esc(d.payout_status_label) +
      '</span>' +
      '</div>' +
      '<div class="hero-figure">' + esc(fmtRub(d.salary)) + '</div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Период (Чт–Ср, МСК)</span><span class="mono">' + esc(fmtDateHuman(d.start)) + ' — ' + esc(fmtDateHuman(d.end)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Дата выплаты</span><span class="mono">' + esc(fmtDateHuman(d.payday)) + '</span></div>' +
      (isShiftFixed
        ? '<div class="data-row"><span style="color:var(--ink-dim);">Ставка за выход</span><span class="mono">' + esc(fmtRub(d.shift_rate_rub || 2500)) + ' / смена</span></div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Отработано смен (YClients)</span><span class="mono">' + esc(d.shifts_worked || 0) + (d.shifts_scheduled > d.shifts_worked ? (' из ' + esc(d.shifts_scheduled)) : '') + '</span></div>' +
          (!d.is_closed && Number(d.projected_salary || 0) > Number(d.salary || 0)
            ? '<div class="data-row"><span style="color:var(--ink-dim);">По полному графику недели</span><span class="mono">' + esc(fmtRub(d.projected_salary)) + ' (' + esc(d.shifts_scheduled) + ' см.)</span></div>'
            : '')
        : '<div class="data-row"><span style="color:var(--ink-dim);">Оплаченные услуги (после скидок)</span><span class="mono">' + esc(fmtRub(d.gross)) + '</span></div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Личный процент</span><span class="mono">' + esc(d.percent) + '%</span></div>') +
      (d.payout_confirmed && d.payout_confirmed_at
        ? '<div class="data-row"><span style="color:var(--ink-dim);">Подтверждение перевода</span><span class="mono" style="color:var(--ok-text);">' + esc(String(d.payout_confirmed_at).slice(0, 16).replace('T', ' ')) + '</span></div>'
        : '') +
      '</div>';

    if (isShiftFixed && Array.isArray(d.shifts_breakdown) && d.shifts_breakdown.length) {
      html += '<div class="section-head-row"><h3 class="section-label">Смены периода в YClients</h3><span class="section-rule"></span></div>';
      for (const shItem of d.shifts_breakdown) {
        html +=
          '<div class="atile" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:11px 14px;">' +
          '<div><div style="font-weight:600;font-size:13.5px;">' + esc(fmtDateHuman(shItem.date)) + '</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:2px;">Смена ' + esc(shItem.hours) + '</div></div>' +
          '<div style="text-align:right;">' +
          '<div class="mono" style="font-weight:600;font-size:14px;">' + esc(shItem.worked ? fmtRub(shItem.amount_rub) : fmtRub(shItem.planned_rub)) + '</div>' +
          '<div class="mono" style="font-size:10px;color:' + (shItem.worked ? 'var(--ok-text)' : 'var(--ink-dim)') + ';">' + (shItem.worked ? 'учтена' : 'по графику') + '</div>' +
          '</div></div>';
      }
    }

    if (d.is_thursday && d.new_thursday && d.cycle !== 'current') {
      const nt = d.new_thursday;
      html +=
        '<div class="atile">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">' +
        '<span class="eyebrow">Начисления нового четверга</span>' +
        '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);">След. выплата ' + esc(fmtDateHuman(nt.payday)) + '</span>' +
        '</div>' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;">' +
        (isShiftFixed
          ? '<span style="font-size:13px;color:var(--ink-dim);">Смена сегодня: <strong class="mono" style="color:var(--ink-strong);">' + esc(nt.shifts_worked || 0) + ' вых.</strong></span>'
          : '<span style="font-size:13px;color:var(--ink-dim);">Выручка сегодня: <strong class="mono" style="color:var(--ink-strong);">' + esc(fmtRub(nt.gross)) + '</strong> (' + esc(nt.percent) + '%)</span>') +
        '<span class="mono" style="font-size:18px;font-weight:600;">' + esc(fmtRub(nt.salary)) + '</span>' +
        '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-faint);margin-top:6px;">Новый период: ' + esc(fmtDateHuman(nt.start)) + ' — ' + esc(fmtDateHuman(nt.end)) + '</div>' +
        '</div>';
    }

    if (isShiftFixed && Number(d.shifts_scheduled || 0) === 0) {
      html += '<div class="mono" style="font-size:11px;color:var(--ink-faint);text-align:center;margin-top:8px;">Подтверждено по YClients: за выбранный период рабочих смен в графике нет.</div>';
    } else if (!isShiftFixed && d.gross === 0) {
      html += '<div class="mono" style="font-size:11px;color:var(--ink-faint);text-align:center;margin-top:8px;">Подтверждено по YClients: за выбранный период проведённых оплат услуг нет.</div>';
    }
    return html;
  }

  function renderMasterNotificationsTab() {
    const mp = state.masterPush;
    const pushSupportedHere = typeof Notification !== 'undefined' && ('serviceWorker' in navigator) && ('PushManager' in window);
    const hasServerDevices = Number(mp.devicesCount || 0) > 0;
    return (
      '<p class="eyebrow">Оповещения сотрудника</p>' +
      '<h1 class="page-title">Web Push</h1>' +
      '<div class="atile strong">' +
      '<div style="font-size:13px;color:var(--ink-dim);line-height:1.55;margin-bottom:14px;">' +
      'Получайте уведомления о <strong>новой записи</strong>, <strong>переносе</strong> и <strong>отмене</strong> ваших визитов из любого источника (сайт, YClients, приложение). Нажатие на уведомление сразу открывает вашу сетку графика.' +
      '</div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Подключено устройств на сервере</span><span class="mono" style="font-weight:600;">' + esc(mp.devicesCount || 0) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Разрешение текущего окна</span><span class="mono">' + esc(pushSupportedHere ? mp.permission : (hasServerDevices ? 'активно на iPhone PWA' : 'только в ярлыке Домой')) + '</span></div>' +
      '<div class="data-row" style="margin-bottom:14px;"><span style="color:var(--ink-dim);">Статус оповещений</span><span class="badge ' + ((mp.subscribed || hasServerDevices) ? 'badge-ok' : '') + '">' + ((mp.subscribed || hasServerDevices) ? 'Подключено' : 'Не подключено') + '</span></div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;">' +
      (pushSupportedHere
        ? (mp.subscribed
            ? '<button type="button" class="btn btn-outline btn-full" data-act="disable-push" ' + (mp.busy ? 'disabled' : '') + '>Отключить уведомления на этом устройстве</button>'
            : '<button type="button" class="btn btn-primary btn-full" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>Включить Web Push уведомления</button>')
        : (!hasServerDevices
            ? '<div class="card-subtle" style="margin:0;font-size:12px;color:var(--ink-dim);">На iPhone системные Web Push приходят через ярлык Safari «На экран Домой». Откройте ярлык с рабочего стола и нажмите «Включить Web Push» один раз.</div>'
            : '')) +
      ((mp.subscribed || hasServerDevices)
        ? '<button type="button" class="hero-cta-pill" data-act="test-push" ' + (mp.testBusy ? 'disabled' : '') + '><span>' + (mp.testBusy ? 'Отправляем пуш…' : 'Проверить пуш на телефон') + '</span></button>'
        : '') +
      '</div>' +
      '</div>' +
      (mp.info ? '<div class="banner banner-accent">' + esc(mp.info) + '</div>' : '') +
      (mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '')
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  РАЗДЕЛЫ РУКОВОДИТЕЛЯ: Обзор, Зарплаты, Смены
  // ═══════════════════════════════════════════════════════════════════════════

  function renderMasterShareDonut(masters) {
    const list = (masters || []).filter((m) => Number(m.gross || 0) > 0);
    const total = list.reduce((acc, m) => acc + Number(m.gross || 0), 0);
    if (!total || !list.length) return '';

    let degCursor = 0;
    const stops = [];
    let legendHTML = '';

    list.forEach((m, idx) => {
      const color = DONUT_PALETTE[idx % DONUT_PALETTE.length];
      const share = Number(m.gross || 0) / total;
      const pct = Math.round(share * 100);
      const nextDeg = idx === list.length - 1 ? 360 : Math.min(360, degCursor + share * 360);
      stops.push(color + ' ' + degCursor.toFixed(1) + 'deg ' + nextDeg.toFixed(1) + 'deg');
      degCursor = nextDeg;

      legendHTML +=
        '<div class="donut-legend-row">' +
        '<span class="donut-swatch" style="background:' + color + ';"></span>' +
        '<span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(firstNameOf(m.name, m.name)) + '</span>' +
        '<span class="mono" style="font-size:11px;color:var(--ink-dim);">' + pct + '%</span>' +
        '</div>';
    });

    return (
      '<div class="atile">' +
      '<p class="eyebrow" style="margin-bottom:12px;">Доля выручки по мастерам</p>' +
      '<div class="donut-wrap">' +
      '<div class="donut-ring" style="background:conic-gradient(' + stops.join(', ') + ');">' +
      '<div class="donut-hole">' + esc(list.length) + ' маст.</div>' +
      '</div>' +
      '<div class="donut-legend">' + legendHTML + '</div>' +
      '</div>' +
      '</div>'
    );
  }

  function renderOwnerOverviewTab() {
    const ov = state.ownerOverview;
    let html =
      '<p class="eyebrow">Аналитика · Филиал 503759</p>' +
      '<h1 class="page-title">Обзор салона</h1>' +
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (ov.period === 'day' ? 'active' : '') + '" data-act="owner-period" data-period="day">День</button>' +
      '<button type="button" class="seg-tab ' + (ov.period === 'week' ? 'active' : '') + '" data-act="owner-period" data-period="week">Неделя (Пн–Вс)</button>' +
      '<button type="button" class="seg-tab ' + (ov.period === 'month' ? 'active' : '') + '" data-act="owner-period" data-period="month">Месяц</button>' +
      '</div>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">' +
      '<span class="mono" style="font-size:11px;color:var(--ink-dim);">Опорная дата (МСК):</span>' +
      '<input type="date" id="owner-overview-date" class="input mono" style="width:auto;padding:5px 9px;font-size:11px;" value="' + esc(ov.date) + '">' +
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
    const periodLabel = fmtDateHuman(d.start) + (d.start !== d.end ? ' — ' + fmtDateHuman(d.end) : '');

    html +=
      '<div class="hero-window-card" style="padding:18px 18px 16px;margin-bottom:12px;">' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
      '<span class="eyebrow">Общая выручка</span>' +
      '<span class="mono" style="font-size:10px;color:var(--ink-dim);">' + esc(periodLabel) + '</span>' +
      '</div>' +
      '<div class="hero-figure" style="margin-bottom:4px;">' + esc(fmtRub(d.total_revenue)) + '</div>' +
      (d.other_revenue && (d.other_revenue.goods || d.other_revenue.abonements || d.other_revenue.certificates)
        ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Товары / Абонементы / Сертификаты: ' +
          esc(fmtRub((d.other_revenue.goods || 0) + (d.other_revenue.abonements || 0) + (d.other_revenue.certificates || 0))) +
          '</div>'
        : '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Ставрополь · ул. Лермонтова, 343</div>') +
      '</div>' +
      '<div class="kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.service_revenue)) + '</div><div class="kpi-label">Оплачено услуг</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(util.utilization_label || 'Смен за период нет') + '</div><div class="kpi-label">Загрузка салона</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(util.busy_minutes || 0) + '</div><div class="kpi-label">Занято минут</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(util.available_minutes || 0) + '</div><div class="kpi-label">Доступно минут</div></div>' +
      '</div>';

    html += renderMasterShareDonut(d.masters || []);

    html += '<div class="section-head-row"><h3 class="section-label">Разбивка по мастерам</h3><span class="section-rule"></span></div>';
    const maxGross = Math.max(1, ...(d.masters || []).map((x) => Number(x.gross || 0)));
    for (const m of (d.masters || [])) {
      const mu = m.utilization || {};
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      const barPct = m.gross > 0 ? Math.max(6, Math.round((Number(m.gross) / maxGross) * 100)) : 0;
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">' +
        '<div style="display:flex;align-items:center;gap:11px;min-width:0;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name) +
        '<div style="min-width:0;">' +
        '<div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(m.name) + (m.is_owner ? ' · Владелец' : '') + '</div>' +
        '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Загрузка: ' + esc(mu.utilization_label || 'Смен за период нет') + '</div>' +
        '</div></div>' +
        '<div style="text-align:right;flex-shrink:0;">' +
        '<div class="mono" style="font-size:14px;font-weight:600;">' + esc(fmtRub(m.gross)) + '</div>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-faint);">' + esc(mu.busy_minutes || 0) + '/' + esc(mu.available_minutes || 0) + ' мин</div>' +
        '</div></div>' +
        '<div class="metric-bar-track"><div class="metric-bar-fill" style="width:' + barPct + '%;"></div></div>' +
        '</div>';
    }

    html +=
      '<div class="card-subtle">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<span style="font-size:12px;color:var(--ink-dim);">Оплаты услуг без привязки к мастеру</span>' +
      '<span class="mono" style="font-size:13px;font-weight:600;">' +
      esc(fmtRub(d.unassigned_service_gross || 0)) +
      '</span>' +
      '</div></div>';

    if (Array.isArray(d.admins_payroll) && d.admins_payroll.length) {
      html +=
        '<div class="section-head-row" style="margin-top:14px;">' +
        '<h3 class="section-label">Администратор за период</h3>' +
        '<span class="section-rule"></span>' +
        '<button type="button" class="section-action" style="background:none;border:none;padding:0;cursor:pointer;font:inherit;color:var(--ink-dim);" data-act="go-tab" data-tab="shifts">График →</button>' +
        '</div>';
      for (const adm of d.admins_payroll) {
        const workedCnt = Number(adm.shifts_worked || 0);
        const schedCnt = Number(adm.shifts_scheduled || 0);
        const shiftsInfo = schedCnt > workedCnt
          ? (workedCnt + ' из ' + schedCnt + ' смен · план ' + fmtRub(adm.projected_salary || 0))
          : ('Смен: ' + workedCnt + ' · ' + fmtRub(adm.shift_rate_rub || 2500) + '/выход');
        html +=
          '<div class="atile">' +
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
          '<div style="display:flex;align-items:center;gap:11px;min-width:0;">' +
          renderMasterAvatar('', firstNameOf(adm.name, 'АД').slice(0, 2).toUpperCase(), adm.name) +
          '<div style="min-width:0;">' +
          '<div style="font-weight:600;">' + esc(adm.name) + ' · Администратор</div>' +
          '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);">' + esc(shiftsInfo) + '</div>' +
          '</div></div>' +
          '<div style="text-align:right;flex-shrink:0;">' +
          '<div class="mono" style="font-size:14px;font-weight:600;">' + esc(fmtRub(adm.salary || 0)) + '</div>' +
          '<div class="mono" style="font-size:10px;color:var(--ink-faint);">начислено</div>' +
          '</div></div>' +
          '</div>';
      }
    }

    return html;
  }

  function renderOwnerSalariesTab() {
    const os = state.ownerSalaries;
    const todayIso = (state.me && state.me.salon && state.me.salon.today) || todayMoscowISO();
    const isDayMode = os.period === 'day';
    let html =
      '<p class="eyebrow">Ведомость и сверка выплат</p>' +
      '<h1 class="page-title">Зарплаты команды</h1>' +
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (os.period === 'day' ? 'active' : '') + '" data-act="owner-sal-period" data-period="day">День</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="pay_cycle">Чт–Ср (к выплате)</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'open_pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="open_pay_cycle">Текущий Чт–Ср</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'prev_pay_cycle' ? 'active' : '') + '" data-act="owner-sal-period" data-period="prev_pay_cycle">Прошлый Чт–Ср</button>' +
      '<button type="button" class="seg-tab ' + (os.period === 'month' ? 'active' : '') + '" data-act="owner-sal-period" data-period="month">Месяц</button>' +
      '</div>';

    if (isDayMode) {
      html +=
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:12px;flex-wrap:wrap;">' +
        '<button type="button" class="back-btn" data-act="owner-sal-date-nav" data-delta="-1">← −1 дн</button>' +
        '<input type="date" id="owner-salaries-date" class="input mono" style="width:auto;padding:5px 9px;font-size:11px;" value="' + esc(os.date || todayIso) + '">' +
        '<button type="button" class="back-btn" data-act="owner-sal-date-nav" data-delta="1">+1 дн →</button>' +
        (os.date && os.date !== todayIso
          ? '<button type="button" class="back-btn" data-act="owner-sal-today" data-date="' + esc(todayIso) + '">Сегодня</button>'
          : '') +
        '</div>';
    }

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

    const ts = d.today_summary || null;
    const tsShort = ts && ts.date ? fmtDateShort(ts.date).day : '';
    const teamPayrollTotal = Number(d.hired_salary_total || 0) + Number(d.admins_salary_total || 0);

    if (isDayMode) {
      html +=
        '<div class="hero-window-card" style="padding:17px 18px 15px;margin-bottom:12px;">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
        '<span class="eyebrow">Заработано салоном за день</span>' +
        '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);">' + esc(fmtDateHuman(d.start)) + '</span>' +
        '</div>' +
        '<div class="hero-figure" style="margin:6px 0 4px;">' + esc(fmtRub(d.total_revenue || 0)) + '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);">' +
        'Оплачено услуг: ' + esc(fmtRub(d.service_revenue || 0)) +
        ' · Начислено команде: ' + esc(fmtRub(teamPayrollTotal)) +
        '</div>' +
        '</div>';
    } else if (ts) {
      html +=
        '<div class="atile strong" style="margin-bottom:12px;">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;">' +
        '<span class="eyebrow">Заработано за сегодня · ' + esc(tsShort || fmtDateHuman(ts.date)) + '</span>' +
        '<button type="button" class="back-btn" style="padding:3px 9px;font-size:10px;" data-act="owner-sal-period" data-period="day">По дням →</button>' +
        '</div>' +
        '<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin-bottom:8px;">' +
        '<span style="font-size:12.5px;color:var(--ink-dim);">Общая касса салона сегодня</span>' +
        '<span class="mono" style="font-size:20px;font-weight:600;color:var(--ink-strong);">' + esc(fmtRub(ts.total_revenue || 0)) + '</span>' +
        '</div>' +
        '<div class="data-row" style="padding:6px 0;"><span style="color:var(--ink-dim);">Начислено команде за день (мастера + админ)</span><span class="mono" style="font-weight:600;">' + esc(fmtRub(ts.team_salary_total || 0)) + '</span></div>' +
        '<div class="data-row" style="padding:6px 0;"><span style="color:var(--ink-dim);">Мастера сегодня (услуги ' + esc(fmtRub(ts.hired_gross_total || 0)) + ')</span><span class="mono">' + esc(fmtRub(ts.hired_salary_total || 0)) + ' ЗП</span></div>' +
        '<div class="data-row" style="padding:6px 0;"><span style="color:var(--ink-dim);">Администратор сегодня</span><span class="mono">' + esc(fmtRub(ts.admins_salary_total || 0)) + (Number(ts.admins_salary_total || 0) > 0 ? ' (в смене)' : ' (выходной)') + '</span></div>' +
        '<div class="data-row" style="padding:6px 0;"><span style="color:var(--ink-dim);">Лично владелец сегодня (100%)</span><span class="mono">' + esc(fmtRub(ts.owner_personal_gross || 0)) + '</span></div>' +
        '</div>';
    }

    html +=
      '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:10px;">' +
      (isDayMode
        ? ('Дата: ' + esc(fmtDateHuman(d.start)))
        : ('Период: ' + esc(fmtDateHuman(d.start)) + ' — ' + esc(fmtDateHuman(d.end)) + (d.payday ? ' · Выплата: ' + esc(fmtDateHuman(d.payday)) : ''))) +
      '</div>' +
      '<div class="kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(teamPayrollTotal)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП команде за день' : 'Итого к выплате команде') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.hired_salary_total)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП мастеров за день' : 'Фонд выплат мастерам') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.admins_salary_total || 0)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП админа за день' : 'ЗП администратора') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.hired_gross_total)) + '</div><div class="kpi-label">' + (isDayMode ? 'Выручка мастеров за день' : 'Выручка мастеров') + '</div></div>' +
      '</div>';

    html += '<div class="section-head-row"><h3 class="section-label">Наёмные мастера</h3><span class="section-rule"></span></div>';
    for (const m of (d.hired_masters || [])) {
      const canConfirm = (os.period === 'pay_cycle' || os.period === 'prev_pay_cycle') && !m.payout_confirmed && m.salary > 0;
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      const mToday = (!isDayMode && ts && ts.by_staff_id) ? ts.by_staff_id[String(m.staff_id)] : null;
      html +=
        '<div class="atile">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px;">' +
        '<div style="display:flex;align-items:center;gap:10px;min-width:0;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name) +
        '<span style="font-weight:600;">' + esc(m.name) + '</span>' +
        '</div>' +
        '<span class="mono" style="font-size:16px;font-weight:600;">' + esc(fmtRub(m.salary)) + '</span>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги после скидок</span><span class="mono">' + esc(fmtRub(m.gross)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Ставка</span><span class="mono">' + esc(m.percent) + '%</span></div>' +
        (mToday
          ? '<div class="data-row"><span style="color:var(--ink-dim);">За сегодня (' + esc(tsShort) + ')</span><span class="mono" style="font-weight:600;">' + esc(fmtRub(mToday.salary || 0)) + ' ЗП · услуги ' + esc(fmtRub(mToday.gross || 0)) + '</span></div>'
          : '') +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;">' +
        '<span class="badge ' + (m.payout_confirmed ? 'badge-ok' : 'badge-accent') + '">' + (m.payout_confirmed ? 'Выплата подтверждена' : (isDayMode ? 'За день' : 'Рассчитано')) + '</span>' +
        (canConfirm
          ? '<button type="button" class="btn btn-primary btn-sm" data-act="confirm-payout" data-sid="' + esc(m.staff_id) + '" data-start="' + esc(d.start) + '" data-end="' + esc(d.end) + '" ' + (os.confirmBusySid === m.staff_id ? 'disabled' : '') + '>Подтвердить перевод</button>'
          : '') +
        '</div>' +
        '</div>';
    }

    if (Array.isArray(d.admins_payroll) && d.admins_payroll.length) {
      html +=
        '<div class="section-head-row">' +
        '<h3 class="section-label">Администратор</h3>' +
        '<span class="section-rule"></span>' +
        '<button type="button" class="section-action" style="background:none;border:none;padding:0;cursor:pointer;font:inherit;color:var(--ink-dim);" data-act="go-tab" data-tab="shifts">График смен →</button>' +
        '</div>';
      for (const adm of d.admins_payroll) {
        const canConfirmAdm = (os.period === 'pay_cycle' || os.period === 'prev_pay_cycle') && !adm.payout_confirmed && adm.salary > 0;
        const shiftPills = Array.isArray(adm.shifts_breakdown) && adm.shifts_breakdown.length
          ? '<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:8px;">' +
            adm.shifts_breakdown.map((shRow) => {
              const p = fmtDateShort(shRow.date);
              const isWorked = Boolean(shRow.worked || shRow.counted);
              const doneMark = isWorked ? ' ✓' : ' · план';
              return (
                '<span class="mono" style="font-size:10px;padding:3px 7px;border-radius:999px;border:1px solid ' +
                (isWorked ? 'var(--line-strong)' : 'var(--line)') +
                ';background:' + (isWorked ? 'rgba(223,255,0,0.22)' : 'transparent') +
                ';color:var(--ink-strong);">' +
                esc(p.dow + ' ' + p.day + ' · ' + (shRow.hours || '10:00–21:00') + doneMark) +
                '</span>'
              );
            }).join('') +
            '</div>'
          : '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);margin-top:6px;">В выбранном периоде рабочих смен в YClients нет.</div>';
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px;">' +
          '<div style="display:flex;align-items:center;gap:10px;min-width:0;">' +
          renderMasterAvatar('', firstNameOf(adm.name, 'АД').slice(0, 2).toUpperCase(), adm.name) +
          '<div><div style="font-weight:600;">' + esc(adm.name) + '</div><div class="mono" style="font-size:10px;color:var(--ink-dim);text-transform:uppercase;">Администратор</div></div>' +
          '</div>' +
          '<span class="mono" style="font-size:16px;font-weight:600;">' + esc(fmtRub(adm.salary)) + '</span>' +
          '</div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Ставка за выход</span><span class="mono">' + esc(fmtRub(adm.shift_rate_rub || 2500)) + ' / смена</span></div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Отработано смен (YClients)</span><span class="mono">' + esc(adm.shifts_worked || 0) + (adm.shifts_scheduled > adm.shifts_worked ? (' из ' + esc(adm.shifts_scheduled) + ' (план ' + esc(fmtRub(adm.projected_salary)) + ')') : '') + '</span></div>' +
          shiftPills +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:10px;flex-wrap:wrap;">' +
          '<span class="badge ' + (adm.payout_confirmed ? 'badge-ok' : 'badge-accent') + '">' + (adm.payout_confirmed ? 'Выплата подтверждена' : 'Рассчитано') + '</span>' +
          (canConfirmAdm
            ? '<button type="button" class="btn btn-primary btn-sm" data-act="confirm-payout" data-sid="' + esc(adm.staff_id) + '" data-start="' + esc(d.start) + '" data-end="' + esc(d.end) + '" ' + (os.confirmBusySid === adm.staff_id ? 'disabled' : '') + '>Подтвердить перевод</button>'
            : '') +
          '</div>' +
          '</div>';
      }
    }

    if (d.owner_personal) {
      const op = d.owner_personal;
      html +=
        '<div class="section-head-row"><h3 class="section-label">Личная выручка владельца</h3><span class="section-rule"></span><span class="section-action">Отдельно от ФОТ</span></div>' +
        '<div class="atile strong">' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
        '<span style="font-weight:600;">' + esc(op.name) + '</span>' +
        '<span class="mono" style="font-size:16px;font-weight:600;">' + esc(fmtRub(op.salary)) + '</span>' +
        '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);">100% личной выручки по оплаченным услугам (' + esc(fmtRub(op.gross)) + ')</div>' +
        (!isDayMode && ts
          ? '<div class="mono" style="font-size:11px;color:var(--ink-strong);margin-top:5px;">За сегодня (' + esc(tsShort) + '): <strong>' + esc(fmtRub(ts.owner_personal_gross || 0)) + '</strong></div>'
          : '') +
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
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    let html =
      '<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:8px;margin-bottom:10px;flex-wrap:wrap;">' +
      '<div><p class="eyebrow">График работы · YClients</p><h1 class="page-title" style="margin-bottom:0;">Смены команды</h1></div>' +
      (isOwner ? '<button type="button" class="back-btn" data-act="open-staff-access">🔑 Доступ сотрудников</button>' : '') +
      '</div>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:14px;">' +
      '<button type="button" class="back-btn" data-act="shifts-nav" data-delta="-7">← −7 дн</button>' +
      '<input type="date" id="owner-shifts-date" class="input mono" style="width:auto;padding:5px 9px;font-size:11px;" value="' + esc(sh.dateFrom) + '">' +
      '<button type="button" class="back-btn" data-act="shifts-nav" data-delta="7">+7 дн →</button>' +
      '</div>';

    if (sh.loading && !sh.data) {
      return html + '<div class="state-box"><p class="state-title">Читаем график команды из YClients…</p></div>';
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

    if (Array.isArray(d.admins) && d.admins.length) {
      html += '<div class="section-head-row"><h3 class="section-label">Администратор</h3><span class="section-rule"></span></div>';
      for (const adm of d.admins) {
        const rateTxt = isOwner ? (' · ' + fmtRub(adm.shift_rate_rub || 2500) + ' / СМЕНА') : '';
        const cntTxt = ' · СМЕН ЗА НЕДЕЛЮ: ' + Number(adm.shifts_count || 0);
        html +=
          '<div class="atile">' +
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;">' +
          '<div style="display:flex;align-items:center;gap:11px;min-width:0;">' +
          renderMasterAvatar('', firstNameOf(adm.name, 'АД').slice(0, 2).toUpperCase(), adm.name) +
          '<div style="min-width:0;">' +
          '<div style="font-weight:600;">' + esc(adm.name) + '</div>' +
          '<div class="mono" style="font-size:10px;color:var(--ink-dim);text-transform:uppercase;">' + esc((adm.rank || 'Администратор') + rateTxt + cntTxt) + '</div>' +
          '</div></div>' +
          (isOwner
            ? '<button type="button" class="back-btn" style="padding:4px 9px;font-size:10.5px;flex-shrink:0;" data-act="go-tab" data-tab="salaries">ЗП →</button>'
            : '') +
          '</div>' +
          '<div class="date-strip" style="margin-bottom:0;">';
        for (const day of (adm.days || [])) {
          const p = fmtDateShort(day.date);
          const hrs = day.is_working && day.slots && day.slots.length
            ? day.slots[0].from + '–' + day.slots[day.slots.length - 1].to
            : 'Вых';
          if (isOwner) {
            html +=
              '<button type="button" class="date-chip" style="min-width:78px;border-color:' + (day.is_working ? 'var(--line-strong)' : 'var(--line)') + ';" data-act="edit-shift" data-sid="' + esc(adm.staff_id) + '" data-date="' + esc(day.date) + '">' +
              '<span class="date-chip-dow">' + esc(p.dow) + ' ' + esc(p.day) + '</span>' +
              '<span class="mono" style="font-size:11px;color:' + (day.is_working ? 'var(--ink-strong)' : 'var(--ink-faint)') + ';margin-top:2px;">' + esc(hrs) + '</span>' +
              '</button>';
          } else {
            html +=
              '<div class="date-chip" style="min-width:78px;cursor:default;border-color:' + (day.is_working ? 'var(--line-strong)' : 'var(--line)') + ';">' +
              '<span class="date-chip-dow">' + esc(p.dow) + ' ' + esc(p.day) + '</span>' +
              '<span class="mono" style="font-size:11px;color:' + (day.is_working ? 'var(--ink-strong)' : 'var(--ink-faint)') + ';margin-top:2px;">' + esc(hrs) + '</span>' +
              '</div>';
          }
        }
        html += '</div></div>';
      }
      html += '<div class="section-head-row"><h3 class="section-label">Мастера</h3><span class="section-rule"></span></div>';
    }

    for (const m of (d.masters || [])) {
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;gap:11px;margin-bottom:10px;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name) +
        '<div style="flex:1;min-width:0;">' +
        '<div style="font-weight:600;">' + esc(m.name) + '</div>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-dim);text-transform:uppercase;">' + esc(m.rank) + '</div>' +
        '</div>' +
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
          '<span class="mono" style="font-size:11px;color:' + (day.is_working ? 'var(--ink-strong)' : 'var(--ink-faint)') + ';margin-top:2px;">' + esc(hrs) + '</span>' +
          (day.bookings_count > 0
            ? '<span class="mono" style="font-size:9px;font-weight:600;color:var(--ink-strong);margin-top:2px;">' + esc(day.bookings_count) + ' зап.</span>'
            : '') +
          '</button>';
      }
      html += '</div></div>';
    }
    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  МОДАЛЬНЫЕ ШТОРКИ: Досье клиента, Редактор смены, Контакты, Профиль
  // ═══════════════════════════════════════════════════════════════════════════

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
        const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
        const canEditMasterNote = Boolean(state.me && (state.me.role === 'master' || state.me.role === 'owner'));
        let movePanelHTML = '';
        if (ds.moveOpen) {
          const masterChips = canManageAll
            ? '<div style="margin-bottom:10px;"><div class="field-label">Мастер записи</div><div class="chip-row">' +
              STAFF_CATALOG.map((st) =>
                '<button type="button" class="service-pill-chip ' + (Number(ds.moveStaffId) === st.id ? 'active' : '') + '" data-act="dossier-move-master" data-sid="' + st.id + '">' + esc(st.short) + '</button>'
              ).join('') +
              '</div></div>'
            : '';
          const slotsRow = ds.moveSlotsLoading
            ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:8px;">Проверяем свободные окна YClients…</div>'
            : (ds.moveSlots && ds.moveSlots.length
                ? '<div style="margin-bottom:10px;"><div class="field-label">Свободные окна YClients</div><div class="chip-row">' +
                  ds.moveSlots.map((tm) =>
                    '<button type="button" class="service-pill-chip mono ' + (ds.moveTime === tm ? 'active' : '') + '" data-act="dossier-move-slot" data-time="' + esc(tm) + '">' + esc(tm) + '</button>'
                  ).join('') +
                  '</div></div>'
                : '');
          movePanelHTML =
            '<div class="atile strong" style="margin-bottom:10px;">' +
            '<div class="eyebrow" style="margin-bottom:8px;">Перенос записи (неразрушающий PUT · сохраняет услуги и скидки)</div>' +
            masterChips +
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">' +
            '<div><label class="field-label" for="dossier-move-date">Дата</label><input id="dossier-move-date" type="date" class="input mono" value="' + esc(ds.moveDate) + '"></div>' +
            '<div><label class="field-label" for="dossier-move-time">Время</label><input id="dossier-move-time" type="time" class="input mono" value="' + esc(ds.moveTime) + '"></div>' +
            '</div>' +
            slotsRow +
            (ds.moveError ? '<div class="banner banner-error">' + esc(ds.moveError) + '</div>' : '') +
            '<div style="display:flex;gap:8px;">' +
            '<button type="button" class="btn btn-surface btn-sm" style="flex:1;" data-act="toggle-dossier-move" ' + (ds.moveBusy ? 'disabled' : '') + '>Отмена</button>' +
            '<button type="button" class="btn btn-accent btn-sm" style="flex:1;font-weight:700;" data-act="submit-staff-move" ' + (ds.moveBusy ? 'disabled' : '') + '>' + (ds.moveBusy ? 'Переносим…' : 'Сохранить перенос') + '</button>' +
            '</div>' +
            '</div>';
        }
        const cancelPanelHTML = ds.cancelConfirmOpen
          ? '<div class="atile" style="border-color:var(--danger-border);margin-bottom:10px;">' +
            '<div style="font-size:12.5px;font-weight:600;margin-bottom:8px;">Отменить визит ' + esc(c.name) + ' (' + esc(fmtDateHuman(rec.date)) + ' · ' + esc(rec.time) + ')?</div>' +
            (ds.moveError ? '<div class="banner banner-error">' + esc(ds.moveError) + '</div>' : '') +
            '<div style="display:flex;gap:8px;">' +
            '<button type="button" class="btn btn-surface btn-sm" style="flex:1;" data-act="toggle-dossier-cancel" ' + (ds.cancelBusy ? 'disabled' : '') + '>Оставить</button>' +
            '<button type="button" class="btn btn-danger btn-sm" style="flex:1;" data-act="submit-staff-cancel" ' + (ds.cancelBusy ? 'disabled' : '') + '>' + (ds.cancelBusy ? 'Отмена…' : 'Удалить из YClients') + '</button>' +
            '</div></div>'
          : '';

        inner =
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:8px;">' +
          '<div>' +
          '<div class="eyebrow">Досье гостя · ' + esc(fmtDateHuman(rec.date)) + ' ' + esc(rec.time) + (rec.master_name ? (' · ' + esc(rec.master_name)) : '') + '</div>' +
          '<h3 style="margin:4px 0 0;font-size:18px;font-weight:600;">' + esc(c.name) + '</h3>' +
          (c.phone ? '<div class="mono" style="font-size:11.5px;color:var(--ink-dim);margin-top:2px;">' + esc(c.phone) + '</div>' : '') +
          '</div>' +
          '<span class="badge ' + (c.status_code === 'regular' ? 'badge-accent' : '') + '">' + esc(c.status_label) + ' (' + esc(c.completed_visits) + ')</span>' +
          '</div>' +
          ((rec.services && rec.services.length)
            ? '<div class="mono" style="font-size:11.5px;color:var(--ink-strong);margin-bottom:10px;">' + esc(rec.services.join(', ')) + (rec.total_cost ? (' · ' + esc(fmtRub(rec.total_cost))) : '') + '</div>'
            : '') +
          '<div style="display:flex;gap:8px;margin-bottom:12px;">' +
          '<button type="button" class="btn ' + (ds.moveOpen ? 'btn-primary' : 'btn-surface') + ' btn-sm" style="flex:1;" data-act="toggle-dossier-move">⇄ Перенести запись</button>' +
          '<button type="button" class="btn btn-outline btn-sm" data-act="toggle-dossier-cancel">✕ Отменить</button>' +
          '</div>' +
          movePanelHTML +
          cancelPanelHTML +
          (c.previous_masters && c.previous_masters.length
            ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:12px;">Предыдущие мастера: ' + esc(c.previous_masters.join(', ')) + '</div>'
            : '') +
          '<div class="card-subtle">' +
          '<div class="field-label">Пожелания самого гостя</div>' +
          '<div style="font-size:13px;color:' + (wishes ? 'var(--ink-strong)' : 'var(--ink-faint)') + ';">' +
          (wishes ? esc(wishes) : 'Гость пока не оставил пожеланий в карте.') +
          '</div></div>' +
          (canEditMasterNote
            ? '<div class="atile strong">' +
              '<label class="field-label" for="master-note-textarea">Личная заметка мастера (видна только вам)</label>' +
              '<textarea id="master-note-textarea" class="textarea" maxlength="2000" placeholder="Насадки, особенности роста волос, формула стрижки…">' +
              esc(ds.noteDraft) +
              '</textarea>' +
              '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;">' +
              '<span class="mono" style="font-size:10px;color:var(--ok-text);">' + esc(ds.noteSavedMsg || 'Доступна только вашему аккаунту') + '</span>' +
              '<button type="button" class="btn btn-primary btn-sm" data-act="save-master-note" ' + (ds.noteSaving ? 'disabled' : '') + '>' +
              (ds.noteSaving ? '…' : 'Сохранить заметку') +
              '</button>' +
              '</div></div>'
            : '') +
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
        '<button type="button" class="back-btn" data-act="close-dossier">Закрыть ✕</button>' +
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
        '<div><div class="eyebrow">Изменение смены</div><div style="font-weight:600;font-size:16px;margin-top:3px;">' + esc(ed.master_name) + ' · ' + esc(fmtDateHuman(ed.date)) + '</div></div>' +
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
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="preview-shift" ' + (ed.busy ? 'disabled' : '') + '>Проверить</button>' +
        '<button type="button" class="btn btn-accent" style="flex:1.25;font-weight:700;" data-act="apply-shift" ' + (ed.busy ? 'disabled' : '') + '>' + (ed.busy ? 'Сохраняем…' : 'Сохранить в YClients') + '</button>' +
        '</div>' +
        '</div></div>'
      );
    }

    if (state.staffBook.open) {
      const sb = state.staffBook;
      const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
      const totalRub = (sb.services || [])
        .filter((s) => sb.selectedServiceIds.includes(Number(s.id)))
        .reduce((acc, s) => acc + Number(s.price_min || 0), 0);
      const totalMin = (sb.services || [])
        .filter((s) => sb.selectedServiceIds.includes(Number(s.id)))
        .reduce((acc, s) => acc + Number(s.duration_min || 60), 0);
      const masterRow = canManageAll
        ? '<div style="margin-bottom:10px;"><div class="field-label">Мастер</div><div class="chip-row">' +
          STAFF_CATALOG.map((st) =>
            '<button type="button" class="service-pill-chip ' + (Number(sb.staffId) === st.id ? 'active' : '') + '" data-act="sbook-master" data-sid="' + st.id + '">' + esc(st.short) + '</button>'
          ).join('') +
          '</div></div>'
        : '';
      const slotsHTML = sb.slotsLoading
        ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:10px;">Загружаем свободные окна мастера…</div>'
        : (sb.slots && sb.slots.length
            ? '<div style="margin-bottom:10px;"><div class="field-label">Свободные слоты YClients</div><div class="chip-row">' +
              sb.slots.map((tm) =>
                '<button type="button" class="service-pill-chip mono ' + (sb.time === tm ? 'active' : '') + '" data-act="sbook-slot" data-time="' + esc(tm) + '">' + esc(tm) + '</button>'
              ).join('') +
              '</div></div>'
            : '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);margin-bottom:10px;">Свободных онлайн-слотов не найдено — проверьте смену или укажите время вручную.</div>');
      const svcsHTML = sb.servicesLoading
        ? '<div class="card-subtle" style="font-size:12px;color:var(--ink-dim);">Загружаем прайс мастера из YClients…</div>'
        : '<div style="max-height:178px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;margin-bottom:10px;">' +
          (sb.services || []).map((svc) => {
            const picked = sb.selectedServiceIds.includes(Number(svc.id));
            return (
              '<button type="button" class="btn ' + (picked ? 'btn-primary' : 'btn-surface') + '" style="justify-content:space-between;padding:10px 12px;border-radius:14px;text-align:left;" data-act="sbook-svc" data-svcid="' + esc(svc.id) + '">' +
              '<span style="font-size:12.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-right:8px;">' + (picked ? '✓ ' : '') + esc(svc.title) + '</span>' +
              '<span class="mono" style="font-size:11px;flex-shrink:0;">' + esc(svc.duration_min) + 'м · ' + esc(fmtRub(svc.price_min)) + '</span>' +
              '</button>'
            );
          }).join('') +
          '</div>';

      return (
        '<div class="modal-backdrop" data-act="close-sbook-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Журнал YClients · Филиал 503759</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Новая запись в график</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-sbook">✕</button>' +
        '</div>' +
        masterRow +
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">' +
        '<div><label class="field-label" for="sbook-date-inp">Дата</label><input id="sbook-date-inp" type="date" class="input mono" value="' + esc(sb.date) + '"></div>' +
        '<div><label class="field-label" for="sbook-time-inp">Время</label><input id="sbook-time-inp" type="time" class="input mono" value="' + esc(sb.time) + '"></div>' +
        '</div>' +
        slotsHTML +
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">' +
        '<div><label class="field-label" for="sbook-name-inp">Имя клиента</label><input id="sbook-name-inp" type="text" class="input" maxlength="80" placeholder="Имя гостя" value="' + esc(sb.clientName) + '"></div>' +
        '<div><label class="field-label" for="sbook-phone-inp">Телефон</label><input id="sbook-phone-inp" type="tel" class="input mono" maxlength="20" placeholder="+7 999 000-00-00" value="' + esc(sb.clientPhone) + '"></div>' +
        '</div>' +
        '<div style="margin-bottom:10px;"><label class="field-label" for="sbook-comment-inp">Комментарий к записи (необязательно)</label><input id="sbook-comment-inp" type="text" class="input" maxlength="240" placeholder="Пожелания / пометка" value="' + esc(sb.comment) + '"></div>' +
        '<div class="field-label">Услуги (' + esc(sb.selectedServiceIds.length) + (totalMin ? (' · ' + totalMin + ' мин · ' + fmtRub(totalRub)) : '') + ')</div>' +
        svcsHTML +
        (sb.error ? '<div class="banner banner-error">' + esc(sb.error) + '</div>' : '') +
        '<button type="button" class="hero-cta-pill" data-act="submit-staff-book" ' + (sb.busy ? 'disabled' : '') + '>' +
        '<span>' + (sb.busy ? 'Создаём запись в YClients…' : ('Записать в YClients' + (totalRub ? (' · ' + fmtRub(totalRub)) : ''))) + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></button>' +
        '</div></div>'
      );
    }

    if (state.staffAccess.open) {
      const sa = state.staffAccess;
      const adminsHTML =
        '<div class="section-head-row" style="margin-top:14px;"><h4 class="section-label">Администраторы журнала</h4><span class="section-rule"></span></div>' +
        '<p style="font-size:11.5px;color:var(--ink-dim);margin:0 0 8px;line-height:1.45;">Видят сетку записей всех мастеров, меняют смены и видят только свою личную ЗП за выходы по графику YClients. Касса и ЗП мастеров скрыты.</p>' +
        ((sa.admins || []).map((adm) => (
          '<div class="atile" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
          '<div><div style="font-weight:600;font-size:13px;">' + esc(adm.label || 'Администратор') + '</div>' +
          '<div class="mono" style="font-size:11.5px;color:var(--ink-dim);margin-top:2px;">' + esc(adm.phone || adm.email || '') + ' · ' + esc(fmtRub(adm.shift_rate_rub || 2500)) + '/смена</div></div>' +
          '<button type="button" class="back-btn" data-act="delete-admin-access" data-aid="' + esc(adm.id) + '" ' + (sa.adminBusy ? 'disabled' : '') + '>Удалить</button>' +
          '</div>'
        )).join('')) +
        '<div class="atile">' +
        '<div class="field-label">Добавить / обновить администратора и ставку за выход</div>' +
        '<div style="display:grid;grid-template-columns:1.35fr 0.85fr;gap:8px;margin-bottom:8px;">' +
        '<input id="sa-admin-phone-inp" type="tel" class="input mono" placeholder="+7 928 014-43-56" value="' + esc(sa.adminPhoneDraft) + '">' +
        '<input id="sa-admin-rate-inp" type="number" class="input mono" min="0" step="100" placeholder="2500 ₽" value="' + esc(sa.adminRateDraft) + '">' +
        '</div>' +
        '<button type="button" class="btn btn-accent btn-sm btn-full" style="font-weight:700;" data-act="save-admin-access" ' + (sa.adminBusy ? 'disabled' : '') + '>' + (sa.adminBusy ? 'Сохраняем…' : 'Сохранить администратора') + '</button>' +
        '</div>';

      return (
        '<div class="modal-backdrop" data-act="close-staff-access-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Роли сотрудников · Яндекс ID и Telegram</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Доступ мастеров и админа</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-staff-access">✕</button>' +
        '</div>' +
        '<p style="font-size:12px;color:var(--ink-dim);margin:0 0 12px;line-height:1.45;">Сотрудник автоматически получает свой кабинет при входе через <strong>Яндекс ID</strong> или <strong>Telegram</strong> по номеру телефона.</p>' +
        (sa.loading
          ? '<div class="state-box"><p class="state-title">Загружаем карточки сотрудников…</p></div>'
          : (sa.items || []).map((m) => {
              const isEd = Number(sa.editingSid) === Number(m.staff_id);
              return (
                '<div class="atile">' +
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
                '<div><div style="font-weight:600;">' + esc(m.name) + '</div>' +
                '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:2px;">' +
                esc(m.phone_masked || 'Телефон не задан') + (m.email ? (' · ' + esc(m.email)) : '') +
                '</div></div>' +
                '<button type="button" class="back-btn" data-act="edit-staff-access" data-sid="' + esc(m.staff_id) + '">' + (isEd ? 'Скрыть' : 'Изменить') + '</button>' +
                '</div>' +
                (isEd
                  ? '<div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line);">' +
                    '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">' +
                    '<div><label class="field-label" for="sa-phone-inp">Телефон мастера</label><input id="sa-phone-inp" type="tel" class="input mono" placeholder="+7 9XX XXX-XX-XX" value="' + esc(sa.phoneDraft) + '"></div>' +
                    '<div><label class="field-label" for="sa-email-inp">Почта Яндекс ID</label><input id="sa-email-inp" type="email" class="input mono" placeholder="login@yandex.ru" value="' + esc(sa.emailDraft) + '"></div>' +
                    '</div>' +
                    '<button type="button" class="btn btn-accent btn-sm btn-full" style="font-weight:700;" data-act="save-staff-access" ' + (sa.busy ? 'disabled' : '') + '>' + (sa.busy ? 'Сохраняем…' : 'Сохранить доступ мастера') + '</button>' +
                    '</div>'
                  : '') +
                '</div>'
              );
            }).join('') + adminsHTML) +
        (sa.error ? '<div class="banner banner-error">' + esc(sa.error) + '</div>' : '') +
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
        '<div><p class="eyebrow">Мужская Эстетика</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Контакты салона</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<a class="contact-row" href="tel:+79624476747">' +
        '<span class="contact-icon-circle">' + navIconSVG('phone') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">+7 (962) 447-67-47</div><div style="font-size:11.5px;color:var(--ink-dim);">Позвонить · ежедневно 10:00–21:00</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://t.me/+79624476747" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle" style="background:var(--accent);color:var(--accent-ink);">' + navIconSVG('chat') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">Telegram салона</div><div style="font-size:11.5px;color:var(--ink-dim);">+7 962 447-67-47</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://wa.me/79624476747" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle">' + navIconSVG('chat-fab') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">WhatsApp салона</div><div style="font-size:11.5px;color:var(--ink-dim);">+7 962 447-67-47</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://yandex.com/maps/org/cuts_shaves/20695024342/" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle">' + navIconSVG('pin') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">Ставрополь, ул. Лермонтова, 343</div><div style="font-size:11.5px;color:var(--ink-dim);">Открыть на Яндекс Картах</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="' + esc(MAIN_SITE_URL) + '" target="_blank" rel="noopener">' +
        '<span class="contact-icon-circle">' + navIconSVG('globe') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">malesthetic.pro</div><div style="font-size:11.5px;color:var(--ink-dim);">Главный сайт салона</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '</div></div>'
      );
    }

    if (state.modal.type === 'friends') {
      const cd = state.card.data || {};
      const ref = cd.referral || {};
      const disc = ref.discount_percent || 15;
      const ttl = ref.code_ttl_days || 30;
      const refCode = ref.code || '';
      const refLink = ref.link || ('https://t.me/' + BOT_USERNAME);
      const shareText = 'Приглашаю в барбершоп «Мужская Эстетика» (Ставрополь, Лермонтова, 343)! Переходи по моей ссылке — после первого визита оба получим скидку −' + disc + '% на стрижку:';
      const tgShareUrl = 'https://t.me/share/url?url=' + encodeURIComponent(refLink) + '&text=' + encodeURIComponent(shareText);
      const waShareUrl = 'https://wa.me/?text=' + encodeURIComponent(shareText + ' ' + refLink);
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">' +
        '<div><p class="eyebrow">Реферальная программа</p><h3 style="margin:3px 0 0;font-size:19px;font-weight:600;">Приведи друга · −' + esc(disc) + '%</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<div class="hero-window-card" style="padding:16px;margin-bottom:12px;">' +
        '<div style="font-size:13px;color:var(--ink);line-height:1.5;margin-bottom:12px;">Поделитесь персональной ссылкой с другом. После его первого визита в «Мужскую Эстетику» <strong>вы оба получите промокод −' + esc(disc) + '%</strong> на следующую стрижку (срок действия ' + esc(ttl) + ' дней).</div>' +
        (refCode
          ? '<div class="data-row" style="padding-top:0;"><span style="color:var(--ink-dim);">Ваш код</span><span class="mono" style="font-weight:600;">' + esc(refCode) + '</span></div>'
          : '') +
        '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:10px 0 12px;">' +
        '<div class="card-subtle" style="margin:0;text-align:center;"><div class="mono" style="font-size:18px;font-weight:600;">' + esc(ref.granted || 0) + '</div><div style="font-size:11px;color:var(--ink-dim);">Пришли по ссылке</div></div>' +
        '<div class="card-subtle" style="margin:0;text-align:center;"><div class="mono" style="font-size:18px;font-weight:600;">' + esc(ref.pending || 0) + '</div><div style="font-size:11px;color:var(--ink-dim);">Ожидают визита</div></div>' +
        '</div>' +
        '<button type="button" class="hero-cta-pill" data-act="copy-ref-link" data-link="' + esc(refLink) + '">' +
        '<span>Скопировать ссылку</span>' +
        '</button>' +
        '</div>' +
        '<div style="display:flex;gap:8px;">' +
        '<a class="btn btn-primary" style="flex:1;" href="' + esc(tgShareUrl) + '" target="_blank" rel="noopener">В Telegram</a>' +
        '<a class="btn btn-surface" style="flex:1;" href="' + esc(waShareUrl) + '" target="_blank" rel="noopener">В WhatsApp</a>' +
        '</div>' +
        '</div></div>'
      );
    }

    if (state.modal.type === 'shop') {
      const cd = state.card.data || {};
      const cat = cd.catalog || { certificates: [{ amount: 2000 }, { amount: 3000 }, { amount: 5000 }] };
      const certs = cd.certificates || [];
      const cf = state.card.certForm;
      const pickedAmt = Number(cf.amount || 3000);
      const ch = cf.channel || 'telegram';
      const contactLabel =
        ch === 'email'
          ? 'E-mail для отправки сертификата'
          : (ch === 'whatsapp' ? 'Номер WhatsApp получателя' : 'Telegram получателя (@username или +7...)');
      const contactPlaceholder =
        ch === 'email'
          ? 'example@mail.ru'
          : (ch === 'whatsapp' ? '+7 999 000-00-00' : '@username или +7 999 000-00-00');
      const contactInputType = ch === 'email' ? 'email' : (ch === 'whatsapp' ? 'tel' : 'text');

      const contactDigits = String(cf.contact || '').replace(/\D/g, '');
      const contactHasPhone = contactDigits.length === 11 && (contactDigits[0] === '7' || contactDigits[0] === '8');
      const needsReceiptField = ch === 'telegram' && !contactHasPhone && !(state.me && state.me.phone_linked);

      let certsHTML = '';
      if (certs.length) {
        certsHTML += '<div class="section-head-row" style="margin-top:14px;"><h4 class="section-label">Мои сертификаты</h4><span class="section-rule"></span></div>';
        for (const c of certs) {
          const chName = c.delivery_channel === 'email' ? 'Почта' : (c.delivery_channel === 'whatsapp' ? 'WhatsApp' : (c.delivery_channel === 'telegram' ? 'Telegram' : ''));
          certsHTML +=
            '<div class="atile">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;">' +
            '<span style="font-weight:600;">Сертификат ' + esc(fmtRub(c.amount)) + '</span>' +
            '<span class="badge ' + (c.status === 'active' ? 'badge-accent' : '') + '">' + esc(c.status_label) + '</span>' +
            '</div>' +
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
            '<span class="mono" style="font-size:12px;">Код: ' + esc(c.code) + ' · до ' + esc(fmtDateHuman(c.expires_at)) + '</span>' +
            '<button type="button" class="back-btn" data-act="copy-cert-code" data-code="' + esc(c.code) + '">Копировать</button>' +
            '</div>' +
            (chName && c.delivery_contact
              ? '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);margin-top:4px;">Доставка: ' + esc(chName) + ' · ' + esc(c.delivery_contact) + '</div>'
              : '') +
            '</div>';
        }
      }
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Онлайн-покупка · ЮKassa</p><h3 style="margin:3px 0 0;font-size:19px;font-weight:600;">Подарочный сертификат</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<p style="font-size:12px;color:var(--ink-dim);margin:0 0 10px;line-height:1.45;">Выберите номинал и укажите, куда отправить электронный сертификат. Действует 12 месяцев на любые услуги салона.</p>' +
        '<div class="field-label">1. Выберите номинал</div>' +
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:12px;">' +
        (cat.certificates || [{ amount: 2000 }, { amount: 3000 }, { amount: 5000 }]).map((item) => {
          const isSel = Number(item.amount) === pickedAmt;
          return (
            '<button type="button" class="btn ' + (isSel ? 'btn-primary' : 'btn-surface') + '" style="flex-direction:column;padding:12px 6px;border-radius:16px;min-height:58px;' + (isSel ? 'box-shadow:0 6px 18px rgba(0,0,0,0.16);' : '') + '" data-act="cert-nominal" data-amount="' + esc(item.amount) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
            '<span class="mono" style="font-size:13.5px;font-weight:700;">' + esc(fmtRub(item.amount)) + '</span>' +
            '<span style="font-size:9px;opacity:0.78;margin-top:3px;">' + (isSel ? 'Выбрано' : 'Выбрать') + '</span>' +
            '</button>'
          );
        }).join('') +
        '</div>' +
        '<div class="field-label">2. Куда отправить электронный сертификат</div>' +
        '<div class="seg-tabs" style="margin-bottom:10px;">' +
        '<button type="button" class="seg-tab ' + (ch === 'telegram' ? 'active' : '') + '" data-act="cert-channel" data-ch="telegram">Telegram</button>' +
        '<button type="button" class="seg-tab ' + (ch === 'whatsapp' ? 'active' : '') + '" data-act="cert-channel" data-ch="whatsapp">WhatsApp</button>' +
        '<button type="button" class="seg-tab ' + (ch === 'email' ? 'active' : '') + '" data-act="cert-channel" data-ch="email">Почта</button>' +
        '</div>' +
        '<div style="margin-bottom:10px;">' +
        '<label class="field-label" for="cert-contact-inp">' + esc(contactLabel) + '</label>' +
        '<input id="cert-contact-inp" type="' + contactInputType + '" class="input mono" maxlength="140" placeholder="' + esc(contactPlaceholder) + '" value="' + esc(cf.contact) + '">' +
        '</div>' +
        '<div style="margin-bottom:10px;">' +
        '<label class="field-label" for="cert-recipient-inp">Имя получателя (необязательно)</label>' +
        '<input id="cert-recipient-inp" type="text" class="input" maxlength="80" placeholder="Кому оформляем сертификат" value="' + esc(cf.recipientName) + '">' +
        '</div>' +
        (needsReceiptField
          ? '<div style="margin-bottom:10px;">' +
            '<label class="field-label" for="cert-receipt-inp">Ваш телефон или E-mail для чека ЮKassa (54-ФЗ)</label>' +
            '<input id="cert-receipt-inp" type="text" class="input mono" maxlength="120" placeholder="+7 999 000-00-00 или mail@ru" value="' + esc(cf.receiptContact) + '">' +
            '</div>'
          : '') +
        (cf.error ? '<div class="banner banner-error">' + esc(cf.error) + '</div>' : '') +
        '<button type="button" class="hero-cta-pill" data-act="submit-cert-pay" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
        '<span>' + (state.card.purchaseBusy ? 'Переходим в ЮKassa…' : ('Оплатить ' + fmtRub(pickedAmt) + ' · ЮKassa')) + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></button>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-dim);text-align:center;margin-top:8px;">СБП · Банковская карта · T-Pay · SberPay · ЮMoney</div>' +
        certsHTML +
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
        '<h3 class="page-title" style="margin-bottom:10px;">Отменить запись?</h3>' +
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

    if (state.modal.type === 'link_phone') {
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Синхронизация · YClients</p><h3 style="margin:3px 0 0;font-size:19px;font-weight:600;">Определите ваш номер</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 16px;line-height:1.5;">Подтвердите номер в 1 касание через <strong>Яндекс ID</strong> (работает без VPN) — приложение сразу подтянет историю визитов и бонусы YClients, а MAYA сможет записывать вас автоматически.</p>' +
        '<button type="button" class="hero-cta-pill" data-act="start-yandex-login" style="margin-bottom:10px;gap:10px;">' +
        renderYandexBadgeHTML() +
        '<span>Подтвердить через Яндекс ID</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></button>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="tg-link-phone" style="margin-bottom:6px;">' +
        (state.watchingTgPhone ? 'Ожидаем контакт из Telegram…' : 'Или поделиться через Telegram') +
        '</button>' +
        (state.watchingTgPhone
          ? '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);text-align:center;margin-top:4px;"><span class="awaiting-pulse-dot"></span>Нажмите «📱 Поделиться номером» внизу экрана в Telegram</div>'
          : '') +
        '</div></div>'
      );
    }

    if (state.modal.type === 'logout') {
      const me = state.me || {};
      const isStaffOrOwner = me.role === 'master' || me.role === 'owner';
      const isAdmin = me.role === 'admin';
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<p class="eyebrow">Профиль · ' + esc(ROLE_TITLES[me.role] || 'Гость') + '</p>' +
        '<h3 class="page-title" style="margin-bottom:4px;">' + esc(me.display_name || 'Мужская Эстетика') + '</h3>' +
        (me.phone_masked ? '<div class="mono" style="font-size:12px;color:var(--ink-dim);margin-bottom:12px;">' + esc(me.phone_masked) + '</div>' : '') +
        '<div style="display:flex;flex-direction:column;gap:8px;margin:12px 0;">' +
        (!me.phone_linked ? '<button type="button" class="btn btn-accent btn-full" data-act="open-link-phone">Подтвердить номер телефона</button>' : '') +
        '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="card">Профиль и сертификаты</button>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="open-friends">Приведи друга · −15%</button>' +
        (isAdmin
          ? '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="schedule">Сетка записей YClients</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="salary">Личная зарплата</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="shifts">Смены мастеров</button>'
          : '') +
        (isStaffOrOwner
          ? '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="schedule">Рабочий график YClients</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="notifications">Настройки Web Push уведомлений</button>'
          : '') +
        '</div>' +
        '<div style="display:flex;gap:8px;margin-top:10px;">' +
        '<button type="button" class="btn btn-outline" style="flex:1;" data-act="close-modal">Закрыть</button>' +
        '<button type="button" class="btn btn-danger" style="flex:1;" data-act="confirm-logout">Выйти</button>' +
        '</div></div></div>'
      );
    }

    return '';
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ОСНОВНОЙ РЕНДЕР ЕДИНОЙ ОБОЛОЧКИ И НИЖНЕЙ ПАНЕЛИ ОТ КРАЯ ДО КРАЯ
  // ═══════════════════════════════════════════════════════════════════════════

  function renderWorkspaceSubbar(role, activeView) {
    if (!WORKSPACE_VIEWS.includes(activeView)) return '';
    const items =
      role === 'owner'
        ? [
            { id: 'schedule', label: 'График YClients' },
            { id: 'overview', label: 'Обзор' },
            { id: 'salaries', label: 'Зарплаты' },
            { id: 'shifts', label: 'Смены' },
            { id: 'notifications', label: 'Push' },
          ]
        : (role === 'admin'
            ? [
                { id: 'schedule', label: 'График YClients' },
                { id: 'salary', label: 'Зарплата' },
                { id: 'shifts', label: 'Смены' },
              ]
            : [
                { id: 'schedule', label: 'График YClients' },
                { id: 'salary', label: 'Зарплата' },
                { id: 'notifications', label: 'Push' },
              ]);
    let out = '<div class="workspace-subbar">';
    for (const it of items) {
      out +=
        '<button type="button" class="workspace-pill ' + (it.id === activeView ? 'active' : '') + '" data-act="go-tab" data-tab="' + esc(it.id) + '">' +
        esc(it.label) +
        '</button>';
    }
    out += '</div>';
    return out;
  }

  function renderAuthedApp() {
    const me = state.me;
    const role = me.role;
    const tabs = MAIN_BOTTOM_TABS;
    const isChat = state.activeTab === 'chat';
    const isSchedule = state.activeTab === 'schedule';
    const isWorkspace = WORKSPACE_VIEWS.includes(state.activeTab);

    let mainInner = '';
    if (state.activeTab === 'book') mainInner = renderUnifiedHomeTab();
    else if (state.activeTab === 'records') mainInner = renderRecordsTab();
    else if (state.activeTab === 'card') mainInner = renderGuestCardTab();
    else if (state.activeTab === 'chat') mainInner = renderGuestChatTab();
    else if (state.activeTab === 'schedule') mainInner = renderMasterScheduleTab();
    else if (state.activeTab === 'salary') mainInner = renderMasterSalaryTab();
    else if (state.activeTab === 'notifications') mainInner = renderMasterNotificationsTab();
    else if (state.activeTab === 'overview') mainInner = renderOwnerOverviewTab();
    else if (state.activeTab === 'salaries') mainInner = renderOwnerSalariesTab();
    else if (state.activeTab === 'shifts') mainInner = renderOwnerShiftsTab();
    else mainInner = renderUnifiedHomeTab();

    if (isWorkspace) {
      mainInner = renderWorkspaceSubbar(role, state.activeTab) + mainInner;
    }

    // Плавающие кнопки на Главной (в точности по референсу: справа круглая кнопка чата, слева у сотрудников — капсула рабочего кабинета)
    const showHomeFloats =
      state.activeTab === 'book' &&
      !state.booking.wizardOpen &&
      state.booking.step === 1 &&
      !state.booking.rescheduleRecord;
    const fabHTML = showHomeFloats
      ? '<button type="button" class="chat-fab-btn" data-act="go-tab" data-tab="chat" title="AI-ассистент и чат" aria-label="Чат">' +
        navIconSVG('chat-fab') +
        '<span class="chat-fab-dot"></span>' +
        '</button>' +
        ((role === 'master' || role === 'owner' || role === 'admin')
          ? '<button type="button" class="work-switch-pill" data-act="go-tab" data-tab="schedule">' +
            navIconSVG('switch') +
            '<span>' + (role === 'owner' ? 'График · Кабинет' : 'График и ЗП') + '</span>' +
            '</button>'
          : '')
      : '';

    const shellClasses = [
      'app-shell',
      state.keyboardOpen ? 'kbd-open' : '',
      state.navShrunk ? 'nav-shrunk' : '',
    ].filter(Boolean).join(' ');

    return (
      '<div class="' + shellClasses + '">' +
      renderTopbar(me) +
      (isChat
        ? mainInner
        : '<main class="screen-scroll' + (isSchedule ? ' tight-pad' : '') + '">' + mainInner + '</main>') +
      fabHTML +
      '<div id="me-bottom-dock-slot"></div>' +
      renderModalLayer() +
      '</div>'
    );
  }

  // ─── Жидкий КРУГ нижнего меню (чёрная капсула + салатовый круг #DFFF00 46x46, 60fps как на видео) ───

  const navLiquid = {
    dockEl: null,
    trackEl: null,
    headEl: null,
    b1El: null,
    b2El: null,
    tailEl: null,
    rimEl: null,
    tabEls: [],
    tabsSig: '',
    activeIdx: -1,
    headPos: 0,
    tailPos: 0,
    fromHead: 0,
    fromTail: 0,
    toIdx: 0,
    t0: 0,
    rafId: 0,
    popTimer: 0,
  };

  function easeLiquidNav(x) {
    // cubic-bezier(0.32, 0, 0.14, 1) — плавное перетекание жидкого круга без рывков
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let lo = 0;
    let hi = 1;
    let u = x;
    for (let i = 0; i < 20; i++) {
      u = (lo + hi) * 0.5;
      const inv = 1 - u;
      const bx = 3 * inv * inv * u * 0.32 + 3 * inv * u * u * 0.14 + u * u * u;
      if (bx < x) lo = u;
      else hi = u;
    }
    const inv = 1 - u;
    return 3 * inv * u * u + u * u * u;
  }

  function getLiquidTrackStepPx() {
    const n = Math.max(2, navLiquid.tabEls.length);
    const trackW = (navLiquid.trackEl && navLiquid.trackEl.clientWidth) || 292;
    return Math.max(46, (trackW - 46) / (n - 1));
  }

  function paintLiquidNavFrame(hSlot, tSlot, motionIntensity, jellyBounce) {
    navLiquid.headPos = hSlot;
    navLiquid.tailPos = tSlot;
    const stepPx = getLiquidTrackStepPx();
    const hx = hSlot * stepPx;
    const tx = tSlot * stepPx;
    const dist = Math.abs(hx - tx);
    const pinch = Math.min(1, dist / 64);

    // При слиянии в финальной точке круг слегка «пружинит» живой каплей
    const jx = (1 + (jellyBounce || 0) * 0.06).toFixed(4);
    const jy = (1 - (jellyBounce || 0) * 0.05).toFixed(4);
    const b1x = tx + (hx - tx) * 0.67;
    const b2x = tx + (hx - tx) * 0.34;
    const midScale = (1 - 0.26 * pinch).toFixed(4);
    const tailScale = (1 - 0.12 * pinch).toFixed(4);

    if (navLiquid.headEl) {
      navLiquid.headEl.style.transform = 'translate3d(' + hx.toFixed(2) + 'px,0,0) scale(' + jx + ',' + jy + ')';
    }
    if (navLiquid.b1El) {
      navLiquid.b1El.style.transform = 'translate3d(' + b1x.toFixed(2) + 'px,0,0) scale(' + midScale + ')';
    }
    if (navLiquid.b2El) {
      navLiquid.b2El.style.transform = 'translate3d(' + b2x.toFixed(2) + 'px,0,0) scale(' + midScale + ')';
    }
    if (navLiquid.tailEl) {
      navLiquid.tailEl.style.transform = 'translate3d(' + tx.toFixed(2) + 'px,0,0) scale(' + tailScale + ')';
    }
    if (navLiquid.rimEl) {
      const centerPx = (hx + tx) * 0.5 + 23 - 29;
      navLiquid.rimEl.style.transform = 'translate3d(' + centerPx.toFixed(2) + 'px,0,0)';
      navLiquid.rimEl.style.opacity = (0.45 + 0.52 * Math.max(pinch, motionIntensity || 0)).toFixed(3);
    }

    const minX = Math.min(hx, tx) + 4;
    const maxX = Math.max(hx, tx) + 42;
    const n = navLiquid.tabEls.length;
    for (let i = 0; i < n; i++) {
      const btn = navLiquid.tabEls[i];
      if (!btn) continue;
      const iconCenter = i * stepPx + 23;
      const covered = iconCenter >= minX && iconCenter <= maxX;
      btn.style.color = covered ? '#101012' : 'rgba(244, 240, 235, 0.80)';
    }
  }

  function triggerLiquidNavPop(idx) {
    if (navLiquid.popTimer) clearTimeout(navLiquid.popTimer);
    for (let i = 0; i < navLiquid.tabEls.length; i++) {
      const el = navLiquid.tabEls[i];
      if (el) el.classList.toggle('is-popping', i === idx);
    }
    navLiquid.popTimer = setTimeout(() => {
      for (let i = 0; i < navLiquid.tabEls.length; i++) {
        if (navLiquid.tabEls[i]) navLiquid.tabEls[i].classList.remove('is-popping');
      }
    }, 440);
  }

  function buildPersistentBottomDock(tabs) {
    const wrap = document.createElement('div');
    wrap.id = 'me-bottom-dock';
    wrap.className = 'bottom-bar-wrap';

    let tabsButtons = '';
    for (const t of tabs) {
      tabsButtons +=
        '<button type="button" class="nav-tab" data-act="go-tab" data-tab="' + esc(t.id) + '" aria-label="' + esc(t.label) + '" title="' + esc(t.label) + '">' +
        navIconSVG(t.icon) +
        '</button>';
    }

    wrap.innerHTML =
      '<svg class="nav-goo-svg" aria-hidden="true">' +
      '<defs>' +
      '<filter id="me-nav-goo" x="-30%" y="-90%" width="160%" height="280%" color-interpolation-filters="sRGB">' +
      '<feGaussianBlur in="SourceGraphic" stdDeviation="6.5" result="navBlur"></feGaussianBlur>' +
      '<feColorMatrix in="navBlur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 24 -11"></feColorMatrix>' +
      '</filter>' +
      '</defs>' +
      '</svg>' +
      '<div class="nav-rim-track" aria-hidden="true"><div class="nav-rim-glow"></div></div>' +
      '<div class="nav-goo-track" aria-hidden="true">' +
      '<div class="nav-circle nav-circle-tail"></div>' +
      '<div class="nav-circle nav-circle-b2"></div>' +
      '<div class="nav-circle nav-circle-b1"></div>' +
      '<div class="nav-circle nav-circle-head"></div>' +
      '</div>' +
      '<nav class="bottom-nav" aria-label="Основная навигация">' +
      tabsButtons +
      '</nav>';

    navLiquid.dockEl = wrap;
    navLiquid.trackEl = wrap.querySelector('.nav-goo-track');
    navLiquid.headEl = wrap.querySelector('.nav-circle-head');
    navLiquid.b1El = wrap.querySelector('.nav-circle-b1');
    navLiquid.b2El = wrap.querySelector('.nav-circle-b2');
    navLiquid.tailEl = wrap.querySelector('.nav-circle-tail');
    navLiquid.rimEl = wrap.querySelector('.nav-rim-glow');
    navLiquid.tabEls = Array.from(wrap.querySelectorAll('.nav-tab'));
    return wrap;
  }

  function syncPersistentBottomDock(slotEl) {
    if (!slotEl || !state.me) return;
    const tabs = MAIN_BOTTOM_TABS;
    const sig = tabs.map((t) => t.id).join('|');
    const isWorkspace = WORKSPACE_VIEWS.includes(state.activeTab);
    const highlightedBottomTab = isWorkspace ? 'card' : state.activeTab;
    const targetIdx = Math.max(0, tabs.findIndex((t) => t.id === highlightedBottomTab));

    if (!navLiquid.dockEl || navLiquid.tabsSig !== sig) {
      if (navLiquid.rafId) {
        cancelAnimationFrame(navLiquid.rafId);
        navLiquid.rafId = 0;
      }
      navLiquid.tabsSig = sig;
      navLiquid.activeIdx = targetIdx;
      navLiquid.headPos = targetIdx;
      navLiquid.tailPos = targetIdx;
      buildPersistentBottomDock(tabs);
    }

    slotEl.replaceWith(navLiquid.dockEl);
    navLiquid.dockEl.classList.toggle('is-shrunk', Boolean(state.navShrunk));

    for (let i = 0; i < navLiquid.tabEls.length; i++) {
      navLiquid.tabEls[i].classList.toggle('active', i === targetIdx);
    }

    if (navLiquid.activeIdx !== targetIdx) {
      const fromH = navLiquid.headPos;
      const fromT = navLiquid.tailPos;
      navLiquid.activeIdx = targetIdx;
      navLiquid.fromHead = fromH;
      navLiquid.fromTail = fromT;
      navLiquid.toIdx = targetIdx;
      navLiquid.t0 = 0;
      if (navLiquid.rafId) cancelAnimationFrame(navLiquid.rafId);

      const D = 460;
      const LAG = 95;
      const SETTLE = 140;
      const step = (now) => {
        if (!navLiquid.t0) navLiquid.t0 = now;
        const ms = now - navLiquid.t0;
        const ph = easeLiquidNav(Math.max(0, Math.min(1, ms / D)));
        const pt = easeLiquidNav(Math.max(0, Math.min(1, (ms - LAG) / D)));
        const h = navLiquid.fromHead + (navLiquid.toIdx - navLiquid.fromHead) * ph;
        let tl = navLiquid.fromTail + (navLiquid.toIdx - navLiquid.fromTail) * pt;
        // Максимальное растяжение жидкой перемычки между двумя кругами — 1.04 шага, чтобы капля тянулась восьмёркой и не рвалась
        if (Math.abs(h - tl) > 1.04) {
          tl = h > tl ? (h - 1.04) : (h + 1.04);
        }
        const bell = Math.sin(Math.min(1, ms / (D + LAG)) * Math.PI);
        let jelly = 0;
        if (ms > D) {
          const st = Math.min(1, (ms - D) / (LAG + SETTLE));
          jelly = Math.sin(st * Math.PI * 2) * (1 - st);
        }
        paintLiquidNavFrame(h, tl, bell, jelly);
        if (ms < D + LAG + SETTLE) {
          navLiquid.rafId = requestAnimationFrame(step);
        } else {
          navLiquid.rafId = 0;
          paintLiquidNavFrame(navLiquid.toIdx, navLiquid.toIdx, 0, 0);
        }
      };
      navLiquid.rafId = requestAnimationFrame(step);
    } else if (!navLiquid.rafId) {
      paintLiquidNavFrame(targetIdx, targetIdx, 0, 0);
    }
  }

  function currentViewKey() {
    if (!state.standalone) return 'gate';
    if (state.authStatus !== 'authed' || !state.me) return 'auth:' + state.authStatus;
    return [
      state.me.role,
      state.activeTab,
      state.booking.wizardOpen ? 'w1' : 'w0',
      state.booking.step,
      Boolean(state.booking.rescheduleRecord),
    ].join(':');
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

    const viewKey = currentViewKey();
    const viewChanged = viewKey !== lastViewKey;
    if (viewChanged) {
      state.navShrunk = false;
    }
    const prevScroller = root.querySelector('.screen-scroll');
    const savedScrollTop = prevScroller && !viewChanged ? prevScroller.scrollTop : 0;
    const prevYcScroll = root.querySelector('.yc-grid-scroll');
    const savedYcLeft = prevYcScroll && !viewChanged ? prevYcScroll.scrollLeft : 0;
    lastViewKey = viewKey;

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
    if (state.oauthReturnStatus) {
      html = renderOAuthReturnBridge();
    } else if (!state.standalone) {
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

    if (navLiquid.dockEl && navLiquid.dockEl.parentNode) {
      navLiquid.dockEl.parentNode.removeChild(navLiquid.dockEl);
    }

    root.innerHTML = html;

    const dockSlot = document.getElementById('me-bottom-dock-slot');
    if (dockSlot) {
      syncPersistentBottomDock(dockSlot);
    }

    const nextScroller = root.querySelector('.screen-scroll');
    if (nextScroller && savedScrollTop > 0) {
      nextScroller.__programmaticScrollUntil = Date.now() + 120;
      nextScroller.scrollTop = savedScrollTop;
      navScrollMemory.lastY.set(nextScroller, savedScrollTop);
    }
    const nextYcScroll = root.querySelector('.yc-grid-scroll');
    if (nextYcScroll && savedYcLeft > 0) {
      nextYcScroll.scrollLeft = savedYcLeft;
    }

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
    if (!btn) {
      // Нажатие на пустую ячейку часовой колонки мастера в сетке YClients открывает создание записи на этот час/полчаса
      const trackEl = e.target.closest && e.target.closest('.yc-col-track[data-track-sid]');
      if (trackEl && !e.target.closest('.yc-appt') && state.me && (state.me.role === 'master' || state.me.role === 'owner' || state.me.role === 'admin')) {
        const sid = Number(trackEl.getAttribute('data-track-sid') || 0);
        const rect = trackEl.getBoundingClientRect();
        const relY = Math.max(0, (e.clientY || rect.top) - rect.top - 10);
        const rawMin = 10 * 60 + Math.round((relY / 66) * 60 / 30) * 30;
        const clampedMin = Math.max(10 * 60, Math.min(20 * 60 + 30, rawMin));
        openStaffBookModal(sid, minToHHMM(clampedMin));
      }
      return;
    }
    const act = btn.getAttribute('data-act');
    if (act === 'commit-slot' || act === 'start-yandex-login' || act === 'start-tg-oauth') {
      triggerHaptic('medium');
    } else if (act === 'go-tab' || act === 'pick-auth-cut' || act === 'filter-auth-cuts' || act === 'shuffle-auth-cuts' || act === 'pick-date') {
      triggerHaptic('selection');
    } else {
      triggerHaptic('light');
    }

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

    if (act === 'start-yandex-login') {
      startYandexLogin();
    } else if (act === 'pick-auth-cut') {
      const cid = btn.getAttribute('data-cid') || '';
      if (cid) {
        state.authLookbookHeroId = cid;
        try { if (navigator.vibrate) navigator.vibrate(6); } catch (_e) {}
        render();
      }
    } else if (act === 'filter-auth-cuts') {
      const fk = btn.getAttribute('data-cut-filter') || 'all';
      state.authLookbookFilter = fk;
      const pool = fk === 'all' ? AUTH_LOOKBOOK_CUTS : AUTH_LOOKBOOK_CUTS.filter((c) => c.style === fk);
      if (pool.length) state.authLookbookHeroId = pool[0].id;
      try { if (navigator.vibrate) navigator.vibrate(6); } catch (_e) {}
      render();
    } else if (act === 'shuffle-auth-cuts') {
      const fk = state.authLookbookFilter || 'all';
      const pool = fk === 'all' ? AUTH_LOOKBOOK_CUTS : AUTH_LOOKBOOK_CUTS.filter((c) => c.style === fk);
      if (pool.length) {
        const curIdx = pool.findIndex((c) => c.id === state.authLookbookHeroId);
        const next = pool[(curIdx + 1) % pool.length];
        state.authLookbookHeroId = next.id;
        try { if (navigator.vibrate) navigator.vibrate(6); } catch (_e) {}
        render();
      }
    } else if (act === 'start-tg-oauth' || act === 'start-login') {
      startTelegramOAuthLogin();
    } else if (act === 'poll-now') {
      pollTelegramLoginOnce();
    } else if (act === 'cancel-login') {
      stopLoginPolling();
      state.loginAwaitingPhone = false;
      safeStorageSet(STORAGE_KEYS.loginPending, '');
      state.authStatus = 'login';
      render();
    } else if (act === 'open-link-phone') {
      state.modal = { type: 'link_phone', data: {} };
      render();
    } else if (act === 'tg-link-phone') {
      startTelegramPhoneLinkOneTap();
    } else if (act === 'retry-session') {
      bootstrapSession();
    } else if (act === 'ask-logout') {
      state.modal = { type: 'logout', data: {} };
      render();
    } else if (act === 'confirm-logout') {
      performLogout();
    } else if (act === 'close-modal' || (act === 'close-modal-bg' && e.target === btn)) {
      stopPhoneLinkWatcher();
      state.modal = null;
      render();
    } else if (act === 'modal-go-tab') {
      const tab = btn.getAttribute('data-tab');
      stopPhoneLinkWatcher();
      state.modal = null;
      switchTab(tab);
    } else if (act === 'go-tab') {
      const targetTab = btn.getAttribute('data-tab');
      const isBottomTab = btn.classList.contains('nav-tab');
      if (isBottomTab) {
        const idx = MAIN_BOTTOM_TABS.findIndex((t) => t.id === targetTab);
        if (idx >= 0) {
          triggerLiquidNavPop(idx);
          try { if (navigator.vibrate) navigator.vibrate(8); } catch (_e) {}
        }
      }
      const alreadyOnSameTab = isBottomTab && state.activeTab === targetTab && !state.booking.wizardOpen;
      setBottomNavShrunk(false);
      if (alreadyOnSameTab) {
        const sc = document.querySelector('.screen-scroll');
        if (sc && sc.scrollTop > 0) {
          try { sc.scrollTo({ top: 0, behavior: 'smooth' }); } catch (_e) { sc.scrollTop = 0; }
        }
      }
      switchTab(targetTab);
    } else if (act === 'open-contacts') {
      state.modal = { type: 'contacts', data: {} };
      render();
    } else if (act === 'open-friends') {
      if (!state.card.data && !state.card.loading) loadGuestCard(true);
      state.modal = { type: 'friends', data: {} };
      render();
    } else if (act === 'open-shop') {
      if (!state.card.data && !state.card.loading) loadGuestCard(true);
      state.modal = { type: 'shop', data: {} };
      render();
    } else if (act === 'copy-ref-link') {
      const lnk = btn.getAttribute('data-link') || '';
      if (lnk) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(lnk).then(() => {
            showToast('Реферальная ссылка скопирована.');
          }).catch(() => {
            showToast('Ссылка: ' + lnk);
          });
        } else {
          showToast('Ссылка: ' + lnk);
        }
      }
    } else if (act === 'toggle-home-masters') {
      state.booking.showAllMastersOnHome = !state.booking.showAllMastersOnHome;
      render();
    } else if (act === 'home-service-chip') {
      const cat = btn.getAttribute('data-cat') || 'all';
      state.booking.serviceCategory = cat;
      state.booking.wizardOpen = true;
      state.booking.confirmedVisit = null;
      const usual = findUsualMaster();
      if (usual) {
        selectMasterForBooking(usual.id);
      } else {
        state.booking.step = 1;
        render();
      }
    } else if (act === 'open-book-wizard') {
      state.booking.wizardOpen = true;
      state.booking.step = 1;
      state.booking.confirmedVisit = null;
      render();
    } else if (act === 'close-book-wizard') {
      state.booking.wizardOpen = false;
      state.booking.step = 1;
      state.booking.slotsError = '';
      render();
    } else if (act === 'toggle-calendar') {
      state.booking.calendarOpen = !state.booking.calendarOpen;
      render();
    } else if (act === 'cal-month') {
      const delta = Number(btn.getAttribute('data-delta') || 0);
      state.booking.calendarMonth = shiftMonthYM(state.booking.calendarMonth, delta);
      render();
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
      state.booking.serviceCategory = btn.getAttribute('data-cat') || 'all';
      render();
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
      // Переход назад сохраняет выбранного мастера, услуги и дату
      const toStep = Number(btn.getAttribute('data-to') || 1);
      state.booking.wizardOpen = true;
      state.booking.step = toStep;
      state.booking.slotsError = '';
      render();
    } else if (act === 'book-step') {
      const s = Number(btn.getAttribute('data-step') || 1);
      state.booking.wizardOpen = true;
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
      state.booking.wizardOpen = false;
      state.booking.step = 1;
      render();
    } else if (act === 'cancel-reschedule') {
      state.booking.rescheduleRecord = null;
      state.booking.wizardOpen = false;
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
    } else if (act === 'open-cert-checkout') {
      openShopCertCheckout(btn.getAttribute('data-amount'));
    } else if (act === 'cert-nominal') {
      state.card.certForm.amount = Number(btn.getAttribute('data-amount') || 3000);
      state.card.certForm.error = '';
      render();
    } else if (act === 'cert-channel') {
      const nextCh = btn.getAttribute('data-ch') || 'telegram';
      state.card.certForm.channel = nextCh;
      state.card.certForm.error = '';
      render();
    } else if (act === 'submit-cert-pay' || act === 'buy-cert') {
      const amtAttr = btn.getAttribute('data-amount');
      if (amtAttr) state.card.certForm.amount = Number(amtAttr);
      purchaseCertificate();
    } else if (act === 'copy-cert-code') {
      const cCode = btn.getAttribute('data-code') || '';
      if (cCode && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(cCode).then(() => showToast('Код сертификата ' + cCode + ' скопирован.')).catch(() => showToast('Код: ' + cCode));
      } else if (cCode) {
        showToast('Код: ' + cCode);
      }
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
    } else if (act === 'start-book-from-records') {
      state.activeTab = 'book';
      state.booking.wizardOpen = true;
      state.booking.step = 1;
      state.booking.confirmedVisit = null;
      if (!state.booking.masters.length && !state.booking.mastersLoading) {
        loadBookingMasters();
      }
      render();
    } else if (act === 'chat-channel') {
      const ch = btn.getAttribute('data-ch') === 'admin' ? 'admin' : 'ai';
      if (state.chat.channel !== ch) {
        state.chat.channel = ch;
        state.chat.sendError = '';
        if (ch === 'admin') {
          loadChatMessages(false);
          startChatPolling();
        } else {
          stopChatPolling();
          loadAiChatHistory(false);
        }
      }
    } else if (act === 'chat-ai-mode') {
      const md = btn.getAttribute('data-mode') === 'staff' ? 'staff' : 'client';
      if (state.chat.aiMode !== md) {
        state.chat.aiMode = md;
        state.chat.sendError = '';
        loadAiChatHistory(true);
      }
    } else if (act === 'accept-chat-consent') {
      acceptChatConsent();
    } else if (act === 'chat-act-book') {
      state.activeTab = 'book';
      state.booking.wizardOpen = true;
      state.booking.step = 1;
      state.booking.confirmedVisit = null;
      if (!state.booking.masters.length && !state.booking.mastersLoading) {
        loadBookingMasters();
      }
      render();
    } else if (act === 'chat-act-shop') {
      const ptab = btn.getAttribute('data-ptab') === 'sub' ? 'sub' : 'cert';
      state.card.purchaseTab = ptab;
      switchTab('card');
      setTimeout(() => {
        const el = document.getElementById('guest-shop-section');
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 120);
    } else if (act === 'chat-quick') {
      const preset = btn.getAttribute('data-text') || '';
      if (preset) {
        state.chat.draft = preset;
        safeStorageSet(STORAGE_KEYS.chatDraft, preset);
        sendAiChatMessage();
      }
    } else if (act === 'reload-chat') {
      loadAiChatHistory(true);
    } else if (act === 'sched-view') {
      const mode = btn.getAttribute('data-mode');
      state.masterSchedule.viewMode = mode === 'list' ? 'list' : 'grid';
      render();
    } else if (act === 'master-date') {
      loadMasterSchedule(btn.getAttribute('data-date'));
    } else if (act === 'owner-sched-filter') {
      const f = btn.getAttribute('data-filter');
      state.masterSchedule.staffFilter = f === 'all' ? 'all' : Number(f);
      render();
    } else if (act === 'reload-master-schedule') {
      loadMasterSchedule();
    } else if (act === 'open-dossier') {
      openClientDossier(Number(btn.getAttribute('data-rid')));
    } else if (act === 'close-dossier' || (act === 'close-dossier-bg' && e.target === btn)) {
      state.dossier.open = false;
      render();
    } else if (act === 'toggle-dossier-move') {
      toggleDossierMove();
    } else if (act === 'dossier-move-master') {
      state.dossier.moveStaffId = Number(btn.getAttribute('data-sid') || state.dossier.moveStaffId);
      state.dossier.moveError = '';
      loadDossierMoveSlots();
    } else if (act === 'dossier-move-slot') {
      state.dossier.moveTime = btn.getAttribute('data-time') || state.dossier.moveTime;
      state.dossier.moveError = '';
      render();
    } else if (act === 'submit-staff-move') {
      submitDossierMove();
    } else if (act === 'toggle-dossier-cancel') {
      state.dossier.cancelConfirmOpen = !state.dossier.cancelConfirmOpen;
      state.dossier.moveOpen = false;
      state.dossier.moveError = '';
      render();
    } else if (act === 'submit-staff-cancel') {
      submitDossierCancel();
    } else if (act === 'open-staff-book') {
      openStaffBookModal(
        btn.getAttribute('data-sid') ? Number(btn.getAttribute('data-sid')) : 0,
        btn.getAttribute('data-time') || '',
        btn.getAttribute('data-date') || ''
      );
    } else if (act === 'close-sbook' || (act === 'close-sbook-bg' && e.target === btn)) {
      state.staffBook.open = false;
      render();
    } else if (act === 'sbook-master') {
      const nextSid = Number(btn.getAttribute('data-sid') || state.staffBook.staffId);
      state.staffBook.staffId = nextSid;
      state.staffBook.error = '';
      loadStaffBookCatalog(nextSid, state.staffBook.date, state.staffBook.selectedServiceIds);
    } else if (act === 'sbook-slot') {
      state.staffBook.time = btn.getAttribute('data-time') || state.staffBook.time;
      state.staffBook.error = '';
      render();
    } else if (act === 'sbook-svc') {
      const svcid = Number(btn.getAttribute('data-svcid') || 0);
      if (svcid) {
        const idx = state.staffBook.selectedServiceIds.indexOf(svcid);
        if (idx >= 0) state.staffBook.selectedServiceIds.splice(idx, 1);
        else state.staffBook.selectedServiceIds.push(svcid);
        state.staffBook.error = '';
        refreshStaffBookSlots();
      }
    } else if (act === 'submit-staff-book') {
      submitStaffBook();
    } else if (act === 'grid-edit-shift') {
      openGridShiftEditorForColumn(Number(btn.getAttribute('data-sid') || 0));
    } else if (act === 'open-staff-access') {
      openStaffAccessModal();
    } else if (act === 'close-staff-access' || (act === 'close-staff-access-bg' && e.target === btn)) {
      state.staffAccess.open = false;
      render();
    } else if (act === 'edit-staff-access') {
      const sid = Number(btn.getAttribute('data-sid') || 0);
      if (state.staffAccess.editingSid === sid) {
        state.staffAccess.editingSid = 0;
      } else {
        const item = (state.staffAccess.items || []).find((x) => Number(x.staff_id) === sid) || {};
        state.staffAccess.editingSid = sid;
        state.staffAccess.phoneDraft = item.phone || '+7';
        state.staffAccess.emailDraft = item.email || '';
        state.staffAccess.error = '';
      }
      render();
    } else if (act === 'save-staff-access') {
      saveStaffAccessItem();
    } else if (act === 'save-admin-access') {
      saveAdminAccessItem();
    } else if (act === 'delete-admin-access') {
      deleteAdminAccessItem(Number(btn.getAttribute('data-aid') || 0));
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
    } else if (act === 'test-push') {
      sendTestMasterPush();
    } else if (act === 'owner-period') {
      loadOwnerOverview(btn.getAttribute('data-period'));
    } else if (act === 'reload-owner-overview') {
      loadOwnerOverview();
    } else if (act === 'owner-sal-period') {
      loadOwnerSalaries(btn.getAttribute('data-period'));
    } else if (act === 'owner-sal-date-nav') {
      const delta = Number(btn.getAttribute('data-delta') || 0);
      const base = state.ownerSalaries.date || todayMoscowISO();
      loadOwnerSalaries('day', addDaysISO(base, delta));
    } else if (act === 'owner-sal-today') {
      loadOwnerSalaries('day', btn.getAttribute('data-date') || todayMoscowISO());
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
      const admins = (state.ownerShifts.data && state.ownerShifts.data.admins) || [];
      const person = masters.find((x) => Number(x.staff_id) === sid) || admins.find((x) => Number(x.staff_id) === sid);
      const isAdm = admins.some((x) => Number(x.staff_id) === sid);
      if (isAdm && (!state.me || state.me.role !== 'owner')) return;
      const day = person && (person.days || []).find((x) => x.date === dt);
      if (person && day) openShiftEditor(sid, person.name, day);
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
      if (state.chat.sendError) {
        state.chat.sendError = '';
        state.chat.pendingMsgId = '';
        safeStorageSet(STORAGE_KEYS.chatDraftMsgId, '');
      }
    } else if (t.id === 'master-note-textarea') {
      state.dossier.noteDraft = t.value;
    } else if (t.id === 'dossier-move-time') {
      state.dossier.moveTime = t.value;
    } else if (t.id === 'sbook-time-inp') {
      state.staffBook.time = t.value;
    } else if (t.id === 'sbook-name-inp') {
      state.staffBook.clientName = t.value;
    } else if (t.id === 'sbook-phone-inp') {
      state.staffBook.clientPhone = t.value;
    } else if (t.id === 'sbook-comment-inp') {
      state.staffBook.comment = t.value;
    } else if (t.id === 'sa-phone-inp') {
      state.staffAccess.phoneDraft = t.value;
    } else if (t.id === 'sa-email-inp') {
      state.staffAccess.emailDraft = t.value;
    } else if (t.id === 'sa-admin-phone-inp') {
      state.staffAccess.adminPhoneDraft = t.value;
    } else if (t.id === 'sa-admin-rate-inp') {
      state.staffAccess.adminRateDraft = t.value;
    } else if (t.id === 'cert-contact-inp') {
      state.card.certForm.contact = t.value;
      state.card.certForm.error = '';
    } else if (t.id === 'cert-recipient-inp') {
      state.card.certForm.recipientName = t.value;
    } else if (t.id === 'cert-receipt-inp') {
      state.card.certForm.receiptContact = t.value;
      state.card.certForm.error = '';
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
    } else if (t.id === 'sbook-date-inp' && t.value) {
      state.staffBook.date = t.value;
      refreshStaffBookSlots();
    } else if (t.id === 'dossier-move-date' && t.value) {
      state.dossier.moveDate = t.value;
      loadDossierMoveSlots();
    } else if (t.id === 'owner-overview-date' && t.value) {
      loadOwnerOverview(null, t.value);
    } else if (t.id === 'owner-salaries-date' && t.value) {
      loadOwnerSalaries('day', t.value);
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

  // ─── Плавное уменьшение нижнего меню при скролле вниз и возврат при скролле вверх ───

  const navScrollMemory = {
    lastY: new WeakMap(),
    accDy: new WeakMap(),
    touch: null,
  };

  function setBottomNavShrunk(next) {
    const flag = Boolean(next);
    if (state.navShrunk === flag) return;
    state.navShrunk = flag;
    if (navLiquid.dockEl) {
      navLiquid.dockEl.classList.toggle('is-shrunk', flag);
    }
    const shell = document.querySelector('.app-shell');
    if (shell) {
      shell.classList.toggle('nav-shrunk', flag);
    }
  }

  document.addEventListener(
    'scroll',
    (ev) => {
      const el = ev.target;
      if (!el || !el.classList) return;
      const isMainScroll = el.classList.contains('screen-scroll');
      const isChatScroll = !isMainScroll && el.classList.contains('chat-messages');
      if (!isMainScroll && !isChatScroll) return;
      if (el.classList.contains('no-nav') || state.modal) return;

      const maxScroll = Math.max(0, (el.scrollHeight || 0) - (el.clientHeight || 0));
      const rawY = typeof el.scrollTop === 'number' ? el.scrollTop : 0;
      const clampedY = Math.max(0, Math.min(rawY, maxScroll));

      if (el.__programmaticScrollUntil && Date.now() < el.__programmaticScrollUntil) {
        navScrollMemory.lastY.set(el, clampedY);
        navScrollMemory.accDy.set(el, 0);
        return;
      }

      const prevY = navScrollMemory.lastY.has(el) ? navScrollMemory.lastY.get(el) : clampedY;
      const dy = clampedY - prevY;
      navScrollMemory.lastY.set(el, clampedY);

      if (isMainScroll && clampedY <= 16) {
        navScrollMemory.accDy.set(el, 0);
        setBottomNavShrunk(false);
        return;
      }

      if (Math.abs(dy) < 0.5) return;

      const prevAcc = navScrollMemory.accDy.get(el) || 0;
      const nextAcc = (prevAcc * dy < 0 ? 0 : prevAcc) + dy;
      navScrollMemory.accDy.set(el, nextAcc);

      if (nextAcc > 10 && (isChatScroll || clampedY > 18)) {
        navScrollMemory.accDy.set(el, 0);
        setBottomNavShrunk(true);
      } else if (nextAcc < -10) {
        navScrollMemory.accDy.set(el, 0);
        setBottomNavShrunk(false);
      }
    },
    { capture: true, passive: true }
  );

  // На высоких экранах (iPhone Pro Max), где контент короткой вкладки умещается без переполнения,
  // поддерживаем вертикальный свайп пальцем вверх/вниз для уменьшения и раскрытия меню
  document.addEventListener(
    'touchstart',
    (ev) => {
      if (!ev.touches || ev.touches.length !== 1 || state.modal) {
        navScrollMemory.touch = null;
        return;
      }
      const target = ev.target;
      if (!target || !target.closest) return;
      if (
        target.closest('#me-bottom-dock') ||
        target.closest('.modal-backdrop') ||
        target.closest('.chip-row') ||
        target.closest('.yc-grid-scroll') ||
        target.closest('.date-strip') ||
        target.closest('.workspace-subbar') ||
        target.closest('.seg-tabs')
      ) {
        navScrollMemory.touch = null;
        return;
      }
      const scroller = target.closest('.screen-scroll');
      if (!scroller || scroller.classList.contains('no-nav')) {
        navScrollMemory.touch = null;
        return;
      }
      const maxScroll = Math.max(0, (scroller.scrollHeight || 0) - (scroller.clientHeight || 0));
      if (maxScroll >= 28) {
        navScrollMemory.touch = null;
        return;
      }
      const t = ev.touches[0];
      navScrollMemory.touch = { x: t.clientX, y: t.clientY, done: false };
    },
    { passive: true }
  );

  document.addEventListener(
    'touchmove',
    (ev) => {
      const st = navScrollMemory.touch;
      if (!st || st.done || !ev.touches || ev.touches.length !== 1) return;
      const t = ev.touches[0];
      const dx = t.clientX - st.x;
      const dy = st.y - t.clientY; // > 0 когда палец идёт вверх (скролл вниз)
      if (Math.abs(dx) > 22 && Math.abs(dx) > Math.abs(dy)) {
        st.done = true;
        return;
      }
      if (Math.abs(dy) < 26 || Math.abs(dy) < Math.abs(dx) * 1.35) return;
      st.done = true;
      if (dy > 0) {
        setBottomNavShrunk(true);
      } else {
        setBottomNavShrunk(false);
      }
    },
    { passive: true }
  );

  // ─── Инерционный тач-скролл в режиме контр-поворота экрана (iOS Portrait Lock) ───

  const rotatedTouchScroll = {
    active: null,
    rafId: 0,
  };

  function cancelRotatedMomentum() {
    if (rotatedTouchScroll.rafId) {
      cancelAnimationFrame(rotatedTouchScroll.rafId);
      rotatedTouchScroll.rafId = 0;
    }
  }

  function viewportDeltaToPortraitDelta(dx, dy) {
    const rot = Number(window.__mePortraitLockRot || 0);
    if (rot === -90) {
      return { appDx: -dy, appDy: dx };
    }
    if (rot === 90) {
      return { appDx: dy, appDy: -dx };
    }
    return { appDx: dx, appDy: dy };
  }

  document.addEventListener(
    'touchstart',
    (ev) => {
      if (!document.documentElement.classList.contains('ios-portrait-lock')) {
        rotatedTouchScroll.active = null;
        return;
      }
      cancelRotatedMomentum();
      if (!ev.touches || ev.touches.length !== 1) {
        rotatedTouchScroll.active = null;
        return;
      }
      const target = ev.target;
      if (!target || !target.closest) return;
      const hScroller = target.closest(
        '.yc-grid-scroll, .chip-row, .date-strip, .workspace-subbar, .seg-tabs, .auth-cuts-filters'
      );
      const vScroller = target.closest('.modal-sheet, .chat-messages, .screen-scroll');
      if (!hScroller && !vScroller) {
        rotatedTouchScroll.active = null;
        return;
      }
      const t = ev.touches[0];
      rotatedTouchScroll.active = {
        startX: t.clientX,
        startY: t.clientY,
        lastX: t.clientX,
        lastY: t.clientY,
        lastT: performance.now(),
        vx: 0,
        vy: 0,
        axis: '',
        hScroller,
        vScroller,
      };
    },
    { passive: true }
  );

  document.addEventListener(
    'touchmove',
    (ev) => {
      const st = rotatedTouchScroll.active;
      if (!st || !document.documentElement.classList.contains('ios-portrait-lock')) return;
      if (!ev.touches || ev.touches.length !== 1) return;
      const t = ev.touches[0];
      const now = performance.now();
      const dt = Math.max(4, now - st.lastT);

      const rawDx = t.clientX - st.lastX;
      const rawDy = t.clientY - st.lastY;
      const { appDx, appDy } = viewportDeltaToPortraitDelta(rawDx, rawDy);

      const totRawDx = t.clientX - st.startX;
      const totRawDy = t.clientY - st.startY;
      const tot = viewportDeltaToPortraitDelta(totRawDx, totRawDy);

      if (!st.axis) {
        if (Math.abs(tot.appDx) < 7 && Math.abs(tot.appDy) < 7) return;
        if (st.hScroller && Math.abs(tot.appDx) > Math.abs(tot.appDy) * 1.15) {
          st.axis = 'h';
        } else if (st.vScroller) {
          st.axis = 'v';
        } else if (st.hScroller) {
          st.axis = 'h';
        }
      }

      st.lastX = t.clientX;
      st.lastY = t.clientY;
      st.lastT = now;

      if (st.axis === 'h' && st.hScroller) {
        if (ev.cancelable) ev.preventDefault();
        st.hScroller.scrollLeft -= appDx;
        st.vx = st.vx * 0.35 + (appDx / dt) * 0.65;
      } else if (st.axis === 'v' && st.vScroller) {
        if (ev.cancelable) ev.preventDefault();
        const maxV = Math.max(0, (st.vScroller.scrollHeight || 0) - (st.vScroller.clientHeight || 0));
        if (maxV >= 28) {
          st.vScroller.scrollTop -= appDy;
          st.vy = st.vy * 0.35 + (appDy / dt) * 0.65;
        } else {
          if (tot.appDy < -26) setBottomNavShrunk(true);
          else if (tot.appDy > 22) setBottomNavShrunk(false);
        }
      }
    },
    { passive: false }
  );

  document.addEventListener(
    'touchend',
    () => {
      const st = rotatedTouchScroll.active;
      rotatedTouchScroll.active = null;
      if (!st || !st.axis || !document.documentElement.classList.contains('ios-portrait-lock')) return;
      if (performance.now() - st.lastT > 90) return;

      let vel = st.axis === 'h' ? st.vx * 16 : st.vy * 16;
      const targetEl = st.axis === 'h' ? st.hScroller : st.vScroller;
      if (!targetEl || Math.abs(vel) < 0.8) return;

      const step = () => {
        if (!document.documentElement.classList.contains('ios-portrait-lock')) {
          rotatedTouchScroll.rafId = 0;
          return;
        }
        if (st.axis === 'h') {
          targetEl.scrollLeft -= vel;
        } else {
          targetEl.scrollTop -= vel;
        }
        vel *= 0.93;
        if (Math.abs(vel) >= 0.45) {
          rotatedTouchScroll.rafId = requestAnimationFrame(step);
        } else {
          rotatedTouchScroll.rafId = 0;
        }
      };
      rotatedTouchScroll.rafId = requestAnimationFrame(step);
    },
    { passive: true }
  );

  // ─── Адаптация высоты под экранную клавиатуру телефона (visualViewport) ───

  let baseFullHeight = window.innerHeight || document.documentElement.clientHeight || 0;

  function isTextEntryFocused() {
    const el = document.activeElement;
    if (!el) return false;
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const tp = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'date'].includes(tp);
    }
    return Boolean(el.isContentEditable);
  }

  function syncViewportMetrics() {
    if (typeof window.__meSyncOrientation === 'function') {
      window.__meSyncOrientation();
    }
    const root = document.getElementById('app');
    const isPortraitLocked = document.documentElement.classList.contains('ios-portrait-lock');
    if (isPortraitLocked) {
      document.documentElement.style.removeProperty('--club-vvh');
      document.documentElement.style.removeProperty('--club-vvt');
      if (root) root.classList.remove('kbd-active');
      if (state.keyboardOpen) {
        state.keyboardOpen = false;
        const shell = document.querySelector('.app-shell');
        if (shell) shell.classList.remove('kbd-open');
      }
      return;
    }

    const vv = window.visualViewport;
    const winH = window.innerHeight || document.documentElement.clientHeight || 0;
    if (!isTextEntryFocused()) {
      baseFullHeight = Math.max(baseFullHeight, winH, vv ? Math.round(vv.height) : 0);
    } else if (!baseFullHeight) {
      baseFullHeight = Math.max(winH, vv ? Math.round(vv.height) : 0);
    }

    const vvH = vv && vv.height > 0 ? Math.round(vv.height) : winH;
    const vvTop = vv ? Math.max(0, Math.round(vv.offsetTop || 0)) : 0;
    const kbdNow = isTextEntryFocused() && baseFullHeight > 0 && (baseFullHeight - vvH > 110);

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
    if (state.authStatus === 'polling' || state.loginNonce) {
      pollTelegramLoginOnce();
    } else if (state.authStatus === 'authed' && state.me) {
      if (!state.me.phone_linked) {
        checkPhoneLinkedOnce();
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
        loadMasterSchedule(msg.date || todayMoscowISO());
      }
    });
  }

  syncViewportMetrics();
  bootstrapSession();
})();
