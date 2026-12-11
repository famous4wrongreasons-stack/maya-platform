/* app.js — Мобильное PWA-приложение «Мужская Эстетика» (/app/)
 *
 * Визуальная архитектура: оригинальное старое приложение MAYA (AuroraShell,
 * жидкое стекло Glass / ATile, переключатель День/Ночь ☀/☾, центрированный знак
 * |M| + МУЖСКАЯ ЭСТЕТИКА, тонкие заголовки Montserrat 200, стеклянная кнопка BookBtn,
 * объёмные 3D squircle-плитки, пошаговый BookingShell с месячной сеткой календаря
 * ABookDate и слотами ABookTime, журнальная сетка расписания по часам ALiveSchedule,
 * аналитика руководителя ALivePanel и парящий док AuroraTab со скользящей капсулой),
 * выполненное строго в палитре и шрифтах сайта https://malesthetic.pro/.
 *
 * Интеграции и правила:
 * - В обычном браузере показывается только экран установки (Android / iOS / Desktop QR).
 * - Установленный режим: display-mode: standalone или navigator.standalone === true.
 * - Вход через @malesthetic_bot; роль определяется только сервером (guest | master | owner).
 * - Филиал YClients 503759, Ставрополь, ул. Лермонтова, 343, 10:00–21:00, Europe/Moscow, ₽.
 */
(function () {
  'use strict';

  const APP_URL = 'https://malesthetic.pro/app/';
  const MAIN_SITE_URL = 'https://malesthetic.pro/';
  const BOT_USERNAME = 'malesthetic_bot';
  const STORAGE_KEYS = {
    theme: 'me_app_theme_v1',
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

  const DONUT_PALETTE = ['#DFFF00', '#F4F0EB', '#B7B7B2', '#7E7E79', '#4B4B48'];

  const SERVICE_CATEGORIES = [
    { key: 'all', label: 'Все' },
    { key: 'haircut', label: 'Стрижка' },
    { key: 'beard', label: 'Борода' },
    { key: 'care', label: 'Уход' },
    { key: 'camo', label: 'Камуфляж' },
  ];

  const RU_MONTHS_SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const RU_MONTHS_FULL = [
    'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
  ];
  const RU_DOW_SHORT = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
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

  // Фирменная монограмма |M| с главного сайта malesthetic.pro
  function monogramSVG(color, size) {
    const fill = color || 'currentColor';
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

  // Линейные иконки старого приложения MAYA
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
      case 'pin':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20.8c3.8-4.3 6.8-7.4 6.8-10.7a6.8 6.8 0 1 0-13.6 0c0 3.3 3 6.4 6.8 10.7z"/><circle cx="12" cy="10" r="2.4"/></svg>';
      case 'phone':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6.3 3.5h3l1.4 3.9-1.9 1.5a10.8 10.8 0 0 0 4.9 4.9l1.5-1.9 3.9 1.4v3c0 1-.8 1.7-1.8 1.6-6.5-.9-14.2-8.6-14.4-15.1-.1-1 .7-1.8 1.7-1.8z"/></svg>';
      case 'globe':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.8"/><path d="M3.3 12h17.4"/><path d="M12 3.3c2.5 2.6 3.8 5.7 3.8 8.7s-1.3 6.1-3.8 8.7c-2.5-2.6-3.8-5.7-3.8-8.7s1.3-6.1 3.8-8.7z"/></svg>';
      case 'chat-sm':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.5 8.5 0 0 1-12.3 7.6L3 21l1.9-5.7A8.5 8.5 0 1 1 21 11.5z"/></svg>';
      case 'arrow':
        return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
      case 'check':
        return '<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
      default:
        return '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/></svg>';
    }
  }

  // Объёмные 3D squircle-плитки старого приложения MAYA в палитре сайта (#242424 / #D2D2D2 / #F4F0EB / #DFFF00)
  function squircleArtSVG(kind, badgeText) {
    if (kind === 'card') {
      return (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
        '<g class="squircle-bob">' +
        '<rect x="20" y="34" width="80" height="52" rx="11" transform="rotate(-7 60 60)" fill="#D2D2D2" stroke="rgba(255,255,255,0.65)" stroke-width="1"/>' +
        '<rect x="27" y="43" width="18" height="13" rx="3.5" transform="rotate(-7 36 49)" fill="#242424"/>' +
        '<rect x="29" y="67" width="38" height="4.5" rx="2.2" transform="rotate(-7 48 69)" fill="#242424" opacity="0.72"/>' +
        '<rect x="30" y="75" width="24" height="3.5" rx="1.7" transform="rotate(-7 42 77)" fill="#242424" opacity="0.4"/>' +
        '<circle cx="84" cy="46" r="11" fill="#DFFF00"/>' +
        '<text x="84" y="49.5" text-anchor="middle" font-family="IBM Plex Mono, monospace" font-size="8.5" font-weight="600" fill="#141414">5%</text>' +
        '</g>' +
        '<path class="squircle-spark" d="M92 22l2 5 5 2-5 2-2 5-2-5-5-2 5-2z" fill="#DFFF00"/>' +
        '</svg>'
      );
    }
    if (kind === 'shop') {
      return (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
        '<g class="squircle-bob">' +
        '<path d="M45 45V38a15 15 0 0 1 30 0v7" fill="none" stroke="#F4F0EB" stroke-width="3.2" stroke-linecap="round"/>' +
        '<rect x="29" y="43" width="62" height="52" rx="13" fill="#26262B" stroke="rgba(244,240,235,0.28)" stroke-width="1.2"/>' +
        '<rect x="29" y="59" width="62" height="8" fill="#DFFF00"/>' +
        '<rect x="56" y="43" width="8" height="52" fill="#D2D2D2" opacity="0.88"/>' +
        '<circle cx="60" cy="63" r="6.5" fill="#141414" stroke="#DFFF00" stroke-width="2"/>' +
        '</g>' +
        '</svg>'
      );
    }
    if (kind === 'chat') {
      return (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
        '<g class="squircle-bob">' +
        '<rect x="22" y="30" width="58" height="38" rx="14" fill="#2A2A30" stroke="rgba(244,240,235,0.24)" stroke-width="1.1"/>' +
        '<rect x="33" y="43" width="32" height="4" rx="2" fill="#F4F0EB" opacity="0.78"/>' +
        '<rect x="33" y="51" width="22" height="4" rx="2" fill="#F4F0EB" opacity="0.42"/>' +
        '<path d="M42 54h44a13 13 0 0 1 13 13v11a13 13 0 0 1-13 13H61l-12 9 2-9h-9a13 13 0 0 1-13-13V67a13 13 0 0 1 13-13z" fill="#D2D2D2"/>' +
        '<circle cx="56" cy="72.5" r="3" fill="#242424"/>' +
        '<circle cx="66" cy="72.5" r="3" fill="#242424"/>' +
        '<circle cx="76" cy="72.5" r="3" fill="#242424"/>' +
        '</g>' +
        '<circle class="squircle-pulse" cx="92" cy="33" r="6.5" fill="#DFFF00"/>' +
        '</svg>'
      );
    }
    if (kind === 'radar') {
      const lbl = esc(badgeText || 'ДЕНЬ');
      return (
        '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
        '<circle cx="60" cy="54" r="31" fill="none" stroke="rgba(244,240,235,0.14)" stroke-width="1.2"/>' +
        '<circle cx="60" cy="54" r="20" fill="none" stroke="rgba(244,240,235,0.22)" stroke-width="1.2"/>' +
        '<g class="squircle-radar">' +
        '<path d="M60 54 L60 23 A31 31 0 0 1 87 39 Z" fill="rgba(223,255,0,0.24)"/>' +
        '<line x1="60" y1="54" x2="60" y2="23" stroke="#DFFF00" stroke-width="2" stroke-linecap="round"/>' +
        '</g>' +
        '<circle cx="60" cy="54" r="4.5" fill="#DFFF00"/>' +
        '<rect x="26" y="89" width="68" height="17" rx="8.5" fill="rgba(255,255,255,0.08)" stroke="rgba(244,240,235,0.18)" stroke-width="0.9"/>' +
        '<text x="60" y="100.5" text-anchor="middle" font-family="IBM Plex Mono, monospace" font-size="8.5" font-weight="600" fill="#F4F0EB">' + lbl + '</text>' +
        '</svg>'
      );
    }
    // payout / analytics bars
    const pLbl = esc(badgeText || 'ЧТ–СР');
    return (
      '<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
      '<rect x="27" y="56" width="12" height="24" rx="4" fill="#D2D2D2" opacity="0.42"/>' +
      '<rect x="45" y="46" width="12" height="34" rx="4" fill="#D2D2D2" opacity="0.66"/>' +
      '<rect x="63" y="37" width="12" height="43" rx="4" fill="#F4F0EB" opacity="0.88"/>' +
      '<rect x="81" y="26" width="12" height="54" rx="4" fill="#DFFF00"/>' +
      '<circle class="squircle-pulse" cx="87" cy="21" r="4" fill="#DFFF00"/>' +
      '<rect x="24" y="89" width="72" height="17" rx="8.5" fill="rgba(255,255,255,0.08)" stroke="rgba(244,240,235,0.18)" stroke-width="0.9"/>' +
      '<text x="60" y="100.5" text-anchor="middle" font-family="IBM Plex Mono, monospace" font-size="8.5" font-weight="600" fill="#F4F0EB">' + pLbl + '</text>' +
      '</svg>'
    );
  }

  function renderSquircleTile(opts) {
    const tone = opts.tone || 'tone-obsidian';
    const delay = opts.delay || '0s';
    const extraAttrs = opts.attrs || '';
    return (
      '<button type="button" class="squircle-item" data-act="' + esc(opts.act) + '" ' + extraAttrs + '>' +
      '<span class="squircle-frame">' +
      '<span class="squircle-core ' + esc(tone) + '">' +
      squircleArtSVG(opts.kind, opts.badge) +
      '<span class="squircle-sheen"></span>' +
      '<span class="squircle-sweep" style="animation-delay:' + esc(delay) + ';"></span>' +
      '</span>' +
      '</span>' +
      '<span class="squircle-caption">' + esc(opts.caption) + '</span>' +
      '</button>'
    );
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

  // ─── Тема День / Ночь (ThemeToggle из старого приложения) ─────────────────

  function detectInitialTheme() {
    const saved = safeStorageGet(STORAGE_KEYS.theme);
    if (saved === 'light' || saved === 'dark') return saved;
    const attr = document.documentElement.getAttribute('data-theme');
    return attr === 'light' ? 'light' : 'dark';
  }

  function applyThemeToDOM(theme) {
    const next = theme === 'light' ? 'light' : 'dark';
    const bgHex = next === 'light' ? '#D6D6D4' : '#08080A';
    document.documentElement.setAttribute('data-theme', next);
    document.documentElement.style.background = bgHex;
    const tc = document.getElementById('me-theme-color');
    if (tc) tc.setAttribute('content', bgHex);
    const cs = document.getElementById('me-color-scheme');
    if (cs) cs.setAttribute('content', next);
    safeStorageSet(STORAGE_KEYS.theme, next);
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
    theme: detectInitialTheme(),
    standalone: isStandaloneMode(),
    installPlatform: detectInstallPlatform(),
    keyboardOpen: false,
    navPopTab: '',
    navShrunk: false,
    scrolledTop: false,
    scrolledMore: false,

    authStatus: 'checking', // checking | login | polling | expired | authed | error
    authError: '',
    loginNonce: '',
    loginDeepLink: '',
    loginTgLink: '',

    me: null,
    activeTab: '',
    toast: null,
    modal: null,

    // Гость: запись в 3 нажатия + пошаговый BookingShell старого приложения
    booking: {
      wizardOpen: false,
      step: 1, // 1: мастер, 2: услуга, 3: дата/время, 4: подтверждено
      multiMode: false,
      serviceCategory: 'all',
      calendarOpen: true,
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

    // Гость: Моя карта, пожелания, ЮKassa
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
      orderCheck: null,
    },

    // Гость: личный чат с онлайн-администратором
    chat: {
      loading: false,
      error: '',
      messages: [],
      draft: safeStorageGet(STORAGE_KEYS.chatDraft) || '',
      pendingMsgId: safeStorageGet(STORAGE_KEYS.chatDraftMsgId) || '',
      sending: false,
      sendError: '',
    },

    // Мастер: расписание (Сетка дня 10:00–21:00 / Список) и досье клиента
    masterSchedule: {
      date: todayMoscowISO(),
      staffId: null,
      viewMode: 'grid', // grid | list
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
      period: 'day',
      date: todayMoscowISO(),
      loading: false,
      error: '',
      data: null,
    },
    ownerSalaries: {
      period: 'pay_cycle',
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
  let navPopTimer = null;
  let lastViewKey = '';
  let lastScrollY = 0;

  function toggleTheme() {
    state.theme = state.theme === 'light' ? 'dark' : 'light';
    applyThemeToDOM(state.theme);
    render();
  }

  function showToast(msg, isError) {
    state.toast = { text: msg, error: Boolean(isError) };
    if (toastTimer) clearTimeout(toastTimer);
    render();
    toastTimer = setTimeout(() => {
      state.toast = null;
      render();
    }, 4200);
  }

  // ─── Сетевой слой с защитой сессии ────────────────────────────────────────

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
    const nonce = newReqId('app').replace(/[^A-Za-z0-9_-]/g, '').slice(0, 44);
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
        state.booking.calendarMonth = me.salon.today.slice(0, 7);
      }
      state.authStatus = 'authed';
      const roleTabs = ROLE_TABS[me.role] || ROLE_TABS.guest;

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
    const changed = state.activeTab !== tabId;
    state.activeTab = tabId;
    state.navShrunk = false;
    state.scrolledTop = false;
    state.scrolledMore = false;
    lastScrollY = 0;
    if (changed) {
      state.navPopTab = tabId;
      if (navPopTimer) clearTimeout(navPopTimer);
      navPopTimer = setTimeout(() => {
        state.navPopTab = '';
        const popEl = document.querySelector('.nav-tab.pop');
        if (popEl) popEl.classList.remove('pop');
      }, 560);
    }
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
        if (!state.masterSalary.data && !state.masterSalary.loading) {
          loadMasterSalary();
        }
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
    // Основной путь в 3 нажатия: Нажатие 2 (Услуга) сразу открывает первую доступную дату и слоты!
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
      state.chat.sending = false;
      state.chat.sendError = err.message || 'Сбой отправки. Черновик сохранён — нажмите отправку для повтора.';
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
  //  ОБЩИЕ ЭЛЕМЕНТЫ ОБОЛОЧКИ СТАРОГО ПРИЛОЖЕНИЯ MAYA (AuroraShell)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderAuroraBackdrop() {
    return (
      '<div class="aurora-backdrop" aria-hidden="true">' +
      '<div class="aurora-rings"></div>' +
      '<div class="aurora-watermark">M</div>' +
      '<div class="aurora-grain"></div>' +
      '</div>' +
      '<div class="scroll-blur-top" aria-hidden="true"></div>' +
      '<div class="scroll-blur-bot" aria-hidden="true"></div>'
    );
  }

  function renderThemeToggle() {
    const knobChar = state.theme === 'light' ? '☀' : '☾';
    return (
      '<button type="button" class="theme-toggle" data-act="toggle-theme" aria-label="Переключить тему День / Ночь" title="День / Ночь">' +
      '<span class="theme-toggle-icons"><span>☀</span><span>☾</span></span>' +
      '<span class="theme-toggle-knob">' + knobChar + '</span>' +
      '</button>'
    );
  }

  function renderOldBrandCenter(compact) {
    return (
      '<div class="old-brand-center' + (compact ? ' compact' : '') + '">' +
      monogramSVG('currentColor', compact ? 34 : 46) +
      '<div class="old-wordmark">Мужская Эстетика</div>' +
      '</div>'
    );
  }

  function renderHeaderProfilePill(me) {
    const staffPhoto = me && me.staff_id ? MASTER_PHOTOS_BY_ID[Number(me.staff_id)] : '';
    const cleanName = String((me && me.display_name) || 'Гость').trim();
    const initial = (cleanName.charAt(0) || 'М').toUpperCase();
    const roleLabel = ROLE_TITLES[(me && me.role) || 'guest'] || 'Гость';
    const avatarInner = staffPhoto
      ? '<img src="' + esc(staffPhoto) + '" alt="" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'inline\';">' +
        '<span style="display:none;">' + esc(initial) + '</span>'
      : esc(initial);

    return (
      '<button type="button" class="header-profile-pill" data-act="ask-logout" title="Профиль и выход">' +
      '<span class="header-avatar-circle">' + avatarInner + '</span>' +
      '<span class="header-profile-meta">' +
      '<span class="header-profile-role">' + esc(roleLabel) + '</span>' +
      '<span class="header-profile-name">' + esc(firstNameOf(cleanName, roleLabel)) + '</span>' +
      '</span>' +
      '</button>'
    );
  }

  function shellClassList() {
    const cls = ['app-shell'];
    if (state.keyboardOpen) cls.push('kbd-open');
    if (state.navShrunk) cls.push('nav-shrunk');
    if (state.scrolledTop) cls.push('scrolled-top');
    if (state.scrolledMore) cls.push('scrolled-more');
    return cls.join(' ');
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  СКРЫТАЯ УСТАНОВКА И ВХОД ЧЕРЕЗ @malesthetic_bot
  // ═══════════════════════════════════════════════════════════════════════════

  function renderInstallGate() {
    const platform = state.installPlatform;
    let bodyHTML = '';

    if (platform === 'android') {
      const hasPrompt = Boolean(window.__clubDeferredPrompt);
      bodyHTML =
        '<div class="atile strong card-accent-border">' +
        '<p class="old-eyebrow">Android · Закрытое приложение</p>' +
        '<h2 class="old-display-h1 compact">Установите на экран телефона</h2>' +
        (hasPrompt
          ? '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 16px;">Добавьте «Мужскую Эстетику» на главный экран смартфона, чтобы открыть вход через @malesthetic_bot.</p>' +
            '<button type="button" class="btn btn-accent btn-full" data-act="android-install">Установить приложение ' + navIconSVG('arrow') + '</button>'
          : '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 10px;">Установите приложение через меню браузера и откройте его с новой иконки:</p>' +
            '<div class="install-steps">' +
            '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Нажмите меню браузера <strong>⋮</strong> в правом верхнем углу экрана.</div></div>' +
            '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите <strong>«Установить приложение»</strong> или <strong>«Добавить на гл. экран»</strong>.</div></div>' +
            '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Откройте «Мужскую Эстетику» с иконки <strong>|M|</strong> на главном экране.</div></div>' +
            '</div>') +
        '</div>';
    } else if (platform === 'ios') {
      bodyHTML =
        '<div class="atile strong card-accent-border">' +
        '<p class="old-eyebrow">iPhone и iPad · Safari</p>' +
        '<h2 class="old-display-h1 compact">На экран «Домой»</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0;">Личный кабинет открывается с установленной иконки на экране «Домой»:</p>' +
        '<div class="install-steps">' +
        '<div class="install-step"><span class="install-step-num">01</span><div class="install-step-text">Откройте эту страницу в <strong>Safari</strong> и нажмите <strong>«Поделиться»</strong> внизу экрана.</div></div>' +
        '<div class="install-step"><span class="install-step-num">02</span><div class="install-step-text">Выберите пункт <strong>«На экран «Домой»»</strong>.</div></div>' +
        '<div class="install-step"><span class="install-step-num">03</span><div class="install-step-text">Нажмите <strong>«Добавить»</strong> и запустите приложение с иконки <strong>|M|</strong>.</div></div>' +
        '</div>' +
        '</div>';
    } else {
      const qrSvg = window.ClubQR
        ? window.ClubQR.toSVG(APP_URL, { size: 176, dark: '#141414', light: '#F4F0EB', margin: 2 })
        : '';
      bodyHTML =
        '<div class="atile strong qr-box">' +
        '<p class="old-eyebrow">Мобильное приложение</p>' +
        '<h2 class="old-display-h1 compact" style="margin-bottom:8px;">Откройте на смартфоне</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);max-width:320px;margin:0;">Наведите камеру телефона на QR-код, чтобы установить «Мужскую Эстетику» на iPhone или Android.</p>' +
        '<div class="qr-frame">' + qrSvg + '</div>' +
        '<div class="qr-url">' + esc(APP_URL) + '</div>' +
        '</div>';
    }

    return (
      '<div class="' + shellClassList() + '">' +
      renderAuroraBackdrop() +
      '<header class="aurora-header">' +
      '<a class="header-profile-pill" href="' + esc(MAIN_SITE_URL) + '" style="padding-left:12px;">' +
      '<span class="header-profile-meta"><span class="header-profile-role">Сайт салона</span><span class="header-profile-name">malesthetic.pro</span></span>' +
      '</a>' +
      renderThemeToggle() +
      '</header>' +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' +
      renderOldBrandCenter(false) +
      '<div style="text-align:center;margin-bottom:18px;">' +
      '<div class="gate-monogram-tile">' + monogramSVG('#141414', 34) + '</div>' +
      '<p class="old-eyebrow">Ставрополь · Лермонтова, 343</p>' +
      '<p style="font-size:13px;color:var(--ink-dim);max-width:330px;margin:8px auto 0;">Запись к вашему мастеру в три нажатия, карта постоянного гостя и прямой чат с администратором.</p>' +
      '</div>' +
      bodyHTML +
      '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;padding-top:6px;">Ежедневно 10:00–21:00 · Ставрополь</div>' +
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
        '<div class="atile strong card-accent-border">' +
        '<p class="old-eyebrow">Ожидание подтверждения</p>' +
        '<h2 class="old-display-h1 compact">Подтвердите в Telegram</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 18px;">Нажмите <strong>«Запустить / Start»</strong> в официальном боте <strong>@malesthetic_bot</strong> и вернитесь в приложение — кабинет откроется автоматически.</p>' +
        '<a class="btn btn-accent btn-full" href="' + esc(state.loginDeepLink) + '" target="_blank" rel="noopener" style="margin-bottom:9px;">Открыть @malesthetic_bot ' + navIconSVG('arrow') + '</a>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="poll-now" style="margin-bottom:8px;">Я подтвердил — проверить</button>' +
        '<button type="button" class="btn btn-outline btn-full btn-sm" data-act="cancel-login">Начать заново</button>' +
        '</div>';
    } else if (state.authStatus === 'expired') {
      content =
        '<div class="atile strong">' +
        '<p class="old-eyebrow">Ссылка истекла</p>' +
        '<h2 class="old-display-h1 compact">Повторите вход</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 18px;">Код авторизации действует 10 минут. Запустите новый вход через @malesthetic_bot.</p>' +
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
        '<div class="atile strong">' +
        '<p class="old-eyebrow">Авторизация</p>' +
        '<h2 class="old-display-h1 compact">Вход в личный кабинет</h2>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 18px;">Вход выполняется через Telegram-бота салона <strong>@malesthetic_bot</strong> без паролей и SMS.</p>' +
        '<button type="button" class="btn btn-accent btn-full" data-act="start-login">Войти через @malesthetic_bot ' + navIconSVG('arrow') + '</button>' +
        '</div>';
    }

    return (
      '<div class="' + shellClassList() + '">' +
      renderAuroraBackdrop() +
      '<header class="aurora-header">' +
      '<span class="mono" style="font-size:9.5px;letter-spacing:0.18em;text-transform:uppercase;color:var(--ink-faint);">10:00–21:00 МСК</span>' +
      renderThemeToggle() +
      '</header>' +
      '<main class="screen-scroll no-nav">' +
      '<div class="gate-wrap">' +
      '<div>' +
      renderOldBrandCenter(false) +
      content +
      '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ставрополь · ул. Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  КАБИНЕТ ГОСТЯ: Запись (AClientHome + BookingShell), Моя карта, Чат
  // ═══════════════════════════════════════════════════════════════════════════

  function renderPhoneLinkBanner() {
    if (!state.me || state.me.role !== 'guest' || state.me.phone_linked) return '';
    const link = (state.me && state.me.link_phone_url) || ('https://t.me/' + BOT_USERNAME + '?start=linkphone');
    return (
      '<div class="banner banner-accent">' +
      '<div style="font-weight:600;margin-bottom:4px;">Подтвердите номер для карты YClients</div>' +
      '<div style="color:var(--ink-dim);margin-bottom:10px;">Для записи в три нажатия и загрузки вашей истории посещений отправьте контакт в @malesthetic_bot.</div>' +
      '<a href="' + esc(link) + '" target="_blank" rel="noopener" class="btn btn-accent btn-sm btn-full">Подтвердить номер в @malesthetic_bot</a>' +
      '</div>'
    );
  }

  function renderMasterAvatar(photo, initials, name, round) {
    const cls = 'master-avatar' + (round ? ' round' : '');
    if (photo) {
      return (
        '<div class="' + cls + '">' +
        '<img src="' + esc(photo) + '" alt="' + esc(name || '') + '" loading="lazy" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'block\';">' +
        '<span class="master-initials" style="display:none;">' + esc(initials || 'МЭ') + '</span>' +
        '</div>'
      );
    }
    return '<div class="' + cls + '"><span class="master-initials">' + esc(initials || 'МЭ') + '</span></div>';
  }

  function renderUpcomingVisitCard(v, idx) {
    const svcs = (v.services || []).map((s) => s.title).join(', ');
    const photoUrl = v.master_photo || MASTER_PHOTOS_BY_ID[Number(v.staff_id)] || '';
    return (
      '<div class="atile ' + (idx === 0 ? 'strong card-accent-border' : '') + '">' +
      '<div class="visit-card-head">' +
      '<div>' +
      '<p class="old-eyebrow">Ближайший визит</p>' +
      '<div class="visit-datetime">' + esc(fmtDateHuman(v.date)) + ' · ' + esc(v.time) + '</div>' +
      '</div>' +
      '<div class="visit-cost">' + esc(fmtRub(v.total_cost)) + '</div>' +
      '</div>' +
      '<div class="visit-master-row">' +
      renderMasterAvatar(photoUrl, v.master_initials, v.master_name, false) +
      '<div style="min-width:0;">' +
      '<div style="font-weight:600;font-size:14px;">' + esc(v.master_name) + '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);text-transform:uppercase;letter-spacing:0.08em;">' + esc(v.master_rank || 'Мастер') + '</div>' +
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

  function findUsualMasterId() {
    const cd = state.card.data;
    if (!cd) return null;
    const upcoming = cd.upcoming || [];
    if (upcoming.length > 0 && upcoming[0].staff_id) return Number(upcoming[0].staff_id);
    const hist = cd.history || [];
    for (const h of hist) {
      if (h.status !== 'cancelled' && h.staff_id) return Number(h.staff_id);
    }
    return null;
  }

  function renderServiceCategoryChips() {
    const cur = state.booking.serviceCategory || 'all';
    let out = '<div class="chip-row">';
    for (const cat of SERVICE_CATEGORIES) {
      out +=
        '<button type="button" class="maya-chip ' + (cur === cat.key ? 'active' : '') + '" data-act="filter-svc-cat" data-cat="' + esc(cat.key) + '">' +
        esc(cat.label) +
        '</button>';
    }
    out += '</div>';
    return out;
  }

  function renderMasterListCards(b) {
    if (b.mastersLoading) {
      return '<div class="state-box"><p class="state-title">Загружаем команду мастеров…</p></div>';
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
    const usualId = findUsualMasterId();
    let out = '<div class="master-list">';
    for (const m of b.masters) {
      const mid = Number(m.id);
      const isSel = b.selectedMaster && Number(b.selectedMaster.id) === mid;
      const isUsual = usualId && usualId === mid;
      const photoUrl = m.photo || MASTER_PHOTOS_BY_ID[mid] || '';
      out +=
        '<button type="button" class="master-card ' + (isSel ? 'selected ' : '') + (isUsual ? 'usual-master' : '') + '" data-act="pick-master" data-mid="' + esc(m.id) + '">' +
        renderMasterAvatar(photoUrl, m.initials, m.name, false) +
        '<div class="master-info">' +
        '<div class="master-name">' + esc(m.name) + (isUsual ? ' <span class="master-usual-tag">· ваш мастер</span>' : '') + '</div>' +
        '<div class="master-rank">' + esc(m.rank) + '</div>' +
        '</div>' +
        '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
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
    // Пн = 0 ... Вс = 6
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

    // Хлебные крошки BookingShell старого приложения: МАСТЕР › УСЛУГА › ДАТА › ВРЕМЯ
    if (!b.rescheduleRecord && b.step <= 3) {
      const s = b.step;
      html +=
        '<div class="booking-breadcrumb">' +
        '<button type="button" class="booking-crumb ' + (s === 1 ? 'active' : 'done') + '" data-act="book-step" data-step="1">Мастер</button>' +
        '<span class="booking-crumb-sep">›</span>' +
        '<button type="button" class="booking-crumb ' + (s === 2 ? 'active' : (s > 2 ? 'done' : '')) + '" data-act="book-step" data-step="2" ' + (!b.selectedMaster ? 'disabled' : '') + '>Услуга</button>' +
        '<span class="booking-crumb-sep">›</span>' +
        '<button type="button" class="booking-crumb ' + (s === 3 && b.calendarOpen ? 'active' : (s === 3 ? 'done' : '')) + '" data-act="toggle-calendar" ' + (s < 3 ? 'disabled' : '') + '>Дата</button>' +
        '<span class="booking-crumb-sep">›</span>' +
        '<span class="booking-crumb ' + (s === 3 ? 'active' : '') + '">Время</span>' +
        '</div>';
    }

    if (b.step === 1 && !b.rescheduleRecord) {
      html +=
        '<div class="book-head">' +
        '<button type="button" class="book-back-circle" data-act="close-book-wizard" aria-label="На главную">←</button>' +
        '<div class="book-head-main">' +
        '<div class="book-head-lbl">Онлайн-запись · Шаг 1 из 3</div>' +
        '<div class="book-head-val">Выберите мастера</div>' +
        '</div>' +
        '</div>' +
        renderMasterListCards(b);
      return html;
    }

    if (b.step === 2 && !b.rescheduleRecord) {
      const m = b.selectedMaster || {};
      const mPhoto = m.photo || MASTER_PHOTOS_BY_ID[Number(m.id)] || '';
      html +=
        '<div class="book-head">' +
        '<button type="button" class="book-back-circle" data-act="book-back" data-to="1" aria-label="Назад к мастерам">←</button>' +
        renderMasterAvatar(mPhoto, m.initials, m.name, false) +
        '<div class="book-head-main">' +
        '<div class="book-head-lbl">' + esc(m.rank || 'Мастер') + '</div>' +
        '<div class="book-head-val">' + esc(m.name || '') + '</div>' +
        '</div>' +
        '<button type="button" class="back-btn" data-act="toggle-multi">' +
        (b.multiMode ? '✓ Несколько' : '+ Несколько') +
        '</button>' +
        '</div>' +
        renderServiceCategoryChips();

      if (b.servicesLoading) {
        html += '<div class="state-box"><p class="state-title">Загружаем прайс мастера из YClients…</p></div>';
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
        '<span class="mono" style="font-size:13.5px;font-weight:600;color:var(--ink);flex-shrink:0;">' + esc(fmtRub(sumCost)) + '</span>' +
        '</div>';

      if (b.rescheduleRecord) {
        html +=
          '<div class="banner banner-accent">' +
          'Мастер <strong>' + esc(b.rescheduleRecord.master_name) + '</strong>, состав услуг и стоимость со скидкой сохраняются в исходной записи.' +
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
          '<span class="section-label">Дата визита · ' + esc(fmtDateHuman(b.selectedDate)) + '</span>' +
          '<button type="button" class="back-btn" data-act="toggle-calendar">' + (b.calendarOpen ? 'Скрыть сетку' : 'Календарь') + '</button>' +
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
          '<p class="state-desc">Выберите другую дату в ленте или календаре выше.</p>' +
          '</div>';
      } else {
        html +=
          '<div class="section-head-row" style="margin-top:6px;"><span class="section-label">Свободное время · ' + esc(b.slots.length) + '</span><span class="section-rule"></span></div>' +
          '<div class="slots-grid">';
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
        '<p class="old-eyebrow">' + (cv.kind === 'moved' ? 'Перенос выполнен' : 'Запись создана') + '</p>' +
        '<h2 class="old-display-h1 compact" style="margin-bottom:4px;">Ждём вас в салоне</h2>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Дата и время</span><span class="mono">' + esc(fmtDateHuman(cv.date)) + ' · ' + esc(cv.time) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Мастер</span><span>' + esc(cv.master_name) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги</span><span>' + esc(cv.services_label) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Стоимость</span><span class="mono">' + esc(fmtRub(cv.total_cost)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Адрес</span><span>Ставрополь, ул. Лермонтова, 343</span></div>' +
        '<div style="display:flex;gap:9px;margin-top:16px;">' +
        '<button type="button" class="btn btn-accent" style="flex:1;" data-act="go-tab" data-tab="card">Моя карта</button>' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="new-booking">На главную</button>' +
        '</div>' +
        '</div>'
      );
    }

    return html;
  }

  function renderGuestBookTab() {
    const b = state.booking;
    const cd = state.card.data;
    const upcoming = (cd && cd.upcoming) || [];
    let html = renderPhoneLinkBanner();

    // Пошаговый мастер записи BookingShell (при выборе мастера, переносе или нажатии BookBtn)
    if (b.wizardOpen || b.step > 1 || b.rescheduleRecord) {
      return html + renderOldBrandCenter(true) + renderBookingWizard(b);
    }

    // Главный экран гостя из старого приложения MAYA (AClientHome) в цветах и шрифтах сайта
    const mskMin = currentMoscowMinutes();
    const salonOpenNow = mskMin >= 10 * 60 && mskMin < 21 * 60;
    const guestFirst = state.me && state.me.display_name ? firstNameOf(state.me.display_name, '') : '';

    html +=
      renderOldBrandCenter(false) +
      '<p class="old-eyebrow">' + (guestFirst ? ('Добро пожаловать · ' + esc(guestFirst)) : 'Добро пожаловать') + '</p>' +
      '<h1 class="old-display-h1">Место,<br>куда хочется<br>возвращаться</h1>';

    // Фирменная кнопка BookBtn старого приложения с лаймовой заливкой #DFFF00
    html +=
      '<button type="button" class="old-book-btn" data-act="open-book-wizard">' +
      '<span class="old-book-emblem">' + monogramSVG('#141414', 24) + '</span>' +
      '<span class="old-book-copy">' +
      '<span class="old-book-title">Записаться</span>' +
      '<span class="old-book-sub">Онлайн-запись в три нажатия · 10:00–21:00</span>' +
      '</span>' +
      '<span class="old-book-arrow">' + navIconSVG('arrow') + '</span>' +
      '</button>';

    // У гостя на главном экране сразу виден ближайший визит (если есть) и действие «Записаться»
    if (upcoming.length > 0) {
      html += renderUpcomingVisitCard(upcoming[0], 0);
    }

    // 3 объёмные 3D squircle-плитки старого приложения (перекрашены в палитру сайта)
    html +=
      '<div class="bento-squircles-3">' +
      renderSquircleTile({
        act: 'go-tab',
        attrs: 'data-tab="card"',
        kind: 'card',
        caption: 'Моя карта',
        tone: 'tone-obsidian',
        delay: '0s',
      }) +
      renderSquircleTile({
        act: 'jump-card-section',
        attrs: 'data-target="guest-shop-section"',
        kind: 'shop',
        caption: 'Магазин',
        tone: 'tone-stone',
        delay: '1.4s',
      }) +
      renderSquircleTile({
        act: 'go-tab',
        attrs: 'data-tab="chat"',
        kind: 'chat',
        caption: 'Чат',
        tone: 'tone-obsidian',
        delay: '2.8s',
      }) +
      '</div>';

    // Прямой выбор мастера с главного экрана — настоящая запись в 3 нажатия (Мастер → Услуга → Слот)
    html +=
      '<div id="club-book-wizard">' +
      '<div class="section-head-row">' +
      '<h2 class="section-label">Команда мастеров</h2>' +
      '<span class="section-rule"></span>' +
      '<span class="section-action">3 нажатия</span>' +
      '</div>' +
      renderMasterListCards(b) +
      '</div>';

    // 4-колоночная полоса показателей из старого приложения
    html +=
      '<div class="atile no-pad" style="margin-top:16px;">' +
      '<div class="old-stats-strip">' +
      '<div class="old-stat-cell"><div class="old-stat-num">6+</div><div class="old-stat-lbl">Лет</div></div>' +
      '<div class="old-stat-cell"><div class="old-stat-num">5</div><div class="old-stat-lbl">Мастеров</div></div>' +
      '<div class="old-stat-cell"><div class="old-stat-num">5.0</div><div class="old-stat-lbl">Рейтинг</div></div>' +
      '<div class="old-stat-cell"><div class="old-stat-num">98%</div><div class="old-stat-lbl">Возврат</div></div>' +
      '</div>' +
      '</div>';

    // Часы работы и о салоне (композиция старого приложения)
    html +=
      '<div class="atile" style="display:flex;align-items:center;justify-content:space-between;gap:12px;">' +
      '<div>' +
      '<p class="old-eyebrow" style="margin-bottom:4px;">Часы работы · МСК</p>' +
      '<div style="font-weight:500;font-size:14px;">Ежедневно · 10:00 — 21:00</div>' +
      '</div>' +
      '<span class="badge ' + (salonOpenNow ? 'badge-accent' : '') + '">' + (salonOpenNow ? 'Открыто' : 'С 10:00') + '</span>' +
      '</div>' +
      '<div class="atile">' +
      '<p class="old-eyebrow" style="margin-bottom:6px;">О пространстве</p>' +
      '<div style="font-size:13px;color:var(--ink-dim);line-height:1.55;">' +
      'Барбершоп «Мужская Эстетика» в Ставрополе на ул. Лермонтова, 343. Точная архитектура стрижки, оформление бороды и внимание к деталям без лишнего шума.' +
      '</div>' +
      '</div>';

    // Контакты салона с объёмными бейджами (ссылка на главный сайт строго https://malesthetic.pro/)
    html +=
      '<div class="section-head-row"><h3 class="section-label">Контакты</h3><span class="section-rule"></span></div>' +
      '<a class="old-contact-card" href="tel:+79624476747">' +
      '<span class="old-contact-badge">' + navIconSVG('phone') + '</span>' +
      '<div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:13.5px;">+7 962 447-67-47</div><div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Позвонить в салон</div></div>' +
      '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
      '</a>' +
      '<a class="old-contact-card" href="https://yandex.com/maps/org/cuts_shaves/20695024342/" target="_blank" rel="noopener">' +
      '<span class="old-contact-badge">' + navIconSVG('pin') + '</span>' +
      '<div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:13.5px;">ул. Лермонтова, 343</div><div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Ставрополь · Яндекс Карты</div></div>' +
      '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
      '</a>' +
      '<a class="old-contact-card" href="' + esc(MAIN_SITE_URL) + '" target="_blank" rel="noopener">' +
      '<span class="old-contact-badge">' + navIconSVG('globe') + '</span>' +
      '<div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:13.5px;">malesthetic.pro</div><div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Главный сайт салона</div></div>' +
      '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
      '</a>' +
      '<button type="button" class="old-contact-card" data-act="go-tab" data-tab="chat">' +
      '<span class="old-contact-badge accent">' + navIconSVG('chat-sm') + '<span class="old-contact-dot"></span></span>' +
      '<div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:13.5px;">Онлайн-администратор</div><div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Личный чат в приложении</div></div>' +
      '<span class="master-chevron">' + navIconSVG('arrow') + '</span>' +
      '</button>';

    // Оценки гостей
    html +=
      '<div class="section-head-row"><h3 class="section-label">Оценки гостей</h3><span class="section-rule"></span></div>' +
      '<div class="ratings-grid">' +
      '<div class="atile rating-tile">' +
      '<div class="rating-mark">Я</div>' +
      '<div class="old-eyebrow">Яндекс Карты</div>' +
      '<div class="rating-score">5.0</div>' +
      '<div class="mono" style="font-size:10px;color:var(--ink-dim);letter-spacing:0.16em;">★★★★★</div>' +
      '</div>' +
      '<div class="atile rating-tile">' +
      '<div class="rating-mark">2Г</div>' +
      '<div class="old-eyebrow">2ГИС</div>' +
      '<div class="rating-score">5.0</div>' +
      '<div class="mono" style="font-size:10px;color:var(--ink-dim);letter-spacing:0.16em;">★★★★★</div>' +
      '</div>' +
      '</div>';

    return html;
  }

  // ─── Вкладка ГОСТЯ 2: Моя карта (AClientCabinet + AShop) ──────────────────

  function renderGuestCardTab() {
    let html = renderPhoneLinkBanner() + renderOldBrandCenter(true);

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
    const balance = Math.max(0, Math.round(Number((d.loyalty && d.loyalty.balance) || 0)));
    const ratePct = Number((d.loyalty && d.loyalty.rate_pct) || 5);
    const barPct = balance > 0 ? Math.max(10, Math.min(100, Math.round((balance / 2000) * 100))) : 8;

    html +=
      '<p class="old-eyebrow">Личный кабинет</p>' +
      '<h1 class="old-display-h1 compact">' + esc(p.name || 'Моя карта') + '</h1>';

    // Герой-карточка бонусного баланса из старого приложения AClientCabinet (46px thin)
    html +=
      '<div class="loyalty-hero-tile">' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
      '<span class="old-eyebrow" style="color:inherit;opacity:0.7;">Бонусный баланс · кэшбэк ' + esc(ratePct) + '%</span>' +
      '<span class="mono" style="font-size:10px;opacity:0.75;">1 оплата = 1 начисление</span>' +
      '</div>' +
      '<div class="loyalty-big-num">' + esc(fmtRub(balance)) + '</div>' +
      '<div class="loyalty-bar-track"><div class="loyalty-bar-fill" style="width:' + barPct + '%;"></div></div>' +
      '</div>';

    // Фирменная каменная карта постоянного гостя (#D2D2D2)
    html +=
      '<div class="club-pass">' +
      '<div class="club-pass-top">' +
      '<div class="club-pass-brand">' +
      monogramSVG('currentColor', 26) +
      '<div>' +
      '<div class="club-pass-brand-title">Мужская Эстетика</div>' +
      '<div class="club-pass-brand-sub">Карта гостя · Ставрополь</div>' +
      '</div></div>' +
      '<span class="club-status-pill ' + (isRegular ? 'is-regular' : '') + '">' + esc(p.status_label || 'Новенький') + '</span>' +
      '</div>' +
      '<h2 class="club-pass-owner">' + esc(p.name || 'Гость') + '</h2>' +
      '<div class="club-pass-phone">' + esc(p.phone_masked || (state.me && state.me.phone_masked) || 'Ставрополь · Лермонтова, 343') + '</div>' +
      '<div class="club-pass-metrics">' +
      '<div>' +
      '<div class="club-pass-metric-label">Завершённых визитов</div>' +
      '<div class="club-pass-metric-val">' + esc(p.completed_visits || 0) + '</div>' +
      '<div class="club-pass-metric-note">' + (isRegular ? 'Статус «Постоянник»' : 'Со 2-го визита — «Постоянник»') + '</div>' +
      '</div>' +
      '<div>' +
      '<div class="club-pass-metric-label">Ставка начисления</div>' +
      '<div class="club-pass-metric-val">' + esc(ratePct) + '%</div>' +
      '<div class="club-pass-metric-note">С оплаченных услуг</div>' +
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

    // Действующие сертификаты и абонементы гостя
    html += '<div class="section-head-row"><h3 class="section-label">Сертификаты и абонементы</h3><span class="section-rule"></span></div>';
    if ((!d.certificates || !d.certificates.length) && (!d.subscriptions || !d.subscriptions.length)) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">Активных сертификатов и абонементов пока нет.</div>';
    } else {
      for (const s of (d.subscriptions || [])) {
        let bars = '';
        for (let i = 0; i < s.visits_total; i++) {
          bars += '<span class="sub-bar ' + (i < s.visits_remaining ? 'filled' : '') + '"></span>';
        }
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">' +
          '<div><div style="font-weight:600;">Абонемент «' + esc(s.title) + '»</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:2px;">' + esc(s.tier_label) + ' · до ' + esc(fmtDateHuman(s.expires_at)) + '</div></div>' +
          '<span class="badge ' + (s.status === 'active' ? 'badge-accent' : '') + '">' + esc(s.status_label) + '</span>' +
          '</div>' +
          '<div class="sub-bars">' + bars + '</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Использовано: ' + esc(s.visits_used) + ' · Осталось: ' + esc(s.visits_remaining) + ' из ' + esc(s.visits_total) + '</div>' +
          '</div>';
      }
      for (const c of (d.certificates || [])) {
        html +=
          '<div class="atile">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
          '<span style="font-weight:600;">Сертификат ' + esc(fmtRub(c.amount)) + '</span>' +
          '<span class="badge ' + (c.status === 'active' ? 'badge-accent' : '') + '">' + esc(c.status_label) + '</span>' +
          '</div>' +
          '<div class="mono" style="font-size:12px;color:var(--ink);">Код: ' + esc(c.code) + '</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:3px;">Действует до ' + esc(fmtDateHuman(c.expires_at)) + '</div>' +
          '</div>';
      }
    }

    // Магазин онлайн · ЮKassa (AShop старого приложения)
    const cat = d.catalog || { certificates: [], subscriptions: [] };
    html +=
      '<div id="guest-shop-section" class="section-head-row"><h3 class="section-label">Магазин · ЮKassa</h3><span class="section-rule"></span></div>' +
      '<div class="seg-tabs">' +
      '<button type="button" class="seg-tab ' + (state.card.purchaseTab === 'cert' ? 'active' : '') + '" data-act="purchase-tab" data-ptab="cert">Сертификаты</button>' +
      '<button type="button" class="seg-tab ' + (state.card.purchaseTab === 'sub' ? 'active' : '') + '" data-act="purchase-tab" data-ptab="sub">Абонементы</button>' +
      '</div>';

    if (state.card.purchaseTab === 'cert') {
      html +=
        '<div class="atile">' +
        '<div style="font-size:12.5px;color:var(--ink-dim);margin-bottom:12px;">Электронный сертификат действует 12 месяцев и активируется в карте сразу после подтверждения оплаты в ЮKassa.</div>' +
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;">';
      for (const item of (cat.certificates || [])) {
        html +=
          '<button type="button" class="btn btn-surface" style="flex-direction:column;padding:12px 6px;border-radius:16px;min-height:58px;" data-act="buy-cert" data-amount="' + esc(item.amount) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
          '<span class="mono" style="font-size:13px;letter-spacing:0.04em;">' + esc(fmtRub(item.amount)) + '</span>' +
          '<span style="font-size:8.5px;color:var(--ink-dim);margin-top:3px;">Оформить</span>' +
          '</button>';
      }
      html += '</div></div>';
    } else {
      for (const subItem of (cat.subscriptions || [])) {
        html +=
          '<div class="atile" style="display:flex;align-items:center;justify-content:space-between;gap:12px;">' +
          '<div>' +
          '<div style="font-weight:600;font-size:14px;">' + esc(subItem.title) + ' · ' + esc(subItem.visits_total) + ' визита</div>' +
          '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:2px;">' + esc(subItem.tier_label) + ' · ' + esc(subItem.duration_days) + ' дней</div>' +
          '</div>' +
          '<button type="button" class="btn btn-accent btn-sm mono" data-act="buy-sub" data-plan="' + esc(subItem.plan) + '" data-tier="' + esc(subItem.tier) + '" data-price="' + esc(subItem.price_rub) + '" ' + (state.card.purchaseBusy ? 'disabled' : '') + '>' +
          esc(fmtRub(subItem.price_rub)) +
          '</button>' +
          '</div>';
      }
    }

    // Полная история посещений от новых к старым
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

    return html;
  }

  // ─── Вкладка ГОСТЯ 3: Личный чат с онлайн-администратором (AChat) ─────────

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
        '<div class="atile" style="margin-top:8px;">' +
        '<p class="old-eyebrow" style="margin-bottom:6px;">Прямая линия салона</p>' +
        '<div style="font-weight:600;font-size:15px;margin-bottom:6px;">Онлайн-администратор</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">Напишите вопрос по записи, переносу визита, парковке на Лермонтова, 343 или сертификатам — администратор ответит в этот диалог.</p>' +
        '<div class="chip-row" style="margin-bottom:0;">' +
        '<button type="button" class="maya-chip" data-act="chat-quick" data-text="Здравствуйте! Подскажите свободные окна на сегодня.">Окна сегодня</button>' +
        '<button type="button" class="maya-chip" data-act="chat-quick" data-text="Подскажите, где удобнее припарковаться у салона?">Парковка</button>' +
        '<button type="button" class="maya-chip" data-act="chat-quick" data-text="Хочу уточнить детали по подарочному сертификату.">Сертификат</button>' +
        '</div>' +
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
      '<div class="chat-subhead">' +
      '<span class="chat-online-dot"></span>' +
      '<div style="flex:1;min-width:0;">' +
      '<div style="font-weight:600;font-size:13px;">Администратор · Мужская Эстетика</div>' +
      '<div class="mono" style="font-size:10px;color:var(--ink-faint);">Ежедневно 10:00–21:00 МСК</div>' +
      '</div>' +
      '</div>' +
      '<div id="club-chat-messages" class="chat-messages">' +
      msgsHTML +
      (state.chat.sendError ? '<div class="banner banner-error">' + esc(state.chat.sendError) + '</div>' : '') +
      '</div>' +
      '<form id="club-chat-form" class="chat-composer">' +
      '<div class="chat-composer-pill">' +
      '<textarea id="club-chat-input" class="chat-input" rows="1" maxlength="2000" placeholder="Сообщение администратору…">' +
      esc(state.chat.draft) +
      '</textarea>' +
      '<button type="submit" class="chat-send-circle" aria-label="Отправить" ' + (state.chat.sending ? 'disabled' : '') + '>' +
      (state.chat.sending ? '…' : '↑') +
      '</button>' +
      '</div>' +
      '</form>' +
      '</div>'
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  КАБИНЕТ МАСТЕРА: Расписание (ALiveSchedule + Список), Зарплата, Уведомления
  // ═══════════════════════════════════════════════════════════════════════════

  const OWNER_SCHEDULE_STAFF_LIST = [
    { id: 1461615, short: 'Моё · Стас' },
    { id: 1460233, short: 'Илья' },
    { id: 1461618, short: 'Алексей' },
    { id: 1461621, short: 'Максим' },
    { id: 3278920, short: 'Александр' },
  ];

  function renderHourlyJournalGrid(d, isToday) {
    const START_H = 10;
    const END_H = 21;
    const HOUR_PX = 64;
    const startMin = START_H * 60;
    const endMin = END_H * 60;
    const canvasH = (END_H - START_H) * HOUR_PX + 20;
    const records = (d.records || []).slice();

    let inner = '';
    for (let h = START_H; h <= END_H; h++) {
      const top = 10 + (h - START_H) * HOUR_PX;
      const lbl = String(h).padStart(2, '0') + ':00';
      inner +=
        '<div class="journal-hour-label" style="top:' + top + 'px;">' + lbl + '</div>' +
        '<div class="journal-hour-line" style="top:' + top + 'px;"></div>';
    }

    // Нормализуем интервалы записей для расчёта высоты и свободных окон
    const intervals = [];
    for (const r of records) {
      const sMin = parseHHMMToMin(r.time);
      if (sMin === null) continue;
      let eMin = parseHHMMToMin(r.end_time);
      if (eMin === null || eMin <= sMin) {
        const dur = Number(r.duration_min || 60);
        eMin = sMin + (dur > 15 ? dur : 60);
      }
      intervals.push({
        rec: r,
        sMin: Math.max(startMin, Math.min(endMin - 15, sMin)),
        eMin: Math.max(startMin + 20, Math.min(endMin, eMin)),
      });
    }
    intervals.sort((a, b) => a.sMin - b.sMin);

    // Пунктирные свободные окна (+ ОКНО) по рабочему интервалу смены, как в ALiveSchedule
    if (d.is_working) {
      const shiftRanges =
        d.shift_slots && d.shift_slots.length
          ? d.shift_slots.map((s) => ({
              from: Math.max(startMin, parseHHMMToMin(s.from) || startMin),
              to: Math.min(endMin, parseHHMMToMin(s.to) || endMin),
            }))
          : [{ from: startMin, to: endMin }];

      for (const sr of shiftRanges) {
        let cursor = sr.from;
        for (const iv of intervals) {
          if (iv.eMin <= sr.from || iv.sMin >= sr.to) continue;
          if (iv.sMin - cursor >= 45) {
            const gTop = 10 + ((cursor - startMin) / 60) * HOUR_PX + 3;
            const gHeight = Math.max(26, ((iv.sMin - cursor) / 60) * HOUR_PX - 6);
            inner +=
              '<div class="journal-gap-slot" style="top:' + Math.round(gTop) + 'px;height:' + Math.round(gHeight) + 'px;">' +
              '<span>Свободно ' + minToHHMM(cursor) + '–' + minToHHMM(iv.sMin) + '</span>' +
              '</div>';
          }
          cursor = Math.max(cursor, iv.eMin);
        }
        if (sr.to - cursor >= 45) {
          const gTop = 10 + ((cursor - startMin) / 60) * HOUR_PX + 3;
          const gHeight = Math.max(26, ((sr.to - cursor) / 60) * HOUR_PX - 6);
          inner +=
            '<div class="journal-gap-slot" style="top:' + Math.round(gTop) + 'px;height:' + Math.round(gHeight) + 'px;">' +
            '<span>Свободно ' + minToHHMM(cursor) + '–' + minToHHMM(sr.to) + '</span>' +
            '</div>';
        }
      }
    }

    // Живая линия текущего московского времени
    if (isToday) {
      const nowMin = currentMoscowMinutes();
      if (nowMin >= startMin && nowMin <= endMin) {
        const nowTop = Math.round(10 + ((nowMin - startMin) / 60) * HOUR_PX);
        inner +=
          '<div class="journal-now-line" style="top:' + nowTop + 'px;">' +
          '<span class="journal-now-badge">' + esc(minToHHMM(nowMin)) + '</span>' +
          '</div>';
      }
    }

    // Карточки записей (открывают досье клиента)
    for (let i = 0; i < intervals.length; i++) {
      const iv = intervals[i];
      const r = iv.rec;
      const isReg = r.guest_status_code === 'regular';
      const top = Math.round(10 + ((iv.sMin - startMin) / 60) * HOUR_PX + 2);
      const rawH = Math.round(((iv.eMin - iv.sMin) / 60) * HOUR_PX - 4);
      const height = Math.max(46, rawH);
      inner +=
        '<button type="button" class="journal-rec-block" style="top:' + top + 'px;height:' + height + 'px;" data-act="open-dossier" data-rid="' + esc(r.record_id) + '">' +
        '<div style="min-width:0;flex:1;">' +
        '<div style="display:flex;align-items:center;gap:6px;">' +
        '<span class="mono" style="font-size:11px;font-weight:600;color:var(--ink);">' + esc(r.time) + '</span>' +
        '<span style="font-size:12.5px;font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(r.client_name) + '</span>' +
        '</div>' +
        '<div style="font-size:11px;color:var(--ink-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(r.services_label) + '</div>' +
        '</div>' +
        '<span class="badge ' + (isReg ? 'badge-accent' : '') + '">' + esc(r.guest_status_label) + '</span>' +
        '</button>';
    }

    return (
      '<div id="master-journal-anchor" class="journal-card">' +
      '<div class="journal-canvas" style="height:' + canvasH + 'px;">' +
      inner +
      '</div>' +
      '</div>'
    );
  }

  function renderMasterScheduleTab() {
    const ms = state.masterSchedule;
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    const ownSid = Number((state.me && state.me.staff_id) || 1461615);
    const activeSid = isOwner ? Number(ms.staffId || ownSid) : ownSid;
    const today = (state.me && state.me.salon && state.me.salon.today) || todayMoscowISO();
    const stripDates = [];
    for (let i = -1; i <= 5; i++) stripDates.push(addDaysISO(today, i));
    if (!stripDates.includes(ms.date)) stripDates.unshift(ms.date);

    const recCount = ms.data && Array.isArray(ms.data.records) ? ms.data.records.length : 0;
    const salData = state.masterSalary.data;
    const salBadge = salData && typeof salData.salary === 'number' ? fmtRub(salData.salary) : 'ЧТ–СР';

    let html = renderOldBrandCenter(true);

    if (isOwner) {
      const mp = state.masterPush;
      const pushBtn = mp.subscribed
        ? '<button type="button" class="btn btn-surface btn-sm" data-act="disable-push" ' + (mp.busy ? 'disabled' : '') + '>Push вкл</button>'
        : '<button type="button" class="btn btn-accent btn-sm" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>' + (mp.busy ? '…' : 'Включить push') + '</button>';
      html +=
        '<p class="old-eyebrow">Руководитель · Мастер</p>' +
        '<h1 class="old-display-h1 compact">' + (activeSid === ownSid ? 'Моё расписание' : 'Расписание мастера') + '</h1>' +
        '<div class="atile" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 15px;">' +
        '<div><div class="old-eyebrow" style="margin-bottom:2px;">Личные оповещения</div>' +
        '<div style="font-size:12.5px;">' + (mp.subscribed ? 'Web Push о ваших записях активны' : 'Push о новой записи, переносе и отмене') + '</div></div>' +
        pushBtn +
        '</div>' +
        (mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '') +
        (mp.info ? '<div class="banner banner-accent">' + esc(mp.info) + '</div>' : '') +
        '<div class="date-strip" style="margin-bottom:12px;">' +
        OWNER_SCHEDULE_STAFF_LIST.map((st) =>
          '<button type="button" class="seg-tab ' + (activeSid === st.id ? 'active' : '') + '" style="flex:0 0 auto;" data-act="owner-sched-staff" data-sid="' + st.id + '">' +
          esc(st.short) +
          '</button>'
        ).join('') +
        '</div>';
    } else {
      const mFirst = firstNameOf(state.me && state.me.display_name, 'Мастер');
      html +=
        '<p class="old-eyebrow">Рабочий кабинет · Мастер</p>' +
        '<h1 class="old-display-h1 compact">Добрый день, ' + esc(mFirst) + '</h1>' +
        '<div class="bento-squircles-2">' +
        renderSquircleTile({
          act: 'focus-journal',
          kind: 'radar',
          badge: recCount + ' ЗАП.',
          caption: 'Записи дня',
          tone: 'tone-obsidian',
          delay: '0s',
        }) +
        renderSquircleTile({
          act: 'go-tab',
          attrs: 'data-tab="salary"',
          kind: 'payout',
          badge: salBadge,
          caption: 'Личная зарплата',
          tone: 'tone-stone',
          delay: '1.6s',
        }) +
        '</div>';
    }

    html +=
      '<div class="section-head-row" style="margin-top:4px;">' +
      '<h2 class="section-label">' + esc(fmtDateHuman(ms.date)) + '</h2>' +
      '<span class="section-rule"></span>' +
      '<input type="date" id="master-date-picker" class="input mono" style="width:auto;padding:5px 9px;font-size:11px;" value="' + esc(ms.date) + '">' +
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
      return html + '<div class="state-box"><p class="state-title">Загружаем расписание из YClients…</p></div>';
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
        ? 'Смена ' + d.shift_slots.map((s) => s.from + '–' + s.to).join(', ')
        : 'Выходной по графику';

    html +=
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;">' +
      '<span class="mono" style="font-size:11px;color:var(--ink-dim);">' + esc(shiftText) + ' · Записей: ' + esc((d.records || []).length) + '</span>' +
      '<div style="display:flex;gap:5px;">' +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'grid' ? 'background:var(--inv-bg);color:var(--inv-ink);border-color:var(--inv-bg);' : '') + '" data-act="sched-view" data-mode="grid">Сетка</button>' +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'list' ? 'background:var(--inv-bg);color:var(--inv-ink);border-color:var(--inv-bg);' : '') + '" data-act="sched-view" data-mode="list">Список</button>' +
      '</div>' +
      '</div>';

    if (!d.records || !d.records.length) {
      html += '<div class="state-box"><p class="state-title">На выбранный день записей нет</p><p class="state-desc" style="margin-bottom:0;">' + esc(shiftText) + '</p></div>';
      if (ms.viewMode === 'grid' && d.is_working) {
        html += renderHourlyJournalGrid(d, ms.date === today);
      }
      return html;
    }

    if (ms.viewMode === 'grid') {
      html += renderHourlyJournalGrid(d, ms.date === today);
    } else {
      html += '<div id="master-journal-anchor">';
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
      html += '</div>';
    }

    return html;
  }

  function renderMasterSalaryTab() {
    const ms = state.masterSalary;
    let html =
      renderOldBrandCenter(true) +
      '<p class="old-eyebrow">Четверговые выплаты · МСК</p>' +
      '<h1 class="old-display-h1 compact">Личная зарплата</h1>';

    if (ms.loading && !ms.data) {
      return html + '<div class="state-box"><p class="state-title">Рассчитываем зарплату по оплатам YClients…</p></div>';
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
      '<span class="old-eyebrow">' + esc(d.cycle_title) + '</span>' +
      '<span class="badge ' + (d.payout_confirmed ? 'badge-ok' : (d.is_payout_today ? 'badge-accent' : '')) + '">' +
      esc(d.payout_status_label) +
      '</span>' +
      '</div>' +
      '<div class="hero-figure ' + (d.is_payout_today ? 'accent' : '') + '">' + esc(fmtRub(d.salary)) + '</div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Период (Чт–Ср, МСК)</span><span class="mono">' + esc(fmtDateHuman(d.start)) + ' — ' + esc(fmtDateHuman(d.end)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Дата выплаты</span><span class="mono">' + esc(fmtDateHuman(d.payday)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Оплаченные услуги (после скидок)</span><span class="mono">' + esc(fmtRub(d.gross)) + '</span></div>' +
      '<div class="data-row"><span style="color:var(--ink-dim);">Личный процент</span><span class="mono">' + esc(d.percent) + '%</span></div>' +
      (d.payout_confirmed && d.payout_confirmed_at
        ? '<div class="data-row"><span style="color:var(--ink-dim);">Подтверждение перевода</span><span class="mono" style="color:var(--ok-text);">' + esc(String(d.payout_confirmed_at).slice(0, 16).replace('T', ' ')) + '</span></div>'
        : '') +
      '</div>';

    if (d.is_thursday && d.new_thursday && d.cycle !== 'current') {
      const nt = d.new_thursday;
      html +=
        '<div class="atile">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">' +
        '<span class="old-eyebrow">Начисления нового четверга</span>' +
        '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);">След. выплата ' + esc(fmtDateHuman(nt.payday)) + '</span>' +
        '</div>' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;">' +
        '<span style="font-size:13px;color:var(--ink-dim);">Выручка сегодня: <strong class="mono" style="color:var(--ink);">' + esc(fmtRub(nt.gross)) + '</strong> (' + esc(nt.percent) + '%)</span>' +
        '<span class="mono" style="font-size:18px;font-weight:600;">' + esc(fmtRub(nt.salary)) + '</span>' +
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
      renderOldBrandCenter(true) +
      '<p class="old-eyebrow">Оповещения сотрудника</p>' +
      '<h1 class="old-display-h1 compact">Web Push</h1>' +
      '<div class="atile strong">' +
      '<p class="old-eyebrow" style="margin-bottom:8px;">Мгновенные уведомления</p>' +
      '<div style="font-size:13px;color:var(--ink-dim);line-height:1.55;margin-bottom:14px;">' +
      'Получайте оповещения о <strong>новой записи</strong>, <strong>переносе</strong> и <strong>отмене</strong> ваших визитов. Нажатие на уведомление открывает актуальное расписание. При выходе из аккаунта подписка устройства отвязывается.' +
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
        ? '<div class="banner">Разрешение на push отклонено в настройках браузера. Вкладка «Расписание» работает без ограничений.</div>'
        : '')
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  КАБИНЕТ РУКОВОДИТЕЛЯ: Обзор (ALivePanel: KPI + Donut + Bars), Зарплаты, Смены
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
      '<p class="old-eyebrow" style="margin-bottom:12px;">Доля выручки по мастерам</p>' +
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
    const ownerName = firstNameOf(state.me && state.me.display_name, 'Стас');

    let html =
      renderOldBrandCenter(true) +
      '<p class="old-eyebrow">Панель управления · Руководитель</p>' +
      '<h1 class="old-display-h1 compact">Добрый день, ' + esc(ownerName) + '</h1>' +
      '<div class="bento-squircles-2">' +
      renderSquircleTile({
        act: 'go-tab',
        attrs: 'data-tab="schedule"',
        kind: 'radar',
        badge: 'ПРИЁМ',
        caption: 'Моё расписание',
        tone: 'tone-obsidian',
        delay: '0s',
      }) +
      renderSquircleTile({
        act: 'go-tab',
        attrs: 'data-tab="salaries"',
        kind: 'payout',
        badge: 'ЧТ–СР',
        caption: 'Ведомость зарплат',
        tone: 'tone-stone',
        delay: '1.6s',
      }) +
      '</div>' +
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

    // Главная карточка общей выручки + 2x2 KPI плитки старого приложения ALivePanel
    html +=
      '<div class="atile strong">' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
      '<span class="old-eyebrow">Общая выручка салона</span>' +
      '<span class="mono" style="font-size:10px;color:var(--ink-dim);">' + esc(periodLabel) + '</span>' +
      '</div>' +
      '<div class="hero-figure accent" style="margin-bottom:6px;">' + esc(fmtRub(d.total_revenue)) + '</div>' +
      (d.other_revenue && (d.other_revenue.goods || d.other_revenue.abonements || d.other_revenue.certificates)
        ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Товары / Абонементы / Сертификаты: ' +
          esc(fmtRub((d.other_revenue.goods || 0) + (d.other_revenue.abonements || 0) + (d.other_revenue.certificates || 0))) +
          '</div>'
        : '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Филиал 503759 · Ставрополь</div>') +
      '</div>' +
      '<div class="kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.service_revenue)) + '</div><div class="kpi-label">Оплачено услуг</div></div>' +
      '<div class="kpi-box"><div class="kpi-val accent">' + esc(util.utilization_label || 'Смен за период нет') + '</div><div class="kpi-label">Загрузка салона</div></div>' +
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
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name, false) +
        '<div style="min-width:0;">' +
        '<div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(m.name) + (m.is_owner ? ' · Владелец' : '') + '</div>' +
        '<div class="mono" style="font-size:10.5px;color:var(--ink-dim);">Загрузка: ' + esc(mu.utilization_label || 'Смен за период нет') + '</div>' +
        '</div></div>' +
        '<div style="text-align:right;flex-shrink:0;">' +
        '<div class="mono" style="font-size:14px;font-weight:600;">' + esc(fmtRub(m.gross)) + '</div>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-faint);">' + esc(mu.busy_minutes || 0) + '/' + esc(mu.available_minutes || 0) + ' мин</div>' +
        '</div></div>' +
        '<div class="metric-bar-track"><div class="metric-bar-fill ' + (m.is_owner ? 'accent' : '') + '" style="width:' + barPct + '%;"></div></div>' +
        '</div>';
    }

    html +=
      '<div class="card-subtle">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<span style="font-size:12px;color:var(--ink-dim);">Оплаты услуг без привязки к мастеру</span>' +
      '<span class="mono" style="font-size:13px;color:' + (d.unassigned_service_gross > 0 ? 'var(--accent-text)' : 'var(--ink-dim)') + ';">' +
      esc(fmtRub(d.unassigned_service_gross || 0)) +
      '</span>' +
      '</div></div>';

    return html;
  }

  function renderOwnerSalariesTab() {
    const os = state.ownerSalaries;
    let html =
      renderOldBrandCenter(true) +
      '<p class="old-eyebrow">Ведомость и сверка выплат</p>' +
      '<h1 class="old-display-h1 compact">Зарплаты команды</h1>' +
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
      '<div class="kpi-box"><div class="kpi-val accent">' + esc(fmtRub(d.hired_salary_total)) + '</div><div class="kpi-label">Фонд выплат мастерам</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.hired_gross_total)) + '</div><div class="kpi-label">Выручка мастеров</div></div>' +
      '</div>';

    html += '<div class="section-head-row"><h3 class="section-label">Наёмные мастера</h3><span class="section-rule"></span></div>';
    for (const m of (d.hired_masters || [])) {
      const canConfirm = (os.period === 'pay_cycle' || os.period === 'prev_pay_cycle') && !m.payout_confirmed && m.salary > 0;
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      html +=
        '<div class="atile">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px;">' +
        '<div style="display:flex;align-items:center;gap:10px;min-width:0;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name, false) +
        '<span style="font-weight:600;">' + esc(m.name) + '</span>' +
        '</div>' +
        '<span class="mono" style="font-size:16px;font-weight:600;color:var(--accent-text);">' + esc(fmtRub(m.salary)) + '</span>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги после скидок</span><span class="mono">' + esc(fmtRub(m.gross)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Ставка</span><span class="mono">' + esc(m.percent) + '%</span></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;">' +
        '<span class="badge ' + (m.payout_confirmed ? 'badge-ok' : '') + '">' + (m.payout_confirmed ? 'Выплата подтверждена' : 'Рассчитано') + '</span>' +
        (canConfirm
          ? '<button type="button" class="btn btn-surface btn-sm" data-act="confirm-payout" data-sid="' + esc(m.staff_id) + '" data-start="' + esc(d.start) + '" data-end="' + esc(d.end) + '" ' + (os.confirmBusySid === m.staff_id ? 'disabled' : '') + '>Подтвердить перевод</button>'
          : '') +
        '</div>' +
        '</div>';
    }

    if (d.owner_personal) {
      const op = d.owner_personal;
      html +=
        '<div class="section-head-row"><h3 class="section-label">Личная выручка владельца</h3><span class="section-rule"></span><span class="section-action">Отдельно от ФОТ</span></div>' +
        '<div class="atile">' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;">' +
        '<span style="font-weight:600;">' + esc(op.name) + '</span>' +
        '<span class="mono" style="font-size:16px;font-weight:600;">' + esc(fmtRub(op.salary)) + '</span>' +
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
      renderOldBrandCenter(true) +
      '<p class="old-eyebrow">График работы · YClients</p>' +
      '<h1 class="old-display-h1 compact">Смены мастеров</h1>' +
      '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:14px;">' +
      '<button type="button" class="back-btn" data-act="shifts-nav" data-delta="-7">← −7 дн</button>' +
      '<input type="date" id="owner-shifts-date" class="input mono" style="width:auto;padding:5px 9px;font-size:11px;" value="' + esc(sh.dateFrom) + '">' +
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
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;gap:11px;margin-bottom:10px;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name, false) +
        '<div style="flex:1;min-width:0;">' +
        '<div style="font-weight:600;">' + esc(m.name) + '</div>' +
        '<div class="mono" style="font-size:10px;color:var(--ink-dim);text-transform:uppercase;letter-spacing:0.1em;">' + esc(m.rank) + '</div>' +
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
          '<span class="mono" style="font-size:11px;color:' + (day.is_working ? 'var(--ink)' : 'var(--ink-faint)') + ';margin-top:2px;">' + esc(hrs) + '</span>' +
          (day.bookings_count > 0
            ? '<span class="mono" style="font-size:9px;color:var(--accent-text);margin-top:2px;">' + esc(day.bookings_count) + ' зап.</span>'
            : '') +
          '</button>';
      }
      html += '</div></div>';
    }
    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  МОДАЛЬНЫЕ ШТОРКИ: Досье клиента, Редактор смены, Отмена визита, Профиль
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
        inner =
          '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:12px;">' +
          '<div>' +
          '<div class="old-eyebrow">Досье гостя · ' + esc(fmtDateHuman(rec.date)) + ' ' + esc(rec.time) + '</div>' +
          '<h3 style="margin:4px 0 0;font-size:18px;font-weight:600;">' + esc(c.name) + '</h3>' +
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
          '<div class="atile">' +
          '<label class="field-label" for="master-note-textarea">Личная заметка мастера (видна только вам)</label>' +
          '<textarea id="master-note-textarea" class="textarea" maxlength="2000" placeholder="Насадки, особенности роста волос, формула стрижки…">' +
          esc(ds.noteDraft) +
          '</textarea>' +
          '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;">' +
          '<span class="mono" style="font-size:10px;color:var(--ok-text);">' + esc(ds.noteSavedMsg || 'Доступна только вашему аккаунту') + '</span>' +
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
        '<div><div class="old-eyebrow">Изменение смены</div><div style="font-weight:600;font-size:16px;margin-top:3px;">' + esc(ed.master_name) + ' · ' + esc(fmtDateHuman(ed.date)) + '</div></div>' +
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

    if (state.modal.type === 'cancel_visit') {
      const v = state.modal.data.visit;
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<p class="old-eyebrow">Подтверждение отмены</p>' +
        '<h3 class="old-display-h1 compact" style="margin-bottom:12px;">Отменить запись?</h3>' +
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
        '<p class="old-eyebrow">Профиль · ' + esc(ROLE_TITLES[me.role] || 'Аккаунт') + '</p>' +
        '<h3 class="old-display-h1 compact" style="margin-bottom:6px;">' + esc(me.display_name || 'Мужская Эстетика') + '</h3>' +
        (me.phone_masked ? '<div class="mono" style="font-size:12px;color:var(--ink-dim);margin-bottom:12px;">' + esc(me.phone_masked) + '</div>' : '') +
        '<div class="card-subtle" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">' +
        '<span style="font-size:13px;color:var(--ink-dim);">Оформление интерфейса</span>' +
        '<button type="button" class="back-btn" data-act="toggle-theme">' + (state.theme === 'light' ? '☀ Светлая тема' : '☾ Тёмная тема') + '</button>' +
        '</div>' +
        '<div style="display:flex;gap:8px;margin-top:14px;">' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="close-modal">Закрыть</button>' +
        '<button type="button" class="btn btn-danger" style="flex:1;" data-act="confirm-logout">Выйти из аккаунта</button>' +
        '</div></div></div>'
      );
    }

    return '';
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ОСНОВНОЙ РЕНДЕР АВТОРИЗОВАННОЙ ОБОЛОЧКИ И ПАРЯЩЕГО ДОКА AuroraTab
  // ═══════════════════════════════════════════════════════════════════════════

  function renderAuthedApp() {
    const me = state.me;
    const role = me.role;
    const tabs = ROLE_TABS[role] || ROLE_TABS.guest;
    const isChat = role === 'guest' && state.activeTab === 'chat';
    const activeIdx = Math.max(0, tabs.findIndex((t) => t.id === state.activeTab));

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
      '<nav class="bottom-nav" style="--nav-cols:' + tabs.length + ';" aria-label="Основная навигация">' +
      '<div class="nav-indicator" style="--active-idx:' + activeIdx + ';"></div>';
    for (const t of tabs) {
      const act = t.id === state.activeTab ? 'active' : '';
      const pop = t.id === state.navPopTab ? ' pop' : '';
      navHTML +=
        '<button type="button" class="nav-tab ' + act + pop + '" data-act="go-tab" data-tab="' + esc(t.id) + '">' +
        navIconSVG(t.icon) +
        '<span class="nav-tab-label">' + esc(t.label) + '</span>' +
        '</button>';
    }
    navHTML += '</nav></div>';

    return (
      '<div class="' + shellClassList() + '">' +
      renderAuroraBackdrop() +
      '<header class="aurora-header">' +
      renderHeaderProfilePill(me) +
      renderThemeToggle() +
      '</header>' +
      (isChat ? mainInner : '<main class="screen-scroll">' + mainInner + '</main>') +
      navHTML +
      renderModalLayer() +
      '</div>'
    );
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
    const prevScroller = root.querySelector('.screen-scroll');
    const savedScrollTop = prevScroller && viewKey === lastViewKey ? prevScroller.scrollTop : 0;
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

    const nextScroller = root.querySelector('.screen-scroll');
    if (nextScroller && savedScrollTop > 0) {
      nextScroller.scrollTop = savedScrollTop;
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

  // ─── Скролл-блюр и авто-сжатие парящего дока AuroraShell ──────────────────

  document.addEventListener(
    'scroll',
    (e) => {
      const t = e.target;
      if (!t || !t.classList || !t.classList.contains('screen-scroll')) return;
      const st = Math.max(0, t.scrollTop || 0);
      const maxSt = Math.max(0, t.scrollHeight - t.clientHeight);
      const topOn = st > 10;
      const botOn = maxSt - st > 24 && maxSt > 40;
      const delta = st - lastScrollY;
      lastScrollY = st;

      let shrunk = state.navShrunk;
      if (st > 56 && delta > 7) shrunk = true;
      else if (st < 20 || delta < -7) shrunk = false;

      if (topOn !== state.scrolledTop || botOn !== state.scrolledMore || shrunk !== state.navShrunk) {
        state.scrolledTop = topOn;
        state.scrolledMore = botOn;
        state.navShrunk = shrunk;
        const shell = document.querySelector('.app-shell');
        if (shell) {
          shell.classList.toggle('scrolled-top', topOn);
          shell.classList.toggle('scrolled-more', botOn);
          shell.classList.toggle('nav-shrunk', shrunk);
        }
      }
    },
    true
  );

  // ─── Делегирование событий интерфейса ─────────────────────────────────────

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.getAttribute('data-act');

    if (act === 'toggle-theme') {
      toggleTheme();
      return;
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
    } else if (act === 'open-book-wizard') {
      state.booking.wizardOpen = true;
      state.booking.step = 1;
      state.booking.confirmedVisit = null;
      render();
    } else if (act === 'close-book-wizard') {
      // Возврат на главный экран сохраняет ранее выбранного мастера и услуги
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
      // Переход назад в BookingShell сохраняет выбранного мастера, услуги и дату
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
    } else if (act === 'chat-quick') {
      const preset = btn.getAttribute('data-text') || '';
      if (preset) {
        state.chat.draft = preset;
        safeStorageSet(STORAGE_KEYS.chatDraft, preset);
        render();
        const inp = document.getElementById('club-chat-input');
        if (inp) inp.focus();
      }
    } else if (act === 'reload-chat') {
      loadChatMessages(false);
    } else if (act === 'focus-journal') {
      const el = document.getElementById('master-journal-anchor');
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else if (act === 'sched-view') {
      const mode = btn.getAttribute('data-mode');
      state.masterSchedule.viewMode = mode === 'list' ? 'list' : 'grid';
      render();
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

  applyThemeToDOM(state.theme);
  syncViewportMetrics();
  bootstrapSession();
})();
