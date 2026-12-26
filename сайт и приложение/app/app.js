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

  document.addEventListener('error', (event) => {
    const img = event.target;
    if (!(img instanceof HTMLImageElement) || !img.dataset.imgFallback) return;
    img.style.display = 'none';
    if (img.nextElementSibling) img.nextElementSibling.style.display = img.dataset.imgFallback === 'inline' ? 'inline' : 'block';
  }, true);

  // Only the isolated srcdoc created by the owner's preview can enter the demo path.
  const isGuestDemo = window.parent!==window && location.pathname==='srcdoc' && location.protocol==='about:' &&
    document.documentElement.hasAttribute('data-guest-demo');
  if (location.protocol==='about:' && (!isGuestDemo || window.origin!=='null')) return;
  const guestDemo = isGuestDemo ? createGuestDemoApi() : null;

  const APP_URL = 'https://malesthetic.pro/app/';
  const MAIN_SITE_URL = 'https://malesthetic.pro/';
  // Keep these values in sync with the signed APK served by download-apk.php.
  const ANDROID_RELEASE = {
    version: '3.6.1',
    code: 13,
    notes: 'Умные push-уведомления: рекомендации перед гостем и поздравления теперь видны сразу в уведомлении.',
  };
  const apkUrl = MAIN_SITE_URL + 'download-apk.php?v=' + ANDROID_RELEASE.code;
  const apkUpdateAvailable = !guestDemo && hasAndroidUpdate();
  const apkReminderKey = 'me_apk_remind_' + ANDROID_RELEASE.code;
  let apkPromptPending = false;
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

  const OWNER_SCHEDULE_LABEL = 'График';
  const WORKSPACE_VIEWS = ['schedule', 'salary', 'overview', 'expenses', 'salaries', 'shifts', 'notifications', 'security'];

  const ROLE_ALLOWED_VIEWS = {
    guest: ['book', 'chat', 'records', 'card'],
    admin: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'shifts', 'notifications'],
    master: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'notifications'],
    owner: ['book', 'chat', 'records', 'card', 'schedule', 'salary', 'overview', 'expenses', 'salaries', 'shifts', 'notifications', 'security'],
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

  // Дни рождения сотрудников (по staff_id в YCLIENTS, формат MM-DD по Москве)
  const STAFF_BIRTHDAYS = {
    1461621: { mmdd: '02-10', name: 'Максим', dateLabel: '10 февраля' },
    1461615: {
      mmdd: '03-03',
      name: 'Стас',
      dateLabel: '3 марта',
      text: 'Спасибо за салон, команду и планку, которую ты задаёшь каждый день. Желаем мощного роста, сильных проектов, полной записи и кайфа от каждого дня!',
    },
    1461618: { mmdd: '05-18', name: 'Алексей', dateLabel: '18 мая' },
    3278920: { mmdd: '06-10', name: 'Александр', dateLabel: '10 июня' },
    6047940: {
      mmdd: '08-16',
      name: 'Виктория',
      dateLabel: '16 августа',
      text: 'Спасибо за твою заботу о гостях, порядок в салоне и атмосферу, которую ты создаёшь каждый день. Желаем яркого года, лёгких смен, вдохновения и отличного настроения!',
    },
    1460233: { mmdd: '12-25', name: 'Илья', dateLabel: '25 декабря' },
  };

  function maybeShowStaffBirthday(me) {
    try {
      if (!me || !me.staff_id) return;
      if (!['master', 'owner', 'admin'].includes(me.role)) return;
      const sid = Number(me.staff_id);
      const entry = STAFF_BIRTHDAYS[sid];
      if (!entry) return;
      const todayIso = todayMoscowISO();
      if (todayIso.slice(5) !== entry.mmdd) return;
      const seenKey = 'me_staff_bday_seen_v1:' + sid + ':' + todayIso;
      if (safeStorageGet(seenKey) === '1') return;
      if (document.getElementById('me-bday-root')) return;

      const root = document.createElement('div');
      root.id = 'me-bday-root';
      root.className = 'me-bday-overlay';
      root.setAttribute('role', 'dialog');
      root.setAttribute('aria-modal', 'true');
      root.setAttribute('aria-label', 'Поздравляем с днём рождения');
      const bdayText = entry.text || 'Спасибо за твой стиль, характер и уровень, который ты держишь каждый день. Желаем мощного года, полной записи, ярких побед и отличного настроения!';
      root.innerHTML =
        '<canvas class="me-bday-canvas" id="me-bday-confetti"></canvas>' +
        '<div class="me-bday-card">' +
        '<div class="me-bday-badge">|M|</div>' +
        '<div class="me-bday-eyebrow">' + esc(entry.dateLabel) + ' · День рождения</div>' +
        '<h2 class="me-bday-title">Поздравляем<br>с днём рождения,<br><span class="me-bday-name">' + esc(entry.name) + '!</span></h2>' +
        '<p class="me-bday-text">' + esc(bdayText) + '</p>' +
        '<div class="me-bday-sign">— Команда «Мужской Эстетики»</div>' +
        '<button type="button" class="me-bday-cta" id="me-bday-close">Спасибо, погнали работать!</button>' +
        '<button type="button" class="me-bday-more" id="me-bday-more">Запустить конфетти ещё раз</button>' +
        '</div>';
      document.body.appendChild(root);

      const canvas = root.querySelector('#me-bday-confetti');
      const ctx = canvas && canvas.getContext ? canvas.getContext('2d') : null;
      const COLORS = ['#DFFF00', '#F5C542', '#FFFFFF', '#B8FF2E', '#E6E6E6', '#FFD966', '#444444'];
      let particles = [];
      let rafId = null;
      let closed = false;

      function resizeCanvas() {
        if (!canvas || !ctx) return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = window.innerWidth * dpr;
        canvas.height = window.innerHeight * dpr;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
      resizeCanvas();
      window.addEventListener('resize', resizeCanvas);

      function spawnBurst() {
        if (!ctx || closed) return;
        const w = window.innerWidth;
        const h = window.innerHeight;
        for (const side of [-1, 1]) {
          const ox = side === -1 ? 20 : w - 20;
          const oy = h - 44;
          for (let i = 0; i < 48; i++) {
            const angle = side === -1
              ? (-Math.PI / 2 + 0.16 + Math.random() * 0.78)
              : (-Math.PI / 2 - 0.16 - Math.random() * 0.78);
            const speed = 8.5 + Math.random() * 9.5;
            particles.push({
              x: ox, y: oy,
              vx: Math.cos(angle) * speed,
              vy: Math.sin(angle) * speed,
              w: 6 + Math.random() * 6,
              h: 3.5 + Math.random() * 4.5,
              rot: Math.random() * Math.PI * 2,
              vrot: (Math.random() - 0.5) * 0.28,
              tilt: Math.random() * Math.PI,
              vtilt: 0.08 + Math.random() * 0.14,
              color: COLORS[Math.floor(Math.random() * COLORS.length)],
              shape: Math.random() < 0.22 ? 'circle' : 'rect',
              life: 1,
              decay: 0.0042 + Math.random() * 0.0038,
            });
          }
        }
        for (let i = 0; i < 42; i++) {
          particles.push({
            x: Math.random() * w,
            y: -15 - Math.random() * 160,
            vx: (Math.random() - 0.5) * 2.2,
            vy: 1.8 + Math.random() * 2.6,
            w: 6 + Math.random() * 6,
            h: 3.5 + Math.random() * 4.5,
            rot: Math.random() * Math.PI * 2,
            vrot: (Math.random() - 0.5) * 0.18,
            tilt: Math.random() * Math.PI,
            vtilt: 0.06 + Math.random() * 0.12,
            color: COLORS[Math.floor(Math.random() * COLORS.length)],
            shape: Math.random() < 0.2 ? 'circle' : 'rect',
            life: 1,
            decay: 0.0036 + Math.random() * 0.003,
          });
        }
        if (!rafId) tick();
      }

      function tick() {
        if (!ctx || closed) { rafId = null; return; }
        const w = window.innerWidth;
        const h = window.innerHeight;
        ctx.clearRect(0, 0, w, h);
        particles = particles.filter((p) => p.life > 0 && p.y < h + 50);
        for (const p of particles) {
          p.x += p.vx;
          p.y += p.vy;
          p.vy += 0.19;
          p.vx *= 0.988;
          p.rot += p.vrot;
          p.tilt += p.vtilt;
          p.life -= p.decay;
          ctx.save();
          ctx.globalAlpha = Math.max(0, Math.min(1, p.life * 1.4));
          ctx.translate(p.x, p.y);
          ctx.rotate(p.rot);
          ctx.scale(1, Math.max(0.18, Math.abs(Math.cos(p.tilt))));
          ctx.fillStyle = p.color;
          if (p.shape === 'circle') {
            ctx.beginPath();
            ctx.arc(0, 0, p.w * 0.42, 0, Math.PI * 2);
            ctx.fill();
          } else {
            ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
          }
          ctx.restore();
        }
        if (particles.length > 0) rafId = requestAnimationFrame(tick);
        else rafId = null;
      }

      function closeOverlay() {
        closed = true;
        if (rafId) cancelAnimationFrame(rafId);
        window.removeEventListener('resize', resizeCanvas);
        safeStorageSet(seenKey, '1');
        root.classList.add('is-closing');
        setTimeout(() => { if (root.parentNode) root.parentNode.removeChild(root); }, 240);
      }

      const closeBtn = root.querySelector('#me-bday-close');
      const moreBtn = root.querySelector('#me-bday-more');
      if (closeBtn) closeBtn.addEventListener('click', closeOverlay);
      if (moreBtn) moreBtn.addEventListener('click', spawnBurst);

      spawnBurst();
      setTimeout(spawnBurst, 700);
    } catch (_err) {}
  }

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
    if (guestDemo) return;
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

  const DONUT_PALETTE = ['var(--chart-first, #181818)', '#DFFF00', '#6E6E6A', '#9E9E99', '#BDBDB8'];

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

  const CARE_BONUS_DEFAULT = [
    { title: 'Патчи', price: 100 },
    { title: 'Массаж', price: 400 },
    { title: 'Восковая эпиляция (нос + уши)', price: 500 },
    { title: 'Уход за кожей головы', price: 500 },
    { title: 'Скраб+Черная маска', price: 800 },
    { title: 'Spa для лица', price: 1200 },
  ];

  function isCareService(title) {
    const t = String(title || '').toLowerCase().replace(/ё/g, 'е');
    if (!t || /брить|тонир|стриж|уклад|окантов|бород|камуфляж/.test(t)) return false;
    return /spa|спа|скраб|маск|уход|воск|эпиляц|массаж|патч|чистк|пилинг/.test(t);
  }

  function getCareBonusCatalog() {
    const fromApi = state.card.data && state.card.data.loyalty && Array.isArray(state.card.data.loyalty.care_services)
      ? state.card.data.loyalty.care_services
      : null;
    const raw = (fromApi && fromApi.length ? fromApi : CARE_BONUS_DEFAULT)
      .filter((x) => x && x.title && Number(x.price) > 0)
      .map((x) => ({ title: String(x.title), price: Math.round(Number(x.price)) }));
    return raw.slice().sort((a, b) => a.price - b.price);
  }

  function matchesServiceCategory(title, catKey) {
    if (!catKey || catKey === 'all') return true;
    const t = String(title || '').toLowerCase().replace(/ё/g, 'е');
    if (catKey === 'care') return isCareService(t);
    if (catKey === 'haircut') return /стриж|окантов|машинк|детск|комплекс|отец|бритье\s+голов|уклад/.test(t) && !/бород/.test(t);
    if (catKey === 'beard') return /бород|брить|усы|опасн|королев/.test(t) && !/голов|тонир/.test(t);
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
      case 'shield':
        return '<svg viewBox="0 0 24 24"><path d="M12 3 4.5 6v5c0 5.5 3.6 8.1 7.5 10 3.9-1.9 7.5-4.5 7.5-10V6z"/><path d="m9 12 2 2 4-4"/></svg>';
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
      case 'telegram':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21.2 4.6L2.9 11.7c-.8.3-.8 1.4.1 1.7l4.6 1.5 1.7 5.3c.3.8 1.3 1 1.9.4l2.6-2.6 4.7 3.4c.7.5 1.7.1 1.9-.8l2.2-14.7c.2-.9-.6-1.6-1.4-1.3z"/><path d="M8.2 14.8l9.6-7.3"/></svg>';
      case 'whatsapp':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.4 20.6l1.3-4.7a8.6 8.6 0 1 1 3.3 3.3l-4.6 1.4z"/><path d="M9.4 8.7c.2-.4.5-.5.8-.5h.6c.2 0 .4.1.5.4l.7 1.7c.1.2.1.5-.1.7l-.6.7c.5 1 1.3 1.8 2.3 2.3l.7-.6c.2-.2.5-.2.7-.1l1.7.7c.3.1.4.3.4.5v.6c0 .3-.1.6-.5.8-.6.3-1.4.4-2.3.1-2.3-.7-4.4-2.8-5.1-5.1-.3-.9-.2-1.7.2-2.2z"/></svg>';
      case 'maps':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 14.4c2.4-2.6 4.2-4.7 4.2-7a4.2 4.2 0 1 0-8.4 0c0 2.3 1.8 4.4 4.2 7z"/><circle cx="12" cy="7.4" r="1.45"/><path d="M7.1 13.3L3.5 14.8v5.4l5.6-1.9 5.8 1.9 5.6-1.9v-5.4l-3.6-1.5"/><path d="M9.1 15.8v2.5M14.9 16.4v3.8"/></svg>';
      case '2gis':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20.5c3.7-4.1 6.5-7.1 6.5-10.3a6.5 6.5 0 1 0-13 0c0 3.2 2.8 6.2 6.5 10.3z"/><path d="M10.1 8.9a1.9 1.9 0 1 1 3.3 1.3c-.6.7-3.3 2.7-3.3 2.7h3.8"/></svg>';
      case 'vk':
        return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path fill="currentColor" d="M12.9 17.3c-5.3 0-8.4-3.6-8.5-9.7h2.7c.1 4.4 2 6.3 3.6 6.7V7.6h2.5v3.8c1.5-.2 3.1-1.9 3.7-3.8h2.5a7.7 7.7 0 0 1-3.4 4.9 7.9 7.9 0 0 1 4 4.8h-2.8c-.6-1.8-2-3.2-3.8-3.4v3.4h-.5z"/></svg>';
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

  function fmtMoney(val) {
    const n = Math.round(Number(val || 0));
    return (Number.isFinite(n) ? n : 0).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  }

  function fmtRub(val) {
    return fmtMoney(val) + ' ₽';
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
    if (guestDemo) return null;
    try {
      return window.localStorage.getItem(k);
    } catch (_e) {
      return null;
    }
  }

  function safeStorageSet(k, v) {
    if (guestDemo) return;
    try {
      if (v === null || v === undefined || v === '') window.localStorage.removeItem(k);
      else window.localStorage.setItem(k, String(v));
    } catch (_e) {}
  }

  // ─── Определение standalone-режима и платформы установки ──────────────────

  function hasAndroidUpdate() {
    // Older builds report 3.0, 3.1 or 3.2. A URL flag alone is also used in browsers.
    const match = /(?:^|\s)MalestheticAndroid\/(\d+\.\d+(?:\.\d+)?)(?=\s|$)/i.exec(navigator.userAgent);
    if (!match) return false;
    const installed = match[1].split('.').map(Number);
    const latest = ANDROID_RELEASE.version.split('.').map(Number);
    for (let i = 0; i < latest.length; i++) {
      const current = installed[i] || 0;
      if (current !== latest[i]) return current < latest[i];
    }
    return false;
  }

  function apkUpdateLink(label) {
    return '<a class="btn btn-full btn-accent" href="' + apkUrl + '" rel="noreferrer">' + esc(label) + '</a>';
  }

  function offerAndroidUpdate() {
    if (gate || lockedAway || !apkPromptPending || document.hidden || navigator.onLine === false ||
        state.oauthReturnStatus || !['login', 'authed'].includes(state.authStatus) ||
        state.modal || window.__clubBusy || state.booking.wizardOpen ||
        document.querySelector('dialog[open], .modal-backdrop') ||
        document.querySelector('input:focus, textarea:focus, [contenteditable="true"]:focus')) return;
    if (Number(safeStorageGet(apkReminderKey)) > Date.now()) return;

    const dialog = document.createElement('dialog');
    if (typeof dialog.showModal !== 'function') return;
    dialog.className = 'apk-update';
    dialog.setAttribute('aria-labelledby', 'apk-update-title');
    dialog.setAttribute('aria-describedby', 'apk-update-notes apk-update-help');
    // The native Back handler looks for a close-modal button in document order.
    dialog.innerHTML =
      '<div class="apk-update-head">' +
        '<span class="apk-update-icon" aria-hidden="true">' +
          '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/></svg></span>' +
        '<span class="eyebrow">Android · Версия ' + esc(ANDROID_RELEASE.version) + '</span>' +
      '</div>' +
      '<h2 id="apk-update-title" tabindex="-1" autofocus>Доступно обновление</h2>' +
      '<p id="apk-update-notes">' + esc(ANDROID_RELEASE.notes) + '</p>' +
      '<p id="apk-update-help">Откройте скачанный файл и подтвердите обновление. Удалять приложение не нужно.</p>' +
      apkUpdateLink('Обновить приложение') +
      '<button type="button" class="btn btn-full btn-outline" data-act="close-modal">Позже</button>';
    function dismiss() {
      safeStorageSet(apkReminderKey, Date.now() + 24 * 60 * 60 * 1000);
      dialog.close();
    }
    dialog.addEventListener('cancel', event => { event.preventDefault(); dismiss(); });
    dialog.addEventListener('click', event => {
      event.stopPropagation();
      if (event.target.closest('button, a')) dismiss();
    });
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    // Keep the dialog outside #app so background schedule refreshes cannot reset it.
    document.body.prepend(dialog);
    apkPromptPending = false;
    dialog.showModal();
  }

  function isStandaloneMode() {
    if (guestDemo) return true;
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
    chatHeaderHidden: false,
    authLookbookFilter: 'all',
    authLookbookHeroId: 'f2',

    authStatus: 'checking', // checking | login | polling | expired | authed | error
    authError: '',
    loginNonce: '',
    loginDeepLink: '',
    loginTgLink: '',
    loginProvider: '', // 'yandex' | 'tg_oauth' | 'telegram' | 'max'
    maxEnabled: safeStorageGet('me_max_enabled_v1') === '1', maxBusy: false, maxPair: '', maxStep: '', maxExpires: 0,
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
      multiMode: true,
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
      repeatMode: false,
      repeatBaseIds: [],
      repeatAddonIds: [],
      repeatAddonsOpen: false,
    },

    // Моя карта, пожелания, ЮKassa
    card: {
      loading: false,
      initialSettled: false,
      error: '',
      data: null,
      wishesDraft: null,
      wishesSaving: false,
      wishesSavedAt: '',
      atmosphereSavingById: {},
      purchaseTab: 'cert',
      purchaseBusy: false,
      purchaseReqId: '',
      orderCheck: null,
    },

    // Чат: AI-ассистент салона MAYA (консультация и запись в YClients)
    chat: {
      channel: 'ai',
      aiMode: 'client', // client, personal (мастер), staff (Стас)
      shiftContext: null, shiftRequest: null, seenAdvice: '',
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
      windowFillRequests: [], // [{ id, staff_id, master_name, slot_date, slot_window, candidate_count, potential_rub }]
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
      goalDraft: '',
      goalSaving: false,
      goalMsg: '',
    },
    masterPush: {
      permission: !guestDemo && typeof Notification !== 'undefined' ? Notification.permission : 'unsupported',
      subscribed: false,
      statusLoaded: false,
      devicesCount: 0,
      busy: false,
      testBusy: false,
      error: '',
      info: '',
    },
    inbox: {
      items: [],
      unread: 0,
      loading: false,
      loaded: false,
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
      period: 'prev_pay_cycle',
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
    if (guestDemo) return Promise.reject(Error('Просмотр работает без сети.'));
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

  // Unlock credentials live only in this page. A random installation label can be
  // remembered, but it cannot unlock a session or replace an already bound key.
  let grant = '', financial = '', gate = null, hiddenAt = null, idleTimer = 0;
  let lockedAway = false, nativeWait = null;
  // The locked profile has no role yet. Only activate a paired proof after /me confirms the owner.
  let grantSession = '', pendingFinance = '';
  const currentSession = () => safeStorageGet(STORAGE_KEYS.token) || '';
  function acceptProfile(me) {
    if (grant && (grantSession!==currentSession() || (state.me &&
        (state.me.role!==me.role || state.me.staff_id!==me.staff_id)))) {
      lockSession();
      return false;
    }
    state.me=me;
    if (me.role!=='owner' || !grant) financial='';
    else if (pendingFinance) financial=pendingFinance;
    pendingFinance='';
    return true;
  }
  function checkSessionChange() {
    if ((grant && grantSession!==currentSession()) || (gate && gate.session!==currentSession())) {
      forgetGrants();
      lockSession();
    }
  }
  window.addEventListener('storage',event=>{
    if (!event.key || event.key===STORAGE_KEYS.token) checkSessionChange();
  });
  const deviceKey = 'me_unlock_device_1';
  let device = safeStorageGet(deviceKey);
  if (!/^[0-9a-f]{32}$/.test(device || '')) {
    device = newDevice();
    safeStorageSet(deviceKey, device);
  }
  function newDevice() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), n=>n.toString(16).padStart(2,'0')).join('');
  }
  function nativeAuthenticator() {
    return window.MalestheticUnlock || window.webkit?.messageHandlers?.malestheticUnlock;
  }
  function nativeAnswer(ch, purpose) {
    const bridge = nativeAuthenticator();
    if (!bridge || nativeWait) throw Error('device');
    return new Promise((resolve,reject)=>{
      const id = newDevice();
      const finish = raw => {
        let obj;
        try { obj = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (_) { return; }
        if (obj?.id !== id || nativeWait !== finish) return;
        clearTimeout(timer);
        nativeWait = null;
        if (obj.signature && obj.key) resolve({signature:obj.signature, key:obj.key});
        else reject(Error(obj.error || 'cancel'));
      };
      const timer = setTimeout(()=>finish({id,error:'timeout'}),95000);
      nativeWait = finish;
      try {
        if (window.MalestheticUnlock) bridge.onmessage = e=>finish(e.data);
        bridge.postMessage(JSON.stringify({id,purpose,nonce:ch.nonce,enroll:ch.enroll}));
      } catch (_) { finish({id,error:'device'}); }
    });
  }
  window.__meDeviceResponse = raw=>{ if (nativeWait) nativeWait(raw); };

  function binary(text) {
    const raw = atob(text.replace(/-/g,'+').replace(/_/g,'/').padEnd(Math.ceil(text.length/4)*4,'='));
    return Uint8Array.from(raw, c=>c.charCodeAt(0));
  }
  function base64url(buffer) {
    const bytes = new Uint8Array(buffer);
    let chars = '';
    for (const n of bytes) chars += String.fromCharCode(n);
    return btoa(chars).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
  }
  async function webAnswer(ch, signal) {
    if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials) throw Error('device');
    const opts = {...ch.options,challenge:binary(ch.options.challenge)};
    if (opts.user) opts.user = {...opts.user,id:binary(opts.user.id)};
    for (const k of ['allowCredentials','excludeCredentials']) {
      if (opts[k]) opts[k] = opts[k].map(cred=>({...cred,id:binary(cred.id)}));
    }
    // No asynchronous preparation between the tap and the Safari credential sheet.
    const credential = await navigator.credentials[ch.enroll?'create':'get']({publicKey:opts,signal});
    if (!credential) throw Error('cancel');
    const data = {clientDataJSON:base64url(credential.response.clientDataJSON)};
    const keys = ch.enroll ? ['attestationObject'] : ['signature','authenticatorData','userHandle'];
    for (const key of keys) if (credential.response[key]) data[key] = base64url(credential.response[key]);
    return {id:credential.id,rawId:base64url(credential.rawId),type:credential.type,response:data};
  }
  function financeTab(tab) {
    return state.me?.role==='owner' && (['salary','overview','expenses','salaries'].includes(tab) ||
        (tab==='chat' && state.chat.aiMode==='staff'));
  }
  function finishGate(p, success) {
    if (gate !== p) return;
    gate = null;
    p.controller.abort();
    p.el.close();
    p.el.remove();
    p.resolve(success);
  }
  function lockEmblem(kind) {
    const marks = {
      key: '<path d="M23 24a12.65 12.65 0 1 1 8 8l-5 5h-5v5h-5v5H8v-8z"/><circle cx="38" cy="17" r="2.8"/>',
      face: '<path d="M6 18v-4a8 8 0 0 1 8-8h4m20 0h4a8 8 0 0 1 8 8v4m0 20v4a8 8 0 0 1-8 8h-4m-20 0h-4a8 8 0 0 1-8-8v-4M18 20v5m20-5v5m-10-5v9q0 2-2 2h-1m-5 5q8 7 16 0"/>',
      lock: '<rect x="11" y="24" width="34" height="25" rx="7"/><path d="M18 24v-7a10 10 0 1 1 20 0v7M28 34v5"/>'
    };
    return '<div class="lock-emblem" aria-hidden="true"><svg viewBox="0 0 56 56" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round">'+marks[kind]+'</svg></div>';
  }
  function gateView(p, message='') {
    if (gate !== p) return;
    const entry = p.purpose==='entry', finance = p.purpose==='finance';
    const native = p.method==='native';
    const setup = !native && p.enroll;
    const missing = native ? !nativeAuthenticator() : (!window.PublicKeyCredential || !navigator.credentials);
    const welcome = entry || p.purpose==='enable';
    const apple = state.installPlatform==='ios';
    const heading = finance ? 'Доступ к финансам' : p.purpose==='disable' ? 'Отключить защиту?' :
      setup ? 'Ключ доступа' : entry ? 'Вход в кабинет' : 'Защитите вход';
    const note = finance ? 'Подтвердите доступ к финансовым данным руководителя.' :
      p.purpose==='disable' ? 'После подтверждения кабинет на этом устройстве будет открываться без дополнительной проверки.' :
      (setup ? 'Сохраните ключ для malesthetic.pro. ' : '') +
      (apple ? 'Используйте Face ID, Touch ID или код устройства.' :
        'Подтвердите вход с помощью лица, отпечатка пальца или кода устройства.');
    const help = missing ? (apkUpdateAvailable ? 'Для защиты входа установите новую версию приложения.' :
      'Откройте malesthetic.pro/app/ в Safari или Chrome и добавьте приложение на главный экран. Проверьте, что на устройстве установлен код блокировки.') : message;
    p.el.classList.toggle('lock-welcome',welcome);
    p.el.innerHTML =
      '<section class="lock-card">' +
      (welcome ? '<div class="brand-lockup"><span class="brand-logo-tile">'+monogramSVG('#141414',20)+'</span>'+
        '<span class="brand-title">Мужская Эстетика</span></div><div class="lock-intro">'+
        lockEmblem(missing ? 'lock' : setup ? 'key' : apple ? 'face' : 'lock') :
        '<img width="46" height="46" src="/app/icons/icon.svg" alt=""><p class="eyebrow">Мужская эстетика</p>') +
      '<h1 id="lock-title">'+heading+'</h1>' +
      (welcome && missing ? '' : '<p>'+note+'</p>') +
      (help ? '<p role="alert">'+esc(help)+'</p>' : '') +
      (welcome ? '</div>' : '') +
      (entry && p.required ? '<p class="lock-detail">После сворачивания кабинет блокируется через '+STAFF_BACKGROUND_MINUTES+' минут.</p>' : '') +
      (apkUpdateAvailable ? apkUpdateLink('Скачать обновление') : '') +
      (!missing ? '<button class="btn btn-full btn-accent" data-key="verify" '+(p.busy?'disabled':'')+'>'+
        (p.busy ? 'Подождите…' : !p.challenge ? 'Повторить' : setup ? 'Создать ключ доступа' : finance ? 'Подтвердить' : entry?'Открыть кабинет':'Подтвердить')+'</button>' : '') +
      '<button class="btn btn-full btn-outline" data-key="cancel" '+(p.pending?'disabled':'')+'>'+
      (entry?'Выйти из аккаунта':'Отмена')+'</button></section>';
  }
  async function prepareGate(p, message='') {
    p.busy = true;
    p.pending = false;
    p.challenge = null;
    gateView(p,message);
    try {
      const ch = await api('me',{unlock:{op:'start',purpose:p.purpose,method:p.method}});
      if (gate !== p) return false;
      if (!ch.nonce || !ch.options) throw Error('challenge');
      p.challenge=ch;
      p.enroll=ch.enroll;
      p.method=ch.method;
      p.when=Date.now();
    } catch (e) {
      if (gate !== p) return false;
      message='Не удалось начать проверку. Проверьте соединение и повторите.';
    }
    p.busy=false;
    gateView(p,message);
    return Boolean(p.challenge);
  }
  async function verifyGate(p) {
    if (gate!==p || p.busy) return;
    const stale = !p.challenge || (Date.now() - p.when > 95000);
    if (stale) {
      // Native Face ID / Touch ID bridge does not require synchronous WebAuthn gesture activation:
      // refresh the challenge transparently and continue right into Face ID on the first tap.
      if (p.method === 'native') {
        const ready = await prepareGate(p, '');
        if (!ready || gate !== p || p.busy) return;
      } else {
        return prepareGate(p,'Подтвердите ещё раз.');
      }
    }
    const ch=p.challenge;
    p.busy=p.pending=true;
    try {
      const response = ch.method==='native' ? nativeAnswer(ch,p.purpose) : webAnswer(ch,p.controller.signal);
      gateView(p);
      const answer=await response;
      if (gate!==p || lockedAway) return;
      if (!p.session || p.session!==currentSession()) return checkSessionChange();
      const unlock={op:'finish',purpose:p.purpose,nonce:ch.nonce,answer};
      if (p.purpose==='entry') unlock.include_finance=true;
      const result=await api('me',{unlock});
      if (gate!==p || lockedAway) return;
      if (p.session!==currentSession()) return checkSessionChange();
      if (p.purpose==='finance') {
        if (!result.finance_grant || !grant || grant!==p.entry || p.viewer!==state.me ||
            state.me?.role!=='owner') throw Error('unconfirmed');
        financial=result.finance_grant;
      } else if (p.purpose==='disable' && result.disabled) {
        grant=financial=grantSession=pendingFinance='';
        device=newDevice();
        safeStorageSet(deviceKey,device);
      } else if ((p.purpose==='entry'||p.purpose==='enable') && result.unlock_grant) {
        grantSession=p.session;
        grant=result.unlock_grant;
        financial='';
        pendingFinance=p.purpose==='entry' ? result.finance_grant || '' : '';
      } else throw Error('unconfirmed');
      finishGate(p,true);
    } catch (e) {
      if (gate!==p || lockedAway) return;
      const advice = e.message==='setup' ? 'Сначала установите код блокировки в настройках телефона.' :
        e.message==='missing' ? 'Ключ устройства недоступен. Выйдите из аккаунта и войдите заново.' :
        e.code==='network_error' ? 'Не удалось связаться с сервером. Проверьте соединение.' :
        ch.method==='web' && p.enroll ? 'Ключ не создан. Проверьте код блокировки и настройки паролей и ключей доступа.' :
        'Проверка не завершена. Повторите попытку.';
      await prepareGate(p,advice);
    }
  }
  function requestUnlock(purpose, info={}) {
    if (guestDemo) return Promise.resolve(false);
    endGuestPreview();
    checkSessionChange();
    if (gate || lockedAway) return Promise.resolve(false);
    if (purpose==='finance') {
      if (!grant || state.me?.role!=='owner') return Promise.resolve(false);
      // Older servers can still require the separate, verified finance challenge.
      if (financial) return Promise.resolve(true);
    }
    return new Promise(resolve=>{
      const el=document.createElement('dialog');
      el.className='device-lock';
      el.setAttribute('aria-labelledby','lock-title');
      const p={el,resolve,purpose,session:currentSession(),entry:grant,viewer:state.me,required:info.required,enroll:!info.method,
        method:info.method || (nativeAuthenticator()?'native':'web'),controller:new AbortController()};
      gate=p;
      document.body.appendChild(el);
      el.addEventListener('cancel',e=>{e.preventDefault();if (!p.pending && purpose!=='entry') finishGate(p,false);});
      el.addEventListener('click',e=>{
        e.stopPropagation();
        if (p.pending || gate!==p) return;
        const key=e.target.closest('button')?.dataset.key;
        if (key==='verify') void verifyGate(p);
        if (key==='cancel') {
          finishGate(p,false);
          if (purpose==='entry') {
            // A missing or replaced passkey is recovered only by full account sign-in.
            device=newDevice();
            safeStorageSet(deviceKey,device);
            void performLogout();
          }
        }
      });
      el.showModal();
      void prepareGate(p);
    });
  }
  function forgetGrants() {
    clearServiceBalances();
    clearTimeout(opsTimer);
    opsRoutine=null;
    opsTaskState(false);
    grant=financial=grantSession=pendingFinance='';
    if (gate) finishGate(gate,false);
  }
  function reloadAfterLock(){
    Promise.resolve().then(()=>location.reload());
  }
  function lockSession() {
    endGuestPreview();
    ceoClose();
    forgetAudio();
    if (lockedAway) return;
    hideMayaTools();
    stopGiftCamera();
    lockedAway=true;
    document.documentElement.classList.add('app-shield', 'is-locked-away');
    if (grant && grantSession===currentSession()) api('me',{unlock:{op:'lock'}}).catch(()=>{});
    forgetGrants();
    stopChatPolling();
    stopPhoneLinkWatcher();
    if (!document.hidden) reloadAfterLock();
  }
  // Guest protection stays at one minute. Staff timeout is independent of chat permissions.
  const STAFF_BACKGROUND_MINUTES = 30;
  const backgroundLimit = () => (['owner','admin','master'].includes(state.me?.role)
    ? STAFF_BACKGROUND_MINUTES : 1) * 60000;
  function conceal(event) {
    // Android temporarily hides the WebView during the permission prompt.
    // Preserve only a pending request, never an active stream.
    if(giftCamera?.stream||event?.type==='pagehide')stopGiftCamera();
    if (document.hidden || event?.type === 'pagehide') {
      document.documentElement.classList.add('app-shield');
    }
    if (hiddenAt!==null) return;
    hiddenAt=Date.now();
    idleTimer=setTimeout(()=>{ if (grant && hiddenAt!==null) lockSession(); },backgroundLimit());
  }
  function reveal(elapsed=0) {
    if (document.hidden) return;
    const delta=hiddenAt===null ? 0 : Date.now()-hiddenAt;
    hiddenAt=null;
    clearTimeout(idleTimer);
    if (lockedAway) return reloadAfterLock();
    const limit=backgroundLimit();
    if (grant && (delta>=limit || delta<0 || elapsed>=limit)) return lockSession();
    checkSessionChange();
    if (!lockedAway) document.documentElement.classList.remove('app-shield', 'is-locked-away');
    if (gate && !gate.busy && !gate.pending && (!gate.challenge || (Date.now() - gate.when > 45000))) {
      void prepareGate(gate, '');
    }
  }
  window.addEventListener('focus', () => {
    if (!document.hidden) reveal();
    if (!document.hidden && gate && !gate.busy && !gate.pending && (!gate.challenge || (Date.now() - gate.when > 45000))) {
      void prepareGate(gate, '');
    }
  });
  const ensureVisibleUnshielded = () => {
    if (!document.hidden && !lockedAway && document.documentElement.classList.contains('app-shield')) {
      reveal();
    }
  };
  document.addEventListener('pointerdown', ensureVisibleUnshielded, { passive: true, capture: true });
  document.addEventListener('touchstart', ensureVisibleUnshielded, { passive: true, capture: true });
  document.addEventListener('keydown', ensureVisibleUnshielded, { passive: true, capture: true });
  window.__meDidResume=ms=>reveal(Number(ms));
  document.addEventListener('visibilitychange',()=>document.hidden ? conceal() : reveal(),true);
  window.addEventListener('pagehide',conceal,true);
  window.addEventListener('pageshow',()=>reveal(),true);

  async function api(action, payload) {
    if (guestDemo) return guestDemo(action,payload);
    const token = safeStorageGet(STORAGE_KEYS.token) || '';
    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    const protectedSession = API_URL === '/app/api-proxy.php' && ['https://malesthetic.pro','https://www.malesthetic.pro'].includes(location.origin);
    const cookieMode = protectedSession && /^cookie1-[a-f0-9]{32}$/.test(token);
    if (protectedSession) headers['X-ME-Session'] = cookieMode ? token : 'init';
    if (token && !cookieMode) {
      headers['X-Session-Token'] = token;
    }
    const bodyObj = Object.assign({}, payload || {});
    if (action==='push' && state.me?.role==='guest') bodyObj.audience='guest';
    bodyObj.unlock_device = device;
    if (grant && grantSession!==token) {
      checkSessionChange();
      throw Error('Сеанс изменился.');
    }
    if (grant) bodyObj.unlock_grant = grant;
    if (financial && state.me?.role==='owner' && (
        action==='report' || action==='my_salary' ||
        (['chat','chat_history'].includes(action) && bodyObj.mode==='staff') ||
        (bodyObj.mode==='maya_messages' && bodyObj.surface==='staff') ||
        (action==='cert' && /^gift_(list|lookup|visits|charge|redeem_full|confirm|sent|manual|offer_lookup|offer_confirm|owner_issue)$/.test(bodyObj.mode))
    )) bodyObj.finance_grant=financial;
    if (action === 'me') { bodyObj.consent_ui = 1; bodyObj.unlock_ui = 1; }
    if (action === 'me') bodyObj.device_class = (navigator.userAgent.match(/iPhone|iPad|Android|Macintosh|Windows|Linux/i)||[''])[0];
    if (token && !cookieMode && !bodyObj.session_token) {
      bodyObj.session_token = token;
    }
    const url = API_URL + (API_URL.includes('?') ? '&' : '?') + 'action=' + encodeURIComponent(action);
    const timeoutMs = (action === 'cert' || bodyObj.mode === 'growth' || bodyObj.mode === 'master_chat' || action === 'chat' || action === 'book' || action === 'move') ? 32000 : 12000;
    const reqOpts = {
      method: 'POST',
      headers,
      body: JSON.stringify(bodyObj),
      cache: 'no-store',
    };
    if (bodyObj.unlock?.op === 'lock') reqOpts.keepalive = true;
    let resp;
    try {
      resp = await fetchWithTimeout(url, reqOpts, timeoutMs);
    } catch (_firstErr) {
      if (RETRYABLE_READ_ACTIONS.has(action) && bodyObj.mode !== 'maya_messages' && bodyObj.mode !== 'growth' && !bodyObj.unlock && !bodyObj.decision && !(action === 'report' && bodyObj.mode === 'security' && bodyObj.operation !== 'view')) {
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

    if (bodyObj.unlock?.op!=='lock' && (bodyObj.unlock_grant || bodyObj.unlock) &&
        (currentSession()!==token || (bodyObj.unlock_grant && bodyObj.unlock_grant!==grant) ||
         (bodyObj.finance_grant && bodyObj.finance_grant!==financial))) {
      checkSessionChange();
      throw Error('Сеанс изменился.');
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

    if (resp.status === 423 && data.error === 'unlock_required' && !lockedAway) {
      lockSession();
    }
    if (action !== 'me' && data.error === 'consent_required' && state.authStatus === 'authed') {
      state.authStatus = 'checking';
      forgetGrants();
      state.me = null;
      state.modal = null;
      stopChatPolling();
      stopPhoneLinkWatcher();
      void bootstrapSession();
    }
    if (!resp.ok || data.ok === false || data.success === false) {
      const err = new Error(data.message || data.error || 'Ошибка запроса (' + resp.status + ')');
      err.code = data.error || data.code || 'api_error';
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    if (protectedSession && action === 'me' && /^cookie1-[a-f0-9]{32}$/.test(data.cookie_ref) &&
        token && currentSession()===token) {
      safeStorageSet(STORAGE_KEYS.token, data.cookie_ref);
      if (grantSession===token) grantSession=data.cookie_ref;
      if (gate?.session===token) gate.session=data.cookie_ref;
    }
    return data;
  }

  function clearWorkData() {
    safeStorageSet(acStorage,null);
    safeStorageSet('maya.ad.summary.day',null);
    forgetGrants();
    ceoClose();
    state.ownerSalaries.data = null;
    state.masterSalary.data = null;
    state.modal = null;
    privacyPanel = null;
    privacyOrigin='login';
    protection = {};
    closeStaffBook();
    if (nativePushAvailable()) nativePush('disable').catch(() => {});
    state.masterPush = {subscribed: false, devicesCount: 0, busy: false, testBusy: false, error: '', info: ''};
    state.dailyBrief = null;
    state.booking.invitation=null;
    state.ownerOverview.data = null;
    state.masterSchedule.columns = [];
    state.masterSchedule.data = null;
    state.dossier.open = false;
    state.dossier.data = null;
    state.card.initialSettled = false;
    Object.assign(state.chat, {aiMode:'client', shiftContext:null, shiftRequest:null, seenAdvice:'', needsConsent:false, aiLoading:false, aiError:'', sendError:'', aiMessages:[], aiLoadedMode:'', draft:'',sending:false});
    const directory = document.querySelector('.guest-sheet[open]');
    if (directory) directory.close();
  }

  // Only the signed source and ad number survive login in this tab, for up to two hours.
  const perfRefKey='maya.ad.ref.v1';
  const perfRefPattern=/^(vk|direct)\.[1-9][0-9]{0,18}\.[0-9a-f]{32}$/;
  const perfMessagePattern=/^msg\.[1-9][0-9]{0,18}\.[0-9a-f]{32}\.[0-9a-f]{32}$/;
  const perfSiteKey='maya.ads.touch.v1';
  const validAdRef=r=>typeof r==='string'&&(perfRefPattern.test(r)||perfMessagePattern.test(r));
  function clearPerfRef(){
    try{sessionStorage.removeItem(perfSiteKey);}catch(_){}
    try{sessionStorage.removeItem(perfRefKey);}catch(_){}
  }
  function capturePerfRef(){
    try{
      const url=new URL(location.href),q=url.searchParams;
      if(!q.has('maya_ref')){
        if(['utm_source','utm_medium','utm_campaign','utm_content','yclid','vk_click_id'].some(k=>q.has(k)))clearPerfRef();
        return;
      }
      clearPerfRef();
      const ref=q.get('maya_ref');
      if(q.getAll('maya_ref').length===1&&q.get('tab')==='book'&&validAdRef(ref)){
        sessionStorage.setItem(perfRefKey,JSON.stringify({ref,at:Date.now()}));
      }
      q.delete('maya_ref');
      history.replaceState(history.state,'',url.pathname+url.search+url.hash);
    }catch(_){}
  }
  function perfRef(){
    try{
      const value=JSON.parse(sessionStorage.getItem(perfRefKey)||'null');
      const now=Date.now(),fresh=t=>Number.isFinite(t)&&now>=t&&now-t<7200000;
      const own=value&&fresh(value.at)&&validAdRef(value.ref);
      try{
        const site=JSON.parse(sessionStorage.getItem(perfSiteKey)||'null');
        if(site&&fresh(site.ts)&&(!own||site.ts>=value.at)&&localStorage.getItem('maya.analytics.choice.v1')==='allow'){
          return typeof site.ref==='string'&&perfRefPattern.test(site.ref)&&site.ref.startsWith(site.ad+'.')?site.ref:undefined;
        }
      }catch(_){}
      if(own)return value.ref;
    }catch(_){}
    clearPerfRef();
  }

  function handleSessionExpired() {
    endGuestPreview();
    clearWorkData();
    safeStorageSet(STORAGE_KEYS.token, '');
    safeStorageSet(loginRunKey, '');
    state.me = null;
    state.authStatus = 'login';
    state.authError = 'Сессия завершена или истекла. Войдите снова через @malesthetic_bot.';
    stopChatPolling();
  }

  // ─── Авторизация через @malesthetic_bot ───────────────────────────────────

  // MAX uses a private poll key and a separate, public one-time link to the bot.
  let maxChecked = false;
  function discoverMax() {
    if (maxChecked || state.me || state.loginBusy || !state.standalone ||
        !['login','expired'].includes(state.authStatus) || state.oauthReturnStatus) return;
    maxChecked = true;
    api('login', {mode:'max_status'}).then(res => {
      if (res?.ok !== true) return;
      const enabled = res.max_enabled === true;
      safeStorageSet('me_max_enabled_v1', enabled ? '1' : '0');
      if (state.maxEnabled === enabled) return;
      state.maxEnabled = enabled;
      if (!state.me && !state.loginBusy && ['login','expired'].includes(state.authStatus)) render();
    }).catch(() => {}); // Never block Yandex or Telegram on MAX availability.
  }

  function validMaxRequest(r) {
    return r && /^mx_[a-zA-Z0-9_-]{43}$/.test(r.nonce) &&
      /^[1-9][0-9]{3}$/.test(r.pair) &&
      /^https:\/\/max\.ru\/[a-zA-Z0-9_]{2,60}bot\?start=login_[a-zA-Z0-9_-]{32}$/.test(r.deepLink) &&
      Number.isFinite(r.ts) && Date.now() >= r.ts && Date.now() - r.ts < 300000;
  }

  function endMaxRequest(message) {
    stopLoginPolling();
    state.loginNonce = state.loginDeepLink = state.loginProvider = state.loginTgLink = '';
    state.maxPair = state.maxStep = '';
    state.maxExpires = 0;
    state.loginAwaitingPhone = false;
    state.authStatus = 'login';
    state.authError = message;
    safeStorageSet(STORAGE_KEYS.loginPending, '');
    render();
  }

  async function startMaxLogin() {
    if (state.loginBusy || state.me || !state.maxEnabled || !['login','expired'].includes(state.authStatus)) return;
    const ts = Date.now();
    stopLoginPolling();
    state.loginBusy = true;
    state.maxBusy = true;
    state.authError = '';
    render();
    try {
      const res = await api('login', {mode:'max_start'});
      const item = {nonce:res.nonce, deepLink:res.deep_link, pair:res.pair, provider:'max', ts};
      if (!res.ok || res.provider !== 'max' || !validMaxRequest(item)) throw Error('max');
      if (state.me || !['login','expired'].includes(state.authStatus)) return;
      safeStorageSet(STORAGE_KEYS.loginPending, JSON.stringify(item));
      state.loginProvider = 'max';
      state.loginNonce = item.nonce;
      state.loginDeepLink = item.deepLink;
      state.loginTgLink = '';
      state.maxPair = item.pair;
      state.maxStep = 'pending';
      state.maxExpires = ts + 300000;
      state.authStatus = 'polling';
      startLoginPolling();
    } catch (err) {
      state.authStatus = 'login';
      state.authError = err?.status === 429
        ? 'Слишком много попыток. Подождите минуту и попробуйте ещё раз.'
        : 'Не удалось начать вход через MAX. Попробуйте ещё раз или выберите другой способ.';
    } finally {
      state.maxBusy = state.loginBusy = false;
      render();
    }
  }

  function renderMaxRequest() {
    const help = {
      pending:'Запомните номер запроса. Откройте бота «Мужская Эстетика» и поделитесь своим номером телефона.',
      awaiting_phone:'В чате с ботом нажмите «Поделиться номером». Так мы найдём ваши записи.',
      confirm:'Сверьте номер запроса в MAX и нажмите «Подтвердить вход», только если он совпадает.',
      offline:'Нет связи с сервером. Проверьте интернет. Как только связь восстановится, мы проверим вход.'
    };
    return '<div class="hero-window-card max-login">' +
      '<p class="eyebrow">Вход через MAX · 5 минут</p>' +
      '<div class="hero-window-title">Запрос № ' + esc(state.maxPair) + '</div>' +
      '<p class="hero-window-sub" role="status">' + help[state.maxStep] + '</p>' +
      '<a class="hero-cta-pill" data-max-open href="' + esc(state.loginDeepLink) + '" rel="noreferrer">Открыть MAX ' +
      '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span></a>' +
      '<p class="hero-window-sub">После подтверждения вернитесь в приложение. Кабинет откроется автоматически.</p>' +
      '<button type="button" class="btn btn-outline btn-full btn-sm" data-act="cancel-login">Выбрать другой способ</button></div>';
  }


  function loadPendingLogin() {
    const raw = safeStorageGet(STORAGE_KEYS.loginPending);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.nonce || !parsed.ts) return null;
      if ((parsed.provider === 'max' && !validMaxRequest(parsed)) ||
          Date.now() - Number(parsed.ts) > 10 * 60 * 1000) {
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
      if (!state.me || state.authStatus !== 'authed') return;
      if (me.device_lock?.locked) { lockSession(); return; }
      const c = readConsents(me);
      if (!c.ready) { showConsents(c); return; }
      const becameLinked = !state.me.phone_linked && me.phone_linked;
      if (!acceptProfile(me)) return;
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

  // Original SVGs from RailChase on malesthetic.pro, with a single pass for the login screen.
  function positionChase(screen,t) {
    const w=screen.clientWidth, h=screen.clientHeight;
    const group=screen.querySelector('.reference-logo-rail__chase-group');
    // On narrow screens frame both runners together halfway through the pass.
    const close=Math.min(h*0.94,w*1.9)/123;
    const wide=Math.min(close,w/129);
    const scale=close-(close-wide)*Math.exp(-Math.pow((t-0.50)/0.157,2));
    const gap=scale*67;
    const center=w/2+(t-0.5)*(w+165*close)-5*scale;
    const y=h*0.495-62*scale;
    const place=(figure,x)=>{
      figure.style.transform='translate3d('+(x-50*scale)+'px,'+y+'px,0) scale('+scale/10+')';
    };
    place(group.querySelector('.reference-rail-character--client'),center+gap/2);
    place(group.querySelector('.reference-rail-character--barber'),center-gap/2);
    const dx=((t*2480/558)%1)*59;
    screen.querySelector('.reference-logo-rail__ground').style.transform='translate3d(-'+dx+'px,'+(y+119*scale)+'px,0)';
    group.style.visibility='visible';
  }


  const loginRunKey = 'me_login_run_due_v1';
  let loginRun = null;
  function playLoginRun() {
    if (loginRun) return loginRun;
    const pending = safeStorageGet(loginRunKey);
    if (!pending) return;
    const age = Date.now()-Number(pending);
    safeStorageSet(loginRunKey,'');
    if (!Number.isFinite(age) || age < 0 || age > 120000 || !state.standalone) return;
    const root = document.documentElement;
    const theme = document.getElementById('me-theme-color');
    const screen = document.createElement('div');
    screen.className='login-run';
    screen.setAttribute('aria-hidden','true');
    screen.innerHTML = `<div class="reference-logo-rail__chase" aria-hidden="true"><span class="reference-logo-rail__ground"></span><div class="reference-logo-rail__chase-group"><span class="reference-rail-streak reference-rail-streak--one"></span><span class="reference-rail-streak reference-rail-streak--two"></span><span class="reference-rail-streak reference-rail-streak--three"></span><svg class="reference-rail-character reference-rail-character--barber" viewBox="-50 -118 100 123" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><g transform="rotate(8 0 0)"><g><animateTransform attributeName="transform" type="translate" values="0 0;0 -4;0 0" keyTimes="0;0.5;1" dur="0.31s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><g><animateTransform attributeName="transform" type="rotate" values="-34 0 -44;0 0 -44;27 0 -44;4 0 -44;-34 0 -44" keyTimes="0;0.3;0.55;0.75;1" dur="0.62s" begin="-0.31s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-44" x2="0" y2="-22"></line><g><animateTransform attributeName="transform" type="rotate" values="8 0 -22;2 0 -22;44 0 -22;72 0 -22;28 0 -22;8 0 -22" keyTimes="0;0.3;0.55;0.75;0.9;1" dur="0.62s" begin="-0.31s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-22" x2="0" y2="0"></line><line x1="0" y1="0" x2="9" y2="1"></line></g></g><g><animateTransform attributeName="transform" type="rotate" values="-34 0 -44;0 0 -44;27 0 -44;4 0 -44;-34 0 -44" keyTimes="0;0.3;0.55;0.75;1" dur="0.62s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-44" x2="0" y2="-22"></line><g><animateTransform attributeName="transform" type="rotate" values="8 0 -22;2 0 -22;44 0 -22;72 0 -22;28 0 -22;8 0 -22" keyTimes="0;0.3;0.55;0.75;0.9;1" dur="0.62s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-22" x2="0" y2="0"></line><line x1="0" y1="0" x2="9" y2="1"></line></g></g><line x1="0" y1="-72" x2="0" y2="-44"></line><circle cx="0" cy="-86" r="11"></circle><path d="M 3 -84 q 5 4 9 1"></path><g><animateTransform attributeName="transform" type="rotate" values="30 0 -70;-6 0 -70;-38 0 -70;-6 0 -70;30 0 -70" keyTimes="0;0.25;0.5;0.75;1" dur="0.62s" begin="-0.31s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-70" x2="0" y2="-56"></line><g><animateTransform attributeName="transform" type="rotate" values="-62 0 -56;-88 0 -56;-62 0 -56" keyTimes="0;0.5;1" dur="0.62s" begin="-0.31s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-56" x2="0" y2="-45"></line></g></g><g><animateTransform attributeName="transform" type="rotate" values="-112 0 -70;-134 0 -70;-112 0 -70" keyTimes="0;0.5;1" dur="0.62s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-70" x2="0" y2="-56"></line><g><animateTransform attributeName="transform" type="rotate" values="16 0 -56;-8 0 -56;16 0 -56" keyTimes="0;0.5;1" dur="0.62s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-56" x2="0" y2="-45"></line><g transform="translate(0 -45) rotate(124)"><g><line x1="0" y1="0" x2="-6" y2="-21"></line><line x1="0" y1="0" x2="5" y2="9"></line><circle cx="6.5" cy="11.5" r="3.6"></circle></g><g><animateTransform attributeName="transform" type="rotate" values="0 0 0;-30 0 0;0 0 0" keyTimes="0;0.5;1" dur="0.31s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="0" x2="6" y2="-21"></line><line x1="0" y1="0" x2="-5" y2="9"></line><circle cx="-6.5" cy="11.5" r="3.6"></circle></g></g></g></g></g></g></g></svg><svg class="reference-rail-character reference-rail-character--client" viewBox="-50 -118 100 123" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><g transform="rotate(10 0 0)"><g><animateTransform attributeName="transform" type="translate" values="0 0;0 -4;0 0" keyTimes="0;0.5;1" dur="0.31s" begin="-0.1116s" repeatCount="indefinite" calcMode="linear"></animateTransform><g><animateTransform attributeName="transform" type="rotate" values="-34 0 -44;0 0 -44;27 0 -44;4 0 -44;-34 0 -44" keyTimes="0;0.3;0.55;0.75;1" dur="0.62s" begin="-0.4216s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-44" x2="0" y2="-22"></line><g><animateTransform attributeName="transform" type="rotate" values="8 0 -22;2 0 -22;44 0 -22;72 0 -22;28 0 -22;8 0 -22" keyTimes="0;0.3;0.55;0.75;0.9;1" dur="0.62s" begin="-0.4216s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-22" x2="0" y2="0"></line><line x1="0" y1="0" x2="9" y2="1"></line></g></g><g><animateTransform attributeName="transform" type="rotate" values="-34 0 -44;0 0 -44;27 0 -44;4 0 -44;-34 0 -44" keyTimes="0;0.3;0.55;0.75;1" dur="0.62s" begin="-0.1116s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-44" x2="0" y2="-22"></line><g><animateTransform attributeName="transform" type="rotate" values="8 0 -22;2 0 -22;44 0 -22;72 0 -22;28 0 -22;8 0 -22" keyTimes="0;0.3;0.55;0.75;0.9;1" dur="0.62s" begin="-0.1116s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-22" x2="0" y2="0"></line><line x1="0" y1="0" x2="9" y2="1"></line></g></g><line x1="0" y1="-72" x2="0" y2="-44"></line><circle cx="0" cy="-86" r="11"></circle><path d="M 3 -83 q 4 4 8 1"></path><g><animateTransform attributeName="transform" type="rotate" values="5 0 -86;-9 0 -86;5 0 -86" keyTimes="0;0.5;1" dur="0.31s" begin="0s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="-8" y1="-93" x2="-15" y2="-104"></line><line x1="-4" y1="-96" x2="-8" y2="-110"></line><line x1="2" y1="-97" x2="2" y2="-111"></line><line x1="7" y1="-94" x2="12" y2="-107"></line><line x1="10" y1="-90" x2="18" y2="-99"></line></g><g><animateTransform attributeName="transform" type="rotate" values="30 0 -70;-6 0 -70;-38 0 -70;-6 0 -70;30 0 -70" keyTimes="0;0.25;0.5;0.75;1" dur="0.62s" begin="-0.4216s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-70" x2="0" y2="-56"></line><g><animateTransform attributeName="transform" type="rotate" values="-62 0 -56;-88 0 -56;-62 0 -56" keyTimes="0;0.5;1" dur="0.62s" begin="-0.4216s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-56" x2="0" y2="-45"></line></g></g><g><animateTransform attributeName="transform" type="rotate" values="30 0 -70;-6 0 -70;-38 0 -70;-6 0 -70;30 0 -70" keyTimes="0;0.25;0.5;0.75;1" dur="0.62s" begin="-0.1116s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-70" x2="0" y2="-56"></line><g><animateTransform attributeName="transform" type="rotate" values="-62 0 -56;-88 0 -56;-62 0 -56" keyTimes="0;0.5;1" dur="0.62s" begin="-0.1116s" repeatCount="indefinite" calcMode="linear"></animateTransform><line x1="0" y1="-56" x2="0" y2="-45"></line></g></g></g></g></g></svg></div></div>`;
    const figures=screen.querySelectorAll('svg');
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const duration = still?340:2480;
    loginRun = new Promise(resolve=>{
      let frame, timer, previous, elapsed=0;
      function finish() {
        cancelAnimationFrame(frame);
        clearTimeout(timer);
        document.removeEventListener('visibilitychange', visibility);
        resolve();
      }
      function tick(time) {
        if (document.hidden) return;
        if (previous!==undefined) elapsed+=Math.min(64,time-previous);
        previous=time;
        if (elapsed>=duration) { finish(); return; }
        try {
          positionChase(screen,still?0.50:elapsed/duration);
          frame=requestAnimationFrame(tick);
        } catch (_) { finish(); }
      }
      function visibility() {
        cancelAnimationFrame(frame);
        clearTimeout(timer);
        previous=undefined;
        for (const figure of figures) {
          if (still || document.hidden) figure.pauseAnimations?.();
          else figure.unpauseAnimations?.();
        }
        if (document.hidden) return;
        if (theme) theme.content='#DFFF00';
        timer=setTimeout(finish,duration-elapsed+900);
        frame=requestAnimationFrame(tick);
      }
      root.classList.add('login-running');
      document.body.appendChild(screen);
      document.addEventListener('visibilitychange',visibility);
      visibility();
    }).finally(()=>{
      screen.remove();
      root.classList.remove('login-running');
      if (theme) theme.content=root.dataset.theme==='dark'?'#242424':'#D2D2D2';
      loginRun=null;
    });
    return loginRun;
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
      if (!state.me) safeStorageSet(loginRunKey, String(Date.now()));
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
    }, state.loginProvider === 'max' ? 2200 : 950);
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
    const nonce = state.loginNonce;
    const isMax = state.loginProvider === 'max';
    if (isMax && Date.now() >= state.maxExpires) return endMaxRequest('Время входа через MAX истекло. Начните ещё раз.');
    if (isMax && document.hidden) return;
    pollInFlight = true;
    try {
      const res = await api('poll', { nonce });
      if (state.loginNonce !== nonce) return;
      if (isMax && res.status !== 'ready') {
        if (!['pending','awaiting_phone','confirm'].includes(res.status)) {
          return endMaxRequest(res.status === 'failed' ? 'Не удалось открыть кабинет. Попробуйте ещё раз.' :
            'Запрос на вход через MAX отменён или истёк. Начните ещё раз.');
        }
        if (state.maxStep !== res.status) { state.maxStep = res.status; render(); }
        return;
      }
      if (res.status === 'ready' && res.token) {
        stopLoginPolling();
        state.loginAwaitingPhone = false;
        state.loginNonce = '';
        safeStorageSet(STORAGE_KEYS.loginPending, '');
        safeStorageSet(STORAGE_KEYS.token, res.token);
        if (!state.me) safeStorageSet(loginRunKey, String(Date.now()));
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
      if (isMax && state.loginNonce === nonce && state.maxStep !== 'offline') {
        state.maxStep = 'offline';
        render();
      }
      // Временный обрыв сети при возврате из браузера / OAuth не сбрасывает ожидание
    } finally {
      pollInFlight = false;
    }
  }

  async function performLogout() {
    if (guestDemo) return;
    endGuestPreview();
    clearPerfRef();
    safeStorageSet(loginRunKey, '');
    clearWorkData();
    state.modal = null;
    let endpoint = '';
    try {
      if (!androidPushBridge() && directPushAvailable()) {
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
    state.masterPush.statusLoaded = false;
    state.ownerOverview.data = null;
    state.ownerSalaries.data = null;
    state.ownerShifts.data = null;
    state.authStatus = 'login';
    state.authError = '';
    render();
  }

  // ─── Инициализация единой сессии и маршрутизация ──────────────────────────

  async function bootstrapSession() {
    if (guestDemo) return;
    endGuestPreview();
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
        if (state.loginProvider === 'max') {
          state.maxPair = pending.pair;
          state.maxStep = 'pending';
          state.maxExpires = pending.ts + 300000;
        }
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
      const c = readConsents(me);
      const crossing = playLoginRun();
      if (crossing && (!c.ready || me.device_lock?.locked)) await crossing;
      if (!c.ready) { showConsents(c); return; }
      if (!me.device_lock || typeof me.device_lock.locked !== 'boolean') {
        throw new Error('Не удалось проверить защиту входа. Повторите попытку.');
      }
      if (me.device_lock.locked) {
        if (await requestUnlock('entry',me.device_lock)) return bootstrapSession();
        return;
      }
      if (!me.role || (me.role !== 'guest' && !grant)) throw new Error('Требуется защищённый вход.');
      privacyPanel = null;
      const openingSession = !state.me || !state.activeTab;
      if (!acceptProfile(me)) return;
      const preloadMasters = loadBookingMasters({ skipRender: true });
      const preloadCard = loadGuestCard(true, { skipRender: true });

      if (me.salon && /^\d{4}-\d{2}-\d{2}$/.test(String(me.salon.today || ''))) {
        state.masterSchedule.date = me.salon.today;
        state.ownerOverview.date = me.salon.today;
        state.ownerShifts.dateFrom = me.salon.today;
        state.booking.calendarMonth = me.salon.today.slice(0, 7);
      }
      if (me.role === 'master' && me.staff_id) {
        Object.assign(state.chat, {aiMode:'personal', draft:'', aiMessages:[], aiLoadedMode:'', shiftContext:null});
        state.masterSchedule.staffFilter = Number(me.staff_id);
      } else if (me.role === 'owner' || me.role === 'admin') {
        state.masterSchedule.staffFilter = 'all';
      }

      const allowedViews = (ROLE_ALLOWED_VIEWS[me.role] || ROLE_ALLOWED_VIEWS.guest)
        .filter(id=>id!=='expenses' || canViewServiceBalances());

      const params = new URLSearchParams(window.location.search);
      const urlTab = params.get('tab') || params.get('panel');
      const urlMode = params.get('mode');
      const urlDate = params.get('date');
      const orderType = params.get('order_type');
      const orderId = params.get('order_id');

      // Choose once after authenticated profile resolution. Do not override the
      // manually selected chat on resume, consent refresh or a tab change.
      const forceClientChat = urlTab === 'chat' && urlMode === 'client' && allowedViews.includes('chat');
      const openCEO = !forceClientChat && openingSession && mayUseWorkChat() && allowedViews.includes('chat');
      if (forceClientChat) {
        Object.assign(state.chat, {aiMode:'client', aiMessages:[], aiLoadedMode:'', draft:'',
          pendingMsgId:'', shiftContext:null, shiftRequest:null, needsConsent:false, aiError:'', sendError:''});
      } else if (openCEO) {
        Object.assign(state.chat, {aiMode:'staff', aiMessages:[], aiLoadedMode:'', draft:'',
          pendingMsgId:'', shiftContext:null, shiftRequest:null, needsConsent:false, aiError:'', sendError:''});
      }
      const isStaffRole = me.role === 'master' || me.role === 'owner' || me.role === 'admin';
      if (isStaffRole && urlTab === 'schedule') {
        state.activeTab = 'schedule';
        if (urlDate && /^\d{4}-\d{2}-\d{2}$/.test(urlDate)) {
          state.masterSchedule.date = urlDate;
        }
      } else if (orderType && orderId) {
        state.activeTab = 'card';
      } else if (urlTab && allowedViews.includes(urlTab)) {
        state.activeTab = urlTab;
      } else if (isStaffRole && openingSession && allowedViews.includes('schedule')) {
        state.activeTab = 'schedule';
      } else if (openCEO) {
        state.activeTab = 'chat';
      } else if (!allowedViews.includes(state.activeTab)) {
        state.activeTab = (isStaffRole && allowedViews.includes('schedule')) ? 'schedule' : 'book';
      }

      if (crossing) await crossing;
      if (state.me !== me || state.authStatus !== 'checking') return;
      if (financeTab(state.activeTab) && !await requestUnlock('finance',me.device_lock)) state.activeTab='book';
      if (!crossing && state.activeTab === 'book') {
        await Promise.race([
          Promise.allSettled([preloadMasters, preloadCard]),
          new Promise((resolve) => setTimeout(resolve, 750)),
        ]);
      }

      if (state.me !== me || state.authStatus !== 'checking') return;
      state.authStatus = 'authed';
      if (pendingOffers) {
        const source=pendingOffers;
        pendingOffers='';
        try {sessionStorage.removeItem(offerRoute);} catch (_) {}
        if(me.role==='guest' && !(orderType && orderId)) {
          privacyOrigin=source;
          showConsents(c,true);
          return;
        }
      }

      // Если у текущей сессии (включая старый вход руководителя/мастера/гостя) ещё не определён номер — сразу предлагаем определить его в 1 касание
      if (!me.phone_linked && !state.phonePromptShownOnce && !(orderType && orderId)) {
        state.phonePromptShownOnce = true;
        state.modal = { type: 'link_phone', data: {} };
      }

      // Earlier APKs route guest notifications to the chat tab.
      if (me.role==='guest' && me.haircutReminder?.notice && state.activeTab==='chat' &&
          urlTab==='chat' && params.get('native_app')==='1' && !state.modal) {
        showToast(me.haircutReminder.notice);
      } else render();
      onTabActivated(state.activeTab);
      setTimeout(() => maybeShowStaffBirthday(me), 280);
      if (!state.masterPush.statusLoaded && ['master', 'owner', 'admin', 'guest'].includes(me.role)) {
        void syncMasterPushStatus();
      }
      if (nativePushAvailable() && ['master', 'owner', 'admin', 'guest'].includes(me.role) &&
          !['notifications', 'schedule'].includes(state.activeTab)) {
        nativePush('status').then(local => {
          if (state.me === me && local.active && local.allowed && local.renew) syncMasterPushStatus();
        }).catch(() => {});
      }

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

  async function switchTab(tabId) {
    if (!state.me) return;
    if (tabId==='expenses' && !canViewServiceBalances()) return;
    const allowed = ROLE_ALLOWED_VIEWS[state.me.role] || ROLE_ALLOWED_VIEWS.guest;
    if (!allowed.includes(tabId) || gate || lockedAway) return;
    const viewer=state.me;
    if (financeTab(tabId) && (tabId !== state.activeTab || !financial)) {
      if (!await requestUnlock('finance',viewer.device_lock) || viewer!==state.me) { render(); return; }
    }
    if (tabId !== 'security') protection = {};
    state.activeTab = tabId;
    if (tabId !== 'chat') stopChatPolling();
    render();
    onTabActivated(tabId);
  }

  function onTabActivated(tabId) {
    if (tabId === 'security') return loadSecurity();
    if (tabId === 'expenses') return loadServiceBalances();
    if (!state.me) return;
    const role = state.me.role;
    if (role==='guest' && ['book', 'records', 'card'].includes(tabId)) {
      if (tabId==='book' || tabId==='card') refreshHaircutNotice();
      if (!state.masterPush.statusLoaded && (nativePushAvailable() || (!androidPushBridge() && directPushAvailable()))) {
        void syncMasterPushStatus();
      }
    }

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
        syncMasterPushStatus();
      } else if (tabId === 'salary') {
        loadMasterSalary();
      } else if (tabId === 'notifications') {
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
        loadDailyBrief();
        loadOwnerOverview();
      } else if (tabId === 'salaries') {
        loadOwnerSalaries();
      }
    }
  }

  // ─── Единый раздел ЗАПИСЬ: ближайшее окно YClients + 3 нажатия + перенос ──

  async function loadBookingMasters(opts) {
    const skipRender = Boolean(opts && opts.skipRender);
    state.booking.mastersLoading = true;
    state.booking.mastersError = '';
    if (!skipRender) render();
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
      if (state.authStatus === 'authed') render();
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
    state.booking.repeatMode = false;
    state.booking.repeatBaseIds = [];
    state.booking.repeatAddonIds = [];
    state.booking.repeatAddonsOpen = false;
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

  let serviceLoad = 0;
  async function loadServicesForMaster(staffId) {
    const ticket = ++serviceLoad;
    const viewer = state.me;
    const current = () => ticket === serviceLoad && viewer === state.me &&
      Number(state.booking.selectedMaster?.id) === Number(staffId);
    state.booking.servicesLoading = true;
    state.booking.servicesError = '';
    render();
    try {
      const res = await api('services', { staff_id: staffId });
      if (!current()) return false;
      state.booking.services = res.services || [];
      return true;
    } catch (err) {
      if (!current()) return false;
      state.booking.servicesError = err.message || 'Не удалось загрузить услуги из YClients.';
      return false;
    } finally {
      if (current()) {
        state.booking.servicesLoading = false;
        render();
      }
    }
  }

  async function tapServiceInWizard(serviceId) {
    const sid = Number(serviceId);
    const idx = state.booking.selectedServiceIds.indexOf(sid);
    if (idx >= 0) state.booking.selectedServiceIds.splice(idx, 1);
    else state.booking.selectedServiceIds.push(sid);
    state.booking.activeRequestId = '';
    render();
  }

  let bookingTimeLoad = 0;
  async function proceedToSlotsStep() {
    if (!state.booking.selectedMaster || !state.booking.selectedServiceIds.length) return;
    state.booking.wizardOpen = true;
    state.booking.step = 3;
    const ticket = ++bookingTimeLoad;
    const viewer = state.me;
    const master = state.booking.selectedMaster;
    const current = () => viewer === state.me && ticket === bookingTimeLoad && state.booking.selectedMaster === master;
    state.booking.slotsLoading = true;
    state.booking.slotsError = '';
    render();
    try {
      const res = await api('dates', {
        staff_id: state.booking.selectedMaster.id,
        service_ids: state.booking.selectedServiceIds,
      });
      if (!current()) return;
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
        if (!current()) return;
        state.booking.slots = slRes.slots || [];
      }
    } catch (err) {
      if (!current()) return;
      state.booking.slotsError = err.message || 'Не удалось получить свободные окна.';
    } finally {
      if (current()) {
        state.booking.slotsLoading = false;
        render();
      }
    }
  }

  async function selectBookingDate(dateStr) {
    if (!state.booking.selectedMaster || !dateStr) return;
    state.booking.selectedDate = dateStr;
    const ticket = ++bookingTimeLoad;
    const viewer = state.me;
    const master = state.booking.selectedMaster;
    const current = () => viewer === state.me && ticket === bookingTimeLoad && state.booking.selectedMaster === master;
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
      if (!current()) return;
      state.booking.slots = res.slots || [];
    } catch (err) {
      if (!current()) return;
      state.booking.slotsError = err.message || 'Не удалось загрузить время на выбранную дату.';
    } finally {
      if (current()) {
        state.booking.slotsLoading = false;
        render();
      }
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
          atmosphere: rec.atmosphere || 'normal',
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
      const bookPayload = {
        ad_ref:state.me?.role==='guest'&&!state.booking.invitation?perfRef():undefined,
        invitation: state.booking.invitation?.token,
        staff_id: state.booking.selectedMaster.id,
        service_ids: state.booking.selectedServiceIds,
        date: state.booking.selectedDate,
        time: timeStr,
        request_id: state.booking.activeRequestId,
      };
      if (state.booking.repeatMode && state.booking.repeatAddonIds.length > 0) {
        bookPayload.one_time_addon_ids = [...state.booking.repeatAddonIds];
      }
      const res = await api('book', bookPayload);
      clearPerfRef();
      if(state.booking.invitation)refreshPass();
      state.booking.invitation=null;
      state.booking.repeatMode = false;
      state.booking.repeatBaseIds = [];
      state.booking.repeatAddonIds = [];
      state.booking.repeatAddonsOpen = false;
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
        atmosphere: res.atmosphere || 'normal',
      };
      state.booking.step = 4;
      showToast('Запись подтверждена и добавлена в вашу карту.');
      loadGuestCard(true);
      setTimeout(() => { maybeOpenPushOnboarding('booked'); }, 320);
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

  function lastRegularVisit() {
    const card = state.card.data;
    if (!card?.profile?.phone_linked || card.profile.status_code !== 'regular' ||
        state.card.error || state.booking.invitation || state.booking.rescheduleRecord) return null;
    // YCLIENTS history is newest first. Never silently fall back to an older appointment.
    const visit = (card.history || []).find(item => item.status === 'completed');
    const repIds = visit?.repeat_service_ids?.length ? visit.repeat_service_ids : visit?.service_ids;
    return visit?.can_repeat && visit.record_id && visit.staff_id && repIds?.length ? visit : null;
  }

  function renderRepeatShortcut(b) {
    const visit = lastRegularVisit();
    if (!visit || b.mastersLoading || b.mastersError) return '';
    const repSvcs = visit.repeat_services?.length ? visit.repeat_services : (visit.services || []);
    const titles = repSvcs.map(s => s.title).filter(Boolean);
    const line = [visit.master_name, titles.join(', ')].filter(Boolean).join(' · ');
    return '<button type="button" class="book-last" data-act="book-last" data-rid="' + esc(visit.record_id) + '">' +
      '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3.5 10a8.5 8.5 0 1 1 .9 6M3.5 4.5V10H9M12 7.5V12l3 2"/></svg>' +
      '<span><strong>Мне как в прошлый раз</strong><small>' + esc(line) + '</small></span>' +
      '<span class="master-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span></button>';
  }

  function renderStaffBookOtherShortcut(b) {
    if (guestDemo || !state.me || b.mastersLoading || b.mastersError) return '';
    const role = state.me.role;
    if (role !== 'master' && role !== 'admin' && role !== 'owner') return '';
    const sub = role === 'master'
      ? 'Экстренная запись клиента по имени и номеру'
      : 'Быстрая запись клиента к любому мастеру в YCLIENTS';
    return '<button type="button" class="book-last book-other-staff" data-act="open-staff-book">' +
      '<svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.6"/><path d="M2.8 19.2c0-3.2 2.8-5.4 6.2-5.4s6.2 2.2 6.2 5.4M19 8v6M16 11h6"/></svg>' +
      '<span><strong>Записать другого человека</strong><small>' + esc(sub) + '</small></span>' +
      '<span class="master-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span></button>';
  }

  async function startRepeatVisit(visitItem) {
    const b = state.booking;
    const viewer = state.me;
    const repIdsRaw = visitItem?.repeat_service_ids?.length ? visitItem.repeat_service_ids : visitItem?.service_ids;
    const repSvcsRaw = visitItem?.repeat_services?.length ? visitItem.repeat_services : (visitItem?.services || []);
    if (!visitItem?.staff_id || !repIdsRaw?.length || b.submitting) return;
    state.activeTab = 'book';
    bookingTimeLoad++;
    Object.assign(b, {
      wizardOpen: true, step: 1, rescheduleRecord: null, confirmedVisit: null, activeRequestId: '',
      selectedMaster: null, selectedServiceIds: [], services: [], servicesError: '', servicesLoading: false,
      selectedDate: '', dates: [], slots: [], slotsError: '', slotsLoading: false,
      serviceCategory: 'all', calendarOpen: false, multiMode: true,
      repeatMode: true, repeatBaseIds: [], repeatAddonIds: [], repeatAddonsOpen: false,
    });
    if (!b.masters.length) await loadBookingMasters();
    if (state.me !== viewer || state.activeTab !== 'book' || !b.wizardOpen || b.step !== 1) return;
    const master = b.masters.find(m => Number(m.id) === Number(visitItem.staff_id));
    if (!master) {
      b.repeatMode = false;
      render();
      showToast('Мастер из прошлого визита сейчас недоступен. Выберите другого мастера.', true);
      return;
    }
    b.selectedMaster = master;
    b.step = 2;
    if (!await loadServicesForMaster(master.id)) return;
    if (state.activeTab !== 'book' || !b.wizardOpen || b.step !== 2 || b.selectedMaster !== master) return;
    const ids = repIdsRaw.map(Number);
    const available = new Set(b.services.map(service => Number(service.id)));
    const original = repSvcsRaw;
    if (ids.length !== original.length || new Set(ids).size !== ids.length ||
        original.some(s => Number(s.amount || 1) !== 1) ||
        !ids.every(id => Number.isSafeInteger(id) && id > 0 && available.has(id))) {
      b.repeatMode = false;
      showToast('Состав услуг изменился. Выберите услуги из текущего прайса.', false);
      return;
    }
    b.repeatBaseIds = [...ids];
    b.repeatAddonIds = [];
    b.selectedServiceIds = [...ids];
    b.multiMode = true;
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

  let guestCardInflight = false;
  async function loadGuestCard(silent, opts) {
    if (guestCardInflight && silent) return;
    const skipRender = Boolean(opts && opts.skipRender);
    guestCardInflight = true;
    if (!silent) {
      state.card.loading = true;
      state.card.error = '';
      if (!skipRender) render();
    }
    try {
      const data = await api('card', {});
      state.card.error = '';
      state.card.data = data;
      if (state.booking.confirmedVisit && Array.isArray(data.upcoming)) {
        const matched = data.upcoming.find((u) => Number(u.record_id) === Number(state.booking.confirmedVisit.record_id));
        if (matched && matched.atmosphere) {
          state.booking.confirmedVisit.atmosphere = matched.atmosphere;
        }
      }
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
      guestCardInflight = false;
      state.card.loading = false;
      state.card.initialSettled = true;
      if (state.authStatus === 'authed') render();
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

  const VISIT_ATMOSPHERE_OPTIONS = [
    { key: 'normal', label: 'По настроению' },
    { key: 'quiet',  label: 'В тишине' },
    { key: 'talk',   label: 'Открыт к беседе' },
  ];

  function normalizeVisitAtmosphere(raw) {
    return raw === 'quiet' || raw === 'talk' ? raw : 'normal';
  }

  function renderVisitAtmospherePicker(recordId, currentMood) {
    const rid = Number(recordId);
    if (!rid || rid <= 0) return '';
    const mood = normalizeVisitAtmosphere(currentMood);
    const busyMap = state.card.atmosphereSavingById || {};
    const busy = Boolean(busyMap[rid]);
    const statusText = busy ? 'Сохраняем…' : (mood === 'normal' ? 'По желанию' : 'Видит мастер');
    return (
      '<div class="visit-atmo-box">' +
      '<div class="visit-atmo-head">' +
      '<span class="visit-atmo-label">Атмосфера визита</span>' +
      '<span class="visit-atmo-status mono">' + esc(statusText) + '</span>' +
      '</div>' +
      '<div class="visit-atmo-grid" role="group" aria-label="Атмосфера визита">' +
      VISIT_ATMOSPHERE_OPTIONS.map((opt) => {
        const active = mood === opt.key;
        return (
          '<button type="button" class="visit-atmo-pill' + (active ? ' active' : '') + '" ' +
          'data-act="set-visit-atmosphere" data-rid="' + esc(rid) + '" data-mood="' + esc(opt.key) + '" ' +
          'aria-pressed="' + (active ? 'true' : 'false') + '"' + (busy ? ' disabled' : '') + '>' +
          esc(opt.label) +
          '</button>'
        );
      }).join('') +
      '</div>' +
      (mood === 'quiet'
        ? '<div class="visit-atmo-hint">Только уточним детали стрижки в начале — без лишних разговоров.</div>'
        : '') +
      '</div>'
    );
  }

  async function saveVisitAtmosphere(recordId, nextMoodRaw) {
    const rid = Number(recordId);
    const nextMood = normalizeVisitAtmosphere(nextMoodRaw);
    if (!rid || rid <= 0) return;
    if (!state.card.atmosphereSavingById) state.card.atmosphereSavingById = {};
    if (state.card.atmosphereSavingById[rid]) return;

    const upcoming = (state.card.data && state.card.data.upcoming) || [];
    const targetVisit = upcoming.find((v) => Number(v.record_id) === rid);
    const cv = (state.booking.confirmedVisit && Number(state.booking.confirmedVisit.record_id) === rid)
      ? state.booking.confirmedVisit
      : null;
    const prevMood = normalizeVisitAtmosphere(
      (targetVisit && targetVisit.atmosphere) || (cv && cv.atmosphere) || 'normal'
    );
    if (prevMood === nextMood) return;

    state.card.atmosphereSavingById[rid] = true;
    if (targetVisit) targetVisit.atmosphere = nextMood;
    if (cv) cv.atmosphere = nextMood;
    render();

    try {
      const res = await api('wishes', {
        mode: 'visit_atmosphere',
        record_id: rid,
        atmosphere: nextMood,
        request_id: newReqId('atmo'),
      });
      const confirmedMood = normalizeVisitAtmosphere(res && res.atmosphere ? res.atmosphere : nextMood);
      if (targetVisit) targetVisit.atmosphere = confirmedMood;
      if (cv) cv.atmosphere = confirmedMood;
      showToast(
        confirmedMood === 'quiet'
          ? 'Передали мастеру: визит в тишине.'
          : (confirmedMood === 'talk'
              ? 'Передали мастеру: открыты к беседе.'
              : 'Атмосфера визита: по настроению.')
      );
    } catch (err) {
      if (targetVisit) targetVisit.atmosphere = prevMood;
      if (cv) cv.atmosphere = prevMood;
      showToast(err.message || 'Не удалось обновить атмосферу визита.', true);
    } finally {
      delete state.card.atmosphereSavingById[rid];
      render();
    }
  }

  const giftStates = { scheduled:'Ждёт вручения', review:'Нужна проверка', sent:'Отправлено', pending:'Ожидает оплаты' };
  const giftStaff = () => ['owner','admin'].includes(state.me?.role);
  const giftButton = (id,label,value='',primary=false,disabled=false) =>
    `<button type="button" class="btn btn-full ${primary?'btn-accent':'btn-surface'}" data-act="gift-${id}" data-value="${esc(value)}" ${disabled?'disabled':''}>${esc(label)}</button>`;
  const giftNote = s => `<div class="gf-note">${esc(s)}</div>`;
  const giftVpnNote = '<div class="gf-note" role="note"><strong>VPN может помешать загрузке ЮKassa.</strong> Рекомендуем отключить его перед оплатой.</div>';
  function giftField(label,key,value='',placeholder='',type='text',len=140) {
    return `<label class="gf-field"><span class="field-label">${esc(label)}</span><input class="input" type="${type}" data-gf="${key}" value="${esc(value)}" placeholder="${esc(placeholder)}" maxlength="${len}" autocomplete="off"></label>`;
  }
  function giftChoice(key,options,value) {
    return `<div class="gf-choices gf-n${options.length}">${options.map(([id,label])=>`<button type="button" aria-pressed="${String(id)===String(value)}" data-act="gift-choose" data-key="${key}" data-value="${esc(String(id))}">${esc(label)}</button>`).join('')}</div>`;
  }
  const giftShareText='Для вас подарок от «Мужской Эстетики»!';
  function giftMessengerButton(o,channel,label) {
    return `<button type="button" class="btn btn-accent" data-act="gift-${channel}" data-value="${esc(o.oid)}">
      ${navIconSVG(channel)}${label}</button>`;
  }
  function giftLink(o) {
    const gift=o.kind==='gift';
    const open=`<a class="btn btn-full ${gift?'btn-surface':'btn-accent'}" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${gift?'Посмотреть подарок':'Открыть QR и PDF'} ↗</a>`;
    if(!gift) return open+giftButton('copy','Скопировать ссылку',o.oid);
    const canShare=typeof navigator.share==='function';
    return `<div class="gf-stack">
      <div class="field-label">Отправить подарок</div>
      <div class="gf-messengers">
        ${giftMessengerButton(o,'telegram','Telegram')}
        ${giftMessengerButton(o,'whatsapp','WhatsApp')}
      </div>
      ${giftNote('Выберите личный чат и нажмите «Отправить». По ссылке можно воспользоваться сертификатом.')}
      ${canShare?giftButton('share','Другие приложения',o.oid):''}
      ${giftButton('copy','Скопировать ссылку',o.oid)}
      ${open}</div>`;
  }
  function giftPayment(m) {
    const p=m.payment;
    return `<div class="gf-row">
      <strong>Заказ сохранён · ${esc(fmtRub(p.price))}</strong>
      ${giftNote('Оплатите заказ на странице ЮKassa. После оплаты вернитесь сюда.')}
      ${giftVpnNote}
      <a class="btn btn-full btn-accent" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">Открыть ЮKassa ↗</a>
      ${giftButton('refresh','Проверить оплату',p.oid)}
      ${giftNote('Если страница не загрузилась, откройте ссылку на оплату в другом браузере. Создавать новый заказ не нужно.')}
      ${giftButton('paycopy','Скопировать ссылку на оплату')}</div>`;
  }
  document.addEventListener('load',e=>{
    if(e.target.matches?.('img.gf-silver'))e.target.classList.add('loaded');
  },true);
  function giftOrders(m,staff) {
    const rows=m.orders||[];
    const focus=!staff&&m.focusOrder&&rows.find(o=>o.oid===m.focusOrder);
    const orders=(focus?[focus,...rows.filter(o=>o!==focus)]:rows).map(o=>{
      const status=o.expired?'Срок истёк':o.delivery==='pending'||o.delivery==='review'?giftStates[o.delivery]:!o.balance?'Использован':
        o.delivery==='share'?(o.kind==='gift'?'Ссылка готова':'Активен'):giftStates[o.delivery]||'Проверить';
      return `<article class="gf-row"><strong>${esc(o.name)} · ${esc(fmtRub(o.amount))}</strong>
        ${o.price===0&&state.me?.role==='owner'?giftNote('Бесплатный выпуск · 0 ₽'):o.price && o.price!==o.amount?giftNote((o.delivery==='pending'?'К оплате ':o.delivery==='review'?'Цена заказа ':'Оплачено ')+fmtRub(o.price)+' · разовая цена'):''}
        ${giftNote([o.kind==='gift'?'В подарок':'Для себя',status,o.sent||o.due||o.issued].filter(Boolean).join(' · '))}
        ${o.delivery==='pending'&&o.resumable?giftVpnNote+giftButton('resume','Продолжить оплату '+fmtRub(o.price),o.oid,true):''}
        ${o.delivery==='pending'?giftButton('refresh','Проверить оплату',o.oid):giftNote('Остаток '+fmtRub(o.balance)+(o.expires?' · до '+o.expires:''))}
        ${staff?giftNote('Заказ '+o.oid.slice(-8)):''}
        ${!staff&&o.valid&&o.url?giftLink(o):''}
        </article>`;
    }).join('');
    if(staff) return orders;
    const old=state.card.data?.certificates||[];
    return orders+old.map(c=>`<article class="gf-row"><strong>${esc(fmtRub(c.amount))} · ${esc(c.status_label)}</strong><div class="mono">${esc(c.code)}</div>
      ${giftNote('До '+fmtDateHuman(c.expires_at))}<button class="back-btn" data-act="copy-cert-code" data-code="${esc(c.code)}">Копировать</button></article>`).join('')||
      giftNote('Здесь появятся ваши сертификаты и ссылки на подарки.');
  }
  const giftOwnerOffer=m=>!guestDemo&&!m.staff&&state.authStatus==='authed'&&state.me?.role==='owner'
    &&m.complimentary?.amount===5000&&m.complimentary.price===0;
  const giftOwnerChoice=m=>m.amount===5000&&m.kind==='gift'&&giftOwnerOffer(m);
  function giftPrice(m) {
    if(giftOwnerChoice(m))return 0;
    return m.offer?.amount===m.amount ? m.offer.price : m.amount;
  }
  function giftForm(m) {
    if(m.checkIssued)return giftNote('Проверьте, появился ли подарок в разделе «Мои».')+giftButton('mine','Мои сертификаты','',true);
    if(!m.amount) return giftButton('options','Проверить доступность');
    const price=giftPrice(m), pending=m.offer?.amount===m.amount && m.offer.pending;
    const product=`<div class="gf-cover"><span aria-hidden="true">МУЖСКАЯ<br>ЭСТЕТИКА</span><strong aria-hidden="true">${esc(fmtRub(m.amount))}</strong>
      <img class="gf-silver" fetchpriority="high" src="/app/gift-${Number(m.amount)}-front.jpg?v=47" alt="Подарочный сертификат ${esc(fmtRub(m.amount))}"></div>
      ${giftChoice('amount',[2000,3000,5000].map(a=>[a,fmtRub(a)]),m.amount)}`;
    const recipient=giftChoice('kind',[['self','Для себя'],['gift','В подарок']],m.kind);
    if(giftOwnerChoice(m))return product+recipient+`
      <div class="gf-preview gf-once">${navIconSVG('gift')}<div><strong>Бесплатно</strong>Один сертификат на ${esc(fmtRub(m.amount))}</div></div>
      ${giftField('Кому','name',m.name,'Имя получателя','text',60)}
      <label class="gf-field"><span class="field-label">Поздравление · по желанию</span>
        <textarea class="input" rows="3" data-gf="greeting" maxlength="240" placeholder="Напишите пару тёплых слов">${esc(m.greeting)}</textarea></label>
      ${giftNote('Подарок сохранится в разделе «Мои». Вы сами выберете, кому и когда отправить ссылку.')}
      ${giftButton('owner-issue','Оформить за 0 ₽','',true)}
      ${m.error?giftButton('mine','Проверить мои сертификаты'):''}`;
    if(pending) return product+`
      <strong>Заказ уже создан · ${esc(fmtRub(price))}</strong>
      ${giftNote(pending.name)}
      ${giftVpnNote}
      ${giftButton('resume','Продолжить оплату '+fmtRub(price),pending.oid,true,!m.ready)}
      ${giftButton('mine','Мои сертификаты')}`;
    const gift=m.kind==='gift';
    const rc=state.me?.phone_linked?state.me.phone_masked:'';
    return product+`
      ${price!==m.amount?`<strong>Разовая цена · ${esc(fmtRub(price))}</strong>${giftNote('После оплаты на сертификате будет '+fmtRub(m.amount)+'.')}`:''}
      ${recipient}
      ${gift?giftField('Кому','name',m.name,'Имя получателя','text',60):''}
      ${gift?giftField('Поздравление · по желанию','greeting',m.greeting,'Напишите пару тёплых слов','text',240):''}
      ${giftNote(gift?'После оплаты выберите мессенджер и отправьте готовую ссылку. Получатель сможет открыть подарок без приложения.':'Сертификат с QR-кодом появится в разделе «Мои» после оплаты.')}
      ${giftField('Ваш телефон или почта для чека','receipt',m.receipt,rc||'Телефон или e-mail покупателя')}
      ${giftNote((rc?'Если оставить пустым, чек получит '+rc+'. ':'')+'Срок действия — 12 месяцев с покупки. Можно использовать частями.')}
      ${m.ready===false?giftNote('Оплата временно недоступна. Ваши сертификаты можно открыть во вкладке «Мои».'):giftVpnNote}
      ${giftButton('pay',m.busy?'Подождите…':m.ready===false?'Оплата недоступна':'Оплатить '+fmtRub(price)+' · ЮKassa','',true,!m.ready||m.busy)}
      ${m.ready===false?giftButton('options','Проверить доступность'):''}`;
  }
  const giftGalleryIcon='<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="4"/><circle cx="9" cy="9" r="1.5"/><path d="m4 17 4-4 3 3 5-5 5 5"/></svg>';
  const giftScanIcon='<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3H5a2 2 0 0 0-2 2v3m13-5h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3m13-5v3a2 2 0 0 1-2 2h-3M3 12h18"/></svg>';
  function giftManagement(m) {
    if(m.offerPass)return scanOffer(m.offerPass);
    if(m.section==='ledger'){
      const t=m.totals;
      if(!t) return '';
      return `<div class="gf-preview"><div>Продано · ${t.sold}</div><div class="gf-amount">${esc(fmtRub(t.sales))}</div><div>Остатки · ${esc(fmtRub(t.balance))}</div></div>
        ${t.complimentary?giftNote('Бесплатно выдано · '+t.complimentary):''}
        ${giftNote('Сертификаты новой версии приложения · за всё время')}
        <div class="field-label">Списания</div>
        ${(m.history||[]).map(h=>`<article class="gf-row"><strong>${h.kind==='full'?'Полное погашение без визита':'Визит № '+esc(String(h.visit))} · ${esc(fmtRub(h.rub))}</strong>
        ${giftNote(h.created+' · '+h.actor)}${giftNote('Заказ '+h.oid.slice(-8)+' · осталось '+fmtRub(h.balance))}
        ${h.kind==='full'?'':h.checked?giftNote('Сверено · '+h.checked):giftButton('confirm','Отметить сверенным с YCLIENTS',String(h.id))}</article>`).join('')||giftNote('Пока нет списаний.')}
        <div class="field-label">${t.complimentary?'Выданные сертификаты':'Продажи'}</div>${giftOrders(m,true)}
        ${m.page?giftButton('page','Назад',String(m.page-1)):''}${m.more?giftButton('page','Далее',String(m.page+1)):''}`;
    }
    if(m.result?.kind==='full') return `<div class="gf-preview" role="status">Сертификат погашен полностью<div class="gf-amount">${esc(fmtRub(m.result.rub))}</div>Остаток · ${esc(fmtRub(m.result.remaining))}</div>
      ${giftNote('Списание без визита сохранено в журнале. Оплата в YCLIENTS не вносилась.')}
      ${giftButton('reset','Следующий сертификат','',true)}`;
    if(m.result) return `<div class="gf-preview">Списание учтено<div class="gf-amount">${esc(fmtRub(m.rub))}</div>Остаток · ${esc(fmtRub(m.result.remaining))}</div>
      ${giftNote('Визит № '+m.visit+'. Внесите оплату сертификатом в YCLIENTS вручную. После сверки подтвердите ниже.')}
      ${m.checked?giftNote('Сверено с YCLIENTS'):giftButton('confirm','Я внёс оплату в YCLIENTS',String(m.result.charge_id),true)}
      ${giftButton('reset','Следующий сертификат')}`;
    const g=m.gift;
    if(!g) return `${apkUpdateAvailable?apkUpdateLink('Обновить для сканирования QR'):
      `<button type="button" class="btn btn-accent btn-full" data-act="gift-camera">${giftScanIcon}Сканировать QR</button>`}
      <label class="btn btn-surface btn-full gf-capture">${giftGalleryIcon}Выбрать из галереи<input type="file" accept="image/*" id="gf-photo" aria-label="Выбрать из галереи"></label>
      ${giftNote(m.isOffer?'Наведите камеру на QR приглашения. Сначала сверим гостя и условия.':'После сканирования появится остаток. Списание нужно подтвердить отдельно.')}
      ${giftField(m.isOffer?'Или введите код приглашения':'Или введите код сертификата','code',m.code,m.isOffer?'MI-…':'ME-…','text',36)}
      ${giftButton('lookup',m.isOffer?'Проверить приглашение':'Проверить остаток','',false,m.busy)}
      ${m.isOffer?'':giftNote('Для новых электронных сертификатов. Печатные карты погашаются по прежним правилам.')}`;
    const v=(m.visits||[]).find(x=>String(x.id)===m.visit);
    const valid=g.balance>0&&!g.expired;
    const preview=`<div class="gf-preview">${esc(g.name)}<div class="gf-amount">${esc(fmtRub(g.balance))}</div>
      ${g.expired?'Срок истёк':g.balance?'Остаток · до '+esc(g.expires):'Уже использован'}</div>`;
    if(valid&&m.confirmFull) return `${preview}
      <strong>Погасить весь остаток без визита?</strong>
      ${giftNote('На сертификате останется 0 ₽. Списание попадёт в журнал приложения. В YCLIENTS оплата не появится.')}
      ${giftButton('cancel-full','Отмена')}
      ${giftButton('redeem-full','Списать '+fmtRub(g.balance),'',true)}`;
    return `${preview}
      ${valid&&!v?`<div class="field-label">Без привязки к визиту</div>
      ${giftButton('ask-full','Погасить полностью','',true)}`:''}
      ${valid&&m.visits?.length?`<label class="gf-field"><span class="field-label">Визит сегодня · YCLIENTS</span>
      <select class="input" data-gf="visit"><option value="">Выберите визит</option>
      ${m.visits.map(x=>`<option value="${x.id}" ${x===v?'selected':''}>${esc([x.time,x.name,x.master,fmtRub(x.price)].join(' · '))}</option>`).join('')}</select></label>
      ${v?giftField('Сумма списания, ₽','rub',m.rub,'До '+Math.min(v.price,g.balance),'number'):''}
      ${v?giftNote('Визит № '+v.id+' · '+v.name+' · '+v.master+' · '+v.time+'. Оплата в YCLIENTS вносится отдельно.'):''}
      ${v?giftButton('charge','Списать с сертификата','',true,m.busy):''}`:valid?
        (m.visits?giftNote('Доступных визитов на сегодня нет.'):'')+giftButton('visits','Выбрать визит в YCLIENTS'):''}
      ${giftButton('reset','Другой код')}`;
  }
  function renderGift(m) {
    const opts=m.isOffer?[]:m.staff?[['scan','Погасить'],...(state.me.role==='owner'?[['ledger','Журнал']]:[])]:
      [['buy','Купить'],['mine','Мои']];
    return `<div class="modal-backdrop" data-act="close-modal-bg"><div class="modal-sheet gf"><div class="sheet-handle"></div>
      <div class="gf-top"><div><p class="eyebrow">${m.staff?'Касса · YCLIENTS':'Магазин'}</p><h3>${m.isOffer?'Приглашение MAYA':'Подарочные сертификаты'}</h3></div>
      <button type="button" class="back-btn" data-act="close-modal" aria-label="Закрыть">✕</button></div>
      <div class="gf-stack">${opts.length>1?giftChoice('section',opts,m.section):''}
      ${m.error?`<div class="banner banner-error" role="alert">${esc(m.error)}</div>`:''}
      ${!m.busy&&m.issuedNow?'<div class="gf-preview gf-once" role="status">'+navIconSVG('gift')+'<div><strong>Подарок готов</strong>Отправьте ссылку другу в личном сообщении.</div></div>':''}
      ${m.busy?giftNote('Подождите…'):m.staff?giftManagement(m):m.payment?giftPayment(m):m.section==='buy'?giftForm(m):giftOrders(m,false)}
      ${!m.busy&&!m.payment&&['ledger','mine'].includes(m.section)?giftButton('reload',m.issuedNow?'Все мои сертификаты':'Обновить'):''}</div></div></div>`;
  }
  async function openShopCertCheckout(amount,section='buy',focusOrder='') {
    const isOffer=section==='offer';
    if(isOffer)section='scan';
    const staff=section==='scan';
    const viewer=state.me;
    if(!viewer||staff&&!giftStaff()) return;
    if(staff&&viewer.role==='owner'&&(!await requestUnlock('finance',viewer.device_lock)||viewer!==state.me)) return;
    if(!staff&&!state.card.data&&!state.card.loading) loadGuestCard(true);
    const m={type:'shop',isOffer,staff,section,amount:Number(amount)||null,kind:'self',name:'',greeting:'',receipt:'',page:0,focusOrder};
    state.modal=m;
    await giftAction('reload');
  }
  function giftInput(e) {
    const t=e.target, m=state.modal, key=t.dataset?.gf;
    if(m?.type!=='shop'||!key||m.busy) return;
    m[key]=t.value;
    m.rid='';
    if(key==='visit'&&e.type==='change') {
      const v=m.visits.find(x=>String(x.id)===m.visit);
      m.rub=v?String(Math.min(v.price,m.gift.balance)):'';
      render();
    }
  }
  document.addEventListener('input',giftInput);
  document.addEventListener('change',giftInput);
  // Keep the live preview outside the re-rendered app shell. Never upload frames.
  let giftCamera=null, giftQrLoad=null;
  function canScanGift(m){
    return m===state.modal&&m?.type==='shop'&&m.staff&&giftStaff()&&m.section==='scan'&&
      !m.gift&&!m.offerPass&&!m.result&&!lockedAway&&!gate;
  }
  function loadGiftQr(){
    if(window.jsQR)return Promise.resolve(window.jsQR);
    if(!giftQrLoad){
      giftQrLoad=new Promise((resolve,reject)=>{
        const el=document.createElement('script');
        const fail=()=>{el.remove();reject(Error('Не удалось загрузить сканер. Проверьте подключение.'));};
        const timer=setTimeout(fail,12000);
        el.src='/app/gift-qr.js?v=47';
        el.onload=()=>{clearTimeout(timer);if(window.jsQR)resolve(window.jsQR);else fail();};
        el.onerror=()=>{clearTimeout(timer);fail();};
        document.head.append(el);
      }).catch(err=>{giftQrLoad=null;throw err;});
    }
    return giftQrLoad;
  }
  function readGiftQr(source,canvas,live){
    const w=live?source.videoWidth:source.naturalWidth,h=live?source.videoHeight:source.naturalHeight;
    if(!w||!h)return '';
    const sw=live?Math.min(w,h):w,sh=live?sw:h;
    const scale=Math.min(1,(live?640:1800)/Math.max(sw,sh));
    const width=Math.max(1,Math.round(sw*scale)),height=Math.max(1,Math.round(sh*scale));
    if(canvas.width!==width)canvas.width=width;
    if(canvas.height!==height)canvas.height=height;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(source,(w-sw)/2,(h-sh)/2,sw,sh,0,0,width,height);
    const pixels=ctx.getImageData(0,0,width,height);
    return window.jsQR(pixels.data,width,height,{inversionAttempts:live?'dontInvert':'attemptBoth'})?.data?.trim()||'';
  }
  function stopGiftCamera(){
    const s=giftCamera;
    if(!s)return;
    giftCamera=null;
    clearTimeout(s.timer);
    clearTimeout(s.startup);
    s.stream?.getTracks().forEach(t=>t.stop());
    s.video.pause();
    s.video.srcObject=null;
    if(s.dialog.open)s.dialog.close();
    s.dialog.remove();
  }
  function giftScanResult(m,code){
    if(!canScanGift(m)||m.busy)return;
    stopGiftCamera();
    if(/^MI-[A-F0-9]{32}$/i.test(code)){m.isOffer=true;m.code=code.toUpperCase();return giftAction('lookup');}
    if(m.isOffer){m.error='Нужен QR приглашения MAYA. Выберите фото или введите код.';render();return;}
    if(/^ME-[A-F0-9]{16}$/i.test(code)){
      m.code=code.toUpperCase();
      return giftAction('lookup');
    }
    m.error=/^https:\/\/malesthetic\.pro\/g\/b\//i.test(code)
      ?'Это печатная карта. Для неё действует прежний порядок.'
      :code?'Этот QR-код не относится к электронному сертификату.':'QR-код не найден. Выберите другое фото или введите код.';
    render();
  }
  async function startGiftCamera(m){
    if(!canScanGift(m)||m.busy||giftCamera)return;
    if(!navigator.mediaDevices?.getUserMedia||!window.HTMLDialogElement){
      m.error='Камера недоступна. Выберите фото из галереи или введите код.';render();return;
    }
    const dialog=document.createElement('dialog');
    dialog.className='modal-sheet gf-camera';
    dialog.setAttribute('aria-labelledby','gf-scan-title');
    dialog.innerHTML=
      '<div class="sheet-handle"></div><div class="gf-top"><div class="brand-lockup">'+
      '<span class="brand-logo-tile">'+monogramSVG('#141414',20)+'</span>'+
      '<div><p class="eyebrow">Мужская Эстетика</p><h3 id="gf-scan-title">'+(m.isOffer?'QR приглашения':'Сканер сертификата')+'</h3></div></div>'+
      '<button type="button" class="back-btn" aria-label="Закрыть сканер"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M5 5l14 14M19 5L5 19"/></svg></button></div>'+
      '<div class="gf-view"><video id="gf-live" muted playsinline autoplay aria-hidden="true"></video><div aria-hidden="true"></div></div>'+
      '<p role="status">Разрешите доступ к камере…</p>'+
      '<button type="button" class="btn btn-surface btn-full">'+giftGalleryIcon+'Выбрать из галереи</button>';
    const video=dialog.querySelector('video'),status=dialog.querySelector('[role=status]');
    video.muted=true;
    const s=giftCamera={dialog,video,modal:m};
    const canvas=document.createElement('canvas');
    function fail(message){
      if(giftCamera!==s)return;
      stopGiftCamera();
      if(canScanGift(m)){m.error=message;render();}
    }
    function frame(){
      if(giftCamera!==s)return;
      if(!canScanGift(m)||document.hidden||!dialog.open){stopGiftCamera();return;}
      if(video.readyState>=2&&video.videoWidth){
        clearTimeout(s.startup);
        try{
          const code=readGiftQr(video,canvas,true);
          if(code){giftScanResult(m,code);return;}
        }catch(_){fail('Не удалось прочитать кадр. Выберите фото или введите код.');return;}
      }
      s.timer=setTimeout(frame,160);
    }
    dialog.addEventListener('close',()=>{if(giftCamera===s)stopGiftCamera();});
    dialog.querySelector('.back-btn').onclick=stopGiftCamera;
    dialog.querySelector('.btn').onclick=()=>{
      stopGiftCamera();
      document.getElementById('gf-photo')?.click();
    };
    document.body.append(dialog);
    try{
      dialog.showModal();
      const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{
        facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}
      }});
      if(giftCamera!==s||!canScanGift(m)||document.hidden||!dialog.open){
        stream.getTracks().forEach(t=>t.stop());
        if(giftCamera===s)stopGiftCamera();
        return;
      }
      s.stream=stream;
      stream.getVideoTracks()[0].onended=()=>fail('Камера остановлена. Попробуйте ещё раз.');
      s.startup=setTimeout(()=>fail('Нет изображения с камеры. Попробуйте ещё раз или выберите фото.'),14000);
      video.srcObject=stream;
      status.textContent='Запускаем сканер…';
      await Promise.all([video.play(),loadGiftQr()]);
      if(giftCamera!==s)return;
      status.textContent='Поместите QR-код в рамку. Остаток появится автоматически.';
      frame();
    }catch(err){
      fail(err.name==='NotAllowedError'?'Нет доступа к камере. Разрешите его в настройках или выберите фото из галереи.':
        err.name==='NotReadableError'?'Камера занята. Закройте другие приложения с камерой и повторите.':
        'Не удалось запустить сканер. Выберите фото из галереи или введите код.');
    }
  }
  document.addEventListener('change',async e=>{
    const m=state.modal,input=e.target;
    if(input.id!=='gf-photo'||!input.files?.length||!canScanGift(m)||m.busy)return;
    const file=input.files[0];
    input.value='';
    stopGiftCamera();
    m.busy=true;m.error='';render();
    let url,code;
    try{
      url=URL.createObjectURL(file);
      const img=new Image();img.src=url;
      await Promise.all([img.decode(),loadGiftQr()]);
      if(!canScanGift(m))return;
      code=readGiftQr(img,document.createElement('canvas'),false);
    }catch(_){
      m.error='Не удалось прочитать фото. Попробуйте другой снимок или введите код.';
    }finally{
      if(url)URL.revokeObjectURL(url);
      m.busy=false;
    }
    if(!canScanGift(m))return;
    if(m.error){render();return;}
    giftScanResult(m,code);
  });

  async function giftAction(action,btn) {
    if(action==='camera')return startGiftCamera(state.modal);
    if(action==='offer-scan')return openShopCertCheckout(null,'offer');
    if(action==='staff') return openShopCertCheckout(null,'scan');
    if(action==='mine') return openShopCertCheckout(null,'mine');
    const m=state.modal, value=btn?.dataset.value, key=btn?.dataset.key;
    if(m?.type!=='shop'||m.busy)return;
    m.error='';
    const call=(mode,payload={})=>api('cert',{mode:'gift_'+mode,...payload});
    const reload=async()=>{
      if(m.section==='scan')return;
      m.issuedNow=false;
      if(m.section==='buy'){
        // Never turn an existing complimentary draft into an ordinary checkout on reload.
        m.checkIssued=m.checkIssued||giftOwnerChoice(m);
        m.offer=null;m.complimentary=null;m.ready=false;m.rid='';
      }
      const data=await call(({buy:'options',mine:'mine',ledger:'list'})[m.section],{page:m.page});
      Object.assign(m,data);
      if(m.section==='buy'){
        if(giftOwnerOffer(m)){
          m.checkIssued=false;
          if(!m.amount){m.amount=5000;m.kind='gift';}
        }
        if(!m.amount)m.amount=m.offer?.amount||3000;
      }
    };
    if(action==='choose'){
      if(key==='section'){
        m.payment=null;m.section=value;m.orders=[];m.totals=null;m.history=[];m.page=0;m.confirmFull=false;
        if(value==='scan')action='reset';else action='reload';
      }else{
        if(key==='kind'){m.name='';m.greeting='';}
        m[key]=key==='amount'?Number(value):value;
        m.rid='';render();return;
      }
    }
    if(action==='reset'){
      Object.assign(m,{offerPass:null,code:'',gift:null,visits:null,visit:'',result:null,rid:'',checked:false,rub:'',confirmFull:false});render();return;
    }
    if(['ask-full','cancel-full','redeem-full','visits'].includes(action)){
      if(!m.staff||m.section!=='scan'||!m.gift?.balance||m.gift.expired||m.result||m.visit)return;
      if(action==='ask-full'||action==='cancel-full'){
        m.confirmFull=action==='ask-full';m.rid='';render();return;
      }
      if((action==='redeem-full')!==!!m.confirmFull)return;
    }
    if(action==='telegram'||action==='whatsapp'){
      const order=m.orders?.find(o=>o.oid===value);
      if(m.staff||m.section!=='mine'||!order?.valid||order.kind!=='gift'||!order.url)return;
      // Build the external URL only for the messenger the buyer tapped.
      const link=document.createElement('a');
      link.href=action==='telegram'
        ? 'https://t.me/share/url?url='+encodeURIComponent(order.url)+'&text='+encodeURIComponent(giftShareText)
        : 'https://wa.me/?text='+encodeURIComponent(giftShareText+'\n'+order.url);
      link.target='_blank';
      link.rel='noopener noreferrer';
      link.click();
      return;
    }
    if(['copy','paycopy','share'].includes(action)){
      const url=action==='paycopy'?m.payment?.url:m.orders?.find(o=>o.oid===value)?.url;
      if(action==='share'&&url&&navigator.share){
        try{await navigator.share({title:'Мужская Эстетика',text:giftShareText,url});return;}
        catch(err){if(err.name==='AbortError')return;}
      }
      if(url)try{await navigator.clipboard.writeText(url);showToast('Ссылка скопирована.');}
      catch(_){window.prompt('Скопируйте ссылку',url);}
      return;
    }
    if(action==='charge'&&!window.confirm('Списать '+fmtRub(Number(m.rub))+' за визит № '+m.visit+'? Повторное списание по этому визиту будет заблокировано.'))return;
    if(action==='confirm'&&!window.confirm('Оплата внесена в YCLIENTS и сумма совпадает?'))return;
    m.busy=true;
    render();
    try {
      if(action==='owner-issue'){
        const viewer=state.me;
        if(!giftOwnerChoice(m)||m.section!=='buy'||m.payment||m.checkIssued||lockedAway)return;
        const name=m.name.trim(),greeting=m.greeting.trim();
        if(!name)throw Error('Укажите имя получателя.');
        if(!await requestUnlock('finance',viewer.device_lock)||!financial||state.me!==viewer||
            state.modal!==m||lockedAway||!giftOwnerChoice(m))return;
        m.rid=m.rid||newReqId('gift');
        const {order}=await call('owner_issue',{amount:5000,kind:'gift',channel:'share',name,greeting,
          expected_price:0,request_id:m.rid,confirm:true});
        if(state.modal!==m||viewer!==state.me||lockedAway)return;
        if(order?.price!==0||order.amount!==5000||order.kind!=='gift'||order.delivery!=='share'||
            order.valid!==true||!order.oid||!/^https:\/\/malesthetic\.pro\/app\/gift\.html#[\w-]{43}$/.test(order.url))
          throw Error('Не удалось проверить выпуск. Откройте «Мои» перед повторной попыткой.');
        Object.assign(m,{section:'mine',focusOrder:order.oid,orders:[order],issuedNow:true,
          complimentary:null,amount:null,kind:'self',name:'',greeting:'',receipt:'',rid:''});
      }else if(action==='pay'||action==='resume'){
        const {amount,kind,name,greeting,receipt}=m;
        const expected_price=action==='resume'&&m.section==='mine'?m.orders.find(o=>o.oid===value)?.price:giftPrice(m);
        if(!(expected_price>0)||m.section==='buy'&&m.checkIssued||action==='pay'&&m.section!=='buy')return;
        if(action==='pay'&&kind==='gift'&&!name.trim())throw Error('Укажите имя получателя.');
        if(action==='pay'&&!m.ready)throw Error('Оплата временно недоступна.');
        m.rid=m.rid||newReqId('gift');
        const result=action==='resume'?
          await call('resume',{oid:value,expected_price}):
          await call('create',{amount,kind,channel:'share',name,greeting,receipt,expected_price,request_id:m.rid});
        if(state.modal!==m)return;
        if((result.price??amount)!==expected_price)throw Error('Цена изменилась. Откройте магазин заново.');
        safeStorageSet(STORAGE_KEYS.pendingOrder,JSON.stringify({orderType:'cert',orderId:result.order_id}));
        const target=new URL(result.confirmation_url);
        if(target.protocol!=='https:')throw Error('Проверьте ссылку на оплату.');
        m.payment={oid:result.order_id,url:target.href,price:expected_price};
        if(action==='pay')location.assign(target.href);
      }else if(action==='offer-confirm'&&m.offerPass?.can_confirm){
        m.offerPass=(await call('offer_confirm',{visit:m.offerPass.visit,confirm:true,code:m.code})).offer_pass;
      }else if(action==='lookup'){
        m.code=String(m.code||'').trim().toUpperCase().replace(/\s/g,'');
        if(m.isOffer||m.code.startsWith('MI-')){
          m.isOffer=true;
          m.offerPass=(await call('offer_lookup',{code:m.code})).offer_pass;
          return;
        }
        const result=await call('lookup',{code:m.code});
        Object.assign(m,{gift:result.gift,visits:null,visit:'',rid:'',confirmFull:false});
      }else if(action==='visits'){
        m.visits=(await call('visits')).visits;
      }else if(action==='redeem-full'){
        m.rid=m.rid||newReqId('redeem');
        m.result=await call('redeem_full',{code:m.code,balance:m.gift.balance,request_id:m.rid});
        m.confirmFull=false;
      }else if(action==='charge'){
        m.rid=m.rid||newReqId('redeem');
        m.result=await call('charge',{code:m.code,rub:Number(m.rub),visit:Number(m.visit),balance:m.gift.balance,request_id:m.rid});
      }else{
        if(action==='confirm'){await call('confirm',{id:Number(value)});m.checked=true;}
        if(action==='refresh'){
          const data=await call('status',{oid:value});
          if(state.modal!==m)return;
          if(data.status==='pending'){
            m.error='Банк пока не подтвердил оплату. Если деньги списаны, подождите и проверьте статус ещё раз.';
            return;
          }
          if(data.status==='canceled')showToast('Платёж отменён.');
          try{
            if(JSON.parse(safeStorageGet(STORAGE_KEYS.pendingOrder)||'{}').orderId===value)safeStorageSet(STORAGE_KEYS.pendingOrder,'');
          }catch(_){}
          m.payment=null;m.section='mine';m.focusOrder=value;
        }
        if(action==='page')m.page=Number(value);
        await reload();
      }
    }catch(err){
      if(action==='redeem-full'&&[404,409].includes(err.status)){
        Object.assign(m,{gift:null,confirmFull:false,rid:''});
      }
      if(action==='owner-issue'&&err.status===409)m.checkIssued=true;
      m.error=err.message||'Не удалось обновить данные.';
    }
    finally {
      m.busy=false;
      if(state.modal===m){render();if(m.error)document.querySelector('.gf [role=alert]')?.scrollIntoView({block:'nearest'});}
    }
  }


  async function refreshGiftOnReturn(){
    const m=state.modal;
    if(document.hidden||m?.type!=='shop'||m.busy||!m.payment||lockedAway||!state.me)return;
    const oid=m.payment.oid;
    if(m.checkingPayment)return;
    m.checkingPayment=true;
    try{
      const data=await api('cert',{mode:'gift_status',oid});
      if(state.modal!==m||m.busy||m.payment?.oid!==oid||data.status==='pending')return;
      safeStorageSet(STORAGE_KEYS.pendingOrder,'');
      await openShopCertCheckout(null,'mine',oid);
      showToast(data.is_active?'Сертификат выпущен.':data.status==='canceled'?'Платёж отменён.':'Проверьте статус заказа.');
    }catch(_){/* The same payment can be checked manually after reconnecting. */}
    finally{m.checkingPayment=false;}
  }
  document.addEventListener('visibilitychange',refreshGiftOnReturn);
  window.addEventListener('pageshow',refreshGiftOnReturn);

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
    if(orderType==='cert'&&/^G2-[0-9A-F]{24}$/.test(orderId)){
      const viewer=state.me;
      try {
        const res=await api('cert',{mode:'gift_status',oid:orderId});
        if(viewer!==state.me)return;
        if(res.status!=='pending')safeStorageSet(STORAGE_KEYS.pendingOrder,'');
        await openShopCertCheckout(null,'mine',orderId);
        showToast(res.is_active?'Оплата подтверждена. Сертификат выпущен.':res.status==='canceled'?'Оплата отменена.':'Проверьте статус заказа.');
      }catch(err){showToast(err.message,true);}
      return;
    }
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

  // MAYA · Коммуникации. Owner approval never comes from a model or a chat reply.
  const growthButton=(act,label,value='',primary=false)=>
    '<button type="button" class="btn btn-full '+(primary?'btn-accent':'btn-surface')+'" data-act="growth-'+act+'" data-value="'+esc(String(value))+'">'+esc(label)+'</button>';
  const growthLabel=s=>'<div class="field-label">'+esc(s)+'</div>';
  const growthLine=(key,value)=>'<div class="mg-line"><span>'+esc(key)+'</span><strong>'+esc(String(value))+'</strong></div>';
  const growthCard=(title,html)=>'<article class="gf-row"><strong>'+esc(title)+'</strong>'+html+'</article>';
  const growthControls=[['plan','План'],['guests','Гости'],['ads','Маркетинг'],['results','Итоги']];
  const growthCall=(operation,payload={})=>api('report',{mode:'growth',operation,...payload});
  function growthEntry() {
    const n=Number(state.dailyBrief?.data?.released??state.me?.released??0);
    const signal=state.dailyBrief?.data?.signal;
    return '<button class="mg-entry" type="button" data-act="growth-open"><span>MAYA · Коммуникации'+
      (signal?'<small>'+esc(signal)+'</small>':'')+'</span><b>'+
      (n?'Отмены · '+n+' ':'')+'↗</b></button>';
  }
  const messengerName=key=>key==='whatsapp'?'WhatsApp':'Telegram';
  const deliveryName=s=>({pending:'Ждёт подтверждения',accepted:'Принято ChatPush',delivered:'Доставлено',read:'Прочитано',canceled:'Запрос отменён',refused:'Отклонено',expired:'Срок истёк',sending:'Передаём в ChatPush',unknown:'Доставка не подтверждена'})[s]||'Проверьте статус';
  function showOfferCode(o){
    if(!o||!/^MI-[0-9A-F]{32}$/.test(o.code)||state.me?.role!=='guest')return '';
    const svg=window.ClubQR?.toSVG(o.code,{size:202,margin:4,dark:'#181818',light:'#fff'})||'';
    return '<div class="mg-pass">'+svg+'<code>'+esc(o.code)+'</code></div>'+
      giftNote(o.used?'Визит уже отмечен.':'Покажите администратору. QR действует в день визита и не заменяет запись.');
  }
  function discussInvitation(o){
    if(!o||!/^[0-9A-F]{12}$/.test(o.ref))return '';
    const body=encodeURIComponent('Здравствуйте! Хочу обсудить приглашение #'+o.ref+'. ');
    return '<details class="mg-discuss"><summary>Уточнить у администратора</summary>'+
      giftNote('В чате откроется черновик. Оставьте номер приглашения #'+o.ref+' и отправьте с указанного в профиле номера, чтобы MAYA узнала ваш ответ.')+
      '<div class="gf-choices"><a href="https://wa.me/79624476747?text='+body+'" rel="noopener noreferrer" target="_blank">WhatsApp ↗</a>'+
      '<a href="https://t.me/+79624476747?text='+body+'" rel="noopener noreferrer" target="_blank">Telegram ↗</a></div></details>';
  }
  function visitPass(o){
    if(!o||state.me?.role!=='guest')return '';
    return '<details class="gf-row mg-ticket"><summary>Моё приглашение · QR</summary><div class="gf-stack">'+
      growthLine('Время предложения',fmtDateShort(o.slot).day+' · '+o.slot.slice(11))+
      (o.text?giftNote(o.text):'')+showOfferCode(o)+discussInvitation(o)+
      (o.booked&&!o.used?(o.status?giftNote(messengerName(o.channel)+' · '+deliveryName(o.status))+
        (o.status==='pending'?growthButton('link','Отменить запрос','cancel'):''):
        giftNote('Получить ссылку один раз на ваш номер? Передадим номер и служебное сообщение через ChatPush. После подтверждения салоном откройте ссылку и войдите в приложение. Без рекламы.')+
        '<div class="gf-choices"><button data-act="growth-link" data-value="whatsapp">WhatsApp</button><button data-act="growth-link" data-value="telegram">Telegram</button></div>'):'')+
      '</div></details>';
  }
  async function refreshPass(channel){
    const viewer=state.me,o=viewer?.visit_offer;
    if(viewer?.role!=='guest'||o?.busy)return;
    if(o)o.busy=true;
    try{
      const r=await api('card',{mode:'visit_offer',...(channel?{code:o.code,channel,confirm:true}:{})});
      if(state.me===viewer){viewer.visit_offer=r.visit_offer;render();}
    }catch(e){if(channel&&state.me===viewer)showToast(e.message,true);}
    finally{if(o)o.busy=false;}
  }
  function scanOffer(p){
    return growthCard(p.name+' · ••'+p.last,growthLine('Приглашение',fmtDateShort(p.slot).day+' · '+p.slot.slice(11))+
      '<div class="mg-text">'+esc(p.text)+'</div>'+
      (p.used?giftNote('Уже отмечено. Повторная отметка недоступна.'):
       !p.visit?giftNote('Нет однозначного совпадения с визитом в YCLIENTS. Проверьте гостя, время и мастера.'):
       p.can_confirm?growthLine('Визит YCLIENTS','№ '+p.visit)+giftNote('Сверьте имя и последние цифры телефона гостя. Скидка, оплата и запись в YCLIENTS не изменятся.')+
         giftButton('offer-confirm','Отметить визит по QR','',true):giftNote('Подтвердить можно в день визита.')))+
      giftButton('reset','Сканировать другой код');
  }
  function crmReview(m){
    const c=m.crm;
    return growthCard('Согласия · YCLIENTS',(!c?giftNote('Проверить отметки гостей филиала. Список доступен только руководителю.'):
      growthLine('Карточки филиала',c.total)+growthLine('Обработка данных',c.personal)+growthLine('Отметка о рассылках',c.ads)+
      giftNote('Отметка в карточке сама по себе не подтверждает разрешение писать в мессенджеры. В рассылку эти гости не добавлены.')+
      c.rows.map(r=>growthLine(r.name+' · ••'+(r.last||'—')+' · № '+r.id,
        [r.personal?'Данные ✓':'Нет согласия на данные',r.linked?'Есть профиль':'Без профиля',r.stopped?'СТОП':''].filter(Boolean).join(' · '))).join('')+
      (c.page>1?growthButton('crm','Назад',c.page-1):'')+(c.more?growthButton('crm','Ещё',c.page+1):''))+
      growthButton('crm',c?'Проверить заново':'Проверить базу',1));
  }
  function requestsPanel(b){
    const intent={booking:'Нужна запись',other:'Другое время',decline:'Возможная отмена',review:'Проверить ответ'};
    return growthLabel('Ответы и запросы · '+(b.replies.length+b.requests.filter(q=>q.status==='pending').length))+
      b.replies.map(a=>growthCard(intent[a.intent]+' · № '+a.crm,growthLine(messengerName(a.channel),fmtDateShort(a.slot).day+' · '+a.slot.slice(11))+
        '<div class="mg-text">'+esc(a.text)+'</div>'+giftNote('Проверьте запрос гостя в графике. Изменений в YCLIENTS нет.')+
        growthButton('reviewed','Разобрано',a.id))).join('')+
      b.requests.map(q=>growthCard(messengerName(q.channel)+' · № '+q.crm,growthLine(fmtDateShort(q.slot).day+' · '+q.slot.slice(11),deliveryName(q.status))+
        (q.status==='pending'?growthButton('prepare','Проверить запрос',q.id):
        ['accepted','delivered'].includes(q.status)?growthButton('delivery_status','Проверить доставку',q.id):''))).join('')+
      giftNote('Ссылки на QR выдаются по просьбе гостя после записи. Отказов от сообщений · '+b.stops+'.');
  }
  function dailyNote(b){
    const t=b.morning;
    return (t?growthCard('Сводка · '+fmtDateShort(t.day).day,
      growthLine('Вчера отправлено',t.sent)+growthLine('Пришли по приглашению',t.guests)+
      growthLine('Из них вернулись после перерыва',t.returns)+growthLine('Услуги по оплаченным визитам',fmtRub(t.amount))):'')+
      (b.replies.length||b.requests.some(x=>x.status==='pending')?growthButton('tab','Разобрать ответы гостей','guests'):'');
  }
  function approvalInChat(m){
    const g=m.action?.choice;
    if(!g||!financial||state.chat.aiMode!=='staff'||!mayUseWorkChat())return '';
    return '<div class="gf-stack mg-approval">'+growthContact(g)+giftNote('Одно приглашение с QR в приложении. Без SMS и мессенджеров.')+
      (m.action.done?giftNote(m.action.done):growthButton('approve-chat',m.action.busy?'Проверяем…':'Согласовать и отправить',g.token,true))+'</div>';
  }
  async function confirmFromChat(key){
    const viewer=state.me;
    const a=state.chat.aiMessages.find(m=>m.action?.type==='growth'&&m.action.choice?.token===key)?.action;
    if(!a||!financial||a.busy||a.done||state.chat.aiMode!=='staff')return;
    a.busy=true;render();
    try{
      const result=await growthCall('send',{channel:'app',token:key,confirm:true});
      a.done=result.duplicate?'Уже отправлено.':'Приглашение с QR размещено в приложении.';
    }catch(e){a.done=e.message||'Проверьте статус в разделе «Коммуникации».';}
    finally{a.busy=false;if(viewer===state.me)render();}
  }
  function inviteBanner() {
    const g=state.me?.invitation;
    if(!g?.text||state.me?.role!=='guest'||!state.me.consents?.ads||g.slot<=todayMoscowISO()+'T00:00'||
      Date.parse(g.slot+':00+03:00')<=Date.now()) return '';
    return '<section class="gf gf-row mg-invite">'+growthLabel('Приглашение · MAYA')+
      '<strong>'+esc(g.text)+'</strong>'+showOfferCode(state.me.visit_offer)+'<div class="gf-choices"><button type="button" data-act="growth-decline">Не сейчас</button>'+
      '<button type="button" data-act="growth-accept" aria-pressed="true">К записи →</button></div>'+growthButton('other','Выбрать другое время')+discussInvitation(state.me.visit_offer)+'</section>';
  }
  async function inviteReply(accept){
    const who=state.me, offer=who?.invitation;
    if(who?.role!=='guest'||!offer||offer.busy)return;
    offer.busy=true;
    try{
      await api('card',{mode:'invitation',reply:accept==='other'?'other':accept?'open':'decline',token:offer.token});
      if(state.me!==who||who.invitation!==offer)return;
      who.invitation=null;
      if(!accept)who.visit_offer=null;
      if(accept){
        state.booking.invitation=accept==='other'?null:offer;
        state.activeTab='book';
        state.booking.wizardOpen=true;
        state.booking.step=1;
        if(!state.booking.masters.length)await loadBookingMasters();
        if(state.me===who){
          await selectMasterForBooking(offer.staff);
          if(accept!=='other'&&state.me===who&&Number(state.booking.selectedMaster?.id)===offer.staff)
            state.booking.selectedDate=offer.slot.slice(0,10);
        }
      }
      render();
    }catch(e){if(who===state.me)showToast(e.message,true);}
    finally{offer.busy=false;}
  }
  function strategyPanel(m) {
    const s=m.data.strategy;
    if(!s)return giftNote('Обновите план, чтобы посмотреть стратегию.');
    const date=v=>v.split('-').reverse().join('.');
    const span=r=>date(r.start)+' – '+date(r.end);
    const row=(k,v)=>growthLine(k,v);
    const details=(name,html)=>'<details class="gf-row ms-more"><summary>'+esc(name)+'</summary><div class="gf-stack">'+html+'</div></details>';
    const r=s.services_recent,old=s.services_prior;
    const change=r.complete&&old.complete?r.amount-old.amount:null;
    const signed=v=>(v>0?'+':'')+fmtRub(v);
    const split=s.pattern;
    const trend=(label,before,now)=>row(label,before+' → '+now+' ('+(now>before?'+':'')+(now-before)+')');
    const pattern=split?details('Визиты по дням и часам',
      giftNote(span(old)+' → '+span(r)+'. В каждом периоде по четыре одинаковых дня недели.')+
      ['Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье'].map((v,i)=>
        trend(v,split.previous.weekdays[i],split.current.weekdays[i])).join('')+
      growthLabel('Время начала · Москва')+
      [['morning','До 13:00'],['daytime','13:00–16:59'],['evening','С 17:00']].map(([k,v])=>
        trend(v,split.previous[k],split.current[k])).join('')+
      giftNote('Это те же визиты в двух разрезах. Перед выводами о спросе сверьте часы смен и отмены.')):'';
    const job=s.analysis, primary=job.models['deepseek-v4-pro'],other=job.models['gpt-5.5'],flash=job.models['deepseek-flash'];
    const waiting=Object.values(job.models).some(item=>item.state==='running');
    const answer=(title,item)=>item?.state==='done'?growthCard(title,'<div class="ms-copy">'+esc(item.answer)+'</div>'):
      item?.state==='failed'?giftNote(title+' не вернул полный ответ. Проверьте подключение и повторите позже.'):'';
    const compare=(job.enabled['deepseek-flash']&&flash?.state!=='done'?
      growthButton('ai','Сравнить с DeepSeek Flash','compare_flash'):'')+
      (job.enabled['gpt-5.5']&&other?.state!=='done'?growthButton('ai','Сравнить с GPT-5.5','compare'):'');
    const research=answer('DeepSeek V4 Pro',primary)+answer('DeepSeek Flash',flash)+answer('GPT-5.5',other)+
      (waiting?'<div class="mg-text" role="status">Идёт разбор. Можно закрыть окно и вернуться к плану.</div>':
        primary?.state==='done'?compare:job.enabled['deepseek-v4-pro']?
          growthButton('ai','Глубокий разбор · DeepSeek Pro','strategy',true):giftNote('DeepSeek не подключён.'));
    const source=s.market;
    const money=n=>n==null?'—':fmtRub(n);
    const market=details('Рынок Ставрополя'+(source?' · '+source.count:''),(!source?
      giftNote('Нет доступных данных 2ГИС. Проверьте поиск позже.'):
      giftNote('Поиск барбершопов в 2ГИС · '+source.observed+' МСК. '+(source.stale?'Снимок устарел и исключён из разбора. ':
        source.partial?'Выборка неполная. ':'')+'Сравниваем стартовые цены мужской стрижки.')+
      row('Медиана по выборке',money(source.median))+row('Мужская Эстетика',money(source.own))+
      growthLabel('По числу отзывов')+source.leaders.map(x=>'<a class="ms-source" rel="noreferrer noopener" target="_blank" href="https://2gis.ru/stavropol/firm/'+
        encodeURIComponent(x.branch)+'"><span>'+esc(x.name)+' ↗</span><small>'+esc((x.price?'от '+fmtRub(x.price)+' · ':'')+x.reviews+' отз.')+'</small></a>').join(''))+
      (job.market_busy?giftNote('Обновляю выборку 2ГИС…'):growthButton('ai','Обновить поиск 2ГИС','market')));
    const years=details('История и сезонность',giftNote('Периоды по 12 месяцев до сегодняшнего дня. В последней строке каждого периода — визиты за те же 28 дней. Звёздочка означает неполный год.')+
      (s.years.map(x=>'<div class="ms-period"><strong>'+esc(span(x)+(x.partial?' *':''))+'</strong>'+
        row('Визиты и услуги',x.visits+' · '+fmtRub(x.services))+
        row('Оплаченные услуги',x.complete?fmtRub(x.amount):'неполные данные')+
        row('За те же 28 дней',x.season??'—')+'</div>').join('')||giftNote('Истории пока нет.')));
    const log=s.decisions.map(t=>growthCard(date(t.started)+' · '+(t.outcome?'Итог':'Проверка'),
        giftNote(t.title)+row('До начала',money(t.baseline.amount))+
        (t.outcome?.result==='unknown'?giftNote('Недостаточно данных об оплате для оценки.'):t.outcome?row('За 7 дней',money(t.outcome.after.amount))+row('Разница',signed(t.outcome.delta))+
        giftNote('Изменение суммы само по себе не доказывает эффект действия.'):
        giftNote(t.due<=s.asof?'Ожидаем данные об оплате за неделю.':'Проверю результат '+date(t.due)+'.')))).join('');
    const advice={pause:'Приостановить расходы',revise:'Пересмотреть условия',repeat:'Проверить ещё раз',wait:'Мало данных'};
    const evidence=details('Что принесли решения',growthLabel('Каналы · последние 90 дней')+
      (s.ads.map(a=>row(s.channels[a.channel],signed(a.net))+giftNote(advice[a.verdict]+' · '+a.visits+' новых гостей.')).join('')||
      giftNote('Пока нет итогов. Внесите расходы и оплаченные визиты в разделе «Реклама».'))+
      growthLabel('Приглашения · от 7 до 90 дней')+
      (s.invites.map(a=>row(s.segments[a.segment],a.paid+' из '+a.n+' · '+fmtRub(a.amount))).join('')||
      giftNote('Пока нет приглашений, по которым прошла неделя.'))+
      giftNote('Результаты каналов вводятся вручную. Суммы по приглашениям учитывают полностью оплаченные визиты. Эти показатели могут пересекаться.'));
    return growthLabel('Стратегия · '+date(s.asof))+
      '<div class="gf-preview">Оплаченные услуги · 28 дней<div class="gf-amount">'+esc(r.complete?fmtRub(r.amount):'—')+'</div>'+
      esc(change===null?'Нет полного сравнения':signed(change)+' к предыдущим 28 дням')+'</div>'+
      giftNote(span(r)+' · '+r.paid+' полностью оплаченных визитов из '+r.visits+'. '+
        (r.complete?'Сумма услуг по YCLIENTS до вычета расходов.':'Статус оплаты известен для '+r.known+' визитов.'))+
      research+(s.previous_analysis?details('Прошлый разбор · '+s.previous_analysis.day,
        Object.entries(s.previous_analysis.models).map(([k,v])=>growthLabel(k)+'<div class="ms-copy">'+esc(v)+'</div>').join('')):'')+
      growthCard('Шаг на неделю', '<div class="ms-copy">'+esc(s.action)+'</div>'+giftNote(s.why)+
        (s.prior_action?giftNote('Предыдущий шаг. '+s.prior_action):'')+
        (s.tracking?'':s.can_track?growthButton('ai','Взять в работу на неделю','track'):giftNote('Для проверки нужна полная неделя со статусами оплаты.')))+
      (log?growthLabel('Последние проверки')+log:'')+pattern+years+market+evidence+growthButton('tab','Вернуться к плану','plan');
  }
  function watchStrategy(m,viewer) {
    const s=m.data?.strategy;
    if(!s || m.timer || m.page!=='strategy' || m.pending || m.busy) return;
    if(!s.analysis.market_busy&&!Object.values(s.analysis.models).some(x=>x.state==='running'))return;
    const active=()=>m===state.modal&&viewer===state.me&&m.page==='strategy'&&m.data?.strategy===s&&!m.busy&&!m.pending;
    const timer=m.timer=setTimeout(async()=>{
      try{
        if(!active())return;
        const result=await growthCall('research_status',{snapshot:s.key});
        if(!active())return;
        const finished=s.analysis.market_busy&&!result.analysis.market_busy;
        s.analysis=result.analysis;
        if(finished){
          const updated=await growthCall('strategy_view');
          if(!active())return;
          m.data.strategy=updated.strategy;
          m.notice=result.analysis.market_error?'Не удалось получить свежие данные 2ГИС. Проверьте дату выборки.':'Поиск завершён. Проверьте дату выборки.';
        }
        m.timer=null;
        const top=document.querySelector('.mg')?.scrollTop||0;
        render();document.querySelector('.mg')?.scrollTo(0,top);
      }catch(e){
        if(active()){m.error='Статус недоступен. Обновите план.';render();}
      }finally{if(m.timer===timer)m.timer=null;}
    },4500);
  }
  function growthSummary(m) {
    const d=m.data,cur=d.current,prev=d.previous,minutes=d.windows.reduce((s,x)=>s+x.minutes,0);
    const duration=n=>Math.floor(n/60)+' ч '+(n%60?n%60+' мин':'');
    const metric=(k,name,value=String)=>growthLine(name,(prev[k]==null?'—':value(prev[k]))+' → '+(cur[k]==null?'—':value(cur[k])));
    return '<div class="gf-preview">Свободно сегодня и завтра<div class="gf-amount">'+duration(minutes)+'</div>'+
      (d.slots?'До '+d.slots+' типовых визитов · '+esc(fmtRub(d.estimate)):'Недостаточно данных для оценки')+'</div>'+
      giftNote('Оценка при заполнении окон по обычной длительности и чеку мастера за 90 дней. Без гарантии выручки.'+
        (d.unknown?' Часть графика недоступна.':'')+' База на '+d.asof+' МСК.')+
      growthButton('tab','К приглашениям · '+d.choices.length,'guests',true)+
      (d.strategy?growthButton('tab','Стратегия и рынок','strategy'):'')+
      dailyNote(d.inbox)+growthCard('Спрос за 28 дней',giftNote('Предыдущие 28 дней → последние 28 полных дней')+
        metric('new','Новые гости')+metric('repeat','Вернулись')+metric('visits','Визиты')+
        metric('avg','Средний чек',fmtRub)+metric('gross','Услуги',fmtRub)+
        (prev.unlinked||cur.unlinked?metric('unlinked','Визиты без карточки')+giftNote('Их стоимость включена в сумму услуг. Новых и вернувшихся гостей считаем по карточкам.'):'')+giftNote(d.diagnosis))+
      (d.changes.length?'<details class="gf-row"><summary>Визиты по мастерам · 28 дней</summary>'+
        giftNote('Предыдущий период → текущий. Число отработанных смен может отличаться.')+
        d.changes.map(r=>growthLine(r.master,r.previous+' → '+r.current)).join('')+'</details>':'')+
      growthLabel('Что сделать сегодня')+d.actions.map((step,i)=>'<div class="mg-step"><b>0'+(i+1)+'</b><span>'+esc(step)+'</span></div>').join('')+

      growthLabel('Окна в графике · МСК')+
      (d.windows.map(w=>growthCard(w.master+' · '+fmtDateShort(w.day).day,
        growthLine(w.start+'–'+w.end,w.minutes+' мин')+
        ((w.released.length||w.queue.length||w.reserved)?giftNote([w.released.length?'После отмены или переноса':'',
          w.queue.length?'Есть лист ожидания':'',w.reserved?'Приглашение отправлено':''].filter(Boolean).join(' · ')):'')
      )).join('')||giftNote('Свободных интервалов не найдено.'));
  }
  function growthContact(g) {
    return growthCard(g.name+' · '+g.label,growthLine(g.master,fmtDateShort(g.slot).day+' · '+g.slot.slice(11))+
      giftNote((g.freed?'Освободилось окно. ':'')+'Последний визит '+g.days+' дн. назад.'+
      (g.cycle?' Обычный интервал '+g.cycle+' дн.':'')+' '+g.reason)+
      '<div class="mg-text">'+esc(g.text)+'</div>');
  }
  function growthChatPush(m) {
    const c=m.chatpush;
    const errors={
      missing:'Подключите ChatPush в окне «Подключение к MAYA» на Mac.',
      rejected:'ChatPush отклонил ключ. Проверьте доступ в личном кабинете ChatPush.',
      forbidden:'ChatPush запретил доступ к статусам. Уточните права ключа.',
      limited:'ChatPush ограничил частоту запросов. Повторите через минуту.',
      storage:'Не удалось прочитать ключ на сервере MAYA.',
      unexpected:'ChatPush не вернул статусы в ожидаемом формате.',
      unavailable:'Нет связи с ChatPush. Попробуйте позже.'
    };
    const label=v=>v==='connected'?'Подключён':v==='disconnected'?'Нет авторизации':'Нет данных';
    const checked=c?.state==='checked';
    const stamp=checked&&Number.isInteger(c.checked_at)?new Date(c.checked_at*1000).toLocaleString('ru-RU',{
      timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}):'';
    return growthCard('ChatPush', '<div class="gf-stack" aria-live="polite">'+
      (checked?growthLine('WhatsApp',label(c.whatsapp))+growthLine('Telegram',label(c.telegram))+
        (stamp?giftNote('Проверено '+stamp+' МСК'):''):
        giftNote(c?errors[c.state]||errors.unavailable:'Проверьте подключение WhatsApp и Telegram.'))+
      '</div>'+giftNote('В мессенджеры можно отправить только запрошенную ссылку на QR. Рекламные рассылки и SMS выключены.')+
      growthButton('channels',c?'Проверить снова':'Проверить подключение'));
  }
  function growthGuests(m) {
    const d=m.data;
    const r=d.reach, change=n=>n==null?'Нет данных':(n>0?'+':'')+n;
    const reach=r?growthCard('Кому доступны предложения',
      growthLine('Гостей в приложении',r.available)+
      growthLine('Прирост с '+fmtDateShort(r.start).day,change(r.delta))+
      growthLine('За 7 дней',change(r.week))+growthLine('За 30 дней',change(r.month))+
      giftNote('Считаем уникальных гостей с согласием и привязанным номером. Учитываем отказы и частоту приглашений. Разрешение на push проверяем отдельно.')):'';
    return reach+growthChatPush(m)+crmReview(m)+requestsPanel(d.inbox)+growthCard('Без новой записи',growthLine('Пора по личному циклу',d.counts.due||0)+
      growthLine('Риск · от '+Math.floor(d.limit/2)+' дней',d.counts.risk||0)+growthLine('Давно не были · от '+d.limit+' дней',d.counts.lost||0))+
      growthCard('Аудитория приложения',
        growthLine('Аккаунты с согласием',d.counts.opted||0)+growthLine('Совпали с YCLIENTS',d.counts.linked||0)+
        growthLine('Пора вернуться',d.counts.due_linked||0)+growthLine('После проверок',d.counts.eligible||0)+
        giftNote('Учитываем только однозначные совпадения. Проверяем роль, настройки и частоту. Далее ищем окно у мастера.'))+
      growthLabel('Приглашения на согласование · '+d.choices.length)+
      giftNote('Только гости с согласием в приложении. В приоритете лист ожидания и отмены. Не чаще раза в 7 дней с учётом личных настроек.')+
      (d.choices.map((g,i)=>growthContact(g)+growthButton('review','Проверить приглашение',i,true)).join('')||
        giftNote('Для этих окон пока нет подходящих гостей с подтверждённым контактом и согласием.'))+
      growthButton('ai','Идеи текстов · DeepSeek Flash','draft');
  }
  const growthFields=[['visits','Новые гости с оплаченным визитом'],['sales','Выручка по этим гостям, ₽'],['costs','Затраты без рекламы за все визиты, ₽'],['target','Желаемый остаток с гостя, ₽'],['spend','Фактические расходы на рекламу, ₽']];
  const campaignGoals=[['new','Новые гости'],['return','Возврат'],['slots','Окна']];
  function publicCampaign(m,idea){
    const id=idea.channel,goal=m.goal||'new';
    const hello='Барбершоп «Мужская Эстетика»';
    const address='Ставрополь, Лермонтова, 343 · ежедневно с 10:00 до 21:00';
    const pickup=m.data.windows.find(w=>w.capacity>0&&!w.reserved);
    const headline=goal==='return'?'Пора освежить стрижку?':goal==='slots'?'Ближайшая запись':'Мужские стрижки в Ставрополе';
    const intro=goal==='slots'?'Планируете стрижку? Проверьте в расписании, кто из мастеров свободен.':
      goal==='return'?'Оставим привычную форму или подберём новую. Можно записаться к своему мастеру.':
      'Мужские стрижки и оформление бороды. Подберём форму с учётом того, как вы укладываете волосы дома.';
    const local=id==='local'||id==='maps',paid=id==='direct'||id==='vk';
    const copy=local?hello+'\nМужские стрижки и оформление бороды.\n'+address+'\nРасписание и запись':
      id==='direct'?headline+'\n'+intentLine() :
      [id==='partner'?'После тренировки — к барберу':goal==='new'?hello:headline,intro,goal==='new'||id==='partner'?address:hello+' · '+address,'Выбрать мастера и время'].join('\n');
    function intentLine(){
      if(goal==='return')return 'Вернитесь к своему мастеру. Стрижка и борода на Лермонтова, 343. Запись онлайн.';
      if(goal==='slots')return 'Свободное время в «Мужской Эстетике» на Лермонтова, 343. Запишитесь онлайн.';
      return '«Мужская Эстетика» на Лермонтова, 343. Выбор мастера и запись онлайн.';
    }
    const plan=goal==='slots'?(pickup?'Ближайшее окно по графику · '+fmtDateShort(pickup.day).day+', '+pickup.start+'–'+pickup.end+'. Проверьте время перед размещением.':
      'Подходящего окна в текущем графике нет. Сейчас лучше обновить карточку салона.'):
      goal==='return'?'Публичное предложение для тех, кто уже знаком с салоном. Список гостей и номера не используются.':
      'Новые гости за 28 полных дней · '+m.data.previous.new+' → '+m.data.current.new+'.';
    return {plan,copy,paid,local};
  }
  function channelBreakdown(m,idea){
    const r=m.channelReport,row=r?.channels?.[idea.channel];
    return growthCard('Записи по ссылке', (row?
      giftNote(r.start+' — '+r.until+' МСК · по дате визита')+
      growthLine('Активные записи',row.booked)+growthLine('Состоялись',row.attended)+
      growthLine('Полностью оплачены',row.paid)+growthLine('Услуги по ним',fmtRub(row.services))+
      giftNote('По салону без распознанной метки — '+r.unmarked+' из '+r.total+'. Считаем только записи с нашей ссылкой в YCLIENTS. Переходы и уникальные гости здесь не учитываются.'):
      giftNote('Проверить записи за 28 дней, включая сегодня. YCLIENTS сохраняет источник не у каждой записи.'))+
      growthButton('report',row?'Обновить сверку':'Сверить с YCLIENTS'));
  }

  const planFields=[['price','Чек за визит, ₽'],['variable','Затраты на визит, ₽'],['reserve','Оставить с визита, ₽'],['count','Сколько новых гостей привлечь']];
  function marketingLimit(plan){
    const [sale,cost,keep,n]=planFields.map(([key])=>/^\d{1,7}$/.test(plan[key])?Number(plan[key]):NaN);
    if(![sale,cost,keep,n].every(Number.isInteger)||!sale||!n||n>10000)return giftNote('Введите целые значения. Цель — от 1 до 10 000 гостей.');
    const cap=Math.max(0,sale-cost-keep);
    return growthLine('Лимит на гостя',fmtRub(cap))+growthLine('Лимит на кампанию',fmtRub(cap*n))+
      (cap?giftNote('Расчёт по первому визиту при достижении цели. Расходов нет до запуска в рекламном кабинете.'):
      giftNote('Затраты и желаемый остаток исчерпывают чек. Бюджета на рекламу нет.'));
  }
  document.addEventListener('input',e=>{
    if(!['pf-id','pf-source'].includes(e.target.id))return;
    const form=e.target.closest('.pf-fold');
    if(!form)return;
    const btn=form.querySelector('[data-act=perf-app-link]');
    delete btn.dataset.ref;
    btn.textContent='Создать ссылку на приложение';
    form.querySelectorAll('.pf-status').forEach(n=>{n.textContent='';});
  });
  const adProviders={
    vk:{name:'VK Реклама',paid:true},
    direct:{name:'Яндекс Директ',paid:true},
    '2gis':{name:'2ГИС'},
    yandex_maps:{name:'Яндекс Карты'},
    sarafan:{name:'Сарафан'},
    instagram:{name:'Instagram'},
  };
  const perfTitle='Реклама и окупаемость';
  const perfMoney=n=>Number.isFinite(n)?(n/100).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽':'—';
  const perfRatio=n=>Number.isFinite(n)?n.toLocaleString('ru-RU',{maximumFractionDigits:1})+'%':'—';
  const perfDay=s=>s.slice(8,10)+'.'+s.slice(5,7);
  const perfDates=p=>perfDay(p.start)+(p.start===p.end?'':' — '+perfDay(p.end));
  const perfOpen='<button type="button" class="btn btn-full btn-surface" data-act="perf-open">'+perfTitle+'</button>';
  const perfStates={missing:'Нет подключения',pending:'Отчёт готовится',currency:'Проверьте валюту',
    storage:'Нет доступа к подключению',rejected:'Нужен новый доступ',forbidden:'Нет доступа',limited:'Лимит запросов'};
  const perfSignals={check_link:'Есть расходы, записей по метке нет. Проверьте ссылку.',
    no_new:'Новых гостей с оплатой пока нет.',sample:'Мало данных для сравнения.',no_cost:'Нет расходов за период.',
    measure:'Есть данные для сравнения.',high_cost:'Расходы выше суммы первых визитов.',expensive:'Дорогое привлечение по сравнению с другими объявлениями.'};

  // A reminder reveals no figures. Only opening the protected card requests the report.
  function perfRead(){
    if(currentMoscowMinutes()>=600)safeStorageSet('maya.ad.summary.day',todayMoscowISO());
  }
  function perfDaily(){
    if(state.chat.aiMode!=='staff'||ceoCard||state.chat.sending||lockedAway)return '';
    const today=todayMoscowISO();
    if(currentMoscowMinutes()<600||safeStorageGet('maya.ad.summary.day')===today)return '';
    return '<button type="button" class="pf-daily" data-act="ceo-daily">'+navIconSVG('chart')+
      '<span>Реклама за вчера · '+perfDay(addDaysISO(today,-1))+'</span><span aria-hidden="true">→</span></button>';
  }
  function perfMessage(p){
    const s=p.summary, msgs=[];
    if(s.spend==null)msgs.push('Нет полной статистики расходов. Проверьте данные по каждой площадке.');
    if(!p.overall.tagged)msgs.push('Нет записей с рекламной меткой. '+(s.spend>0?'Проверьте ссылки в объявлениях.':'В подробном отчёте можно скопировать ссылку с меткой для каждого объявления.'));
    else if(s.spend>0&&s.roas==null&&s.paid)msgs.push('Для одной из площадок есть расходы, но нет подтверждённых оплат. Общая окупаемость пока неизвестна.');
    else if(s.unknown)msgs.push('Есть визиты без подтверждения полной оплаты.');
    else if(s.spend===0)msgs.push('За период нет расходов. Окупаемость рассчитать нельзя.');
    else if(!s.new)msgs.push('Первые оплаченные визиты новых гостей пока не подтверждены.');
    return msgs.join(' ');
  }
  function perfChart(p){
    const series=p.adSeries||[];
    if(series.length<2)return '';
    const peak=Math.max(0,...series.flatMap(t=>[t.sales,t.spend].filter(Number.isFinite)));
    if(!peak)return '';
    const bar=x=>Number.isFinite(x)?'<i style="height:'+Math.round(100*x/peak)+'%"></i>':'<i hidden></i>';
    return '<div class="pf-chart" role="img" aria-label="Оплаты по меткам и расходы по дням. Максимум за день '+perfMoney(peak)+'">'+
      series.map(t=>'<span>'+bar(t.sales)+bar(t.spend)+'</span>').join('')+'</div>'+
      '<div class="pf-scale"><span>'+perfDay(p.start)+'</span><span class="pf-legend">Оплаты</span><span class="pf-legend cost">Расходы</span><span>'+perfDay(p.end)+'</span></div>';
  }
  function perfHero(p){
    const s=p.summary;
    return '<section class="pf-hero"><div>Оплаты по рекламе · '+perfDates(p)+'</div><strong>'+perfMoney(s.sales)+'</strong>'+
      perfChart(p)+'<div class="pf-stats"><div>Расходы<b>'+perfMoney(s.spend)+'</b></div>'+
      '<div>Окупаемость · ROAS<b>'+perfRatio(s.roas)+'</b></div></div></section>';
  }
  function perfWidget(c,p){
    const s=p.summary;
    const note=text=>text?'<div class="ceo-note">'+esc(text)+'</div>':'';
    const matched=p.overall.tagged;
    const breakdown=matched?
      ceoRow('Оплаты за вычетом рекламы',perfMoney(s.balance))+
      ceoRow('Записи по меткам',s.bookings)+ceoRow('Оплаченные визиты',s.paid)+
      ceoRow('Новые гости с оплатой',s.new)+ceoRow('Цена нового гостя',perfMoney(s.cac))+
      ceoRow('Повторные визиты',s.returns):
      p.channels.map(ch=>ceoRow((adProviders[ch.source]?.name||ch.source),ch.state==='ok'?perfMoney(ch.spend):(ch.state==='manual'?(ch.bookings+' зап.'):(perfStates[ch.state]||'Нет данных')))).join('')+
      ceoRow('Переходы',s.clicks??'—')+(s.returns?ceoRow('Повторные визиты',s.returns):'');
    return note('VK и Директ · только просмотр')+
      (c.data.state==='stale'?note('Обновить данные не удалось. Показан предыдущий расчёт.'):'')+
      perfHero(p)+breakdown+note(perfMessage(p))+
      note('Сверено '+c.data.report.asof+' МСК.'+(matched?' Зарплаты и другие расходы салона не вычтены.':''));
  }
  function perfChannel(c){
    const rows=b=>growthLine('Переходы',b.clicks??'—')+growthLine('Записи по меткам',b.bookings)+
      growthLine('Состоявшиеся визиты',b.attended??'—')+growthLine('Визиты с оплатой',b.paid)+
      growthLine('Новые гости с оплатой',b.new)+growthLine('Цена нового гостя',perfMoney(b.cac))+
      growthLine('Оплаты по меткам',perfMoney(b.bookings?b.sales:null))+growthLine('Расходы',perfMoney(b.spend))+
      growthLine('Оплаты за вычетом рекламы',perfMoney(b.bookings?b.balance:null))+growthLine('ROAS',perfRatio(b.roas))+
      growthLine('Вернувшиеся гости',b.repeaters)+growthLine('Повторные визиты',b.returns)+growthLine('Оплаты на повторах',perfMoney(b.returnSales));
    const details=c.ads.map(a=>'<details class="pf-fold"><summary>№ '+esc(a.id)+' · '+perfMoney(a.spend)+'</summary><div class="gf-stack">'+
      (a.signal?giftNote(perfSignals[a.signal]):'')+rows(a)+'<button type="button" class="btn btn-surface" data-act="perf-link" data-source="'+c.source+
      '" data-value="'+esc(a.id)+'">Копировать ссылку на запись</button><div class="pf-status" role="status"></div></div></details>').join('');
    const isManual=c.state==='manual';
    const status=isManual?(c.bookings+' зап. · '+perfMoney(c.bookings?c.sales:0)):
      (c.state!=='ok'?(perfStates[c.state]||'Статистика недоступна'):
      'Расходы '+perfMoney(c.spend)+' · ROAS '+perfRatio(c.roas));
    const providerTitle=adProviders[c.source]?.name||c.source;
    return '<details class="gf-row pf-fold"><summary><strong>'+esc(providerTitle)+'</strong><span>'+esc(status)+'</span></summary>'+
       '<div class="gf-stack">'+(isManual?giftNote('Источник отмечен сотрудником при записи гостя. Рекламный бюджет кабинета не подключается.'):(c.state!=='ok'?giftNote('Расходы и переходы неизвестны. Записи сверены отдельно по YCLIENTS.'):''))+
       (adProviders[c.source]?.paid?'<div class="gf-stack pf-list">'+perfListBtn(c.source,0,'Кампании и статусы')+'</div>':'')+
       rows(c)+perfOrigins(c)+(details?growthLabel('Объявления · расходы')+details:'')+'</div></details>';
  }
  const perfListBtn=(id,page,title)=>'<button type="button" class="btn btn-full btn-surface" data-act="perf-cabinet" data-source="'+id+'" data-page="'+page+'">'+title+'</button>';
  async function perfCabinet(btn,valid){
    const provider=btn.dataset.source,page=Number(btn.dataset.page);
    const el=btn.closest('.pf-list');
    if(!el||!(provider==='direct'||provider==='vk')||!Number.isInteger(page)||page<0)return;
    el.innerHTML=giftNote('Проверяю статусы…');
    try{
      const {cabinet:r}=await growthCall('cabinet_list',{provider,page});
      if(!valid()||!el.isConnected)return;
      if(r.state!=='checked')throw Error(perfStates[r.state]||'');
      el.innerHTML=giftNote('Текущие статусы в кабинете могут отличаться от показов за выбранный период.')+
        (r.items.map(row=>'<div class="pf-item"><strong>'+esc(row.name)+'</strong>'+growthLine('№ '+row.id,row.status)+
          (row.day?growthLine('Дневной лимит',row.day):'')+(row.total?growthLine('Общий лимит',row.total):'')+'</div>').join('')||
          giftNote('Кампаний на этой странице нет.'))+
        (page?perfListBtn(provider,page-1,'Назад'):'')+(r.more?perfListBtn(provider,page+1,'Дальше'):'');
    }catch(_){
      if(valid()&&el.isConnected)el.innerHTML=giftNote('Не удалось получить список кампаний.')+perfListBtn(provider,page,'Повторить');
    }
  }
  function perfOrigins(b){
    if(!b.byOrigin)return '';
    const labels={site:'Сайт',app:'Приложение',link:'Ссылка в YCLIENTS',manual:'Отметка при записи',message:'Рекламный диалог VK'};
    const rows=Object.entries(labels).map(([key,label])=>{
      const o=b.byOrigin[key];
      return o&&(o.bookings||o.paid)?growthLine(label,o.bookings+' зап. · '+o.paid+' опл. · '+perfMoney(o.sales)):'';
    }).join('');
    return rows?growthLabel('Откуда пришли записи')+rows:'';
  }
  function perfHistory(h){
    if(!h?.summary)return '';
    const amounts=b=>growthLine('Новые гости',b.new)+growthLine('Первые визиты',perfMoney(b.firstSales))+
      growthLine('Вернулись',b.repeaters)+growthLine('Повторные визиты',b.returns)+
      growthLine('Оплаты на повторах',perfMoney(b.returnSales))+growthLine('Всего оплат',perfMoney(b.sales))+
      (b.unknown?growthLine('Без полной оплаты',b.unknown):'');
    const detail=h.channels.map(c=>'<details class="pf-fold"><summary>'+esc(adProviders[c.source]?.name||c.source)+' · '+perfMoney(c.sales)+'</summary><div class="gf-stack">'+
      amounts(c)+c.ads.map(a=>'<details class="pf-fold"><summary>№ '+esc(a.id)+' · '+perfMoney(a.sales)+'</summary><div class="gf-stack">'+amounts(a)+'</div></details>').join('')+'</div></details>').join('');
    const date=s=>s.split('-').reverse().join('.');
    return '<details class="gf-row pf-fold"><summary>Выручка за всю историю<span>'+
      (h.partial?'Идёт сверка архива':h.summary.new?perfMoney(h.summary.sales):'Пока нет первых визитов с меткой')+'</span></summary><div class="gf-stack">'+
      giftNote(h.partial?'Расчёт предварительный. Пока архив обновляется, часть визитов и источников может отсутствовать.':
        h.start?'Данные YCLIENTS за '+date(h.start)+' — '+date(h.end)+'. Период выбрали для основного отчёта. Здесь показана вся доступная история.':'Нет данных о визитах.')+
      giftNote('За гостем закрепляем рекламу первого визита с подтверждённой оплатой. Следующие оплаты относим к тому же источнику, даже если гость вернулся сам. Эти суммы уже могут входить в отчёт за период.')+
      amounts(h.summary)+detail+growthLine('Первые оплаты без однозначной метки',h.unmarked)+
      growthLine('Визиты без связи с гостем',h.unlinked)+growthLine('Визиты без полной оплаты',h.missing)+'</div></details>';
  }
  function perfLeads(v){
    if(!v)return '';
    return '<details class="gf-row pf-fold"><summary>Обращения из рекламы VK<span>'+esc(String(v.total))+' · записались по ссылке '+esc(String(v.booked))+'</span></summary><div class="gf-stack">'+
      giftNote('MAYA не читает переписку. Отметьте здесь новый диалог, если в VK виден номер объявления. Скопируйте ссылку и ответьте гостю в этом же чате. Одна ссылка на один диалог, срок действия 7 дней.')+
      '<label class="gf-field">Номер объявления VK<input id="pf-inquiry" type="text" inputmode="numeric" class="input" autocomplete="off" maxlength="19" placeholder="Например, 12345"></label>'+
      '<button type="button" class="btn btn-accent" data-act="perf-inquiry">Учесть обращение и создать ссылку</button><div class="pf-status" role="status"></div>'+
      '<button type="button" class="btn btn-surface" data-act="perf-next-inquiry" hidden>Другое обращение</button>'+
      giftNote('Считаем по дате обращения за выбранный период до вчерашнего дня. Запись по ссылке может появиться позже. Записи администратора учитываются отдельно в разделе VK Реклама.')+
      v.ads.map(a=>growthLine('№ '+a.id,a.total+' обр. · '+a.booked+' зап.')).join('')+'</div></details>';
  }
  async function perfInquiry(btn,valid,reset){
    const field=document.getElementById('pf-inquiry');
    if(!field)return;
    if(reset){
      const go=field.closest('.gf-stack').querySelector('[data-act=perf-inquiry]');
      delete go.dataset.nonce;delete go.dataset.ref;delete go.dataset.ad;
      go.textContent='Учесть обращение и создать ссылку';
      go.nextElementSibling.textContent='';btn.hidden=true;field.value='';field.disabled=false;field.focus();return;
    }
    const out=btn.nextElementSibling,id=field.value.trim();
    if(!/^[1-9][0-9]{0,18}$/.test(id)){out.textContent='Введите номер объявления VK цифрами.';return;}
    if(btn.dataset.ref){
      const url='https://malesthetic.pro/app/?tab=book&maya_ref='+btn.dataset.ref;
      const ok=await copyMayaText(url);
      if(valid())out.textContent=ok?'Ссылка скопирована. Отправьте её гостю в VK.':url;
      return;
    }
    if(btn.disabled)return;
    btn.disabled=true;
    try{
      if(!btn.dataset.nonce||btn.dataset.ad!==id){
        btn.dataset.nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
        btn.dataset.ad=id;
      }
      field.disabled=true;
      const {ref}=await growthCall('ad_inquiry',{source:'vk',ad:id,nonce:btn.dataset.nonce,confirm:true});
      if(!valid()||!btn.isConnected)return;
      if(!perfMessagePattern.test(ref)||!ref.startsWith('msg.'+id+'.'+btn.dataset.nonce+'.'))throw Error();
      btn.dataset.ref=ref;btn.textContent='Скопировать ссылку гостю';
      out.textContent='Обращение учтено · № '+id+'. Ссылка готова.';
      out.nextElementSibling.hidden=false;
    }catch(_){
      if(valid()){field.disabled=false;out.textContent='Не удалось подтвердить. Повторите с тем же номером в этом окне.';}
    }finally{btn.disabled=false;}
  }
  function perfBody(m){
    const r=m.data?.report;
    if(!r?.[m.period]?.summary)return m.loading?'<div class="mg-text" role="status">Сверяю кабинеты и визиты в YCLIENTS…</div>':
      giftNote('Не удалось получить отчёт. Повторите через минуту.')+
      '<button type="button" class="btn btn-full btn-surface" data-act="perf-reload">Повторить</button>'+perfArchive();
    const wide=m.period==='period',p=r[m.period],o=p.overall,s=p.summary,groups=p.channels;
    const hero=perfHero(p);
    const note=perfMessage(p);
    const highlights=growthCard('От перехода до оплаты',
      growthLine('Переходы',s.clicks??'—')+
      growthLine('Записи с меткой',s.bookings+' из '+o.bookings)+
      growthLine('Состоявшиеся визиты',s.attended??'—')+
      growthLine('Визиты с оплатой',s.paid)+growthLine('Новые гости с оплатой',s.new)+
      growthLine('Цена нового гостя',perfMoney(s.cac))+
      growthLine('Оплаты за вычетом рекламы',perfMoney(s.balance))+
      growthLine('Вернувшиеся гости',s.repeaters)+growthLine('Повторные визиты',s.returns)+
      growthLine('Оплаты на повторах',perfMoney(s.returnSales))+
      giftNote('Зарплаты и другие расходы салона не вычтены. Повторы показаны отдельно.')+(note?giftNote(note):''));
    const room=r.room,cap=Math.max(1,...room.people.map(t=>t.hours));
    const seats=growthCard('Кому нужны записи',giftNote('Сегодня и завтра по графику YCLIENTS. Учитываю целые часы в свободных окнах.')+
      room.people.map(t=>'<div class="pf-slot"><div><strong>'+esc(t.master)+'</strong><b>'+t.hours+' ч</b></div>'+
        '<div class="pf-bar"><i style="width:'+Math.round(t.hours*100/cap)+'%"></i></div><small>Ближайшее окно · '+perfDay(t.first)+' с '+esc(t.time)+'</small></div>').join('')+
      (room.missing?giftNote('Часть графика недоступна. Сверьте расписание перед записью.'):room.people.length?'':giftNote('Свободных окон от часа нет.')));
    const warnings=m.data.state==='stale'?[]:r.period.channels.flatMap(c=>c.ads.filter(a=>['check_link','no_new','high_cost','expensive'].includes(a.signal)).map(a=>
      giftNote((adProviders[c.source]?.name||c.source)+' № '+a.id+' · '+perfSignals[a.signal]))).slice(0,4);
    const ideas=growthCard('Рекомендации за 28 дней',warnings.join('')+
      (m.data.state==='stale'?giftNote('До обновления данных рекомендации приостановлены.'):r.moves.length?r.moves.map(t=>'<div class="mg-text">'+esc(adProviders[t.source]?.name||t.source)+' · Предлагаю на пробу перенести '+perfMoney(t.test)+
        ' с № '+esc(t.donor)+' на № '+esc(t.recipient)+'. Новый гость обходился в '+perfMoney(t.old)+' и '+perfMoney(t.target)+' соответственно.</div>').join(''):
        '<div class="mg-text">'+(!r.period.overall.tagged?'Сначала проверьте путь от рекламной ссылки до записи.':'Пока нет оснований перераспределять бюджет.')+'</div>')+
      giftNote('Для сравнения нужны два объявления одной площадки с 30 переходами и 5 новыми гостями каждое. MAYA не меняет бюджет.'));
    const builder='<details class="gf-row pf-fold"><summary>Ссылки для отслеживания записей</summary><div class="gf-stack">'+
      giftNote('Для внешнего объявления укажите его номер. Метка в приложении действует 2 часа до первой новой записи в той же вкладке. При переходе на значок приложения она может потеряться.')+
      giftNote('На сайте метка сохраняется с разрешения на аналитику до 2 часов в той же вкладке. При прямой записи через YCLIENTS метка должна сохраниться в самой записи.')+
      '<label class="gf-field">Кабинет<select id="pf-source" class="input"><option value="vk">VK Реклама</option><option value="direct">Яндекс Директ</option></select></label>'+
      '<label class="gf-field">Номер объявления<input id="pf-id" class="input" type="text" autocomplete="off" inputmode="numeric" maxlength="19" placeholder="Например, 12345"></label>'+
      '<button type="button" class="btn btn-accent" data-act="perf-app-link">Создать ссылку на приложение</button><div role="status" class="pf-status"></div>'+
      '<button type="button" class="btn btn-surface" data-act="perf-site-link">Создать ссылку на сайт</button><div role="status" class="pf-status"></div>'+
      '<button type="button" class="btn btn-surface" data-act="perf-link">Скопировать ссылку на YCLIENTS</button><div role="status" class="pf-status"></div></div></details>';
    const info='<details class="gf-row pf-fold"><summary>Как считаются показатели</summary><div class="gf-stack">'+
      giftNote('ROAS показывает долю рекламных расходов, которую покрыли оплаты по меткам. 100% означает, что оплаты равны расходам на рекламу. Это не чистая прибыль.')+
      giftNote('При неполных данных кабинетов или отсутствии подтверждённых оплат у площадки с расходами общие показатели окупаемости и цены гостя не рассчитываются.')+
      giftNote('Сумма услуг по дате визита при полной оплате в YCLIENTS. Сертификаты и абонементы исключены. Это сумма до вычета затрат салона, без сверки возвратов.')+
      giftNote('Записи одного гостя за день объединены в визит. Новый гость впервые пришёл в этом периоде и полностью оплатил визит. Цена привлечения равна расходам за период, делённым на таких гостей с меткой.')+
      giftNote('Переходы берутся из кабинетов. Источник берём из ссылки или из отметки сотрудника при записи. Отдельные клики и гости могут не совпадать. Прочерк означает, что показатель нельзя рассчитать.')+
      giftNote('Повторы в выбранные даты относятся к источнику первого визита за доступную историю. В отчёте они показаны отдельно.')+
      growthLine('Связано по номеру записи на сайте и в приложении',o.linked)+growthLine('По меткам с неподтверждённой полной оплатой',s.unknown??0)+'</div></details>';
    return (m.data.state==='stale'?'<div class="banner banner-error" role="alert">Обновить данные не удалось. Показан предыдущий расчёт.</div>':'')+
      '<div class="gf-choices"><button type="button" data-act="perf-period" data-value="yesterday" aria-pressed="'+!wide+'">Вчера</button>'+
      '<button type="button" data-act="perf-period" data-value="period" aria-pressed="'+wide+'">28 дней</button></div>'+hero+highlights+
      growthLabel('Кабинеты и объявления')+groups.map(perfChannel).join('')+perfLeads(p.inquiries)+perfHistory(r.lifetime)+ideas+seats+builder+info+perfArchive()+
      giftNote('Сверено '+esc(r.asof)+' МСК. Ежедневный отчёт за вчера формируется с 10:00.')+
      '<button type="button" class="btn btn-full btn-surface" data-act="perf-reload">Проверить обновления</button>';
  }
  function perfRender(m){
    return '<div class="modal-backdrop" data-act="close-modal-bg"><div class="modal-sheet gf mg pf" role="dialog" aria-label="Реклама и окупаемость"><div class="sheet-handle"></div>'+
      '<div class="gf-top"><div><p class="eyebrow">MAYA CEO · только просмотр</p><h3>Реклама и окупаемость</h3></div>'+
      '<button type="button" class="back-btn" data-act="close-modal" aria-label="Закрыть">✕</button></div>'+
      '<div class="gf-stack">'+perfBody(m)+'</div></div></div>';
  }
  async function perfAction(act,btn){
    const who=state.me;
    if(!mayUseWorkChat())return;
    if(act==='maya-nav-performance'||act==='perf-open'){
      if(act==='maya-nav-performance'&&(!inMaya()||state.chat.aiMode!=='staff'))return;
      if(act==='perf-open'&&state.modal?.type!=='growth')return;
      if(!financial&&(!await requestUnlock('finance',who.device_lock)||who!==state.me))return;
      state.modal={type:'ad-results',period:'yesterday'};
    }
    const m=state.modal;
    const valid=()=>m===state.modal&&who===state.me&&mayUseWorkChat()&&!lockedAway&&!!financial;
    if(m?.type!=='ad-results'||m.loading||!valid())return;
    if(act==='perf-inquiry'||act==='perf-next-inquiry')return perfInquiry(btn,valid,act==='perf-next-inquiry');
    if(act==='perf-cabinet')return perfCabinet(btn,valid);
    if(act==='perf-draft')return perfDraft(btn,valid);
    if(act==='perf-copy-draft'){
      const ok=await copyMayaText(btn.nextElementSibling.textContent);
      if(valid())showToast(ok?'Текст скопирован.':'Не удалось скопировать.');
      return;
    }
    if(act==='perf-period'){
      m.period=btn.dataset.value==='period'?'period':'yesterday';
      render();document.querySelector('.pf')?.scrollTo(0,0);return;
    }
    if(['perf-link','perf-app-link','perf-site-link'].includes(act)){
      const src=btn.dataset.source||document.getElementById('pf-source')?.value;
      const id=btn.dataset.value||document.getElementById('pf-id')?.value.trim();
      const out=btn.nextElementSibling;
      if(!['vk','direct'].includes(src)||!/^[1-9][0-9]{0,18}$/.test(id||'')){out.textContent='Введите номер объявления цифрами.';return;}
      const tags='?utm_source='+(src==='direct'?'yandex':'vk')+'&utm_medium=cpc&utm_campaign=maya_local&utm_content=ad_'+id;
      if(act==='perf-app-link'||act==='perf-site-link'){
        const site=act==='perf-site-link',label=site?'сайт':'приложение';
        if(btn.dataset.ref&&btn.dataset.ref.startsWith(src+'.'+id+'.')){
          const url=(site?'https://malesthetic.pro/'+tags+'&maya_ref=':'https://malesthetic.pro/app/?tab=book&maya_ref=')+btn.dataset.ref;
          const ok=await copyMayaText(url);
          if(valid())out.textContent=ok?'Ссылка на '+label+' скопирована · № '+id:url;
          return;
        }
        btn.disabled=true;
        try{
          const {ref}=await growthCall('ad_link',{source:src,ad:id});
          if(!valid()||!btn.isConnected)return;
          if(!perfRefPattern.test(ref)||!ref.startsWith(src+'.'+id+'.'))throw Error();
          if(id!==document.getElementById('pf-id')?.value.trim()||src!==document.getElementById('pf-source')?.value)return;
          btn.dataset.ref=ref;
          btn.textContent='Копировать ссылку на '+label;
          out.textContent=adProviders[src].name+' · № '+id+' · Ссылка готова';
        }catch(_){if(valid())out.textContent='Создать ссылку не удалось. Повторите позже.';}
        finally{btn.disabled=false;}
        return;
      }
      const url='https://n532637.yclients.com/company/503759/personal/select-services'+tags;
      const ok=await copyMayaText(url);
      if(valid())out.textContent=ok?'Ссылка скопирована · № '+id:url;
      return;
    }
    m.loading=true;render();
    try{
      const fresh=await ceoReport(valid);
      if(valid()){
        if(fresh?.report)perfRead();
        m.data=fresh;
      }
    }catch(_){m.data=null;}
    finally{m.loading=false;if(valid())render();}
  }


  // Keep access to the encrypted text from the former editor on this device for its original lifetime.
  const acStorage='me_campaign_draft_v1';
  function perfArchive(){
    if(!safeStorageGet(acStorage))return '';
    return '<details class="gf-row pf-fold"><summary>Последний черновик на этом устройстве</summary><div class="gf-stack">'+
      giftNote('Текст доступен в течение 24 часов с момента сохранения.')+
      '<button type="button" class="btn btn-surface" data-act="perf-draft">Показать текст</button><div class="pf-status" role="status"></div></div></details>';
  }
  async function perfDraft(btn,valid){
    const token=safeStorageGet(STORAGE_KEYS.token),raw=safeStorageGet(acStorage),out=btn.nextElementSibling;
    const current=()=>valid()&&btn.isConnected&&token===safeStorageGet(STORAGE_KEYS.token)&&raw===safeStorageGet(acStorage);
    if(!current())return;
    try{
      if(!token||!raw||raw.length>650000)throw Error();
      const bytes=Uint8Array.from(atob(raw),ch=>ch.charCodeAt(0));
      const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(acStorage+'|'+token));
      const key=await crypto.subtle.importKey('raw',hash,'AES-GCM',false,['decrypt']);
      const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes.subarray(0,12)},key,bytes.subarray(12));
      if(!current())return;
      const d=JSON.parse(new TextDecoder().decode(plain));
      if(!Number.isFinite(d.at)||d.at>Date.now()||Date.now()-d.at>=86400000){
        safeStorageSet(acStorage,null);out.textContent='Срок хранения черновика истёк.';btn.remove();return;
      }
      const p=d.plan;
      const text=[p.title,p.channels.includes('vk')&&p.vkCopy,p.channels.includes('direct')&&p.copy,p.about]
        .filter(s=>typeof s==='string'&&s.trim()).join('\n\n');
      if(!text)throw Error();
      out.textContent=text;
      btn.textContent='Скопировать текст';
      btn.dataset.act='perf-copy-draft';
    }catch(_){if(current())out.textContent='Не удалось открыть черновик в текущем сеансе.';}
  }

  function growthAds(m){
    const d=m.data,a=m.ad;
    const idea=d.ideas.find(t=>t.channel===a.channel)||d.ideas[0];
    const campaign=publicCampaign(m,idea),title=campaign.local?'Для карточки':'Для публикации';
    const key=idea.channel+'-'+(m.goal||'new');
    m.marketingPlan ||= {price:String(d.current.avg||'')};
    const draft=m.texts?.[key]??campaign.copy;
    const link=idea.booking;
    const canOpen=idea.platform&&/^https:\/\/(?:vk\.ru|ads\.vk\.com|direct\.yandex\.ru|yandex\.ru|2gis\.ru)\//.test(idea.platform);
    const picker='<label class="gf-field">'+growthLabel('Площадка')+
      '<select class="input" data-mg="channel" aria-label="Канал">'+d.ideas.map(t=>'<option value="'+esc(t.channel)+'" '+(idea===t?'selected':'')+'>'+esc(t.name)+'</option>').join('')+'</select></label>';
    const target=campaign.local?'':'<div class="gf-choices gf-n3 mk-goals">'+campaignGoals.map(([v,s])=>
      '<button type="button" data-act="growth-goal" data-value="'+v+'" aria-pressed="'+((m.goal||'new')===v)+'">'+s+'</button>').join('')+'</div>';
    // The marketing journal remains available for organic channels.
    if(campaign.paid)return perfOpen+picker+giftNote('Расходы и визиты по VK и Директу доступны в отчёте. Запуск и изменение кампаний доступны в кабинетах площадок.');
    return perfOpen+picker+target+
      growthCard('Рекомендация MAYA',giftNote(campaign.local?idea.tip:campaign.plan+' '+idea.tip)+
        (idea.net==null?'':growthLine('После затрат по журналу',fmtRub(idea.net)))+
        growthButton('task-check','Поставить задачу на неделю',idea.channel))+
      (link?'<div class="gf-row mk-draft">'+growthLabel(title+' · черновик')+
        '<textarea class="input mk-copy" aria-label="Текст публикации" data-mk-text="'+esc(key)+'" maxlength="1500">'+esc(draft)+'</textarea>'+
        giftNote(
          'Ссылка на запись в YCLIENTS добавится при копировании. Правки сохраняются до закрытия окна.')+
        growthButton('copy-ad','Скопировать со ссылкой',idea.channel,true)+
        growthButton('copy-url','Скопировать ссылку на запись',idea.channel)+
        (canOpen?'<a class="btn btn-full btn-surface" target="_blank" rel="noopener noreferrer" href="'+esc(idea.platform)+'">'+(idea.channel==='community'?'Открыть сообщество':'Открыть карточку')+' ↗</a>':'')+
        '</div>'+channelBreakdown(m,idea):'')+
      '<details class="gf-row mk-limit" '+(m.limitOpen?'open':'')+'><summary>Бюджет до запуска</summary><div class="gf-stack">'+
      giftNote('Для ориентира взят средний чек услуг за 28 дней. Учтите оплату мастера, материалы и бонусы. Этот расчёт в журнал не попадёт.')+
      planFields.map(([name,label])=>'<label class="gf-field">'+growthLabel(label)+'<input class="input" type="text" inputmode="numeric" maxlength="7" data-mk-plan="'+name+'" value="'+esc(m.marketingPlan[name]||'')+'"></label>').join('')+
      '<div data-mk-limit>'+marketingLimit(m.marketingPlan)+'</div></div></details>'+
      growthCard('Результат · '+idea.name,giftNote('Введите фактические данные за один период только по новым гостям. Сверка по ссылке может включать повторные визиты.')+
      growthFields.map(([k,label])=>'<label class="gf-field">'+growthLabel(label)+'<input class="input" type="text" inputmode="numeric" maxlength="9" placeholder="0" data-mg="'+k+'" value="'+esc(a[k]||'')+'"></label>').join('')+
      '<div data-mg-calc>'+growthCalc(a)+'</div>'+growthButton('ad-check','Проверить перед сохранением'));
  }
  document.addEventListener('input',e=>{
    const m=state.modal,k=e.target.dataset?.mkPlan,key=e.target.dataset?.mkText;
    if(m?.type!=='growth'||m.page!=='ads'||m.busy||!mayUseWorkChat())return;
    if(key){m.texts||={};m.texts[key]=e.target.value;}
    if(k&&planFields.some(([n])=>n===k)){
      m.marketingPlan[k]=e.target.value;
      m.limitOpen=true;
      const node=document.querySelector('[data-mk-limit]');
      if(node)node.innerHTML=marketingLimit(m.marketingPlan);
    }
  });
  document.addEventListener('change',e=>{
    const m=state.modal;
    if(e.target.dataset?.mg!=='channel'||m?.type!=='growth'||m.page!=='ads'||m.busy||!mayUseWorkChat())return;
    const channel=e.target.value;
    if(!m.data.ideas.some(t=>t.channel===channel)||m.ad.channel===channel)return;
    m.byChannel||={};m.byChannel[m.ad.channel]=m.ad;
    m.ad=m.byChannel[channel]||{channel};
    m.notice=m.error='';render();
  });


  function growthCalc(a){
    const [n,s,c,t,b]=growthFields.map(([k])=>/^[0-9]{1,9}$/.test(a[k])?Number(a[k]):NaN);
    if(![n,s,c,t,b].every(x=>Number.isInteger(x)&&x<=100000000)||(!n&&s))return '';
    return growthLine('Лимит на гостя',n?fmtRub(Math.max(0,Math.floor((s-c)/n)-t)):'—')+
      growthLine('Лимит на всех',fmtRub(Math.max(0,s-c-n*t)))+growthLine('Цена привлечения',n?fmtRub(b/n):'—')+
      growthLine('После затрат',fmtRub(s-c-b))+giftNote(s-c-b<0?'Расходы выше выручки. Приостановите расширение.':s-c-b<n*t?'Целевой остаток не достигнут.':'Расчёт учитывает только введённые расходы.');
  }
  document.addEventListener('input',e=>{
    const m=state.modal,k=e.target.dataset?.mg;
    if(m?.type!=='growth'||m.busy||!k||!growthFields.some(([name])=>name===k))return;
    m.ad[k]=e.target.value;m.ad.token='';
    const out=document.querySelector('[data-mg-calc]');
    if(out)out.innerHTML=growthCalc(m.ad);
  });
  function growthResults(d){
    const t=d.inbox.stats;
    return growthCard('По приглашениям · за всё время',growthLine('Отмечено по QR',t.scans)+growthLine('Выбрали другое время',t.other)+
      growthLine('Уникальных гостей пришло',t.guests)+growthLine('Вернулись после перерыва',t.returns)+
      growthLine('Полностью оплачено визитов',t.paid)+growthLine('Услуги по ним',fmtRub(t.amount)))+
      growthLabel('Приглашения в приложении')+
      (d.metrics.map(r=>growthCard(r.label,growthLine('Размещено',r.sent)+growthLine('Принято Web Push',r.pushes)+
      growthLine('Перешли к записи',r.opened)+growthLine('Не сейчас',r.declined)+growthLine('Записались',r.booked)+
      growthLine('Отменили',r.canceled)+growthLine('Пришли',r.attended)+growthLine('Стоимость услуг',fmtRub(r.gross)))).join('')||
        giftNote('Пока нет отправленных приглашений.'))+
      giftNote('Учитываются записи через приглашение или по QR к указанному мастеру на выбранное время. Сумма по состоявшимся визитам берётся из YCLIENTS. Принятие push не подтверждает прочтение.')+
      giftNote('После 5 приглашений с прошедшим временем визита в группе MAYA учитывает долю пришедших при подборе следующего гостя.')+
      growthLabel('Реклама · введено вручную')+
      (d.ads.map(r=>growthCard(r.channel+' · '+r.day,growthLine('Новые гости',r.visits)+growthLine('Затраты на рекламу',fmtRub(r.spend))+
        growthLine('Цена привлечения',r.cac===null?'—':fmtRub(r.cac))+growthLine('Лимит на гостя',r.cap===null?'—':fmtRub(r.cap))+growthLine('После затрат',fmtRub(r.margin)))).join('')||
        giftNote('Добавьте первый результат во вкладке «Маркетинг».'));
  }
  function growthRender(m) {
    const d=m.data,p=m.pending;
    let html='';
    if(m.busy)html=giftNote(m.busy);
    else if(p){
      const cancel=growthButton('back','Отмена');
      if(p.kind==='prepare')html=growthCard(messengerName(p.item.channel)+' · гость № '+p.item.crm,
        growthLine('Запись',fmtDateShort(p.item.slot).day+' · '+p.item.slot.slice(11))+
        '<div class="mg-text">'+esc(p.item.text)+'</div>'+giftNote('Одна служебная ссылка по запросу гостя. Другие каналы не используются.'))+
        cancel+growthButton('service','Подтвердить отправку',p.item.id,true)+growthButton('refuse','Отклонить запрос',p.item.id);
      if(p.kind==='review')html=growthContact(p.item)+giftNote('Один гость. Сначала повторно проверим согласие, время и наличие записи. Время не бронируется.')+
        cancel+growthButton('send','Отправить в приложение','app',true)+
        (d.push?growthButton('send','В приложение и Web Push','push')+giftNote('Попробуем отправить уведомление «В приложении есть приглашение на визит».'):'');
      if(p.kind==='ai'){
        const [title,info,button]={
          draft:['Варианты приглашений','Один запрос к DeepSeek Flash по тарифу API. Передаются только названия групп.','Запросить у DeepSeek'],
          strategy:['Антикризисный план','Один запрос к DeepSeek V4 Pro по тарифу API. Будут переданы только сводные показатели без данных гостей.','Запустить глубокий разбор'],
          compare_flash:['Второе мнение','Один запрос к DeepSeek Flash по тарифу API. Flash получит ту же обезличенную сводку, без ответа Pro.','Сравнить с DeepSeek Flash'],
          compare:['Второе мнение','Один запрос к GPT-5.5 по тарифу API. Модель получит ту же обезличенную сводку, без ответа DeepSeek.','Сравнить с GPT-5.5'],
          market:['Рынок Ставрополя','Проверю открытые карточки барбершопов в 2ГИС. Поиск можно обновлять раз в час.','Обновить поиск'],
          track:['Начать проверку',d.strategy?.action+' Сравню следующие 7 полных дней с неделей до начала. Действие выполняет команда. MAYA отслеживает итог без рассылок и расходов.','Начать отслеживание']
        }[p.key];
        html=growthCard(title,giftNote(info))+cancel+growthButton('ask',button,'',true);
      }
      if(p.kind==='task-check')html=growthCard(p.item.name,giftNote(p.item.tip)+giftNote('Задача для руководителя на 7 дней. Реклама не запускается.'))+
        cancel+growthButton('task','Добавить в план MAYA','',true);
      if(p.kind==='ad-check')html=growthCard(p.item.name,growthCalc(m.ad)+giftNote('Сохранить фактический результат кампании? Эти данные повлияют на приоритет канала.'))+
        cancel+growthButton('save','Сохранить результат','',true);
    }else if(d){
      html='<div class="gf-choices mg-tabs">'+growthControls.map(([id,name])=>'<button type="button" data-act="growth-tab" data-value="'+id+'" aria-pressed="'+(id===m.page)+'">'+name+'</button>').join('')+'</div>'+
        (m.notice?'<div class="mg-text" role="status">'+esc(m.notice)+'</div>':'')+
        (m.answer?growthCard(m.answer.model+' · рекомендация','<div class="mg-text">'+esc(m.answer.answer)+'</div>'):'')+
        (m.page==='strategy'?strategyPanel(m):m.page==='guests'?growthGuests(m):m.page==='ads'?growthAds(m):m.page==='results'?growthResults(d):growthSummary(m));
    }
    if(m.page==='strategy'&&!m.error)watchStrategy(m,state.me);
    if(!m.busy&&!p&&!d)html+=perfOpen+growthChatPush(m);
    if(!m.busy&&!p)html+=growthButton('reload','Обновить план');
    return '<div class="modal-backdrop" data-act="close-modal-bg"><div class="modal-sheet gf mg"><div class="sheet-handle"></div>'+
      '<div class="gf-top"><div><p class="eyebrow">MAYA · Руководитель</p><h3>Коммуникации</h3></div>'+
      '<button type="button" class="back-btn" data-act="close-modal" aria-label="Закрыть">✕</button></div>'+
      '<div class="gf-stack">'+(m.error?'<div class="banner banner-error" role="alert">'+esc(m.error)+'</div>':'')+html+'</div></div></div>';
  }
  async function growthAction(action,btn){
    const key=btn.dataset.value,who=state.me;
    if(action==='link')return refreshPass(key);
    if(action==='other')return inviteReply('other');
    if(action==='accept'||action==='decline')return inviteReply(action==='accept');
    if(!mayUseWorkChat())return;
    if(action==='approve-chat')return confirmFromChat(key);
    let m=state.modal;
    if(action==='open'){
      if(!financial&&(!await requestUnlock('finance',who.device_lock)||who!==state.me))return;
      m=state.modal={type:'growth',page:key==='strategy'||growthControls.some(([k])=>k===key)?key:'plan',ad:{},busy:'',pending:null};
      action='reload';
    }
    if(m?.type!=='growth'||m.busy)return;
    const p=m.pending,d=m.data;
    m.error=m.notice='';
    const draw=()=>{if(m===state.modal&&who===state.me){render();document.querySelector('.mg')?.scrollTo(0,0);}};
    if(m.timer){clearTimeout(m.timer);m.timer=null;}
    if(action==='tab'&&(key==='strategy'||growthControls.some(([k])=>k===key))){
      m.page=key;m.pending=m.answer=null;
      if(!m.stale)return draw();
      action='reload';
    }
    if(action==='back'){m.pending=null;return draw();}
    if(m.page==='ads'&&!p&&action==='goal'&&campaignGoals.some(([id])=>id===key)){
      m.goal=key;return draw();
    }
    if(m.page==='ads'&&!p&&['copy-ad','copy-url'].includes(action)){
      const idea=d.ideas.find(t=>t.channel===key&&t.channel===m.ad.channel);
      if(!idea?.booking)return;
      const draft=(document.querySelector('[data-mk-text]')?.value||'').trim();
      if(action==='copy-ad'&&!draft){showToast('Введите текст публикации.');return;}
      const withLink=publicCampaign(m,idea).paid||draft.includes(idea.booking)?draft:draft+'\n'+idea.booking;
      const ok=await copyMayaText(action==='copy-url'?idea.booking:withLink);
      if(m===state.modal&&who===state.me)showToast(ok?(action==='copy-url'?'Ссылка скопирована.':'Текст скопирован.'):'Не удалось скопировать.');
      return;
    }
    if(action==='prepare'){
      const q=d.inbox.requests.find(r=>r.id===key&&r.status==='pending');
      if(q)m.pending={kind:action,item:q};
      return draw();
    }
    if(action==='review'&&d.choices[+key]){m.pending={kind:action,item:d.choices[+key]};return draw();}
    if(action==='ai'&&['strategy','draft','market','track','compare','compare_flash'].includes(key)){m.pending={kind:action,key};return draw();}
    if(action==='ad-check'||action==='task-check'){
      const item=d.ideas.find(t=>t.channel===(action==='ad-check'?m.ad.channel:key));
      if(!item||action==='ad-check'&&!growthCalc(m.ad))m.error='Заполните все поля целыми числами, включая нулевые значения. Проверьте число гостей и выручку.';
      else m.pending={kind:action,item};
      return draw();
    }
    m.busy=action==='report'?'Сверяю метки в записях YCLIENTS…':action==='channels'?'Проверяю подключение ChatPush…':action==='reload'?'Сверяю график и визиты…':action==='ask'?'Готовлю рекомендации…':'Проверяю данные…';
    draw();
    try{
      if(action==='report'&&m.page==='ads'&&!p){
        m.channelReport=null;
        m.channelReport=(await growthCall('channel_report')).report;
        m.notice='Сверка готова. Результат под текстом публикации.';
      }else if(action==='crm'&&!p){
        m.crm=null;
        m.crm=(await growthCall('crm_permissions',{page:Number(key)})).crm;
      }else if(['delivery_status','reviewed'].includes(action)||(['service','refuse'].includes(action)&&p?.kind==='prepare'&&key===p.item.id)){
        const result=await growthCall(action,{id:key,channel:p?.item?.channel,confirm:true});
        d.inbox=result.inbox;
        if(action==='service')m.notice=deliveryName(d.inbox.requests.find(q=>q.id===key)?.status);
      }else if(action==='channels'&&!p){
        m.chatpush=null;
        const result=await growthCall('chatpush_status');
        m.chatpush=result.chatpush||{state:'unexpected'};
      }else if(action==='reload'){
        m.data=await growthCall('plan');
        m.ad.channel ||= m.data.ideas.find(t=>t.channel==='community')?.channel||m.data.ideas[0].channel;
        m.stale=false;
      }else if(action==='send'&&p?.kind==='review'&&['app','push'].includes(key)){
        const r=await growthCall('send',{token:p.item.token,channel:key,confirm:true});
        m.notice=r.duplicate?'Это приглашение уже было отправлено.':'Приглашение размещено в приложении.';
        if(key==='push')m.notice+=r.push==='accepted'?' Сервис принял Web Push.':' Отправка Web Push не подтверждена.';
        d.choices=d.choices.filter(x=>x.token!==p.item.token);
        m.stale=true;
      }else if(action==='task'&&p?.kind==='task-check'){
        const r=await growthCall('task',{channel:p.item.channel,confirm:true});
        m.notice=r.existing?'Такая задача уже есть.':'Задача добавлена в план MAYA на неделю.';
      }else if(action==='save'&&p?.kind==='ad-check'){
        const token=m.ad.token ||= newReqId('ad');
        const r=await growthCall('ad',{token,channel:p.item.channel,confirm:true,
          ...Object.fromEntries(growthFields.map(([k])=>[k,Number(m.ad[k])]))});
        d.ads.unshift(r.result);if(m.byChannel)delete m.byChannel[p.item.channel];m.page='results';m.ad={channel:p.item.channel};m.stale=true;
        m.notice='Результат сохранён.';
      }else if(action==='ask'&&p?.kind==='ai'){
        if(p.key==='draft')m.answer=await growthCall(p.key,{confirm:true});
        else{
          const s=d.strategy;
          const r=await growthCall(p.key,{confirm:true,snapshot:s.key,step:s.code,day:s.asof});
          if(p.key==='market')s.analysis.market_busy=true;
          else if(p.key==='track'){
            d.strategy=r.strategy;
            m.notice='Проверка началась. Итог появится здесь.';
          }else s.analysis=r.analysis;
        }
      }
      m.pending=null;
    }catch(e){
      m.error=e.message||'Не удалось выполнить действие. Обновите план.';
      if(action==='send'||action==='ask'||action==='service'){m.pending=null;m.stale=true;}
    }finally{m.busy='';draw();}
  }

  function mayUseWorkChat() {
    return state.me && state.me.role === 'owner' && state.me.maya_work === true;
  }

  const ceoPythonKey = 'me_ceo_py_sandbox_v1';
  let ceoPythonChoice;
  function ceoPythonShell() {
    if (guestDemo || state.chat.aiMode !== 'staff' || !ceoAllowed()) return '';
    // The APK also sets navigator.standalone. Neither a URL nor a saved installation hint is sufficient.
    if (window.__MALESTHETIC_NATIVE_ANDROID || window.MalestheticAndroid || /MalestheticAndroid\//i.test(navigator.userAgent)) return '';
    if (Boolean(window.__MALESTHETIC_NATIVE_IOS === true)) return 'ios_native';
    if (window.__MALESTHETIC_NATIVE_IOS || window.MalestheticPush || /MalestheticIOS\//i.test(navigator.userAgent)) return '';
    return navigator.standalone === true || window.matchMedia?.('(display-mode: standalone)').matches ? 'pwa' : '';
  }
  function ceoPythonEnabled(shell = ceoPythonShell()) {
    return Boolean(shell) && (ceoPythonChoice ?? (safeStorageGet(ceoPythonKey) !== 'false'));
  }
  function ceoPythonFlags() {
    const shell = ceoPythonShell();
    return ceoPythonEnabled(shell) ? { py_sandbox: true, client_shell: shell } : {};
  }
  function renderCeoPythonSwitch() {
    const shell = ceoPythonShell();
    if (!shell) return '';
    const on = ceoPythonEnabled(shell);
    return '<button type="button" class="ceo-python-switch" role="switch" data-act="ceo-python-switch" ' +
      'aria-label="Python Sandbox" aria-checked="' + on + '"' + (state.chat.sending ? ' disabled' : '') + '>' +
      '<strong>Python Sandbox · <span>' + (on ? 'ВКЛ' : 'ВЫКЛ') + '</span></strong></button>';
  }

  function mayUseShiftChat() {
    return state.me && state.me.role === 'master' && Number(state.me.staff_id) > 0;
  }

  // Message controls. Keep text out of attributes, logs, and persistent browser storage.
  const mayaGlyphs={
    copy:'<rect x="8" y="8" width="12" height="13" rx="3"/><path d="M15 5V4a1 1 0 0 0-1-1H6a3 3 0 0 0-3 3v8a2 2 0 0 0 2 2"/>',
    read:'<path d="M11 4 5.7 9H3v6h2.7l5.3 5zM15 8.5a5 5 0 0 1 0 7M18 5a10 10 0 0 1 0 14"/>',
    stop:'<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor" stroke="none"/>',
    edit:'<path d="m14.5 5.5 4 4m-15 11 1-5 12-12a2 2 0 0 1 3 0l1 1a2 2 0 0 1 0 3l-12 12z"/>',
    delete:'<path d="M3 6h18M9 6V3h6v3m-10 0 1 13a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-13M10 10v7m4-7v7"/>',
    check:'<path d="m4 12 5 5L20 6"/>'
  };
  const mayaIcon=k=>'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+mayaGlyphs[k]+'</svg>';
  const mayaNames={client:'Клиент',staff:'По работе',personal:'Моя смена'};
  let mayaVoice=null, mayaSheet=null, mayaHold=null;
  const savedTurn=m=>/^([qa]|msg_)[a-f0-9]{32}$/.test(m?.id||'')&&!m.temporary;
  const mayaBusy=()=>state.chat.aiLoading||state.chat.sending||state.chat.shiftRequest;
  const inMaya=()=>state.activeTab==='chat' && state.authStatus==='authed' && state.me && !lockedAway && !gate;
  function mayaControls(m,i){
    if(m.pending||!m.text)return '';
    const playing=mayaVoice?.m===m;
    const buttons=[['copy','Копировать'],['read',playing?'Остановить':'Прослушать'],
      ['edit',m.role==='user'?'Редактировать':'Редактировать копию'],['delete','Удалить сообщение']];
    return '<div class="maya-actions" role="group" aria-label="Действия с сообщением">'+buttons.map(([key,label])=>
      '<button type="button" data-act="maya-'+key+'" data-index="'+i+'" title="'+label+'" aria-label="'+label+'"'+
      (key==='read'?' aria-pressed="'+playing+'"':'')+((key==='edit'||key==='delete')&&mayaBusy()?' disabled':'')+'>'+
      mayaIcon(key==='read'&&playing?'stop':key)+'</button>').join('')+'</div>';
  }
  async function copyMayaText(value){
    try{await navigator.clipboard.writeText(value);return true;}catch(_){}
    const tmp=document.createElement('textarea');
    tmp.value=value;tmp.readOnly=true;tmp.style='position:fixed;opacity:0;top:0;left:0;font-size:16px';
    (mayaSheet?.el||document.body).appendChild(tmp);
    try{tmp.focus({preventScroll:true});tmp.select();tmp.setSelectionRange(0,tmp.value.length);return document.execCommand('copy');}
    catch(_){return false;}finally{tmp.remove();}
  }

  function syncVoiceButton(){
    document.querySelectorAll('#club-chat-messages [data-act="maya-read"]').forEach(btn=>{
      const playing=!!mayaVoice&&mayaVoice.m===state.chat.aiMessages[Number(btn.dataset.index)];
      btn.title=playing?'Остановить':'Прослушать';
      btn.setAttribute('aria-label',btn.title);
      btn.setAttribute('aria-pressed',String(playing));
      btn.innerHTML=mayaIcon(playing?'stop':'read');
    });
  }
  function stopMayaVoice(){
    if(!mayaVoice)return;
    const old=mayaVoice;mayaVoice=null;
    clearTimeout(old.timer);
    try{window.speechSynthesis.cancel();}catch(_){}
    syncVoiceButton();
  }
  function readMaya(m){
    const toggle=mayaVoice?.m===m;
    stopMayaVoice();
    if(toggle)return;
    const synth=window.speechSynthesis;
    const unavailable=()=>showToast('Для чтения вслух нужен русский голос на устройстве. Проверьте настройки озвучивания.',true);
    if(!synth||!window.SpeechSynthesisUtterance)return unavailable();
    const run=mayaVoice={m,viewer:state.me,mode:state.chat.aiMode};
    syncVoiceButton();
    const fail=()=>{if(mayaVoice===run){stopMayaVoice();unavailable();}};
    const parts=[];
    let rest=m.text.replace(/https?:\/\/\S+/gi,'ссылка').replace(/₽/g,' рублей').replace(/\s+/g,' ').trim();
    while(rest){
      let end=Math.min(175,rest.length);
      if(end<rest.length){
        const head=rest.slice(0,end);
        const pause=Math.max(...['. ','? ','! ','; ', ', '].map(x=>head.lastIndexOf(x)));
        if(pause>45)end=pause+1;
        else if(head.lastIndexOf(' ')>0)end=head.lastIndexOf(' ');
      }
      parts.push(rest.slice(0,end));rest=rest.slice(end).trimStart();
    }
    function next(){
      if(mayaVoice!==run)return;
      if(!parts.length||!inMaya()||document.hidden||!state.chat.aiMessages.includes(m))return stopMayaVoice();
      try{
        const utter=run.utter=new SpeechSynthesisUtterance(parts.shift());
        utter.lang='ru-RU';utter.voice=run.voice;
        utter.onend=()=>{if(run.utter===utter)next();};
        utter.onerror=fail;
        synth.speak(utter);
      }catch(_){fail();}
    }
    // Some WebViews populate the voice list after the first call.
    function start(attempt){
      if(mayaVoice!==run)return;
      try{
        const list=synth.getVoices();
        run.voice=list.find(v=>/^ru(?:-|_|$)/i.test(v.lang)&&v.localService!==false);
        if(!run.voice){
          if(!list.length&&attempt<10){run.timer=setTimeout(()=>start(attempt+1),100);return;}
          return fail();
        }
        next();
      }catch(_){fail();}
    }
    start(0);
  }

  function cancelMayaHold(){
    if(mayaHold)clearTimeout(mayaHold.timer);
    mayaHold=null;
  }
  function closeMayaSheet(){
    const sheet=mayaSheet;
    if(!sheet)return;
    mayaSheet=null;
    window.visualViewport?.removeEventListener('resize',sheet.fit);
    window.visualViewport?.removeEventListener('scroll',sheet.fit);
    sheet.el.close();sheet.el.remove();
  }
  function guardMayaActions(){
    const here=x=>inMaya()&&x.viewer===state.me&&x.mode===state.chat.aiMode&&(!x.m||state.chat.aiMessages.includes(x.m));
    if(mayaVoice&&!here(mayaVoice))stopMayaVoice();
    if(mayaSheet&&!here(mayaSheet))closeMayaSheet();
    if(mayaHold&&!here(mayaHold))cancelMayaHold();
  }
  async function changeMayaHistory(mode,operation,m,answer){
    if(!['client','staff'].includes(mode)||(m&&m.temporary))return;
    if(m&&!savedTurn(m))throw Error('Обновите чат, чтобы получить номер сообщения.');
    const res=await api('card',{mode:'maya_messages',surface:mode,operation,confirm:true,
      message_id:m?.id||'',answer_id:answer?.id||''});
    if(!res.history_updated)throw Error('История не обновилась. Откройте чат заново.');
  }
  function removeMayaItem(m,answer){
    const c=state.chat;
    for(const item of [m,answer]){
      const i=c.aiMessages.indexOf(item);
      if(i>=0)c.aiMessages.splice(i,1);
    }
    if(/^q[a-f0-9]{32}$/.test(m.id||'')){
      const other=c.aiMessages.find(x=>x.id==='a'+m.id.slice(1));
      if(other)Object.assign(other,{search:'',sources:[],action:null});
    }
    c.shiftContext=null;
  }
  function resetMayaChat(mode){
    Object.assign(state.chat,{aiMessages:[],draft:'',aiError:'',sendError:'',shiftContext:null,
      aiLoadedMode:mode,pendingMsgId:''});
    if(mode==='client'){
      safeStorageSet(STORAGE_KEYS.chatDraft,'');safeStorageSet(STORAGE_KEYS.chatDraftMsgId,'');
    }
  }

  function openMayaSheet(kind,m=null){
    if(!inMaya()||mayaBusy()||mayaSheet||state.modal||!state.chat.aiMessages.length)return;
    if(m&&!state.chat.aiMessages.includes(m))return;
    cancelMayaHold();stopMayaVoice();
    const mode=state.chat.aiMode, editing=kind==='edit', clear=kind==='clear';
    const copy=editing&&m.role!=='user', ask=editing&&!copy;
    const el=document.createElement('dialog');
    const sheet=mayaSheet={el,m,mode,viewer:state.me};
    const title=clear?'Очистить чат?':copy?'Редактировать копию':ask?'Изменить сообщение':'Удалить сообщение?';
    const detail=clear?
      (mode==='staff'?'Переписка «По работе» будет удалена вместе с архивом. Заметки MAYA и остальные чаты сохранятся.':
      mode==='client'?'История диалога с MAYA будет удалена. Все записи на визиты сохранятся.':
      'Сообщения в разделе «'+mayaNames[mode]+'» исчезнут с экрана. Данные YCLIENTS сохранятся.'):
      copy?'Оригинал останется в чате. Изменённый текст можно скопировать.':
      ask?'После отправки MAYA ответит заново. Уже выполненные действия сохранятся.':
      'Исчезнет только это сообщение. Записи на визиты и остальные сообщения сохранятся.';
    const action=clear?'Очистить чат':copy?'Скопировать':ask?'Отправить заново':'Удалить';
    el.className='maya-sheet'+(editing?' editing':'');
    el.setAttribute('aria-labelledby','maya-title');el.setAttribute('aria-describedby','maya-hint');
    el.innerHTML='<div class="mono">MAYA · '+mayaNames[mode]+'</div><h2 id="maya-title">'+title+'</h2>'+
      '<p id="maya-hint">'+detail+'</p>'+
      (editing?'<textarea autofocus aria-label="Текст сообщения" rows="4" spellcheck="true"></textarea>':'')+
      '<p class="maya-error" role="alert"></p><div class="maya-options"><button type="button" data-choice="cancel">Отмена</button>'+
      '<button type="button" data-choice="apply" class="'+(editing?'primary':'remove')+'">'+action+'</button></div>';
    const field=el.querySelector('textarea'), apply=el.querySelector('[data-choice=apply]'), error=el.querySelector('.maya-error');
    if(field){
      if(ask)field.maxLength=mode==='personal'?500:(mode==='staff'&&ceoAllowed()?60000:4000);
      field.value=m.text;
      field.oninput=()=>{apply.disabled=!field.value.trim()||(ask&&(field.value.trim()===m.text.trim()||field.value.length>field.maxLength));};
      field.oninput();
    }
    sheet.fit=()=>{
      const v=window.visualViewport;
      if(!v)return;
      el.style.maxHeight=Math.max(140,v.height-18)+'px';
      el.style.bottom=Math.max(0,window.innerHeight-v.offsetTop-v.height)+'px';
    };
    el.oncancel=e=>{e.preventDefault();if(!sheet.busy)closeMayaSheet();};
    el.onclick=async e=>{
      e.stopPropagation();
      if(sheet.busy||sheet!==mayaSheet)return;
      const choice=e.target.closest('button')?.dataset.choice;
      if(choice==='cancel')return closeMayaSheet();
      if(choice!=='apply'||apply.disabled||!inMaya()||mayaBusy()||state.me!==sheet.viewer||state.chat.aiMode!==mode)return;
      if(m&&!state.chat.aiMessages.includes(m))return closeMayaSheet();
      if(ask){
        const text=field.value.trim();
        closeMayaSheet();
        return sendAiChatMessage(null,{m,text});
      }
      sheet.busy=true;
      el.querySelectorAll('button').forEach(b=>b.disabled=true);
      error.textContent='';
      try{
        if(copy){
          if(!await copyMayaText(field.value))throw Error('Не удалось скопировать. Выделите текст вручную.');
        }else{
          await changeMayaHistory(mode,clear?'clear':'delete',m);
        }
        if(mayaSheet!==sheet||sheet.viewer!==state.me||state.chat.aiMode!==mode)return;
        if(clear)resetMayaChat(mode);
        else if(!copy)removeMayaItem(m);
        closeMayaSheet();
        if(copy)showToast('Текст скопирован.');
        else {triggerHaptic('success');render();}
      }catch(err){
        if(mayaSheet!==sheet)return;
        error.textContent=err.message||'Проверьте подключение и повторите.';
        sheet.busy=false;
        el.querySelectorAll('button').forEach(b=>b.disabled=false);
      }
    };
    document.body.appendChild(el);
    el.showModal();sheet.fit();
    window.visualViewport?.addEventListener('resize',sheet.fit);
    window.visualViewport?.addEventListener('scroll',sheet.fit);
    if(field){field.focus();field.setSelectionRange(field.value.length,field.value.length);}
  }
  function mayaControl(key,btn){
    if(key==='clear')return openMayaSheet('clear');
    const m=state.chat.aiMessages[Number(btn.dataset.index)];
    if(!m||m.pending||!inMaya()||mayaSheet)return;
    if(key==='copy')return copyMayaText(m.text).then(ok=>{
      if(!inMaya()||!state.chat.aiMessages.includes(m))return;
      if(!ok)return showToast('Не удалось скопировать текст.',true);
      triggerHaptic('light');btn.innerHTML=mayaIcon('check');btn.setAttribute('aria-label','Скопировано');
      setTimeout(()=>{btn.innerHTML=mayaIcon('copy');btn.setAttribute('aria-label','Копировать');},1500);
    });
    if(key==='read')return readMaya(m);
    if(key==='edit'||key==='delete')openMayaSheet(key,m);
  }
  const holdArea=t=>t.closest?.('#club-chat-messages, .chat-subhead-title')&&!t.closest('button,a,input,textarea,select,dialog,#ceo-widget');
  document.addEventListener('pointerdown',e=>{
    cancelMayaHold();
    if(!e.isPrimary||e.button!==0||!inMaya()||!holdArea(e.target)||mayaBusy())return;
    const hold=mayaHold={x:e.clientX,y:e.clientY,viewer:state.me,mode:state.chat.aiMode};
    hold.timer=setTimeout(()=>{
      if(hold!==mayaHold)return;
      triggerHaptic('medium');openMayaSheet('clear');
    },650);
  },true);
  document.addEventListener('pointermove',e=>{
    if(mayaHold&&Math.hypot(e.clientX-mayaHold.x,e.clientY-mayaHold.y)>10)cancelMayaHold();
  },true);
  for(const name of ['pointerup','pointercancel','touchcancel','scroll'])
    document.addEventListener(name,cancelMayaHold,true);
  document.addEventListener('contextmenu',e=>{
    if(!inMaya()||!holdArea(e.target))return;
    e.preventDefault();
    if(e.pointerType!=='touch')openMayaSheet('clear');
  });
  function hideMayaTools(){
    cancelMayaHold();stopMayaVoice();
    if(!mayaSheet?.busy)closeMayaSheet();
  }
  window.addEventListener('pagehide',hideMayaTools);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)hideMayaTools();});


  let checkingShiftAdvice = false;
  async function checkShiftAdvice() {
    const chat = state.chat;
    const ready = () => !document.hidden && mayUseShiftChat() && state.me.consent_given &&
      state.activeTab === 'chat' && chat.aiMode === 'personal' && chat.aiLoadedMode === 'personal' &&
      !mayaSheet && !mayaHold && !chat.shiftRequest && !chat.sending && !chat.needsConsent && !chat.draft && !chat.aiError;
    if (checkingShiftAdvice || !ready()) return;
    const viewer = state.me;
    const previous = chat.aiMessages;
    const length = previous.length;
    checkingShiftAdvice = true;
    try {
      const res = await api('schedule', {mode:'master_chat', automatic:true, seen:chat.seenAdvice});
      if (!ready() || state.me !== viewer || chat.aiMessages !== previous || length !== previous.length ||
          !res.advice_key || res.advice_key === chat.seenAdvice || !res.reply) return;
      chat.seenAdvice = res.advice_key;
      chat.aiMessages.push({role:'bot', text:res.reply, date:res.date});
      chat.aiMessages = chat.aiMessages.slice(-30);
      chat.shiftContext = {date:res.date, record_id:Number(res.record_id)};
      render();
      scrollChatToBottom();
    } catch (err) {
      if (!state.me) render();
      else if (err.code === 'needs_consent' && state.me === viewer && ready()) {
        state.me.consent_given = false;
        askShiftMaya();
      }
    } finally { checkingShiftAdvice = false; }
  }

  // Poll only in an open personal conversation. Other screens receive the normal private push.
  window.setInterval(checkShiftAdvice, 45000);

  async function askShiftMaya(question = '', selected = null, editing=null) {
    const chat = state.chat;
    if (!mayUseShiftChat() || chat.aiMode !== 'personal' || chat.shiftRequest || chat.sending) return;
    const initial = !question;
    const viewer = state.me.staff_id;
    if (!state.me.consent_given) {
      Object.assign(chat, {needsConsent:true, aiMessages:[], aiLoading:false, aiError:'', sendError:''});
      render();
      return;
    }
    const context = selected || (!editing && chat.shiftContext) || {};
    const shiftClip=(!initial&&!editing&&!selected)?takeVoiceClip(question):null;
    const request = {mode:'master_chat', question};
    if (!initial && context.date && (selected || !/сегодня|завтра/i.test(question))) {
      request.date = context.date;
      if (context.record_id) request.record_id = context.record_id;
    }
    Object.assign(chat, {shiftRequest:request, aiLoading:initial, sending:!initial,
      needsConsent:false, aiError:'', sendError:''});
    if (initial) {
      chat.aiMessages = [];
      chat.shiftContext = null;
    } else {
      chat.aiMessages.push({role:'user', text:selected ? selected.label : question, id:'shift_'+newDevice(), pending:true});
      if(!editing) chat.draft = '';
    }
    render();
    // A queued scroll on the loading view can land after a fast first reply.
    if (!initial) scrollChatToBottom();
    const current = () => chat.shiftRequest === request && chat.aiMode === 'personal' &&
      mayUseShiftChat() && state.me.staff_id === viewer;
    try {
      const res = await api('schedule', request);
      if (!current()) return;
      if (!res.reply) throw new Error('Не удалось получить данные смены.');
      if(!initial) {
        chat.aiMessages[chat.aiMessages.length-1].pending=false;
        if(shiftClip)keepVoiceClip(chat.aiMessages[chat.aiMessages.length-1],shiftClip);
        if(editing)removeMayaItem(editing.m,editing.answer);
      }
      chat.aiMessages.push({role:'bot', text:res.reply, date:res.date,
        replyTo:initial?null:chat.aiMessages[chat.aiMessages.length-1].id,
        choices:Array.isArray(res.choices) ? res.choices : [],
        window_fill_offer:res.window_fill_offer || null});
      chat.aiMessages = chat.aiMessages.slice(-30);
      chat.shiftContext = {date:res.date, record_id:Number(res.record_id) || 0};
      if (res.advice_key) chat.seenAdvice = res.advice_key;
      chat.aiLoadedMode = 'personal';
    } catch (err) {
      if (!current()) {
        if (!state.me) render();
        return;
      }
      if (err.code === 'needs_consent') {
        state.me.consent_given = false;
        chat.needsConsent = true;
        chat.aiMessages = [];
        chat.shiftContext = null;
      } else if (initial) {
        chat.aiError = err.message;
      } else {
        chat.aiMessages.pop();
        chat.sendError = err.message;
        if (!selected && !editing) chat.draft = question;
      }
    } finally {
      if (chat.shiftRequest === request) {
        Object.assign(chat, {shiftRequest:null, aiLoading:false, sending:false});
        render();
        if (initial) {
          const box = document.getElementById('club-chat-messages');
          if (box) box.scrollTop = 0;
        } else scrollChatToBottom();
      }
    }
  }

  const adminFastHistory = new WeakMap();

  async function loadAiChatHistory(forceReload) {
    const mode = state.chat.aiMode || 'client';
    try {window.speechSynthesis?.getVoices();} catch(_){}
    if (mode === 'personal') return askShiftMaya();
    if (mode === 'staff' && !mayUseWorkChat()) return;
    if (!forceReload && state.chat.aiLoadedMode === mode && state.chat.aiMessages.length > 0 && !state.chat.aiError) {
      render();
      scrollChatToBottom();
      if(mode==='staff'){opsNext();opsTaskNext(true);}
      return;
    }
    const loadSeq = (state.chat._historySeq = (state.chat._historySeq || 0) + 1);
    state.chat.aiLoading = true;
    state.chat.aiError = '';
    render();
    try {
      const viewer=state.me, prev=state.chat.aiMessages, session=mode==='client' && currentSession();
      let res;
      if(mode==='staff'){
        const [old,fresh]=await Promise.all([
          api('chat_history',{mode}).catch(()=>({messages:[]})), growthCall('dialogue_history')]);
        if(fresh.pending && state.chat._historySeq === loadSeq && !state.chat.sending){
          await pollDialogue({pending:fresh.pending},viewer).catch(()=>{});
          Object.assign(fresh,await growthCall('dialogue_history'));
        }
        res={messages:[...(old.messages||[]),...(fresh.messages||[])],watch_active:fresh.watch_active,
          watches_active:fresh.watches_active};
      }else res=await api('chat_history',{mode});
      if (state.chat._historySeq !== loadSeq || state.chat.aiMode !== mode || !state.me || viewer!==state.me || prev!==state.chat.aiMessages || state.chat.sending) return;
      state.chat.aiMessages = Array.isArray(res.messages) ? res.messages : [];
      if (mode==='client' && res.admin_fast===true && Array.isArray(res.messages) && session && session===currentSession()) {
        adminFastHistory.set(res.messages,{viewer,session,loadSeq});
      }
      state.chat.aiLoadedMode = mode;
      state.chat.needsConsent = false;
      state.chat.aiLoading = false;
      render();
      if(mode==='staff'){
        opsWatchState(res.watch_active,true);
        opsTaskState(res.watches_active===true,true);
      }
      if(ceoCurrent(ceoCard))ceoReveal(ceoCard);
      else scrollChatToBottom();
    } catch (err) {
      if (state.chat._historySeq !== loadSeq || state.chat.aiMode !== mode || !state.me || state.chat.sending) return;
      state.chat.aiLoading = false;
      if (err && err.code === 'needs_consent') {
        state.chat.needsConsent = true;
        state.chat.aiError = '';
      } else {
        state.chat.aiError = (err && err.message) || 'Не удалось подключиться к AI-ассистенту.';
      }
      render();
    } finally {
      if (state.chat._historySeq === loadSeq && state.chat.aiLoading) {
        state.chat.aiLoading = false;
        if (state.authStatus === 'authed' && inMaya()) render();
      }
    }
  }

  async function acceptChatConsent() {
    state.chat.needsConsent = false;
    await bootstrapSession();
  }

  async function pollDialogue(res,viewer) {
    const until=Date.now()+175000;
    let step=0;
    if (res && res.thought) setMayaServerThought(res.thought);
    while(res.pending) {
      if(state.me!==viewer||state.chat.aiMode!=='staff'||!mayUseWorkChat())throw new Error('Откройте рабочий чат заново.');
      if(Date.now()>until)throw new Error('Ответ готовится дольше обычного. Открой чат ещё раз для проверки.');
      const waitMs = step < 8 ? 260 : step < 22 ? 420 : 650;
      step += 1;
      await new Promise(done=>setTimeout(done,waitMs));
      res=await growthCall('dialogue_status',{rid:res.pending,...ceoPythonFlags()});
      if (res && res.thought) setMayaServerThought(res.thought);
    }
    if(state.me===viewer&&ceoAllowed()&&!lockedAway)opsTaskState(res.watches_active);
    return res;
  }
  // A report belongs to one authenticated CEO reply. Never infer totals or actions
  // from prose, and never put a download URL, report or group in browser storage.
  const opsFormats = new Map([
    ['pdf', ['PDF', 'application/pdf', '%PDF-']],
    ['xlsx',['Excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'PK\x03\x04']],
    ['pptx',['PPTX', 'application/vnd.openxmlformats-officedocument.presentationml.presentation', 'PK\x03\x04']],
    ['png', ['PNG', 'image/png', '\x89PNG\r\n\x1a\n']],
  ]);
  const opsPlanLabel='Покажи план загрузки мастеров на 14 дней';
  const opsActive=()=>!guestDemo && inMaya() && ceoAllowed() && !state.modal && !mayaSheet;
  const opsId=r=>r && typeof r.id==='string' && /^[0-9a-f]{32}$/.test(r.id);
  const opsCount=n=>Number.isSafeInteger(n)&&n>=0;
  const opsGroup=row=>ceoPythonShell()&&typeof row?.code==='string'&&/^М[1-9]\d?$/.test(row.code)
    && opsCount(row.eligible_count)&&row.eligible_count>0;
  const opsRows=r=>Array.isArray(r.rows)?r.rows.filter(row=>row&&typeof row.name==='string'):[];
  const opsFiles=r=>[...opsFormats.keys()].filter(fmt=>Array.isArray(r.formats)&&r.formats.includes(fmt));
  function opsMarkup(r,index) {
    if(!opsId(r)||!ceoAllowed()||guestDemo||lockedAway)return '';
    const rows=opsRows(r);
    const canWatch=r.watch===true&&typeof r.active==='boolean';
    const bars=rows.map((row,i)=>{
      const pct=row.load_pct, min=row.free_minutes, n=row.eligible_count;
      const known=row.status!=='unknown'&&row.status!=='no_shifts'&&Number.isFinite(pct)&&pct>=0&&pct<=100;
      const free=known&&opsCount(min)?[min>=60?Math.floor(min/60)+' ч':'',min%60||min===0?min%60+' мин':''].filter(Boolean).join(' '):'';
      const label=known?pct.toLocaleString('ru-RU',{maximumFractionDigits:1})+'%':row.status==='no_shifts'?'Нет смен':'Нет данных';
      const info=opsCount(n)?'Кандидаты · '+n:'';
      const candidates=opsGroup(row)?'<button type="button" data-act="ceo-ops-group" data-row="'+i+
        '" aria-label="Показать кандидатов на возврат, '+esc(row.name)+', '+n+'">'+info+' <span aria-hidden="true">→</span></button>':
        info?'<span>'+info+'</span>':'';
      return '<div class="ops-person"><div class="mr-label"><span>'+esc(row.name)+'</span>'+
        '<span class="mr-badge'+(known&&row.needs_attention===true?' fall':'')+'">'+label+'</span></div>'+
        (known?'<span class="mr-track" aria-hidden="true"><i class="mr-now" style="width:'+pct+'%"></i></span>':'')+
        (free||candidates?'<div class="ops-facts">'+(free?'<span>Свободно '+free+'</span>':'')+candidates+'</div>':'')+'</div>';
    }).join('');
    const watch=canWatch?'<button type="button" class="ops-watch" data-act="ceo-ops-watch" role="switch" aria-checked="'+r.active+'">'+
      '<span>Каждый день в 09:00 МСК<small>Сводка в этом чате</small></span><i aria-hidden="true"></i></button>':'';
    const files=opsFiles(r).map(fmt=>'<button type="button" data-act="ceo-ops-export" data-format="'+fmt+
      '" aria-label="Сохранить отчёт в формате '+opsFormats.get(fmt)[0]+'">'+opsFormats.get(fmt)[0]+'</button>').join('');
    return '<section class="maya-report ceo-ops" data-report="'+r.id+'" data-index="'+index+'">'+
      '<h3>'+esc(r.title||'Отчёт MAYA')+'</h3><div class="mr-note">'+esc(r.subtitle)+'</div>'+
      bars+(rows.some(row=>opsCount(row.eligible_count))?'<p class="mr-note">Кандидаты на возврат подобраны по визитам. Доступность уведомлений проверяется отдельно.</p>':'')+
      watch+(files?'<div class="ops-files" role="group" aria-label="Сохранить отчёт">'+files+'</div>':'')+'</section>';
  }

  async function opsSave(data,fmt,current) {
    const [,mime,magic]=opsFormats.get(fmt);
    const content=data.content_base64;
    if(data.mime!==mime||typeof content!=='string'||!content.length||content.length>12*1024*1024)
      throw Error('Не удалось проверить файл отчёта.');
    const raw=atob(content);
    if(!raw.startsWith(magic))throw Error('Получен неверный формат файла.');
    const filename=typeof data.filename==='string'&&/^[a-zа-яё0-9_-][a-zа-яё0-9_ -]{0,95}\.[a-z]{3,4}$/i.test(data.filename)
      && data.filename.endsWith('.'+fmt)?data.filename:'MAYA.'+fmt;
    const blob=new Blob([Uint8Array.from(raw,c=>c.charCodeAt(0))],{type:mime});
    if(typeof File==='function'&&typeof navigator.share==='function'){
      const share={files:[new File([blob],filename,{type:mime})]};
      try{
        if(!navigator.canShare||navigator.canShare(share)){await navigator.share(share);return;}
      }catch(e){if(e.name==='AbortError')return;}
    }
    if(!current())return;
    const link=document.createElement('a');
    link.download=filename;
    const url=URL.createObjectURL(blob);
    try{
      link.href=url;
      document.body.appendChild(link);
      link.click();
    }finally{
      link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
  }

  const opsPending=new Set();
  // Only fetch after the morning job is due, with backoff while it is running.
  // Never replace the live transcript: private groups only exist on this device.
  let opsTimer=0,opsRoutine=null;
  const opsMorning=(m,day)=>m?.scheduled===true&&m.scheduled_day===day&&m.role==='bot'
    && /^a[a-f0-9]{32}$/.test(m.id)&&typeof m.text==='string'&&m.text.length>0;
  function opsWatchState(active,loaded=false){
    if(typeof active!=='boolean')return;
    const day=todayMoscowISO();
    const seen=state.chat.aiMessages.some(m=>opsMorning(m,day))||opsRoutine?.seen===day;
    opsRoutine={active,seen:seen?day:'',retryAt:Date.now()+(loaded?45000:15000),delay:45000};
    for(const item of state.chat.aiMessages)if(item.ceo_report?.watch===true)item.ceo_report.active=active;
    if(inMaya()&&ceoAllowed())document.querySelectorAll('#me-page-active .ops-watch')
      .forEach(el=>el.setAttribute('aria-checked',String(active)));
    opsNext();
  }
  function opsScheduleVisible(){
    return !guestDemo&&inMaya()&&ceoAllowed()&&grant&&financial&&grantSession===currentSession()
      &&!document.hidden&&state.chat.channel==='ai'&&state.chat.aiLoadedMode==='staff'&&!state.chat.needsConsent;
  }
  // Independent of the fixed 09:00 brief. Only append new text from the
  // authenticated CEO history. Keep unsaved guest groups and the draft intact.
  let opsTaskTimer=0,opsTaskJob=null;
  const opsTaskIds=messages=>new Set(messages.slice(-100).map(m=>m?.id).filter(Boolean));
  function opsTaskState(active,loaded=false){
    if(typeof active!=='boolean')return;
    clearTimeout(opsTaskTimer);
    if(!active){opsTaskJob=null;return;}
    if(loaded||!opsTaskJob||opsTaskJob.viewer!==state.me||opsTaskJob.session!==grantSession){
      opsTaskJob={viewer:state.me,session:grantSession,last:Date.now(),loading:false,
        known:opsTaskIds(state.chat.aiMessages)};
    }
    opsTaskNext();
  }
  function opsTaskNext(foreground=false){
    clearTimeout(opsTaskTimer);
    const job=opsTaskJob;
    const visible=()=>job===opsTaskJob&&job.viewer===state.me&&job.session===grantSession&&opsScheduleVisible();
    if(!job||job.loading||!visible())return;
    const wait=job.last+(foreground?10000:90000)-Date.now();
    if(wait>0){opsTaskTimer=setTimeout(opsTaskNext,wait);return;}
    const ready=()=>opsActive()&&!mayaBusy()&&!ceoCard&&!mayaRecording&&!opsPending.size
      &&(!mayaLiveSession||mayaLiveSession.closed)&&navigator.onLine!==false;
    if(!ready()||opsRoutine?.loading){opsTaskTimer=setTimeout(()=>opsTaskNext(true),15000);return;}
    const list=state.chat.aiMessages,seq=state.chat._historySeq,access=financial;
    job.loading=true;
    job.last=Date.now();
    growthCall('dialogue_history').then(data=>{
      if(!visible()||!ready()||list!==state.chat.aiMessages||seq!==state.chat._historySeq||
          access!==financial||!Array.isArray(data.messages)||typeof data.watches_active!=='boolean')return;
      // Deleting a turn can reveal older rows at the start of the server page.
      let first=data.messages.length;
      while(first&&!job.known.has(data.messages[first-1]?.id))first--;
      for(const m of data.messages.slice(first)){
        if(m?.role!=='bot'||m.scheduled===true||!Number.isSafeInteger(m.watch_task)||m.watch_task<=0||
            typeof m.id!=='string'||!/^a[a-f0-9]{32}$/.test(m.id)||typeof m.text!=='string'||!m.text.trim()||
            typeof m.scheduled_day!=='string'||!ceoWorkDateOK(m.scheduled_day)||list.some(row=>row.id===m.id))continue;
        opsAppend({id:m.id,role:'bot',text:m.text,watch_task:m.watch_task,scheduled_day:m.scheduled_day});
      }
      job.known=opsTaskIds(data.messages);
      if(!data.watches_active)opsTaskState(false);
    }).catch(()=>{}).finally(()=>{
      job.loading=false;
      if(job===opsTaskJob)opsTaskNext();
    });
  }
  function opsNext(){
    clearTimeout(opsTimer);
    const job=opsRoutine;
    if(!job?.active||job.loading||!opsScheduleVisible())return;
    const day=todayMoscowISO();
    const due=Date.parse(day+'T09:00:08+03:00')+(day===job.seen?86400000:0);
    const wait=Math.max(due,job.retryAt)-Date.now();
    if(wait>0){opsTimer=setTimeout(opsNext,wait);return;}
    const ready=()=>opsActive()&&!mayaBusy()&&!ceoCard&&!mayaRecording&&!opsPending.size
      &&(!mayaLiveSession||mayaLiveSession.closed)&&navigator.onLine!==false;
    if(!ready()){opsTimer=setTimeout(opsNext,15000);return;}
    const viewer=state.me,list=state.chat.aiMessages;
    job.loading=true;
    job.retryAt=Date.now()+job.delay;
    job.delay=Math.min(job.delay*2,3600000);
    growthCall('dialogue_history').then(data=>{
      if(job!==opsRoutine||viewer!==state.me||list!==state.chat.aiMessages||
          !opsScheduleVisible()||!ready()||day!==todayMoscowISO())return;
      const message=data.messages?.find(m=>opsMorning(m,day));
      if(message){
        if(!list.some(m=>m.id===message.id))opsAppend(message);
        job.seen=day;
      }
      if(data.watch_active!==job.active)opsWatchState(data.watch_active);
    }).catch(()=>{}).finally(()=>{
      job.loading=false;
      if(job===opsRoutine)opsNext();
    });
  }
  function opsAppend(message){
    const box=document.querySelector('#me-page-active #club-chat-messages');
    const bubbles=box?.querySelectorAll(':scope > .chat-bubble-wrap');
    const last=bubbles?.[bubbles.length-1];
    const i=state.chat.aiMessages.length;
    state.chat.aiMessages.push(message);
    if(!last){render();return;}
    const follow=box.scrollHeight-box.scrollTop-box.clientHeight<24&&!chatFingerDown&&Date.now()>chatTouchActiveUntil;
    last.insertAdjacentHTML('afterend',renderMayaBubble(message,i,false,true));
    if(follow){
      // Show the start of a long report, leaving the composer and its selection intact.
      const head=document.getElementById('club-chat-header');
      const top=last.nextElementSibling.getBoundingClientRect().top;
      box.__programmaticScrollUntil=Date.now()+240;
      const edge=head?head.getBoundingClientRect().bottom:box.getBoundingClientRect().top;
      box.scrollTop+=Math.max(0,top-edge-9);
      chatLastUserScrollY=box.scrollTop;
    }
    mayaJumpState(box);
  }
  async function opsClick(btn,act) {
    if(!opsActive()||mayaRecording||state.chat.needsConsent)return;
    if(mayaBusy())return showToast('Подожди, пока MAYA закончит ответ.');
    if(act==='ceo-ops-plan'){
      if(!btn.closest('#maya-quick-menu,.duo-prompt-grid'))return;
      return sendAiChatMessage(null,null,{operation:'dialogue_plan',text:opsPlanLabel,payload:{}});
    }
    const box=btn.closest('#club-chat-messages .ceo-ops');
    if(!box)return;
    const m=state.chat.aiMessages[Number(box.dataset.index)],r=m?.ceo_report,viewer=state.me;
    if(!opsId(r)||r.id!==box.dataset.report||!['assistant','bot'].includes(m.role))return;
    const current=()=>opsActive()&&viewer===state.me&&state.chat.aiMessages.includes(m)&&m.ceo_report===r;
    if(act==='ceo-ops-group'){
      const row=opsRows(r)[Number(btn.dataset.row)];
      if(!opsGroup(row))return;
      if(!ceoPythonEnabled())return showToast('Для этой выборки включи Python Sandbox в меню MAYA CEO.',true);
      return sendAiChatMessage(null,null,{operation:'dialogue_plan_group',text:'Кандидаты на возврат · '+row.name,
        payload:{report_id:r.id,staff_code:row.code,...ceoPythonFlags()}});
    }
    if(opsPending.has(act))return;
    opsPending.add(act);
    btn.disabled=true;
    btn.setAttribute('aria-busy','true');
    try{
      if(act==='ceo-ops-watch'&&r.watch===true&&typeof r.active==='boolean'){
        const enabled=!r.active;
        const res=await growthCall('report_watch',{report_id:r.id,enabled,confirm:true});
        if(viewer!==state.me||!ceoAllowed()||lockedAway||!state.chat.aiMessages.includes(m))return;
        if(res.active!==enabled)throw Error('Проверь состояние ежедневной сводки.');
        opsWatchState(enabled);
        if(!current())return;
        showToast(enabled?'Сводка включена на 09:00 МСК.':'Ежедневная сводка отключена.');
      }else if(act==='ceo-ops-export'&&opsFiles(r).includes(btn.dataset.format)){
        const format=btn.dataset.format;
        const data=await growthCall('report_export',{report_id:r.id,format});
        if(current()&&!document.hidden)await opsSave(data,format,current);
      }
    }catch(e){
      if(current())showToast(e.message||'Обнови отчёт и повтори попытку.',true);
    }finally{
      btn.disabled=false;
      btn.removeAttribute('aria-busy');
      opsPending.delete(act);
    }
  }

  function dialogueLinks(m,index) {
    if(!mayUseWorkChat()||state.chat.aiMode!=='staff')return '';
    const source=(m.sources||[]).filter(x=>/^https:\/\//i.test(x.url)).slice(0,6).map((x,i)=>
      '<a class="chat-action-btn md-source" target="_blank" rel="noopener noreferrer" href="'+esc(x.url)+'">'+
      esc((i+1)+'. '+x.title)+' ↗</a>').join('');
    const ask=m.search&&/^a[a-f0-9]{32}$/.test(m.id)?
      '<button type="button" class="chat-action-btn" data-act="dialogue-search" data-source="'+m.id+'">Подтвердить поиск →</button>':'';
    let ycCard='';
    if(m.yclients_action&&/^a[a-f0-9]{32}$/.test(m.id)){
      const ya=m.yclients_action;
      const bullets=(ya.bullets||[]).map(b=>'<li>'+esc(b)+'</li>').join('');
      ycCard='<div class="yc-confirm-card'+(ya.done?' is-done':'')+'">'+
        '<div class="yc-confirm-head"><span class="yc-confirm-badge">YCLIENTS API</span><strong>'+esc(ya.title||'Изменение в YCLIENTS')+'</strong></div>'+
        (bullets?'<ul class="yc-confirm-list">'+bullets+'</ul>':'')+
        (ya.done
          ? '<div class="yc-confirm-done">✓ Применено в YCLIENTS</div>'
          : '<button type="button" class="yc-confirm-btn" data-act="dialogue-yclients-confirm" data-source="'+m.id+'">Подтвердить в YCLIENTS →</button>')+
        '</div>';
    }
    let pushCard='';
    if(m.push_action&&/^a[a-f0-9]{32}$/.test(m.id)){
      const pa=m.push_action;
      const pBullets=(pa.bullets||[]).map(b=>'<li>'+esc(b)+'</li>').join('');
      const cnt=Number(pa.recipients_count||0);
      const btnLabel=cnt>0?('Отправить персональный Push ('+cnt+') →'):'Отправить персональный Push →';
      pushCard='<div class="yc-confirm-card'+(pa.done?' is-done':'')+'">'+
        '<div class="yc-confirm-head"><span class="yc-confirm-badge">PUSH · ИМЯ ГОСТЯ</span><strong>'+esc(pa.title||'Персональная Push-рассылка')+'</strong></div>'+
        (pBullets?'<ul class="yc-confirm-list">'+pBullets+'</ul>':'')+
        (pa.done
          ? '<div class="yc-confirm-done">Подтверждение обработано. Результат — в ответе MAYA.</div>'
          : '<button type="button" class="yc-confirm-btn" data-act="dialogue-push-confirm" data-source="'+m.id+'">'+esc(btnLabel)+'</button>')+
        '</div>';
    }
    const payroll=ceoAllowed()&&/^a[a-f0-9]{32}$/.test(m.id)&&/^20\d\d-\d\d-\d\d$/.test(m.payroll_day||'')?
      '<button type="button" class="chat-action-btn" data-act="payroll-recheck" data-source="'+m.id+'">Сверить начисления ещё раз →</button>':'';
    const voiceBrief=m.voice_briefing?
      '<button type="button" class="chat-action-btn" data-act="maya-read" data-index="'+index+'">'+(mayaVoice?.m===m?'■ Остановить брифинг':'▶ Слушать брифинг голосом')+'</button>':'';
    return opsMarkup(m.ceo_report,index)+voiceBrief+payroll+source+ask+ycCard+pushCard;
  }
  // Directory requests are first-party, ephemeral, and never appended to the model's history.
  const ceoQueryText = s => String(s||'').toLowerCase().replace(/ё/g,'е').replace(/\s+/g,' ')
    .trim().replace(/^(?:майя|maya)[, ]+/,'').replace(/[,.!?… ]+$/,'').replace(/,? пожалуйста$/,'');
  // Typed guest lookups stay on our own server. Free questions, including
  // references to previous groups and time periods, belong to the CEO agent.
  function ceoDirectoryRequest(text,messages) {
    const q=ceoQueryText(text);
    if(!ceoCard && /^(?:дальше|следующая страница|следующую страницу|покажи следующую страницу)$/.test(q)){
      const m=messages.at(-1),list=m?.directory;
      if(m?.temporary&&list&&m.localRequest){
        if(!list.more)return {note:'Это конец списка. Всего гостей — '+list.total+'.'};
        const page=Number(list.page)+1;
        return {...m.localRequest,page,...(list.return_group?{return_group:page}:{})};
      }
    }
    if(/^(?:19|20)\d{2}$/.test(q))return null;
    if(/\b(?:найм|наня|приня|оформ|увол|восстанов|удал|добав|созд|измен|поменя|обнов|настро|заполн|впиш|постав|переимен|запиш|запис|отмен|yclients|сотрудник|филиал|компан)/i.test(q))return null;
    const plain=q.replace(/\b(?:20\d\d-\d\d-\d\d|\d{1,2}-\d{1,2}-(?:19|20)\d\d|\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)\b/g,' ').trim();
    const singlePhone=/^(?:(?:найди|проверь|покажи|пробей|ищи|поищи)(?: мне)?(?: клиента?| гостя| гость| телефон| номер| по номеру| по телефону)?[\s:№—–-]*)?(?:\+?[78][ ()-]*)?(?:\d[ ()-]*){9}\d$/.test(plain);
    const tail=/^(?:(?:(?:найди|проверь|покажи)(?: мне)? )?(?:клиента?|гостя|гость|телефон|номер)(?: по (?:номеру|телефону))?|(?:найди )?(?:по )?(?:последни[ехм] (?:4 |четыре )?цифр[ыам]*(?: телефона| номера)?|номеру(?: телефона)?|телефону))?[\s:№-]*\d{4}$/.test(q);
    const named=/^(?:найди|покажи|проверь|поищи)(?: мне)? (?:клиента|гостя) [«"“„][^»"”“]{1,100}[»"”“]$/.test(q);
    return (singlePhone||tail||named) ? {mode:'maya_clients',inline:true,private_search:true,question:text,page:1} : null;
  }
  // Only pass a fixed, non-actionable set of fields to the owner directory.
  // A model reply can never supply a URL, an operation, an identity or a grant.
  const ceoRecount='Число гостей в списке не совпало с расчётом. Повтори запрос, чтобы пересчитать группу.';
  function ceoCohortRequest(d,text){
    if(d.private_search===true)return {mode:'maya_clients',inline:true,private_search:true,question:text,page:1};
    const request={mode:'maya_clients',inline:true,page:1,
      context_status:d.context_status,context_staff:d.context_staff,context_rank:d.context_rank===true,context_count:d.context_count};
    if(d.cohort!==true)return {...request,question:text};
    if(d.selection_size!==undefined){
      if(!Number.isSafeInteger(d.selection_size)||d.selection_size<0)throw new Error(ceoRecount);
      request.selection_size=d.selection_size;
    }
    const cf=d.context_filters||{};
    const nextFilters={min_days:cf.min_days||0,relation:cf.relation||'any'};
    if(Object.prototype.hasOwnProperty.call(cf,'sandbox_token')){
      // Never downgrade a private selection to a request for the entire directory.
      if(!ceoPythonEnabled()||typeof cf.sandbox_token!=='string'||!/^[0-9a-f]{24}$/.test(cf.sandbox_token)){
        throw new Error('Выборка недоступна. Повтори расчёт в приложении в режиме MAYA CEO.');
      }
      nextFilters.sandbox_token=cf.sandbox_token;
    }
    for(const k of ['max_days','min_visits','max_visits','min_spent','switched_to','app_consented','exclude_booked','exclude_called','exclude_pasted','only_called']){
      if(Number.isInteger(cf[k])&&cf[k]>0)nextFilters[k]=cf[k];
    }
    return {...request,cohort:true,context_filters:nextFilters,top_visits:d.top_visits||0,...(d.return_group===1?{return_group:1}:{})};
  }
  function ceoPageMatches(d,request,expected){
    if(!d||d.total!==expected||!Array.isArray(d.items))return false;
    if(request.export_all)return d.items.length===expected;
    const page=request.return_group||request.page||1;
    if(d.page!==page||!Number.isSafeInteger(d.page_size)||d.page_size<=0)return false;
    const remaining=expected-(page-1)*d.page_size;
    return remaining>=0&&d.items.length===Math.min(remaining,d.page_size);
  }
  function ceoInvalidateSelection(m){
    Object.assign(m,{text:ceoRecount,summary:'',directory:null,localRequest:null,filters:null});
  }
  async function ceoReadGuests(request) {
    if(request.note)return {reply:request.note};
    if(request.context_filters?.sandbox_token){
      if(!ceoPythonEnabled())throw new Error('Для этой выборки включи Python Sandbox в меню MAYA CEO.');
      request={...request,...ceoPythonFlags()};
    }
    // Keep the server's original count locally on every page and export. Only
    // the actual selected directory may be rendered, copied or read aloud.
    const {selection_size,...payload}=request;
    const res=await api('report',payload);
    if(selection_size!==undefined&&!ceoPageMatches(res.directory,request,selection_size)){
      return {reply:ceoRecount,selectionMismatch:true};
    }
    if(request.mode!=='clients')return res;
    const staff=STAFF_CATALOG.find(x=>x.id===res.staff_id);
    const head=(staff?.name||'Весь салон')+' · '+(guestStatuses[res.status||request.status]||'Гости');
    return {reply:head+'\n'+(res.total?'Найдено гостей — '+res.total+'.':'Совпадений нет. Уточни имя или последние 4 цифры телефона.'),
      directory:{...res,status:res.status||request.status,page:res.page||request.page||1,page_size:res.page_size||15,staff_id:res.staff_id||request.staff_id},
      total:res.total,staff_id:request.staff_id};
  }
  // Owner-only review of one YCLIENTS group. No recipient IDs or messaging actions.
  const tenNames = {whatsapp:'WhatsApp',telegram:'Telegram',max:'MAX'};
  function tenNote(channel,review,n) {
    if(channel==='max')return 'Для MAX согласия пока не собираются. Рассылка недоступна.';
    const count=review[channel];
    if(!Number.isInteger(count)||count<0||count>n)return 'Не удалось проверить согласия. Отправка отключена.';
    return count ? tenNames[channel]+' · Подтверждено согласий — '+count+'. Рекламная отправка в MAYA не подключена.' :
      'В этой группе нет подтверждённых согласий на рекламу в '+tenNames[channel]+'.';
  }
  function tenPanel(data,channel='whatsapp',index=null) {
    if(!mayUseWorkChat()||lockedAway||data.status!=='lost'||!data.total)return '';
    const review=data.return_group, n=data.items.length, total=Math.ceil(data.total/10);
    const button=(key,label,extra='')=>'<button type="button" data-ten="'+key+'"'+
      (index===null?'':' data-act="ceo-ten" data-index="'+index+'"')+extra+'>'+label+'</button>';
    if(!review)return '<div class="return-ten ten-entry"><span>Проверить согласия<small>Групп по 10 · '+total+'</small></span>'+button('open','По 10',' class="ten-open" aria-label="Разделить по 10 и проверить согласия"')+'</div>';
    const page=Number(review.number);
    const options=Array.from({length:total},(_,k)=>'<option value="'+(k+1)+'"'+(page===k+1?' selected':'')+'>Группа '+(k+1)+' из '+total+'</option>').join('');
    const channels=Object.entries(tenNames).map(([key,label])=>{
      const value=review[key], known=key!=='max'&&Number.isInteger(value)&&value>=0&&value<=n;
      return button(key,label+'<strong>'+(known?value+' из '+n:'Нет данных')+'</strong>',' aria-pressed="'+(channel===key)+'"');
    }).join('');
    return '<div class="return-ten"><div class="ten-pager">'+
      button('prev','←',' aria-label="Предыдущая группа"'+(page===1?' disabled':''))+
      '<select aria-label="Выбрать группу" data-ten="group"'+(index===null?'':' data-index="'+index+'"')+'>'+options+'</select>'+
      button('next','→',' aria-label="Следующая группа"'+(page===total?' disabled':''))+'</div>'+
      '<div class="ten-head"><span>Согласия на рекламу</span>'+button('close','Весь список')+'</div>'+
      '<div class="ten-channels">'+channels+'</div>'+
      '<div class="ten-note" role="status">'+esc(tenNote(channel,review,n))+'</div>'+
      '<details class="ten-qr"><summary>QR для добровольной подписки</summary>'+
      (window.ClubQR?.toSVG(APP_URL+'?offers=reception',{size:206,margin:4,dark:'#151515',light:'#fff'})||'Не удалось загрузить QR-код.')+
      '<small>Покажи код на стойке. Гость сам выбирает каналы в разделе «Согласия».</small></details></div>';
  }
  function tenAction(el,d,changeChannel,loadGroup) {
    if(!el?.isConnected||!mayUseWorkChat()||lockedAway||gate||d?.status!=='lost')return;
    const key=el.dataset.ten, review=d.return_group;
    if(key==='open')return loadGroup(1);
    if(!review)return;
    if(Object.prototype.hasOwnProperty.call(tenNames,key)){
      const panel=el.closest('.return-ten');
      panel.querySelectorAll('.ten-channels button').forEach(btn=>btn.setAttribute('aria-pressed',String(el===btn)));
      panel.querySelector('.ten-note').textContent=tenNote(key,review,d.items.length);
      return changeChannel(key);
    }
    if(key==='close')return loadGroup(0);
    const to=key==='group'?Number(el.value):review.number+(key==='next'?1:key==='prev'?-1:0);
    if(Number.isInteger(to)&&to>0&&to<=review.total&&to!==review.number)return loadGroup(to);
  }
  function ceoTenAction(el) {
    const index=Number(el.dataset.index), m=state.chat.aiMessages[index];
    if(!ceoAllowed()||state.modal||!inMaya()||mayaBusy()||!m?.temporary||!m?.localRequest||m.loadingPage||
      !el.closest('#club-chat-messages .maya-directory[data-list-index="'+index+'"]')||el.closest('.page-outgoing-pane'))return;
    return tenAction(el,m.directory,key=>{m.tenChannel=key;},to=>ceoGuestPage(el,to));
  }


  function formatFullGuestListForCopy(items, hasStaffFilter) {
    return items.map((g, idx) => {
      const visits = Number(hasStaffFilter ? g.count : g.visits) || 0;
      const ph = g.phone || (g.tail ? '•• ' + g.tail : 'без номера');
      const masterPart = g.usual ? ' · ' + g.usual : (g.last_master ? ' · ' + g.last_master : '');
      const absentPart = g.days != null ? ' · ' + g.days + ' дн. без визита' : '';
      return (idx + 1) + '. ' + (g.name || 'Без имени') + ' — ' + ph + ' (' + visits + ' виз.' + masterPart + absentPart + ')';
    }).join('\n');
  }

  function fallbackCopyExecCommand(text) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;top:0;left:-9999px;opacity:0;';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      ta.setSelectionRange(0, text.length);
      const ok = document.execCommand('copy');
      ta.remove();
      return Boolean(ok);
    } catch (_) {
      return false;
    }
  }

  function copyGuestListWithGesture(btn, totalCount, hasStaffFilter, syncItems, fetchAllItems) {
    if (!btn || btn.disabled) return;
    const origLabel = btn.textContent;
    const finishOk = (cnt) => {
      try { if (window.__nativeHaptic) window.__nativeHaptic('medium'); } catch (_) {}
      const nStr = fmtMoney(cnt);
      btn.textContent = '✓ Скопировано (' + nStr + ')';
      showToast('Весь список (' + nStr + ') с номерами скопирован.');
      setTimeout(() => {
        if (btn.isConnected) {
          btn.disabled = false;
          btn.textContent = origLabel;
        }
      }, 2200);
    };
    const finishErr = (msg) => {
      if (btn.isConnected) {
        btn.disabled = false;
        btn.textContent = origLabel;
      }
      showToast(msg || 'Не удалось скопировать весь список.', true);
    };

    if (Array.isArray(syncItems) && syncItems.length >= totalCount && syncItems.length > 0) {
      btn.disabled = true;
      const txt = formatFullGuestListForCopy(syncItems, hasStaffFilter);
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(txt).then(() => finishOk(syncItems.length)).catch(() => {
          if (fallbackCopyExecCommand(txt)) finishOk(syncItems.length);
          else finishErr();
        });
      } else if (fallbackCopyExecCommand(txt)) {
        finishOk(syncItems.length);
      } else {
        finishErr();
      }
      return;
    }

    btn.disabled = true;
    btn.textContent = 'Собираю все ' + fmtMoney(totalCount) + '…';

    let loadedCount = 0;
    let loadedText = '';
    const textPromise = Promise.resolve().then(fetchAllItems).then((allItems) => {
      if (!Array.isArray(allItems) || !allItems.length) throw new Error('Список пуст.');
      loadedCount = allItems.length;
      loadedText = formatFullGuestListForCopy(allItems, hasStaffFilter);
      return loadedText;
    });

    if (typeof window.ClipboardItem === 'function' && navigator.clipboard && typeof navigator.clipboard.write === 'function') {
      const item = new window.ClipboardItem({
        'text/plain': textPromise.then((t) => new Blob([t], { type: 'text/plain' })),
      });
      navigator.clipboard.write([item]).then(() => finishOk(loadedCount || totalCount)).catch(async () => {
        try {
          const t = loadedText || await textPromise;
          if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(t);
            finishOk(loadedCount || totalCount);
          } else if (fallbackCopyExecCommand(t)) {
            finishOk(loadedCount || totalCount);
          } else {
            finishErr();
          }
        } catch (err) {
          finishErr(err && err.message);
        }
      });
      return;
    }

    textPromise.then(async (t) => {
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(t);
          finishOk(loadedCount || totalCount);
        } else if (fallbackCopyExecCommand(t)) {
          finishOk(loadedCount || totalCount);
        } else {
          finishErr();
        }
      } catch (_) {
        if (fallbackCopyExecCommand(t)) finishOk(loadedCount || totalCount);
        else finishErr();
      }
    }).catch((err) => finishErr(err && err.message));
  }

  function ceoGuestCard(m,i) {
    const d=m.directory;
    if(!d||!m.temporary||!ceoAllowed()||lockedAway||!Array.isArray(d.items))return '';
    const from=(d.page-1)*d.page_size;
    const title=guestStatuses[d.status]||'Гости';
    const labelled=d.status==='all'?'Гости':title;
    const group=d.staff_name||STAFF_CATALOG.find(x=>x.id===d.staff_id)?.name||'Весь салон';
    const hint=d.status==='lost'&&d.limit?'Без визита от '+d.limit+' дней, нет новой записи':
      d.status==='risk'&&d.limit?'Без визита от '+Math.floor(d.limit/2)+' до '+(d.limit-1)+' дней, нет новой записи':'';
    const info=[];
    if(hint)info.push(hint);
    const f=m.filters||m.localRequest;
    if(d.staff_id&&f?.relation==='primary')info.push('Основной мастер · от двух визитов и больше половины всех посещений');
    if(d.staff_id&&f?.relation==='last')info.push('Последний визит у этого мастера');
    if(f?.min_days&&f.min_days!==d.limit)info.push('Без визита от '+f.min_days+' дн.');
    if(f?.max_days)info.push('Были за последние '+f.max_days+' дн.');
    if(f?.min_visits)info.push('Визитов от '+f.min_visits+(f?.max_visits?' до '+f.max_visits:''));
    else if(f?.max_visits)info.push('Визитов до '+f.max_visits);
    if(f?.min_spent)info.push('Сумма услуг от '+fmtMoney(f.min_spent)+' ₽');
    if(f?.switched_to){
      const swName=STAFF_CATALOG.find(x=>x.id===Number(f.switched_to))?.name;
      if(swName)info.push('Перешли к мастеру · '+swName);
    }
    if(f?.since_days)info.push('Вошли в группу за последние '+f.since_days+' дн.');
    if(f?.exclude_called||f?.exclude_pasted)info.push('Исключены уже обзвоненные гости');
    else if(f?.only_called)info.push('Только отмеченные как обзвоненные');
    if(d.cohort_total)info.push('Самые частые из '+d.cohort_total+' гостей');
    else if(f?.scope)info.push('Среди '+f.scope.top_visits+' самых частых гостей');
    else if(d.suggest_top)info.push('Отдельный список из '+d.suggest_top+' не подтверждён. Здесь вся группа.');
    else if(m.text.includes('Отдельная выборка'))info.push('Указанное ранее количество не подтвердилось.');
    if(!d.total)info.push('Совпадений нет. Уточни имя, группу или мастера.');
    else if(!d.items.length)info.push('Список изменился. Вернись на предыдущую страницу.');
    const hasPhones=d.items.some(g=>Boolean(g.phone));
    const rows=d.items.map((g,k)=>{
      const visits=Number(d.staff_id?g.count:g.visits)||0;
      const usual=g.usual?'Чаще у мастера · '+g.usual+(g.usual_count?' · '+g.usual_count+' виз.':''):'';
      const last=g.last?'Последний визит · '+fmtDateHuman(g.last):'Без визитов';
      const master=d.staff_id&&g.visits?'В салоне · '+g.visits+' виз.':usual||g.last_master&&'Последний мастер · '+g.last_master;
      return '<details class="mg-row"><summary><span class="mg-number">'+(from+k+1)+'</span><span><strong>'+esc(g.name||'Без имени')+'</strong>'+
        (g.phone?'<small class="mg-phone">'+esc(g.phone)+'</small>':'')+
        (master?'<small>'+esc(master)+'</small>':'')+'<small>'+esc(g.days!=null?g.days+' дн. без визита':last)+'</small></span>'+
        '<span class="mg-visits">'+visits+'<small>виз.</small></span></summary>'+
        guestItem(g,d.staff_id)+'</details>';
    }).join('');
    const pageBtn=(step,label)=>'<button type="button" class="ceo-alt" data-act="ceo-directory-page" data-index="'+i+'" data-step="'+step+'"'+(m.loadingPage?' disabled':'')+'>'+label+'</button>';
    const copyTotalLabel=fmtMoney(Number(d.total)||d.items.length);
    const copyListBtn=((hasPhones||m.localRequest?.context_filters?.sandbox_token)&&d.items.length)?'<div class="mg-pager"><button type="button" class="ceo-alt" data-act="ceo-copy-phones" data-index="'+i+'">Скопировать весь список ('+esc(copyTotalLabel)+')</button></div>':'';
    return '<section class="maya-directory" data-list-index="'+i+'" aria-label="Гости из YCLIENTS">'+
      (m.summary?'<div class="mg-description mg-answer">'+esc(m.summary)+'</div>':'')+
      '<div class="mg-title"><strong>'+esc(labelled)+'</strong><b>'+esc(String(d.total))+'</b></div>'+
      '<div class="mg-sub">'+esc(group)+(d.asof?' · '+esc(d.asof)+' МСК':'')+'</div>'+
      info.map(line=>'<div class="mg-description">'+esc(line)+'</div>').join('')+
      (m.pageError?'<div role="alert">'+esc(m.pageError)+'</div>':'')+
      tenPanel(d,m.tenChannel,i)+
      (!d.return_group&&d.suggest_top&&!m.localRequest?.context_filters?.sandbox_token?'<div class="mg-pager">'+pageBtn(0,'Показать '+Number(d.suggest_top)+' самых частых')+'</div>':'')+
      (rows?'<div class="mg-info"><span>'+(d.rank?'По визитам':'Гости')+'</span><span>'+(from+1)+'–'+(from+d.items.length)+' из '+Number(d.total)+'</span></div>'+rows+copyListBtn:'')+
      (!d.return_group&&(d.more||d.page>1)?'<div class="mg-pager">'+(d.page>1?pageBtn(-1,'← Назад'):'')+(d.more?pageBtn(1,'Дальше →'):'')+'</div>':'')+
      '<small class="mg-notice">YCLIENTS · Список не сохраняется в истории чата.</small></section>';
  }
  async function ceoGuestPage(btn,groupPage=null){
    if(mayaBusy()||!btn.closest('.maya-directory'))return;
    const m=state.chat.aiMessages[Number(btn.dataset.index)], viewer=state.me, step=Number(btn.dataset.step);
    if(!m?.directory||!m.localRequest||m.loadingPage||!m.temporary)return;
    let request={...m.localRequest};
    if(groupPage!==null){
      request.page=groupPage||1;
      if(groupPage)request.return_group=groupPage;
      else delete request.return_group;
    }else{
      if(m.directory.return_group||!(step===0?m.directory.suggest_top:step===1?m.directory.more:step===-1&&m.directory.page>1))return;
      request.page=step===0?1:m.directory.page+step;
      if(step===0)request.top_visits=m.directory.suggest_top;
    }
    m.loadingPage=true;m.pageError='';
    const valid=()=>inMaya()&&ceoAllowed()&&!lockedAway&&viewer===state.me&&state.chat.aiMessages.includes(m);
    btn.closest('.maya-directory').querySelectorAll('button,select').forEach(el=>{el.disabled=true;});
    try{
      const res=await ceoReadGuests(request);
      if(valid()&&res.selectionMismatch){ceoInvalidateSelection(m);return;}
      if(valid()&&groupPage&&res.directory?.total&&!res.directory?.return_group)throw new Error('group unavailable');
      if(valid()&&res.directory){
        const same=request.top_visits===m.localRequest.top_visits&&res.directory.total===m.directory.total;
        const summary=same?m.summary:'';
        Object.assign(m,{text:summary?summary+'\n'+res.reply:res.reply,summary,directory:res.directory,localRequest:request,filters:res.filters});
      }
      else if(valid())m.pageError='Не удалось получить страницу.';
    }catch(_){if(valid())m.pageError='Не удалось загрузить гостей. Попробуй ещё раз.';}
    finally{
      m.loadingPage=false;
      if(valid()){
        render();
        requestAnimationFrame(()=>{
          const el=document.querySelector('#club-chat-messages .maya-directory[data-list-index="'+state.chat.aiMessages.indexOf(m)+'"]');
          const box=el?.closest('.chat-messages'),head=document.getElementById('club-chat-header');
          if(box&&head)box.scrollTop+=el.closest('.chat-bubble').getBoundingClientRect().top-head.getBoundingClientRect().bottom-8;
        });
      }
    }
  }
  async function ceoGuestForm(c,search){
    if(!ceoActive('directory')||mayaBusy()||c.busy)return;
    const request={...c.filters,search,mode:'clients',page:1};
    c.busy=true;
    const valid=()=>ceoCurrent(c)&&!state.modal;
    try{
      const res=await ceoReadGuests(request);
      if(!valid())return;
      ceoClose();
      state.chat.aiMessages.push({id:'bot_'+Date.now(),temporary:true,role:'bot',text:res.reply,directory:res.directory,localRequest:request});
      render();
      scrollChatToBottom();
      ceoAlignReply();
    }catch(_){
      const note=document.getElementById('ceo-search-note');
      if(valid()&&note)note.textContent='Не удалось сверить данные с YCLIENTS. Попробуй ещё раз.';
    }finally{c.busy=false;}
  }
  function ceoAlignReply(){
    const report=document.querySelector('#club-chat-messages .chat-bubble-wrap:last-of-type :is(.maya-report,.maya-directory)');
    if(report)requestAnimationFrame(()=>{
      if(!report.isConnected)return;
      const box=report.closest('.chat-messages'), bubble=report.closest('.chat-bubble');
      const head=document.getElementById('club-chat-header');
      if(!box||!head||!bubble)return;
      const delta=bubble.getBoundingClientRect().top-head.getBoundingClientRect().bottom-9;
      if(delta<0){box.scrollTop+=delta; chatLastUserScrollY=box.scrollTop;mayaJumpState(box);}
    });
  }

  // Explicit navigation is separate from natural-language requests. Keep the
  // same role checks and the same forms as taps in the owner's menu.
  function ceoChatTool(text){
    const q=ceoQueryText(text);
    if(!q.startsWith('открой '))return null;
    const key=q.slice(7);
    const item=ceoTools().find(t=>ceoQueryText(t.label)===key);
    const aliases=new Map([['меню','tools'],['кабинет руководителя','tools'],
      ['базу','directory'],['базу гостей','directory'],['базу клиентов','directory'],
      ['рекламу','performance'],['защиту','security'],['уведомления','notifications']]);
    const tool=item?.id||aliases.get(key);
    return tool?{tool,text}:null;
  }

  function adminWaitCard(text) {
    const action=/запис|запиш|визит|при[её]м|подтвер|отмен|перен[ео]|брон|замен|поменя|измени|оставь|поставь|сдвин|подходи|выбир|соглас|возьму|заберу|мо[йяиюеё]|(?:^|\s)(?:да|нет|ок|давай|беру|меня|готов[а]?)(?=\s|[,.!?]|$)/iu;
    const info=/(?:^|[^а-яё])(?:график|расписани|цен[ауые]|прайс|стоимост|сколько стоит|кто (?:из мастеров )?работает|когда работ|во сколько работ)/iu;
    const slots=/(?:^|\s)(?:окн[аоуе]|окош|свободн|мест[ао])/iu.test(text) &&
      /(?:^\s*(?:окна|окошки|свободн)|каки|когда|покаж|подскаж|есть|доступн|найд|\?)/iu.test(text);
    const booking=(info.test(text) || slots) && !action.test(text);
    const title=booking ? 'Пока я проверяю, можете посмотреть услуги и свободное время.' :
      'Я ещё проверяю. Повторять запрос не нужно. Ваши записи можно посмотреть здесь.';
    const button=renderChatActionBtn(booking ? {action:{type:'open_booking',label:'Услуги и время →'}} : {widget:'mybookings'});
    return '<div class="chat-bubble-wrap admin" data-admin-wait><div class="chat-bubble">' +
      '<span role="status">'+title+'</span><div>'+button+'</div></div></div>';
  }

  // Only the pending text turn owns this hint. Never append it to history or restart the request.
  async function adminTextRequest(payload,started,turns) {
    const history=adminFastHistory.get(turns), pending=turns[turns.length-1];
    const current=()=>history && history.viewer===state.me && history.session===currentSession() &&
      history.loadSeq===state.chat._historySeq && state.chat.aiMessages===turns && turns[turns.length-1]===pending &&
      pending?.pending && state.chat.sending && state.chat.channel==='ai' && state.chat.aiMode==='client' &&
      state.chat.aiLoadedMode==='client' && !state.chat.needsConsent && !state.chat.aiLoading &&
      inMaya() && !document.hidden && hiddenAt===null && !state.modal && !mayaSheet && !mayaRecording &&
      (!mayaLiveSession || mayaLiveSession.closed);
    if (!current()) return api('chat',payload);
    function mark(name) {
      try { performance.mark('maya.admin.'+name,{detail:{elapsedMs:Math.round(performance.now()-started)}}); } catch (_) {}
    }
    const timer=setTimeout(()=>{
      if (!current()) return;
      const box=document.querySelector('#me-page-active #club-chat-messages');
      const dots=box?.querySelector('.is-typing-wrap');
      if (!dots) return;
      const pinned=!chatFingerDown && box.scrollHeight-box.clientHeight-box.scrollTop<36;
      const html=adminWaitCard(payload.message);
      history.wait=()=>current() ? html : '';
      dots.outerHTML=html;
      if (pinned) {
        box.__programmaticScrollUntil=Date.now()+120;
        box.scrollTop=box.scrollHeight;
        chatLastUserScrollY=box.scrollTop;
      }
      mark('wait');
    },Math.max(0,4100-(performance.now()-started)));
    function dismiss() {
      clearTimeout(timer);
      if (history.wait) {
        delete history.wait;
        if (state.chat.aiMessages===turns) document.querySelector('#me-page-active [data-admin-wait]')?.remove();
      }
      document.removeEventListener('visibilitychange',dismiss);
      window.removeEventListener('pagehide',dismiss);
    }
    document.addEventListener('visibilitychange',dismiss);
    window.addEventListener('pagehide',dismiss);
    try {
      const result=await api('chat',payload);
      mark('complete');
      return result;
    } finally { dismiss(); }
  }

  async function sendAiChatMessage(searchItem=null,editing=null,reportCommand=null,started=null) {
    if (guestDemo) return explainPreview('В режиме просмотра сообщения не отправляются.');
    if (mayaSheet) return;
    if(reportCommand&&(!opsActive()||!['dialogue_plan','dialogue_plan_group','payroll_recheck'].includes(reportCommand.operation)))return;
    if(reportCommand?.operation==='payroll_recheck'){
      const m=reportCommand.source;
      if(state.chat.aiMode!=='staff'||!state.chat.aiMessages.includes(m)||!/^20\d\d-\d\d-\d\d$/.test(m?.payroll_day||''))return;
      const message='Сверь ведомость за '+m.payroll_day.split('-').reverse().join('.');
      reportCommand={operation:'dialogue',text:message,payload:{message}};
    }
    if (state.chat.aiLoading) {
      if (state.chat.shiftRequest || state.chat.sending) return;
      state.chat._historySeq = (state.chat._historySeq || 0) + 1;
      state.chat.aiLoading = false;
    }
    if(editing){
      const messages=state.chat.aiMessages;
      const index=messages.indexOf(editing.m);
      if(index<0||editing.m.role!=='user')return;
      const next=messages[index+1];
      // Never infer the identity of an old, unpaired answer from its position or text.
      if(next?.role==='bot' && ((editing.m.id&&next.replyTo===editing.m.id) ||
          (/^q[a-f0-9]{32}$/.test(editing.m.id)&&next.id==='a'+editing.m.id.slice(1))))editing.answer=next;
    }
    const isYcConfirm=Boolean(searchItem?.__ycConfirm&&searchItem?.m?.yclients_action&&!searchItem.m.yclients_action.done&&state.chat.aiMessages.includes(searchItem.m));
    const ycItem=isYcConfirm?searchItem.m:null;
    const isPushConfirm=Boolean(!isYcConfirm&&searchItem?.__pushConfirm&&searchItem?.m?.push_action&&!searchItem.m.push_action.done&&state.chat.aiMessages.includes(searchItem.m));
    const pushItem=isPushConfirm?searchItem.m:null;
    const source=(!isYcConfirm&&!isPushConfirm&&searchItem?.search&&state.chat.aiMessages.includes(searchItem))?searchItem:null;
    const text=reportCommand?reportCommand.text:ycItem?'Подтверждаю в YCLIENTS · '+(ycItem.yclients_action.title||'изменение'):pushItem?'Подтверждаю…':source?'Поиск · '+source.search:editing?editing.text:(state.chat.draft||'').trim();
    if((source||ycItem||pushItem)&&(!mayUseWorkChat()||state.chat.aiMode!=='staff'))return;
    if (!text || state.chat.sending) return;
    let guestRequest=null;
    if(!reportCommand&&!source&&!ycItem&&!pushItem&&ceoAllowed()){
      if(!inMaya()||state.modal)return;
      guestRequest=ceoDirectoryRequest(text,editing?state.chat.aiMessages.slice(0,state.chat.aiMessages.indexOf(editing.m)):state.chat.aiMessages);
      const route=!editing&&!guestRequest&&ceoChatTool(text);
      if(route){
        if(route.tool!=='tools'&&!ceoAllowed(route.tool))return showToast('Раздел недоступен.',true);
        return ceoOpen(route.tool,route.text,'',text);
      }
    }
    ceoClose();
    if (state.chat.aiMode === 'personal') return askShiftMaya(text,null,editing);
    if (state.chat.aiMode !== 'client' && !mayUseWorkChat()) return;
    state.chat.sending = true;
    state.chat.sendError = '';
    const userClip=(!reportCommand&&!source&&!ycItem&&!pushItem&&!editing)?takeVoiceClip(text):null;
    const tempUserId = 'tmp_u_' + Date.now();
    state.chat.aiMessages.push({
      id: tempUserId,
      role: 'user',
      text,
      pending: true,
    });
    if(!reportCommand&&!editing&&!source&&!ycItem&&!pushItem){state.chat.draft='';if(state.chat.aiMode==='client')safeStorageSet(STORAGE_KEYS.chatDraft,'');}
    const viewer=state.me, mode=state.chat.aiMode||'client',turns=state.chat.aiMessages;
    let privateQuery=!!guestRequest;
    sparkState.workLabel=startMayaThoughtStream(mode,text,privateQuery,Boolean(source));
    render();
    scrollChatToBottom();

    let delivered = false;
    try {
      const revising=editing&&!privateQuery&&mode==='staff'&&/^q[a-f0-9]{32}$/.test(editing.m.id)?editing.m.id:undefined;
      let res=reportCommand?await pollDialogue(await growthCall(reportCommand.operation,{rid:newDevice(),...reportCommand.payload}),viewer):
        guestRequest?await ceoReadGuests(guestRequest):
        mode==='staff'?await pollDialogue(await growthCall(ycItem?'dialogue_yclients':pushItem?'dialogue_push':source?'dialogue_web':'dialogue',
          ycItem?{rid:newDevice(),source:ycItem.id.slice(1),confirm:true}:pushItem?{rid:newDevice(),source:pushItem.id.slice(1),confirm:true}:source?{rid:newDevice(),source:source.id.slice(1),confirm:true}:{rid:newDevice(),message:text,revising,...ceoPythonFlags()}),viewer):
          mode==='client' && started!==null && !userClip ? await adminTextRequest({message:text,mode},started,turns) :
          await api('chat',{message:text,mode});
      if(!state.me||state.me!==viewer||state.chat.aiMode!==mode)return;
      if(reportCommand&&(!ceoAllowed()||lockedAway||turns!==state.chat.aiMessages))return;
      if(!guestRequest&&mode==='staff'&&!source&&!ycItem&&!pushItem&&res.directory_request&&mayUseWorkChat()){
        const d=res.directory_request;
        if(!ceoAllowed()||lockedAway)return;
        guestRequest=ceoCohortRequest(d,text);
        privateQuery=true;
        const summary=d.cohort===true?String(res.reply||'').trim():'';
        res=await ceoReadGuests(guestRequest);
        if(summary&&res.directory){
          res.summary=summary;
          res.reply=summary+'\n'+res.reply;
        }
        if(viewer!==state.me||state.chat.aiMode!==mode||lockedAway)return;
      }
      if(editing && turns===state.chat.aiMessages){
        // A failed request leaves the old turn in place. Never replay the new question on a cleanup error.
        if(revising&&!privateQuery){
          if(res.revised===revising)removeMayaItem(editing.m,editing.answer);
          else state.chat.sendError='Исходный вопрос сохранён.';
        }else{
          try{
            await changeMayaHistory(mode,'replace',editing.m,/^msg_/.test(editing.m.id)?editing.answer:null);
            if(state.me!==viewer||state.chat.aiMode!==mode)return;
            removeMayaItem(editing.m,editing.answer);
          }catch(_){
            if(state.me!==viewer||state.chat.aiMode!==mode)return;
            state.chat.sendError='Ответ получен. Предыдущую версию удалить не удалось.';
          }
        }
      }
      if(source)source.search='';
      if(ycItem&&ycItem.yclients_action)ycItem.yclients_action.done=true;
      if(pushItem&&pushItem.push_action)pushItem.push_action.done=true;
      state.chat.aiLoading=false;
      const activeList = state.chat.aiMessages;
      const idx = activeList.findIndex((m) => m.id === tempUserId);
      const userObj = {
        id: res.user_message_id || tempUserId, temporary:privateQuery,
        role: 'user',
        text,
      };
      if (idx >= 0) {
        activeList[idx] = userObj;
      } else {
        activeList.push(userObj);
      }
      if(userClip)keepVoiceClip(userObj,userClip);
      const replyText = String(res.reply || '').trim() || 'Готово.';
      activeList.push({
        id: res.id || res.message_id || ('bot_' + Date.now()), temporary:privateQuery, replyTo:userObj.id,
        role: 'bot',
        text: replyText,
        action: res.action || null, sources:res.sources||[], search:res.search||"",
        yclients_action: res.yclients_action || null,
        payroll_day: mode==='staff'?res.payroll_day:null,
        voice_briefing: mode==='staff'&&res.voice_briefing===true,
        push_action: res.push_action || null,
        ceo_report: mode==='staff'?res.ceo_report:null,
        widget: res.widget || '',
        widget_data: res.widget_data || null,
        filters: privateQuery ? res.filters : null,
        directory:privateQuery?res.directory:null,localRequest:guestRequest,summary:privateQuery?res.summary:null,
      });
      delivered = true;
      state.chat.aiLoadedMode = mode;
      state.chat.sending = false;
      sparkState.waiting = false;
      stopMayaThoughtStream();
      render();
      scrollChatToBottom();
      if(mode==='staff'){ceoAlignReply();opsTaskNext();}

      // Если ассистент MAYA оформил, перенёс или отменил запись в YClients — сразу синхронизируем визиты клиента
      if (mode==="client" && (res.contact_request || /записал|запись оформлена|запись подтверждена|перенес|отмен/i.test(replyText))) {
        loadGuestCard(true);
      }
    } catch (err) {
      const activeList = state.chat.aiMessages;
      const idx = activeList.findIndex((m) => m.id === tempUserId);
      if (idx >= 0) activeList.splice(idx, 1);
      const turnsIdx = turns !== activeList ? turns.findIndex((m) => m.id === tempUserId) : -1;
      if (turnsIdx >= 0) turns.splice(turnsIdx, 1);
      delivered = true;
      state.chat.sending = false;
      state.chat.aiLoading = false;
      sparkState.waiting = false;
      stopMayaThoughtStream();
      if(state.me!==viewer||state.chat.aiMode!==mode){
        if (!state.me) render();
        return;
      }
      if(!reportCommand&&!source&&!editing&&!pushItem&&!state.chat.draft)state.chat.draft=text;
      if (!editing && state.chat.aiMode === 'client') safeStorageSet(STORAGE_KEYS.chatDraft, state.chat.draft);
      if (err && err.code === 'needs_consent') {
        state.chat.needsConsent = true;
      } else {
        state.chat.sendError = (err && err.message) || (editing?'Не удалось отправить исправление. Прежнее сообщение сохранено.':'Не удалось получить ответ MAYA. Текст сохранён — нажмите отправку для повтора.');
      }
      render();
    } finally {
      state.chat.sending = false;
      sparkState.waiting = false;
      stopMayaThoughtStream();
      if (!delivered) {
        const aIdx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId && m.pending);
        if (aIdx >= 0) state.chat.aiMessages.splice(aIdx, 1);
        const tIdx = turns !== state.chat.aiMessages ? turns.findIndex((m) => m.id === tempUserId && m.pending) : -1;
        if (tIdx >= 0) turns.splice(tIdx, 1);
        if (!reportCommand && !source && !ycItem && !pushItem && !editing && !state.chat.draft && state.me === viewer && state.chat.aiMode === mode) {
          state.chat.draft = text;
        }
        if (state.authStatus === 'authed') render();
      }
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

  let pendingChatScrollToBottom = false;

  function scrollChatToBottom() {
    pendingChatScrollToBottom = true;
    requestAnimationFrame(() => {
      pendingChatScrollToBottom = false;
      const box = document.getElementById('club-chat-messages');
      if (box) {
        box.__programmaticScrollUntil = Date.now() + 240;
        box.scrollTop = box.scrollHeight;
        chatLastUserScrollY = box.scrollTop;
      }
    });
  }

  async function sendChatMessage() {
    if (guestDemo) return explainPreview('В режиме просмотра сообщения не отправляются.');
    if (mayaRecording) {
      if (typeof mayaRecording.submitNow === 'function') mayaRecording.submitNow();
      return;
    }
    if (mayaLiveSession && !mayaLiveSession.closed && typeof mayaLiveSession.sendTyped === 'function') {
      const typed = String(state.chat.draft || '').trim();
      if (typed) {
        void mayaLiveSession.sendTyped(typed);
        return;
      }
    }
    return state.chat.aiMode==='client' ? sendAiChatMessage(null,null,null,performance.now()) : sendAiChatMessage();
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

  const scheduleDayCache = Object.create(null);
  let scheduleLoadTicket = 0;

  async function prefetchScheduleDate(dateStr) {
    if (!dateStr || scheduleDayCache[dateStr] || !state.me) return;
    const canManageAll = Boolean(state.me.role === 'owner' || state.me.role === 'admin');
    try {
      if (canManageAll) {
        const res = await api('schedule', { mode: 'day_grid', date: dateStr });
        if (res && Array.isArray(res.columns)) {
          scheduleDayCache[dateStr] = {
            ts: Date.now(),
            columns: res.columns.map((col, idx) => normalizeScheduleColumn(col, STAFF_CATALOG[idx])),
            adminsDay: Array.isArray(res.admins_day) ? res.admins_day : [],
            windowFillRequests: Array.isArray(res.window_fill_requests) ? res.window_fill_requests : [],
            rawColumns: res.columns,
          };
        }
      }
    } catch (_e) {}
  }

  async function loadMasterSchedule(newDate, newFilter) {
    if (newDate) state.masterSchedule.date = newDate;
    if (newFilter !== undefined && newFilter !== null) {
      state.masterSchedule.staffFilter = newFilter === 'all' ? 'all' : Number(newFilter);
    }
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    const dateStr = state.masterSchedule.date;
    const ticket = ++scheduleLoadTicket;

    const cached = scheduleDayCache[dateStr];
    if (cached && canManageAll) {
      state.masterSchedule.columns = cached.columns;
      state.masterSchedule.adminsDay = cached.adminsDay;
      state.masterSchedule.windowFillRequests = cached.windowFillRequests;
      const ownSid = Number((state.me && state.me.staff_id) || 1461615);
      const chosenSid = state.masterSchedule.staffFilter === 'all' ? ownSid : Number(state.masterSchedule.staffFilter);
      state.masterSchedule.data = cached.rawColumns.find((r) => Number(r.staff_id) === chosenSid) || cached.rawColumns[0] || null;
      state.masterSchedule.loading = false;
      state.masterSchedule.error = '';
      render();
    } else {
      state.masterSchedule.loading = true;
      state.masterSchedule.error = '';
      render();
    }

    try {
      if (canManageAll) {
        // 1 быстрый батч-запрос day_grid вместо 5 отдельных запросов к серверу!
        const res = await api('schedule', { mode: 'day_grid', date: dateStr });
        if (ticket !== scheduleLoadTicket) return;
        const rawCols = Array.isArray(res.columns) ? res.columns : [];
        const cols = rawCols.map((col, idx) => normalizeScheduleColumn(col, STAFF_CATALOG[idx]));
        const adminsDay = Array.isArray(res.admins_day) ? res.admins_day : [];
        const wfReqs = Array.isArray(res.window_fill_requests) ? res.window_fill_requests : [];
        scheduleDayCache[dateStr] = { ts: Date.now(), columns: cols, adminsDay, windowFillRequests: wfReqs, rawColumns: rawCols };
        state.masterSchedule.columns = cols;
        state.masterSchedule.adminsDay = adminsDay;
        state.masterSchedule.windowFillRequests = wfReqs;
        const ownSid = Number((state.me && state.me.staff_id) || 1461615);
        const chosenSid = state.masterSchedule.staffFilter === 'all' ? ownSid : Number(state.masterSchedule.staffFilter);
        state.masterSchedule.data = rawCols.find((r) => Number(r.staff_id) === chosenSid) || rawCols[0] || null;
        // Тихо предзагружаем следующий день в фоне для мгновенного перелистывания
        setTimeout(() => prefetchScheduleDate(addDaysISO(dateStr, 1)), 250);
      } else {
        const res = await api('schedule', { date: dateStr });
        if (ticket !== scheduleLoadTicket) return;
        const col = normalizeScheduleColumn(res, null);
        state.masterSchedule.columns = [col];
        state.masterSchedule.adminsDay = [];
        state.masterSchedule.data = res;
      }
    } catch (err) {
      if (ticket !== scheduleLoadTicket) return;
      if (!cached) {
        state.masterSchedule.error = err.message || 'Не удалось загрузить расписание из YClients.';
      }
    } finally {
      if (ticket === scheduleLoadTicket) {
        state.masterSchedule.loading = false;
        render();
      }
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
      autoName: false,
      lookup: null,
      lookupHint: '',
      comment: '',
      services: [],
      servicesLoading: true,
      selectedServiceIds: [],
      slots: [],
      slotsLoading: true,
      busy: false,
      adSource:'',adId:'',
      reqId: newReqId('sbook'),
      error: '',
    };
    triggerHaptic('light');
    render();
    loadStaffBookCatalog(sid, dt, []);
  }

  function staffBookPhone(value) {
    const raw = String(value || '').trim();
    if (!/^\+?[\d\s().-]+$/.test(raw)) return '';
    let digits = raw.replace(/\D/g, '');
    // Do not treat an unfinished +7 / 8 prefix as a ten-digit local number.
    if (digits.length === 10 && !raw.startsWith('+') && !/^[78]/.test(digits)) digits = '7' + digits;
    if (/^8\d{10}$/.test(digits)) digits = '7' + digits.slice(1);
    return /^7\d{10}$/.test(digits) ? digits : '';
  }

  function cancelStaffLookup(sb) {
    if (sb.lookup) clearTimeout(sb.lookup.timer);
    sb.lookup = null;
    sb.lookupHint = '';
  }

  function closeStaffBook() {
    cancelStaffLookup(state.staffBook);
    state.staffBook = {open: false};
  }

  // Update only the related fields. Replacing the modal would close the phone keyboard.
  function syncStaffContact(sb) {
    const name = document.getElementById('sbook-name-inp');
    const hint = document.getElementById('sbook-client-hint');
    const submit = document.querySelector('[data-act="submit-staff-book"]');
    if (name && name.value !== sb.clientName) name.value = sb.clientName;
    if (hint) hint.textContent = sb.lookupHint;
    if (submit) submit.disabled = Boolean(sb.busy || sb.lookup);
    if (sb.error) {
      sb.error = '';
      document.getElementById('sbook-error')?.remove();
    }
  }

  function staffOriginFields(sb){
    const paidAd = sb.adSource === 'direct' || sb.adSource === 'vk';
    return '<label class="field-label" for="sbook-source">Источник рекламы · необязательно</label>'+
      '<select class="input" id="sbook-source"'+(sb.busy?' disabled':'')+'>'+
      [
        ['','Без отметки'],
        ['2gis','2ГИС'],
        ['yandex_maps','Яндекс Карты'],
        ['sarafan','Сарафан'],
        ['instagram','Instagram'],
        ['direct','Яндекс Директ'],
        ['vk','VK Реклама'],
      ].map(([v,label])=>
        '<option value="'+v+'"'+(sb.adSource===v?' selected':'')+'>'+label+'</option>').join('')+'</select>'+
      (paidAd?'<div class="sbook-ad"><label class="field-label" for="sbook-ad">Номер объявления · если известен</label>'+
        '<input type="text" inputmode="numeric" autocomplete="off" maxlength="19" class="input mono" id="sbook-ad" value="'+esc(sb.adId)+'"'+(sb.busy?' disabled':'')+'>'+
        giftNote('Выбирайте, только если гость подтвердил рекламу.')+'</div>':'');
  }

  function staffPhoneChanged(value) {
    const sb = state.staffBook;
    if (!sb.open || sb.busy || value === sb.clientPhone) return;
    const key = staffBookPhone(value);
    const previous = staffBookPhone(sb.clientPhone);
    sb.clientPhone = value;
    if(previous&&previous!==key){
      sb.adSource='';sb.adId='';
      const e=document.getElementById('sbook-origin');
      if(e)e.innerHTML=staffOriginFields(sb);
    }
    if (key && key === previous) return;
    cancelStaffLookup(sb);
    if (sb.autoName) sb.clientName = '';
    sb.autoName = false;
    const canLookup = state.me && (state.me.role === 'owner' || state.me.role === 'admin');
    if (canLookup && key && !sb.clientName.trim()) {
      const lookup = {};
      sb.lookup = lookup;
      sb.lookupHint = 'Ищем клиента в YCLIENTS…';
      lookup.timer = setTimeout(async () => {
        if (state.staffBook !== sb || !sb.open || sb.lookup !== lookup) return;
        let result;
        try {
          result = await api('schedule', {
            mode: 'staff_client_lookup', staff_id: Number(sb.staffId), client_phone: key,
          });
        } catch (_) {
          // A temporary CRM failure must not prevent manual entry.
        }
        if (state.staffBook !== sb || !sb.open || sb.lookup !== lookup) return;
        sb.lookup = null;
        if (result && result.client_name) {
          sb.clientName = result.client_name;
          sb.autoName = true;
          sb.lookupHint = 'Имя из YCLIENTS';
        } else {
          sb.lookupHint = result ? 'Введите имя клиента вручную.' : 'Поиск недоступен. Введите имя вручную.';
        }
        syncStaffContact(sb);
      }, 300);
    }
    syncStaffContact(sb);
  }

  async function submitStaffBook() {
    const sb = state.staffBook;
    if (!sb.open || sb.busy || sb.lookup) return;
    sb.error = '';
    if (!sb.clientName || sb.clientName.trim().length < 2) {
      sb.error = 'Введите имя клиента.';
      triggerHaptic('warning');
      render();
      return;
    }
    const phDigits = staffBookPhone(sb.clientPhone);
    if (!phDigits) {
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
    const paidAd=sb.adSource==='direct'||sb.adSource==='vk';
    const mark=sb.adSource&&['master','admin','owner'].includes(state.me?.role);
    if(mark&&paidAd&&sb.adId&&!/^[1-9][0-9]{0,18}$/.test(sb.adId)){
      showToast('Укажите номер объявления цифрами.');
      document.getElementById('sbook-ad')?.focus();return;
    }
    sb.busy = true;
    render();
    try {
      const res = await api('schedule', {
        mode: 'staff_book',
        ...(mark?{ad_source:sb.adSource,...(paidAd&&sb.adId?{ad_id:sb.adId}:{})}:{}),
        staff_id: Number(sb.staffId),
        date: sb.date,
        time: sb.time,
        service_ids: sb.selectedServiceIds,
        client_name: sb.clientName.trim(),
        client_phone: '+' + phDigits,
        comment: sb.comment.trim(),
        request_id: sb.reqId || newReqId('sbook'),
      });
      if (state.staffBook === sb) closeStaffBook();
      showToast(res.ad_saved===false?'Запись создана. Источник не сохранился. Повторять запись не нужно.':'Клиент ' + (res.client_name || sb.clientName.trim()) + ' записан на ' + fmtDateHuman(res.date) + ' · ' + res.time + '!');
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
      const wg = res && res.weekly_goal;
      state.masterSalary.goalDraft = wg && wg.target_rub > 0 ? String(wg.target_rub) : '';
    } catch (err) {
      state.masterSalary.data = null;
      state.masterSalary.error = err.message || 'Сбой YClients CRM при расчёте зарплаты.';
    } finally {
      state.masterSalary.loading = false;
      render();
    }
  }

  async function saveMasterWeeklyGoal(targetRub) {
    const ms = state.masterSalary;
    if (ms.goalSaving) return;
    const clean = Math.round(Number(String(targetRub || '').replace(/\s+/g, '')));
    if (clean !== 0 && (!Number.isFinite(clean) || clean < 5000 || clean > 500000)) {
      ms.goalMsg = 'Укажите цель от 5 000 до 500 000 ₽';
      render();
      return;
    }
    ms.goalSaving = true;
    ms.goalMsg = '';
    render();
    try {
      const res = await api('my_salary', { mode: 'set_goal', target_rub: clean, cycle: ms.cycle });
      ms.data = res;
      const wg = res && res.weekly_goal;
      ms.goalDraft = wg && wg.target_rub > 0 ? String(wg.target_rub) : '';
      ms.goalMsg = clean > 0 ? ('Цель ' + fmtRub(clean) + ' сохранена') : 'Цель сброшена';
    } catch (err) {
      ms.goalMsg = (err && err.message) || 'Не удалось сохранить цель.';
    } finally {
      ms.goalSaving = false;
      render();
    }
  }

  async function submitWindowFillRequest(btn, msgIdx) {
    if (!btn || btn.disabled) return;
    const slotDate = btn.getAttribute('data-day') || todayMoscowISO();
    const slotWin = btn.getAttribute('data-window') || '';
    const cand = Number(btn.getAttribute('data-cand') || 0);
    const pot = Number(btn.getAttribute('data-pot') || 0);
    if (!slotWin) return;
    btn.disabled = true;
    try {
      const res = await api('schedule', {
        mode: 'request_window_fill',
        date: slotDate,
        window: slotWin,
        candidates: cand,
        potential_earn_rub: pot,
      });
      const msg = state.chat.aiMessages[msgIdx];
      if (msg && msg.window_fill_offer) {
        msg.windowFillSent = true;
      }
      showToast((res && res.message) || ('Окно ' + slotWin + ' передано администратору'));
    } catch (err) {
      btn.disabled = false;
      showToast((err && err.message) || 'Не удалось отправить заявку на окно.', true);
    }
    render();
  }

  async function dismissWindowFillRequest(reqId) {
    if (!reqId) return;
    try {
      await api('schedule', { mode: 'resolve_window_fill', request_id: Number(reqId) });
      state.masterSchedule.windowFillRequests = (state.masterSchedule.windowFillRequests || []).filter(
        (r) => Number(r.id) !== Number(reqId)
      );
      render();
    } catch (err) {
      showToast((err && err.message) || 'Не удалось закрыть заявку.', true);
    }
  }

  function isDuoUnfolded() {
    if (typeof window === 'undefined') return false;
    const doc = document.documentElement;
    if (doc && doc.classList.contains('ios-portrait-lock')) return false;
    const w = window.innerWidth || (doc && doc.clientWidth) || 0;
    return w >= 700;
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    const rawData = window.atob(base64);
    const out = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; i++) out[i] = rawData.charCodeAt(i);
    return out;
  }

  const nativeRequests = new Map();
  let nativeRequestId = 0;

  function nativePushAvailable() {
    if (guestDemo) return false;
    return Boolean(window.MalestheticPush && typeof window.MalestheticPush.postMessage === 'function');
  }

  function nativePush(op, binding) {
    return new Promise((resolve, reject) => {
      const bridge = window.MalestheticPush;
      const id = ++nativeRequestId;
      const timer = setTimeout(() => {
        nativeRequests.delete(id);
        reject(new Error('Нет ответа от приложения. Проверьте интернет и попробуйте снова.'));
      }, op === 'enable' ? 90000 : op === 'renew' ? 25000 : 5000);
      nativeRequests.set(id, result => {
        clearTimeout(timer);
        nativeRequests.delete(id);
        resolve(result);
      });
      bridge.onmessage = event => {
        let result;
        try { result = JSON.parse(event.data); } catch (_err) { return; }
        const finish = result && nativeRequests.get(result.id);
        if (finish) finish(result);
      };
      try {
        bridge.postMessage(JSON.stringify({id, op, binding}));
      } catch (_err) {
        clearTimeout(timer);
        nativeRequests.delete(id);
        reject(new Error('Обновите Android System WebView и перезапустите приложение.'));
      }
    });
  }

  async function registerNativePush(mp, op) {
    const result = await nativePush(op);
    if (mp !== state.masterPush) return;
    mp.blocked = result.error === 'blocked';
    if (mp.blocked) {
      if (state.me?.role!=='guest' && state.activeTab !== 'notifications') switchTab('notifications');
      return;
    }
    if (result.error || !result.token || !result.binding)
      throw new Error('Не удалось подключиться к Google. Проверьте интернет и обновите Сервисы Google Play.');
    const saved = await api('push', {mode: 'native_bind', fcm_token: result.token, binding: result.binding});
    if (mp !== state.masterPush) return;
    if (!saved.subscribed) throw new Error('Повторите подключение.');
    const confirmed = await nativePush('commit', result.binding);
    if (mp !== state.masterPush) return;
    if (confirmed.error || !confirmed.active || !confirmed.allowed)
      throw new Error('Подключение прервано. Попробуйте ещё раз.');
    mp.subscribed = true;
    mp.legacy = mp.blocked = mp.unavailable = false;
    if (op === 'enable') mp.info = 'Уведомления подключены. Нажмите «Проверить пуш».';
  }

  function androidPushBridge() {
    if (guestDemo) return false;
    return Boolean(nativePushAvailable() || window.MalestheticAndroid || window.__MALESTHETIC_NATIVE_ANDROID ||
      /MalestheticAndroid\//i.test(navigator.userAgent));
  }

  function directPushAvailable() {
    if (guestDemo) return true;
    return Boolean(window.Notification && typeof Notification.requestPermission === 'function' &&
      navigator.serviceWorker && window.PushManager);
  }

  async function currentPushSubscription() {
    if (androidPushBridge() || !directPushAvailable()) return null;
    const reg = await navigator.serviceWorker.getRegistration('/app/');
    return reg && reg.pushManager ? reg.pushManager.getSubscription() : null;
  }

  function pushSnoozeKey() {
    const uid = (state.me && (state.me.chat_id || state.me.phone_masked || state.me.role)) || 'guest';
    return 'me_push_onboard_snooze_v1:' + String(uid);
  }

  function snoozePushOnboarding() {
    safeStorageSet(pushSnoozeKey(), String(Date.now()));
  }

  function canOfferPushOnThisDevice() {
    if (guestDemo || !state.me) return false;
    if (state.me.role === 'guest') {
      return Boolean(nativePushAvailable() || (!androidPushBridge() && directPushAvailable()));
    }
    return Boolean(nativePushAvailable() || androidPushBridge() || directPushAvailable());
  }

  let staffPushPromptedThisLoad = false;
  function maybeOpenPushOnboarding(reason = 'entry') {
    if (guestDemo || state.authStatus !== 'authed' || !state.me || privacyPanel || lockedAway || gate) return;
    if (state.modal || state.dossier.open || state.staffBook.open || state.staffAccess.open) return;
    if (!canOfferPushOnThisDevice()) return;
    const mp = state.masterPush;
    if (!mp.statusLoaded || mp.subscribed || mp.unavailable || mp.blocked || mp.busy) return;
    const perm = !nativePushAvailable() && window.Notification ? Notification.permission : mp.permission;
    if (perm === 'denied') return;
    const isTeam = ['master', 'admin', 'owner'].includes(state.me.role);
    if (isTeam) {
      // Для всей команды (мастера, админ, владелец) напоминаем при каждом входе, пока Push не включён.
      if (staffPushPromptedThisLoad) return;
      staffPushPromptedThisLoad = true;
    } else {
      const lastSnooze = Number(safeStorageGet(pushSnoozeKey()) || 0);
      const now = Date.now();
      if (reason === 'booked') {
        if (lastSnooze > 0 && (now - lastSnooze) < 10 * 60 * 1000) return;
      } else {
        const SEVEN_DAYS_MS = 7 * 86400 * 1000;
        if (lastSnooze > 0 && (now - lastSnooze) < SEVEN_DAYS_MS) return;
      }
    }
    state.modal = { type: 'push-onboard', reason };
    render();
  }

  async function syncMasterPushStatus() {
    if (guestDemo) { Object.assign(state.masterPush,{permission:'granted',subscribed:true,statusLoaded:true,devicesCount:1});return; }
    const mp = state.masterPush;
    if (mp.busy || mp.syncing) return;
    mp.syncing = true;
    mp.permission = window.Notification ? Notification.permission : 'unsupported';
    try {
      let sub = await currentPushSubscription();
      const android = androidPushBridge();
      let st = await api('push', {mode: 'status', android, endpoint: sub ? sub.endpoint : ''});
      if (mp !== state.masterPush || mp.busy) return;
      // Silent background auto-subscribe if OS/browser permission is already granted
      if (!android && directPushAvailable() && mp.permission === 'granted' && (!sub || !st.subscribed)) {
        try {
          const keyRes = await api('push_key', {});
          if (keyRes && keyRes.public_key) {
            const reg = await navigator.serviceWorker.register('/app/service-worker.js', {scope: '/app/'});
            await navigator.serviceWorker.ready;
            sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({
              userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(keyRes.public_key)
            });
            if (sub && mp === state.masterPush) {
              await api('push', {mode: 'subscribe', subscription: sub.toJSON()});
              st = await api('push', {mode: 'status', android: false, endpoint: sub.endpoint});
            }
          }
        } catch (_autoErr) {}
      }
      if (mp !== state.masterPush || mp.busy) return;
      mp.devicesCount = Number(st.devices_count || 0);
      mp.subscribed = Boolean(st.subscribed && (android || (sub && mp.permission === 'granted')));
      mp.unavailable = false;
      mp.statusLoaded = true;
      if (nativePushAvailable()) {
        const local = await nativePush('status');
        if (mp !== state.masterPush || mp.busy) return;
        mp.bound = Boolean(st.subscribed);
        mp.legacy = Boolean(st.subscribed && !st.native);
        if (local.allowed && mp.blocked) mp.info = '';
        mp.blocked = !local.allowed && (local.active || mp.blocked);
        mp.subscribed = Boolean(st.native && st.subscribed && local.active && local.allowed);
        if (!mp.subscribed && local.allowed && !mp.testBusy) {
          mp.busy = true;
          try { await registerNativePush(mp, 'renew'); }
          catch (_ne) {}
          finally { mp.busy = false; }
        } else if (mp.subscribed && local.renew && !mp.testBusy) {
          mp.busy = true;
          try { await registerNativePush(mp, 'renew'); }
          finally { mp.busy = false; }
        }
      } else if (mp.subscribed && android) mp.info = '';
    } catch (_err) {
      mp.unavailable = true;
      mp.statusLoaded = true;
    } finally {
      mp.syncing = false;
      if (mp === state.masterPush && !mp.busy) {
        if (!mp.subscribed) maybeOpenPushOnboarding('entry');
        if (!state.inbox.loaded && !state.inbox.loading) loadNotificationInbox(true);
        if (['notifications', 'schedule'].includes(state.activeTab) ||
            (state.me?.role==='guest' && (privacyPanel?.mode==='settings' || ['book', 'records', 'card'].includes(state.activeTab)))) {
          render();
        }
      }
    }
  }

  async function loadNotificationInbox(silent = true) {
    if (guestDemo || state.authStatus !== 'authed' || !state.me) return;
    if (state.inbox.loading) return;
    state.inbox.loading = true;
    if (!silent) render();
    try {
      const res = await api('push', { mode: 'inbox' });
      state.inbox.items = Array.isArray(res.items) ? res.items : [];
      state.inbox.unread = Number(res.unread_count || 0);
      state.inbox.loaded = true;
    } catch (_e) {
    } finally {
      state.inbox.loading = false;
      render();
    }
  }

  async function openNotificationInbox() {
    state.modal = { type: 'inbox' };
    render();
    await loadNotificationInbox(false);
    if (state.inbox.unread > 0) {
      state.inbox.unread = 0;
      render();
      try { await api('push', { mode: 'inbox_read' }); } catch (_e) {}
    }
  }

  async function sendTestMasterPush() {
    const mp = state.masterPush;
    if (mp.testBusy || mp.busy || !mp.subscribed) return;
    mp.testBusy = true;
    mp.error = mp.info = '';
    render();
    try {
      const sub = await currentPushSubscription();
      const result = await api('push', {mode: 'test', this_device: true, android: androidPushBridge(),
        endpoint: sub ? sub.endpoint : ''});
      if (!result.sent) throw new Error('Проверьте разрешения и подключите телефон заново.');
      mp.info = 'Тест отправлен. Проверьте шторку уведомлений на этом телефоне.';
    } catch (err) {
      mp.error = err.message || 'Не удалось отправить уведомление.';
      if (err.code === 'no_active_devices') await syncMasterPushStatus();
    } finally {
      mp.testBusy = false;
      render();
    }
  }

  async function enableMasterPushByClick() {
    if (guestDemo) return;
    const mp = state.masterPush;
    if (mp.busy || mp.testBusy) return;
    if (state.me?.role==='guest' && !nativePushAvailable() && (androidPushBridge() || !directPushAvailable())) return;
    if (androidPushBridge() && !nativePushAvailable() && state.activeTab !== 'notifications') return switchTab('notifications');
    const android = androidPushBridge();
    if (!android && !directPushAvailable()) return switchTab('notifications');
    const inlineGuest = state.me?.role === 'guest' && !privacyPanel && state.modal?.type !== 'haircut';
    mp.busy = true;
    mp.error = mp.info = '';
    render();
    try {
      if (nativePushAvailable()) {
        await registerNativePush(mp, 'enable');
        mp.statusLoaded = true;
        if (mp.subscribed && state.me?.haircutReminder) state.me.haircutReminder.hasPush = true;
        if (inlineGuest) {
          if (mp.subscribed) showToast('Уведомления о записях включены на этом телефоне.');
          else if (mp.blocked) showToast('Разрешите уведомления в настройках телефона.', true);
        }
        return;
      }
      if (android) {
        const {ticket} = await api('push', {mode: 'android_start'});
        if (mp !== state.masterPush) return;
        if (!/^[a-zA-Z0-9_-]{43}$/.test(ticket)) throw new Error('Повторите подключение.');
        // The APK routes intent: to Android. The fragment is never sent in the HTTP URL.
        mp.info = 'Завершите подключение в Chrome. Если он не открылся, включите или обновите Chrome на телефоне и повторите.';
        window.location.href = 'intent://malesthetic.pro/app/android-push/#' + ticket +
          '#Intent;scheme=https;package=com.android.chrome;end';
        return;
      }
      const perm = await Notification.requestPermission();
      mp.permission = perm;
      mp.statusLoaded = true;
      if (perm !== 'granted') {
        mp.subscribed = false;
        mp.info = perm === 'denied' ? 'Уведомления заблокированы. Разрешите их для сайта в настройках браузера и телефона.' : 'Вы сможете включить уведомления позже.';
        if (inlineGuest && perm === 'denied') showToast(mp.info, true);
        return;
      }
      const keyRes = await api('push_key', {});
      if (!keyRes.public_key) throw new Error('Не удалось получить ключ уведомлений.');
      const reg = await navigator.serviceWorker.register('/app/service-worker.js', {scope: '/app/'});
      await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(keyRes.public_key)
      });
      if (mp !== state.masterPush) return;
      await api('push', {mode: 'subscribe', subscription: sub.toJSON()});
      mp.subscribed = true;
      mp.statusLoaded = true;
      if (state.me?.haircutReminder) state.me.haircutReminder.hasPush = true;
      mp.info = state.me?.role === 'guest'
        ? 'Уведомления о ваших визитах подключены.'
        : 'Уведомления подключены. Отправьте тестовый пуш для проверки.';
      if (inlineGuest) showToast('Уведомления о записях включены на этом телефоне.');
    } catch (err) {
      mp.error = err.message || 'Не удалось подключить уведомления.';
      if (inlineGuest) showToast(mp.error, true);
    } finally {
      mp.busy = false;
      if (state.modal && state.modal.type === 'push-onboard' && (mp.subscribed || mp.permission === 'denied' || mp.blocked)) {
        if (!mp.subscribed) snoozePushOnboarding();
        state.modal = null;
      }
      render();
      if ((!android || nativePushAvailable()) && mp.subscribed) syncMasterPushStatus();
    }
  }

  async function disableMasterPush() {
    if (state.me && (state.me.role === 'master' || state.me.role === 'admin')) return;
    const mp = state.masterPush;
    if (mp.busy || mp.testBusy) return;
    mp.busy = true;
    mp.error = mp.info = '';
    render();
    try {
      const sub = await currentPushSubscription();
      await api('push', {mode: 'unsubscribe', android: androidPushBridge(), endpoint: sub ? sub.endpoint : ''});
      if (nativePushAvailable()) await nativePush('disable');
      if (sub) await sub.unsubscribe().catch(() => null);
      mp.bound = mp.legacy = mp.blocked = false;
      mp.subscribed = false;
      mp.info = 'Уведомления на этом телефоне отключены.';
    } catch (err) {
      mp.error = err.message || 'Не удалось отключить уведомления.';
    } finally {
      mp.busy = false;
      render();
      if (!mp.subscribed) syncMasterPushStatus();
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

  let salaryRequest=0;
  async function loadOwnerSalaries(period,dateStr) {
    const viewer=state.me,access=financial,os=state.ownerSalaries;
    if(viewer?.role!=='owner'||!access||lockedAway||state.activeTab!=='salaries')return;
    const seq=++salaryRequest;
    const current=()=>seq===salaryRequest && viewer===state.me && !lockedAway &&
      access===financial && state.activeTab==='salaries';
    if(period)os.period=period;
    os.date=salaryDate(os.period,dateStr || (period ? todayMoscowISO() : os.date));
    const payload={period:os.period};
    if (!os.period.endsWith('cycle')) payload.date=os.date;
    os.data=null;
    os.loading=true;
    os.error='';
    render();
    try {
      const res=await api('report',payload);
      if(!current())return;
      if(!salaryDatesMatch(res,os.period,os.date))throw Error('Даты не совпали. Обновите расчёт.');
      os.data=res;
    } catch(err) {
      if(current()) os.error=err.message||'Не удалось получить начисления.';
    } finally {
      if(current()) {os.loading=false;render();}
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
      const dTo = addDaysISO(state.ownerShifts.dateFrom, 13);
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
      if (state.ownerSalaries.data && financial) {
        loadOwnerSalaries();
      }
      if (state.ownerOverview.data && financial) {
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

  function renderTopbar(me, compact = false, glass = false) {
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
        ? '<img src="' + esc(staffPhoto) + '" alt="" loading="lazy" data-img-fallback="inline">' +
          '<span style="display:none;">' + esc(initial) + '</span>'
        : esc(initial);
      const unreadCnt = Number((state.inbox && state.inbox.unread) || 0);
      const bellBtn =
        '<button type="button" class="inbox-bell-btn" data-act="open-inbox" title="Уведомления" aria-label="Уведомления">' +
        navIconSVG('bell') +
        (unreadCnt > 0 ? '<span class="inbox-bell-badge">' + esc(unreadCnt > 99 ? '99+' : unreadCnt) + '</span>' : '') +
        '</button>';
      rightHTML =
        '<div class="topbar-right">' +
        roleBadge +
        bellBtn +
        '<button type="button" class="avatar-btn" data-act="ask-logout" title="Профиль и выход" aria-label="Профиль">' +
        avatarInner +
        '</button>' +
        '</div>';
    } else {
      rightHTML = renderTopbarAppearancePicker();
    }

    return (
      compact ? rightHTML : '<header class="app-topbar' + (glass ? ' is-glass-topbar' : '') + '">' +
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

  function renderTopbarAppearancePicker() {
    const selected = document.documentElement.dataset.appearance || 'system';
    const options = [
      ['system', 'Тема: Авто', '<circle cx="12" cy="12" r="8.5"/><path fill="currentColor" stroke="none" d="M12 3.5a8.5 8.5 0 0 0 0 17Z"/>'],
      ['light', 'Светлая тема', '<circle cx="12" cy="12" r="4.2"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/>'],
      ['dark', 'Ночная тема', '<path d="M20.5 14.1A8.9 8.9 0 0 1 9.9 3.5a8.9 8.9 0 1 0 10.6 10.6Z"/>'],
    ];
    return '<fieldset class="appearance-picker topbar-theme-picker" aria-label="Тема приложения">' +
      '<div class="appearance-options">' + options.map(([value, label, icon]) =>
        '<label title="' + label + '"><input type="radio" name="me-appearance" value="' + value + '"' +
        (value === selected ? ' checked' : '') + ' aria-label="' + label + '">' +
        '<span><svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" ' +
        'stroke-linejoin="round" fill="none">' + icon + '</svg></span></label>'
      ).join('') + '</div></fieldset>';
  }

  function renderAppearancePicker() {
    const selected = document.documentElement.dataset.appearance || 'system';
    const options = [
      ['system', 'Авто', '<circle cx="12" cy="12" r="8.5"/><path fill="currentColor" stroke="none" d="M12 3.5a8.5 8.5 0 0 0 0 17Z"/>'],
      ['light', 'Светлая', '<circle cx="12" cy="12" r="4.2"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/>'],
      ['dark', 'Ночная', '<path d="M20.5 14.1A8.9 8.9 0 0 1 9.9 3.5a8.9 8.9 0 1 0 10.6 10.6Z"/>'],
    ];
    return '<fieldset class="appearance-picker"><legend class="eyebrow">Тема приложения</legend>' +
      '<div class="appearance-options">' + options.map(([value,label,icon]) =>
        '<label><input type="radio" name="me-appearance" value="'+value+'"'+
        (value === selected ? ' checked' : '') + (value === 'system' ? ' aria-label="Авто, как на телефоне"' : '') + '>' +
        '<span><svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" ' +
        'stroke-linejoin="round" fill="none">'+icon+'</svg>'+label+'</span></label>'
      ).join('') + '</div></fieldset>';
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
        renderTopbar(null, false, true) +
        '<main class="screen-scroll no-nav glass-edge-scroll">' +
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
      renderTopbar(null, false, true) +
      '<main class="screen-scroll no-nav glass-edge-scroll">' +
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
    return '<span aria-hidden="true" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;background:#141414;color:#DFFF00;font-weight:700;font-size:13px;line-height:1;flex-shrink:0;">Я</span>';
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
      renderTopbar(null, false, true) +
      '<main class="screen-scroll no-nav glass-edge-scroll">' +
      '<div class="gate-wrap">' +
      '<div>' + box + '</div>' +
      '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · Ставрополь, ул. Лермонтова, 343</div>' +
      '</div>' +
      '</main>' +
      '</div>'
    );
  }

  function renderAuthButtonsStack() {
    const pair = Boolean(state.maxEnabled);
    const yaLabel = (state.loginBusy && !state.maxBusy)
      ? 'Открываем…'
      : (pair ? 'Яндекс ID' : 'Войти через Яндекс ID');
    return (
      '<div class="auth-group-kicker mono"><span class="auth-novpn-dot" aria-hidden="true"></span>Работают без VPN</div>' +
      '<div class="auth-provider-row' + (pair ? ' is-pair' : '') + '">' +
      '<button type="button" class="hero-cta-pill auth-provider" data-act="start-yandex-login" aria-label="Войти через Яндекс ID (без VPN)" ' + (state.loginBusy ? 'disabled' : '') + '>' +
      renderYandexBadgeHTML() +
      '<span class="auth-provider-text">' + yaLabel + '</span>' +
      '<span class="hero-cta-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span>' +
      '</button>' +
      (pair ?
        '<button type="button" class="btn btn-full auth-provider" data-act="start-max-login" aria-label="Войти через MAX (без VPN)" ' + (state.loginBusy ? 'disabled' : '') + '>' +
        '<svg width="20" height="20" aria-hidden="true" viewBox="0 0 24 24" fill="none"><path fill="currentColor" fill-rule="evenodd" d="M12 1C5.8 1 1 5.7 1 12c0 2.5.8 4.4 1.6 5.9l-.3 4.4c0 .5.4.8.9.7l4.2-1.2a11 11 0 1 0 4.6-20.8ZM12 6a6 6 0 1 1-3 11.2l-2.2.6.2-2.3A6 6 0 0 1 12 6Z"/></svg>' +
        '<span class="auth-provider-text">' + (state.maxBusy ? 'Открываем…' : 'MAX') + '</span>' +
        '<span class="hero-cta-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span></button>' : '') +
      '</div>' +
      '<div class="auth-or-divider">' +
      '<span></span>' +
      '<span class="mono">или</span>' +
      '<span></span>' +
      '</div>' +
      '<div class="auth-provider-row auth-secondary-row" data-slot="telegram-apple">' +
      '<button type="button" class="btn btn-primary btn-full auth-provider" data-act="start-tg-oauth" ' + (state.loginBusy ? 'disabled' : '') + '>' +
      renderTelegramIconHTML() +
      '<span class="auth-provider-text">Войти через Telegram</span>' +
      '<span class="hero-cta-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span>' +
      '</button>' +
      '</div>'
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

  let privacyPanel = null;
  let privacyOrigin = 'login';
  const offerRoute = 'me_offers_entry';
  function offerEntry() {
    const url=new URL(window.location.href);
    const value=url.searchParams.get('offers');
    let entry=value==='reception'?'reception':value==='1'?'profile':'';
    try {
      if (entry) sessionStorage.setItem(offerRoute,JSON.stringify({entry,until:Date.now()+1800000}));
      else {
        const prev=JSON.parse(sessionStorage.getItem(offerRoute)||'null');
        if(prev?.until>Date.now() && ['reception','profile'].includes(prev.entry)) entry=prev.entry;
      }
    } catch (_) {}
    if(value && entry){
      url.searchParams.delete('offers');
      history.replaceState(history.state,'',url.pathname+url.search+url.hash);
    }
    return entry;
  }
  let pendingOffers=offerEntry();
  if(pendingOffers) privacyOrigin=pendingOffers;

  function createGuestDemoApi() {
    // Each preview owns one isolated guest. Never hand out references to its state.
    const ok = data => JSON.parse(JSON.stringify({ok:true, ...data}));
    const unavailable = () => { throw Error('Это действие недоступно в просмотре.'); };
    const iso = date => date.toISOString().slice(0,10);
    const today = iso(new Date(Date.now() + 3 * 3600000));
    const day = offset => iso(new Date(Date.parse(today) + offset * 86400000));
    const masters = [
      {id:801, name:'Роман Орлов', initials:'РО'},
      {id:802, name:'Артём Ветров', initials:'АВ'},
      {id:803, name:'Иван Соколов', initials:'ИС'},
      {id:804, name:'Антон Луговой', initials:'АЛ'},
      {id:805, name:'Никита Волков', initials:'НВ'}
    ].map(m => ({...m, rank:'Мужской мастер', rating:5, reviews_enabled:true}));
    const services = [
      [901, 'Мужская стрижка', 60, 2000],
      [902, 'Моделирование бороды', 30, 1200],
      [903, 'Уход за кожей головы', 30, 500],
      [904, 'Камуфляж седины', 30, 1500],
      [905, 'Патчи', 15, 100],
      [906, 'Массаж', 20, 400],
      [907, 'Восковая эпиляция (нос + уши)', 15, 500],
      [908, 'Скраб+Черная маска', 30, 800],
      [909, 'Spa для лица', 40, 1200]
    ].map(([id,title,duration_min,price_min]) => ({id,title,duration_min,price_min,price_max:price_min}));
    const dates = Array.from({length:21}, (_,i) => day(i+1));
    const slots = date => !dates.includes(date) ? [] :
      dates.indexOf(date)%2 ? ['11:00','14:30','17:00'] : ['10:30','13:00','16:30','18:00'];
    const visit = (record_id,offset,time,staff,items) => ({
      record_id, date:day(offset), time, staff_id:staff.id, master_name:staff.name,
      status:'completed', can_repeat:true, service_ids:items.map(s=>s.id), services:items,
      total_cost:items.reduce((sum,s)=>sum+s.price_min,0)
    });
    const history = [
      visit(701,-1,'14:00',masters[0],[services[0]]),
      visit(702,-29,'11:30',masters[0],services.slice(0,2)),
      visit(703,-57,'17:00',masters[1],[services[0]])
    ];
    let demoUpcoming = [{
      ...visit(704,1,'15:00',masters[0],[services[0]]),
      status:'upcoming',
      master_rank:'Мужской мастер',
      master_initials:masters[0].initials,
      atmosphere:'normal'
    }];
    const profile = {name:'Михаил', phone_linked:true, phone_masked:'+7 ••• •••-••-••',
      status_code:'regular', status_label:'Постоянник', completed_visits:history.length};
    const consents = {
      account:true, ads:false, promotion:false, ready:true, revision:1,
      messengers:{whatsapp:false,telegram:false},
      texts:{
        account:'Пример профиля гостя. При просмотре используются вымышленные данные.',
        ads:'В этом примере гость отказался от рекламных сообщений.',
        promotion:'Обработка данных для рекламы в примере отключена.',
        whatsapp:'Пример. Предложения в WhatsApp отключены.',
        whatsapp_data:'Обработка данных для предложений в WhatsApp отключена.',
        telegram:'Пример. Предложения в Telegram отключены.',
        telegram_data:'Обработка данных для предложений в Telegram отключена.'
      },
      versions:{account:'demo',ads:'demo',promotion:'demo'},
      dates:{account:day(-57),ads:day(-57),promotion:day(-57)}
    };
    const off = revision => ({
      revision, enabled:false, plan:null, days:null, date:null, channel:'app', status:'off',
      today, earliest:day(1), latest:day(366), nextDate:null, notice:'', waiting:false, hasPush:true
    });
    let reminder = off(0);

    function nextDate({plan,days,date}) {
      const last = new Date(history[0].date);
      if (plan==='holiday') {
        if (typeof date!=='string' || date<reminder.earliest || date>reminder.latest ||
            !Number.isFinite(Date.parse(date)) || iso(new Date(date))!==date) unavailable();
        return date;
      }
      if (plan==='month') {
        const target = last.getUTCDate();
        last.setUTCMonth(last.getUTCMonth()+1,1);
        const end = new Date(Date.UTC(last.getUTCFullYear(),last.getUTCMonth()+1,0));
        last.setUTCDate(Math.min(target,end.getUTCDate()));
      } else {
        const interval = plan==='weeks2' ? 14 : plan==='weeks3' ? 21 : plan==='days' ? days : null;
        if (!Number.isInteger(interval) || interval<1 || interval>180) unavailable();
        last.setUTCDate(last.getUTCDate()+interval);
      }
      return iso(last);
    }

    function reminders(p) {
      if (p.op==='get') return ok({haircutReminder:reminder});
      if (p.revision!==reminder.revision) {
        throw Object.assign(Error('Настройки изменились. Откройте их ещё раз.'),{status:409});
      }
      const revision=reminder.revision+1;
      if (p.op==='save') {
        if (p.requested!==true || !['app','push'].includes(p.channel) ||
            (p.plan==='days')!==('days' in p) || (p.plan==='holiday')!==('date' in p)) unavailable();
        reminder={...off(revision),enabled:true,channel:p.channel,plan:p.plan,days:p.days??null,
          date:p.date??null,nextDate:nextDate(p),status:'scheduled'};
      } else if (p.op==='disable') reminder=off(revision);
      else if (p.op==='dismiss') reminder={...reminder,revision,notice:''};
      else unavailable();
      return ok({haircutReminder:reminder});
    }

    return async function(action, payload={}) {
      const {mode} = payload;
      if (action==='me' && !mode && Object.keys(payload).every(k=>k==='only_consents')) {
        if (payload.only_consents) return ok({consents});
        return ok({role:'guest', display_name:profile.name, phone_linked:true, phone_masked:profile.phone_masked,
          staff_id:null, maya_work:false, security_access:false, consent_given:true, consents,
          device_lock:{enabled:false,locked:false,required:false}, salon:{today}, haircutReminder:reminder});
      }
      if (action==='card' && !mode) return ok({
        profile, history, upcoming:demoUpcoming, wishes:{wishes:'Укладка без блеска'}, loyalty:{balance:360,rate_pct:5},
        certificates:[], catalog:{certificates:[2000,3000,5000].map(amount=>({amount}))},
        referral:{discount_percent:15,code_ttl_days:30,code:'ДЕМО',link:'#demo'}
      });
      if (action==='wishes' && mode==='visit_atmosphere') {
        const rid = Number(payload.record_id);
        const mood = normalizeVisitAtmosphere(payload.atmosphere);
        const item = demoUpcoming.find(u => u.record_id === rid);
        if (!item) unavailable();
        item.atmosphere = mood;
        return ok({record_id:rid, atmosphere:mood, updated_at:today + 'T12:00:00', yc_synced:true});
      }
      if (action==='push' && mode==='haircut_reminder') return reminders(payload);
      if (action==='push' && mode==='status') return ok({subscribed:true,devices_count:1});
      if (action==='cert' && mode==='gift_options') return ok({ready:false,offer:null});
      if (action==='cert' && mode==='gift_mine') return ok({orders:[{
        oid:'demo', name:'Пример сертификата', kind:'self', delivery:'share', amount:3000, balance:1000,
        issued:day(-29), expires:day(336), valid:false, resumable:false
      }]});
      if (action==='chat_history' && (!mode || mode==='client')) return ok({messages:[
        {id:1, role:'user', text:'Как настроить напоминание о стрижке?'},
        {id:2, role:'assistant', text:'Откройте «Профиль» и нажмите «Напоминание о стрижке» под картой гостя. Можно выбрать интервал после стрижки или одну дату перед праздником.'}
      ]});
      if (mode) return unavailable();
      if (action==='messages') return ok({messages:[]});
      if (action==='masters') {
        if (!payload.reviews_staff_id) return ok({masters});
        const master=masters.find(m=>m.id===Number(payload.reviews_staff_id));
        if (!master) return unavailable();
        return ok({staff_id:master.id,rating:master.rating,total:1,has_more:false,
          reviews:[{rating:5,date:day(-7),text:'Пример отзыва. Мастер помог выбрать форму и показал, как укладывать волосы дома.'}]});
      }
      if (action==='services') return ok({services});
      if (action==='dates') return ok({dates,first_available_date:dates[0],first_date_slots:slots(dates[0])});
      if (action==='slots') return ok({slots:slots(payload.date)});
      if (action==='schedule' && !payload.op && !payload.operation) {
        const master=masters.find(m=>m.id===Number(payload.staff_id)) || masters[0];
        const working=dates.includes(payload.date);
        return ok({date:payload.date, staff_id:master.id, master_name:master.name, is_working:working,
          shift_slots:working?[{from:'10:00',to:'21:00'}]:[], records:[], admins_day:[]});
      }
      return unavailable();
    };
  }

  // Host the regular guest UI in an opaque sandbox. The unlocked owner page stays mounted.
  const previewSource = document.currentScript?.src;
  let guestPreview = null;

  function previewButton(compact=false) {
    if (state.me?.role!=='owner' || state.authStatus!=='authed' || guestDemo) return '';
    const eye='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">'+
      '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3.25"/></svg>';
    return '<button type="button" class="guest-view-entry'+(compact?' compact':'')+'" data-act="guest-preview" aria-haspopup="dialog">'+
      '<span class="guest-view-eye">'+eye+'</span><span>Глазами клиента'+
      (compact?'':'<small>Посмотреть профиль, запись и напоминания</small>')+'</span>'+navIconSVG('arrow')+'</button>';
  }

  function endGuestPreview() {
    const v=guestPreview;
    if (!v) return;
    guestPreview=null;
    clearTimeout(v.timer);
    v.tasks.abort();
    if(v.dialog.open)v.dialog.close();
    v.dialog.remove();
  }

  // Fonts need CORS in an opaque frame. Forward only public font files from the existing stylesheet.
  async function demoFonts(v) {
    const sheet=[...document.styleSheets].find(s=>s.href && new URL(s.href).pathname==='/app/fonts.css');
    if(!sheet)return;
    for(const rule of Array.from(sheet.cssRules)){
      if(rule.type!==CSSRule.FONT_FACE_RULE)continue;
      const src=rule.style.getPropertyValue('src').match(/url\(["']?(\/app\/fonts\/(?:ibm-plex-mono|montserrat)-[2-6]00-(?:cyrillic|latin)\.woff2)["']?\)/);
      if(!src)continue;
      const family=rule.style.getPropertyValue('font-family').replace(/["']/g,'');
      const weight=rule.style.getPropertyValue('font-weight'), range=rule.style.getPropertyValue('unicode-range');
      fetch(src[1],{mode:'same-origin',credentials:'omit',cache:'force-cache',signal:v.tasks.signal})
        .then(r=>r.ok?r.arrayBuffer():null).then(bytes=>{
          if(guestPreview===v && bytes && bytes.byteLength<=150000)
            v.frame.contentWindow.postMessage({type:'maya-demo-font',family,weight,range,bytes},'*',[bytes]);
        }).catch(()=>{});
    }
  }

  function showGuestPreview() {
    if(guestPreview || guestDemo || state.authStatus!=='authed' || state.me?.role!=='owner' ||
       gate || lockedAway || document.hidden || !grant || grantSession!==currentSession())return;
    const src=previewSource && new URL(previewSource);
    const css=document.querySelector('link[href^="/app/app.css"]')?.href;
    if(!src || src.origin!==location.origin || src.pathname!=='/app/app.js' || !css ||
       typeof HTMLDialogElement==='undefined' || !HTMLDialogElement.prototype.showModal){
      showToast('Не удалось открыть просмотр. Обнови приложение.',true);
      return;
    }
    const dialog=document.createElement('dialog');
    dialog.className='guest-view';
    dialog.setAttribute('aria-labelledby','guest-view-title');
    dialog.innerHTML='<header><div><strong id="guest-view-title">Глазами клиента</strong>'+
      '<small>Демо · данные вымышлены</small></div>'+
      '<button type="button" id="guest-preview-exit" autofocus>Вернуться '+navIconSVG('arrow')+'</button></header>'+
      '<div class="guest-view-content"><p role="status">Открываю профиль гостя…</p></div>';
    const frame=document.createElement('iframe');
    frame.id='guest-preview-frame';
    frame.title='Демонстрационный профиль гостя';
    frame.setAttribute('sandbox','allow-scripts');
    frame.setAttribute('referrerpolicy','no-referrer');
    frame.setAttribute('allow',"camera 'none'; microphone 'none'; geolocation 'none'; payment 'none'; clipboard-write 'none'; clipboard-read 'none'");
    const v={dialog,frame,tasks:new AbortController(),timer:0};
    const {signal}=v.tasks;
    const root=document.documentElement;
    const theme=root.dataset.theme==='dark'?'dark':'light';
    const origin=location.origin;
    const policy="default-src 'none'; base-uri 'none'; connect-src 'none'; form-action 'none'; "+
      "script-src "+origin+"/app/app.js; style-src 'unsafe-inline' "+origin+"/app/app.css; "+
      "font-src data:; img-src data: "+origin+"/app/ "+origin+"/images/; frame-src 'none'";
    frame.srcdoc='<!doctype html><html lang="ru" data-guest-demo="1" data-theme="'+theme+'">'+
      '<head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'+esc(policy)+'">'+
      '<meta name="referrer" content="no-referrer"><link rel="stylesheet" href="'+esc(css)+'"></head>'+
      '<body><div id="me-bg" aria-hidden="true"></div><div id="app" aria-live="polite"></div>'+
      '<script src="'+esc(src.href)+'"></script></body></html>';
    guestPreview=v;
    const body=dialog.querySelector('.guest-view-content'), msg=body.querySelector('p');
    function resize(){
      const vp=window.visualViewport;
      dialog.style.setProperty('--guest-height',(vp?.height||innerHeight)+'px');
      dialog.style.setProperty('--guest-y',(vp?.offsetTop||0)+'px');
    }
    function fail(){
      if(guestPreview!==v)return;
      frame.remove();
      msg.textContent='Не удалось открыть просмотр. Вернись в кабинет и попробуй ещё раз.';
    }
    window.addEventListener('message',e=>{
      if(guestPreview!==v || e.source!==frame.contentWindow || e.origin!=='null')return;
      if(e.data==='maya-demo-exit'){endGuestPreview();return;}
      if(e.data!=='maya-demo-ready'||frame.classList.contains('ready'))return;
      clearTimeout(v.timer);
      frame.classList.add('ready');
      msg.hidden=true;
      demoFonts(v).catch(()=>{});
    },{signal});
    dialog.querySelector('button').addEventListener('click',endGuestPreview,{signal});
    dialog.addEventListener('close',endGuestPreview,{signal});
    dialog.addEventListener('cancel',e=>{e.preventDefault();endGuestPreview()},{signal});
    window.addEventListener('resize',resize,{signal});
    window.visualViewport?.addEventListener('resize',resize,{signal});
    window.visualViewport?.addEventListener('scroll',resize,{signal});
    try{
      document.body.append(dialog);
      dialog.showModal();
      resize();
      v.timer=setTimeout(fail,15000);
      body.append(frame);
    }catch(_){
      endGuestPreview();
      showToast('Не удалось открыть просмотр.',true);
    }
  }

  // Use the existing views and event handlers, with a private in-memory guest instead of a session.
  function explainPreview(text='В режиме просмотра это действие отключено.') {
    const note=document.getElementById('preview-feedback')||document.createElement('p');
    note.id='preview-feedback';
    note.setAttribute('role','status');
    note.textContent=text;
    if(!note.isConnected)document.body.append(note);
    clearTimeout(explainPreview.timer);
    explainPreview.timer=setTimeout(()=>note.remove(),3000);
  }

  async function startGuestDemo() {
    const root=document.documentElement;
    root.dataset.appearance=root.dataset.theme;
    const demoActions=new Set([
      'haircut-open','haircut-plan','haircut-channel','haircut-save','haircut-disable','haircut-dismiss','haircut-retry',
      'go-tab','modal-go-tab','close-modal','close-modal-bg','ask-logout','open-contacts','open-friends','open-shop',
      'toggle-home-masters','home-service-chip','open-book-wizard','close-book-wizard','toggle-calendar','cal-month',
      'jump-card-section','filter-svc-cat','reload-masters','master-reviews','pick-master','reload-services','toggle-multi',
      'pick-service','proceed-multi','book-back','book-step','pick-date','new-booking','cancel-reschedule','book-last',
      'repeat-visit','reload-card','purchase-tab','open-cert-checkout','start-book-from-records','gift-mine','gift-page',
      'set-visit-atmosphere','open-loyalty-care','start-care-booking',
      'maya-play','maya-nav-toggle','maya-mode-toggle','maya-quick-menu','maya-bottom','maya-prompt','chat-channel',
      'chat-ai-mode','chat-act-book','privacy-open','privacy-booking','privacy-return','privacy-settings'
    ]);
    function demoClick(e){
      if(e.target.closest('#club-chat-form .chat-send-circle')){
        e.preventDefault();
        e.stopImmediatePropagation();
        return explainPreview('В режиме просмотра сообщения не отправляются.');
      }
      const btn=e.target.closest('[data-act]'), id=btn?.dataset.act;
      const link=e.target.closest('a[href]');
      if(!link && (!id || demoActions.has(id)))return;
      e.preventDefault();
      e.stopImmediatePropagation();
      if(id==='confirm-logout')parent.postMessage('maya-demo-exit','*');
      else explainPreview(id==='commit-slot'?'Это пример. Время не бронируется.':
        id==='save-wishes'?'В режиме просмотра пожелания не сохраняются.':
        id?.includes('push')?'Уведомления в режиме просмотра не отправляются.':undefined);
    }
    document.addEventListener('click',demoClick,true);
    document.addEventListener('auxclick',demoClick,true);
    document.addEventListener('submit',e=>{e.preventDefault();e.stopImmediatePropagation();explainPreview('В режиме просмотра сообщения не отправляются.');},true);
    document.addEventListener('change',e=>{
      if(!e.target.matches('input[name="me-appearance"]:checked'))return;
      const choice=e.target.value;
      root.dataset.appearance=choice;
      root.dataset.theme=choice==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):choice;
    });
    window.addEventListener('message',e=>{
      const m=e.data;
      if(e.source!==parent || m?.type!=='maya-demo-font'|| !(m.bytes instanceof ArrayBuffer))return;
      const font=new FontFace(m.family,m.bytes,{weight:m.weight,unicodeRange:m.range});
      document.fonts.add(font);
      font.loaded.catch(()=>{});
    });
    state.me=await guestDemo('me');
    state.standalone=true;
    state.authStatus='authed';
    state.activeTab='card';
    state.chat.aiMode='client';
    await Promise.all([loadGuestCard(true,{skipRender:true}),loadBookingMasters({skipRender:true})]);
    render();
    if(document.querySelector('.haircut-card'))parent.postMessage('maya-demo-ready','*');
  }

  // A guest's own reminder is independent of promotions and booking notifications.
  function haircutStatus(r) {
    if (r?.notice) return 'Напоминание в профиле';
    if (!r?.enabled) return 'Выключено · Настроить';
    if (r.status==='booked') return 'У вас уже есть запись';
    if (r.status==='waiting' || r.waiting) return 'Ждём следующую стрижку';
    if (r.status==='done') return 'Уже напомнили';
    if (r.status==='missed') return 'Срок напоминания прошёл';
    if (r.status==='unavailable') return 'Расписание пока недоступно';
    if (!r.nextDate || r.status==='checking') return 'Уточняем дату';
    const date=new Date(r.nextDate+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'});
    return date+(r.channel==='push'?' · Профиль и push':' · В профиле');
  }

  function haircutNotice() {
    const r=state.me?.haircutReminder;
    if (state.me?.role!=='guest' || !r?.notice) return '';
    return '<section class="haircut-notice" aria-label="Напоминание о стрижке">'+
      '<p>'+esc(r.notice)+'</p><button type="button" data-act="haircut-dismiss" data-revision="'+esc(r.revision)+
      '" '+(haircutPending.has(r)?'disabled':'')+'>Скрыть напоминание</button></section>';
  }

  function haircutCard() {
    if (state.me?.role!=='guest') return '';
    const r=state.me.haircutReminder;
    return haircutNotice()+'<button type="button" class="haircut-card" data-act="haircut-open" aria-haspopup="dialog">'+
      '<span class="haircut-icon" aria-hidden="true">'+navIconSVG('bell')+'</span>'+
      '<span>Напоминание о стрижке<small>'+esc(haircutStatus(r))+'</small></span>'+
      '<span aria-hidden="true">'+navIconSVG('arrow')+'</span></button>';
  }

  const haircutPlans={weeks2:'2 недели',weeks3:'3 недели',month:'Месяц',days:'Свой срок',holiday:'Перед праздником'};
  const haircutPending=new WeakSet();

  function haircutReady(m) {
    if (!m.r || m.busy || !m.requested || state.me?.phone_linked===false) return false;
    if (m.channel==='push' && !m.r.hasPush) return false;
    if (m.plan==='days') return /^\d{1,3}$/.test(m.days) && +m.days>=1 && +m.days<=180;
    if (m.plan==='holiday') return /^\d{4}-\d{2}-\d{2}$/.test(m.date) && m.date>=m.r.earliest && m.date<=m.r.latest;
    return ['weeks2','weeks3','month'].includes(m.plan);
  }

  function haircutPushHint(m) {
    if (guestDemo && m.channel==='push') return '<p>В примере push включены. На телефон ничего не придёт.</p>';
    if (m.channel==='app') return '<p>Напоминание появится в приложении. На телефон ничего не придёт.</p>';
    if (m.r.hasPush) return '<p>Напомним в приложении и отправим уведомление на телефон.</p>';
    const mp=state.masterPush, native=nativePushAvailable();
    if (!native && (androidPushBridge() || !directPushAvailable())) {
      return '<p>На iPhone откройте приложение с экрана «Домой». На Android обновите приложение или откройте его в Chrome.</p>';
    }
    return '<p>'+esc(mp.error || (!mp.subscribed && mp.info) || 'Сначала подключите уведомления на этом устройстве.')+'</p>'+
      (native && mp.blocked?'<button type="button" class="btn btn-outline btn-full" data-act="native-settings">Настройки телефона</button>':'')+
      '<button type="button" class="btn btn-outline btn-full" data-act="haircut-enable" '+(m.busy || mp.busy || mp.testBusy?'disabled':'')+'>'+
      (mp.busy?'Подключаем…':'Включить уведомления')+'</button>';
  }

  function haircutSheet(m) {
    const r=m.r, busy=m.busy?'disabled':'';
    const button=(act,label,style='btn-surface',disabled=false)=>
      '<button type="button" class="btn btn-full '+style+'" data-act="haircut-'+act+'" '+(disabled?'disabled':busy)+'>'+label+'</button>';
    const options=(key,choices)=>Object.entries(choices).map(([id,label])=>
      '<button type="button" data-act="haircut-'+key+'" data-'+key+'="'+id+'" aria-pressed="'+(m[key]===id)+'" '+busy+'>'+label+'</button>').join('');
    let html='<div class="modal-backdrop" data-act="close-modal-bg"><div class="modal-sheet haircut-sheet" role="dialog" aria-modal="true" aria-labelledby="haircut-title">'+
      '<div class="sheet-handle"></div><div class="haircut-head"><h2 id="haircut-title">Напоминание о стрижке</h2>'+
      '<button type="button" aria-label="Закрыть" data-act="close-modal">×</button></div>';
    if (!r) {
      return html+(m.error?'<p role="alert">'+esc(m.error)+'</p>'+button('open','Повторить'):
        '<p role="status">Проверяем настройки…</p>')+'</div></div>';
    }
    if (r.enabled) html+='<p class="haircut-status">Сохранено · '+esc(haircutStatus(r))+'</p>';
    if (state.me.phone_linked===false) {
      html+='<p>Чтобы включить напоминание, подтвердите номер телефона в профиле.</p>'+
        '<button type="button" class="btn btn-full btn-accent" data-act="open-link-phone">Подтвердить номер</button>';
    } else {
      html+='<fieldset><legend>Когда напомнить</legend><div class="haircut-options">'+options('plan',haircutPlans)+'</div>';
      if (m.plan==='days') {
        html+='<label class="haircut-field">Дней после стрижки<input type="number" id="haircut-days" min="1" max="180" step="1" '+
          'inputmode="numeric" placeholder="1–180" value="'+esc(m.days)+'" '+busy+'><span>Введите целое число от 1 до 180.</span></label>';
      }
      if (m.plan==='holiday') {
        html+='<label class="haircut-field">Дата напоминания<input type="date" id="haircut-date" min="'+esc(r.earliest)+
          '" max="'+esc(r.latest)+'" value="'+esc(m.date)+'" '+busy+'><span>Эта дата вне доступного периода.</span></label>'+
          '<p>Напомним один раз. Можно выбрать любой день в течение года, начиная с завтрашнего дня.</p>';
      } else {
        html+='<p>Один раз после каждой стрижки. Если недавних стрижек нет, начнём отсчёт со следующей.</p>';
      }
      html+='</fieldset><fieldset><legend>Где напомнить</legend><div class="haircut-options">'+
        options('channel',{app:'В приложении',push:'В приложении и push'})+'</div>'+haircutPushHint(m)+'</fieldset>'+
        '<p>Напомним с 10:00 по Москве, если у вас ещё нет записи.</p>'+
        '<label class="haircut-request"><input type="checkbox" id="haircut-request" '+(m.requested?'checked ':'')+busy+'>'+
        '<span>Прошу напоминать мне о стрижке в выбранные сроки и выбранным способом.</span></label>';
    }
    if (m.error) html+='<p role="alert">'+esc(m.error)+'</p>';
    if (state.me.phone_linked!==false) {
      html+=button('save',m.busy==='save'?'Сохраняем…':r.enabled?'Сохранить изменения':'Включить напоминание','btn-accent',!haircutReady(m));
    }
    if (r.enabled) html+=button('disable',m.busy==='disable'?'Отключаем…':'Отключить напоминание','btn-outline');
    return html+'</div></div>';
  }

  function haircutInput(t) {
    const m=state.modal;
    if (m?.type!=='haircut' || !m.r || m.busy || !t.isConnected) return;
    if (t.id==='haircut-request') m.requested=t.checked;
    else if (t.id==='haircut-days' || t.id==='haircut-date') {
      m[t.id==='haircut-days'?'days':'date']=t.value;
      m.requested=false;
      document.getElementById('haircut-request').checked=false;
    } else return;
    document.querySelector('.haircut-sheet [data-act="haircut-save"]').disabled=!haircutReady(m);
  }

  async function haircutClick(btn,act) {
    const me=state.me, session=currentSession();
    if (state.authStatus!=='authed' || me?.role!=='guest' || btn.closest('.page-outgoing-pane')) return;
    let m=state.modal;
    const current=()=>!lockedAway && !gate && state.authStatus==='authed' && me===state.me && currentSession()===session && me.role==='guest';
    const prior=me.haircutReminder;
    if (act==='haircut-dismiss') {
      if (!prior?.notice || +btn.dataset.revision!==prior.revision || haircutPending.has(prior)) return;
      haircutPending.add(prior);
      btn.disabled=true;
      try {
        const data=await api('push',{mode:'haircut_reminder',op:'dismiss',revision:prior.revision});
        if (current() && me.haircutReminder===prior && data.haircutReminder) me.haircutReminder=data.haircutReminder;
      } catch (err) {
        if (current()) showToast(err.message || 'Не удалось скрыть напоминание.',true);
      } finally {
        haircutPending.delete(prior);
        if (current()) render();
      }
      return;
    }
    if (act==='haircut-open') m=state.modal={type:'haircut'};
    if (m?.type!=='haircut' || m.busy) return;
    if (act==='haircut-plan' || act==='haircut-channel') {
      const key=act==='haircut-plan'?'plan':'channel';
      if (m[key]!==btn.dataset[key]) {
        m[key]=btn.dataset[key];
        m.requested=false;
        m.error='';
        render();
      }
      return;
    }
    const op=act==='haircut-save'?'save':act==='haircut-disable'?'disable':'get';
    const payload={mode:'haircut_reminder',op};
    if (op!=='get') {
      if (op==='disable' && !m.r?.enabled) return;
      if (op==='save') {
        if (!haircutReady(m)) return;
        Object.assign(payload,{plan:m.plan,channel:m.channel,requested:true});
        if (m.plan==='holiday') payload.date=m.date;
        if (m.plan==='days') payload.days=Number(m.days);
      }
      payload.revision=m.r.revision;
    }
    m.busy=op;
    m.error='';
    render();
    try {
      if (act==='haircut-enable') {
        await enableMasterPushByClick();
        if (!current() || m!==state.modal) return;
      }
      const {haircutReminder:r}=await api('push',payload);
      if (!current()) return;
      if (!Number.isInteger(r?.revision) || r.revision<me.haircutReminder?.revision) throw Error('Не удалось проверить настройки.');
      if (m!==state.modal && (op==='get' || me.haircutReminder!==prior)) return;
      me.haircutReminder=r;
      if (op==='get') {
        if (!m.r || m.r.revision!==r.revision) {
          Object.assign(m,{plan:r.enabled && Object.prototype.hasOwnProperty.call(haircutPlans,r.plan)?r.plan:'weeks3',
            channel:r.enabled && r.channel==='push'?'push':'app',days:String(r.days || ''),date:r.date || '',requested:false});
        }
        m.r=r;
        m.busy='';
        render();
      } else {
        if (m===state.modal) state.modal=null;
        if (guestDemo) {render();explainPreview(op==='disable'?'Отключено в примере.':'Готово в примере. Уведомлений не будет.');}
        else showToast(op==='disable'?'Напоминание отключено':'Напоминание сохранено');
      }
    } catch (err) {
      if (!current() || m!==state.modal) return;
      m.error=err.message || 'Не удалось обновить напоминание.';
      m.busy='';
      m.requested=false;
      if (err.status===409) m.r=null;
      render();
    }
  }

  // Resume and tab changes can cross a reminder date without a new session.
  const haircutChecked=new WeakMap();
  async function refreshHaircutNotice() {
    const me=state.me, prior=me?.haircutReminder;
    if (me?.role!=='guest' || !prior?.enabled || state.modal || state.booking.wizardOpen ||
        !['book','card'].includes(state.activeTab) || Date.now()-(haircutChecked.get(me)||0)<60000) return;
    const session=currentSession();
    haircutChecked.set(me,Date.now());
    try {
      const {haircutReminder:r}=await api('push',{mode:'haircut_reminder',op:'get'});
      if (session!==currentSession() || me!==state.me || me.haircutReminder!==prior || !Number.isInteger(r?.revision) ||
          state.authStatus!=='authed' || state.modal || state.booking.wizardOpen || lockedAway || gate) return;
      if (r.revision>=prior.revision && (r.revision!==prior.revision || r.notice!==prior.notice || r.status!==prior.status || r.nextDate!==prior.nextDate)) {
        me.haircutReminder=r;
        if (['book','card'].includes(state.activeTab)) render();
      }
    } catch (_) { /* Keep the last known state until the next visit to this screen. */ }
  }

  function guestPushOptions() {
    const mp=state.masterPush, native=nativePushAvailable();
    const action=(name,label,style='btn-outline')=>'<button type="button" class="btn btn-full '+style+
      '" data-act="'+name+'" '+(mp.busy||mp.testBusy?'disabled':'')+'>'+esc(label)+'</button>';
    const heading='<h2>Уведомления на этом устройстве</h2>';
    if(!native && androidPushBridge())return heading+'<p>Обновите приложение или откройте кабинет в Chrome.</p>';
    if(!native && !directPushAvailable())return heading+
      '<p>На iPhone добавьте сайт на экран «Домой» через Safari и откройте его со значка. На Android откройте кабинет в Chrome.</p>';
    const label=mp.subscribed?'Подключены':mp.unavailable?'Статус недоступен':mp.syncing?'Проверяем…':'Не подключены';
    return heading+'<p>'+label+'. Напоминания о визитах доступны без рекламы. Акции приходят только с вашего согласия.</p>'+
      '<div class="privacy-actions">'+
      (mp.subscribed?action('test-push',mp.testBusy?'Отправляем…':'Проверить пуш')+action('disable-push','Отключить уведомления'):
        (mp.blocked && native?action('native-settings','Настройки телефона'):'')+
        action('enable-push',mp.busy?'Подключаем…':'Включить уведомления','btn-primary')+
        (mp.bound?action('disable-push','Отключить уведомления'):''))+
      '</div>'+(mp.info||mp.error?'<p role="status">'+esc(mp.error||mp.info)+'</p>':'');
  }
  function readConsents(data) {
    const c = data && data.consents;
    if (!c || typeof c.account !== 'boolean' || ![null,true,false].includes(c.ads) ||
        !Number.isInteger(c.revision) || c.ready !== (c.account && c.ads !== null) ||
        !['account','promotion','ads'].every(key => c.texts && c.texts[key] && c.versions && c.versions[key])) {
      throw new Error('Не удалось проверить согласия. Попробуйте ещё раз.');
    }
    return c;
  }

  function showConsents(c, settings=false, message='') {
    stopChatPolling();
    stopPhoneLinkWatcher();
    state.modal = null;
    if (!c.ready) { forgetGrants(); state.me = null; }
    else if (state.me) state.me.consents=c;
    if (settings && c.ready && state.me?.role==='guest') void syncMasterPushStatus();
    state.authStatus = 'consents';
    privacyPanel = {current:c, mode:!c.account ? 'account' : settings && c.ready ? 'settings' : 'ads',
      error:message, busy:false, chosen:null, checked:false, settings:settings && c.ready};
    render();
    const scroller = document.querySelector('.privacy-scroll');
    if (scroller) scroller.scrollTop = 0;
  }

  function privacyScreen() {
    const p = privacyPanel, c = p.current;
    const button = (op, text, style='btn-accent', disabled=false) =>
      '<button class="btn btn-full '+style+'" data-act="privacy-'+op+'" type="button" '+(p.busy || disabled?'disabled':'')+'>'+esc(text)+'</button>';
    const details = (key,label) => '<details><summary>'+esc(label)+'</summary><div class="privacy-terms">'+
      esc(c.texts[key])+'</div></details>';
    const tick = (id,label) => '<label class="privacy-tick"><input type="checkbox" id="privacy-'+id+'" '+(p.checked?'checked ':'')+
      (p.busy?'disabled':'')+'><span>'+esc(label)+'</span></label>';
    const option = (value,label) => '<label class="privacy-option"><input type="radio" name="privacy-ad-choice" value="'+String(value)+'" '+
      (p.chosen===value?'checked ':'')+(p.busy?'disabled':'')+'><span>'+esc(label)+'</span></label>';
    const intro = (tag,title,text) => '<p class="eyebrow">'+tag+'</p><h1>'+title+'</h1><p>'+text+'</p>';
    const back = button('back','Назад','btn-outline');
    const leave = button('exit','Выйти из аккаунта','privacy-link');
    const stamp = key => {
      const d = new Date((c.dates||{})[key] || NaN);
      return Number.isFinite(d.getTime()) ? d.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric',timeZone:'Europe/Moscow'}) : '';
    };
    let content = '', actions = '';
    if (p.mode === 'account') {
      content = intro(c.ads===null?'Шаг 1 из 2 · 152-ФЗ':'Кабинет · 152-ФЗ','Персональные данные',
        'Используем данные профиля, контакты и историю визитов, чтобы вести вашу запись в YCLIENTS и связываться с вами.')+
        details('account','Текст согласия')+
        tick('account','Даю согласие на обработку персональных данных для работы кабинета.');
      actions = button('account',p.busy?'Сохраняем…':'Продолжить','btn-accent',!p.checked)+leave+
        '<p class="privacy-note">Запись без кабинета по телефону <a href="tel:+79624476747">+7 962 447-67-47</a>.</p>';
    } else if (p.mode === 'ads') {
      content = intro(p.settings?'Настройки · Реклама':'Шаг 2 из 2 · На ваш выбор','Акции и предложения',
        'Получать рекламу «Мужской Эстетики» в приложении и через push-уведомления? Отказ не повлияет на запись и напоминания о визитах.')+
        details('ads','Согласие на получение рекламы')+
        '<fieldset><legend>Выберите один вариант</legend>'+
        option(true,'Получать рекламу')+option(false,'Без рекламы')+'</fieldset>'+
        (p.chosen===true? details('promotion','Обработка данных для рекламы')+
          tick('promotion','Разрешаю обрабатывать мои данные для рекламы, включая сведения о визитах, баллах и адрес доставки push.'):'')+
        '<p class="privacy-note">Выбор можно изменить в профиле в разделе «Согласия». Разрешение на push настраивается отдельно.</p>';
      actions = button('ads',p.busy?'Сохраняем…':'Сохранить выбор','btn-accent',p.chosen===null || (p.chosen && !p.checked))+
        (p.settings?back:button('settings','Мои согласия','privacy-link')+leave);
    } else if (p.mode==='messenger'){
      const k=p.channel,name=messengerName(k);
      content=intro('Отдельное согласие',name,'Выбор добровольный. Рекламные отправки в мессенджеры пока отключены.')+
        details(k,'Текст согласия на рекламу')+tick('messenger','Хочу получать рекламные предложения в '+name+'.')+
        details(k+'_data','Обработка данных для рекламы')+
        '<label class="privacy-tick"><input type="checkbox" id="privacy-msgdata" '+(p.data?'checked ':'')+(p.busy?'disabled':'')+'><span>Разрешаю обработку данных для предложений в '+name+'.</span></label>';
      actions=button('msgsave','Подтвердить выбор','btn-accent',!p.checked||!p.data)+back;
    } else if (p.mode === 'revoke') {
      content = intro('Отзыв согласия','Закрыть доступ к кабинету?',
        'Вы отзовёте согласие на обработку данных для кабинета. Реклама приложения отключится, а сеансы этой учётной записи завершатся. Записи на визиты сохранятся.')+
        '<p>Для нового входа потребуется согласие. Для уточнения или удаления данных напишите на <a href="mailto:malehaircut@gmail.com">malehaircut@gmail.com</a>.</p>';
      actions = button('revoke',p.busy?'Сохраняем…':'Отозвать согласие и выйти','btn-danger')+back;
    } else {
      const guest=state.me?.role==='guest';
      content = (guest && ['reception','booking'].includes(privacyOrigin)?
        intro('Мужская Эстетика','Акции и предложения','Подписка добровольная. Вы можете изменить выбор в профиле в любое время.'):
        intro('Профиль','Согласия','Управляйте данными кабинета и рекламой приложения.'))+
        '<h2>Персональные данные</h2><p>Согласие дано '+esc(stamp('account'))+'</p>'+
        details('account','Текст согласия')+'<h2>Реклама в приложении и push</h2><p>'+
        (c.ads===null?'Выбор ещё не сделан':(c.ads?'Разрешена':'Отключена')+' · '+esc(stamp('ads')))+'</p>'+
        details('ads','Согласие на получение рекламы')+details('promotion','Обработка данных для рекламы');
      if(c.ready) content+='<div class="privacy-actions">'+(c.ads?button('off','Отключить рекламу','btn-outline'):
        button('choose','Выбрать предложения','btn-accent'))+'</div>';
      if(guest && c.ready) content+=guestPushOptions()+'<p>Напоминание о стрижке можно настроить в разделе «Профиль».</p>';
      if(guest && c.ready && !state.me.phone_linked) content+='<p>Для предложений в мессенджерах привяжите номер в кабинете.</p>';
      if(c.messengers&&guest&&state.me.phone_linked)
        content+='<h2>Предложения в мессенджерах</h2><p>Отдельно для каждого канала. Без SMS. Служебные запросы на QR сюда не входят.</p>'+
          ['whatsapp','telegram'].map(k=>'<p>'+messengerName(k)+' · '+(c.messengers[k]?'Согласие дано '+esc(stamp(k)):'Выключено')+'</p>'+
            button('msg-'+k,c.messengers[k]?'Отозвать согласие':'Выбрать условия','btn-outline')).join('');
      actions = (c.ready?'':button('choose','Выбрать','btn-primary'))+
        (c.ready?button('return','Вернуться в кабинет','btn-outline'):leave)+
        button('ask-revoke','Отозвать согласие на обработку данных','privacy-link');
    }
    return '<div class="app-shell">'+renderTopbar(null, false, true)+'<main class="screen-scroll no-nav glass-edge-scroll privacy-scroll">'+
      '<section class="privacy-card">'+content+(p.error?'<p class="privacy-error" role="alert">'+esc(p.error)+'</p>':'')+
      '<div class="privacy-actions">'+actions+'</div></section></main></div>';
  }

  async function savePrivacyChoice(kind, yes) {
    const p=privacyPanel;
    if (!p || p.busy || typeof yes!=='boolean') return;
    const c=p.current;
    if (yes && !p.checked) return;
    if (kind==='ads' && !c.account) return;
    const decision={purpose:kind,accept:yes,version:c.versions[kind],revision:c.revision};
    const messenger=['whatsapp','telegram'].includes(kind);
    if(messenger)Object.assign(decision,{data:yes,data_version:c.versions[kind+'_data'],revision:c.msg_rev});
    if (kind==='ads') Object.assign(decision,{promotion:yes,promotion_version:c.versions.promotion});
    p.busy=true;
    p.error='';
    render();
    try {
      const result=readConsents(await api('me',{decision,consent_entry:privacyOrigin}));
      if (p !== privacyPanel) return;
      if ((messenger?result.messengers[kind]:result[kind]) !== yes) throw new Error('Сервер не подтвердил выбор.');
      if (kind==='account' && !yes) return performLogout();
      if (!result.ready || p.settings) {
        showConsents(result,p.settings);
        return;
      }
      privacyPanel=null;
      await bootstrapSession();
    } catch (err) {
      if (p !== privacyPanel) { render(); return; }
      if (err.status===409) {
        try {
          const fresh=readConsents(await api('me',{only_consents:true}));
          if (p === privacyPanel) showConsents(fresh,fresh.ready,'Условия или выбор изменились. Проверьте актуальные данные.');
          return;
        } catch (_e) {}
      }
      p.busy=false;
      p.error='Не удалось подтвердить сохранение. Проверьте соединение и повторите.';
      render();
    }
  }

  async function privacyAction(op) {
    if(guestDemo && op==='return'){privacyPanel=null;state.authStatus='authed';state.modal=null;render();return;}
    if (op==='open'||op==='booking') {
      const viewer=state.me;
      try {
        const c=readConsents(await api('me',{only_consents:true}));
        if (viewer===state.me && state.authStatus==='authed' &&
            (op==='booking'?viewer?.role==='guest' && state.booking.step===4:state.modal?.type==='logout')) {
          privacyOrigin=op==='booking'?'booking':'profile';
          showConsents(c,true);
        }
      } catch (err) { showToast(err.message,true); }
      return;
    }
    const p=privacyPanel;
    if (!p || p.busy) return;
    if(op==='msgsave'&&p.mode==='messenger'&&p.data&&p.checked)return savePrivacyChoice(p.channel,true);
    if(['msg-whatsapp','msg-telegram'].includes(op)&&p.mode==='settings'){
      p.channel=op.slice(4);
      if(p.current.messengers[p.channel])return savePrivacyChoice(p.channel,false);
      p.checked=p.data=false;p.mode='messenger';render();return;
    }
    if (op==='exit') return performLogout();
    if (op==='return' && p.current.ready) {
      privacyOrigin='login';
      privacyPanel=null;
      return bootstrapSession();
    }
    if (op==='account' && p.mode==='account') return savePrivacyChoice('account',true);
    if (op==='ads' && p.mode==='ads') return savePrivacyChoice('ads',p.chosen);
    if (op==='off' && p.mode==='settings') return savePrivacyChoice('ads',false);
    if (op==='revoke' && p.mode==='revoke') return savePrivacyChoice('account',false);
    p.mode=op==='choose'?'ads':op==='ask-revoke'?'revoke':'settings';
    p.checked=false;
    p.chosen=null;
    p.error='';
    render();
    const scroller=document.querySelector('.privacy-scroll');
    if (scroller) scroller.scrollTop=0;
  }

  function renderAuthScreen() {
    if (state.authStatus === 'consents' && privacyPanel) return privacyScreen();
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
      if (state.loginProvider === 'max') return '<div class="app-shell">' + renderTopbar(null, false, true) + '<main class="screen-scroll no-nav glass-edge-scroll"><div class="gate-wrap">' + renderMaxRequest() + '</div></main></div>';
      const waitPhone = Boolean(state.loginAwaitingPhone);
      const provTitle = isYa
        ? 'Подтвердите вход в Яндекс ID'
        : (waitPhone ? 'Поделитесь номером' : 'Подтвердите вход в Telegram');
      const provSub = isYa
        ? 'Выберите свой аккаунт на странице <strong>Яндекс ID</strong>, затем вернитесь в приложение.'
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
        '<p class="hero-window-sub">Выберите удобный способ входа.</p>' +
        renderAuthButtonsStack() +
        '<details class="auth-privacy"><summary>Как используются данные при входе</summary>' +
        'ИП Мосин Станислав Евгеньевич получает от выбранного сервиса ваш идентификатор и доступные данные профиля, включая номер телефона, если вы его предоставили.' + (state.maxEnabled ? ' Для входа через MAX бот запрашивает подтверждённый номер телефона, чтобы найти ваши записи.' : '') + ' Они нужны для входа и поиска учётной записи. Согласия для кабинета и рекламы оформляются отдельно. ' +
        'Для связи и записи без входа звоните <a href="tel:+79624476747">+7 962 447-67-47</a>.</details>' +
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
        '<div class="hero-window-title auth-welcome-title">Добро пожаловать</div>' +
        '<p class="hero-window-sub">' + (state.maxEnabled ? 'Быстрый вход без VPN через <strong>Яндекс ID</strong> или <strong>MAX</strong> — либо авторизация через Telegram. Перед открытием кабинета вы сможете проверить согласия.' : 'Войдите через <strong>Яндекс ID</strong> или Telegram. Перед открытием кабинета вы сможете проверить согласия.') + '</p>' +
        renderAuthButtonsStack() +
        '<details class="auth-privacy"><summary>Как используются данные при входе</summary>' +
        'ИП Мосин Станислав Евгеньевич получает от выбранного сервиса ваш идентификатор и доступные данные профиля, включая номер телефона, если вы его предоставили.' + (state.maxEnabled ? ' Для входа через MAX бот запрашивает подтверждённый номер телефона, чтобы найти ваши записи.' : '') + ' Они нужны для входа и поиска учётной записи. Согласия для кабинета и рекламы оформляются отдельно. ' +
        'Для связи и записи без входа звоните <a href="tel:+79624476747">+7 962 447-67-47</a>.</details>' +
        '</div>';
    }

    return (
      '<div class="app-shell">' +
      renderTopbar(null, false, true) +
      '<main class="screen-scroll no-nav glass-edge-scroll">' +
      '<div class="gate-wrap">' +
      '<div>' + content + '</div>' +
      (showCollage ? renderAuthLookbookCollage() : '') +
      '<div class="mono gate-footer-line" style="font-size:10.5px;color:var(--ink-faint);text-align:center;">Ежедневно 10:00–21:00 · Ставрополь, ул. Лермонтова, 343</div>' +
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
        '<img src="' + esc(photo) + '" alt="' + esc(name || '') + '" loading="lazy" data-img-fallback="block">' +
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

  function renderGuestPushPrompt(context) {
    if (!state.me || state.me.role !== 'guest' || guestDemo) return '';
    const mp = state.masterPush;
    const native = nativePushAvailable();
    if (!native && (androidPushBridge() || !directPushAvailable())) return '';
    const perm = !native && window.Notification ? Notification.permission : mp.permission;
    if (mp.subscribed || perm === 'denied' || mp.blocked) return '';
    const knownUnsubscribed = (!native && perm === 'default') || (mp.statusLoaded && !mp.subscribed && !mp.unavailable);
    if (!knownUnsubscribed && !mp.busy) return '';
    const isConfirm = context === 'confirm';
    return (
      '<div class="guest-push-prompt' + (isConfirm ? ' is-confirm' : '') + '">' +
      '<div class="guest-push-copy">' +
      '<span class="guest-push-bell" aria-hidden="true">' + navIconSVG('bell') + '</span>' +
      '<div>' +
      '<div class="guest-push-title">Уведомления о визите</div>' +
      '<div class="guest-push-sub">Напомним о записи на экран телефона — без спама</div>' +
      '</div>' +
      '</div>' +
      '<button type="button" class="guest-push-btn" data-act="enable-push" ' + (mp.busy || mp.testBusy ? 'disabled' : '') + '>' +
      (mp.busy ? 'Подключаем…' : 'Включить') +
      '</button>' +
      '</div>'
    );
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
      renderVisitAtmospherePicker(v.record_id, v.atmosphere) +
      (idx === 0 ? renderGuestPushPrompt('visit') : '') +
      '<div class="visit-actions">' +
      '<button type="button" class="btn btn-surface btn-sm" data-act="start-move" data-rid="' + esc(v.record_id) + '">Перенести</button>' +
      '<button type="button" class="btn btn-danger btn-sm" data-act="ask-cancel" data-rid="' + esc(v.record_id) + '">Отменить</button>' +
      '</div>' +
      '</div>'
    );
  }

  function masterRating(m) {
    const n = Number(m.rating);
    return n > 0 && n <= 5 ? n.toFixed(1) : '';
  }

  function renderMasterCard(m, isUsual, isSelected, rank) {
    const mid = Number(m.id);
    const rating = masterRating(m);
    const reviewButton = m.reviews_enabled === false ? '' :
      '<button type="button" class="master-rating" data-act="master-reviews" data-mid="' + mid + '" aria-haspopup="dialog" ' +
      'aria-label="Отзывы о мастере ' + esc(m.name) + (rating ? ', рейтинг ' + rating : '') + '">' +
      (rating ? '<strong><span aria-hidden="true">★</span> ' + rating + '</strong>' : '') +
      '<span>Отзывы</span></button>';
    return (
      '<div class="master-card' + (isSelected ? ' selected' : '') + '">' +
      renderMasterAvatar(m.photo || MASTER_PHOTOS_BY_ID[mid] || '', m.initials, m.name) +
      '<div class="master-info">' +
      '<button type="button" class="master-name" data-act="pick-master" data-mid="' + mid + '" aria-label="Записаться к мастеру ' + esc(m.name) + '">' +
      esc(m.name) + '</button>' +
      '<div class="master-rank">' + esc(rank || m.rank) + (isUsual && !rank ? ' · ваш мастер' : '') + '</div>' +
      '</div>' + reviewButton +
      '<span class="master-arrow" aria-hidden="true">' + navIconSVG('arrow') + '</span></div>'
    );
  }

  function reviewCount(n) {
    const last = n % 10;
    const teens = n % 100 >= 11 && n % 100 <= 14;
    return n + ' ' + (teens ? 'отзывов' : last === 1 ? 'отзыв' : last >= 2 && last <= 4 ? 'отзыва' : 'отзывов');
  }

  function renderReview(item) {
    const stars = Number(item.rating);
    const score = Number.isInteger(stars) && stars >= 1 && stars <= 5
      ? '<span role="img" aria-label="Оценка ' + stars + ' из 5">' + '★'.repeat(stars) + '☆'.repeat(5 - stars) + '</span>'
      : '';
    return '<li><div class="review-meta">' + score + '<time>' + esc(fmtDateHuman(item.date)) + '</time></div>' +
      '<p dir="auto">' + esc(item.text) + '</p></li>';
  }

  function openMasterReviews(mid) {
    const m = state.booking.masters.find((it) => Number(it.id) === mid);
    if (!m || m.reviews_enabled === false || document.querySelector('.reviews-sheet[open]')) return;
    const sheet = document.createElement('dialog');
    sheet.className = 'modal-sheet reviews-sheet';
    sheet.setAttribute('aria-labelledby', 'reviews-heading');
    sheet.innerHTML =
      '<div class="sheet-handle"></div><div class="reviews-head"><div>' +
      '<div class="section-label">Отзывы · YCLIENTS</div>' +
      '<h2 id="reviews-heading">' + esc(m.name) + '</h2></div>' +
      '<button type="button" class="btn-surface reviews-close" aria-label="Закрыть отзывы" autofocus>×</button></div>' +
      '<div class="reviews-summary"></div><div class="reviews-scroll">' +
      '<ul></ul><div class="reviews-status" role="status"></div>' +
      '<button type="button" class="btn btn-full btn-surface reviews-more" hidden></button></div>';
    const list = sheet.querySelector('ul');
    const status = sheet.querySelector('.reviews-status');
    const more = sheet.querySelector('.reviews-more');
    const close = sheet.querySelector('.reviews-close');
    const summary = sheet.querySelector('.reviews-summary');
    let page = 1;

    async function loadPage() {
      if (more.disabled) return;
      more.disabled = true;
      if (page === 1) more.hidden = true;
      else more.textContent = 'Загружаем…';
      status.textContent = page === 1 ? 'Загружаем отзывы…' : '';
      try {
        const result = await api('masters', { reviews_staff_id: mid, page });
        if (!sheet.open) return;
        if (Number(result.staff_id) !== mid || !Array.isArray(result.reviews)) throw new Error();
        const rating = masterRating(result);
        summary.textContent = (rating ? '★ ' + rating + '  ·  ' : '') + reviewCount(result.total);
        list.insertAdjacentHTML('beforeend', result.reviews.map(renderReview).join(''));
        status.textContent = list.children.length ? '' : 'У этого мастера пока нет отзывов с текстом.';
        more.hidden = !result.has_more;
        more.textContent = 'Показать ещё';
        page++;
      } catch (err) {
        if (!sheet.open) return;
        if (err.status === 401) {
          sheet.close();
          render();
          return;
        }
        status.textContent = err.code === 'reviews_hidden' ? 'Отзывы недоступны.' : 'Не удалось загрузить отзывы.';
        more.hidden = err.code === 'reviews_hidden';
        more.textContent = 'Повторить';
      } finally {
        more.disabled = false;
      }
    }

    more.addEventListener('click', loadPage);
    close.addEventListener('click', () => sheet.close());
    sheet.addEventListener('click', (event) => {
      if (event.target !== sheet) return;
      const bounds = sheet.getBoundingClientRect();
      if (event.clientY < bounds.top || event.clientX < bounds.left || event.clientX > bounds.right) sheet.close();
    });
    sheet.addEventListener('close', () => {
      sheet.remove();
      const trigger = document.querySelector('[data-act="master-reviews"][data-mid="' + mid + '"]');
      if (trigger && !document.querySelector('.reviews-sheet[open]')) trigger.focus({ preventScroll: true });
    }, { once: true });
    document.body.appendChild(sheet);
    sheet.showModal();
    loadPage();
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
      out += renderMasterCard(m, isUsual, isSel);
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
        renderRepeatShortcut(b) +
        renderStaffBookOtherShortcut(b) +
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
        (b.selectedServiceIds.length > 0
          ? '<button type="button" class="back-btn" data-act="toggle-multi">Сбросить (' + esc(b.selectedServiceIds.length) + ')</button>'
          : '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);white-space:nowrap;">Можно несколько</span>') +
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
        const guestBal = Math.max(0, Math.round(Number((state.card.data && state.card.data.loyalty && state.card.data.loyalty.balance) || 0)));
        const selectedCareCount = b.services.filter((s) => b.selectedServiceIds.includes(Number(s.id)) && isCareService(s.title)).length;
        const hasVisibleCare = visibleSvcs.some((s) => isCareService(s.title));
        if (b.serviceCategory === 'care') {
          html +=
            '<div class="care-points-banner">' +
            '<div class="care-points-banner-head">' +
            '<span class="svc-points-pill is-ready">1 балл = 1 ₽</span>' +
            '<span class="mono" style="font-size:11.5px;font-weight:600;">Ваш баланс: ' + esc(guestBal) + ' Б</span>' +
            '</div>' +
            '<div class="care-points-banner-text">' +
            (guestBal >= 100
              ? 'Накопленными баллами можно полностью оплатить доступную процедуру из раздела «Уход». <strong>За один раз бонусами можно оплатить только одну уходовую процедуру.</strong>'
              : 'Копите 5% кэшбэка с каждого визита и тратьте баллы на процедуры раздела «Уход» (от 100 Б). <strong>За один раз бонусами можно оплатить только одну уходовую процедуру.</strong>') +
            '</div>' +
            '</div>';
        }
        if (selectedCareCount >= 2) {
          html +=
            '<div class="loyalty-rule-callout is-emphasis">' +
            '<span class="loyalty-rule-dot" aria-hidden="true"></span>' +
            '<span>Выбрано несколько процедур «Уход»: бонусами за один раз можно оплатить только <strong>одну уходовую процедуру</strong>.</span>' +
            '</div>';
        } else if (b.serviceCategory !== 'care' && (selectedCareCount === 1 || hasVisibleCare)) {
          html +=
            '<div class="loyalty-rule-callout">' +
            '<span class="loyalty-rule-dot" aria-hidden="true"></span>' +
            '<span>Услуги «Уход» можно оплатить бонусами (1 Б = 1 ₽) — только <strong>одну уходовую процедуру за раз</strong>.</span>' +
            '</div>';
        }
        if (!filteredSvcs.length && b.serviceCategory !== 'all') {
          html += '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:8px;">В выбранной категории нет отдельных позиций — показан весь прайс мастера:</div>';
        }
        html += '<div class="service-list">';
        for (const s of visibleSvcs) {
          const isSel = b.selectedServiceIds.includes(Number(s.id));
          const isCare = isCareService(s.title);
          const priceVal = Number(s.price_min || 0);
          const canPayPoints = isCare && priceVal > 0 && guestBal >= priceVal;
          html +=
            '<button type="button" class="service-card ' + (isSel ? 'selected' : '') + '" data-act="pick-service" data-sid="' + esc(s.id) + '">' +
            '<div style="min-width:0;">' +
            '<div class="service-title">' + (isSel ? '✓ ' : '') + esc(s.title) + '</div>' +
            '<div class="service-meta-row">' +
            '<span class="service-meta">' + esc(s.duration_min) + ' мин</span>' +
            (isCare
              ? '<span class="svc-points-pill' + (canPayPoints ? ' is-ready' : '') + '">' +
                (canPayPoints ? 'Доступно за баллы' : 'Можно за баллы') +
                '</span>'
              : '') +
            '</div>' +
            '</div>' +
            '<div class="service-price">' + esc(fmtRub(s.price_min)) + '</div>' +
            '</button>';
        }
        html += '</div>';
        if (b.selectedServiceIds.length > 0) {
          const selSvcs = b.services.filter((s) => b.selectedServiceIds.includes(Number(s.id)));
          const sum = selSvcs.reduce((a, x) => a + Number(x.price_min || 0), 0);
          const mins = selSvcs.reduce((a, x) => a + Number(x.duration_min || 0), 0);
          const cntLabel = selSvcs.length > 1 ? (esc(selSvcs.length) + ' усл. · ') : '';
          const minsLabel = mins > 0 ? (' · ' + esc(mins) + ' мин') : '';
          html +=
            '<div class="multi-proceed-bar">' +
            '<button type="button" class="hero-cta-pill" data-act="proceed-multi">Выбрать время · ' +
            cntLabel + esc(fmtRub(sum)) + minsLabel + ' <span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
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
        '<div class="book-head book-time-summary">' +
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

      if (b.repeatMode && !b.rescheduleRecord && b.services.length > 0) {
        const baseSet = new Set((b.repeatBaseIds || []).map(Number));
        const addonCandidates = b.services
          .filter((s) => !baseSet.has(Number(s.id)))
          .sort((a, x) => {
            const ac = isCareService(a.title || '') ? 0 : 1;
            const xc = isCareService(x.title || '') ? 0 : 1;
            if (ac !== xc) return ac - xc;
            return Number(a.price_min || 0) - Number(x.price_min || 0);
          });
        if (addonCandidates.length > 0) {
          const pickedAddons = addonCandidates.filter((s) => (b.repeatAddonIds || []).includes(Number(s.id)));
          const addonsSum = pickedAddons.reduce((a, x) => a + Number(x.price_min || 0), 0);
          const guestBal = Number((state.card.data && state.card.data.loyalty && state.card.data.loyalty.balance) || 0);
          html +=
            '<div class="repeat-addons-box' + (b.repeatAddonsOpen ? ' is-open' : '') + '">' +
            '<button type="button" class="repeat-addons-toggle" data-act="toggle-repeat-addons" aria-expanded="' + (b.repeatAddonsOpen ? 'true' : 'false') + '">' +
            '<span class="repeat-addons-copy">' +
            '<strong>' +
            (pickedAddons.length
              ? ('Доп на этот раз: +' + esc(pickedAddons.length) + ' · +' + esc(fmtRub(addonsSum)))
              : '+ Добавить доп. услугу на этот раз') +
            '</strong>' +
            '<small>Разово — в «Мне как в прошлый раз» не сохранится</small>' +
            '</span>' +
            '<span class="repeat-addons-chev" aria-hidden="true">' + (b.repeatAddonsOpen ? '▴' : '▾') + '</span>' +
            '</button>';
          if (b.repeatAddonsOpen) {
            html += '<div class="repeat-addons-list">';
            for (const s of addonCandidates) {
              const sidNum = Number(s.id);
              const isPicked = (b.repeatAddonIds || []).includes(sidNum);
              const isCare = isCareService(s.title || '');
              const pVal = Number(s.price_min || 0);
              const canPts = isCare && pVal > 0 && guestBal >= pVal;
              html +=
                '<button type="button" class="repeat-addon-row' + (isPicked ? ' selected' : '') + '" data-act="toggle-repeat-addon" data-sid="' + esc(sidNum) + '">' +
                '<span class="repeat-addon-main">' +
                '<span class="repeat-addon-title">' + (isPicked ? '✓ ' : '+ ') + esc(s.title) + '</span>' +
                '<span class="repeat-addon-meta">' + esc(s.duration_min) + ' мин' +
                (isCare ? (' · ' + (canPts ? 'можно за баллы' : 'уход за баллы')) : '') +
                '</span>' +
                '</span>' +
                '<span class="repeat-addon-price">+' + esc(fmtRub(s.price_min)) + '</span>' +
                '</button>';
            }
            html += '</div>';
          }
          html += '</div>';
        }
      }

      const chosenCareCount = chosenSvcs.filter((s) => isCareService(s.title || '')).length;
      if (!b.rescheduleRecord && chosenCareCount >= 1) {
        html +=
          '<div class="loyalty-rule-callout' + (chosenCareCount >= 2 ? ' is-emphasis' : '') + '">' +
          '<span class="loyalty-rule-dot" aria-hidden="true"></span>' +
          '<span>' +
          (chosenCareCount >= 2
            ? 'В записи несколько процедур «Уход»: бонусами за один раз можно оплатить только <strong>одну уходовую процедуру</strong>.'
            : 'Уходовую процедуру можно оплатить бонусами (при достаточном балансе) — только <strong>одну процедуру за раз</strong>.') +
          '</span>' +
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
            '<button type="button" class="slot-btn' + (b.invitation && !b.rescheduleRecord && Number(b.selectedMaster?.id)===b.invitation.staff && b.invitation.slot===b.selectedDate+'T'+sl?' mg-slot':'') + '" data-act="commit-slot" data-time="' + esc(sl) + '" ' +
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
        renderVisitAtmospherePicker(cv.record_id, cv.atmosphere) +
        renderGuestPushPrompt('confirm') +
        '<div style="display:flex;gap:8px;margin-top:14px;">' +
        '<button type="button" class="btn btn-primary" style="flex:1;" data-act="go-tab" data-tab="records">Мои записи</button>' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="new-booking">На главную</button>' +
        '</div>' +
        (cv.kind!=='moved' && state.me?.role==='guest' ?
          '<div class="privacy-actions"><button type="button" class="btn btn-full btn-outline" data-act="privacy-booking">'+
          (state.me.consents?.ads?'Настроить предложения':'Акции и предложения · по желанию')+'</button></div>':'') +
        '</div>'
      );
    }

    return html;
  }

  function renderHomeLoyaltyBar(bal, rate, extraStyle) {
    const careItems = getCareBonusCatalog();
    const minPrice = careItems.length ? careItems[0].price : 100;
    const unlockedCount = careItems.filter((c) => bal >= c.price).length;
    const pct = bal > 0 ? Math.max(10, Math.min(100, Math.round((bal / 1200) * 100))) : 12;
    let hint = '';
    if (unlockedCount > 0) {
      hint = 'Хватает на «Уход» (' + unlockedCount + ' усл.) · 1 процедура за раз →';
    } else if (bal > 0) {
      hint = 'На «Уход» (1 процедура за раз) · ещё ' + (minPrice - bal) + ' Б →';
    } else {
      hint = 'На «Уход» · 1 процедура за раз за баллы (1 Б = 1 ₽) →';
    }
    return (
      '<button type="button" class="home-loyalty-row' + (unlockedCount > 0 ? ' has-care-ready' : '') + '"' +
      (extraStyle ? ' style="' + extraStyle + '"' : '') +
      ' data-act="open-loyalty-care" aria-haspopup="dialog">' +
      '<div class="home-loyalty-main">' +
      '<span class="home-loyalty-track"><span class="home-loyalty-fill" style="width:' + pct + '%;"></span></span>' +
      '<span class="home-loyalty-text">' + esc(bal) + ' Б · кэшбэк ' + esc(rate) + '%</span>' +
      '</div>' +
      '<div class="home-loyalty-sub">' +
      (unlockedCount > 0 ? '<span class="home-loyalty-dot" aria-hidden="true"></span>' : '') +
      '<span>' + esc(hint) + '</span>' +
      '</div>' +
      '</button>'
    );
  }

  function renderGuestLoyaltyCareCard(balance, ratePct) {
    const careItems = getCareBonusCatalog();
    const unlocked = careItems.filter((c) => balance >= c.price);
    return (
      '<div class="atile loyalty-care-card">' +
      '<div class="loyalty-care-head">' +
      '<div style="min-width:0;">' +
      '<p class="eyebrow">Бонусные баллы · 1 балл = 1 ₽</p>' +
      '<div class="loyalty-care-title">Тратятся на процедуры блока «Уход»</div>' +
      '</div>' +
      '<span class="badge ' + (unlocked.length ? 'badge-accent' : '') + '">' +
      (unlocked.length ? ('Доступно: ' + unlocked.length) : (esc(balance) + ' Б')) +
      '</span>' +
      '</div>' +
      '<p class="loyalty-care-desc">С каждого визита возвращается ' + esc(ratePct) + '% баллами. Накопленными баллами можно полностью оплатить доступную процедуру из блока «Уход».</p>' +
      '<div class="loyalty-rule-callout">' +
      '<span class="loyalty-rule-dot" aria-hidden="true"></span>' +
      '<span>За один раз бонусами можно оплатить только <strong>одну уходовую процедуру</strong>.</span>' +
      '</div>' +
      '<div class="loyalty-care-grid">' +
      careItems.map((item) => {
        const ready = balance >= item.price;
        const diff = Math.max(0, item.price - balance);
        return (
          '<div class="loyalty-care-item' + (ready ? ' is-ready' : '') + '">' +
          '<div class="loyalty-care-item-name">' + esc(item.title) + '</div>' +
          '<div class="loyalty-care-item-meta">' +
          '<span class="mono">' + esc(item.price) + ' Б</span>' +
          '<span class="loyalty-care-status">' + (ready ? 'Доступно' : ('Ещё ' + diff + ' Б')) + '</span>' +
          '</div>' +
          '</div>'
        );
      }).join('') +
      '</div>' +
      '<div style="display:flex;gap:8px;margin-top:12px;">' +
      '<button type="button" class="btn btn-primary btn-sm" style="flex:1;" data-act="start-care-booking">Выбрать «Уход» в записи →</button>' +
      '</div>' +
      '</div>'
    );
  }
  function renderDuoHomeCompanionPane(b, cd, upcoming, role) {
    const d = cd || {};
    const loyalty = d.loyalty || {};
    const bal = Math.max(0, Math.round(Number(loyalty.balance || 0)));
    const rate = Number(loyalty.rate_pct || 5);
    const visitsCount = Number(d.completed_visits || 0);
    const statusLabel = d.status_label || (visitsCount >= 2 ? 'Постоянник' : 'Новенький');
    const cabinetTargetTab = (role === 'master' || role === 'owner' || role === 'admin') ? 'schedule' : 'card';
    const guestName = firstNameOf((state.me && state.me.display_name) || d.client_name || 'Гость', 'Гость');

    let right = '';
    if (upcoming.length > 0) {
      right += renderUpcomingVisitCard(upcoming[0], 0);
    } else {
      right += renderGuestPushPrompt('home') +
        '<div class="duo-studio-card">' +
        '<div class="duo-studio-head">' +
        '<span class="eyebrow">iPhone Duo · Быстрая запись</span>' +
        '<span class="badge badge-accent">3 шага</span>' +
        '</div>' +
        '<div class="duo-studio-title">Выберите мастера на левом экране</div>' +
        '<p class="duo-studio-desc">Прайс и свободные слоты YClients откроются сразу здесь на правом дисплее — без лишних переходов.</p>' +
        '<div class="duo-step-pills">' +
        '<span class="duo-step-pill is-on">01 Мастер</span>' +
        '<span class="duo-step-pill">02 Услуга</span>' +
        '<span class="duo-step-pill">03 Время</span>' +
        '</div>' +
        '</div>';
    }

    right +=
      '<div class="duo-club-pass">' +
      '<div class="duo-pass-top">' +
      '<div>' +
      '<span class="eyebrow">Карта гостя · Мужская Эстетика</span>' +
      '<div class="duo-pass-name">' + esc(guestName) + '</div>' +
      '</div>' +
      '<span class="badge ' + (visitsCount >= 2 ? 'badge-accent' : '') + '">' + esc(statusLabel) + ' · ' + esc(visitsCount) + ' виз.</span>' +
      '</div>' +
      renderHomeLoyaltyBar(bal, rate, 'margin:10px 0 0;') +
      '</div>';

    right +=
      '<div class="quick-4-grid duo-quick-grid">' +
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

    right +=
      '<div class="duo-salon-meta">' +
      '<div><strong>Ставрополь, ул. Лермонтова, 343</strong><span>Ежедневно 10:00–21:00 · МСК</span></div>' +
      '<button type="button" class="back-btn" data-act="go-tab" data-tab="chat">MAYA AI →</button>' +
      '</div>';

    return right;
  }

  function renderDuoWizardSummaryPane(b) {
    const usual = findUsualMaster();
    const m = b.selectedMaster;
    const selServices = (b.services || []).filter((s) => b.selectedServiceIds.includes(Number(s.id)));
    const totalRub = selServices.reduce((acc, s) => acc + Number(s.price_min || 0), 0);
    const totalMin = selServices.reduce((acc, s) => acc + Number(s.duration_min || 0), 0);

    let left =
      '<div class="duo-studio-card">' +
      '<div class="duo-studio-head">' +
      '<span class="eyebrow">Сводка визита · YClients</span>' +
      '<button type="button" class="back-btn" data-act="close-book-wizard">Закрыть</button>' +
      '</div>' +
      '<div class="duo-studio-title">' + esc(b.rescheduleRecord ? 'Перенос записи' : 'Запись в 3 нажатия') + '</div>';

    if (m) {
      const mPhoto = m.photo || MASTER_PHOTOS_BY_ID[Number(m.id)] || '';
      left +=
        '<div class="duo-summary-row">' +
        renderMasterAvatar(mPhoto, m.initials, m.name) +
        '<div style="min-width:0;flex:1;">' +
        '<div style="font-weight:600;font-size:14px;">' + esc(m.name) + '</div>' +
        '<div class="mono" style="font-size:11px;color:var(--ink-dim);">' + esc(m.rank || 'Мужской мастер') + '</div>' +
        '</div>' +
        (b.step > 1 && !b.rescheduleRecord ? '<button type="button" class="back-btn" data-act="book-step" data-step="1">Сменить</button>' : '') +
        '</div>';
    } else {
      left += '<p class="duo-studio-desc">Выберите мастера справа или из команды ниже.</p>';
    }

    if (selServices.length) {
      left +=
        '<div class="data-row" style="margin-top:10px;"><span style="color:var(--ink-dim);">Услуги (' + selServices.length + ')</span>' +
        '<span class="mono">' + esc(totalMin) + ' мин · ' + esc(fmtRub(totalRub)) + '</span></div>' +
        '<div style="font-size:12.5px;color:var(--ink);margin-top:4px;line-height:1.45;">' +
        esc(selServices.map((s) => s.title).join(', ')) + '</div>';
    }

    if (b.selectedDate) {
      left += '<div class="data-row" style="margin-top:8px;"><span style="color:var(--ink-dim);">Дата</span><span class="mono">' + esc(fmtDateHuman(b.selectedDate)) + '</span></div>';
    }
    left += '</div>';

    if (!b.rescheduleRecord && b.step >= 2) {
      left +=
        '<div class="section-head-row" style="margin-top:12px;"><span class="section-label">Быстрая смена мастера</span></div>' +
        renderMasterListCards(b, usual && usual.id);
    }
    return left;
  }

  function renderUnifiedHomeTab() {
    const b = state.booking;
    const cd = state.card.data;
    const upcoming = (cd && cd.upcoming) || [];
    const role = (state.me && state.me.role) || 'guest';
    const duo = isDuoUnfolded();
    let html = renderPhoneLinkBanner();

    if(role==='guest'&&!b.wizardOpen&&state.me.visit_offer?.booked)html+=visitPass(state.me.visit_offer);
    if(role==='guest'&&!b.wizardOpen&&b.step<=1&&!upcoming.length&&!b.rescheduleRecord)html+=inviteBanner();
    if(role==='guest'&&b.wizardOpen&&b.invitation&&!b.rescheduleRecord&&b.step<4&&state.me?.consents?.ads)
      html+='<div class="gf-row mg-invite">'+giftNote(b.invitation.text+' Время не забронировано.')+'</div>';
    if (b.wizardOpen || b.step > 1 || b.rescheduleRecord) {
      if (duo) {
        return html +
          '<div class="duo-split-screen duo-wizard-split">' +
          '<section class="duo-pane duo-pane-left">' + renderDuoWizardSummaryPane(b) + '</section>' +
          '<section class="duo-pane duo-pane-right">' + renderBookingWizard(b) + '</section>' +
          '</div>';
      }
      return html + renderBookingWizard(b);
    }
    if (!upcoming.length) html+=haircutNotice();

    // 1. Карточка «БЛИЖАЙШЕЕ ОКНО» с капсулой «ЗАПИСАТЬСЯ →» (в точности по эталонному скрину)
    const windowTitle = b.nearestLabel || 'Сегодня, 10:00–21:00';
    let leftCol =
      '<div class="hero-window-card">' +
      '<p class="eyebrow">Ближайшее окно</p>' +
      '<div class="hero-window-title">' + esc(windowTitle) + '</div>' +
      '<p class="hero-window-sub">Онлайн-запись за минуту</p>' +
      '<button type="button" class="hero-cta-pill" data-act="open-book-wizard">' +
      '<span>Записаться</span>' +
      '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
      '</button>' +
      '</div>';

    // Если есть предстоящая запись на обычном экране — показываем сразу под карточкой записи, иначе — компактную плашку пушей
    if (!duo && upcoming.length > 0) {
      leftCol += renderUpcomingVisitCard(upcoming[0], 0);
    } else if (!duo) {
      leftCol += renderGuestPushPrompt('home');
    }

    // 2. Пилюли «УСЛУГИ» (Стрижка / Борода / Уход / Камуфляж)
    leftCol +=
      '<div class="section-head-row" style="margin-top:6px;">' +
      '<span class="section-label">Услуги</span>' +
      '</div>' +
      '<div class="chip-row">';
    for (const ch of HOME_SERVICE_CHIPS) {
      leftCol +=
        '<button type="button" class="service-pill-chip" data-act="home-service-chip" data-cat="' + esc(ch.key) + '">' +
        esc(ch.label) +
        '</button>';
    }
    leftCol += '</div>';

    // 3. Карточка «Ваш мастер» + разворот всех 5 мастеров для записи в 3 нажатия
    const usual = findUsualMaster();
    const pendingCompactMaster = (!usual && !state.card.initialSettled && b.masters.length > 0) ? b.masters[0] : null;
    if (!duo && (usual || pendingCompactMaster) && !b.showAllMastersOnHome) {
      const cardMaster = usual || pendingCompactMaster;
      leftCol += renderMasterCard(cardMaster, Boolean(usual), false, usual ? 'Ваш постоянный мастер' : cardMaster.rank) +
        '<div style="display:flex;justify-content:flex-end;margin:6px 4px 2px;">' +
        '<button type="button" class="section-action" data-act="toggle-home-masters">Все мастера (5) →</button>' +
        '</div>';
    } else {
      leftCol +=
        '<div class="section-head-row" style="margin-top:6px;">' +
        '<span class="section-label">Команда мастеров</span>' +
        (!duo && usual
          ? '<button type="button" class="section-action" data-act="toggle-home-masters">Свернуть</button>'
          : '<span class="section-action">5 мастеров</span>') +
        '</div>' +
        renderMasterListCards(b, usual && usual.id);
    }

    if (duo) {
      return html +
        '<div class="duo-split-screen duo-home-split">' +
        '<section class="duo-pane duo-pane-left">' + leftCol + '</section>' +
        '<aside class="duo-pane duo-pane-right">' + renderDuoHomeCompanionPane(b, cd, upcoming, role) + '</aside>' +
        '</div>';
    }

    html += leftCol;

    // 4. Полоса бонусов и кэшбэка 5% с расшифровкой траты на раздел «Уход»
    const bal = Math.max(0, Math.round(Number((cd && cd.loyalty && cd.loyalty.balance) || 0)));
    const rate = Number((cd && cd.loyalty && cd.loyalty.rate_pct) || 5);
    html += renderHomeLoyaltyBar(bal, rate, '');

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
    if (!state.card.data) html+=previewButton()+haircutCard();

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
      '<div class="club-pass-metric-val">' + esc(balance) + ' Б</div>' +
      '<div class="club-pass-metric-note">На «Уход» · 1 за раз · кэшбэк ' + esc(ratePct) + '%</div>' +
      '</div>' +
      '</div>' +
      '</div>';

    html += renderGuestLoyaltyCareCard(balance, ratePct);

    html+=previewButton()+haircutCard();

    // Рабочий доступ в профиле для Мастера и Руководителя
    const curRole = (state.me && state.me.role) || 'guest';
    if (curRole === 'master') {
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Рабочий кабинет мастера</p><div style="font-weight:600;font-size:13.5px;margin-top:2px;">График YClients, зарплата и Push</div></div>' +
        '<span class="badge badge-accent">Мастер</span>' +
        '</div>' +
        '<div class=" cabinet-quick-grid is-3col" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;">' +
        '<button type="button" class="btn btn-primary btn-sm" style="padding-inline:6px;letter-spacing:.06em;" data-act="go-tab" data-tab="schedule">График</button>' +
        '<button type="button" class="btn btn-surface btn-sm" style="padding-inline:6px;letter-spacing:.06em;" data-act="go-tab" data-tab="salary">Зарплата</button>' +
        '<button type="button" class="btn btn-surface btn-sm" style="padding-inline:6px;letter-spacing:.06em;" data-act="go-tab" data-tab="notifications">Push</button>' +
        '</div>' +
        '</div>';
    } else if (curRole === 'admin') {
      html +=
        '<div class="atile">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">' +
        '<div><p class="eyebrow">Кабинет администратора</p><div style="font-weight:600;font-size:13.5px;margin-top:2px;">График, уведомления и проверка QR</div></div>' +
        '<span class="badge badge-accent">Админ</span>' +
        '</div>' +
        '<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;">' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="go-tab" data-tab="schedule">График</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="salary">Зарплата</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="shifts">Смены</button>' +
        '<button type="button" class="btn btn-surface btn-sm" data-act="go-tab" data-tab="notifications">Push</button>' +
        '</div>' + adminScanners() +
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
    html += giftButton('mine','Открыть сертификаты и QR');
    if (!d.certificates || !d.certificates.length) {
      html += '<div class="card-subtle" style="color:var(--ink-dim);font-size:13px;">Здесь можно открыть QR-код, проверить остаток или скопировать ссылку на подарок.</div>';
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

    // Магазин онлайн · ЮKassa (электронные подарочные сертификаты)
    const cat = d.catalog || { certificates: [] };
    html +=
      '<div id="guest-shop-section" class="section-head-row"><h3 class="section-label">Магазин · Сертификаты</h3><span class="section-rule"></span></div>' +
      '<div class="atile">' +
      '<div style="font-size:12.5px;color:var(--ink-dim);margin-bottom:12px;">Сертификат действует 12 месяцев с покупки. После оплаты вы сможете отправить ссылку на подарок в любом мессенджере.</div>' +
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
      '<p class="gf-note" style="text-align:center;margin:14px 0 0">MAYA · '+esc(document.querySelector('meta[name="me-build"]')?.content||'')+'</p>' +
      '</div>';

    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ЧАТ: ТОЛЬКО AI-АССИСТЕНТ MAYA (ЗАПИСЬ И КОНСУЛЬТАЦИИ В YCLIENTS)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderChatActionBtn(m) {
    if(m.action?.type==='growth'&&mayUseWorkChat())return approvalInChat(m)+'<button type="button" class="chat-action-btn" data-act="ceo-plan">План и приглашения →</button>';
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
    if (actType === 'open_cabinet' || widget === 'mybookings' || widget === 'history') {
      return '<button type="button" class="chat-action-btn" data-act="go-tab" data-tab="records">' + esc((act && act.label) || 'Мои записи') + ' →</button>';
    }
    if (widget === 'referral') {
      return '<button type="button" class="chat-action-btn" data-act="open-friends">Приведи друга →</button>';
    }
    if (widget === 'loyalty') {
      return '<button type="button" class="chat-action-btn" data-act="open-loyalty-care">Бонусы и услуги «Уход» →</button>';
    }
    return '';
  }

  // Keep the message list full-height under the two translucent surfaces.
  // Only a verified text draft goes through the regular dialogue and action handlers.
  let mayaRecording = null, voiceDraft = null, voicePlaying = null, speechApiBlocked = false;
  const VOICE_MAX_SEC = 60;
  const VOICE_SILENCE_MS = 1750;
  const voiceClips = new Map(); // bounded, per open chat only, never persisted
  const VoiceContext = window.AudioContext || window.webkitAudioContext;
  const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition || null;
  const voiceTime = (seconds) => {
    const s = Math.max(0, Math.floor(seconds));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  };

  function polishMayaTranscript(rawText) {
    let t = String(rawText || '').replace(/\s+/g, ' ').trim();
    if (!t) return '';
    t = t.replace(/^\s*мая(?=(?:\s+|[,!.?:;]|$))/i, 'Майя');
    t = t.replace(/\b(?:(?:вай|уай|ай|ю)\s*клиентс|иклиентс|иглиентс|уайклиентс|вайклиентс|y\s+clients)\b/gi, 'YClients');
    t = t.replace(/\b(алексе(й|я|ю|ем|е))\s+дарь(я|и|е|ю|ей)\b/gi, (_m, _a, end) => {
      const e = String(end || '').toLowerCase();
      const dMap = { 'й': 'Дарма', 'я': 'Дармы', 'ю': 'Дарме', 'ем': 'Дармой', 'е': 'Дарме' };
      return 'Алексе' + e + ' ' + (dMap[e] || 'Дарма');
    });
    t = t.replace(/\b(к|у)\s+дарь(е|и)\b/gi, (_m, prep, end) => prep + ' ' + (String(end).toLowerCase() === 'е' ? 'Дарме' : 'Дармы'));
    t = t.replace(/\b(стас(а|у|ом|е)?)\s+мосин[ауомеы]?\b/gi, (_m, _s, end) => {
      const e = String(end || '').toLowerCase();
      const mMap = { '': 'Мосин', 'а': 'Мосина', 'у': 'Мосину', 'ом': 'Мосиным', 'е': 'Мосине' };
      return 'Стас' + e + ' ' + (mMap[e] || 'Мосин');
    });
    t = t.replace(/\bч[уе]рсинов(а|у|ым|е)?\b/gi, (_m, end) => 'Чурсинов' + String(end || '').toLowerCase());
    t = t.replace(/\bтретьяков(а|у|ым|е)?\b/gi, (_m, end) => 'Третьяков' + String(end || '').toLowerCase());
    t = t.replace(/\bкиянск(ий|ого|ому|им|ом)\b/gi, (_m, end) => 'Киянск' + String(end || '').toLowerCase());
    t = t.replace(/\bдарм(а|ы|е|у|ой)\b/gi, (_m, end) => 'Дарм' + String(end || '').toLowerCase());
    if (/^[а-яёa-z]/.test(t)) t = t.charAt(0).toUpperCase() + t.slice(1);
    return t;
  }

  function micMarkup(){
    return '<button type="button" class="maya-mic" aria-label="Голосовой ввод" '+
      (state.chat.needsConsent||mayaBusy()?'disabled':'')+'><svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="8.5" y="2.2" width="7" height="13" rx="3.5"/><path d="M5 10.5v1a7 7 0 0 0 14 0v-1M12 18.5V22"/></svg></button>'+
      '<div class="maya-rec" hidden></div>';
  }
  function voiceLabel(el,text){el.textContent=text;el.setAttribute('aria-label',text)}
  function endPlayback(){
    const p=voicePlaying;
    voicePlaying=null;
    if(!p)return;
    p.source.onended=null;
    try{p.source.stop()}catch(_){}
    void p.context.close().catch(()=>{});
    voiceLabel(p.button,p.label);
  }
  async function playClip(clip,button){
    const toggle=voicePlaying?.button===button;
    endPlayback();
    if(toggle)return;
    try{
      const context=new VoiceContext(),source=context.createBufferSource();
      const playback={context,source,button,label:button.textContent};
      voicePlaying=playback;
      source.buffer=clip; source.connect(context.destination);
      source.onended=()=>{if(voicePlaying===playback)endPlayback()};
      await context.resume();
      if(voicePlaying===playback){source.start();voiceLabel(button,'Стоп')}
    }catch(_){endPlayback();voiceLabel(button,'Повторить')}
  }
  function takeVoiceClip(text){
    const d=voiceDraft;
    voiceDraft=null;
    if(d && d.mode===state.chat.aiMode && d.viewer===state.me && d.text===text)return d.clip;
  }
  function keepVoiceClip(m,clip){
    if(!clip||!inMaya()||document.hidden)return;
    if(voiceClips.size>=5)voiceClips.delete(voiceClips.keys().next().value);
    voiceClips.set(m,clip);
  }
  function clipMarkup(m,i){
    const clip=voiceClips.get(m);
    return clip?'<button class="maya-clip" type="button" data-clip="'+i+'">▶ Голосовое · '+voiceTime(Math.ceil(clip.duration))+'</button>':'';
  }
  function stopCapture(v){
    clearInterval(v.timer);
    clearTimeout(v.timeout);
    clearTimeout(v.silenceTimer);
    if(v.speechRec){
      const sr=v.speechRec;
      v.speechRec=null;
      sr.onresult=null;
      sr.onerror=null;
      sr.onend=null;
      try{sr.stop()}catch(_){}
    }
    if(v.meter){
      void v.meter.close().catch(()=>{});
      v.meter=null;
    }
    if(v.recorder?.state==='recording')try{v.recorder.stop()}catch(_){}
    v.stream?.getTracks().forEach(track=>track.stop());
  }
  function clearRecording(v=mayaRecording){
    if(!v||v!==mayaRecording)return;
    mayaRecording=null;
    endPlayback();
    stopCapture(v);
    delete v.form.dataset.mic;
    v.field.disabled=v.disabled;
    v.pill.classList.remove('is-recording');
    v.panel.hidden=true;
    v.panel.replaceChildren();
    fitMayaDraft(v.field);
  }
  function forgetAudio(){
    if (typeof closeMayaLive === 'function') closeMayaLive();
    clearRecording();
    endPlayback();
    voiceClips.clear();
    voiceDraft=null;
    document.querySelectorAll('.maya-clip,.maya-transcribed').forEach(el=>el.remove());
  }
  window.addEventListener('pagehide',forgetAudio);
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden)return;
    if(mayaRecording?.form.dataset.mic==='request'){
      endPlayback();voiceClips.clear();voiceDraft=null;
      document.querySelectorAll('.maya-clip').forEach(el=>el.remove());
      return;
    }
    forgetAudio();
  });
  function recordingCurrent(v){
    return mayaRecording===v && v.form.isConnected && v.viewer===state.me &&
      v.mode===state.chat.aiMode && v.turns===state.chat.aiMessages &&
      !document.hidden && inMaya() && !state.chat.needsConsent;
  }
  function bindRecording(box){
    endPlayback();
    if(mayaRecording && !recordingCurrent(mayaRecording))clearRecording();
    if(!box||!inMaya()){forgetAudio();return}
    for(const m of voiceClips.keys())if(!state.chat.aiMessages.includes(m))voiceClips.delete(m);
    if(voiceDraft&&voiceDraft.field&&!voiceDraft.field.isConnected)voiceDraft=null;
    box.querySelectorAll('.maya-clip').forEach(button=>{
      const msg=state.chat.aiMessages[+button.dataset.clip];
      button.onclick=()=>{if(inMaya()&&voiceClips.has(msg))void playClip(voiceClips.get(msg),button)};
    });
    const mic=box.closest('.chat-viewport')?.querySelector('.maya-mic:not(.is-live-mic)');
    if(mic)mic.onclick=()=>void startRecording(mic);
  }
  function recButton(v,label,fn,kind,path){
    const button=document.createElement('button');
    button.type='button';
    button.className='voice-'+kind;
    button.setAttribute('aria-label',label);
    button.setAttribute('title',label);
    if(path){
      button.innerHTML='<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="'+path+'"/></svg>';
    }else button.textContent=label;
    button.onclick=()=>{
      if(!recordingCurrent(v)){clearRecording(v);return}
      if(button.isConnected)fn(button);
    };
    return button;
  }
  function recPanel(v,text,choices=[]){
    const p=v.panel;
    p.hidden=false;
    p.classList.toggle('has-choices',choices.length>0);
    p.replaceChildren(recButton(v,'Отменить голосовой ввод',()=>clearRecording(v),'discard','M6 6l12 12M18 6L6 18'));
    const description=document.createElement('span');
    description.setAttribute('role','status');
    description.textContent=text;
    p.append(description);
    for(const choice of choices)p.append(recButton(v,...choice));
    return description;
  }

  function deliverDictatedText(v, rawTranscript, autoSend) {
    const clean = polishMayaTranscript(rawTranscript);
    if (!clean) {
      if (v.clip) reviewVoice(v, 'Не расслышала. Попробуйте ещё раз.');
      else recPanel(v, 'Речь не распознана. Попробуйте ещё раз.', [['Повторить', () => { clearRecording(v); const m = v.form.querySelector('.maya-mic'); if (m) void startRecording(m); }, 'text']]);
      return;
    }
    const next = [v.prefixDraft, clean].filter(Boolean).join(' ').trim();
    if (v.field.maxLength > 0 && next.length > v.field.maxLength) {
      if (v.clip) reviewVoice(v, 'Слишком длинный текст. Сократите черновик.');
      else recPanel(v, 'Превышен лимит длины сообщения.');
      return;
    }
    const clipRef = v.clip || null;
    const viewerRef = v.viewer;
    const modeRef = v.mode;
    const fieldRef = v.field;
    clearRecording(v);

    fieldRef.value = next;
    state.chat.draft = next;
    if (state.chat.aiMode === 'client') safeStorageSet(STORAGE_KEYS.chatDraft, next);
    fieldRef.dispatchEvent(new Event('input', { bubbles: true }));
    if (clipRef) {
      voiceDraft = { clip: clipRef, text: next, viewer: viewerRef, mode: modeRef, field: fieldRef };
    }
    fitMayaDraft(fieldRef);

    if (autoSend && !state.chat.sending) {
      try { if (window.__nativeHaptic) window.__nativeHaptic('medium'); } catch (_) {}
      void sendAiChatMessage();
    } else {
      if (clipRef && v.pill.isConnected) {
        const preview = document.createElement('button');
        preview.type = 'button';
        preview.className = 'maya-transcribed voice-preview';
        preview.textContent = '▶  Прослушать · ' + voiceTime(Math.ceil(clipRef.duration));
        preview.onclick = () => { if (voiceDraft?.field === fieldRef && inMaya()) void playClip(clipRef, preview); };
        v.pill.prepend(preview);
      }
      try { fieldRef.focus({ preventScroll: true }); } catch (_) {}
    }
  }

  // A visual meter + RMS voice activity detector. Never connects mic to speakers.
  function voiceWave(v,slot,onRms){
    if(!v.meter)return null;
    try{
      const input=v.meter.createMediaStreamSource(v.stream);
      const analyser=v.meter.createAnalyser();
      analyser.fftSize=2048;
      input.connect(analyser);
      const samples=new Uint8Array(analyser.fftSize);
      const wave=document.createElementNS('http://www.w3.org/2000/svg','svg');
      const bars=document.createElementNS(wave.namespaceURI,'path');
      wave.setAttribute('aria-hidden','true');
      wave.setAttribute('preserveAspectRatio','none');
      wave.append(bars);
      const levels=[];
      slot.replaceChildren(wave);
      return ()=>{
        if(v.meter.state!=='running'){
          if(wave.isConnected)slot.textContent='Слушаю…';
          return;
        }
        if(!wave.isConnected)slot.replaceChildren(wave);
        analyser.getByteTimeDomainData(samples);
        let energy=0;
        for(const sample of samples)energy+=(sample-128)**2;
        const rms=Math.sqrt(energy/samples.length)/128;
        if(onRms)onRms(rms);
        const width=slot.clientWidth||150, count=Math.floor(width/4);
        const level=Math.min(1,Math.sqrt(Math.max(0,rms-.004)*3.2));
        levels.push(level);
        if(levels.length>count)levels.splice(0,levels.length-count);
        wave.setAttribute('viewBox','0 0 '+width+' 32');
        let d='';
        for(let i=0;i<count;i++){
          const h=Math.round(13*(levels[levels.length-1-i]||0))+.25;
          d+='M'+(width-2-i*4)+' '+(16-h)+'V'+(16+h);
        }
        bars.setAttribute('d',d);
      };
    }catch(_){return null}
  }

  function liveMediaRecording(v){
    const start=performance.now();
    const slot=recPanel(v,'Слушаю…');
    slot.className='voice-wave';
    slot.setAttribute('aria-label','Голосовой ввод до 60 секунд');
    let speechTicks=0;
    let lastVoiceAt=performance.now();
    const finishWithIntent=(intent)=>{
      if(v.recorder?.state!=='recording')return;
      v.intent=intent;
      v.confirmed=true;
      stopCapture(v);
      recPanel(v,intent==='send'?'Распознаю и отправляю…':'Распознаю в текст…');
    };
    v.submitNow=()=>finishWithIntent('send');

    const draw=voiceWave(v,slot,(rms)=>{
      const nowMs=performance.now();
      if(rms>0.017){
        speechTicks++;
        lastVoiceAt=nowMs;
      }else if(speechTicks>=6 && (nowMs-lastVoiceAt)>=VOICE_SILENCE_MS){
        finishWithIntent('send');
      }
    });
    const clock=document.createElement('time');
    clock.className='voice-time';
    clock.setAttribute('aria-live','off');
    const toTextBtn=recButton(v,'Оставить текстом для правки',()=>finishWithIntent('draft'),'edit','M4 20h4L18.5 9.5a2.1 2.1 0 0 0-3-3L5 17v3z');
    const sendNowBtn=recButton(v,'Распознать и сразу отправить в MAYA',()=>finishWithIntent('send'),'stop','M12 19V5M5 12l7-7 7 7');
    v.panel.append(clock,toTextBtn,sendNowBtn);
    const tick=()=>{
      if(!recordingCurrent(v)){clearRecording(v);return}
      const time=voiceTime(Math.min(VOICE_MAX_SEC,(performance.now()-start)/1000));
      if(clock.textContent!==time)clock.textContent=time;
      draw?.();
    };
    v.timer=setInterval(tick,draw?65:250);
    v.timeout=setTimeout(()=>finishWithIntent(v.intent||'send'),VOICE_MAX_SEC*1000);
    tick();
  }

  function tryStartLiveSpeechRecognition(v, fallbackToMedia) {
    if (!SpeechRecognitionCtor || speechApiBlocked) return false;
    let sr;
    try {
      sr = new SpeechRecognitionCtor();
    } catch (_) {
      return false;
    }
    v.speechRec = sr;
    v.form.dataset.mic = 'active';
    sr.lang = 'ru-RU';
    sr.interimResults = true;
    sr.continuous = true;
    try { sr.maxAlternatives = 3; } catch (_) {}

    let finalChunks = [];
    let interimChunk = '';
    let settled = false;
    const start = performance.now();

    const slot = recPanel(v, '');
    slot.className = 'voice-live-stream';
    const eqWrap = document.createElement('span');
    eqWrap.className = 'gemini-inline-eq is-speaking';
    eqWrap.setAttribute('aria-hidden', 'true');
    for (let b = 0; b < 9; b++) {
      const bar = document.createElement('i');
      bar.style.setProperty('--bi', String(b));
      eqWrap.append(bar);
    }
    const finalSpan = document.createElement('span');
    finalSpan.className = 'voice-live-text';
    finalSpan.textContent = 'Слушаю…';
    finalSpan.classList.add('is-placeholder');
    const interimSpan = document.createElement('span');
    interimSpan.className = 'voice-live-interim';
    slot.replaceChildren(eqWrap, finalSpan, interimSpan);

    const clock = document.createElement('time');
    clock.className = 'voice-time';
    clock.setAttribute('aria-live', 'off');

    const currentCombined = () => [finalChunks.join(' ').trim(), interimChunk.trim()].filter(Boolean).join(' ').trim();

    const commitLive = (intent) => {
      if (settled) return;
      settled = true;
      clearTimeout(v.silenceTimer);
      const captured = currentCombined();
      stopCapture(v);
      if (!recordingCurrent(v)) { clearRecording(v); return; }
      if (!captured) {
        clearRecording(v);
        return;
      }
      deliverDictatedText(v, captured, intent === 'send');
    };

    v.submitNow = () => commitLive('send');
    const resetSilenceTimer = () => {
      clearTimeout(v.silenceTimer);
      if (currentCombined()) {
        v.silenceTimer = setTimeout(() => commitLive(v.intent || 'send'), VOICE_SILENCE_MS);
      }
    };

    const toTextBtn = recButton(v, 'Оставить текстом для правки', () => commitLive('draft'), 'edit', 'M4 20h4L18.5 9.5a2.1 2.1 0 0 0-3-3L5 17v3z');
    const sendNowBtn = recButton(v, 'Отправить в MAYA', () => commitLive('send'), 'stop', 'M12 19V5M5 12l7-7 7 7');
    v.panel.append(clock, toTextBtn, sendNowBtn);

    sr.onresult = (ev) => {
      if (!recordingCurrent(v) || settled) return;
      const finals = [];
      let inter = '';
      for (let i = 0; i < ev.results.length; i++) {
        const res = ev.results[i];
        const piece = String((res[0] && res[0].transcript) || '').trim();
        if (!piece) continue;
        if (res.isFinal) finals.push(piece);
        else inter += (inter ? ' ' : '') + piece;
      }
      finalChunks = finals;
      interimChunk = inter;
      const hasAny = Boolean(finals.length || inter);
      if (hasAny) {
        eqWrap.classList.add('is-active-burst');
        clearTimeout(v.eqBurstTimer);
        v.eqBurstTimer = setTimeout(() => eqWrap.classList.remove('is-active-burst'), 420);
        finalSpan.classList.remove('is-placeholder');
        finalSpan.textContent = polishMayaTranscript(finals.join(' ')) || '';
        interimSpan.textContent = (finals.length && inter ? ' ' : '') + (finals.length ? inter : polishMayaTranscript(inter));
        slot.scrollLeft = slot.scrollWidth;
        resetSilenceTimer();
      }
    };

    sr.onerror = (ev) => {
      if (settled || !recordingCurrent(v)) return;
      const code = String((ev && ev.error) || '');
      const captured = currentCombined();
      if (captured) {
        commitLive(v.intent || 'send');
        return;
      }
      if (code === 'no-speech') {
        settled = true;
        stopCapture(v);
        recPanel(v, 'Вас не было слышно. Нажмите микрофон и скажите запрос.');
        return;
      }
      if (code === 'aborted') {
        clearRecording(v);
        return;
      }
      // Inside WKWebView / Android WebView or without direct Speech service access -> seamless server ASR fallback
      settled = true;
      stopCapture(v);
      if (code === 'service-not-allowed' || code === 'network' || code === 'language-not-supported') {
        speechApiBlocked = true;
      }
      fallbackToMedia();
    };

    sr.onend = () => {
      if (settled || !recordingCurrent(v)) return;
      const captured = currentCombined();
      if (captured) {
        commitLive(v.intent || 'send');
      } else if ((performance.now() - start) < 900) {
        // Immediate end without result usually indicates unsupported WebView Speech service -> fallback to MediaRecorder
        settled = true;
        speechApiBlocked = true;
        stopCapture(v);
        fallbackToMedia();
      } else {
        settled = true;
        clearRecording(v);
      }
    };

    const tick = () => {
      if (!recordingCurrent(v) || settled) return;
      const time = voiceTime(Math.min(VOICE_MAX_SEC, (performance.now() - start) / 1000));
      if (clock.textContent !== time) clock.textContent = time;
    };
    v.timer = setInterval(tick, 250);
    v.timeout = setTimeout(() => commitLive(v.intent || 'send'), VOICE_MAX_SEC * 1000);
    tick();

    try {
      sr.start();
      return true;
    } catch (_) {
      settled = true;
      stopCapture(v);
      return false;
    }
  }

  async function startMediaRecordingFallback(v) {
    const form = v.form;
    if (!VoiceContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      recPanel(v, 'Микрофон недоступен. Проверьте разрешения браузера или приложения.');
      return;
    }
    recPanel(v, 'Подключаю микрофон…');
    try {
      form.dataset.mic = 'request';
      try {
        v.meter = new VoiceContext();
        void v.meter.resume().catch(() => {});
      } catch (_) {}
      v.stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      if (!recordingCurrent(v)) { stopCapture(v); clearRecording(v); return; }
      form.dataset.mic = 'active';
      const recorder = v.recorder = new MediaRecorder(v.stream);
      const parts = [];
      recorder.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
      recorder.onerror = () => {
        if (!recordingCurrent(v)) { clearRecording(v); return; }
        clearRecording(v);
        if (v.form.isConnected) voiceHint(form, 'Ошибка микрофона. Попробуйте снова.');
      };
      recorder.onstop = async () => {
        stopCapture(v);
        if (!recordingCurrent(v)) { clearRecording(v); return; }
        if (!v.confirmed) recPanel(v, 'Обрабатываю запись…');
        try {
          const blob = new Blob(parts, { type: recorder.mimeType });
          if (!blob.size || blob.size > 9000000) throw Error();
          const bytes = await blob.arrayBuffer();
          if (!recordingCurrent(v)) return;
          const maxFrames = VOICE_MAX_SEC * 16000;
          const probeCtx = new VoiceContext();
          let decoded;
          try {
            decoded = await probeCtx.decodeAudioData(bytes);
          } finally {
            void probeCtx.close().catch(() => {});
          }
          if (!recordingCurrent(v)) return;
          if (decoded.duration < 0.15) throw Error();
          const length = Math.min(maxFrames, Math.max(3200, Math.floor(decoded.duration * 16000)));
          const render = new OfflineAudioContext(1, length, 16000);
          const src = render.createBufferSource();
          src.buffer = decoded;
          src.connect(render.destination);
          src.start(0);
          v.clip = await render.startRendering();
          if (!recordingCurrent(v)) return;
          void draftVoice(v, v.intent !== 'draft');
        } catch (_) {
          if (recordingCurrent(v)) recPanel(v, 'Не расслышала. Попробуйте сказать чуть дольше.');
        }
      };
      recorder.start();
      liveMediaRecording(v);
    } catch (e) {
      stopCapture(v);
      delete form.dataset.mic;
      if (recordingCurrent(v)) {
        recPanel(v, e && e.name === 'NotAllowedError'
          ? 'Разрешите доступ к микрофону в настройках телефона.'
          : 'Не удалось открыть микрофон. Попробуйте ещё раз.');
      } else clearRecording(v);
    }
  }

  async function startRecording(mic){
    if (guestDemo) return explainPreview('Запись голоса в просмотре отключена.');
    if(mayaRecording||mayaBusy()||!inMaya()||state.chat.needsConsent||mayaSheet||state.modal)return;
    const form=mic.form,field=form.querySelector('textarea');
    const v={form,field,viewer:state.me,mode:state.chat.aiMode,turns:state.chat.aiMessages,
      disabled:field.disabled,pill:mic.parentNode,panel:form.querySelector('.maya-rec'),
      prefixDraft:field.value.trimEnd(),intent:'send',submitNow:null};
    try { if (window.__nativeHaptic) window.__nativeHaptic('light'); } catch (_) {}
    endPlayback();
    stopMayaVoice();
    if('speechSynthesis' in window)window.speechSynthesis.cancel();
    form.querySelector('.maya-transcribed')?.remove();
    voiceDraft=null;
    setMayaMenu(false);
    field.blur();field.disabled=true;
    mayaRecording=v;
    v.pill.classList.add('is-recording');
    if(typeof hasAndroidUpdate==='function' && hasAndroidUpdate()){
      recPanel(v,'Для записи обновите приложение Android до версии 3.5.0.');return;
    }
    if (tryStartLiveSpeechRecognition(v, () => { if (recordingCurrent(v)) void startMediaRecordingFallback(v); })) {
      return;
    }
    await startMediaRecordingFallback(v);
  }
  function reviewVoice(v,text){
    recPanel(v,text,[
      ['Слушать',button=>void playClip(v.clip,button),'play'],
      ['Отправить',()=>void draftVoice(v,true),'text']
    ]);
  }
  function voiceHint(form,text){
    const label=document.createElement('div');
    label.className='maya-transcribed';label.setAttribute('role','status');label.textContent=text;
    form.querySelector('.chat-composer-pill').prepend(label);
  }
  async function draftVoice(v, autoSend = true){
    endPlayback();
    recPanel(v, autoSend ? 'Распознаю и отправляю…' : 'Распознаю речь…');
    try{
      const samples=v.clip.getChannelData(0);
      const raw=new Uint8Array(samples.length*2), view=new DataView(raw.buffer);
      for(let i=0;i<samples.length;i++)view.setInt16(2*i,Math.round(Math.max(-1,Math.min(samples[i],1))*32767),true);
      let bin='';
      for(let i=0;i<raw.length;i+=8192)bin+=String.fromCharCode(...raw.subarray(i,i+8192));
      const result=await api('chat',{message:'__maya_dictate_v1__',audio:btoa(bin),mode:v.mode==='staff'?'staff':'client'});
      if(!recordingCurrent(v)){clearRecording(v);return}
      const text=String(result.transcript||'').trim();
      if(!text){reviewVoice(v,'Не расслышала. Запишите ещё раз.');return}
      deliverDictatedText(v, text, autoSend);
    }catch(e){
      if(recordingCurrent(v))reviewVoice(v,['audio_busy','no_speech','voice_unavailable','network_error'].includes(e.code)?e.message:'Не удалось распознать голос. Попробуйте ещё раз.');
      else clearRecording(v);
    }
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  MAYA LIVE (режим живого голосового диалога в стиле Gemini Live · только для владельца)
  // ═══════════════════════════════════════════════════════════════════════════

  let mayaLiveSession = null;

  function isOwnerLiveAllowed() {
    return Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'guest'));
  }

  function effectiveLiveChatMode(viewer = state.me) {
    if (viewer && viewer.role === 'guest') return 'client';
    return state.chat.aiMode || 'client';
  }

  function geminiLiveIconSVG() {
    return (
      '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.62" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M10.2 2.3L13.45 6.15C14.08 6.88 13.96 7.46 13 7.86L11.55 8.5C10.98 8.78 10.95 9.32 11.25 9.96C11.52 10.56 11.4 11.2 10.7 11.62L8.42 12.88C7.72 13.28 7.68 13.96 8.3 14.56C8.95 15.2 9 16.1 8.9 17.55C8.78 19.15 8.1 19.8 6.5 19.8C5.1 19.8 3.7 19.7 2.5 19.45"/>' +
      '<path d="M16.65 10.4C18.4 12.3 18.35 15.65 16.5 17.7"/>' +
      '<path d="M18.9 7C22.35 10.7 22.25 16.95 18.9 20.6"/>' +
      '</svg>'
    );
  }

  function liveMicIconSVG(muted) {
    return (
      '<svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<rect x="8.5" y="2.4" width="7" height="12.6" rx="3.5"/>' +
      '<path d="M5.2 10.6v.9a6.8 6.8 0 0 0 13.6 0v-.9M12 18.3V21.6"/>' +
      (muted ? '<path d="M4.2 4.2l15.6 15.6"/>' : '') +
      '</svg>'
    );
  }

  function liveCloseIconSVG() {
    return (
      '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>' +
      '</svg>'
    );
  }

  function livePlaceholderForSession(s, fallback) {
    if (!s || s.closed) return fallback;
    if (s.liveText) return '«' + s.liveText + '»';
    if (s.phase === 'think') return s.statusLabel || 'MAYA думает…';
    if (s.phase === 'speak') return 'MAYA отвечает…';
    if (s.paused || s.phase === 'paused') return s.statusLabel || 'Микрофон на паузе';
    if (s.statusLabel) return s.statusLabel;
    return 'MAYA слушает…';
  }

  function syncOwnerComposerPrimaryBtn(formEl) {
    if (!formEl || !isOwnerLiveAllowed()) return;
    const liveBtn = formEl.querySelector('.chat-live-circle');
    const closeBtn = formEl.querySelector('.chat-live-close');
    const sendBtn = formEl.querySelector('.chat-send-circle');
    const inputEl = formEl.querySelector('#club-chat-input');
    if (!sendBtn || !inputEl) return;
    const isLive = Boolean(mayaLiveSession && !mayaLiveSession.closed);
    const hasDraft = String(inputEl.value || '').trim().length > 0;
    const showSend = Boolean(state.chat.sending || hasDraft);
    if (liveBtn) liveBtn.hidden = isLive || showSend;
    if (closeBtn) closeBtn.hidden = !isLive || showSend;
    sendBtn.hidden = !showSend;
  }

  function splitSentencesForLiveTts(text) {
    const clean = String(text || '')
      .replace(/```[\s\S]*?```/g, ' ')
      .replace(/https?:\/\/\S+/g, '')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 380);
    if (!clean) return [];
    const rawParts = clean.match(/[^.!?…]+[.!?…]+|[^.!?…]+$/g) || [clean];
    const chunks = [];
    let buf = '';
    for (const part of rawParts) {
      const p = part.trim();
      if (!p) continue;
      const cap = chunks.length === 0 ? 155 : 220;
      if (!buf) {
        buf = p;
      } else if ((buf.length + 1 + p.length) <= cap) {
        buf += ' ' + p;
      } else {
        chunks.push(buf);
        buf = p;
      }
      if (chunks.length >= 2) break;
    }
    if (buf && chunks.length < 2) chunks.push(buf);
    return chunks;
  }

  function closeMayaLive() {
    const s = mayaLiveSession;
    if (!s) return;
    mayaLiveSession = null;
    s.closed = true;
    cancelAnimationFrame(s.raf);
    clearTimeout(s.silenceTimer);
    clearTimeout(s.maxTimer);
    clearTimeout(s.resumeTimer);
    if (s.speechRec) {
      const sr = s.speechRec;
      s.speechRec = null;
      sr.onresult = sr.onerror = sr.onend = null;
      try { sr.stop(); } catch (_) {}
    }
    if (s.recorder && s.recorder.state === 'recording') {
      s.recorder.onstop = null;
      try { s.recorder.stop(); } catch (_) {}
    }
    if (s.pcmProcessor) {
      s.pcmProcessor.onaudioprocess = null;
      try { s.pcmProcessor.disconnect(); } catch (_) {}
      s.pcmProcessor = null;
    }
    if (s.pcmSilentGain) {
      try { s.pcmSilentGain.disconnect(); } catch (_) {}
      s.pcmSilentGain = null;
    }
    if (s.micSource) {
      try { s.micSource.disconnect(); } catch (_) {}
      s.micSource = null;
    }
    if (s.micStream) {
      s.micStream.getTracks().forEach((tr) => tr.stop());
      s.micStream = null;
    }
    if (s.micCtx) {
      void s.micCtx.close().catch(() => {});
      s.micCtx = null;
    }
    if (s.activeSource) {
      s.activeSource.onended = null;
      try { s.activeSource.stop(); } catch (_) {}
      s.activeSource = null;
    }
    try { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); } catch (_) {}
    if (s.audioCtx) {
      void s.audioCtx.close().catch(() => {});
      s.audioCtx = null;
    }
    if (!state.chat.sending && !state.chat.shiftRequest) {
      sparkState.waiting = false;
      stopMayaThoughtStream();
    }
    if (state.authStatus === 'authed' && inMaya()) {
      render();
      scrollChatToBottom();
    }
  }

  async function openMayaLive() {
    if (guestDemo) return explainPreview('Голосовое управление доступно после входа в приложение.');
    if (!isOwnerLiveAllowed() || mayaLiveSession || mayaRecording || state.chat.needsConsent || state.modal) return;
    const viewer = state.me;
    const mode = effectiveLiveChatMode(viewer);

    // Unlock Web Audio synchronously inside the user tap gesture so iOS Safari allows multi-turn playback
    let unlockedCtx = null;
    let unlockedAnalyser = null;
    if (VoiceContext) {
      try {
        unlockedCtx = new VoiceContext();
        unlockedAnalyser = unlockedCtx.createAnalyser();
        unlockedAnalyser.fftSize = 256;
        unlockedAnalyser.connect(unlockedCtx.destination);
        void unlockedCtx.resume().catch(() => {});
        const silent = unlockedCtx.createBuffer(1, 1, 22050);
        const src = unlockedCtx.createBufferSource();
        src.buffer = silent;
        src.connect(unlockedCtx.destination);
        src.start(0);
      } catch (_) {}
    }

    if (mode === 'staff' && viewer.device_lock?.enabled) {
      const ok = await requestUnlock('finance', viewer.device_lock);
      if (!ok || state.me !== viewer || !inMaya()) {
        if (unlockedCtx) void unlockedCtx.close().catch(() => {});
        return;
      }
    }

    try { if (window.__nativeHaptic) window.__nativeHaptic('medium'); } catch (_) {}
    clearRecording();
    endPlayback();
    stopMayaVoice();
    setMayaMenu(false);

    const s = mayaLiveSession = {
      viewer,
      mode,
      closed: false,
      phase: 'listen', // 'listen' | 'think' | 'speak' | 'paused'
      statusLabel: '',
      liveText: '',
      paused: false,
      turnSeq: 0,
      completedTurns: 0,
      audioCtx: unlockedCtx,
      analyser: unlockedAnalyser,
      activeSource: null,
      _activeUtterance: null,
      speechRec: null,
      recorder: null,
      micStream: null,
      micSource: null,
      pcmProcessor: null,
      pcmSilentGain: null,
      pcmChunks: [],
      pcmSpeechFrames: 0,
      pcmLastVoiceAt: 0,
      pcmLastFrameAt: 0,
      pcmListenArmAt: 0,
      pcmNoiseFloor: 0.007,
      pcmCommitting: false,
      bargeFrames: 0,
      micRms: 0,
      micCtx: null,
      micAnalyser: null,
      silenceTimer: 0,
      srBootTimer: 0,
      maxTimer: 0,
      resumeTimer: 0,
      raf: 0,
      energyTarget: 0.16,
      energySmooth: 0.16,
      commitNow: null,
      toggleMute: null,
      sendTyped: null,
    };

    function syncLiveBarDOM() {
      if (s.closed) return;
      const formEl = document.getElementById('club-chat-form');
      if (!formEl) return;
      const pillEl = formEl.querySelector('.chat-composer-pill');
      const inputEl = formEl.querySelector('#club-chat-input');
      const micBtn = formEl.querySelector('.maya-mic.is-live-mic');
      if (pillEl) {
        pillEl.classList.add('is-live');
        pillEl.dataset.livePhase = s.phase;
      }
      if (inputEl) {
        inputEl.placeholder = livePlaceholderForSession(s, 'Введите запрос');
      }
      if (micBtn) {
        micBtn.classList.toggle('is-muted', Boolean(s.paused));
        micBtn.setAttribute('aria-label', s.paused ? 'Включить микрофон' : (s.phase === 'speak' ? 'Перебить и сказать' : 'Пауза микрофона'));
        micBtn.setAttribute('aria-pressed', s.paused ? 'true' : 'false');
        micBtn.innerHTML = liveMicIconSVG(Boolean(s.paused));
      }
      syncOwnerComposerPrimaryBtn(formEl);
    }

    function setPhase(phase, statusLabel) {
      if (s.closed) return;
      s.phase = phase;
      s.statusLabel = statusLabel || '';
      if (phase !== 'listen') s.liveText = '';
      syncLiveBarDOM();
    }

    function stopListeningHardware(releaseStream = false) {
      clearTimeout(s.silenceTimer);
      clearTimeout(s.srBootTimer);
      clearTimeout(s.maxTimer);
      s.commitNow = null;
      s.micRms = 0;
      s.pcmChunks = [];
      s.pcmSpeechFrames = 0;
      s.pcmCommitting = false;
      if (s.speechRec) {
        const sr = s.speechRec;
        s.speechRec = null;
        sr.onaudiostart = sr.onsoundstart = sr.onresult = sr.onerror = sr.onend = null;
        try { sr.stop(); } catch (_) {}
      }
      if (s.recorder && s.recorder.state === 'recording') {
        s.recorder.onstop = null;
        try { s.recorder.stop(); } catch (_) {}
      }
      s.recorder = null;
      if (releaseStream) {
        if (s.pcmProcessor) {
          s.pcmProcessor.onaudioprocess = null;
          try { s.pcmProcessor.disconnect(); } catch (_) {}
          s.pcmProcessor = null;
        }
        if (s.pcmSilentGain) {
          try { s.pcmSilentGain.disconnect(); } catch (_) {}
          s.pcmSilentGain = null;
        }
        if (s.micSource) {
          try { s.micSource.disconnect(); } catch (_) {}
          s.micSource = null;
        }
        s.micAnalyser = null;
        if (s.micStream) {
          s.micStream.getTracks().forEach((tr) => tr.stop());
          s.micStream = null;
        }
        if (s.micCtx) {
          void s.micCtx.close().catch(() => {});
          s.micCtx = null;
        }
      }
    }

    function stopSpeakingOutput() {
      s.turnSeq++;
      if (s.activeSource) {
        s.activeSource.onended = null;
        try { s.activeSource.stop(); } catch (_) {}
        s.activeSource = null;
      }
      try { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); } catch (_) {}
    }

    // 60fps inline Gemini composer-bar glow driven by real microphone & neural TTS voice energy
    const freqBuf = new Uint8Array(128);
    function animateLiveBar(ts) {
      if (s.closed) return;
      if (!inMaya() || state.me !== s.viewer || effectiveLiveChatMode(state.me) !== s.mode) {
        closeMayaLive();
        return;
      }
      let sampleEnergy = 0;
      if (s.phase === 'speak' && s.analyser && s.activeSource) {
        s.analyser.getByteTimeDomainData(freqBuf);
        let sum = 0;
        for (let i = 0; i < freqBuf.length; i++) sum += (freqBuf[i] - 128) * (freqBuf[i] - 128);
        sampleEnergy = Math.min(1, Math.sqrt(sum / freqBuf.length) / 34);
      } else if (s.phase === 'listen' && s.pcmProcessor) {
        sampleEnergy = Math.min(1, s.micRms * 11.5);
      } else if (s.phase === 'listen' && s.micAnalyser) {
        s.micAnalyser.getByteTimeDomainData(freqBuf);
        let sum = 0;
        for (let i = 0; i < freqBuf.length; i++) sum += (freqBuf[i] - 128) * (freqBuf[i] - 128);
        sampleEnergy = Math.min(1, Math.sqrt(sum / freqBuf.length) / 28);
      } else {
        sampleEnergy = Math.max(0, s.energyTarget);
      }
      s.energyTarget *= 0.91;
      const idleBreath = s.paused
        ? 0.03
        : (s.phase === 'think' ? (0.34 + 0.16 * Math.sin(ts / 210)) : (0.16 + 0.08 * Math.sin(ts / 480)));
      const target = Math.max(idleBreath, sampleEnergy);
      s.energySmooth += (target - s.energySmooth) * 0.26;

      const pillEl = document.querySelector('#club-chat-form .chat-composer-pill.is-live');
      if (pillEl) {
        const x1 = 27 + 16 * Math.sin(ts / 640);
        const x2 = 73 + 15 * Math.cos(ts / 560);
        pillEl.style.setProperty('--live-energy', s.energySmooth.toFixed(3));
        pillEl.style.setProperty('--live-x1', x1.toFixed(1) + '%');
        pillEl.style.setProperty('--live-x2', x2.toFixed(1) + '%');
      }
      s.raf = requestAnimationFrame(animateLiveBar);
    }

    render();
    s.raf = requestAnimationFrame(animateLiveBar);

    async function fetchNeuralMp3Buffer(chunkText) {
      if (!s.audioCtx) return null;
      const ttsCall = api('chat', {
        message: '__maya_live_tts_v1__',
        tts_text: chunkText,
        mode: s.mode === 'staff' ? 'staff' : 'client',
      });
      const res = await Promise.race([
        ttsCall,
        new Promise((resolve) => setTimeout(() => resolve(null), 10500)),
      ]);
      if (!res || !res.ok || !res.audio_b64) return null;
      const binStr = atob(res.audio_b64);
      const bytes = new Uint8Array(binStr.length);
      for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
      if (s.audioCtx.state === 'suspended') {
        await s.audioCtx.resume().catch(() => {});
      }
      return await s.audioCtx.decodeAudioData(bytes.buffer.slice(0));
    }

    function playBufferOnce(audioBuffer, seq) {
      return new Promise((resolve) => {
        if (s.closed || s.paused || s.turnSeq !== seq || !s.audioCtx) {
          resolve(false);
          return;
        }
        try {
          const src = s.audioCtx.createBufferSource();
          src.buffer = audioBuffer;
          src.connect(s.analyser || s.audioCtx.destination);
          s.activeSource = src;
          src.onended = () => {
            if (s.activeSource === src) s.activeSource = null;
            resolve(true);
          };
          src.start(0);
        } catch (_) {
          resolve(false);
        }
      });
    }

    function speakFallbackDeviceVoice(text, seq) {
      return new Promise((resolve) => {
        const synth = window.speechSynthesis;
        if (!synth || !window.SpeechSynthesisUtterance || s.closed || s.paused || s.turnSeq !== seq) {
          resolve();
          return;
        }
        let settled = false;
        let pulse = 0;
        let safetyTimer = 0;
        const done = () => {
          if (settled) return;
          settled = true;
          clearInterval(pulse);
          clearTimeout(safetyTimer);
          s._activeUtterance = null;
          // On iOS, AVSpeechSynthesizer can interrupt existing WebAudio input capture; force clean stream refresh next turn
          if (state.installPlatform === 'ios' || window.__MALESTHETIC_NATIVE_IOS) {
            stopListeningHardware(true);
          }
          resolve();
        };
        try {
          synth.cancel();
          const spoken = text.replace(/₽/g, ' рублей').slice(0, 460);
          const u = new SpeechSynthesisUtterance(spoken);
          s._activeUtterance = u; // Prevent WebKit GC before onend!
          u.lang = 'ru-RU';
          const ruVoice = (synth.getVoices() || []).find((v) => /^ru(?:-|_|$)/i.test(v.lang));
          if (ruVoice) u.voice = ruVoice;
          pulse = setInterval(() => {
            if (s.closed || s.turnSeq !== seq) { done(); return; }
            s.energyTarget = 0.62;
          }, 120);
          safetyTimer = setTimeout(done, Math.min(14000, Math.max(2600, spoken.length * 85)));
          u.onend = u.onerror = done;
          synth.speak(u);
        } catch (_) {
          done();
        }
      });
    }

    async function speakLiveReply(replyText, seq) {
      const chunks = splitSentencesForLiveTts(replyText);
      if (!chunks.length || s.closed || s.paused || s.turnSeq !== seq) return;

      const hasLiveMic = Boolean(
        s.micStream && s.micStream.getAudioTracks().some((tr) => tr.readyState === 'live')
      );
      const isIosDevice = state.installPlatform === 'ios' || Boolean(window.__MALESTHETIC_NATIVE_IOS);

      let nextPromise = fetchNeuralMp3Buffer(chunks[0]).catch(() => null);
      let playedAnyNeural = false;
      for (let i = 0; i < chunks.length; i++) {
        if (s.closed || s.paused || s.turnSeq !== seq) return;
        const preloadNext = (i + 1 < chunks.length)
          ? fetchNeuralMp3Buffer(chunks[i + 1]).catch(() => null)
          : null;
        const buf = await nextPromise;
        nextPromise = preloadNext;
        if (s.closed || s.paused || s.turnSeq !== seq) return;
        if (buf) {
          if (!playedAnyNeural) {
            s.bargeFrames = 0;
            setPhase('speak', 'MAYA отвечает…');
          }
          playedAnyNeural = true;
          await playBufferOnce(buf, seq);
        } else if (!playedAnyNeural) {
          // On iOS / active WebAudio mic stream, window.speechSynthesis cannot play or fire onend and hangs silent;
          // immediately return the microphone to listening instead of blocking the user.
          if (!isIosDevice && !hasLiveMic) {
            setPhase('speak', 'MAYA отвечает…');
            await speakFallbackDeviceVoice(chunks.slice(i).join(' '), seq);
          }
          break;
        }
      }
    }

    async function handleSpokenQuery(rawQuery, fromTyped = false) {
      const text = fromTyped ? String(rawQuery || '').trim() : polishMayaTranscript(rawQuery);
      if (!text || s.closed) {
        if (!s.closed && !s.paused) startListeningTurn();
        return;
      }
      clearTimeout(s.resumeTimer);
      stopListeningHardware(false);
      stopSpeakingOutput();
      const seq = ++s.turnSeq;
      s.completedTurns++;
      s.liveText = '';
      setPhase('think', s.mode === 'staff' ? 'MAYA CEO считает…' : 'MAYA думает…');

      const tempUserId = 'tmp_live_u_' + Date.now();
      state.chat.sending = true;
      state.chat.aiMessages.push({ id: tempUserId, role: 'user', text, pending: true });
      state.chat.sendError = '';
      sparkState.workLabel = startMayaThoughtStream(s.mode, text, false, false);
      sparkState.waiting = true;
      render();
      scrollChatToBottom();

      let liveDelivered = false;
      try {
        let replyText = '';
        let res = null;
        let privateQuery = false;
        let guestRequest = null;

        if (s.mode === 'personal') {
          res = await api('schedule', {
            mode: 'master_chat',
            date: state.chat.shiftContext?.date || todayMoscowISO(),
            question: text,
            ...(state.chat.shiftContext?.record_id ? { record_id: state.chat.shiftContext.record_id } : {}),
          });
          if (res.record_id) state.chat.shiftContext = { date: res.date, record_id: Number(res.record_id) || 0 };
          replyText = String(res.reply || '').trim() || 'Готово.';
        } else if (s.mode === 'staff') {
          guestRequest = ceoDirectoryRequest(text, state.chat.aiMessages.slice(0, -1));
          privateQuery = Boolean(guestRequest);
          res = guestRequest
            ? await ceoReadGuests(guestRequest)
            : await pollDialogue(await growthCall('dialogue', { rid: newDevice(), message: text, ...ceoPythonFlags() }), s.viewer);
          if (!guestRequest && res.directory_request && mayUseWorkChat() && !lockedAway) {
            guestRequest = ceoCohortRequest(res.directory_request, text);
            privateQuery = true;
            const summary = res.directory_request.cohort === true ? String(res.reply || '').trim() : '';
            res = await ceoReadGuests(guestRequest);
            if (summary && res.directory) {
              res.summary = summary;
              res.reply = summary + '\n' + res.reply;
            }
          }
          replyText = String(res.reply || '').trim() || 'Готово.';
        } else {
          res = await api('chat', { message: text, mode: 'client', voice_live: !fromTyped });
          replyText = String(res.reply || '').trim() || 'Готово.';
          if (res.contact_request || /записал|запись оформлена|запись подтверждена|перенес|отмен/i.test(replyText)) {
            loadGuestCard(true);
          }
        }

        if (state.me === s.viewer && effectiveLiveChatMode(state.me) === s.mode && !lockedAway) {
          const idx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId);
          const userObj = {
            id: (res && res.user_message_id) || tempUserId,
            temporary: privateQuery,
            role: 'user',
            text,
          };
          if (idx >= 0) {
            state.chat.aiMessages[idx] = userObj;
          } else {
            state.chat.aiMessages.push(userObj);
          }
          state.chat.aiMessages.push({
            id: (res && (res.id || res.message_id)) || ('bot_live_' + Date.now()),
            temporary: privateQuery,
            replyTo: userObj.id,
            role: 'bot',
            text: replyText,
            link: (res && res.link) || null,
            images: (res && res.images) || [],
            action: (res && res.action) || null,
            yclients_action: (res && res.yclients_action) || null,
            payroll_day: s.mode==='staff'&&res?res.payroll_day:null,
            push_action: (res && res.push_action) || null,
            ceo_report: s.mode==='staff'&&res?res.ceo_report:null,
            sources: (res && res.sources) || [],
            search: (res && res.search) || '',
            widget: (res && res.widget) || '',
            widget_data: (res && res.widget_data) || null,
            filters: privateQuery && res ? res.filters : null,
            directory: privateQuery && res ? res.directory : null,
            localRequest: guestRequest,
            summary: privateQuery && res ? res.summary : null,
          });
          state.chat.aiLoadedMode = s.mode;
        }
        liveDelivered = true;
        state.chat.sending = false;
        sparkState.waiting = false;
        stopMayaThoughtStream();
        if (!s.closed && s.turnSeq === seq) {
          setPhase(s.paused ? 'paused' : 'speak', s.paused ? 'Микрофон на паузе' : 'MAYA отвечает…');
        }
        render();
        scrollChatToBottom();
        if (s.mode === 'staff') {ceoAlignReply();opsTaskNext();}

        if (s.closed || s.turnSeq !== seq || s.paused) return;

        await speakLiveReply(replyText, seq);
        if (!s.closed && !s.paused && s.turnSeq === seq) {
          setPhase('listen', 'MAYA слушает…');
          s.resumeTimer = setTimeout(() => {
            if (!s.closed && !s.paused && s.turnSeq === seq) startListeningTurn();
          }, 45);
        }
      } catch (err) {
        liveDelivered = true;
        state.chat.sending = false;
        sparkState.waiting = false;
        stopMayaThoughtStream();
        const idx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId);
        if (idx >= 0) state.chat.aiMessages.splice(idx, 1);
        if (fromTyped && !state.chat.draft && state.me === s.viewer && effectiveLiveChatMode(state.me) === s.mode) {
          state.chat.draft = text;
        }
        state.chat.sendError = (err && err.message) || 'Не удалось получить ответ.';
        render();
        if (s.closed || s.turnSeq !== seq) return;
        setPhase(s.paused ? 'paused' : 'listen', s.paused ? 'Микрофон на паузе' : '');
        if (!s.paused) {
          s.resumeTimer = setTimeout(() => {
            if (!s.closed && !s.paused && s.turnSeq === seq) startListeningTurn();
          }, 900);
        }
      } finally {
        state.chat.sending = false;
        sparkState.waiting = false;
        stopMayaThoughtStream();
        if (!liveDelivered) {
          const idx = state.chat.aiMessages.findIndex((m) => m.id === tempUserId && m.pending);
          if (idx >= 0) state.chat.aiMessages.splice(idx, 1);
          if (state.authStatus === 'authed') render();
        }
      }
    }

    function downsampleChunksToPcm16Base64(floatChunks, inputRate) {
      let totalIn = 0;
      for (let i = 0; i < floatChunks.length; i++) totalIn += floatChunks[i].length;
      if (!totalIn || !inputRate) return '';
      const merged = new Float32Array(totalIn);
      let off = 0;
      for (let i = 0; i < floatChunks.length; i++) {
        merged.set(floatChunks[i], off);
        off += floatChunks[i].length;
      }
      const targetRate = 16000;
      const ratio = inputRate / targetRate;
      const outSamples = Math.min(VOICE_MAX_SEC * targetRate, Math.floor(totalIn / ratio));
      if (outSamples < 2400) return ''; // < 0.15s
      const raw = new Uint8Array(outSamples * 2);
      const view = new DataView(raw.buffer);
      for (let i = 0; i < outSamples; i++) {
        const startIdx = Math.floor(i * ratio);
        const endIdx = Math.min(totalIn, Math.max(startIdx + 1, Math.floor((i + 1) * ratio)));
        let acc = 0;
        for (let j = startIdx; j < endIdx; j++) acc += merged[j];
        const sample = acc / (endIdx - startIdx);
        const s16 = Math.round(Math.max(-1, Math.min(1, sample)) * 32767);
        view.setInt16(i * 2, s16, true);
      }
      let bin = '';
      for (let i = 0; i < raw.length; i += 8192) {
        bin += String.fromCharCode(...raw.subarray(i, i + 8192));
      }
      return btoa(bin);
    }

    async function ensureContinuousPcmGraph() {
      const ctx = s.audioCtx || (s.audioCtx = new VoiceContext());
      if (ctx.state === 'suspended') {
        await ctx.resume().catch(() => {});
      }
      const hasLiveTrack = Boolean(
        s.micStream && s.micStream.getAudioTracks().some((tr) => tr.readyState === 'live')
      );
      const graphHealthy = Boolean(
        hasLiveTrack &&
        s.pcmProcessor &&
        (s.pcmLastFrameAt === 0 || (performance.now() - s.pcmLastFrameAt) < 1200)
      );
      if (graphHealthy) return ctx;

      // Rebuild audio capture graph cleanly on the persistent unlocked AudioContext
      stopListeningHardware(true);
      if (ctx.state === 'suspended') {
        await ctx.resume().catch(() => {});
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false,
      });
      if (s.closed || s.paused) {
        stream.getTracks().forEach((tr) => tr.stop());
        return null;
      }
      s.micStream = stream;
      const src = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(2048, 1, 1);
      const silentGain = ctx.createGain();
      silentGain.gain.value = 0;
      src.connect(proc);
      proc.connect(silentGain);
      silentGain.connect(ctx.destination);
      s.micSource = src;
      s.pcmProcessor = proc;
      s.pcmSilentGain = silentGain;
      s.pcmLastFrameAt = performance.now();

      proc.onaudioprocess = (ev) => {
        s.pcmLastFrameAt = performance.now();
        if (s.closed || s.paused || s.pcmCommitting) {
          s.micRms = 0;
          return;
        }
        const input = ev.inputBuffer.getChannelData(0);
        const len = input.length;
        if (!len) return;
        let sumSq = 0;
        for (let i = 0; i < len; i++) sumSq += input[i] * input[i];
        const rms = Math.sqrt(sumSq / len);

        // Voice barge-in: allow the user to interrupt MAYA naturally just by speaking while she is talking
        if (s.phase === 'speak') {
          s.micRms = rms;
          const copy = new Float32Array(input);
          s.pcmChunks.push(copy);
          if (s.pcmChunks.length > 16) s.pcmChunks.shift();
          const bargeThreshold = Math.max(0.052, s.pcmNoiseFloor * 4.5);
          if (rms > bargeThreshold) {
            s.bargeFrames++;
            if (s.bargeFrames >= 5) {
              s.bargeFrames = 0;
              clearTimeout(s.resumeTimer);
              stopSpeakingOutput();
              startListeningTurn(true);
            }
          } else {
            s.bargeFrames = Math.max(0, s.bargeFrames - 1);
          }
          return;
        }

        if (s.phase !== 'listen') {
          s.micRms = 0;
          return;
        }
        const now = performance.now();
        if (now < s.pcmListenArmAt) {
          s.micRms = 0;
          return;
        }
        s.micRms = rms;

        // Keep up to ~1.2s of pre-roll before voice trigger so the first consonant is never clipped
        const copy = new Float32Array(input);
        if (s.pcmSpeechFrames < 3) {
          s.pcmChunks.push(copy);
          if (s.pcmChunks.length > 26) s.pcmChunks.shift();
          s.pcmNoiseFloor = Math.min(0.022, Math.max(0.004, s.pcmNoiseFloor * 0.96 + rms * 0.04));
        } else {
          s.pcmChunks.push(copy);
        }

        const threshold = Math.max(0.012, s.pcmNoiseFloor * 2.35);
        const silenceCutoffMs = s.pcmSpeechFrames >= 8 ? 780 : 900;
        if (rms > threshold) {
          s.pcmSpeechFrames++;
          s.pcmLastVoiceAt = now;
          if (s.pcmSpeechFrames === 3 && s.statusLabel !== 'Слушаю вас…') {
            s.statusLabel = 'Слушаю вас…';
            syncLiveBarDOM();
          }
        } else if (s.pcmSpeechFrames >= 4 && (now - s.pcmLastVoiceAt) >= silenceCutoffMs) {
          if (s.commitNow) s.commitNow();
        }
      };
      return ctx;
    }

    async function startMediaListenTurn(keepPreRoll = false) {
      if (s.closed || s.paused) return;
      if (!VoiceContext || !navigator.mediaDevices?.getUserMedia) {
        s.paused = true;
        setPhase('paused', 'Микрофон недоступен');
        return;
      }
      const preserved = keepPreRoll ? s.pcmChunks.slice(-16) : [];
      s.liveText = '';
      s.pcmChunks = preserved;
      s.pcmSpeechFrames = keepPreRoll ? 3 : 0;
      s.pcmCommitting = false;
      s.bargeFrames = 0;
      s.pcmLastVoiceAt = performance.now();
      s.pcmListenArmAt = keepPreRoll ? 0 : (performance.now() + (s.completedTurns > 0 ? 80 : 30));
      setPhase('listen', keepPreRoll ? 'Слушаю вас…' : 'MAYA слушает…');

      try {
        const ctx = await ensureContinuousPcmGraph();
        if (!ctx || s.closed || s.paused || s.phase !== 'listen') return;

        const commitPcmTurn = async () => {
          if (s.pcmCommitting || s.closed || s.paused || s.phase !== 'listen') return;
          s.pcmCommitting = true;
          clearTimeout(s.maxTimer);
          s.commitNow = null;
          s.micRms = 0;

          const capturedChunks = s.pcmChunks.slice();
          const hadVoice = s.pcmSpeechFrames >= 3;
          s.pcmChunks = [];
          s.pcmSpeechFrames = 0;

          if (!hadVoice || !capturedChunks.length) {
            s.pcmCommitting = false;
            if (!s.closed && !s.paused) startListeningTurn();
            return;
          }

          setPhase('think', 'Распознаю речь…');
          try {
            const b64 = downsampleChunksToPcm16Base64(capturedChunks, ctx.sampleRate || 48000);
            if (!b64) {
              s.pcmCommitting = false;
              if (!s.closed && !s.paused) startListeningTurn();
              return;
            }
            const stt = await api('chat', {
              message: '__maya_dictate_v1__',
              audio: b64,
              mode: s.mode === 'staff' ? 'staff' : 'client',
            });
            s.pcmCommitting = false;
            if (s.closed || s.paused) return;
            const tr = String((stt && stt.transcript) || '').trim();
            if (!tr) {
              startListeningTurn();
              return;
            }
            await handleSpokenQuery(tr);
          } catch (_) {
            s.pcmCommitting = false;
            if (!s.closed && !s.paused) startListeningTurn();
          }
        };

        s.commitNow = () => { void commitPcmTurn(); };
        s.maxTimer = setTimeout(() => { void commitPcmTurn(); }, VOICE_MAX_SEC * 1000);
      } catch (e) {
        if (s.closed) return;
        s.paused = true;
        setPhase('paused', e && e.name === 'NotAllowedError' ? 'Разрешите микрофон' : 'Микрофон недоступен');
      }
    }

    function startListeningTurn(keepPreRoll = false) {
      if (s.closed || s.paused) return;
      const savedPreRoll = keepPreRoll ? s.pcmChunks.slice(-16) : null;
      stopListeningHardware(false);
      if (savedPreRoll) s.pcmChunks = savedPreRoll;
      s.liveText = '';
      // Always use the continuous single-AudioContext PCM pipeline across all turns on iOS & mobile
      // so Turn 1, Turn 2, Turn 3... share one uninterrupted PlayAndRecord AudioContext without WebKit gesture hangs.
      void startMediaListenTurn(Boolean(savedPreRoll));
    }

    s.toggleMute = () => {
      if (s.closed) return;
      try { if (window.__nativeHaptic) window.__nativeHaptic('selection'); } catch (_) {}
      if (!s.paused && s.phase === 'speak') {
        // Barge-in: interrupt MAYA voice reply immediately and resume listening
        stopSpeakingOutput();
        startListeningTurn();
        return;
      }
      s.paused = !s.paused;
      if (s.paused) {
        clearTimeout(s.resumeTimer);
        stopListeningHardware(true);
        stopSpeakingOutput();
        setPhase('paused', 'Микрофон на паузе');
      } else {
        startListeningTurn();
      }
    };

    s.sendTyped = async (typedText) => {
      if (s.closed || !typedText || state.chat.sending) return;
      state.chat.draft = '';
      if (state.chat.aiMode === 'client') safeStorageSet(STORAGE_KEYS.chatDraft, '');
      const inputEl = document.getElementById('club-chat-input');
      if (inputEl) {
        inputEl.value = '';
        fitMayaDraft(inputEl);
      }
      await handleSpokenQuery(typedText, true);
    };

    startListeningTurn();
  }

  // Only project recognised numerical blocks from the owner's reports.
  // The original string is retained for speech, editing, history and copy.
  function mayaReport(text){
    if(typeof text!=='string'||text.length>30000)return '';
    const lines=text.replace(/\r/g,'').split('\n');
    const num=s=>Number(String(s).replace(/[\s\u00a0\u202f]/g,'').replace(',','.'));
    const pretty=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:2});
    const pair=(name,a,b,unit='',scale=0,verified='')=>{
      const values=a===null?[b]:[a,b];
      const cap=Math.max(1,scale,...values);
      if(values.some(x=>!Number.isFinite(x)||x<0))return '';
      const pct=a>0?100*(b-a)/a:null;
      const diff=verified||(pct===null?(a===null?'':b===a?'0':'+'+pretty(b)):
        (pct>0?'+':pct<0?'−':'')+(Math.abs(pct)>0&&Math.abs(pct)<.05?'<0,1':pretty(Math.round(Math.abs(pct)*10)/10))+'%');
      const bar=(n,cls)=>'<span class="mr-track"><i class="'+cls+'" style="width:'+(100*n/cap).toFixed(3)+'%"></i></span>';
      return '<div class="mr-item"><div class="mr-label"><span>'+esc(name)+'</span>'+
        (diff?'<b class="mr-badge '+(b>a?'rise':b<a?'fall':'')+'">'+esc(diff)+'</b>':'')+'</div>'+
        '<div class="mr-values">'+(a!==null?'<span>'+esc(pretty(a)+unit)+'</span> <span aria-hidden="true">→</span> ':'')+
        '<strong>'+esc(pretty(b)+unit)+'</strong></div>'+
        '<div class="mr-bars" aria-hidden="true">'+(a!==null?bar(a,'mr-then'):'')+bar(b,'mr-now')+'</div></div>';
    };
    const dates=(a,b)=>'<div class="mr-dates">'+(a?'<span>'+esc(a)+'</span>':'')+'<span>'+esc(b)+'</span></div>';
    const date='(?:\\d{2}\\.\\d{2}\\.\\d{4}|\\d{4}-\\d{2}-\\d{2})';
    const period='('+date+'(?:\\s*[–-]\\s*'+date+')?)';
    const entry=new RegExp('^'+period+' · ([\\d\\s]+) виз\\. · ([\\d\\s.,]+) ₽(.*)$');
    const trend=new RegExp('^'+period+' → '+period+'(.*)$');
    let visual='',title='',note='',begin=-1,end=-1;
    for(let i=0;i<lines.length && !visual;i++){
      const l=lines[i],parts=l.match(trend);
      begin=i;end=i+1;
      if(/^YCLIENTS · визиты с услугами(?: · |$)/.test(l)||l==='История визитов и стоимости услуг'){
        const periods=[];
        while(end<lines.length){
          const r=lines[end].match(entry);
          if(!r)break;
          const ticket=r[4].match(/ · средний чек ([\d\s.,]+) ₽/);
          const paid=r[4].match(/ · оплаченные услуги ([\d\s.,]+) ₽/);
          const meta=r[4].replace(/ · (?:средний чек|оплаченные услуги) [\d\s.,]+ ₽/g,'').replace(/^ · /,'');
          periods.push({range:r[1],visits:num(r[2]),gross:num(r[3]),ticket:ticket?num(ticket[1]):null,paid:paid?num(paid[1]):null,meta});
          end++;
        }
        if(!periods.length)continue;
        title=periods.length>2?'История по периодам':'Визиты и услуги';
        note=l.replace(/^YCLIENTS · визиты с услугами(?: · )?|^История визитов и стоимости услуг$/,'');
        if(periods.length<=2){
          const old=periods.length===2?periods[0]:null,last=periods.at(-1);
          const legend=p=>p.range+(p.meta?' · '+p.meta:'');
          visual=dates(old?legend(old):'',legend(last));
          for(const [key,label,unit] of [['visits','Визиты',''],['gross','Сумма услуг',' ₽'],['ticket','Средний чек',' ₽'],['paid','Оплаченные услуги',' ₽']]){
            if(last[key]!==null&&(!old||old[key]!==null))visual+=pair(label,old?old[key]:null,last[key],unit);
          }
          const staff=[];
          while(end<lines.length){
            const r=lines[end].match(/^([^·]{1,65}) · (?:(\d+) → )?(\d+) виз\.$/);
            if(!r)break;
            staff.push([r[1],r[2]?num(r[2]):null,num(r[3])]);end++;
          }
          if(staff.length&&!(staff.length===1&&note.split(' · ')[0]===staff[0][0])){
            const max=Math.max(...staff.map(x=>Math.max(x[1]||0,x[2])));
            visual+='<h4>Визиты по мастерам</h4>'+staff.map(x=>pair(...x,'',max)).join('');
          }
        }else{
          const max=Math.max(...periods.map(p=>p.gross));
          visual=periods.map(p=>pair(p.range+' · '+pretty(p.visits)+' виз.'+(p.meta?' · '+p.meta:''),null,p.gross,' ₽',max)).join('');
        }
      }else if(parts && (lines[end]?.startsWith('Визиты ')||/^ · (Год к году|Сравнение периодов) · /.test(parts[3]))){
        const trusted=/^ · (Год к году|Сравнение периодов) · /.test(parts[3]);
        const notes=parts[3].replace(/^ · /,'').split(' · ');
        title=trusted?notes.shift():'Динамика';note=notes.join(' · ');
        const items=[],groups=[];
        let current=null;
        while(end<lines.length){
          const h=trusted&&lines[end].match(/^По мастерам · ([а-яё ]{2,42})$/i);
          if(h){current={label:h[1],rows:[]};groups.push(current);end++;continue;}
          const r=lines[end].match(/^([А-Яа-яЁёA-Za-z -]{1,65}) ([\d\s.,]+)( ₽)? → ([\d\s.,]+)( ₽)? \((.+)\)$/);
          if(!r||r[3]!==r[5]||(!trusted&&!/^(Визиты|Сумма услуг|Средний чек)$/.test(r[1])))break;
          const badge=/^(?:[+−-]?<?\d+(?:[.,]\d+)?%|нет базы для процента|без изменений)$/.test(r[6])?r[6]:'';
          const value=pair(r[1],num(r[2]),num(r[4]),r[3]||'',0,badge);
          if(!value)break;
          (current?current.rows:items).push(value);end++;
        }
        if(!items.length||(!trusted&&items.length<2)||groups.some(g=>!g.rows.length))continue;
        visual=dates(parts[1],parts[2])+items.join('')+groups.map(g=>'<details class="mr-team"><summary>По мастерам · '+esc(g.label)+'</summary>'+g.rows.join('')+'</details>').join('');
      }else if(l.startsWith('Финансовый отчёт · ')&&lines[end]?.startsWith('Выручка · ')){
        const entries=[];
        while(end<lines.length){
          const r=lines[end].match(/^(Выручка|Услуги|Товары|Сертификаты|Абонементы) · ([\d\s.,]+) ₽$/);
          if(!r)break;
          entries.push([r[1],null,num(r[2])]);end++;
        }
        if(entries.length!==5)continue;
        title='Финансовый отчёт';note=l.split(' · ')[1];
        const max=Math.max(...entries.map(r=>r[2]));
        visual=entries.map(r=>pair(...r,' ₽',max)).join('');
      }else{
        const r=l.match(/^За 28 полных дней к предыдущим 28 · визиты (\d+) → (\d+), новые гости (\d+) → (\d+), вернувшиеся (\d+) → (\d+)\.$/);
        if(!r)continue;
        title='Клиенты и визиты';note='';
        visual=dates('Предыдущие 28 дней','Последние 28 полных дней')+['Визиты','Новые гости','Вернулись'].map((n,j)=>pair(n,+r[1+j*2],+r[2+j*2])).join('');
      }
    }
    if(!visual||/NaN|Infinity/.test(visual))return '';
    const intro=lines.slice(0,begin).join('\n').trim(),tail=lines.slice(end).join('\n').trim();
    return (intro?esc(intro)+'\n\n':'')+'<section class="maya-report" aria-label="'+esc(title)+'">'+
      '<h3>'+esc(title)+'</h3>'+(note?'<div class="mr-note">'+esc(note)+'</div>':'')+visual+
      '<details><summary>Исходные цифры</summary><div>'+esc(lines.slice(begin,end).join('\n'))+'</div></details></section>'+
      (tail?'\n'+esc(tail):'');
  }

  function mayaSuggestions(work) {
    const prompts=work ? [
      ['🎙 Голосовой брифинг','Голосовой брифинг'],
      ['⚡ Диагностика MAYA','Диагностика MAYA'],
      ['Полный разбор за год','Покажи полный разбор салона по всем мастерам с начала года, год к году, без фильтров'],
      ['Показатели за 28 дней','Покажи показатели салона за 28 полных дней по мастерам'],
      ['Сводка за сегодня','Покажи сводку по салону за сегодня'],
      ['Свободные окна','Какие свободные окна есть сегодня у мастеров?'],
      ['Кто в смене','Кто из мастеров работает сегодня и завтра?']
    ] : [
      ['Записаться завтра','Хочу записаться на мужскую стрижку завтра'],
      ['Окна сегодня','Какие свободные окна есть на сегодня?'],
      ['Цены и услуги','Сколько стоит стрижка и моделирование бороды?']
    ];
    const capacity=work&&ceoAllowed()&&!guestDemo?'<button type="button" data-act="ceo-ops-plan">Загрузка на 14 дней →</button>':'';
    return capacity+prompts.map(([label,prompt])=>'<button type="button" data-act="maya-prompt" data-text="'+
      esc(prompt)+'">'+esc(label)+'</button>').join('');
  }

  function setMayaMenu(open) {
    const menu=document.getElementById('maya-quick-menu');
    if(!menu)return;
    menu.hidden=!open;
    menu.closest('form').querySelector('.maya-plus').setAttribute('aria-expanded',String(open));
  }
  document.addEventListener('click',ev=>{
    if(!ev.target.closest('.maya-plus, #maya-quick-menu:not([hidden])') && document.querySelector('#maya-quick-menu:not([hidden])'))setMayaMenu(false);
  },true);
  document.addEventListener('keydown',ev=>{
    if(ev.key==='Escape' && document.querySelector('#maya-quick-menu:not([hidden])')){
      setMayaMenu(false);
      document.querySelector('#club-chat-form .maya-plus')?.focus({preventScroll:true});
    }
  });

  function mayaJumpState(box){
    const jump=box.parentElement?.querySelector('.maya-bottom');
    if(jump){
      const card=box.querySelector('#ceo-widget');
      jump.hidden=box.scrollHeight-box.clientHeight-box.scrollTop<80||
        !!(card&&card.getBoundingClientRect().top<box.parentElement.querySelector('.chat-composer').getBoundingClientRect().top);
    }
  }
  function fitMayaDraft(field){
    const pill=field.parentElement;
    const wide=field.value.length>0 || document.activeElement===field;
    pill.classList.toggle('expanded',wide);
    field.style.height='auto';
    if(wide)field.style.height=Math.min(field.scrollHeight,156)+'px';
  }

  function formatOutgoingUserBubble(rawText) {
    const str = String(rawText || '');
    const lines = str.split('\n');
    if (lines.length <= 12 && str.length <= 900) {
      return esc(str);
    }
    const head = lines.slice(0, 4).join('\n');
    const tail = lines.slice(-2).join('\n');
    const mid = lines.slice(4, -2).join('\n');
    const hiddenCount = Math.max(0, lines.length - 6);
    if (hiddenCount < 4) return esc(str);
    return (
      '<div class="chat-paste-head">' + esc(head) + '</div>' +
      '<details class="chat-paste-fold">' +
      '<summary>Показать весь список (+' + hiddenCount + ' стр.)</summary>' +
      '<div class="chat-paste-mid">' + esc(mid) + '</div>' +
      '</details>' +
      '<div class="chat-paste-tail">' + esc(tail) + '</div>'
    );
  }

  // Only the plain bubble crossing the name has to be magnified. Keep one
  // clipped, inert text surface, never a second chat, link, widget or form.
  function bindMayaLens(box, status) {
    if (!status || !Element.prototype.attachShadow ||
        matchMedia('(prefers-reduced-transparency: reduce)').matches) return;
    const lens = document.createElement('span');
    lens.className = 'maya-lens';
    lens.setAttribute('aria-hidden', 'true');
    lens.setAttribute('inert', '');
    const glass = document.createElement('span');
    const sample = document.createElement('span');
    sample.className = 'maya-lens-sample';
    // Keep the sampled text out of the live region's textContent and slide copies.
    const surface = sample.attachShadow({mode:'closed'});
    glass.append(sample);
    lens.append(glass);
    status.prepend(lens);

    let source = null, frame = 0;
    function paint() {
      frame = 0;
      if (!box.isConnected || !status.isConnected) return;
      const r = status.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const rows = box.children;
      // Ordered flex rows. Don't walk the transcript on every scroll event.
      let lo = 0, hi = rows.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (rows[mid].getBoundingClientRect().bottom < r.top) lo = mid + 1;
        else hi = mid;
      }
      let bubble = null, rect;
      for (let i = lo; i < rows.length; i++) {
        const row = rows[i];
        if (row.getBoundingClientRect().top > r.bottom) break;
        if (!row.classList.contains('chat-bubble-wrap')) continue;
        const el = row.querySelector('.chat-bubble');
        if (el?.firstChild?.nodeType !== Node.TEXT_NODE) continue;
        const b = el.getBoundingClientRect();
        if (b.bottom >= r.top && b.top <= r.bottom && b.right >= r.left && b.left <= r.right) {
          bubble = el;
          rect = b;
          break;
        }
      }
      if (source !== bubble) {
        source = bubble;
        surface.textContent = bubble?.firstChild.data || '';
        lens.classList.toggle('has-sample', !!bubble);
        sample.classList.toggle('outgoing', !!bubble?.parentElement.classList.contains('guest'));
      }
      if (bubble) {
        sample.style.width = rect.width + 'px';
        sample.style.height = rect.height + 'px';
        sample.style.transform = 'translate3d(' + (rect.left - cx) + 'px,' + (rect.top - cy) + 'px,0)';
      }
    }
    function schedule() {
      if (!frame) frame = requestAnimationFrame(paint);
    }
    box.addEventListener('scroll', schedule, {passive:true});
    schedule();
    return schedule;
  }


  // Commit only on release. The original button can be detached while history loads.
  function bindMayaSendTap(form,field){
    const button=form.querySelector('.chat-send-circle');
    if(!button)return;
    let press=null;
    button.addEventListener('touchstart',ev=>{
      const t=ev.touches[0];
      press=ev.touches.length===1 && !button.disabled && !button.hidden
        ? {id:t.identifier,x:t.clientX,y:t.clientY,viewer:state.me,mode:state.chat.aiMode,
           live:mayaLiveSession,draft:field.value} : null;
    },{passive:true});
    const sameTap=t=>t && t.identifier===press.id && Math.hypot(t.clientX-press.x,t.clientY-press.y)<=18;
    button.addEventListener('touchmove',ev=>{
      if(press && (ev.touches.length!==1 || !sameTap(ev.touches[0])))press.moved=true;
    },{passive:true});
    button.addEventListener('touchcancel',()=>{press=null},{passive:true});
    button.addEventListener('touchend',ev=>{
      if(!press)return;
      const tap=press;
      const released=!tap.moved && !ev.touches.length && sameTap(ev.changedTouches[0]);
      press=null;
      if(!ev.cancelable)return; // Leave native activation to the browser in this case.
      ev.preventDefault(); // Suppress the second, synthesized click (possibly on the Live button).
      if(!released || !inMaya() || document.hidden || state.modal || mayaSheet ||
          tap.viewer!==state.me || tap.mode!==state.chat.aiMode || tap.live!==mayaLiveSession)return;
      const current=document.querySelector('#me-page-active #club-chat-form');
      const send=current?.querySelector('.chat-send-circle:not([hidden]):enabled');
      if(send && current.querySelector('#club-chat-input')?.value===tap.draft)send.click();
    },{passive:false});
  }

  let mayaLayoutObserver;
  function bindMayaComposer(box){
    bindRecording(box);
    mayaLayoutObserver?.disconnect();
    mayaLayoutObserver=null;
    const shell=document.querySelector('.app-shell');
    shell?.classList.toggle('maya-open',!!box);
    bindMayaSpark(box);
    if(!box)return;
    const view=box.closest('.chat-viewport');
    const field=view.querySelector('.chat-input');
    const header=view.querySelector('.chat-floating-header');
    const status=header.querySelector('.maya-live-status');
    const updateLens=bindMayaLens(box,status);
    const form=view.querySelector('.chat-composer');
    bindMayaSendTap(form,field);
    let previousTop=0, previousBottom=0, previousHeight=0, previousWidth=0;
    const measure=()=>{
      if(!box.isConnected)return;
      const height=box.clientHeight, width=box.clientWidth;
      if(!height || !width)return;
      const before=box.scrollTop;
      // On keyboard dismissal the browser may already have clamped scrollTop to the taller viewport.
      const pinned=box.scrollHeight-before-Math.max(previousHeight,height)<36;
      if(width!==previousWidth||height!==previousHeight){
        // Reserve room to read the conversation, including above a tall phone keyboard.
        view.classList.toggle('maya-tight',height<400);
        view.style.setProperty('--maya-text-max',Math.max(40,Math.min(144,Math.floor(height*.25),height-246))+'px');
        view.style.setProperty('--maya-menu-max',Math.max(80,Math.floor(height*.47))+'px');
        fitMayaDraft(field);
      }
      const top=header.offsetHeight+16,bottom=form.offsetHeight+14;
      if(top!==previousTop || bottom!==previousBottom || previousHeight!==height || previousWidth!==width){
        view.style.setProperty('--maya-workspace-max',Math.max(94, height - top - bottom + 12)+'px');
        view.style.setProperty('--maya-top',top+'px');
        view.style.setProperty('--maya-bottom',bottom+'px');
        if(previousHeight){
          // A keyboard resize must follow the focused card field, not the end of the transcript.
          if(document.activeElement?.matches('#ceo-widget input, #ceo-widget select'))ceoShowField();
          else if(pinned || (before>0 && top!==previousTop)){
            box.__programmaticScrollUntil=Date.now()+120;
            box.scrollTop=pinned?box.scrollHeight:before+top-previousTop;
          }
        }
        previousHeight=height;previousWidth=width;previousTop=top;previousBottom=bottom;
      }
      mayaJumpState(box);
      updateLens?.();
    };
    const resize=()=>{fitMayaDraft(field);measure()};
    field.addEventListener('focus',()=>{setMayaMenu(false);resize()});
    field.addEventListener('blur',()=>requestAnimationFrame(resize));
    // Keep the insertion point while interacting with the actions above the keyboard.
    form.addEventListener('pointerdown',ev=>{
      if(document.activeElement===field && ev.target.closest('button'))ev.preventDefault();
    });
    if(window.ResizeObserver){
      mayaLayoutObserver=new ResizeObserver(measure);
      if(updateLens)mayaLayoutObserver.observe(status,{box:'border-box'});
      for(const node of [box,header,form])mayaLayoutObserver.observe(node,{box:'border-box'});
    }else field.addEventListener('input',resize);
    measure();
  }

  // Local visual reactions only: no message content, sensors, or battery data are sent.
  const sparkState={node:null,mode:null,waiting:false,lastReply:'',lastTouch:Date.now(),until:0,face:'',timer:0,thoughtTimer:0,serverThought:'',battery:null,batteryChecked:false};

  function buildMayaThoughtPlan(mode, text, privateQuery, web) {
    const q = String(text || '').toLowerCase();
    if (privateQuery) {
      return [
        'Ищу гостя в базе',
        'Сверяю с YCLIENTS',
        'Проверяю историю…',
      ];
    }
    if (web) {
      return [
        'Ищу в источниках',
        'Фильтрую факты',
        'Пишу выжимку…',
      ];
    }
    if (mode === 'personal') {
      if (/цел|планк/.test(q)) {
        return [
          'Открываю расчётный цикл с четверга по среду…',
          'Сверяю проведённые оплаты в YCLIENTS…',
          'Считаю остаток до твоей личной цели…',
        ];
      }
      if (/чек|рекорд|конверс/.test(q)) {
        return [
          'Достаю твои завершённые визиты из YCLIENTS…',
          'Считаю личный средний чек и долю допуслуг…',
          'Сравниваю динамику с прошлой неделей…',
        ];
      }
      if (/закрыт.*окн|кем закрыт|приглас/.test(q)) {
        return [
          'Ищу свободные окна от 60 минут в смене…',
          'Проверяю твоих постоянных гостей к возврату…',
          'Считаю потенциал дохода со слота…',
        ];
      }
      if (/потенциал|допродаж|заработ|доход|перезап/.test(q)) {
        return [
          'Открываю твой график смены в YCLIENTS…',
          'Проверяю историю допуслуг каждого гостя…',
          'Считаю твой потенциал дохода в рублях…',
        ];
      }
      return [
        'Смотрю расписание твоей смены в YCLIENTS…',
        'Проверяю карточку и пожелания гостя…',
        'Готовлю подсказку к визиту…',
      ];
    }
    if (mode === 'client') {
      if (/запис|окош|слот|свобод|завтра|сегодня|стриж|бород|перенес|отмен/.test(q)) {
        return [
          'Иду в YCLIENTS и смотрю графики мастеров…',
          'Проверяю свободные окна под услугу…',
          'Подбираю удобное время…',
        ];
      }
      return [
        'Разбираю ваш вопрос…',
        'Сверяю услуги и актуальный прайс салона…',
        'Формулирую ответ…',
      ];
    }
    // MAYA CEO (mode === 'staff')
    if (/почему|просад|просел|меньше|упал|отста/.test(q)) {
      return [
        'Разбираю вопрос и определяю периоды…',
        'Иду в базу салона и достаю визиты из YCLIENTS…',
        'Сравниваю смены, средний чек и возврат гостей…',
        'Свожу причины и проверяю расчёты…',
      ];
    }
    if (/зарплат|выруч|прибыл|касс|заработ|остат|вик|админ|аренд|налог|деньг|чек/.test(q)) {
      return [
        'Определяю нужные даты по Москве…',
        'Иду в кассу YCLIENTS за выручкой и оплатами…',
        'Считаю доли мастеров и смены администратора…',
        'Сверяю итоговые цифры…',
      ];
    }
    if (/смен|график|окн|работ|загруз|просто[йя]|кресл/.test(q)) {
      return [
        'Открываю журнал смен в YCLIENTS…',
        'Проверяю рабочие часы и записи мастеров…',
        'Считаю реальную загрузку и свободные окна…',
      ];
    }
    if (/потерян|спящ|клиент|гост|возврат|когорт|баз|ушл|риск/.test(q)) {
      return [
        'Открываю базу клиентов салона…',
        'Фильтрую историю посещений из YCLIENTS…',
        'Собираю точную выборку по гостям…',
      ];
    }
    if (/цен|прайс|скидк|подним|дешев|дорож|симул|если/.test(q)) {
      return [
        'Достаю текущий прайс и статистику услуг…',
        'Моделирую изменение выручки и долей…',
        'Считаю влияние на чистый доход…',
      ];
    }
    if (/реклам|директ|вк|vk|маркетинг|отзыв|2гис|конкурент/.test(q)) {
      return [
        'Проверяю рекламные метки и источники…',
        'Сверяю заявки с визитами в YCLIENTS…',
        'Готовлю сводку по окупаемости…',
      ];
    }
    return [
      'Разбираю твой вопрос…',
      'Иду в базу и достаю данные из YCLIENTS…',
      'Проверяю цифры и формулирую ответ…',
    ];
  }

  function formatSingleThoughtText(raw) {
    const clean = String(raw || '').replace(/\s*·\s*/g, ' — ').replace(/\s+/g, ' ').trim();
    if (!clean) return 'Разбираю вопрос…';
    return clean.charAt(0).toUpperCase() + clean.slice(1);
  }

  function renderSingleThoughtDOM(labelEl, text) {
    if (!labelEl) return;
    const formatted = formatSingleThoughtText(text);
    if (labelEl.dataset.thoughtSig === formatted) return;
    labelEl.dataset.thoughtSig = formatted;
    labelEl.innerHTML = '<span class="maya-thought-single">' + esc(formatted) + '</span>';
  }

  function applyLiveStatusThought(nextText) {
    if (!nextText) return;
    const formatted = formatSingleThoughtText(nextText);
    sparkState.workLabel = formatted;
    if (mayaLiveSession && !mayaLiveSession.closed && mayaLiveSession.phase === 'think') {
      mayaLiveSession.statusLabel = formatted;
      const inp = document.getElementById('club-chat-input');
      if (inp) inp.placeholder = formatted;
    }
    const status = sparkState.node?.closest('.maya-heading')?.querySelector('#maya-live-status');
    if (status && status.dataset.mood === 'thinking') {
      renderSingleThoughtDOM(status.querySelector('.maya-status-label'), formatted);
    }
  }

  function stopMayaThoughtStream() {
    if (sparkState.thoughtTimer) {
      clearInterval(sparkState.thoughtTimer);
      sparkState.thoughtTimer = 0;
    }
    sparkState.serverThought = '';
  }

  function setMayaServerThought(thoughtText) {
    const clean = String(thoughtText || '').trim();
    if (!clean || clean === sparkState.serverThought) return;
    sparkState.serverThought = clean;
    applyLiveStatusThought(clean);
  }

  function startMayaThoughtStream(mode, text, privateQuery, web) {
    stopMayaThoughtStream();
    const steps = buildMayaThoughtPlan(mode, text, privateQuery, web);
    let idx = 0;
    sparkState.workLabel = formatSingleThoughtText(steps[0] || 'Разбираю вопрос…');
    sparkState.thoughtTimer = setInterval(() => {
      if (!state.chat.sending && !state.chat.shiftRequest && !sparkState.waiting) {
        stopMayaThoughtStream();
        return;
      }
      if (sparkState.serverThought) return;
      if (idx + 1 < steps.length) {
        idx += 1;
        applyLiveStatusThought(steps[idx]);
      }
    }, 950);
    return sparkState.workLabel;
  }

  function mayaWorkLabel(mode,text,privateQuery,web){
    return buildMayaThoughtPlan(mode, text, privateQuery, web)[0] || 'Разбираю вопрос…';
  }
  function paintMayaSpark(){
    const s=sparkState, n=s.node;
    clearTimeout(s.timer);
    if(!n?.isConnected)return;
    const now=Date.now();
    const paused=document.hidden;
    const low=s.battery && !s.battery.charging && s.battery.level<=.18;
    const hadError=Boolean(state.chat.sendError||state.chat.aiError);
    const mood=navigator.onLine===false?'offline':s.waiting?'thinking':
      (s.face==='play'&&s.until>now)?'play':hadError?'error':
      s.until>now&&s.face==='reply'?'reply':low?'low':now-s.lastTouch>30000?'sleep':
      document.activeElement?.id==='club-chat-input'?'attentive':s.until>now&&s.face==='hello'?'hello':now-s.lastTouch>=10000?'sit':'idle';
    if (mood !== 'thinking' && s.thoughtTimer && !state.chat.sending && !state.chat.shiftRequest) {
      stopMayaThoughtStream();
    }
    n.dataset.mood=mood;
    n.dataset.pose=mood==='thinking'?'ponder':mood==='play'&&s.until-now>1700?'wink':'rest';
    const status=n.closest('.maya-heading')?.querySelector('#maya-live-status');
    if(status){
      const label=status.querySelector('.maya-status-label');
      status.dataset.mood=mood;
      if(mood==='thinking'){
        const curText = s.workLabel || (state.chat.shiftRequest ? 'Смотрю расписание твоей смены в YCLIENTS…' : 'Разбираю вопрос…');
        renderSingleThoughtDOM(label, curText);
      }else{
        delete label.dataset.thoughtSig;
        const text=mood==='offline'?'Нет соединения':mood==='error'?'Не удалось ответить':status.dataset.chatTitle||'Maya';
        if(label.textContent!==text)label.textContent=text;
      }
    }
    n.classList.toggle('maya-spark-paused',paused);
    if(!paused){
      const next=[s.until,s.lastTouch+10000,s.lastTouch+30001,mood==='play'?s.until-1700:0].filter(t=>t>now);
      if(next.length)s.timer=setTimeout(paintMayaSpark,Math.min(...next)-now+16);
    }
  }
  function touchMayaSpark(play=false){
    if(!sparkState.node?.isConnected)return;
    sparkState.lastTouch=Date.now();
    if(play&&!sparkState.waiting){
      if(sparkState.node.dataset.mood==='play'){
        sparkState.node.dataset.mood='idle';
        // Restart the wave even on consecutive taps.
        void sparkState.node.offsetWidth;
      }
      sparkState.face='play';sparkState.until=Date.now()+2400;
    }
    paintMayaSpark();
  }
  function bindMayaSpark(box){
    const s=sparkState;
    s.node=box?.closest('.chat-viewport')?.querySelector('.maya-spark')||null;
    if(!s.node){s.mode=null;clearTimeout(s.timer);return;}
    const mode=state.chat.aiMode;
    const waiting=Boolean(state.chat.sending||state.chat.shiftRequest||(mayaLiveSession&&!mayaLiveSession.closed&&mayaLiveSession.phase==='think'));
    if (!waiting && s.thoughtTimer) stopMayaThoughtStream();
    const last=state.chat.aiMessages.at(-1);
    const reply=last?.role==='bot'||last?.role==='assistant'?last.id||String(state.chat.aiMessages.length):'';
    if(!s.mode||s.mode!==mode){s.mode=mode;s.until=Date.now()+2100;s.face='hello';s.lastTouch=Date.now();}
    else if(s.waiting&&!waiting&&reply&&reply!==s.lastReply&&!state.chat.sendError&&!state.chat.aiError){
      s.until=Date.now()+3850;s.face='reply';s.lastTouch=Date.now();
    }
    s.waiting=waiting;s.lastReply=reply;
    if(!s.batteryChecked&&typeof navigator.getBattery==='function'){
      s.batteryChecked=true;
      navigator.getBattery().then(battery=>{
        s.battery=battery;
        for(const event of ['levelchange','chargingchange'])battery.addEventListener(event,paintMayaSpark);
        paintMayaSpark();
      }).catch(()=>{});
    }
    paintMayaSpark();
  }
  for(const e of ['online','offline','visibilitychange','blur','focus']){
    const target=e==='visibilitychange'?document:window;
    target.addEventListener(e,()=>{if(e==='focus'||(e==='visibilitychange'&&!document.hidden))touchMayaSpark();else paintMayaSpark();});
  }
  for(const e of ['input','focusin','focusout','pointerdown']){
    document.addEventListener(e,ev=>{
      if(ev.target.closest?.('.chat-viewport'))queueMicrotask(()=>touchMayaSpark());
    },true);
  }

  function mayaSpark(){
    return '<span class="maya-character maya-spark" data-mood="idle" aria-hidden="true"><span class="maya-motion">' +
      "<svg viewBox=\"0 0 100 124\" overflow=\"visible\" focusable=\"false\"><defs><linearGradient id=\"maya-graphite-case\" x1=\".17\" y1=\".14\" x2=\".78\" y2=\".87\"><stop stop-color=\"#dbf63f\"/><stop offset=\".38\" stop-color=\"#a0ba00\"/><stop offset=\"1\" stop-color=\"#577000\"/></linearGradient><linearGradient id=\"maya-graphite-rim\" x1=\".14\" y1=\"0\" x2=\".7\" y2=\".94\"><stop stop-color=\"#f3ff9a\"/><stop offset=\".35\" stop-color=\"var(--accent,#dfff00)\"/><stop offset=\"1\" stop-color=\"#90ab00\"/></linearGradient><linearGradient id=\"maya-graphite-visor\" x1=\".18\" y1=\"0\" x2=\".81\" y2=\"1\"><stop stop-color=\"#27301b\"/><stop offset=\".58\" stop-color=\"#182015\"/><stop offset=\"1\" stop-color=\"#0e110c\"/></linearGradient><radialGradient id=\"maya-graphite-body\" cx=\".41\" cy=\".28\" r=\".79\"><stop stop-color=\"#ebff74\"/><stop offset=\".60\" stop-color=\"var(--accent,#dfff00)\"/><stop offset=\"1\" stop-color=\"#748c00\"/></radialGradient><linearGradient id=\"maya-santa-red\" x1=\".2\" y1=\".05\" x2=\".82\" y2=\".95\"><stop stop-color=\"#ff453a\"/><stop offset=\".52\" stop-color=\"#dc1e1e\"/><stop offset=\"1\" stop-color=\"#8f0c10\"/></linearGradient><linearGradient id=\"maya-santa-fur\" x1=\"0\" y1=\"0\" x2=\"0\" y2=\"1\"><stop stop-color=\"#ffffff\"/><stop offset=\".75\" stop-color=\"#eef3f8\"/><stop offset=\"1\" stop-color=\"#cfd9e4\"/></linearGradient></defs><ellipse class=\"maya-spark-shadow\" cx=\"54\" cy=\"118\" rx=\"25\" ry=\"3.5\" fill=\"#101214\" opacity=\".29\"/><g class=\"maya-spark-body\"><g class=\"maya-graphite-limbs\" fill=\"url(#maya-graphite-body)\" stroke=\"#617a00\" stroke-width=\"1\"><path class=\"maya-step maya-step-left\" d=\"M34 96Q43 93 53 97L52 109Q51 117 45 117H38Q31 116 32 109Z\"/><path class=\"maya-step maya-step-right\" d=\"M55 96Q64 94 74 96L74 108Q73 118 66 118H62Q55 118 54 111Z\"/><path class=\"maya-torso\" d=\"M43 79C51 77 63 77 70 80Q76 83 76 94L74 103Q69 109 55 108Q39 109 32 103L32 94Q33 83 43 79Z\"/><g class=\"maya-seated-feet\"><ellipse cx=\"36\" cy=\"111\" rx=\"12\" ry=\"8\"/><ellipse cx=\"67\" cy=\"111\" rx=\"12\" ry=\"8\"/></g><path class=\"maya-arm-left\" d=\"M36 82Q28 84 27 91L26 96Q26 102 31 102L38 100Q42 96 42 89Q42 83 36 82Z\"/><path class=\"maya-graphite-wave\" d=\"M71 84Q76 82 80 86L86 93Q90 100 84 103Q80 105 76 102L69 95Q66 89 71 84Z\"/></g><g class=\"maya-graphite-head\"><path d=\"M13 51C13 30 18 15 30 11C39 7 52 9 68 13Q90 17 94 34L95 60Q95 80 75 88Q59 92 40 86L25 80C16 75 12 65 13 51Z\" fill=\"url(#maya-graphite-case)\" stroke=\"#93ad00\" stroke-width=\"1.05\"/><path d=\"M23 41Q27 39 30 42L30 57Q28 61 23 60L19 57L19 46Q19 43 23 41Z\" fill=\"#728d00\" stroke=\"#accc12\" stroke-width=\"1.1\"/><path d=\"M42 22Q53 17 73 20Q92 23 95 40L95 60Q94 78 80 83Q65 88 47 83Q36 80 33 69Q29 58 32 43Q34 29 42 22Z\" fill=\"url(#maya-graphite-rim)\"/><path d=\"M47 27Q57 23 74 26Q88 29 89 43L89 59Q88 73 77 77Q64 81 49 77Q39 75 37 66Q35 57 38 43Q40 32 47 27Z\" fill=\"url(#maya-graphite-visor)\" stroke=\"#151a1b\" stroke-width=\"1.55\"/><path d=\"M34 31Q39 22 51 20Q71 17 83 24\" fill=\"none\" stroke=\"#fdffd8\" stroke-opacity=\".42\" stroke-width=\"1.9\" stroke-linecap=\"round\"/><path d=\"M42 44Q45 35 51 32\" fill=\"none\" stroke=\"#deeae8\" stroke-opacity=\".22\" stroke-width=\"1.6\" stroke-linecap=\"round\"/><g class=\"maya-hood-face\" fill=\"none\" stroke=\"#fbfff0\" stroke-width=\"4.9\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><g class=\"maya-face-default\"><g class=\"maya-spark-eyes\" fill=\"#fbfff0\" stroke=\"none\"><rect x=\"44\" y=\"44\" width=\"14\" height=\"19\" rx=\"4.5\"/><rect x=\"67\" y=\"43\" width=\"14\" height=\"19\" rx=\"4.5\"/></g></g><g class=\"maya-face-sit\" fill=\"#fbfff0\" stroke=\"none\"><circle cx=\"51\" cy=\"52\" r=\"7.4\"/><circle cx=\"72\" cy=\"51\" r=\"7.4\"/><path d=\"M55 63Q64 65 73 62Q69 71 63 70Q58 69 55 63Z\"/></g><g class=\"maya-face-wink\"><path d=\"M44 51q7-10 15-1\"/><rect x=\"68\" y=\"43\" width=\"12\" height=\"15\" rx=\"4\" fill=\"#fbfff0\" stroke=\"none\"/><path d=\"M50 61Q63 64 76 60Q73 71 63 72Q55 71 50 61Z\" fill=\"#fbfff0\" stroke=\"none\"/></g><g class=\"maya-face-attentive\"><path d=\"M44 41q5-5 11-4m11 0q7-3 14 3\"/><path d=\"M50 49v14m23-15v14\" stroke-width=\"8\"/></g><g class=\"maya-face-thinking\" stroke=\"none\" fill=\"#fbfff0\"><g class=\"maya-lime-glance\"><rect x=\"49\" y=\"37\" width=\"12\" height=\"17\" rx=\"6\"/><rect x=\"70\" y=\"36\" width=\"12\" height=\"17\" rx=\"6\"/></g><g class=\"maya-hood-dots\"><circle cx=\"53\" cy=\"65\" r=\"3.4\"/><circle cx=\"63\" cy=\"65\" r=\"3.4\"/><circle cx=\"73\" cy=\"65\" r=\"3.4\"/></g></g><g class=\"maya-face-happy\"><path d=\"M43 54q7-13 16-1m7-1q7-12 16-1\"/><path d=\"M50 61Q63 64 76 59Q74 70 64 72Q55 72 50 61Z\" fill=\"#fbfff0\" stroke=\"none\"/></g><g class=\"maya-face-error\"><path d=\"m42 46 16 5q-2 8-8 6-6-1-8-11Zm22 4 17-4q-2 10-9 11-6 0-8-7Z\" fill=\"#fbfff0\" stroke=\"none\"/><path d=\"M54 69q8-8 17-3\"/></g><g class=\"maya-face-offline\"><path d=\"M47 54h31\"/><circle cx=\"47\" cy=\"54\" r=\"4.2\" fill=\"#fbfff0\"/><circle cx=\"78\" cy=\"54\" r=\"4.2\" fill=\"#fbfff0\"/></g><g class=\"maya-face-sleep\"><path d=\"M43 51q8 11 17 0m5-1q8 10 17 0\"/></g><g class=\"maya-face-low\" stroke=\"#e6ff64\"><rect x=\"47\" y=\"46\" width=\"29\" height=\"19\" rx=\"3\"/><path d=\"M81 52v7\"/><rect x=\"51\" y=\"50\" width=\"6\" height=\"11\" rx=\"1\" fill=\"#e6ff64\" stroke=\"none\"/></g></g><g class=\"maya-santa-hat\"><path d=\"M23 19Q50 11 77 20\" fill=\"none\" stroke=\"#0e110c\" stroke-opacity=\".24\" stroke-width=\"4.2\" stroke-linecap=\"round\"/><path d=\"M25 14C28 -3 44 -14 58 -10C48 -5 36 -2 22 4C16 7 13 10 12 14C15 15 20 15 25 14Z\" fill=\"#b81216\"/><path d=\"M24 14C27 -5 46 -15 62 -7C70 -3 74 6 76 15Q50 6 24 14Z\" fill=\"url(#maya-santa-red)\" stroke=\"#8c0c10\" stroke-width=\"1.1\" stroke-linejoin=\"round\"/><path d=\"M36 4C43 -4 53 -7 62 -3\" fill=\"none\" stroke=\"#ff9e98\" stroke-opacity=\".55\" stroke-width=\"1.8\" stroke-linecap=\"round\"/><path d=\"M20 14Q49 4 79 16Q82 21 76 23Q49 12 22 22Q16 20 20 14Z\" fill=\"url(#maya-santa-fur)\" stroke=\"#c2cedb\" stroke-width=\"1\" stroke-linejoin=\"round\"/><circle cx=\"13\" cy=\"11\" r=\"6.4\" fill=\"url(#maya-santa-fur)\" stroke=\"#c2cedb\" stroke-width=\"1\"/><circle cx=\"11.2\" cy=\"9\" r=\"2\" fill=\"#ffffff\" opacity=\".85\"/></g></g><g class=\"maya-thought-hand\" stroke-linejoin=\"round\" stroke-linecap=\"round\"><path d=\"M67 89Q64 95 69 100Q77 106 82 99L87 89L76 83Z\" fill=\"url(#maya-graphite-case)\" stroke=\"#627b00\" stroke-width=\"1.5\"/><path d=\"M72 92Q66 91 65 87L60 85Q57 82 60 79Q62 77 66 79L72 81L80 73Q83 69 87 72Q90 75 87 79L85 82Q90 85 87 90L84 94Q79 98 72 92Z\" fill=\"url(#maya-graphite-body)\" stroke=\"#526800\" stroke-width=\"1.7\"/><path d=\"M74 81L82 74Q84 72 85 74\" fill=\"none\" stroke=\"#f9ffad\" stroke-width=\"1.9\"/></g></g></svg>" + '</span></span>';
  }

  // Short-lived read-only previews. Never serialize into messages, history or model input.
  let ceoWorkState = null;
  const ceoWorkPeriods = {
    overview: [['day','День'],['week','Неделя'],['month','Месяц']],
    salaries: [['day','День'],['week','Неделя'],['month','Месяц'],['open_pay_cycle','Этот цикл'],['prev_pay_cycle','К выплате']]
  };
  function ceoWorkReset() { ceoWorkState = null; }
  function ceoWorkAllowed(id) {
    return ['schedule','shifts','notifications','overview','salaries','security'].includes(id) &&
      mayUseWorkChat() && !lockedAway && !gate && ceoActive(id) &&
      (id !== 'security' || canManageAccess());
  }
  function ceoWorkLive(w) {
    return !!w && ceoWorkState === w && w.viewer === state.me && ceoWorkAllowed(w.id);
  }
  function ceoWorkDateOK(d) {
    return /^\d{4}-\d\d-\d\d$/.test(d) && addDaysISO(d,0) === d;
  }
  // Salary summary is rendered only while a finance grant is active. Never add it to chat history.
  function ownerEarnings(d) {
    const r=d.owner_income, m=d.owner_personal;
    const reasons={
      future:'Этот период ещё не начался.',
      admins:'Не удалось проверить все смены и ставки администраторов. Обновите отчёт.',
      refund:'Есть возврат за услуги. Сверьте его в YCLIENTS перед расчётом.',
      unassigned:'Есть оплаты без привязки к мастеру. Уточните их в YCLIENTS.'
    };
    const unavailable={message:'Не удалось сверить заработок. Обновите отчёт.'};
    if (!r || r.status!=='ok') return {message:reasons[r?.status] || unavailable.message};
    const {through,own,from_team:rest,total}=r;
    const {service_revenue:services,hired_gross_total:gross,hired_salary_total:staff,admins_salary_total:admins}=d;
    if (!m?.is_owner || m.staff_id!==1461615 || m.percent!==100 ||
        ![own,rest,total,services,gross,staff,admins].every(Number.isSafeInteger) ||
        Math.min(own,gross,staff,admins)<0 || m.salary!==own || m.gross!==own ||
        !ceoWorkDateOK(through) || through<d.start || through!==(d.end<todayMoscowISO()?d.end:todayMoscowISO()) ||
        d.unassigned_service_gross!==0 || services!==gross+own || total!==own+rest ||
        rest!==gross-staff-admins) return unavailable;
    if(!Array.isArray(d.hired_masters)||!Array.isArray(d.admins_payroll))return unavailable;
    const people=[], shifts=[], ids=new Set([m.staff_id]);
    let checkedGross=0,checkedPay=0,checkedShifts=0;
    for(const partner of d.hired_masters) {
      if(!partner || partner.is_owner || ids.has(partner.staff_id) || !partner.name ||
          ![partner.staff_id,partner.percent,partner.gross,partner.salary].every(Number.isSafeInteger) ||
          partner.percent<0 || partner.percent>100 || partner.salary<0 || partner.salary>partner.gross) return unavailable;
      ids.add(partner.staff_id);
      checkedGross+=partner.gross;
      checkedPay+=partner.salary;
      people.push([partner.name+' · '+(100-partner.percent)+'%',partner.gross-partner.salary]);
    }
    for (const a of d.admins_payroll) {
      if (!a || ids.has(a.staff_id) || ![a.staff_id,a.shifts_worked,a.shift_rate_rub,a.salary].every(Number.isSafeInteger) ||
          a.shifts_worked<0 || a.shift_rate_rub<0 || a.shifts_worked*a.shift_rate_rub!==a.salary) return unavailable;
      ids.add(a.staff_id);
      checkedShifts+=a.salary;
      shifts.push(['Админ · '+a.shifts_worked+' × '+fmtRub(a.shift_rate_rub),-a.salary]);
    }
    if(checkedGross!==gross||checkedPay!==staff||checkedShifts!==admins||!shifts.length)return unavailable;
    return {start:d.start,through,own,rest,total,gross,staff,admins,services,people,shifts};
  }
  function renderOwnerEarnings(info) {
    if (!financial || state.me?.role!=='owner' || lockedAway) return '';
    if (info.message) return '<div class="owner-income-info" role="status">'+esc(info.message)+'</div>';
    const {start,through,own,rest,total,gross,staff,admins,services}=info;
    const range=fmtDateHuman(start)+(start===through?'':' — '+fmtDateHuman(through));
    const row=(label,amount,kind='')=>'<div class="income-line '+kind+'"><span>'+esc(label)+'</span><strong>'+esc(fmtRub(amount))+'</strong></div>';
    const split=total>0 && rest>=0 ? '<div class="income-bar" aria-hidden="true"><span style="width:'+
      (100*own/total).toFixed(2)+'%"></span></div>' : '';
    return '<section data-owner-income aria-label="Мой заработок">'+
      '<div class="income-range">'+esc(range)+' · МСК</div><div class="income-title">Итого после зарплат</div>'+
      '<strong class="income-total">'+esc(fmtRub(total))+'</strong>'+split+
      row('Мои услуги · 100%',own,'income-own')+row('От команды после ЗП',rest,'income-team')+
      '<div class="income-caption">Моя доля по мастерам</div>'+
      info.people.map(([name,value])=>row(name,value)).join('')+
      info.shifts.map(([name,value])=>row(name,value)).join('')+
      '<details><summary>Сверка с YCLIENTS</summary>'+
      row('Все оплаченные услуги',services)+row('Из них услуги других мастеров',gross)+
      row('Начислено другим мастерам',-staff)+row('Администраторы',-admins)+
      '<p>Ваши услуги уже входят в общую сумму. Доли рассчитаны по ставкам MAYA. Смена учитывается с начала по графику. Подтверждение выплаты повторно сумму не уменьшает.</p></details>'+
      '<div class="income-range">Только услуги. Аренда, налоги и другие расходы не вычтены.</div></section>';
  }
  function salaryDatesMatch(d,period,date) {
    if (!ceoWorkDateOK(d.start)||!ceoWorkDateOK(d.end)||d.start>d.end||(d.period&&d.period!==period))return false;
    if (period==='day') return d.start===date && d.end===date;
    if (period==='month') return d.start===date.slice(0,7)+'-01' && d.end===addDaysISO(shiftMonthYM(date.slice(0,7),1)+'-01',-1);
    if (period==='week') return d.start<=date&&d.end>=date&&parseISODate(d.start).getDay()===1&&d.end===addDaysISO(d.start,6);
    const cycle=period==='prev_pay_cycle'?d.pay_cycles?.previous_cycle:d.pay_cycles?.open_cycle;
    return cycle && d.start===cycle.start && d.end===cycle.end;
  }
  function salaryRange(d) {
    const end=d.owner_income?.through || d.end;
    return fmtDateHuman(d.start)+(d.start===end?'':' — '+fmtDateHuman(end));
  }
  function salaryDate(period,date) {
    return period==='month'?date.slice(0,7)+'-01':date;
  }


  function ceoWorkParams(id, text) {
    if(id==='salaries'){
      const income=ceoPersonalQuery(text);
      if(income)return {...income,personal:true};
    }
    const today = todayMoscowISO(), t = String(text || '').toLowerCase();
    const short = t.match(/(?:^|\D)(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?(?!\d)/);
    const stamp = t.match(/\d{4}-\d\d-\d\d/)?.[0] || (short &&
      [short[3] || today.slice(0,4),short[2].padStart(2,'0'),short[1].padStart(2,'0')].join('-'));
    const shift = /послезавтра/.test(t) ? 2 : /завтра/.test(t) ? 1 : /позавчера/.test(t) ? -2 : /вчера/.test(t) ? -1 : 0;
    let date = stamp && ceoWorkDateOK(stamp) ? stamp : addDaysISO(today,shift);
    const prev = /прошл|предыдущ/.test(t), next = /следующ/.test(t);
    const week = /недел/.test(t), month = /месяц/.test(t);
    let period = 'day';
    if (id === 'salaries') {
      if (/недел|цикл/.test(t)) period = prev ? 'prev_pay_cycle' : 'open_pay_cycle';
      else if (month) period = 'month';
      else if (!stamp && !shift && !/сегодня|день/.test(t)) period = 'prev_pay_cycle';
      date=salaryDate(period,date);
    } else if (id === 'overview') {
      period = month ? 'month' : week ? 'week' : 'day';
      if (!stamp && month && (prev || next)) date = shiftMonthYM(today.slice(0,7),prev ? -1 : 1) + '-01';
    }
    if (id !== 'salaries' && !stamp && !shift && week && (prev || next || /эту|текущ/.test(t))) {
      date = addDaysISO(today, 1 - (parseISODate(today).getDay() || 7) + (prev ? -7 : next ? 7 : 0));
    }
    return {date, period};
  }

  async function ceoWorkRead(w) {
    if (w.id === 'schedule') {
      // Same staff list and day as the full journal. No names or numbers of guests in the result.
      const rows = await Promise.all(STAFF_CATALOG.map(async st => {
        const day = await api('schedule',{date:w.date, staff_id:st.id, include_admin:false});
        if (!Array.isArray(day.records) || (day.staff_id && Number(day.staff_id) !== st.id)) throw Error();
        const col = normalizeScheduleColumn(day,st);
        return {staff:st.id, name:st.short, on:col.is_working, count:col.records.length};
      }));
      return {rows, working:rows.filter(x=>x.on).length, count:rows.reduce((n,x)=>n+x.count,0)};
    }
    if (w.id === 'shifts') {
      const data = await api('shift',{mode:'view',date_from:w.date,date_to:addDaysISO(w.date,6)});
      if (!Array.isArray(data.masters) || !data.masters.length) throw Error();
      const names = people => people.map(p => {
        const day = p.days?.find(d=>d.date===w.date);
        if (!day) throw Error();
        return day.is_working ? firstNameOf(p.name,'Сотрудник') : '';
      }).filter(Boolean);
      return {masters:names(data.masters), admins:Array.isArray(data.admins) ? names(data.admins) : null};
    }
    // Calling syncMasterPushStatus could renew a subscription. This card only reads its status.
    const android = androidPushBridge(), sub = await currentPushSubscription();
    if (!ceoWorkLive(w)) return;
    const data = await api('push',{mode:'status',android,endpoint:sub?.endpoint || ''});
    if (!ceoWorkLive(w)) return;
    const native = nativePushAvailable();
    const local = native ? await nativePush('status') : null;
    const enabled = data.subscribed && (native ? data.native && local?.active && local?.allowed :
      android || (sub && window.Notification?.permission === 'granted'));
    const status = native && data.subscribed && !data.native ? 'Через Chrome' :
      !android && !directPushAvailable() ? 'Недоступны' :
      !android && window.Notification?.permission === 'denied' ? 'Запрещены' :
      data.subscribed == null ? 'Нет данных' : enabled ? 'Подключены' : 'Не подключены';
    return {status,devices:Number.isInteger(data.devices_count) ? data.devices_count : null};
  }

  // Replacing the request object invalidates any late response, even if the same date is reselected.
  function ceoWorkFilters({id,viewer,period,date,personal}) {
    return {id,viewer,period,date,personal};
  }
  function ceoWorkConceal() {
    const w=ceoWorkState;
    if (!w || !ceoWorkPeriods[w.id] || !(w.data || w.reading)) return;
    ceoWorkState=ceoWorkFilters(w);
    render();
  }
  document.addEventListener('visibilitychange',()=>{ if(document.hidden)ceoWorkConceal(); },true);
  window.addEventListener('pagehide',ceoWorkConceal,true);

  function ceoWorkTotals(w,d) {
    if (!ceoWorkDateOK(d.start) || !ceoWorkDateOK(d.end) || d.start>d.end ||
        (w.period==='day' && (d.start!==w.date || d.end!==w.date)) ||
        (w.id==='overview' && (d.start>w.date || d.end<w.date))) throw Error();
    const range = fmtDateHuman(d.start)+(d.end===d.start?'':' — '+fmtDateHuman(d.end));
    const amount = v => {
      if ((typeof v!=='number' && !(typeof v==='string' && v.trim())) || !Number.isFinite(Number(v))) throw Error();
      return Number(v);
    };
    if (w.id==='salaries') {
      if(!salaryDatesMatch(d,w.period,w.date)) throw Error();
      const income=ownerEarnings(d);
      if (w.personal || (d.owner_income && income.message)) return {income};
      const masters=amount(d.hired_salary_total), admins=amount(d.admins_salary_total);
      return {range:salaryRange(d),label:'Начислено команде', total:masters+admins,
        rows:[['Наёмные мастера',fmtRub(masters)],['Администраторы',fmtRub(admins)]]};
    }
    const rows=[['Оплачено услуг',fmtRub(amount(d.service_revenue))]];
    if (d.utilization?.utilization_label) rows.push(['Загрузка салона',d.utilization.utilization_label]);
    return {range, label:'Общая выручка', total:amount(d.total_revenue), rows};
  }
  async function ceoWorkFinance(current) {
    if (!ceoWorkLive(current) || !ceoWorkPeriods[current.id] || current.busy || state.modal || document.hidden) return;
    const w=ceoWorkState={...ceoWorkFilters(current),busy:true};
    render();
    try {
      // A new date requires fresh figures, not a new device check.
      if (!await requestUnlock('finance',w.viewer.device_lock) || !ceoWorkLive(w) ||
          !financial || document.hidden || state.modal) return;
      const access=financial;
      const payload={period:w.period};
      if (w.id==='overview'||!w.period.endsWith('cycle')) payload.date=w.date;
      w.reading=true;
      render();
      const result=await api('report',payload);
      if (ceoWorkLive(w) && financial===access && !document.hidden && !state.modal) w.data=ceoWorkTotals(w,result);
    } catch (_) {
      if (ceoWorkLive(w)) w.error=true;
    } finally {
      if (ceoWorkState===w) {
        w.busy=w.reading=false;
        render();
        if (w.data?.income) ceoReveal(ceoCard);
      }
    }
  }

  async function ceoWorkSlots(w,staff) {
    if (!ceoWorkLive(w) || w.id!=='schedule' || w.date<todayMoscowISO() ||
        !w.data?.rows.some(r=>r.on && r.staff===staff)) return;
    const req=w.slots={staff,busy:true};
    const live=()=>ceoWorkLive(w) && w.slots===req;
    render();
    try {
      const srv=await api('services',{staff_id:staff});
      if (!live()) return;
      const matches=srv.services.filter(s=>/^мужская\s+стрижка$/i.test(String(s.title).trim()));
      const service=Number(matches[0]?.id);
      if (matches.length!==1 || !Number.isSafeInteger(service) || service<1) {
        req.error='Уточните услугу в форме записи.';
        return;
      }
      const data=await api('slots',{staff_id:staff,date:w.date,service_ids:[service]});
      if (!live()) return;
      if (!Array.isArray(data.slots) || (data.date && data.date!==w.date) ||
          (data.staff_id && Number(data.staff_id)!==staff) ||
          data.slots.some(t=>typeof t!=='string' || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(t))) throw Error();
      req.times=[...new Set(data.slots)].sort();
    } catch (_) {
      if (live()) req.error='Не удалось проверить время. Выберите мастера ещё раз.';
    } finally {
      if (w.slots===req) { req.busy=false; if (live()) render(); }
    }
  }

  async function ceoWorkLoad(id,text='') {
    if (!ceoWorkAllowed(id)) return;
    const w = ceoWorkState = {id,viewer:state.me,...ceoWorkParams(id,text)};
    if (!['schedule','shifts','notifications'].includes(id)) { render(); return; }
    w.busy = true;
    render();
    try {
      const result = await ceoWorkRead(w);
      if (ceoWorkLive(w)) w.data = result;
    } catch (_) {
      if (ceoWorkLive(w)) w.error = true;
    } finally {
      if (ceoWorkLive(w)) { w.busy = false; render(); }
    }
  }
  function ceoWorkBody(id) {
    const w = ceoWorkState;
    if (!ceoWorkLive(w) || w.id !== id) return '';
    const note = s => '<div class="ceo-note">'+esc(s)+'</div>';
    const row = (title,value) => '<div class="ceo-row ceo-work-row"><span>'+esc(title)+'</span><strong>'+esc(value)+'</strong></div>';
    const chip = (op,key,label,selected) => '<button type="button" data-ceo-work="'+op+'" value="'+esc(key)+'" aria-pressed="'+selected+'">'+esc(label)+'</button>';
    const refresh = label => '<button type="button" class="ceo-alt" data-ceo-work="refresh">'+esc(label)+'</button>';
    if (id === 'security') {
      const lock=w.viewer.device_lock;
      const status=lock?.enabled===true?'Включена':lock?.required?'Обязательна':lock?.enabled===false?'Отключена':'Нет данных';
      return row('Защита входа',status)+note('Блокировка после сворачивания')+
        row('Руководитель',STAFF_BACKGROUND_MINUTES+' мин')+row('Сотрудники',STAFF_BACKGROUND_MINUTES+' мин')+
        note('Проверить устройства и изменить доступ можно в защищённом разделе.');
    }
    let html = '';
    if (id==='salaries') {
      html+='<div class="ceo-chips" role="group" aria-label="Вид расчёта">'+
        chip('income','own','Мой доход',!!w.personal)+chip('income','team','Команда',!w.personal)+'</div>';
    }
    if (ceoWorkPeriods[id]) {
      html += '<div class="ceo-chips ceo-work-chips" role="group" aria-label="Период">'+ceoWorkPeriods[id].map(([p,label])=>chip('period',p,label,w.period===p)).join('')+'</div>';
    }
    if (id==='schedule' || id==='shifts') {
      html += '<div class="ceo-chips ceo-work-chips" role="group" aria-label="Быстрый выбор дня">'+['Сегодня','Завтра'].map((label,i)=>{
        const day = addDaysISO(todayMoscowISO(),i);
        return chip('date',day,label,w.date===day);
      }).join('')+'</div>';
    }
    if (id!=='notifications' && (id!=='salaries' || !w.period.endsWith('cycle'))) {
      const caption = ceoWorkPeriods[id] && w.period!=='day' ? 'Дата в периоде' : 'Дата';
      html += '<label class="ceo-work-date"><span>'+caption+' · МСК</span><input class="input" type="date" data-ceo-work-date required value="'+esc(w.date)+'"></label>';
    }
    if (ceoWorkPeriods[id]) {
      if (w.period.endsWith('cycle')) html+=note(w.period==='prev_pay_cycle'?'Последний закрытый цикл, четверг — среда.':'Текущий цикл, четверг — среда.');
      if (w.id==='salaries' && w.period==='week') html+=note('Календарная неделя, понедельник — воскресенье.');
      if (w.busy) return html+'<div class="ceo-note" role="status">'+((financial || w.reading)?'Загружаю итоги…':'Подтвердите доступ на устройстве.')+'</div>';
      if (w.data && financial && !document.hidden) {
        const d=w.data;
        const salary=d.income ? renderOwnerEarnings(d.income) : '';
        const main=d.rows ? note(d.range)+'<div>'+note(d.label)+
          '<div class="ceo-kpi">'+esc(fmtRub(d.total))+'</div></div>'+d.rows.map(r=>row(...r)).join('') : '';
        return html+'<div data-ceo-work-private>'+main+salary+
          '<button type="button" class="ceo-alt" data-ceo-work="hide">Скрыть суммы</button></div>';
      }
      return html+note(w.error?'Не удалось получить итоги. Повторите проверку.':
        financial?'Суммы не сохранятся в переписке.':'Подтвердите доступ, чтобы увидеть итоги. Суммы не сохранятся в переписке.')+
        '<button type="button" class="ceo-alt" data-ceo-work="finance">Показать в чате</button>';
    }
    if (w.busy) return html+'<div role="status" class="ceo-note">'+(id==='notifications'?'Проверяю уведомления…':'Сверяю с YCLIENTS…')+'</div>';
    const d=w.data;
    if (!d || w.error) return html+note('Не удалось получить свежие данные.')+refresh('Повторить');
    if (id==='schedule') {
      html += '<div class="ceo-grid"><div>'+note('Мастеров в смене')+'<div class="ceo-kpi">'+d.working+'</div></div><div>'+note('Записей')+'<div class="ceo-kpi">'+d.count+'</div></div></div>';
      html += d.rows.filter(r=>r.on || r.count).map(r=>row(r.name,r.count+' '+recWord(r.count))).join('');
      const today=todayMoscowISO(), s=w.slots;
      if (w.date>=today && d.working) {
        html+=note('Свободное время на мужскую стрижку · выберите мастера')+
          '<div class="ceo-chips" role="group" aria-label="Мастер для стрижки">'+
          d.rows.filter(r=>r.on).map(r=>chip('slots',r.staff,r.name,s?.staff===r.staff)).join('')+'</div>';
        if (s) {
          const now=currentMoscowMinutes();
          const times=s.times?.filter(t=>w.date>today || parseHHMMToMin(t)>now);
          html+='<div role="status">'+esc(s.busy?'Проверяю время в YCLIENTS…':s.error ||
            (times?.length?times.join(', ')+' · МСК':'Свободного времени нет.'))+'</div>';
        }
      }
    } else if (id==='shifts') {
      html += row('Мастера',d.masters.join(', ') || 'Нет смен')+
        row('Администраторы',d.admins===null?'Нет данных':d.admins.join(', ') || 'Нет смен')+
        note('В полном графике — 7 дней с выбранной даты.');
    } else {
      html += row('Этот телефон',d.status)+(d.devices===null?'':row('Устройств',d.devices))+
        note('Здесь можно проверить подключение без отправки уведомления.');
    }
    return html+refresh('Обновить');
  }
  function ceoWorkClick(btn) {
    const w=ceoWorkState;
    if (!ceoWorkLive(w) || !btn?.isConnected || btn.closest('.page-outgoing-pane')) return;
    const op = btn.hasAttribute('data-ceo-work-date') ? 'date' : btn.dataset.ceoWork;
    if (op==='slots') return ceoWorkSlots(w,Number(btn.value));
    if (op==='finance') return ceoWorkFinance(w);
    if (op==='hide') return ceoWorkConceal();
    const updatePeriod=changes=>{
      const next=ceoWorkState={...ceoWorkFilters(w),...changes};
      if ((w.data || w.reading) && financial && !document.hidden && !state.modal) return ceoWorkFinance(next);
      render();
    };
    if (op==='period' && ceoWorkPeriods[w.id]?.some(([p])=>p===btn.value)) {
      return updatePeriod({period:btn.value,date:w.id==='salaries'?salaryDate(btn.value,w.period==='month'?todayMoscowISO():w.date):w.date});
    } else if (op==='income' && w.id==='salaries') {
      const personal=btn.value==='own';
      const monthly=personal && !w.personal && w.period.endsWith('cycle');
      ceoWorkState={...ceoWorkFilters(w),personal,...monthly?{period:'month',date:salaryDate('month',todayMoscowISO())}:{}};

      render();
    } else if (op==='date') {
      if (!ceoWorkDateOK(btn.value)) { btn.value=w.date; return; }
      if (ceoWorkPeriods[w.id]) return updatePeriod({date:w.id==='salaries'?salaryDate(w.period,btn.value):btn.value});
      else if (w.id==='shifts'||w.id==='schedule') return ceoWorkLoad(w.id,btn.value);
    } else if (op==='refresh' && !w.busy) return ceoWorkLoad(w.id,w.date);
  }
  // Only pass display filters to the regular full-screen routes; those own the access checks.
  function ceoWorkPrepare(id) {
    const w=ceoWorkState;
    if (!ceoWorkLive(w) || w.id!==id) return;
    if (id==='schedule') {
      Object.assign(state.masterSchedule,{date:w.date,staffFilter:'all',columns:[],adminsDay:[],data:null});
    } else if (id==='shifts') {
      Object.assign(state.ownerShifts,{dateFrom:w.date,data:null});
    } else if (id==='overview'||id==='salaries') {
      const target=id==='overview'?state.ownerOverview:state.ownerSalaries;
      Object.assign(target,{period:w.period,date:w.date,data:null});
    }
  }

  // Short-lived UI state only. Never serialize a card as chat history or as an AI prompt.
  let ceoCard=null;
  const ceoProtected=id=>['communications','performance'].includes(id);
  const ceoAllowed=id=>mayUseWorkChat() && state.chat.aiMode==='staff' &&
    (!id || ceoTools().some(t=>t.id===id));
  function ceoCurrent(c){
    return !!c && c===ceoCard && state.activeTab==='chat' && state.authStatus==='authed' &&
      !lockedAway && c.viewer===state.me && c.mode===state.chat.aiMode && ceoAllowed(c.id) &&
      (!ceoProtected(c.id)||!!financial);
  }
  function ceoActive(id){
    return !!id && ceoCard?.id===id && ceoCurrent(ceoCard) && inMaya();
  }
  function ceoClose(){
    if(!ceoCard)return;
    ceoCard=null;
    ceoWorkReset();
  }
  // Match the whole request. Named employees, comparisons and actions stay in the regular router.
  const ceoEarnMonths = RU_MONTHS_FULL.map((name,i)=>[
    name.toLowerCase(), RU_MONTHS_GEN[i], RU_MONTHS_GEN[i].slice(0,-1)+'е', RU_MONTHS_SHORT[i]
  ]);
  const ceoEarnMonthPattern = new RegExp('(?:^| )(?:за |в )?('+ceoEarnMonths.flat().join('|')+
    ')(?: (20\\d\\d)(?: г(?:ода?)?)?)?(?= |$)');
  function ceoPersonalQuery(text) {
    if (typeof text!=='string' || text.length>240) return null;
    let q=text.toLowerCase().replace(/ё/g,'е').replace(/[,?!….]+$/,'').replace(/[,]+/g,' ')
      .trim().replace(/[.!?…]+$/,'').replace(/\s+/g,' ')
      .replace(/^(?:майя|maya) /,'').replace(/^а /,'')
      .replace(/(?:^| )пожалуйста(?= |$)/g,'').trim()
      .replace(/^(?:(?:покажи|открой|выведи|подскажи|скажи|посчитай|рассчитай|дай)(?: мне)?|(?:я )?(?:посмотрел[а]?|хочу (?:узнать|посмотреть|увидеть))) /,'')
      .replace(/з\s*\/\s*п(?= |$)/g,'зп');
    if (!q) return null;

    // Extract at most one calendar period. A second period cannot match the remaining sentence.
    const today=todayMoscowISO(), ym=today.slice(0,7);
    let period='month', date=ym+'-01';
    const day=q.match(/(?:^| )(?:за )?(сегодня|вчера|позавчера|(?:сегодняшний |вчерашний |этот )?день)(?= |$)/);
    const week=q.match(/(?:^| )((?:за )?(?:эту |текущую |прошлую |предыдущую )?неделю|на (?:этой|текущей|прошлой|предыдущей) неделе|с начала недели)(?= |$)/);
    const month=q.match(/(?:^| )((?:за )?(?:этот |текущий |прошлый |предыдущий )?месяц|в (?:этом|текущем|прошлом|предыдущем) месяце|с начала месяца)(?= |$)/);
    const named=q.match(ceoEarnMonthPattern);
    const match=day||week||month||named;
    if (match) {
      q=(q.slice(0,match.index)+' '+q.slice(match.index+match[0].length)).trim().replace(/\s+/g,' ');
      const previous=/прошл|предыдущ/.test(match[1]);
      if (day) {
        period='day';
        date=addDaysISO(today,day[1]==='позавчера'?-2:day[1].startsWith('вчера')?-1:0);
      } else if (week) {
        period='week';
        date=addDaysISO(today,1-(parseISODate(today).getDay()||7)-(previous?7:0));
      } else if (month) {
        if (previous) date=shiftMonthYM(ym,-1)+'-01';
      } else {
        const number=ceoEarnMonths.findIndex(forms=>forms.includes(named[1]))+1;
        date=(named[2]||today.slice(0,4))+'-'+String(number).padStart(2,'0')+'-01';
        if (date>today) return null;
      }
    }

    q=q.replace(/ (?:после (?:вычета )?|за вычетом )(?:всех )?(?:расходов|затрат|выплат|зарплат)$/,'')
      .replace(/ (?:и|а) (?:сколько )?(?:(?:у меня|мне) осталось|осталось мне|я заработал )?(?: ?как (?:владелец|владельцу|руководитель|собственник))?$/,'')
      .replace(/ как (?:мастер|владелец|владельцу|собственник|руководитель)$/,'')
      .replace(/ (?:всего|на руки|чистыми|в итоге)$/,'');
    const earned=/^(?:сколько (?:денег |всего |чистыми )?(?:я (?:лично |всего |чистыми )?)?|я сколько )(?:заработал[а]?|получил[а]?)$/.test(q);
    const left=/^(?:сколько|что) (?:денег )?(?:(?:у меня|мне) (?:осталось|остается|начислено|вышло)|(?:осталось|остается|начислено|вышло) (?:у меня|мне))$/.test(q);
    const income=/^(?:(?:како[йе]|какая|какую|сколько) )?(?:мой|моя|мои|мою|мое|у меня) (?:(?:личн|общ|чист|суммарн)(?:ый|ий|ая|ую|ие) )?(?:зп|зарплат[ау]|заработн(?:ая плата|ую плату)|доходы?|заработок|прибыль|начисления)$/.test(q);
    const detail=/^(?:личный (?:доход|заработок)|личная зарплата|общую(?: сумму)? где я стригу)$/.test(q);
    return earned||left||income||detail ? {period,date} : null;
  }
  function ceoShowField(){
    const el=document.activeElement;
    if(!el?.closest?.('#ceo-widget'))return;
    requestAnimationFrame(()=>{
      if(document.activeElement!==el||!el.isConnected)return;
      const box=el.closest('.chat-messages'),r=el.getBoundingClientRect();
      const top=document.getElementById('club-chat-header').getBoundingClientRect().bottom+8;
      const bottom=document.getElementById('club-chat-form').getBoundingClientRect().top-8;
      const delta=r.bottom>bottom?r.bottom-bottom:r.top<top?r.top-top:0;
      if(delta){
        box.__programmaticScrollUntil=Date.now()+200;
        box.scrollTop+=delta;
        chatLastUserScrollY=box.scrollTop;
      }
    });
  }
  function ceoReveal(c){
    requestAnimationFrame(()=>{
      if(!ceoCurrent(c)||state.modal)return;
      const box=document.getElementById('club-chat-messages'),card=document.getElementById('ceo-widget');
      if(!box||!card)return;
      if(document.activeElement?.matches('#ceo-widget :is(input,select)'))return ceoShowField();
      const top=Math.max(box.getBoundingClientRect().top,document.getElementById('club-chat-header')?.getBoundingClientRect().bottom||0);
      box.__programmaticScrollUntil=Date.now()+220;
      const target=card.querySelector('[data-owner-income], .owner-income-info')||card;
      box.scrollTop+=target.getBoundingClientRect().top-top-18;
      chatLastUserScrollY=box.scrollTop;
      mayaJumpState(box);
    });
  }
  async function ceoOpen(id,text='',page='',submitted=text){
    if(!inMaya()||state.modal||mayaSheet||mayaRecording||!ceoAllowed(id==='tools'?'':id))return;
    const who=state.me,mode=state.chat.aiMode;
    if(ceoProtected(id)&&!financial){
      if(!await requestUnlock('finance',who.device_lock)||!financial||who!==state.me||mode!==state.chat.aiMode||
        !inMaya()||state.modal||!ceoAllowed(id))return;
    }
    const field=document.getElementById('club-chat-input');
    if(submitted&&(state.chat.draft||'').trim()===submitted){
      takeVoiceClip(submitted);
      state.chat.draft='';
      state.chat.sendError='';
      if(field){field.value='';field.dispatchEvent(new Event('input',{bubbles:true}));}
    }
    field?.blur();
    if(id==='tools'){setChatHeaderHidden(false);setMayaNavPanel(true);return;}
    if(id==='expenses')return switchTab(id);
    if(!text&&ceoActive(id)){ceoReveal(ceoCard);return;}
    ceoClose();
    const c=ceoCard={id,viewer:who,mode};
    let task;
    if(id==='performance'||id==='communications'){
      c.period=/28/.test(text)?'period':'yesterday';
      c.page=page==='guests'?'guests':/стратег/i.test(text)?'strategy':/итог/i.test(text)?'results':/приглас|приглаш|push|пуш/i.test(text)?'guests':'plan';
      task=ceoFetch(c);
    }else if(id==='directory'){
      c.filters={staff_id:0,search:'',status:/потерян/i.test(text)?'lost':/риска/i.test(text)?'risk':'all',relation:'any'};
      render();
    }else task=ceoWorkLoad(id,text);
    ceoReveal(c);
    const started=Date.now();
    await task;
    if(task&&ceoCurrent(c)&&Date.now()-started<1400)ceoReveal(c);
  }
  async function ceoReport(valid){
    for(let i=0;i<24&&valid();i++){
      const {performance}=await growthCall('ad_performance');
      if(!valid())return null;
      if(performance?.state!=='loading')return performance;
      await new Promise(resolve=>setTimeout(resolve,1700));
    }
    return null;
  }
  async function ceoFetch(c){
    const valid=()=>ceoCurrent(c)&&!state.modal;
    if(!valid()||c.busy||!['performance','communications'].includes(c.id))return;
    c.busy=true;
    render();
    try{
      const result=c.id==='performance'?await ceoReport(valid):await growthCall('plan');
      if(valid()){
        c.data=result;
        if(c.id==='performance'&&result?.report)perfRead();
      }
    }catch(_){c.data=null;}
    finally{c.busy=false;if(valid())render();}
  }
  function ceoRow(name,value){
    return '<div class="ceo-row"><span>'+esc(name)+'</span><strong>'+esc(String(value??'—'))+'</strong></div>';
  }
  function ceoOptions(items,selected){
    return items.map(([id,label])=>'<button type="button" data-act="ceo-choice" data-value="'+id+'" aria-pressed="'+(id===selected)+'">'+esc(label)+'</button>').join('');
  }
  function ceoDirectory(c){
    const f=c.filters;
    const select=(key,name,list)=>'<label>'+name+'<select class="input" id="ceo-'+key+'" data-ceo-filter="'+key+'">'+
      list.map(([k,v])=>'<option value="'+esc(String(k))+'"'+(f[key]===k?' selected':'')+'>'+esc(v)+'</option>').join('')+'</select></label>';
    return '<div class="ceo-filter"><label>Поиск в YCLIENTS<input type="search" id="ceo-search" data-ceo-filter="search" class="input" maxlength="100" autocomplete="off" placeholder="Имя или 4 цифры телефона" value="'+esc(f.search)+'"></label>'+
      select('staff_id','Мастер',[[0,'Весь салон'],...STAFF_CATALOG.map(m=>[m.id,m.name])])+
      select('status','Группа',Object.entries(guestStatuses).filter(([k])=>k!=='other'||f.staff_id))+
      (f.staff_id?select('relation','Связь с мастером',[['any','Были у мастера хотя бы раз'],['primary','Основной мастер'],['last','Последний визит у мастера']]):'')+'</div>'+
      '<div class="ceo-note" id="ceo-search-note" role="status">Можно спросить здесь, например «Покажи, кто из потерянных гостей чаще ходил к Илье». Поиск не сохранится в истории.</div>';
  }
  function ceoInvites(c){
    const choices=c.data.choices;
    const options=choices.map((g,i)=>g?.token&&g.slot&&g.master&&g.name?
      '<option value="'+i+'"'+(c.invite===i?' selected':'')+'>'+esc(g.name+' · '+g.master+' · '+fmtDateShort(g.slot).day+' '+g.slot.slice(11))+'</option>':'').join('');
    if(!options)return '<div class="ceo-note">Подходящих приглашений сейчас нет.</div>';
    const invite=choices[c.invite];
    return '<div class="ceo-filter"><label>Кого пригласить<select class="input" id="ceo-invite"><option value="">Выберите гостя</option>'+options+'</select></label></div>'+
      (invite?'<div>'+esc(invite.text)+'</div><button type="button" class="ceo-alt" data-act="ceo-review">Проверить приглашение</button>':'')+
      '<div class="ceo-note">'+(c.data.push?'Доступны приложение и Web Push.':'Доступно приглашение в приложении.')+' Для каждого гостя нужно подтверждение.</div>';
  }
  function ceoReportBody(c){
    const perf=c.id==='performance',d=c.data;
    const chips=perf?[['yesterday','Вчера'],['period','28 дней']]:[...growthControls,['strategy','Стратегия']];
    const html='<div class="ceo-chips">'+ceoOptions(chips,perf?c.period:c.page)+'</div>';
    if(c.busy)return html+'<div class="ceo-note" role="status">Сверяю данные…</div>';
    const retry='<button type="button" class="ceo-alt" data-act="ceo-refresh">Обновить</button>';
    if(!perf&&Array.isArray(d?.choices)){
      const requests=d.inbox?.requests;
      const note={plan:'План действий на сегодня и задачи на неделю.',guests:'Перед каждым приглашением проверим разрешения и запросим подтверждение.',
        ads:'Результаты VK и Директа доступны в разделе «Реклама и окупаемость».',results:'Сверьте приглашения с визитами и оплатами.',strategy:'Оцените результаты и выберите следующий шаг.'};
      return html+(c.page==='guests'?ceoInvites(c):'')+ceoRow('Варианты приглашений',d.choices.length)+
        ceoRow('Заявки в ожидании',Array.isArray(requests)?requests.filter(q=>q.status==='pending').length:null)+
        '<div class="ceo-note">'+note[c.page]+'</div>';
    }
    const p=d?.report?.[c.period],groups=p?.channels;
    if(!perf||!p?.summary||!Array.isArray(groups)||!p.start||!p.end)return html+'<div class="ceo-note" role="status">Данные пока недоступны.</div>'+retry;
    return html+perfWidget(c,p);
  }
  function renderCeoWidget(){
    const c=ceoCard;
    if(!ceoCurrent(c))return '';
    const id=c.id, t=ceoTools().find(item=>item.id===id);
    const expand={schedule:'Открыть график',overview:'Посмотреть отчёт',shifts:'Открыть смены',security:'Проверить доступы',salaries:'Открыть расчёт',
      notifications:'Настроить уведомления',directory:'Найти гостей',performance:'Подробный отчёт',communications:'Открыть раздел'};
    const body=id==='directory'?ceoDirectory(c):ceoProtected(id)?ceoReportBody(c):ceoWorkBody(id);
    const invites=id==='notifications'?'<button type="button" class="ceo-alt" data-act="ceo-guests">Приглашения для гостей</button>':'';
    return '<section id="ceo-widget" class="ceo-widget" data-tool="'+id+'" aria-labelledby="ceo-title"><div class="ceo-head">'+
      '<span aria-hidden="true">'+navIconSVG(t.icon)+'</span><strong id="ceo-title">'+esc(t.label)+'</strong>'+
      '<button type="button" data-act="ceo-close" aria-label="Закрыть виджет">×</button></div><div class="ceo-body">'+body+
      '<button type="button" data-act="ceo-expand" class="ceo-main">'+expand[id]+'</button>'+invites+'</div></section>';
  }
  function ceoExpand(id){
    if(!ceoActive(id)||state.modal)return;
    const c=ceoCard;
    if(id==='directory'){
      const s=c.filters.search.trim();
      if(/\d/.test(s)&&![4,10,11].includes(s.replace(/\D/g,'').length)){
        document.getElementById('ceo-search-note').textContent='Введите телефон или 4 последние цифры.';
        document.getElementById('ceo-search').setAttribute('aria-invalid','true');
        return;
      }
      return ceoGuestForm(c,s);
    }
    if(id==='communications'){
      ceoClose();
      return growthAction('open',{dataset:{value:c.page}});
    }
    if(id==='performance'){
      ceoClose();
      state.modal={type:'ad-results',period:c.period,data:c.data};
      if(!c.data?.report)return perfAction('perf-reload',null);
      return render();
    }
    ceoWorkPrepare(id);
    return switchTab(id);
  }
  function ceoInput(e){
    const el=e.target;
    if(e.type==='change'&&el.matches?.('.maya-directory select[data-ten="group"]'))return ceoTenAction(el);
    if(!el.closest?.('#ceo-widget')||!ceoActive(ceoCard?.id)||state.modal)return;
    if(el.hasAttribute('data-ceo-work-date')&&e.type==='change')return ceoWorkClick(el);
    if(el.id==='ceo-invite'&&e.type==='change'&&ceoActive('communications')){
      ceoCard.invite=el.value===''?null:Number(el.value);
      return render();
    }
    const f=ceoCard.filters,key=el.dataset.ceoFilter;
    if(!f)return;
    if(key==='search'){
      f.search=el.value;
      if(el.hasAttribute('aria-invalid')){
        el.removeAttribute('aria-invalid');
        document.getElementById('ceo-search-note').textContent='Имена и телефоны из поиска не попадают в историю MAYA.';
      }
    }
    if(e.type!=='change')return;
    if(key==='staff_id'){
      f.staff_id=Number(el.value);
      if(!f.staff_id&&f.status==='other')f.status='all';
      if(!f.staff_id)f.relation='any';
      render();
    }else if(key==='relation'&&f.staff_id&&['any','primary','last'].includes(el.value)){
      f.relation=el.value;
      if(f.relation==='last'&&f.status==='other'){f.status='all';render();}
    }else if(key==='status'&&Object.prototype.hasOwnProperty.call(guestStatuses,el.value)){
      f.status=el.value;
      if(f.status==='other'&&f.relation==='last'){f.relation='any';render();}
    }
  }
  document.addEventListener('input',ceoInput);
  document.addEventListener('change',ceoInput);
  document.addEventListener('keydown',e=>{
    if(e.key==='Enter'&&!e.isComposing&&e.target.id==='ceo-search'){e.preventDefault();ceoExpand('directory');}
  });
  function ceoClick(btn,act){
    if(!btn.isConnected||!inMaya()||state.modal||!ceoAllowed()||btn.closest('.page-outgoing-pane'))return;
    if(act.startsWith('ceo-ops-'))return opsClick(btn,act);
    if(act==='ceo-python-switch'){
      if(!ceoPythonShell()||state.chat.sending||!btn.closest('#maya-nav-panel.maya-has-workspace'))return;
      ceoPythonChoice=!ceoPythonEnabled();
      safeStorageSet(ceoPythonKey,String(ceoPythonChoice));
      btn.setAttribute('aria-checked',String(ceoPythonChoice));
      btn.querySelector('span').textContent=ceoPythonChoice?'ВКЛ':'ВЫКЛ';
      return;
    }
    if((act==='ceo-directory-page'||act==='ceo-copy-phones') &&
      state.chat.aiMessages[Number(btn.dataset.index)]?.localRequest?.context_filters?.sandbox_token && !ceoPythonEnabled()){
      return showToast('Для этой выборки включи Python Sandbox в меню MAYA CEO.',true);
    }
    if(act==='ceo-plan'&&btn.closest('#club-chat-messages'))return ceoOpen('communications');
    if(act==='ceo-ten')return ceoTenAction(btn);
    if(act==='ceo-directory-page')return ceoGuestPage(btn);
    if(act==='ceo-copy-phones'){
      const m=state.chat.aiMessages[Number(btn.dataset.index)];
      const d=m?.directory;
      if(!d||!Array.isArray(d.items)||!d.items.length)return;
      const totalCount=Number(d.total)||d.items.length;
      const hasStaff=Boolean(d.staff_id);
      const pinned=Boolean(m.localRequest?.context_filters?.sandbox_token);
      const canExportAll=Boolean(m.localRequest&&(!d.return_group||pinned));
      const syncItems=!pinned&&(!canExportAll||d.items.length>=totalCount)?d.items:null;
      const viewer=state.me;
      copyGuestListWithGesture(btn,totalCount,hasStaff,syncItems,async()=>{
        const req={...m.localRequest,page:1,export_all:true};
        delete req.return_group;
        const res=await ceoReadGuests(req);
        if(!inMaya()||!ceoAllowed()||lockedAway||viewer!==state.me||!state.chat.aiMessages.includes(m)||
          (pinned&&!ceoPythonEnabled()))throw new Error('Выборка недоступна.');
        if(res.selectionMismatch||(pinned&&!ceoPageMatches(res.directory,req,totalCount))){
          ceoInvalidateSelection(m);
          render();
          throw new Error(ceoRecount);
        }
        return (res?.directory&&Array.isArray(res.directory.items))?res.directory.items:(Array.isArray(res?.items)?res.items:[]);
      });
      return;
    }
    if(act==='ceo-daily'&&state.chat.aiMode==='staff'&&btn.closest('#club-chat-messages'))return ceoOpen('performance');
    if(act==='ceo-tool'&&btn.closest('#maya-nav-panel.maya-has-workspace, .duo-ceo-dock')){
      setMayaNavPanel(false,true);
      if(workspaceItems('owner').some(item=>item.id===btn.dataset.tool))return ceoOpen(btn.dataset.tool);
      return;
    }
    if(!ceoActive(ceoCard?.id)||!btn.closest('#ceo-widget'))return;
    const c=ceoCard;
    if(btn.hasAttribute('data-ceo-work'))return ceoWorkClick(btn);
    if(act==='ceo-close'){ceoClose();render();return;}
    if(act==='ceo-expand')return ceoExpand(c.id);
    if(act==='ceo-guests'&&c.id==='notifications')return ceoOpen('communications','','guests');
    if(act==='ceo-review'&&c.id==='communications'&&c.page==='guests'&&!c.busy){
      const item=c.data?.choices?.[c.invite];
      if(!item?.token||!financial)return;
      ceoClose();
      state.modal={type:'growth',page:'guests',ad:{channel:c.data.ideas?.[0]?.channel},busy:'',pending:null,data:c.data};
      return growthAction('review',{dataset:{value:String(c.invite)}});
    }
    if(act==='ceo-refresh')return ceoFetch(c);
    const key=btn.dataset.value;
    if(act!=='ceo-choice')return;
    if(c.id==='performance'&&['yesterday','period'].includes(key))c.period=key;
    else if(c.id==='communications'&&(key==='strategy'||growthControls.some(([k])=>k===key)))c.page=key;
    else return;
    render();
  }


  function renderMayaBubble(m,i,personal,work){
    const isBot = m.role === 'bot' || m.role === 'assistant';
    const side = isBot ? 'admin' : 'guest';
    const author = isBot ? 'MAYA' : 'Вы';
    const winOffer = isBot && personal && m.window_fill_offer ? m.window_fill_offer : null;
    const winOfferBtn = winOffer
      ? (m.windowFillSent
          ? '<div class="shift-fill-sent">✓ Окно ' + esc(winOffer.window) + ' передано администратору</div>'
          : '<button type="button" class="shift-fill-btn" data-act="request-window-fill" data-msgidx="' + i + '" data-day="' + esc(winOffer.date || m.date || '') + '" data-window="' + esc(winOffer.window || '') + '" data-cand="' + Number(winOffer.candidates || 0) + '" data-pot="' + Number(winOffer.potential_earn_rub || 0) + '">⚡ Передать окно ' + esc(winOffer.window) + ' админу' + (Number(winOffer.candidates || 0) > 0 ? ' (' + Number(winOffer.candidates) + ' своих гост.)' : '') + '</button>')
      : '';
    const actBtn = isBot && personal
      ? (m.choices || []).map(c => '<button type="button" class="shift-choice" data-act="shift-choice" data-day="' +
          esc(m.date) + '" data-record="' + Number(c.record_id) + '">' + esc(c.label) + '</button>').join('') + winOfferBtn
      : isBot ? dialogueLinks(m,i)+renderChatActionBtn(m) : '';
    let bubbleBodyHTML = '';
    try {
      bubbleBodyHTML = isBot && m.directory
        ? ceoGuestCard(m, i)
        : isBot
          ? ((work && state.chat.aiMode === 'staff' && !personal && mayaReport(m.text)) || esc(m.text))
          : formatOutgoingUserBubble(m.text);
    } catch (_renderErr) {
      bubbleBodyHTML = esc(m.text || '');
    }
    return '<div class="chat-bubble-wrap ' + side + '">' +
      '<div class="chat-sender">' + esc(author) + '</div>' +
      '<div class="chat-bubble">' + (isBot?'':clipMarkup(m,i)) + bubbleBodyHTML + (actBtn ? '<div>' + actBtn + '</div>' : '') + '</div>' + mayaControls(m,i) +
      '</div>';
  }

  function renderGuestChatTab() {
    const work = mayUseWorkChat();
    const personal = mayUseShiftChat() && state.chat.aiMode === 'personal';
    const isStaffOrOwner = mayUseShiftChat() || work;
    let msgsHTML = '';

    if (state.chat.needsConsent) {
      msgsHTML =
        '<div class="atile strong card-accent-border" style="margin-top:8px;">' +
        '<p class="eyebrow" style="margin-bottom:6px;">152-ФЗ · Персональный ассистент</p>' +
        '<div style="font-weight:600;font-size:15px;margin-bottom:6px;">AI-ассистент MAYA</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">' +
        'Для общения с Майей проверьте согласие на обработку данных для кабинета.</p>' +
        (state.chat.aiError ? '<p role="alert">' + esc(state.chat.aiError) + '</p>' : '') +
        '<button type="button" class="hero-cta-pill" data-act="accept-chat-consent" ' + (state.chat.consentBusy ? 'disabled' : '') + '>' +
        '<span>' + (state.chat.consentBusy ? 'Подключаем…' : 'Проверить согласия') + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>' +
        '</div>';
    } else if(personal && !state.chat.aiMessages.length && !state.chat.aiLoading && !state.chat.aiError && state.chat.aiLoadedMode==='personal'){
      msgsHTML='<div class="state-box"><p class="state-title">Моя смена</p><p class="state-desc">Спросите о ближайших визитах или свободном времени.</p></div>';
    } else if ((state.chat.aiLoading || (personal && !state.chat.aiError)) && !state.chat.aiMessages.length) {
      msgsHTML = '<div class="state-box"><p class="state-title">Подключаем MAYA…</p></div>';
    } else if (state.chat.aiError && !state.chat.aiMessages.length) {
      msgsHTML =
        '<div class="state-box error">' +
        '<p class="state-title">Нет связи с MAYA</p>' +
        '<p class="state-desc">' + esc(state.chat.aiError) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-chat">Повторить</button>' +
        '</div>';
    } else if (!state.chat.aiMessages.length) {
      const isWorkAi = work && state.chat.aiMode === 'staff';
      msgsHTML =
        '<div class="atile" style="margin-top:6px;">' +
        '<p class="eyebrow" style="margin-bottom:6px;">AI-ассистент · MAYA</p>' +
        '<div style="font-weight:600;font-size:15px;margin-bottom:6px;">' +
        (isWorkAi ? 'Рабочий помощник салона' : 'Запись и консультация 24/7') +
        '</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">' +
        (isWorkAi
          ? 'Спроси о гостях, расписании или рекламе. Я покажу нужные данные и формы прямо здесь. Чтобы сохранить цель, напиши «Запомни…». Чтобы посмотреть заметки, спроси «Что ты помнишь?».'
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
      for (const [i,m] of state.chat.aiMessages.entries()) {
        msgsHTML+=renderMayaBubble(m,i,personal,work);
      }
      if (state.chat.sending || (personal && state.chat.shiftRequest)) {
        msgsHTML += (state.chat.aiMode==='client' && adminFastHistory.get(state.chat.aiMessages)?.wait?.()) ||
          '<div class="chat-bubble-wrap admin is-typing-wrap">' +
          '<div class="chat-sender">MAYA</div>' +
          '<div class="maya-gemini-dots" role="status" aria-label="MAYA думает"><i></i><i></i><i></i></div>' +
          '</div>';
      }
    }

    const ceo = work && state.chat.aiMode === 'staff';
    const chatTitle = ceo ? 'MAYA CEO' : personal ? 'Моя смена' : 'MAYA Админ';
    const mayChooseMaya = work || mayUseShiftChat();
    const chooseMode = (mode, name, caption) =>
      '<button type="button" data-act="chat-ai-mode" data-mode="' + mode + '" aria-pressed="' +
        ((mode === 'staff' && ceo) || state.chat.aiMode === mode) + '">' +
        '<span><strong>' + name + '</strong><small>' + caption + '</small></span>' +
        '<span class="maya-mode-indicator" aria-hidden="true">✓</span></button>';
    const mayaNavPanel = ceo
      ? '<div id="maya-nav-panel" class="maya-mode-panel maya-nav-panel maya-has-workspace" role="group" aria-label="Кабинет руководителя" hidden>' +
        renderCeoWorkspace() + renderCeoPythonSwitch() + '</div>'
      : state.me
      ? '<div id="maya-nav-panel" class="maya-mode-panel maya-nav-panel" role="group" aria-label="Меню чата" hidden>' +
        '<p>Меню чата</p><button type="button" data-act="ask-logout"><span><strong>Профиль</strong><small>Настройки аккаунта и выход</small></span></button></div>'
      : '';
    const mayaModePanel = mayChooseMaya
      ? '<div id="maya-mode-panel" class="maya-mode-panel" role="group" aria-label="Выбор чата MAYA" hidden>' +
        '<p>Выбери чат</p>' +
        chooseMode('client','MAYA Админ','Запись, услуги и вопросы гостей') +
        (work ? chooseMode('staff','MAYA CEO','Кабинет, гости, реклама и приглашения') : '') +
        (mayUseShiftChat() ? chooseMode('personal','Моя смена','Визиты и подсказки для мастера') : '') +
        '</div>'
      : '';

    const shiftToolPairs = [
      ['Цель ₽','Моя цель на неделю'],
      ['Потенциал ₽','Потенциал смены сегодня'],
      ['Допродажи ₽','Кому предложить допродажи сегодня?'],
      ['Перезапись ₽','Кого перезаписать сегодня?'],
      ['Закрыть окно','Кем закрыть окно?'],
      ['Мой чек 🏆','Мой средний чек'],
      ['Сегодня','Записи сегодня'],
      ['Завтра','Записи завтра'],
      ['Окна','Свободные окна'],
      ['Ближайший','Ближайший гость сегодня'],
      ['Пожелания','Пожелания и заметки'],
      ['История','История визитов'],
    ];
    const shiftTools = personal && !state.chat.needsConsent && !state.chat.aiError
      ? '<div class="shift-tools" role="group" aria-label="Вопросы о смене">' +
        shiftToolPairs
          .map(([label, text]) => '<button type="button" data-act="shift-quick" data-text="' + esc(text) + '"' +
            (state.chat.shiftRequest ? ' disabled' : '') + '>' + esc(label) + '</button>').join('') + '</div>' : '';
    const defaultPlaceholder = personal ? 'Вопрос о смене…' : isStaffOrOwner && state.chat.aiMode === 'staff'
      ? 'Вопрос по работе…'
      : 'Напишите MAYA…';
    const isLiveActive = Boolean(isOwnerLiveAllowed() && mayaLiveSession && !mayaLiveSession.closed);
    const placeholder = isLiveActive ? livePlaceholderForSession(mayaLiveSession, 'Введите запрос') : defaultPlaceholder;
    const hasDraftNow = String(state.chat.draft || '').trim().length > 0;
    const showSendCircle = Boolean(state.chat.sending || hasDraftNow || !isOwnerLiveAllowed());
    const duoChat = isDuoUnfolded();

    const headerHTML =
      '<header id="club-chat-header" class="chat-floating-header' + (!duoChat && state.chatHeaderHidden ? ' is-hidden' : '') + '">' +
      '<div class="maya-heading">' +
      (mayChooseMaya
        ? '<button id="maya-mode-trigger" type="button" class="maya-character-button" data-act="maya-mode-toggle" aria-controls="maya-mode-panel" aria-expanded="false" aria-label="Выбрать чат. Сейчас ' + chatTitle + '">'
        : '<button id="maya-play-trigger" type="button" class="maya-character-button" data-act="maya-play" aria-label="Поздороваться с Майей">') +
      mayaSpark() +
      '<span id="maya-live-status" data-chat-title="' + (work ? chatTitle : 'Maya') + '" class="maya-live-status" role="status" aria-atomic="true"><span class="maya-status-dot" aria-hidden="true"></span><span class="maya-status-label">' + (work ? chatTitle : 'Maya') + '</span></span></button>' +
      (state.me ? '<button id="maya-nav-trigger" class="maya-nav-trigger" type="button" data-act="maya-nav-toggle" aria-label="' + (ceo ? 'Кабинет руководителя' : 'Меню чата') + '" aria-expanded="false" aria-controls="maya-nav-panel">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 8h16M4 15h10"/></svg></button>' : '') +
      '<div class="maya-header-tools">' +
      (state.chat.aiMessages.length?'<button type="button" class="maya-more" data-act="maya-clear" aria-label="Очистить чат" title="Очистить чат" '+(mayaBusy()?'disabled':'')+'><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></button>':'')+
      '</div></div>' + mayaNavPanel + mayaModePanel + '</header>';

    const messagesAndComposerHTML =
      '<div id="club-chat-messages" class="chat-messages' + (isStaffOrOwner ? ' has-mode-pills' : '') + '">' +
      msgsHTML + (ceo ? perfDaily()+renderCeoWidget() : '') +
      (state.chat.sendError ? '<div class="banner banner-error">' + esc(state.chat.sendError) + '</div>' : '') +
      '</div>' +
      '<form id="club-chat-form" class="chat-composer">' +
      '<button type="button" data-act="maya-bottom" class="maya-bottom" aria-label="К последнему сообщению" hidden>'+navIconSVG('arrow')+'</button>' +
      '<div class="chat-composer-pill' + (isLiveActive ? ' is-live' : '') + '"' + (isLiveActive ? ' data-live-phase="' + esc(mayaLiveSession.phase || 'listen') + '"' : '') + '>' +
      (isLiveActive ? '<span class="chat-live-aura" aria-hidden="true"></span>' : '') +
      '<textarea id="club-chat-input" class="chat-input" rows="1" maxlength="' + (personal ? '500' : (ceo ? '60000' : '4000')) + '" ' +
      (personal && (state.chat.needsConsent || state.chat.aiLoading) ? 'disabled ' : '') + 'aria-label="Сообщение для MAYA" enterkeyhint="enter" placeholder="' + esc(placeholder) + '">' +
      esc(state.chat.draft) +
      '</textarea>' +
      '<button type="button" data-act="maya-quick-menu" aria-expanded="false" aria-controls="maya-quick-menu" class="maya-plus" aria-label="' + (ceo ? 'Быстрые вопросы' : 'Быстрые действия') + '" ' +
        (!ceo && (state.chat.needsConsent || mayaBusy()) ? 'disabled' : '') + '>' +
        '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.8"><path d="M5 12h14M12 5v14"/></svg>' +
        '<span>' + (ceo?'Быстрые вопросы':personal?'Вопросы о смене':'Быстрые действия') + '</span></button>' +
      (isLiveActive
        ? '<button type="button" class="maya-mic is-live-mic' + (mayaLiveSession.paused ? ' is-muted' : '') + '" data-act="maya-live-mute" aria-pressed="' + (mayaLiveSession.paused ? 'true' : 'false') + '" aria-label="' + (mayaLiveSession.paused ? 'Включить микрофон' : 'Пауза микрофона') + '">' +
          liveMicIconSVG(Boolean(mayaLiveSession.paused)) +
          '</button><div class="maya-rec" hidden></div>'
        : micMarkup()) +
      (isOwnerLiveAllowed()
        ? '<button type="button" class="chat-live-circle" data-act="maya-live-open" aria-label="MAYA Live — голосовой режим" title="MAYA Live"' +
          ((isLiveActive || showSendCircle) ? ' hidden' : '') +
          ((state.chat.needsConsent || (personal && state.chat.aiLoading)) ? ' disabled' : '') + '>' +
          geminiLiveIconSVG() +
          '</button>' +
          '<button type="button" class="chat-live-close" data-act="maya-live-close" aria-label="Закрыть голосовой режим" title="Закрыть голосовой режим"' +
          ((!isLiveActive || showSendCircle) ? ' hidden' : '') + '>' +
          liveCloseIconSVG() +
          '</button>'
        : '') +
      '<button type="submit" class="chat-send-circle" aria-label="Отправить"' +
      (!showSendCircle ? ' hidden' : '') +
      ' ' + ((state.chat.sending || state.chat.needsConsent || (personal && state.chat.aiLoading)) ? 'disabled' : '') + '>' +
      (state.chat.sending ? '…' : navIconSVG('arrow')) +
      '</button>' +
      '</div>' +
      '<div id="maya-quick-menu" class="maya-quick-menu" role="group" aria-label="' + (ceo ? 'Быстрые вопросы' : 'Быстрые действия') + '" hidden>' +
      (personal ? shiftTools : mayaSuggestions(ceo)) +
      '</div></form>';

    if (duoChat) {
      const duoModes = mayChooseMaya
        ? '<div class="duo-chat-modes" role="group" aria-label="Режимы MAYA">' +
          chooseMode('client', 'MAYA Админ', 'Запись и консультация гостей') +
          (work ? chooseMode('staff', 'MAYA CEO', 'Аналитика, касса, команда и гости') : '') +
          (mayUseShiftChat() ? chooseMode('personal', 'Моя смена', 'Цель, допродажи, окна и чек') : '') +
          '</div>'
        : '';
      const duoDock = personal
        ? '<div class="duo-chat-dock"><p class="eyebrow">Инструменты роста мастера</p>' + shiftTools + '</div>'
        : '<div class="duo-chat-dock"><p class="eyebrow">' + (ceo ? 'Быстрые запросы руководителя' : 'Быстрые вопросы MAYA') + '</p>' +
          '<div class="duo-prompt-grid">' + mayaSuggestions(ceo) + '</div></div>';
      return (
        '<div class="chat-viewport is-duo-chat' + (personal ? ' shift-chat' : '') + '">' +
        '<aside class="duo-chat-rail">' +
        headerHTML +
        duoModes +
        duoDock +
        '</aside>' +
        '<section class="duo-chat-stage">' +
        messagesAndComposerHTML +
        '</section>' +
        '</div>'
      );
    }

    return (
      '<div class="chat-viewport' + (personal ? ' shift-chat' : '') + '">' +
      headerHTML +
      messagesAndComposerHTML +
      '</div>'
    );
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  СЕТКА РАСПИСАНИЯ В ПРИВЫЧНОМ СТИЛЕ ЖУРНАЛА YCLIENTS (10:00–21:00)
  // ═══════════════════════════════════════════════════════════════════════════

  function renderYClientsJournalGrid(visibleCols, isToday) {
    let minGridMin = 10 * 60;
    let maxGridMin = 21 * 60;
    for (const col of (visibleCols || [])) {
      if (col.is_working && Array.isArray(col.shift_slots)) {
        for (const sl of col.shift_slots) {
          const sf = parseHHMMToMin(sl && sl.from);
          const st = parseHHMMToMin(sl && sl.to);
          if (sf !== null && sf < minGridMin) minGridMin = sf;
          if (st !== null && st > maxGridMin) maxGridMin = st;
        }
      }
      for (const r of (col.records || [])) {
        const rs = parseHHMMToMin(r && r.time);
        const re = parseHHMMToMin(r && r.end_time);
        if (rs !== null && rs < minGridMin) minGridMin = rs;
        if (re !== null && re > maxGridMin) maxGridMin = re;
      }
    }
    const START_H = Math.max(6, Math.min(10, Math.floor(minGridMin / 60)));
    const END_H = Math.min(24, Math.max(21, Math.ceil(maxGridMin / 60)));
    const HOUR_PX = 66;
    const GUTTER_PX = 46;
    const startMin = START_H * 60;
    const endMin = END_H * 60;
    const canvasH = (END_H - START_H) * HOUR_PX + 20;
    const nCols = Math.max(1, visibleCols.length);
    // Match header and canvas columns, allowing three columns on a 390 px display.
    const innerMinW = nCols === 1 ? 0 : GUTTER_PX + nCols * (nCols === 3 ? 107 : 114);

    // 1. Шапка колонок мастеров (у руководителя и администратора нажатие открывает изменение графика смены мастера)
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    let colHeadersHTML = '<div class="yc-col-headers">';
    for (const col of visibleCols) {
      const shiftHrs =
        col.is_working && col.shift_slots && col.shift_slots.length
          ? col.shift_slots[0].from + '–' + col.shift_slots[col.shift_slots.length - 1].to
          : 'Выходной';
      const avInner = col.photo
        ? '<img src="' + esc(col.photo) + '" alt="" loading="lazy" data-img-fallback="inline"><span style="display:none;">' + esc(col.initials) + '</span>'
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
        '<div class="yc-col-hours"><span>' + esc(shiftHrs) + '</span> <span>' + esc((col.records || []).length) + ' зап.' + (canManageAll ? ' ✎' : '') + '</span></div>' +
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

      // Пунктирные свободные окна >= 30 мин внутри рабочей смены (нажатие сразу открывает запись на это время)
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
          if (iv.sMin - cursor >= 30) {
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
        if (wTo - cursor >= 30) {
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
        const atmoBadge = r.atmosphere === 'quiet'
          ? '<span class="yc-appt-tag quiet">' + (nCols > 2 ? 'Тишина' : 'В тишине') + '</span>'
          : (r.atmosphere === 'talk'
              ? '<span class="yc-appt-tag talk">' + (nCols > 2 ? 'Беседа' : 'К беседе') + '</span>'
              : '');

        trackInner +=
          '<button type="button" class="yc-appt ' + (isReg ? 'is-regular ' : '') + (isAtt ? 'is-attended' : 'is-draggable') + '" style="top:' + top + 'px;height:' + height + 'px;" data-act="open-dossier" data-rid="' + esc(r.record_id) + '" data-sid="' + esc(col.staff_id) + '" data-start-min="' + esc(iv.sMin) + '" data-dur-min="' + esc(Math.max(15, iv.eMin - iv.sMin)) + '">' +
          '<div class="yc-appt-top">' +
          '<span class="yc-appt-time">' + esc(timeText) + '</span>' +
          '<span class="yc-appt-tags">' + atmoBadge + '<span class="yc-appt-tag ' + (isReg ? 'regular' : '') + '">' + esc(badgeShort) + '</span></span>' +
          '</div>' +
          '<div class="yc-appt-client">' + esc(r.client_name) + '</div>' +
          (showSvc ? '<div class="yc-appt-svc">' + esc(shortServiceLabel(r.services_label)) + '</div>' : '') +
          '</button>';
      }

      const workFromMin = col.is_working && col.shift_slots && col.shift_slots.length
        ? Math.max(startMin, parseHHMMToMin(col.shift_slots[0].from) || startMin)
        : startMin;
      const workToMin = col.is_working && col.shift_slots && col.shift_slots.length
        ? Math.min(endMin, parseHHMMToMin(col.shift_slots[col.shift_slots.length - 1].to) || endMin)
        : endMin;
      canvasInner +=
        '<div class="yc-col-track ' + (!col.is_working ? 'off-day' : '') + '" style="left:' + colLeftCalc + ';width:' + colWidthCalc + ';" data-track-sid="' + esc(col.staff_id) + '" data-track-working="' + (col.is_working ? '1' : '0') + '" data-track-name="' + esc(col.short_name || col.master_name || '') + '" data-work-from="' + esc(workFromMin) + '" data-work-to="' + esc(workToMin) + '">' +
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
      '<div class="yc-canvas" style="height:' + canvasH + 'px;" data-start-min="' + esc(startMin) + '" data-end-min="' + esc(endMin) + '" data-hour-px="' + esc(HOUR_PX) + '" data-date="' + esc(state.masterSchedule.date) + '">' +
      canvasInner +
      '</div>' +
      '</div>' +
      '</div>' +
      '</div>'
    );
  }

  function adminScanners() {
    if (state.me?.role !== 'admin' || !giftStaff()) return '';
    return '<div class="admin-scanners" role="group" aria-label="Сканеры QR">' +
      '<button type="button" data-act="gift-staff" aria-label="Сканировать QR сертификата">' + giftScanIcon + 'Сертификат</button>' +
      '<button type="button" data-act="gift-offer-scan" aria-label="Сканировать QR приглашения">' + giftScanIcon + 'Приглашение</button></div>';
  }

  function renderMasterScheduleTab() {
    const ms = state.masterSchedule;
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    const canManageAll = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
    const hasPersonalPush = Boolean(state.me && (state.me.role === 'master' || state.me.role === 'owner'));
    const showPushControls = hasPersonalPush && !mayUseWorkChat();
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

    // Полоса выбора даты на 3 недели вперёд (весь остаток месяца + следующий) + Push + вид Сетка / Список
    const stripDates = [];
    for (let i = -2; i <= 21; i++) stripDates.push(addDaysISO(today, i));
    if (!stripDates.includes(ms.date)) stripDates.unshift(ms.date);

    html += '<div class="date-strip" style="margin-bottom:var(--yc-gap,9px);">';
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
        '<div class="chip-row" style="margin-bottom:var(--yc-gap,9px);">' +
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
            '<div class="card-subtle" style="padding:8px 11px;margin-bottom:var(--yc-gap,9px);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:7px;min-width:0;flex-wrap:wrap;">' +
            '<span style="width:7px;height:7px;border-radius:50%;flex-shrink:0;background:' + (admD.is_working ? 'var(--accent)' : 'var(--ink-faint)') + ';border:1px solid ' + (admD.is_working ? 'var(--ink-strong)' : 'var(--line-strong)') + ';"></span>' +
            '<span style="font-size:12px;font-weight:600;color:var(--ink-strong);min-width:0;overflow-wrap:anywhere;">Админ: ' + esc(admD.name || 'Виктория') + '</span>' +
            '<span class="mono" style="font-size:11px;color:' + (admD.is_working ? 'var(--ink-strong)' : 'var(--ink-dim)') + ';">' + esc(admHrs) + '</span>' +
            '</div>' +
            (isOwner
              ? '<div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">' +
                '<button type="button" class="back-btn" style="padding:3px 8px;font-size:10.5px;" data-act="grid-edit-shift" data-sid="' + esc(admD.staff_id) + '">✎ Смена админа</button>' +
                (mayUseWorkChat() ? '' : '<button type="button" class="back-btn" style="padding:3px 8px;font-size:10.5px;" data-act="go-tab" data-tab="salaries">ЗП →</button>') +
                '</div>'
              : '') +
            '</div>';
        }
      }
    }

    if (canManageAll && Array.isArray(ms.windowFillRequests) && ms.windowFillRequests.length) {
      for (const wf of ms.windowFillRequests) {
        const startHm = String(wf.slot_window || '').split(/[–-]/)[0] || '12:00';
        const dayLbl = wf.slot_date === today ? 'Сегодня' : fmtDateHuman(wf.slot_date);
        html +=
          '<div class="window-fill-alert">' +
          '<div class="window-fill-main">' +
          '<span class="badge badge-accent">Свободное окно</span>' +
          '<strong>' + esc(firstNameOf(wf.master_name, 'Мастер')) + ' · ' + esc(dayLbl) + ' ' + esc(wf.slot_window) + '</strong>' +
          (Number(wf.candidate_count || 0) > 0
            ? '<span class="mono" style="font-size:11px;color:var(--ink-dim);">К возврату своих постоянников: ' + esc(wf.candidate_count) + '</span>'
            : '') +
          '</div>' +
          '<div class="window-fill-actions">' +
          '<button type="button" class="back-btn" style="background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:700;" data-act="open-staff-book" data-sid="' + esc(wf.staff_id) + '" data-date="' + esc(wf.slot_date) + '" data-time="' + esc(startHm) + '">+ Записать</button>' +
          '<button type="button" class="back-btn" data-act="resolve-window-fill" data-reqid="' + esc(wf.id) + '">✓ Закрыто</button>' +
          '</div>' +
          '</div>';
      }
    }

    html += adminScanners();
    // Компактная панель: + Записать, График смены, Сетка / Список, календарь и Web Push
    html +=
      '<div class="yc-actions yc-compact-actions">' +
      '<div class="yc-actions-main">' +
      '<button type="button" class="back-btn" style="background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:700;" data-act="open-staff-book">+ Записать</button>' +
      (canManageAll
        ? '<button type="button" class="back-btn" data-act="grid-edit-shift" data-sid="' + esc(ms.staffFilter === 'all' ? (visibleCols[0] ? visibleCols[0].staff_id : ownSid) : ms.staffFilter) + '">✎ Смена</button>'
        : '') +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'grid' ? 'background:var(--pill-dark);color:var(--pill-dark-ink);border-color:var(--pill-dark);' : '') + '" data-act="sched-view" data-mode="grid">Сетка</button>' +
      '<button type="button" class="back-btn" style="' + (ms.viewMode === 'list' ? 'background:var(--pill-dark);color:var(--pill-dark-ink);border-color:var(--pill-dark);' : '') + '" data-act="sched-view" data-mode="list">Список</button>' +
      '</div>' +
      '<div style="display:flex;align-items:center;gap:6px;">' +
      (showPushControls
        ? (mp.subscribed
            ? '<button type="button" class="back-btn" data-act="go-tab" data-tab="notifications">🔔 Вкл</button>'
            : '<button type="button" class="back-btn" data-act="enable-push" ' + (mp.busy ? 'disabled' : '') + '>🔔 Push</button>')
        : '') +
      '<label class="yc-calendar">'+navIconSVG('calendar')+
      '<input type="date" id="master-date-picker" class="input mono" aria-label="Выбрать дату" value="' + esc(ms.date) + '"></label>' +
      '</div>' +
      '</div>' +
      (showPushControls && mp.error ? '<div class="banner banner-error">' + esc(mp.error) + '</div>' : '') +
      (showPushControls && mp.info ? '<div class="banner banner-accent">' + esc(mp.info) + '</div>' : '');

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

    if (hasPersonalPush) html += beforeVisit(visibleCols);
    const lm = ms.lastMoved;
    if (lm && Date.now() - Number(lm.ts || 0) < 10 * 60 * 1000) {
      const movedRoute = lm.fromSid !== lm.toSid
        ? (lm.fromName + ' ' + lm.fromHHMM + ' → ' + lm.toName + ' ' + lm.toHHMM)
        : (lm.fromHHMM + ' → ' + lm.toHHMM);
      html +=
        '<div class="yc-undo-bar">' +
        '<div class="yc-undo-copy">' +
        '<strong>Перенесено: ' + esc(lm.clientName || 'Гость') + '</strong>' +
        '<small>' + esc(movedRoute) + '</small>' +
        '</div>' +
        '<button type="button" class="yc-undo-btn" data-act="undo-grid-drag-move" ' + (lm.busy ? 'disabled' : '') + '>' +
        (lm.busy ? 'Возвращаем…' : ('Вернуть на ' + esc(lm.fromHHMM))) +
        '</button>' +
        '<button type="button" class="yc-undo-close" data-act="dismiss-undo-move" aria-label="Скрыть">×</button>' +
        '</div>';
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
          const listAtmo = r.atmosphere === 'quiet'
            ? '<span class="badge badge-quiet">В тишине</span>'
            : (r.atmosphere === 'talk' ? '<span class="badge">К беседе</span>' : '');
          html +=
            '<button type="button" class="schedule-row" data-act="open-dossier" data-rid="' + esc(r.record_id) + '">' +
            '<div class="schedule-time">' + esc(r.time) + '</div>' +
            '<div class="schedule-main">' +
            '<div class="schedule-client">' + esc(r.client_name) + '</div>' +
            '<div class="schedule-service">' + esc(r.services_label) + '</div>' +
            (r.advice ? '<div class="offer-tag">Майя · ' + esc(r.advice.title) + ' ↗</div>' : '') +
            '</div>' +
            '<div class="schedule-badges">' + listAtmo + '<span class="badge ' + (isReg ? 'badge-accent' : '') + '">' + esc(r.guest_status_label) + '</span></div>' +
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

    if (!isShiftFixed) {
      const wg = d.weekly_goal || {};
      const targetGoal = Number(wg.target_rub || 0);
      const openEarned = Number(wg.open_cycle_salary != null ? wg.open_cycle_salary : (d.is_closed ? 0 : d.salary || 0));
      const remRub = targetGoal > 0 ? Math.max(0, targetGoal - openEarned) : 0;
      const progPct = targetGoal > 0 ? Math.min(100, Math.round((openEarned / targetGoal) * 100)) : 0;
      const estHaircutEarn = Math.max(600, Math.round(2000 * (Number(d.percent || 50) / 100)));
      const needHaircuts = remRub > 0 ? Math.max(1, Math.ceil(remRub / estHaircutEarn)) : 0;
      const presets = [35000, 45000, 55000, 65000];
      html +=
        '<div class="atile salary-goal-card">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
        '<span class="eyebrow">🎯 Личная цель на цикл (Чт–Ср)</span>' +
        (targetGoal > 0
          ? '<span class="badge ' + (remRub === 0 ? 'badge-ok' : 'badge-accent') + '">' + progPct + '%</span>'
          : '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);">Не задана</span>') +
        '</div>' +
        (targetGoal > 0
          ? '<div class="salary-goal-head">' +
            '<strong>' + esc(fmtRub(openEarned)) + ' <span style="font-weight:400;color:var(--ink-dim);">из ' + esc(fmtRub(targetGoal)) + '</span></strong>' +
            '</div>' +
            '<div class="salary-goal-track"><span class="salary-goal-fill" style="width:' + progPct + '%;"></span></div>' +
            '<div class="salary-goal-sub">' +
            (remRub === 0
              ? 'Цель текущего цикла достигнута! Всё сверху идёт в чистый плюс.'
              : ('До цели осталось +' + esc(fmtRub(remRub)) + ' (~' + esc(needHaircuts) + ' стриж. по вашей ставке ' + esc(d.percent) + '%)')) +
            '</div>'
          : '<p style="font-size:12.5px;color:var(--ink-dim);margin:0 0 10px;line-height:1.45;">Задайте личную планку заработка до четверга — MAYA покажет остаток в рублях и стрижках.</p>') +
        '<div class="salary-goal-presets">' +
        presets.map((p) =>
          '<button type="button" class="service-pill-chip ' + (targetGoal === p ? 'active' : '') + '" data-act="set-salary-goal-preset" data-rub="' + p + '"' + (ms.goalSaving ? ' disabled' : '') + '>' + esc((p / 1000) + ' 000 ₽') + '</button>'
        ).join('') +
        '</div>' +
        '<div class="salary-goal-form">' +
        '<input type="number" id="salary-goal-input" class="input mono" min="5000" max="500000" step="1000" placeholder="Своя цель, ₽" value="' + esc(ms.goalDraft || '') + '"' + (ms.goalSaving ? ' disabled' : '') + '>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="save-salary-goal"' + (ms.goalSaving ? ' disabled' : '') + '>' + (ms.goalSaving ? '…' : 'Сохранить') + '</button>' +
        '</div>' +
        (ms.goalMsg ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:8px;">' + esc(ms.goalMsg) + '</div>' : '') +
        '</div>';
    }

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
    const android = androidPushBridge();
    const supported = android || directPushAvailable();
    const disabled = mp.busy || mp.testBusy ? ' disabled' : '';
    const button = (act, label, style) => '<button type="button" class="btn btn-full btn-' + style +
      '" data-act="' + act + '"' + disabled + '>' + label + '</button>';
    let actions = '';
    let help = '';
    const isManagedStaff = Boolean(state.me && (state.me.role === 'master' || state.me.role === 'admin'));
    if (nativePushAvailable()) {
      if (mp.subscribed) {
        actions = button('test-push', mp.testBusy ? 'Отправляем…' : 'Проверить пуш', 'accent') +
          (isManagedStaff ? '' : button('disable-push', 'Отключить на этом телефоне', 'outline'));
        help = isManagedStaff
          ? 'Рабочие уведомления всегда активны и автоматически поддерживаются на этом телефоне.'
          : 'Уведомления приходят прямо в приложение. Нажмите на уведомление о записи, чтобы открыть график.';
      } else {
        help = mp.legacy ? 'Сейчас уведомления идут через Chrome. При подключении в приложении они автоматически переключатся на Android.'
          : 'Нажмите «Включить уведомления». Если Android запросит разрешение, выберите «Разрешить».';
        actions = button('enable-push', mp.busy ? 'Подключаем…' : 'Включить уведомления', 'accent');
        if (mp.blocked) {
          help = 'Если запрос больше не появляется, откройте настройки приложения и включите уведомления. Проверьте категорию «Записи и график», если она есть.';
          actions = button('native-settings', 'Открыть настройки Android', 'accent') +
            button('enable-push', 'Включить уведомления', 'outline');
        }
        if (mp.bound && !isManagedStaff) actions += button('disable-push', 'Отключить на этом телефоне', 'outline');
      }
    } else if (!supported) {
      help = state.installPlatform === 'ios'
        ? 'На iPhone добавьте сайт на экран «Домой» через Safari. Откройте приложение с экрана «Домой» и включите уведомления.'
        : 'Этот браузер не поддерживает уведомления. Откройте приложение в актуальной версии Chrome.';
    } else if (mp.subscribed) {
      actions = button('test-push', mp.testBusy ? 'Отправляем…' : 'Проверить пуш', 'accent') +
        (isManagedStaff ? '' : button('disable-push', 'Отключить на этом телефоне', 'outline'));
      if (isManagedStaff) help = 'Рабочие уведомления всегда активны и автоматически поддерживаются на этом телефоне.';
      else if (android) help = 'Пуши приходят через Chrome. Если их нет, проверьте разрешения для Chrome в Android и для сайта malesthetic.pro в Chrome.';
    } else {
      if (android) help = 'Нажмите «Подключить через Chrome». В браузере включите уведомления и выберите «Разрешить». Повторный вход не нужен.';
      actions = button('enable-push', mp.busy ? 'Подключаем…' : android ? 'Подключить через Chrome' : 'Включить уведомления', 'accent');
    }
    if (android && !nativePushAvailable()) {
      if (!apkUpdateAvailable) {
        help = 'Для прямых уведомлений обновите Android System WebView и перезапустите приложение.';
      } else {
        help = 'Для прямых уведомлений установите обновление поверх текущей версии.';
        actions = apkUpdateLink('Скачать APK ' + ANDROID_RELEASE.version) + actions;
      }
    }
    const status = mp.unavailable ? 'Нет связи' : mp.syncing ? 'Проверяем…' : mp.subscribed ? 'Подключено' : mp.legacy ? 'Через Chrome' : 'Не подключено';
    return '<p class="eyebrow">Оповещения сотрудника</p>' +
      '<h1 class="page-title">Уведомления</h1>' +
      '<div class="atile strong">' +
        '<p style="font-size:14px;line-height:1.5;margin:0 0 14px;">' + (state.me.role === 'admin' ?
          'Сообщим о новых записях, изменениях и отменах у всех мастеров салона. Имена и телефоны гостей в уведомлениях не показываем.' :
          'Сообщим о новой записи, переносе или отмене визита в вашем графике YCLIENTS.') + '</p>' +
        '<div class="data-row"><span>Ваши устройства</span><span class="mono">' + esc(mp.devicesCount || 0) + '</span></div>' +
        '<div class="data-row"><span>Этот телефон</span><span class="badge ' + (mp.subscribed && !mp.unavailable ? 'badge-ok' : '') + '">' + status + '</span></div>' +
        (help ? '<p style="font-size:13px;line-height:1.55;margin:14px 0;">' + help + '</p>' : '') +
        '<div style="display:grid;gap:10px;margin-top:14px;">' + actions + '</div>' +
      '</div>' +
      (mp.info ? '<div role="status" class="banner banner-accent">' + esc(mp.info) + '</div>' : '') +
      (mp.error ? '<div role="alert" class="banner banner-error">' + esc(mp.error) + '</div>' : '');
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

  const guestStatuses = {
    all: 'Все клиенты', risk: 'В группе риска', lost: 'Вероятно потеряны', booked: 'Есть запись',
    active: 'Недавний визит', other: 'Были у другого', check: 'Уточнить явку', none: 'Без визитов',
  };

  async function loadDailyBrief() {
    if (!state.me || state.me.role !== 'owner') return;
    const request = { loading: true };
    state.dailyBrief = request;
    render();
    try {
      request.data = await api('report', { mode: 'today_brief' });
    } catch (_) {
      request.error = true;
    } finally {
      request.loading = false;
      if (state.dailyBrief === request && state.activeTab === 'overview') render();
    }
  }

  function fmtHours(min) {
    return Math.floor(min/60) + ' ч' + (min%60 ? ' ' + min%60 + ' мин' : '');
  }

  function renderDailyBrief() {
    const info = state.dailyBrief || {};
    if (info.error) return '<button class="btn btn-surface btn-full" data-act="brief-reload">Повторить загрузку сводки</button>';
    if (!info.data) return '<p class="brief-note" role="status">Майя проверяет историю визитов…</p>';
    const d = info.data;
    const t = d.tomorrow;
    const cash = state.ownerOverview.data && state.ownerOverview.data.today_summary;
    const fmtPct = (value) => value == null ? '—' : value + '%';
    let html = '<section class="daily-brief"><div class="brief-line"><h2>Сводка Майи</h2>' +
      '<button data-act="brief-reload" class="brief-refresh" aria-label="Обновить сводку">' + esc(d.asof) + ' ↻</button></div>' +
      '<div class="brief-metrics">' +
      '<div><small>Сегодня в кассе</small><b>' + (cash && cash.total_revenue != null ? esc(fmtRub(cash.total_revenue)) : '—') + '</b></div>' +
      '<div><small>Свободно завтра</small><b>' + (t ? esc(fmtHours(t.minutes)) : '—') + '</b></div></div>';
    html += t ? '<details class="brief-fold"><summary>Потенциал на завтра <b>' +
      (t.estimate != null ? '≈ ' + esc(fmtRub(t.estimate)) : 'Нет оценки') + '</b></summary>' +
      '<p class="brief-note">Оценка при заполнении свободных окон. Для каждого мастера берём медианные чек и длительность визита за 90 дней. Учитываем только визиты, которые помещаются целиком.</p>' +
      t.rows.map((r) => '<div class="brief-detail"><div class="brief-line"><b>' + esc(r.name) + '</b><span>' +
        (r.working ? esc(fmtHours(r.minutes)) : 'Выходной') + '</span></div>' +
        (r.windows.length ? '<div class="brief-note">' + esc(r.windows.join(' · ')) +
          (r.estimate != null ? '<br>' + esc(r.duration) + ' мин · ' + esc(fmtRub(r.price)) + ' за визит · ≈ ' + esc(fmtRub(r.estimate)) : '') + '</div>' : '') +
        '</div>').join('') + '</details>' : '<p>Расписание на завтра пока недоступно.</p>';
    html += '<div class="brief-metrics brief-clients">' +
      '<button data-act="guest-index" data-status="risk"><b>' + esc(d.risk) + ' ↗</b>В группе риска<small>' + (d.limit/2) + '–' + (d.limit-1) + ' дней</small></button>' +
      '<button data-act="guest-index" data-status="lost"><b>' + esc(d.lost) + ' ↗</b>Вероятно ушли<small>от ' + esc(d.limit) + ' дней</small></button>' +
      '</div><p class="brief-note">Считаем от последнего визита в салон. Гости с новой записью или неясной явкой исключены.</p>';
    const falling = d.masters.filter((m) => m.change != null && m.change < 0);
    html += '<details class="brief-fold"><summary>Возвращаемость' +
      '<b>' + (falling.length ? 'Снижение · ' + falling.length : 'По мастерам') + '</b></summary>' +
      '<p class="brief-note">Сколько гостей предыдущих 60 дней вернулись к тому же мастеру за последние 60 полных дней. Сравнение с предыдущей парой периодов.</p>' +
      d.masters.map((m) => '<button data-act="guest-index" data-sid="' + Number(m.staff_id) + '" class="brief-detail brief-link">' +
        '<span class="brief-line"><b>' + esc(m.name) + '</b><span>' + fmtPct(m.prev.pct) + ' → ' + fmtPct(m.now.pct) + '</span></span>' +
        '<span class="brief-line brief-note">' + m.now.back + ' из ' + m.now.n + ' вернулись<span class="' +
        (m.change < 0 ? 'brief-down' : '') + '">' +
        (m.change == null ? 'Нет сравнения' : (m.change > 0 ? '+' : '') + m.change + ' п. п.') + ' ↗</span></span></button>').join('') +
      '</details>' + (falling.length ? '<p class="brief-note brief-down">Снижение · ' +
        falling.map((m) => esc(firstNameOf(m.name)) + ' ' + m.change + ' п. п.').join(', ') + '</p>' : '') +
      '<div class="brief-actions"><button class="btn btn-primary" data-act="guest-index">Клиенты · ' + esc(d.count) + '</button>' +
      (mayUseWorkChat() ? '<button class="btn btn-accent" data-act="ask-maya">Спросить Майю</button>' : '') + '</div>' +
      '<details class="brief-settings"><summary>Пороги и данные</summary><label>Риск / возможный уход ' +
      '<select class="input" id="client-limit">' + [60,90,120].map((n) => '<option value="' + n + '"' +
        (d.limit===n ? ' selected' : '') + '>' + (n/2) + ' / ' + n + ' дней</option>').join('') +
      '</select></label><p class="brief-note">' + esc(d.cards) + ' карточек YCLIENTS. Совпадения по имени и телефону объединены. Неясная явка · ' +
      esc(d.check) + '. Полная сверка · ' + esc(d.full_sync || d.asof) + ' МСК.</p></details></section>';
    return html;
  }

  function guestItem(p, sid) {
    const status = p.status === 'lost' ? 'Вероятно ушёл' : guestStatuses[p.status];
    const line = (s) => '<div class="guest-detail">' + esc(s) + '</div>';
    const rawE164 = String(p.phone_e164 || p.phone || '').replace(/[^\d+]/g, '');
    const waDigits = rawE164.replace(/\D/g, '');
    const phoneBadge = p.phone
      ? '<a class="guest-phone-link" href="tel:' + esc(rawE164 || p.phone) + '">' + esc(p.phone) + '</a>'
      : '<small>' + (p.tail ? '•• ' + esc(p.tail) : '') + '</small>';
    const phoneActions = p.phone
      ? '<div class="guest-phone-actions">' +
          '<a class="guest-phone-act" href="tel:' + esc(rawE164 || p.phone) + '">Позвонить</a>' +
          (waDigits.length >= 10 ? '<a class="guest-phone-act" href="https://wa.me/' + esc(waDigits) + '" target="_blank" rel="noopener noreferrer">WhatsApp</a>' : '') +
          '<button type="button" class="guest-phone-act" data-act="copy-guest-phone" data-phone="' + esc(p.phone) + '">Копировать</button>' +
        '</div>'
      : '';
    return '<article class="guest-row"><div class="brief-line"><strong>' + esc(p.name) + '</strong>' +
      phoneBadge + '</div>' +
      phoneActions +
      (p.last ? line('В салоне · ' + fmtDateHuman(p.last) + ' · ' + p.last_master) : '') +
      (sid && p.last_here ? line('У выбранного мастера · ' + p.count + ' из ' + p.visits + ' виз. · ' + fmtDateHuman(p.last_here)) :
        (p.visits ? line('Визитов · ' + p.visits + (p.usual ? ' · Чаще всего ' + p.usual : '')) : '')) +
      (p.other ? line('Последний визит у другого мастера') : '') +
      '<div class="guest-status ' + (p.status === 'lost' ? 'brief-down' : '') + '">' + esc(status) +
      (p.since ? ' с ' + esc(fmtDateHuman(p.since)) : '') +
      (p.days != null ? ' · ' + Number(p.days) + ' дн. без визита' : '') + '</div>' +
      (p.next ? line(fmtDateHuman(p.next) + ' в ' + p.next.slice(11,16) + ' · ' + p.next_master) : '') +
      (p.pending ? line('Проверить запись за ' + fmtDateHuman(p.pending)) : '') +
      (p.recent && p.recent.length ? '<details><summary>Последние визиты</summary>' +
        p.recent.map(v=>line(fmtDateHuman(v.at)+' · '+v.at.slice(11,16)+' · '+v.master)).join('') + '</details>' : '') +
      '</article>';
  }

  function openGuestIndex(filters) {
    if (!state.me || state.me.role !== 'owner' || document.querySelector('.guest-sheet[open]')) return;
    const sheet = document.createElement('dialog');
    sheet.className = 'modal-sheet reviews-sheet guest-sheet';
    sheet.setAttribute('aria-labelledby', 'guest-index-title');
    sheet.innerHTML = '<div class="reviews-head"><div><span class="section-label">Майя · YCLIENTS</span>' +
      '<h2 id="guest-index-title">Клиенты</h2></div><button class="btn-surface reviews-close" aria-label="Закрыть">×</button></div>' +
      '<form class="guest-filters" autocomplete="off"><select class="input" aria-label="Мастер" name="master">' +
      '<option value="0">Весь салон</option>' + STAFF_CATALOG.map((m) => '<option value="' + m.id + '">' + esc(m.name) + '</option>').join('') +
      '</select><select class="input" name="group" aria-label="Статус">' +
      Object.entries(guestStatuses).map(([k,v]) => '<option value="' + k + '">' + v + '</option>').join('') + '</select>' +
      '<select class="input" name="relation" aria-label="Связь с мастером" hidden>' +
      '<option value="any">Были у мастера хотя бы раз</option>' +
      '<option value="primary">Основной мастер</option>' +
      '<option value="last">Последний визит у мастера</option></select>' +
      '<input type="search" class="input" name="guest" maxlength="100" placeholder="Имя или 4 цифры телефона" aria-label="Поиск гостя">' +
      '<button class="btn btn-primary" type="submit">Найти</button></form>' +
      '<div class="brief-line guest-count"><span role="status"></span><div style="display:flex;gap:8px;align-items:center;"><button type="button" class="back-btn guest-copy-all" hidden>Скопировать весь список</button><button type="button" class="back-btn guest-reset">Сбросить</button></div></div>' +
      '<div class="guest-results"><div></div><button type="button" class="btn btn-full btn-surface" hidden>Показать ещё</button></div>';
    const form = sheet.querySelector('form');
    const { master, group, guest, relation } = form.elements;
    const count = sheet.querySelector('[role="status"]');
    const copyAllBtn = sheet.querySelector('.guest-copy-all');
    const list = sheet.querySelector('.guest-results > div');
    const more = sheet.querySelector('.guest-results > button');
    master.value = String(filters.staff_id || 0);
    group.value = filters.status || 'all';
    guest.value = filters.search || '';
    relation.value = filters.relation || 'any';
    let days = filters.min_days || 0;
    let maxDays = filters.max_days || 0;
    let sinceDays = filters.since_days || 0;
    let serial = 0;
    let page = 1;
    const viewer = state.me;
    let result = null, channel = 'whatsapp', groupPage = 0;
    async function fetchGuests(reset, requested = 0) {
      if(!sheet.open||viewer!==state.me||lockedAway||(requested&&!mayUseWorkChat()))return;
      const n = ++serial;
      groupPage=requested;
      result=null;
      if (reset) {
        page = 1;
        list.replaceChildren();
        list.parentElement.scrollTop = 0;
        copyAllBtn.hidden = true;
      }
      more.hidden = true;
      const sid = Number(master.value);
      relation.hidden = !sid;
      if (!sid) relation.value='any';
      if (group.value==='other' && relation.value==='last') relation.value='any';
      if (!sid && group.value === 'other') group.value = 'all';
      group.querySelector('[value="other"]').disabled = !sid;
      count.textContent = 'Сверяю визиты…';
      const search = guest.value.trim();
      if (/\d/.test(search) && ![4,10,11].includes(search.replace(/\D/g,'').length)) {
        count.textContent = 'Введите телефон или 4 последние цифры';
        return;
      }
      try {
        const data = await api('report', {mode:'clients', staff_id:sid, status:group.value, search, page, min_days:days,max_days:maxDays,since_days:sinceDays,relation:relation.value,...(requested?{return_group:requested}:{})});
        if (!sheet.open || n!==serial || viewer!==state.me || lockedAway || state.me?.role !== 'owner') return;
        if(requested&&(!mayUseWorkChat()||data.total&&!data.return_group))throw new Error('group unavailable');
        result=data;
        count.textContent = 'Найдено · ' + data.total + (days ? ' · от ' + days + ' дн.' : maxDays ? ' · за ' + maxDays + ' дн.' : sinceDays ? ' · за 30 дн.' : '') + ' · ' + data.asof;
        if (!requested && data.total > 0 && Array.isArray(data.items) && data.items.some(p => Boolean(p.phone))) {
          copyAllBtn.textContent = 'Скопировать все (' + fmtMoney(data.total) + ')';
          copyAllBtn.hidden = false;
        } else {
          copyAllBtn.hidden = true;
        }
        if(page===1)list.innerHTML=tenPanel(data,channel);
        if (page===1 && !requested && relation.value==='primary') {
          list.insertAdjacentHTML('beforeend','<p class="brief-note">Хотя бы два визита и больше половины всех визитов у выбранного мастера.</p>');
        }
        list.insertAdjacentHTML('beforeend', data.items.map(p=>guestItem(p,sid)).join('') ||
          '<p>Совпадений нет. Попробуйте изменить фильтры.</p>');
        more.textContent = 'Показать ещё';
        more.hidden = Boolean(requested)||!data.more;
        page++;
      } catch (err) {
        if (n!==serial) return;
        if (err.status===401) { sheet.close(); render(); return; }
        if(requested&&err.status===400){fetchGuests(true);return;}
        count.textContent = requested?'Не удалось проверить группу':'Не удалось сверить визиты';
        more.textContent = 'Повторить';
        more.hidden = false;
      }
    }
    form.addEventListener('submit', e=>{e.preventDefault();guest.blur();fetchGuests(true)});
    form.addEventListener('change', e=>{if (e.target!==guest){ days=maxDays=sinceDays=0;fetchGuests(true); }});
    guest.addEventListener('input', ()=>{++serial; result=null; more.hidden=true; list.replaceChildren(); count.textContent='Нажмите «Найти»';});
    more.addEventListener('click', ()=>fetchGuests(Boolean(groupPage),groupPage));
    function selectGroup(e){
      const el=e.target.closest('[data-ten]');
      if(!el||e.type==='click'&&el.tagName!=='BUTTON'||e.type==='change'&&el.tagName!=='SELECT')return;
      if(viewer===state.me&&sheet.open)tenAction(el,result,key=>{channel=key;},to=>fetchGuests(true,to));
    }
    list.addEventListener('click',selectGroup);
    list.addEventListener('change',selectGroup);
    copyAllBtn.addEventListener('click', () => {
      if (!result || !result.total) return;
      const sid = Number(master.value);
      const search = guest.value.trim();
      const totalCount = Number(result.total) || (result.items ? result.items.length : 0);
      const syncItems = (Array.isArray(result.items) && result.items.length >= totalCount) ? result.items : null;
      copyGuestListWithGesture(copyAllBtn, totalCount, Boolean(sid), syncItems, async () => {
        const full = await api('report', {
          mode: 'clients', staff_id: sid, status: group.value, search, page: 1,
          min_days: days, max_days: maxDays, since_days: sinceDays, relation: relation.value,
          export_all: true,
        });
        return Array.isArray(full?.items) ? full.items : [];
      });
    });
    sheet.querySelector('.guest-reset').addEventListener('click', ()=>{form.reset();days=maxDays=sinceDays=0;fetchGuests(true)});
    sheet.querySelector('.reviews-close').addEventListener('click', ()=>sheet.close());
    sheet.addEventListener('click', e=>{if(e.target===sheet && e.clientY<sheet.getBoundingClientRect().top)sheet.close()});
    sheet.addEventListener('close', ()=>sheet.remove(), {once:true});
    document.body.appendChild(sheet);
    sheet.showModal();
    fetchGuests(true);
  }

  function renderOffer(o) {
    if (!o) return '';
    const extraEarn = Number(o.combo_extra_earn || o.extra_earn || 0);
    const pastAddons = Array.isArray(o.past_addons) ? o.past_addons : [];
    const chipsHtml = pastAddons.length > 1
      ? '<div class="offer-past-chips">' +
        pastAddons.map((a) =>
          '<span class="offer-past-chip">' + esc(a.title) +
          (a.extra_earn ? ' <b>+' + esc(fmtRub(a.extra_earn)) + '</b>' : '') +
          '</span>'
        ).join('') +
        '</div>'
      : '';
    const motivationHtml = o.motivation
      ? '<div class="offer-money-box">' + esc(o.motivation) + '</div>'
      : '';
    return (
      '<div class="visit-offer">' +
      '<div class="brief-line">' +
      '<b>' + esc(o.title) + '</b>' +
      (extraEarn > 0
        ? '<span class="offer-earn-pill">+' + esc(fmtRub(extraEarn)) + ' тебе</span>'
        : '<span>+' + esc(o.minutes) + ' мин · от ' + esc(fmtRub(o.price)) + '</span>') +
      '</div>' +
      (extraEarn > 0
        ? '<div class="offer-submeta mono">+' + esc(o.minutes) + ' мин · чек +' + esc(fmtRub(o.price)) + (o.rate_pct ? ' · ставка ' + esc(o.rate_pct) + '%' : '') + '</div>'
        : '') +
      motivationHtml +
      chipsHtml +
      '<p>' + esc(o.reason) + '</p>' +
      '<div class="offer-phrase">' + esc(o.phrase) + '</div>' +
      '</div>'
    );
  }

  function beforeVisit(cols) {
    const items = [];
    for (const col of cols) for (const r of col.records || []) {
      if (r.advice) items.push({r, name:col.short_name});
    }
    items.sort((a,b)=>a.r.time.localeCompare(b.r.time));
    if (!items.length) return '';
    const first = items[0].r;
    const totalExtra = items.reduce((acc, {r}) => acc + Math.max(0, Number((r.advice && (r.advice.combo_extra_earn || r.advice.extra_earn)) || 0)), 0);
    const badgeLabel = totalExtra > 0 ? ('+' + fmtRub(totalExtra) + ' · ' + items.length + ' ↓') : (items.length + ' ↓');
    return '<details class="before-visit"><summary><span class="section-label">Майя · до визита</span>' +
      '<b>' + esc(badgeLabel) + '</b><span>' + esc(first.time + ' · ' + first.client_name + ' · ' + first.advice.title) + '</span></summary>' +
      items.map(({r,name})=>'<section><button data-act="open-dossier" data-rid="' + Number(r.record_id) + '">' +
        esc(r.time + ' · ' + r.client_name + (cols.length>1 ? ' · ' + name : '')) + ' ↗</button>' + renderOffer(r.advice) + '</section>').join('') +
      '</details>';
  }

  function renderOwnerOverviewTab() {
    const ov = state.ownerOverview;
    let html =
      '<p class="eyebrow">Аналитика · Филиал 503759</p>' +
      '<h1 class="page-title">Обзор салона</h1>' +
      (mayUseWorkChat()?growthEntry():'') +
      renderDailyBrief() +
      '<h3 class="section-label" style="margin:18px 0 8px">Отчёт за период</h3>' +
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
    const todayIso = todayMoscowISO();
    const isDayMode = os.period === 'day';
    let html =
      '<div class="salaries-page">' +
      '<div class="salaries-header-block">' +
      '<p class="eyebrow">Ведомость и сверка выплат</p>' +
      '<h1 class="page-title">Доход и зарплаты</h1>' +
      '</div>' +
      '<div class="seg-tabs">' +
      ceoWorkPeriods.salaries.map(([key,label])=>'<button type="button" class="seg-tab '+(os.period===key?'active':'')+
        '" data-act="owner-sal-period" data-period="'+key+'">'+esc(label)+'</button>').join('')+
      '</div>';
    if (!os.period.endsWith('cycle')) {
      const label=isDayMode?'День':os.period==='week'?'Неделя':'Месяц';
      html+='<div class="date-nav-bar salaries-date-bar">'+
        '<button type="button" class="back-btn" style="flex-shrink:0;padding-inline:11px;" data-act="owner-sal-date-nav" data-delta="-1" aria-label="Назад">←</button>'+
        '<input type="date" aria-label="'+label+'" id="owner-salaries-date" class="input mono" style="flex:1 1 132px;width:auto;max-width:100%;min-width:0;padding:6px 8px;font-size:14px;text-align:center;" value="'+esc(os.date || todayIso)+'">'+
        '<button type="button" class="back-btn" style="flex-shrink:0;padding-inline:11px;" data-act="owner-sal-date-nav" data-delta="1" aria-label="Вперёд">→</button>'+
        (os.date!==salaryDate(os.period,todayIso)?'<button type="button" class="back-btn" style="flex-shrink:0;" data-act="owner-sal-today" data-date="'+esc(todayIso)+'">Сегодня</button>':'')+'</div>';
    } else html+='<p class="eyebrow salaries-cycle-caption">'+(os.period==='prev_pay_cycle'?'Последний закрытый цикл':'Текущий цикл')+' · Чт–Ср</p>';

    if (os.loading && !os.data) {
      return html + '<div class="state-box"><p class="state-title">Сверяем ведомость зарплат…</p></div></div>';
    }
    if (os.error) {
      return (
        html +
        '<div class="state-box error">' +
        '<p class="state-title">Ошибка загрузки ведомости</p>' +
        '<p class="state-desc">' + esc(os.error) + '</p>' +
        '<button type="button" class="btn btn-primary btn-sm" data-act="reload-owner-salaries">Повторить</button>' +
        '</div></div>'
      );
    }

    const d = os.data;
    if (!d) return html + '</div>';

    if (!financial || state.me?.role!=='owner' || lockedAway) return html + '</div>';
    const breakdown=ownerEarnings(d);
    html+=renderOwnerEarnings(breakdown);
    if (d.owner_income && breakdown.message) return html+'<button type="button" class="btn btn-secondary" data-act="reload-owner-salaries">Обновить</button></div>';
    const ts = d.start<=todayIso && d.end>=todayIso ? d.today_summary : null;
    const tsShort = ts && ts.date ? fmtDateShort(ts.date).day : '';
    const teamPayrollTotal = Number(d.hired_salary_total || 0) + Number(d.admins_salary_total || 0);

    if (isDayMode) {
      html +=
        '<div class="hero-window-card salaries-day-hero">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
        '<span class="eyebrow">Выручка салона за день</span>' +
        '<span class="mono" style="font-size:10.5px;color:var(--ink-dim);">' + esc(fmtDateHuman(d.start)) + '</span>' +
        '</div>' +
        '<div class="hero-figure" style="margin:8px 0 6px;">' + esc(fmtRub(d.total_revenue || 0)) + '</div>' +
        '<div class="mono" style="font-size:11.5px;color:var(--ink-dim);line-height:1.45;">' +
        'Оплачено услуг: ' + esc(fmtRub(d.service_revenue || 0)) +
        ' · Начислено команде: ' + esc(fmtRub(teamPayrollTotal)) +
        '</div>' +
        '</div>';
    } else if (ts) {
      html +=
        '<div class="atile strong salaries-today-card">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">' +
        '<span class="eyebrow">Салон сегодня · ' + esc(tsShort || fmtDateHuman(ts.date)) + '</span>' +
        '<button type="button" class="back-btn" style="padding:4px 10px;font-size:10px;" data-act="owner-sal-period" data-period="day">По дням →</button>' +
        '</div>' +
        '<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin-bottom:10px;padding-bottom:10px;border-bottom:1px solid var(--line);">' +
        '<span style="font-size:13px;color:var(--ink-dim);">Общая касса салона сегодня</span>' +
        '<span class="mono" style="font-size:21px;font-weight:600;color:var(--ink-strong);">' + esc(fmtRub(ts.total_revenue || 0)) + '</span>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Начислено команде за день (мастера + админ)</span><span class="mono" style="font-weight:600;">' + esc(fmtRub(ts.team_salary_total || 0)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Мастера сегодня (услуги ' + esc(fmtRub(ts.hired_gross_total || 0)) + ')</span><span class="mono">' + esc(fmtRub(ts.hired_salary_total || 0)) + ' ЗП</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Администратор сегодня</span><span class="mono">' + esc(fmtRub(ts.admins_salary_total || 0)) + (Number(ts.admins_salary_total || 0) > 0 ? ' (в смене)' : ' (выходной)') + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Лично владелец сегодня (100%)</span><span class="mono">' + esc(fmtRub(ts.owner_personal_gross || 0)) + '</span></div>' +
        '</div>';
    }

    html +=
      '<div class="mono salaries-period-meta">' +
      (isDayMode
        ? ('Дата: ' + esc(fmtDateHuman(d.start)))
        : ('Период · ' + esc(salaryRange(d)) + (d.payday ? ' · Выплата: ' + esc(fmtDateHuman(d.payday)) : ''))) +
      '</div>' +
      '<div class="kpi-grid salaries-kpi-grid">' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(teamPayrollTotal)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП команде за день' : 'Начислено команде') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.hired_salary_total)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП мастеров за день' : 'Фонд выплат мастерам') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.admins_salary_total || 0)) + '</div><div class="kpi-label">' + (isDayMode ? 'ЗП админа за день' : 'ЗП администратора') + '</div></div>' +
      '<div class="kpi-box"><div class="kpi-val">' + esc(fmtRub(d.hired_gross_total)) + '</div><div class="kpi-label">' + (isDayMode ? 'Выручка мастеров за день' : 'Выручка мастеров') + '</div></div>' +
      '</div>';

    html += '<div class="section-head-row"><h3 class="section-label">Наёмные мастера</h3><span class="section-rule"></span></div>';
    for (const m of (d.hired_masters || [])) {
      const canConfirm = os.period === 'prev_pay_cycle' && d.end < todayIso && !m.payout_confirmed && m.salary > 0;
      const mPhoto = MASTER_PHOTOS_BY_ID[Number(m.staff_id)] || '';
      const mToday = (!isDayMode && ts && ts.by_staff_id) ? ts.by_staff_id[String(m.staff_id)] : null;
      html +=
        '<div class="atile salaries-staff-card">' +
        '<div class="salaries-staff-head">' +
        '<div style="display:flex;align-items:center;gap:11px;min-width:0;">' +
        renderMasterAvatar(mPhoto, firstNameOf(m.name, 'МЭ').slice(0, 2).toUpperCase(), m.name) +
        '<span style="font-weight:600;font-size:14.5px;">' + esc(m.name) + '</span>' +
        '</div>' +
        '<span class="mono" style="font-size:16.5px;font-weight:600;">' + esc(fmtRub(m.salary)) + '</span>' +
        '</div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Услуги после скидок</span><span class="mono">' + esc(fmtRub(m.gross)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Ставка</span><span class="mono">' + esc(m.percent) + '%</span></div>' +
        (mToday
          ? '<div class="data-row"><span style="color:var(--ink-dim);">За сегодня (' + esc(tsShort) + ')</span><span class="mono" style="font-weight:600;">' + esc(fmtRub(mToday.salary || 0)) + ' ЗП · услуги ' + esc(fmtRub(mToday.gross || 0)) + '</span></div>'
          : '') +
        '<div class="salaries-staff-foot">' +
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
        const canConfirmAdm = os.period === 'prev_pay_cycle' && d.end < todayIso && !adm.payout_confirmed && adm.salary > 0;
        const shiftPills = Array.isArray(adm.shifts_breakdown) && adm.shifts_breakdown.length
          ? '<div class="salaries-shift-pills">' +
            adm.shifts_breakdown.map((shRow) => {
              const p = fmtDateShort(shRow.date);
              const isWorked = Boolean(shRow.worked || shRow.counted);
              const doneMark = isWorked ? ' ✓' : ' · план';
              return (
                '<span class="mono" style="font-size:10px;padding:4px 8px;border-radius:999px;border:1px solid ' +
                (isWorked ? 'var(--line-strong)' : 'var(--line)') +
                ';background:' + (isWorked ? 'rgba(223,255,0,0.22)' : 'transparent') +
                ';color:var(--ink-strong);">' +
                esc(p.dow + ' ' + p.day + ' · ' + (shRow.hours || '10:00–21:00') + doneMark) +
                '</span>'
              );
            }).join('') +
            '</div>'
          : '<div class="mono" style="font-size:10.5px;color:var(--ink-faint);margin-top:8px;">В выбранном периоде рабочих смен в YClients нет.</div>';
        html +=
          '<div class="atile salaries-staff-card">' +
          '<div class="salaries-staff-head">' +
          '<div style="display:flex;align-items:center;gap:11px;min-width:0;">' +
          renderMasterAvatar('', firstNameOf(adm.name, 'АД').slice(0, 2).toUpperCase(), adm.name) +
          '<div><div style="font-weight:600;font-size:14.5px;">' + esc(adm.name) + '</div><div class="mono" style="font-size:10px;color:var(--ink-dim);text-transform:uppercase;margin-top:2px;">Администратор</div></div>' +
          '</div>' +
          '<span class="mono" style="font-size:16.5px;font-weight:600;">' + esc(fmtRub(adm.salary)) + '</span>' +
          '</div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Ставка за выход</span><span class="mono">' + esc(fmtRub(adm.shift_rate_rub || 2500)) + ' / смена</span></div>' +
          '<div class="data-row"><span style="color:var(--ink-dim);">Отработано смен (YClients)</span><span class="mono">' + esc(adm.shifts_worked || 0) + (adm.shifts_scheduled > adm.shifts_worked ? (' из ' + esc(adm.shifts_scheduled) + ' (план ' + esc(fmtRub(adm.projected_salary)) + ')') : '') + '</span></div>' +
          shiftPills +
          '<div class="salaries-staff-foot">' +
          '<span class="badge ' + (adm.payout_confirmed ? 'badge-ok' : 'badge-accent') + '">' + (adm.payout_confirmed ? 'Выплата подтверждена' : 'Рассчитано') + '</span>' +
          (canConfirmAdm
            ? '<button type="button" class="btn btn-primary btn-sm" data-act="confirm-payout" data-sid="' + esc(adm.staff_id) + '" data-start="' + esc(d.start) + '" data-end="' + esc(d.end) + '" ' + (os.confirmBusySid === adm.staff_id ? 'disabled' : '') + '>Подтвердить перевод</button>'
            : '') +
          '</div>' +
          '</div>';
      }
    }

    if (d.unassigned_service_gross > 0) {
      html +=
        '<div class="banner">' +
        'Оплаты услуг без привязки к мастеру за период: <strong class="mono">' + esc(fmtRub(d.unassigned_service_gross)) + '</strong> (в личные начисления не включены).' +
        '</div>';
    }
    return html + '</div>';
  }

  function renderOwnerShiftsTab() {
    const sh = state.ownerShifts;
    const isOwner = Boolean(state.me && state.me.role === 'owner');
    let html =
      '<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:8px;margin-bottom:10px;flex-wrap:wrap;">' +
      '<div><p class="eyebrow">График работы · YClients</p><h1 class="page-title" style="margin-bottom:0;">Смены команды</h1></div>' +
      (isOwner ? '<button type="button" class="back-btn" data-act="open-staff-access">🔑 Доступ сотрудников</button>' : '') +
      '</div>' +
      '<div class="date-nav-bar" style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:14px;flex-wrap:wrap;">' +
      '<button type="button" class="back-btn" style="flex-shrink:0;padding-inline:10px;" data-act="shifts-nav" data-delta="-14">← −14 дн</button>' +
      '<input type="date" id="owner-shifts-date" class="input mono" style="flex:1 1 124px;width:auto;max-width:100%;min-width:0;padding:5px 8px;font-size:12px;text-align:center;" value="' + esc(sh.dateFrom) + '">' +
      '<button type="button" class="back-btn" style="flex-shrink:0;padding-inline:10px;" data-act="shifts-nav" data-delta="14">+14 дн →</button>' +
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
            '<div class="shift-times booking-datetime" style="gap:8px;margin-bottom:10px;">' +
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
          (canEditMasterNote && ds.data.advice ? '<p class="section-label">Майя · до визита</p>' + renderOffer(ds.data.advice) : '') +
          (c.previous_masters && c.previous_masters.length
            ? '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-bottom:12px;">Предыдущие мастера: ' + esc(c.previous_masters.join(', ')) + '</div>'
            : '') +
          (rec.atmosphere === 'quiet'
            ? '<div class="dossier-atmo-banner is-quiet">' +
              '<span class="dossier-atmo-tag mono">В тишине</span>' +
              '<span>Гость выбрал визит в тишине — только уточните детали стрижки в начале.</span>' +
              '</div>'
            : (rec.atmosphere === 'talk'
                ? '<div class="dossier-atmo-banner is-talk">' +
                  '<span class="dossier-atmo-tag mono">К беседе</span>' +
                  '<span>Гость открыт к диалогу во время визита.</span>' +
                  '</div>'
                : '')) +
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
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;">' +
        '<div style="min-width:0;"><div class="eyebrow">Изменение смены</div><div style="font-weight:600;font-size:16px;margin-top:3px;overflow-wrap:anywhere;">' + esc(ed.master_name) + ' · ' + esc(fmtDateHuman(ed.date)) + '</div></div>' +
        '<button type="button" class="back-btn" style="flex-shrink:0;" data-act="close-shift">✕</button>' +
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
          ? '<div class="shift-times">' +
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
      const canMarkOrigin = Boolean(state.me && ['master', 'admin', 'owner'].includes(state.me.role));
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
              '<button type="button" class="btn ' + (picked ? 'btn-primary' : 'btn-surface') + ' sbook-svc-btn" style="justify-content:space-between;padding:10px 12px;border-radius:14px;text-align:left;text-transform:none;letter-spacing:0;" data-act="sbook-svc" data-svcid="' + esc(svc.id) + '">' +
              '<span class="booking-service-name">' + (picked ? '✓ ' : '') + esc(svc.title) + '</span>' +
              '<span class="mono" style="font-size:11px;flex-shrink:0;">' + esc(svc.duration_min) + 'м · ' + esc(fmtRub(svc.price_min)) + '</span>' +
              '</button>'
            );
          }).join('') +
          '</div>';

      return (
        '<div class="modal-backdrop" data-act="close-sbook-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;">' +
        '<div style="min-width:0;"><p class="eyebrow">Журнал YClients · Филиал 503759</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Новая запись в график</h3></div>' +
        '<button type="button" class="back-btn" style="flex-shrink:0;" data-act="close-sbook">✕</button>' +
        '</div>' +
        masterRow +
        '<div class="shift-times booking-datetime">' +
        '<div><label class="field-label" for="sbook-date-inp">Дата</label><input id="sbook-date-inp" type="date" class="input mono" value="' + esc(sb.date) + '"></div>' +
        '<div><label class="field-label" for="sbook-time-inp">Время</label><input id="sbook-time-inp" type="time" class="input mono" value="' + esc(sb.time) + '"></div>' +
        '</div>' +
        slotsHTML +
        '<div class="booking-contact">' +
        '<div><label class="field-label" for="sbook-name-inp">Имя клиента</label><input id="sbook-name-inp" type="text" class="input" maxlength="80" placeholder="Имя гостя" value="' + esc(sb.clientName) + '"></div>' +
        '<div><label class="field-label" for="sbook-phone-inp">Телефон</label><input id="sbook-phone-inp" type="tel" class="input mono" maxlength="20" aria-describedby="sbook-client-hint" placeholder="+7 999 000-00-00" value="' + esc(sb.clientPhone) + '"></div>' +
        '</div>' +
        '<div class="booking-contact-hint" role="status" id="sbook-client-hint">' + esc(sb.lookupHint) + '</div>' +
        (canMarkOrigin?'<div id="sbook-origin">'+staffOriginFields(sb)+'</div>':'')+
        '<div style="margin-bottom:10px;"><label class="field-label" for="sbook-comment-inp">Комментарий к записи (необязательно)</label><input id="sbook-comment-inp" type="text" class="input" maxlength="240" placeholder="Пожелания / пометка" value="' + esc(sb.comment) + '"></div>' +
        '<div class="field-label">Услуги (' + esc(sb.selectedServiceIds.length) + (totalMin ? (' · ' + totalMin + ' мин · ' + fmtRub(totalRub)) : '') + ')</div>' +
        svcsHTML +
        (sb.error ? '<div id="sbook-error" class="banner banner-error">' + esc(sb.error) + '</div>' : '') +
        '<button type="button" class="hero-cta-pill" data-act="submit-staff-book" ' + (sb.busy || sb.lookup ? 'disabled' : '') + '>' +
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
          '<div style="min-width:0;overflow-wrap:anywhere;"><div style="font-weight:600;font-size:13px;">' + esc(adm.label || 'Администратор') + '</div>' +
          '<div class="mono" style="font-size:11.5px;color:var(--ink-dim);margin-top:2px;">' + esc(adm.phone || adm.email || '') + ' · ' + esc(fmtRub(adm.shift_rate_rub || 2500)) + '/смена</div></div>' +
          '<button type="button" class="back-btn" style="flex-shrink:0;" data-act="delete-admin-access" data-aid="' + esc(adm.id) + '" ' + (sa.adminBusy ? 'disabled' : '') + '>Удалить</button>' +
          '</div>'
        )).join('')) +
        '<div class="atile">' +
        '<div class="field-label">Добавить / обновить администратора и ставку за выход</div>' +
        '<div style="display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,0.85fr);gap:8px;margin-bottom:8px;">' +
        '<input id="sa-admin-phone-inp" type="tel" class="input mono" placeholder="+7 928 014-43-56" value="' + esc(sa.adminPhoneDraft) + '">' +
        '<input id="sa-admin-rate-inp" type="number" class="input mono" min="0" step="100" placeholder="2500 ₽" value="' + esc(sa.adminRateDraft) + '">' +
        '</div>' +
        '<button type="button" class="btn btn-accent btn-sm btn-full" style="font-weight:700;" data-act="save-admin-access" ' + (sa.adminBusy ? 'disabled' : '') + '>' + (sa.adminBusy ? 'Сохраняем…' : 'Сохранить администратора') + '</button>' +
        '</div>';

      return (
        '<div class="modal-backdrop" data-act="close-staff-access-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;">' +
        '<div style="min-width:0;"><p class="eyebrow">Роли сотрудников · Яндекс ID и Telegram</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Доступ мастеров и админа</h3></div>' +
        '<button type="button" class="back-btn" style="flex-shrink:0;" data-act="close-staff-access">✕</button>' +
        '</div>' +
        '<p style="font-size:12px;color:var(--ink-dim);margin:0 0 12px;line-height:1.45;">Сотрудник автоматически получает свой кабинет при входе через <strong>Яндекс ID</strong> или <strong>Telegram</strong> по номеру телефона.</p>' +
        (sa.loading
          ? '<div class="state-box"><p class="state-title">Загружаем карточки сотрудников…</p></div>'
          : (sa.items || []).map((m) => {
              const isEd = Number(sa.editingSid) === Number(m.staff_id);
              return (
                '<div class="atile">' +
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
                '<div style="min-width:0;overflow-wrap:anywhere;"><div style="font-weight:600;">' + esc(m.name) + '</div>' +
                '<div class="mono" style="font-size:11px;color:var(--ink-dim);margin-top:2px;">' +
                esc(m.phone_masked || 'Телефон не задан') + (m.email ? (' · ' + esc(m.email)) : '') +
                '</div></div>' +
                '<button type="button" class="back-btn" style="flex-shrink:0;" data-act="edit-staff-access" data-sid="' + esc(m.staff_id) + '">' + (isEd ? 'Скрыть' : 'Изменить') + '</button>' +
                '</div>' +
                (isEd
                  ? '<div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line);">' +
                    '<div class="booking-contact" style="gap:8px;margin-bottom:8px;">' +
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
        '<div><p class="eyebrow">Мужская Эстетика · Ставрополь</p><h3 style="margin:3px 0 0;font-size:18px;font-weight:600;">Контакты салона</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<a class="contact-row" href="tel:+79624476747">' +
        '<span class="contact-icon-circle">' + navIconSVG('phone') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">+7 (962) 447-67-47</div><div style="font-size:11.5px;color:var(--ink-dim);">Позвонить · ежедневно 10:00–21:00</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://t.me/+79624476747" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('telegram') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">Telegram салона</div><div style="font-size:11.5px;color:var(--ink-dim);">Написать администратору · +7 962 447-67-47</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://wa.me/79624476747" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('whatsapp') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">WhatsApp салона</div><div style="font-size:11.5px;color:var(--ink-dim);">+7 962 447-67-47</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://yandex.ru/maps/org/cuts_shaves/20695024342/" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('maps') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">Яндекс Карты · Лермонтова, 343</div><div style="font-size:11.5px;color:var(--ink-dim);">Маршрут и отзывы</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://2gis.ru/stavropol/geo/70000001038177627" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('2gis') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">2ГИС · Лермонтова, 343</div><div style="font-size:11.5px;color:var(--ink-dim);">Построить маршрут в 2ГИС</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="https://vk.com/malesthetic" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('vk') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">ВКонтакте</div><div style="font-size:11.5px;color:var(--ink-dim);">vk.com/malesthetic</div></div>' +
        '<span class="master-arrow">' + navIconSVG('arrow') + '</span>' +
        '</a>' +
        '<a class="contact-row" href="' + esc(MAIN_SITE_URL) + '" target="_blank" rel="noopener noreferrer external">' +
        '<span class="contact-icon-circle">' + navIconSVG('globe') + '</span>' +
        '<div style="flex:1;min-width:0;"><div style="font-weight:600;">malesthetic.pro</div><div style="font-size:11.5px;color:var(--ink-dim);">Открыть сайт салона в браузере</div></div>' +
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
        '<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:10px 0 12px;">' +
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

    if (state.modal.type === 'haircut') return state.me?.role==='guest' ? haircutSheet(state.modal) : '';
    if (state.modal.type === 'ad-results') return mayUseWorkChat()&&financial?perfRender(state.modal):'';
    if (state.modal.type === 'growth') return mayUseWorkChat()?growthRender(state.modal):'';
    if (state.modal.type === 'shop') return renderGift(state.modal);

    if (state.modal.type === 'drag_move_confirm') {
      const dm = state.modal.data || {};
      const fromLabel = (dm.origName ? (dm.origName + ' · ') : '') + (dm.origHHMM || '');
      const toLabel = (dm.targetName ? (dm.targetName + ' · ') : '') + (dm.targetHHMM || '');
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<p class="eyebrow">Перенос записи</p>' +
        '<h3 class="page-title" style="margin-bottom:10px;">Перенести запись?</h3>' +
        '<div class="card-subtle">' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Гость</span><span style="font-weight:600;">' + esc(dm.clientName || 'Гость') + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Дата</span><span class="mono">' + esc(fmtDateHuman(dm.date)) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Было</span><span class="mono">' + esc(fromLabel) + '</span></div>' +
        '<div class="data-row"><span style="color:var(--ink-dim);">Станет</span><span class="mono" style="font-weight:700;">' + esc(toLabel) + '</span></div>' +
        '</div>' +
        (dm.error ? '<div class="banner banner-error">' + esc(dm.error) + '</div>' : '') +
        '<div style="display:flex;gap:8px;margin-top:12px;">' +
        '<button type="button" class="btn btn-surface" style="flex:1;" data-act="close-modal" ' + (dm.busy ? 'disabled' : '') + '>Отмена</button>' +
        '<button type="button" class="btn btn-primary" style="flex:1;" data-act="confirm-grid-drag-move" ' + (dm.busy ? 'disabled' : '') + '>' +
        (dm.busy ? 'Переносим…' : 'Перенести') +
        '</button>' +
        '</div></div></div>'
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
        renderAppearancePicker() +
        previewButton(true) +
        '<div style="display:flex;flex-direction:column;gap:8px;margin:12px 0;">' +
        (giftStaff()?giftButton('offer-scan','Проверить QR приглашения')+giftButton('staff','Погасить сертификат'):visitPass(me.visit_offer)) +
        giftButton('mine','Мои сертификаты') +
        (me.role==='guest'?'<button type="button" class="btn btn-surface btn-full" data-act="haircut-open" aria-haspopup="dialog">Напоминание о стрижке</button>':'') +
        (apkUpdateAvailable ? apkUpdateLink('Обновить до ' + ANDROID_RELEASE.version) : '') +
        (!me.phone_linked ? '<button type="button" class="btn btn-accent btn-full" data-act="open-link-phone">Подтвердить номер телефона</button>' : '') +
        (me.role==='guest' ?
          '<button type="button" class="btn btn-surface btn-full" data-act="device-toggle">'+
          (me.device_lock?.enabled?'Отключить защиту входа':'Защитить вход на устройстве')+'</button>' :
          '<button type="button" class="btn btn-surface btn-full" data-act="device-close">Заблокировать кабинет</button>') +
        '<button type="button" class="btn btn-surface btn-full" data-act="privacy-open">Согласия</button>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="card">Профиль и сертификаты</button>' +
        '<button type="button" class="btn btn-surface btn-full" data-act="open-friends">Приведи друга · −15%</button>' +
        (isAdmin
          ? '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="schedule">Сетка записей YClients</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="salary">Личная зарплата</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="shifts">Смены мастеров</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="notifications">Настройки уведомлений</button>'
          : '') +
        (isStaffOrOwner
          ? '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="schedule">Рабочий график YClients</button>' +
            '<button type="button" class="btn btn-surface btn-full" data-act="modal-go-tab" data-tab="notifications">Настройки уведомлений</button>'
          : '') +
        '</div>' +
        '<div style="display:flex;gap:8px;margin-top:10px;">' +
        '<button type="button" class="btn btn-outline" style="flex:1;" data-act="close-modal">Закрыть</button>' +
        '<button type="button" class="btn btn-danger" style="flex:1;" data-act="confirm-logout">Выйти</button>' +
        '</div></div></div>'
      );
    }

    if (state.modal.type === 'loyalty-care') {
      const cd = state.card.data || {};
      const bal = Math.max(0, Math.round(Number((cd.loyalty && cd.loyalty.balance) || 0)));
      const rate = Number((cd.loyalty && cd.loyalty.rate_pct) || 5);
      const careItems = getCareBonusCatalog();
      const unlocked = careItems.filter((c) => bal >= c.price);
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:10px;">' +
        '<div style="min-width:0;">' +
        '<p class="eyebrow">Бонусная программа · Кэшбэк ' + esc(rate) + '%</p>' +
        '<h3 style="margin:3px 0 0;font-size:19px;font-weight:600;">На что потратить баллы</h3>' +
        '</div>' +
        '<button type="button" class="back-btn" data-act="close-modal">✕</button>' +
        '</div>' +
        '<div class="loyalty-modal-balance">' +
        '<div>' +
        '<div class="eyebrow">Ваш баланс</div>' +
        '<div class="loyalty-modal-pts">' + esc(bal) + ' <span>баллов</span></div>' +
        '</div>' +
        '<span class="svc-points-pill is-ready">1 балл = 1 ₽</span>' +
        '</div>' +
        '<div class="loyalty-rule-callout">' +
        '<span class="loyalty-rule-dot" aria-hidden="true"></span>' +
        '<span>Важно: за один раз бонусами можно оплатить только <strong>одну уходовую процедуру</strong>.</span>' +
        '</div>' +
        '<p style="font-size:13px;color:var(--ink-dim);margin:0 0 12px;line-height:1.5;">' +
        'Баллами можно полностью оплатить любую доступную процедуру из блока услуг <strong>«Уход»</strong>:' +
        '</p>' +
        '<div class="loyalty-modal-list">' +
        careItems.map((item) => {
          const ready = bal >= item.price;
          const diff = Math.max(0, item.price - bal);
          return (
            '<div class="loyalty-modal-row' + (ready ? ' is-ready' : '') + '">' +
            '<div style="min-width:0;">' +
            '<div class="loyalty-modal-row-title">' + esc(item.title) + '</div>' +
            '<div class="mono" style="font-size:11px;color:var(--ink-dim);">Стоимость: ' + esc(item.price) + ' баллов (' + esc(fmtRub(item.price)) + ')</div>' +
            '</div>' +
            '<span class="svc-points-pill' + (ready ? ' is-ready' : '') + '">' +
            (ready ? 'Доступно' : ('Ещё ' + diff + ' Б')) +
            '</span>' +
            '</div>'
          );
        }).join('') +
        '</div>' +
        '<div style="display:flex;gap:8px;margin-top:14px;">' +
        '<button type="button" class="hero-cta-pill" data-act="start-care-booking">' +
        '<span>' + (unlocked.length ? 'Записаться на «Уход» за баллы' : 'Открыть раздел «Уход»') + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>' +
        '</div>' +
        '</div></div>'
      );
    }

    if (state.modal.type === 'push-onboard') {
      const mp = state.masterPush;
      const isGuest = !state.me || state.me.role === 'guest';
      const afterBook = state.modal.reason === 'booked';
      const title = isGuest
        ? (afterBook ? 'Напомним о вашей записи' : 'Включить уведомления о визите?')
        : 'Включить рабочие уведомления?';
      const desc = isGuest
        ? 'Пришлём напоминание перед визитом на экран телефона и сообщим, если освободится удобное время. Без рекламного спама.'
        : 'Мгновенно сообщим о новых записях, переносах и отменах в графике YCLIENTS на этот телефон.';
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet push-onboard-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div class="push-onboard-icon" aria-hidden="true">' + navIconSVG('bell') + '</div>' +
        '<p class="eyebrow" style="text-align:center;">Мужская Эстетика · Уведомления</p>' +
        '<h3 class="push-onboard-title">' + esc(title) + '</h3>' +
        '<p class="push-onboard-desc">' + esc(desc) + '</p>' +
        (mp.error ? '<div class="banner banner-error" style="margin-bottom:10px;">' + esc(mp.error) + '</div>' : '') +
        '<button type="button" class="hero-cta-pill" data-act="push-onboard-enable" ' + (mp.busy ? 'disabled' : '') + '>' +
        '<span>' + (mp.busy ? 'Подключаем…' : 'Включить уведомления') + '</span>' +
        '<span class="hero-cta-arrow">' + navIconSVG('arrow') + '</span>' +
        '</button>' +
        '<button type="button" class="btn btn-surface btn-full" style="margin-top:8px;" data-act="push-onboard-later" ' + (mp.busy ? 'disabled' : '') + '>Позже</button>' +
        '</div></div>'
      );
    }

    if (state.modal.type === 'inbox') {
      const ib = state.inbox || { items: [], loading: false };
      let bodyHTML = '';
      if (ib.loading && !ib.items.length) {
        bodyHTML = '<div class="state-box"><p class="state-title">Загружаем уведомления…</p></div>';
      } else if (!ib.items.length) {
        bodyHTML =
          '<div class="state-box">' +
          '<p class="state-title">Уведомлений пока нет</p>' +
          '<p class="state-desc">Все входящие уведомления о записях, переносах, подсказках и напоминаниях будут храниться здесь.</p>' +
          '</div>';
      } else {
        bodyHTML = '<div class="inbox-list">' + ib.items.map((it) => {
          const dt = String(it.created_msk || '');
          const shortDt = dt.length >= 16 ? (dt.slice(8, 10) + '.' + dt.slice(5, 7) + ' · ' + dt.slice(11, 16)) : dt;
          return (
            '<button type="button" class="inbox-item' + (!it.is_read ? ' is-unread' : '') + '" data-act="inbox-go" data-url="' + esc(it.url || '/app/') + '">' +
            '<div class="inbox-item-head">' +
            '<span class="inbox-item-title">' + (!it.is_read ? '<span class="inbox-dot" aria-hidden="true"></span>' : '') + esc(it.title || 'Уведомление') + '</span>' +
            '<span class="inbox-item-time mono">' + esc(shortDt) + '</span>' +
            '</div>' +
            (it.body ? '<div class="inbox-item-body">' + esc(it.body) + '</div>' : '') +
            '</button>'
          );
        }).join('') + '</div>';
      }
      return (
        '<div class="modal-backdrop" data-act="close-modal-bg">' +
        '<div class="modal-sheet inbox-sheet">' +
        '<div class="sheet-handle"></div>' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">' +
        '<div><p class="eyebrow" style="margin-bottom:2px;">Мужская Эстетика</p><h3 style="margin:0;font-size:18px;font-weight:700;">Уведомления</h3></div>' +
        '<button type="button" class="back-btn" data-act="close-modal">Закрыть</button>' +
        '</div>' +
        bodyHTML +
        '</div></div>'
      );
    }

    return '';
  }

  // ═══════════════════════════════════════════════════════════════════════════
  //  ОСНОВНОЙ РЕНДЕР ЕДИНОЙ ОБОЛОЧКИ И НИЖНЕЙ ПАНЕЛИ ОТ КРАЯ ДО КРАЯ
  // ═══════════════════════════════════════════════════════════════════════════

  // Account balances live only in the authenticated view. They never go to chat or storage.
  let balancePanel = null;
  const balanceServices = [
    {id:'beget', name:'Beget', detail:'Сайт', currency:'RUB', url:'https://cp.beget.com/pay'},
    {id:'timeweb', name:'Timeweb', detail:'Сервер MAYA', currency:'RUB', url:'https://timeweb.cloud/my/finances/services'},
    {id:'gemini', name:'Gemini', detail:'Общий счёт Google', currency:'USD', url:'https://aistudio.google.com/billing'}
  ];
  function canViewServiceBalances() {
    return canManageAccess() && mayUseWorkChat() && !guestPreview;
  }
  function balancePanelLive(p) {
    return p && p===balancePanel && state.activeTab==='expenses' && state.authStatus==='authed' &&
      canViewServiceBalances() && !lockedAway && p.viewer===state.me && financial && financial===p.access;
  }
  function clearServiceBalances() {
    balancePanel=null;
    document.querySelectorAll('.service-balances').forEach(el=>el.replaceChildren());
  }
  function balanceMoney(value,currency) {
    if (typeof value!=='string' || !/^-?\d+(?:\.\d+)?$/.test(value) || !Number.isFinite(Number(value))) return null;
    return Number(value).toLocaleString('ru-RU',{style:'currency',currency,minimumFractionDigits:2,maximumFractionDigits:2});
  }
  function balanceItem(p,service) {
    return p?.data?.items.find(it=>it?.id===service.id && it.currency===service.currency);
  }
  function canEditServiceBalance(p,item) {
    return !!item && !p.error && (item.editable ?? ['manual','missing'].includes(item.source));
  }
  async function loadServiceBalances(update) {
    if (!canViewServiceBalances() || !financial || lockedAway || state.activeTab!=='expenses' ||
        state.authStatus!=='authed' || balancePanel?.busy) return;
    const p=balancePanel={viewer:state.me,access:financial,busy:true,data:balancePanel?.data || null};
    render();
    try {
      let response;
      try {
        response=update ? await growthCall('service_balance_confirm',update) : await growthCall('service_balances');
      } catch(err) {
        if (!balancePanelLive(p) || !update || err.status!==409) throw err;
        // A more recent amount was saved elsewhere. Never retry a write with the new timestamp.
        p.data=null;
        response=await growthCall('service_balances');
        p.notice='Остаток уже изменился. Показываю свежие данные. Ваш ввод не сохранён.';
      }
      if (!balancePanelLive(p)) return;
      if (!Array.isArray(response?.balances?.items)) throw Error('balances');
      p.data=response.balances;
      if (update && !p.notice) p.notice='Остаток сохранён.';
    } catch(err) {
      if (!balancePanelLive(p)) return;
      if ([401,403,423].includes(err.status)) p.data=null;
      p.error=update?'Не удалось подтвердить сохранение. Обновите данные.':
        p.data?'Не удалось обновить данные. Видны предыдущие значения.':'Не удалось загрузить остатки. Попробуйте ещё раз.';
    } finally {
      p.busy=false;
      if (balancePanelLive(p)) render();
    }
  }
  function balanceAction(btn,act) {
    const p=balancePanel;
    if (!balancePanelLive(p) || p.busy || !btn.closest('#me-page-active #owner-expenses')) return;
    if (act==='balance-refresh') return loadServiceBalances();
    const id=btn.closest('[data-service]')?.dataset.service;
    const service=balanceServices.find(s=>s.id===id);
    const item=service && balanceItem(p,service);
    if (!canEditServiceBalance(p,item)) return;
    if (act==='balance-edit' || act==='balance-cancel') {
      p.editing=act==='balance-edit'?id:null;
      p.notice=p.draft='';
      render();
      if (p.editing) document.getElementById('balance-amount')?.focus();
      return;
    }
    const input=document.getElementById('balance-amount');
    if (id!==p.editing || !input) return;
    if (act==='balance-sign') {
      p.draft=input.value=input.value.startsWith('-')?input.value.slice(1):'-'+input.value;
      input.focus();
      return;
    }
    if (act!=='balance-save') return;
    const raw=input.value.trim().replace('−','-').replace(',','.');
    if (!/^-?\d{1,8}(?:\.\d{1,2})?$/.test(raw)) {
      input.setAttribute('aria-invalid','true');
      document.getElementById('balance-validation').textContent='Введите сумму до 8 цифр и не более двух знаков после запятой.';
      input.focus();
      return;
    }
    return loadServiceBalances({service:id,amount:raw,previous_at:item.checked_at??null});
  }
  document.addEventListener('input',e=>{
    if (e.target.id==='balance-amount' && balancePanelLive(balancePanel)) {
      balancePanel.draft=e.target.value;
      e.target.removeAttribute('aria-invalid');
      document.getElementById('balance-validation').textContent='';
    }
  });
  function balanceEditor(p,service) {
    return '<div class="balance-editor"><label for="balance-amount">Остаток в '+service.name+' · '+service.currency+'</label>'+
      '<div class="balance-entry"><button type="button" data-act="balance-sign" aria-label="Изменить знак">±</button>'+
      '<input id="balance-amount" type="text" inputmode="decimal" autocomplete="off" maxlength="12" '+
      'aria-describedby="balance-validation" placeholder="0,00" value="'+esc(p.draft)+'"></div>'+
      '<div id="balance-validation" role="alert"></div>'+
      '<div class="balance-actions"><button type="button" data-act="balance-cancel">Отмена</button>'+
      '<button type="button" class="balance-save" data-act="balance-save">Сохранить</button></div></div>';
  }
  function balanceCard(p,service) {
    const it=balanceItem(p,service), value=balanceMoney(it?.amount,service.currency);
    const apiSource=it?.source==='api';
    const time=Number.isSafeInteger(it?.checked_at) && it.checked_at>0 && it.checked_at<1e11 ?
      new Date(it.checked_at*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'})+' МСК':'';
    const source=apiSource?'Автоматически':it?.source==='manual'?'Вручную':'';
    const status=it?.warning?'Сбой автообновления':it?.stale && value!==null?'Данные устарели':'';
    const estimate=service.id==='gemini'?balanceMoney(p?.data?.maya_month_usd,'USD'):null;
    const amount=value??(p?.busy || !p?'…':'Нет данных');
    const disabled=p?.busy?' disabled':'';
    const edit=canEditServiceBalance(p,it) && !p.editing;
    return '<section class="balance-card" data-service="'+service.id+'">'+
      '<div class="balance-line"><div><h2>'+service.name+'</h2><div class="balance-label">'+service.detail+'</div></div>'+
      '<strong data-balance-amount'+(value===null?' class="balance-empty"':'')+'>'+esc(amount)+'</strong></div>'+
      (estimate?'<div class="balance-estimate">Расход MAYA за месяц · оценка <b>'+esc(estimate)+'</b></div>':'')+
      '<div class="balance-meta">'+esc([source,time].filter(Boolean).join(' · ') || (p?.busy || !p?'Сверяю…':'Нет сверки'))+
      (status?'<span>'+status+'</span>':'')+'</div>'+
      (p?.editing===service.id ? balanceEditor(p,service) :
        '<div class="balance-actions">'+
        (edit?'<button type="button" data-act="balance-edit"'+disabled+'>Уточнить остаток</button>':'')+
        '<a href="'+service.url+'" target="_blank" rel="noopener noreferrer" aria-label="Кабинет '+service.name+'">Кабинет ↗</a></div>')+
      '</section>';
  }
  function renderServiceBalances() {
    if (!canViewServiceBalances() || !financial || lockedAway) return '';
    const p=balancePanelLive(balancePanel)?balancePanel:null;
    return '<section id="owner-expenses" class="service-balances" aria-busy="'+(!p || p.busy)+'">'+
      '<div class="balance-line"><h1>Расходы</h1><button type="button" data-act="balance-refresh"'+
        (!p || p.busy || p.editing?' disabled':'')+'>'+(!p || p.busy?'Обновляю…':'Обновить')+'</button></div>'+
      (p?.error?'<p role="alert">'+esc(p.error)+'</p>':p?.notice?'<p role="status">'+esc(p.notice)+'</p>':'')+
      balanceServices.map(s=>balanceCard(p,s)).join('')+'</section>';
  }

  let protection = {};
  function canManageAccess() {
    return state.me && state.me.role === 'owner' && state.me.security_access === true;
  }

  async function loadSecurity(command) {
    if (!canManageAccess() || protection.busy) return;
    const panel = protection, account = state.me;
    const payload = { mode:'security', operation:'view' };
    if (command) Object.assign(payload, {operation:command.op, target:command.id, confirm:true});
    Object.assign(panel,{busy:true, pending:null, error:'', notice:''});
    render();
    try {
      const result = await api('report', payload);
      if (protection !== panel || state.me !== account) return;
      panel.data = result;
      if (command) panel.notice = {revoke:'Сеанс завершён.',block:'Вход в приложение заблокирован.',
        unblock:'Вход снова разрешён. Сотруднику нужно войти заново.'}[command.op];
    } catch (err) {
      panel.error = err.status === 403 ? 'Доступен только кабинет владельца.' : 'Не удалось подтвердить состояние. Обновите список.';
      panel.data = null;
    } finally {
      panel.busy = false;
      if (protection === panel && state.activeTab === 'security' && state.me === account) render();
    }
  }

  function securityAction(button) {
    if (!canManageAccess() || protection.busy) return;
    const op = button.dataset.op;
    if (op === 'refresh') return loadSecurity();
    if (op === 'confirm' && protection.pending) return loadSecurity(protection.pending);
    protection.pending = op === 'back' ? null : {op, id:button.dataset.ref};
    protection.notice = '';
    render();
    const confirm = document.querySelector('.secure-confirm');
    if (confirm) confirm.scrollIntoView({block:'nearest'});
  }

  function renderSecurity() {
    const p = protection, data = p.data;
    if (!canManageAccess()) return '';
    const button = (op,label,ref='') => '<button type="button" data-act="secure" data-op="'+op+'" data-ref="'+esc(ref)+'"'+
      (p.busy?' disabled':'')+'>'+esc(label)+'</button>';
    const action = (op,id) => {
      const labels = {revoke:'Завершить',block:'Закрыть вход',unblock:'Разрешить вход'};
      const prompts = {revoke:'Завершить сеанс на этом устройстве и отключить его уведомления?',
        block:'Завершить все сеансы сотрудника и запретить вход в приложение?',
        unblock:'Разрешить сотруднику снова войти в приложение?'};
      return p.pending && p.pending.op === op && p.pending.id === id ?
        '<div class="secure-confirm">'+prompts[op]+'<div>'+button('back','Отмена')+button('confirm','Подтвердить')+'</div></div>' :
        button(op,labels[op],id);
    };
    let out = '<section class="secure"><div class="secure-top"><h2>Защита</h2>'+
      button('refresh',p.busy?'Проверяю…':'Обновить')+'</div>';
    if (p.error || p.notice) out+='<p role="status">'+esc(p.error||p.notice)+'</p>';
    if (!data) return out+'</section>';
    const msk = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'});
    const when = raw => {
      if (!raw) return 'Нет данных';
      const s = String(raw);
      const ms = typeof raw==='number' ? raw*1000 : /Z$|[+-]\d\d:\d\d$/.test(s) ? Date.parse(s) : Date.parse(s+'Z')-data.time_offset*60000;
      return Number.isFinite(ms)?msk.format(ms):'—';
    };
    const name = row => (STAFF_CATALOG.find(x=>x.id===Number(row.sid))||{}).name ||
      ((ROLE_TITLES[row.role]||'Сотрудник')+(row.actor?' · '+row.actor.slice(0,5):''));
    const line = (title,meta,after='') => '<div class="secure-line"><div><b>'+esc(title)+'</b><small>'+esc(meta)+'</small></div>'+after+'</div>';
    const group = (title,content,open=false) => '<details'+(open?' open':'')+'><summary>'+esc(title)+'</summary>'+content+'</details>';
    const h=data.health||{}, recent=h.backup && h.checked-h.backup < 8*3600;
    out+='<div class="secure-stats"><span class="secure-light '+(recent?'ok':'')+'"></span><div><b>'+
      (recent?'Базы сохранены':'Проверить резервную копию')+'</b><small>'+esc(when(h.backup))+' · МСК</small></div></div>';
    out+='<h3>Сеансы сотрудников · '+data.devices.length+'</h3><div class="secure-list">';
    for (const d of data.devices) {
      out+=line(name(d),d.platform+' · '+when(d.last),d.current?'<span class="secure-here">Вы здесь</span>':action('revoke',d.ref));
    }
    out+='</div>';
    const blocked = new Set(data.blocks.map(d=>d.actor));
    const staff = new Map();
    for (const d of [...data.directory,...data.devices]) {
      if (d.role!=='owner' && !d.current && !blocked.has(d.actor)) staff.set(d.actor,d);
    }
    const pane = data.blocks.map(d=>line(name(d),'Вход закрыт', action('unblock',d.actor))).join('')+
      [...staff.values()].map(d=>line(name(d),'Вход разрешён',action('block',d.actor))).join('');
    out+=group('Доступ к приложению',pane+'<p>Отдельные доступы к Telegram и YCLIENTS меняются в этих сервисах.</p>',p.pending && p.pending.op!=='revoke');
    const events = {growth:'Коммуникации',login:'Новый вход',seen:'Сеанс подтверждён',create:'Создание записи',move:'Перенос записи',cancel:'Отмена записи',
      lookup:'Поиск по номеру',shift:'Изменение смены',revoke:'Завершение сеанса',block:'Блокировка',unblock:'Возврат доступа'};
    const details = value => String(value||'').replace(/^\d{5,}(?= |$)/,n=>name({sid:n}));
    out+=group('Действия сотрудников',data.events.map(e=>line(name(e)+' · '+(events[e.kind]||'Действие'),
      [when(e.stamp),details(e.info)].filter(Boolean).join(' · '))).join('')||'<p>Событий пока нет.</p>');
    out+=group('Действия Майи',data.tools.map(e=>line(e.tool,when(e.ts)+' · '+(e.allowed?'Разрешено':'Отклонено'))).join('')||'<p>Событий пока нет.</p>');
    out+=group('Входы на сервер',h.checked?line('Отказы SSH за сутки',h.failures+' · за последний час '+h.hourly)+
      line('Входы по паролю за сутки',String(h.password_logins))+'<p>Проверено '+esc(when(h.checked))+' МСК</p>':'<p>Статистика временно недоступна.</p>');
    return out+'<p>Время московское. В списке указана последняя активность сеанса.</p></section>';
  }

  function workspaceItems(role) {
    return role === 'owner'
        ? [
            { id: 'schedule', icon: 'calendar', label: OWNER_SCHEDULE_LABEL },
            { id: 'overview', icon: 'chart', label: 'Обзор' },
            ...(canViewServiceBalances() ? [{ id:'expenses', icon:'card', label:'Расходы' }] : []),
            ...(canManageAccess() ? [{ id:'security', icon:'shield', label:'Защита' }] : []),
            { id: 'salaries', icon: 'ruble', label: 'Зарплаты' },
            { id: 'shifts', icon: 'clock', label: 'Смены' },
            { id: 'notifications', icon: 'bell', label: 'Push' },
          ]
        : (role === 'admin'
            ? [
                { id: 'schedule', label: 'График' },
                { id: 'salary', label: 'Зарплата' },
                { id: 'shifts', label: 'Смены' },
                { id: 'notifications', label: 'Push' },
              ]
            : [
                { id: 'schedule', label: 'График YClients' },
                { id: 'salary', label: 'Зарплата' },
                { id: 'notifications', label: 'Push' },
              ]);
  }

  // The chat also handles tools outside the owner's original workspace.
  function ceoTools() {
    return workspaceItems('owner').concat([
      {id:'directory', label:'База гостей', icon:'user'},
      {id:'communications', label:'Коммуникации', icon:'chat'},
      {id:'performance', label:perfTitle, icon:'chart'}
    ]);
  }

  function renderCeoWorkspace() {
    const buttons = workspaceItems('owner').map(({id,icon,label}) =>
      '<button type="button" data-act="ceo-tool" data-tool="'+id+'"><span aria-hidden="true">'+
        navIconSVG(icon)+'</span><span>'+esc(label)+'</span></button>');
    return '<p>Кабинет руководителя</p><div class="maya-workspace">'+buttons.join('')+'</div>';
  }


  function renderWorkspaceSubbar(role, activeView) {
    if (!WORKSPACE_VIEWS.includes(activeView)) return '';
    // В графике руководителя сразу показываем дату, без второго ряда навигации.
    if (role === 'owner' && activeView === 'schedule') return '';
    const items = workspaceItems(role);
    let out = '<div class="workspace-subbar' + (role === 'admin' ? ' admin-subbar' : '') + '">';
    for (const it of items) {
      const current = it.id === activeView;
      out +=
        '<button type="button" class="workspace-pill' + (current ? ' active' : '') + '"' +
        (current ? ' aria-current="page"' : '') + ' data-act="go-tab" data-tab="' + esc(it.id) + '">' +
        esc(it.label) +
        '</button>';
    }
    out += '</div>';
    return out;
  }

  function showHomeFloats() {
    return state.activeTab === 'book' &&
      !state.booking.wizardOpen &&
      state.booking.step === 1 &&
      !state.booking.rescheduleRecord;
  }

  // Кнопка остаётся на месте, пока страницы перелистываются под ней.
  function renderWorkSwitch(role) {
    const selected = state.activeTab === 'schedule';
    if (!ROLE_ALLOWED_VIEWS[role]?.includes('schedule') || (!selected && !showHomeFloats())) return '';
    return '<button type="button" class="work-switch-pill" data-tab="schedule" aria-pressed="' + selected + '"' +
      (selected && role === 'owner' ? ' aria-current="page"' : '') +
      (selected ? ' disabled' : ' data-act="go-tab"') + '>' +
      navIconSVG('switch') +
      '<span>' + (role === 'owner' ? OWNER_SCHEDULE_LABEL : 'График и ЗП') + '</span></button>';
  }

  function renderAuthedPaneInner() {
    const me = state.me;
    const role = me.role;
    const isChat = state.activeTab === 'chat';
    const isSchedule = state.activeTab === 'schedule';
    const isWorkspace = WORKSPACE_VIEWS.includes(state.activeTab);

    if (isChat) {
      return renderGuestChatTab();
    }

    let mainInner = '';
    if (state.activeTab === 'book') mainInner = renderUnifiedHomeTab();
    else if (state.activeTab === 'records') mainInner = renderRecordsTab();
    else if (state.activeTab === 'card') mainInner = renderGuestCardTab();
    else if (state.activeTab === 'schedule') mainInner = renderMasterScheduleTab();
    else if (state.activeTab === 'salary') mainInner = renderMasterSalaryTab();
    else if (state.activeTab === 'notifications') mainInner = renderMasterNotificationsTab();
    else if (state.activeTab === 'overview') mainInner = renderOwnerOverviewTab();
    else if (state.activeTab === 'expenses') mainInner = renderServiceBalances();
    else if (state.activeTab === 'salaries') mainInner = renderOwnerSalariesTab();
    else if (state.activeTab === 'shifts') mainInner = renderOwnerShiftsTab();
    else if (state.activeTab === 'security') mainInner = renderSecurity();
    else mainInner = renderUnifiedHomeTab();

    if (isWorkspace) {
      mainInner = renderWorkspaceSubbar(role, state.activeTab) + mainInner;
    }

    const isHomeMain = showHomeFloats();
    const isGlassPane = !isSchedule;

    return (
      renderTopbar(me, false, isGlassPane) +
      '<main class="screen-scroll' + (isSchedule ? ' tight-pad' : (isHomeMain ? ' home-scroll' : '') + ' glass-edge-scroll') + '">' + mainInner + '</main>' +
      (isGlassPane ? '<div class="bottom-dock-glass" aria-hidden="true"></div>' : '')
    );
  }

  function renderAuthedApp() {
    const shellClasses = [
      'app-shell',
      state.keyboardOpen ? 'kbd-open' : '',
      state.navShrunk ? 'nav-shrunk' : '',
    ].filter(Boolean).join(' ');

    return (
      '<div class="' + shellClasses + '">' +
      '<div id="me-page-stage" class="page-stage">' +
      '<div id="me-page-active" class="page-pane page-active-pane">' +
      renderAuthedPaneInner() +
      '</div>' +
      '</div>' +
      renderWorkSwitch(state.me.role) +
      '<div id="me-bottom-dock-slot"></div>' +
      '<div id="me-modal-slot">' + renderModalLayer() + '</div>' +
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
    navLiquid.resize?.disconnect();
    if (window.ResizeObserver) {
      navLiquid.resize = new ResizeObserver(() => {
        const i = navLiquid.activeIdx;
        if (i >= 0 && !navLiquid.rafId && navLiquid.trackEl.clientWidth) paintLiquidNavFrame(i,i,0,0);
      });
      navLiquid.resize.observe(navLiquid.trackEl);
    }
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
    // Рабочие разделы отмечаются в своей панели, без дублирования в нижнем меню.
    const targetIdx = tabs.findIndex((t) => t.id === state.activeTab);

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

    navLiquid.trackEl.hidden = navLiquid.rimEl.hidden = targetIdx < 0;
    for (let i = 0; i < navLiquid.tabEls.length; i++) {
      const tab = navLiquid.tabEls[i];
      tab.classList.toggle('active', i === targetIdx);
      if (i === targetIdx) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
      if (targetIdx < 0) tab.style.removeProperty('color');
    }

    // Не продолжать движение индикатора под скрытой панелью или из позиции -1.
    if (targetIdx < 0 || navLiquid.activeIdx < 0) {
      if (navLiquid.rafId) cancelAnimationFrame(navLiquid.rafId);
      navLiquid.rafId = 0;
      navLiquid.activeIdx = targetIdx;
      if (targetIdx >= 0) paintLiquidNavFrame(targetIdx, targetIdx, 0, 0);
      return;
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

      const jump = Math.max(1, Math.min(3, Math.round(Math.abs(targetIdx - fromH))));
      const D = Math.round(540 + (jump - 1) * 60);
      const LAG = Math.round(130 + (jump - 1) * 20);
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

  function currentViewSlideOrder() {
    if (!state.standalone || state.oauthReturnStatus || state.authStatus !== 'authed' || !state.me) {
      return null;
    }
    const tab = state.activeTab || 'book';
    if (tab === 'book') {
      if (state.booking.wizardOpen || state.booking.step > 1 || state.booking.rescheduleRecord) {
        return 0.1 * Math.max(1, Math.min(4, Number(state.booking.step) || 1));
      }
      return 0;
    }
    if (tab === 'chat') return 1;
    if (tab === 'records') return 2;
    if (tab === 'card') return 3;
    if (tab === 'schedule') return 3.1;
    if (tab === 'overview') return 3.2;
    if (tab === 'expenses') return 3.25;
    if (tab === 'salary' || tab === 'salaries') return 3.3;
    if (tab === 'shifts') return 3.4;
    if (tab === 'notifications') return 3.5;
    return 0;
  }

  let lastSlideOrder = null;
  const pageSlide = {
    running: false,
    outgoingEl: null,
    activeEl: null,
    rafId: 0,
    timerId: 0,
  };

  function cleanupPageSlide() {
    if (pageSlide.timerId) {
      clearTimeout(pageSlide.timerId);
      pageSlide.timerId = 0;
    }
    if (pageSlide.rafId) {
      cancelAnimationFrame(pageSlide.rafId);
      pageSlide.rafId = 0;
    }
    if (pageSlide.outgoingEl && pageSlide.outgoingEl.parentNode) {
      pageSlide.outgoingEl.parentNode.removeChild(pageSlide.outgoingEl);
    }
    if (pageSlide.activeEl) {
      pageSlide.activeEl.style.transform = '';
      pageSlide.activeEl.style.webkitTransform = '';
      pageSlide.activeEl.classList.remove('is-sliding');
    }
    pageSlide.outgoingEl = null;
    pageSlide.activeEl = null;
    pageSlide.running = false;
  }

  function clonePaneForOutgoingSlide(srcPane) {
    if (!srcPane) return null;
    const clone = srcPane.cloneNode(true);
    clone.removeAttribute('id');
    clone.classList.remove('page-active-pane', 'is-sliding');
    clone.classList.add('page-outgoing-pane');
    clone.setAttribute('aria-hidden', 'true');
    clone.setAttribute('inert', '');
    const shell = srcPane.closest('.app-shell');
    if (shell?.classList.contains('maya-open') && srcPane.querySelector('#club-chat-messages')) {
      // The next tab owns the shell. Keep the previous chat's layout on the copy.
      clone.classList.add('maya-open');
      clone.classList.toggle('kbd-open', shell.classList.contains('kbd-open'));
    }
    // Keep SVG paint references local without duplicating IDs of live controls.
    for (const node of clone.querySelectorAll('[id]')) {
      if (node.closest('.maya-spark defs')) node.id = 'slide-' + node.id;
      else node.removeAttribute('id');
    }
    for (const part of clone.querySelectorAll('.maya-spark [fill^="url(#"]')) {
      part.setAttribute('fill', part.getAttribute('fill').replace('url(#', 'url(#slide-'));
    }
    const scrollSel = '.screen-scroll, .chat-messages, .chat-input, .yc-grid-scroll, .date-strip, .chip-row, .workspace-subbar, .seg-tabs';
    const offsets = Array.from(srcPane.querySelectorAll(scrollSel), el => [el.scrollLeft, el.scrollTop]);
    return { pane: clone, scrollSel, offsets };
  }

  function startPageSlideTransition(stageEl, incomingPane, outgoing, dir, jumpSteps) {
    if (!stageEl || !incomingPane || !outgoing) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    const outgoingPane = outgoing.pane;
    stageEl.appendChild(outgoingPane);
    // A detached element cannot scroll. Restore offsets after layout, before first paint.
    outgoingPane.querySelectorAll(outgoing.scrollSel).forEach((el, i) => {
      const [left, top] = outgoing.offsets[i];
      if (left) el.scrollLeft = left;
      if (top) el.scrollTop = top;
    });
    incomingPane.classList.add('is-sliding');

    const outSign = dir > 0 ? -1 : 1;
    const inSign = dir > 0 ? 1 : -1;
    const jump = Math.max(1, Math.min(3, Math.round(jumpSteps || 1)));
    // Точное повторение кривой и тайминга жидкого круга нижнего меню (easeLiquidNav: голова D + хвост LAG)
    const D = Math.round(540 + (jump - 1) * 60);
    const LAG = Math.round(130 + (jump - 1) * 20);
    const TAIL_GLIDE = 95;
    const TOTAL = D + LAG + TAIL_GLIDE;

    const applySlidePos = (p) => {
      const outPct = (outSign * p * 103).toFixed(3);
      const inPct = (inSign * (1 - p) * 103).toFixed(3);
      const outTf = 'translate3d(' + outPct + '%, 0, 0)';
      const inTf = 'translate3d(' + inPct + '%, 0, 0)';
      outgoingPane.style.transform = outTf;
      outgoingPane.style.webkitTransform = outTf;
      incomingPane.style.transform = inTf;
      incomingPane.style.webkitTransform = inTf;
    };

    applySlidePos(0);

    pageSlide.running = true;
    pageSlide.outgoingEl = outgoingPane;
    pageSlide.activeEl = incomingPane;

    let t0 = 0;
    const tick = (now) => {
      if (pageSlide.activeEl !== incomingPane) return;
      if (!t0) t0 = now;
      const ms = now - t0;
      const ph = easeLiquidNav(Math.max(0, Math.min(1, ms / D)));
      const pt = easeLiquidNav(Math.max(0, Math.min(1, (ms - LAG) / (D + TAIL_GLIDE))));
      const p = Math.max(0, Math.min(1, 0.28 * ph + 0.72 * pt));
      applySlidePos(p);
      if (ms < TOTAL) {
        pageSlide.rafId = requestAnimationFrame(tick);
      } else {
        cleanupPageSlide();
      }
    };
    pageSlide.rafId = requestAnimationFrame(tick);
    pageSlide.timerId = setTimeout(() => {
      if (pageSlide.activeEl === incomingPane) cleanupPageSlide();
    }, TOTAL + 90);
  }

  function render() {
    if (balancePanel && !balancePanelLive(balancePanel)) clearServiceBalances();
    if (guestPreview && (state.me?.role!=='owner'||state.authStatus!=='authed'||lockedAway||gate)) endGuestPreview();
    if(ceoCard&&!ceoCurrent(ceoCard))ceoClose();
    guardMayaActions();
    if(giftCamera&&!canScanGift(giftCamera.modal))stopGiftCamera();
    window.__clubBusy = Boolean(
      state.booking.submitting ||
      state.card.purchaseBusy ||
      state.chat.sending ||
      state.chat.shiftRequest ||
      mayaRecording ||
      (mayaLiveSession && !mayaLiveSession.closed) ||
      (state.activeTab === 'chat' && Array.isArray(state.chat.aiMessages) && state.chat.aiMessages.some((m) => Boolean(m && (m.directory || (m.yclients_action && !m.yclients_action.done) || (m.push_action && !m.push_action.done))))) ||
      state.dossier.noteSaving ||
      (state.ownerShifts.editor && state.ownerShifts.editor.busy)
    );
    const root = document.getElementById('app');
    if (!root) return;

    const viewKey = currentViewKey();
    const viewChanged = viewKey !== lastViewKey;
    const nextSlideOrder = currentViewSlideOrder();
    const prevSlideOrder = lastSlideOrder;

    if (viewChanged) {
      const reviews = document.querySelector('.reviews-sheet[open]');
      if (reviews) reviews.close();
      state.navShrunk = false;
      state.chatHeaderHidden = false;
      if (chatHeaderIdleTimer) {
        clearTimeout(chatHeaderIdleTimer);
        chatHeaderIdleTimer = null;
      }
      chatLastUserScrollY = null;
    }

    const prevScroller = root.querySelector('.page-active-pane .screen-scroll') || root.querySelector('.screen-scroll');
    const savedScrollTop = prevScroller && !viewChanged ? prevScroller.scrollTop : 0;
    // A late history response may re-render chat while the owner is using the menu.
    const openNav = !viewChanged && inMaya() && !state.modal &&
      root.querySelector('#me-page-active #maya-nav-panel.maya-has-workspace:not([hidden]), #me-page-active #maya-quick-menu:not([hidden])');
    const navScroll = openNav ? openNav.scrollTop : 0;
    const navFocus = openNav ? Array.from(openNav.querySelectorAll('button')).indexOf(document.activeElement) : -1;
    const prevChatBox = document.getElementById('club-chat-messages');
    const savedChatTop = prevChatBox && !viewChanged ? prevChatBox.scrollTop : null;
    const prevYcScroll = root.querySelector('.page-active-pane .yc-grid-scroll') || root.querySelector('.yc-grid-scroll');
    const savedYcLeft = prevYcScroll && !viewChanged ? prevYcScroll.scrollLeft : 0;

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

    const isAuthedShell = Boolean(
      !state.oauthReturnStatus &&
      state.standalone &&
      state.authStatus === 'authed' &&
      state.me
    );

    const toastHTML = state.toast
      ? '<div class="toast ' + (state.toast.error ? 'error' : '') + '" role="status">' + esc(state.toast.text) + '</div>'
      : '';

    const existingActivePane = document.getElementById('me-page-active');
    const existingModalSlot = document.getElementById('me-modal-slot');
    const existingShell = root.querySelector('.app-shell');

    // Быстрое обновление содержимого текущей вкладки без сноса .app-shell, нижнего меню и без обрыва текущей анимации перелистывания!
    if (!viewChanged && isAuthedShell && existingActivePane && existingModalSlot && existingShell) {
      lastViewKey = viewKey;
      lastSlideOrder = nextSlideOrder;
      const expanded = Array.from(existingActivePane.querySelectorAll('.daily-brief details, .before-visit'), el => el.open);

      existingShell.classList.toggle('kbd-open', Boolean(state.keyboardOpen));
      existingShell.classList.toggle('nav-shrunk', Boolean(state.navShrunk));
      existingActivePane.innerHTML = renderAuthedPaneInner();
      const haircutScroll=state.modal?.type==='haircut' && existingModalSlot.querySelector('.haircut-sheet')?.scrollTop;
      existingModalSlot.innerHTML = renderModalLayer();
      if (haircutScroll) {
        const sheet=existingModalSlot.querySelector('.haircut-sheet');
        if (sheet) sheet.scrollTop=haircutScroll;
      }

      let toastWrap = document.getElementById('me-toast-slot');
      if (!toastWrap) {
        toastWrap = document.createElement('div');
        toastWrap.id = 'me-toast-slot';
        root.appendChild(toastWrap);
      }
      toastWrap.innerHTML = toastHTML;

      if (expanded.length) {
        existingActivePane.querySelectorAll('.daily-brief details, .before-visit').forEach((el, i) => {
          if (expanded[i]) el.open = true;
        });
      }
      if (navLiquid.dockEl) {
        navLiquid.dockEl.classList.toggle('is-shrunk', Boolean(state.navShrunk));
      }
    } else {
      let outgoingClone = null;
      const canSlide = Boolean(
        viewChanged &&
        isAuthedShell &&
        prevSlideOrder !== null &&
        nextSlideOrder !== null &&
        prevSlideOrder !== nextSlideOrder &&
        existingActivePane
      );
      if (canSlide) {
        cleanupPageSlide();
        outgoingClone = clonePaneForOutgoingSlide(existingActivePane);
      } else {
        cleanupPageSlide();
      }

      lastViewKey = viewKey;
      lastSlideOrder = nextSlideOrder;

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
      html += '<div id="me-toast-slot">' + toastHTML + '</div>';

      if (navLiquid.dockEl && navLiquid.dockEl.parentNode) {
        navLiquid.dockEl.parentNode.removeChild(navLiquid.dockEl);
      }

      root.innerHTML = html;
      discoverMax();

      const dockSlot = document.getElementById('me-bottom-dock-slot');
      if (dockSlot) {
        syncPersistentBottomDock(dockSlot);
      }

      if (canSlide && outgoingClone) {
        const stageEl = document.getElementById('me-page-stage');
        const nextPaneEl = document.getElementById('me-page-active');
        const dir = nextSlideOrder > prevSlideOrder ? 1 : -1;
        const jumpSteps = Math.max(1, Math.round(Math.abs(nextSlideOrder - prevSlideOrder)));
        startPageSlideTransition(stageEl, nextPaneEl, outgoingClone, dir, jumpSteps);
      }
    }

    // При перерисовке кабинета удерживаем выбранную кнопку в видимой части ряда (устойчиво к slide-трансформации).
    if (isAuthedShell && WORKSPACE_VIEWS.includes(state.activeTab)) {
      const current = root.querySelector('.page-active-pane .workspace-pill.active');
      const bar = current && current.parentElement;
      if (bar) {
        const pad = 20;
        const rightEdge = current.offsetLeft + current.offsetWidth + pad;
        const leftEdge = Math.max(0, current.offsetLeft - pad);
        if (rightEdge > bar.scrollLeft + bar.clientWidth) {
          bar.scrollLeft = rightEdge - bar.clientWidth;
        } else if (leftEdge < bar.scrollLeft) {
          bar.scrollLeft = leftEdge;
        }
      }
    }
    const nextScroller = root.querySelector('.page-active-pane .screen-scroll') || root.querySelector('.screen-scroll');
    if (nextScroller && savedScrollTop > 0) {
      nextScroller.__programmaticScrollUntil = Date.now() + 120;
      nextScroller.scrollTop = savedScrollTop;
      navScrollMemory.lastY.set(nextScroller, savedScrollTop);
    }
    const nextChatBox = document.getElementById('club-chat-messages');
    bindMayaComposer(nextChatBox);
    if (openNav && nextChatBox && ceoAllowed()) {
      const panel = root.querySelector('#me-page-active #' + openNav.id);
      if (panel && (panel.id === 'maya-quick-menu' || !state.chatHeaderHidden)) {
        if (panel.id === 'maya-nav-panel') setMayaNavPanel(true);
        else setMayaMenu(true);
        panel.scrollTop = navScroll;
        panel.querySelectorAll('button')[navFocus]?.focus({preventScroll:true});
      }
    }
    if (nextChatBox) {
      if (savedChatTop !== null && !pendingChatScrollToBottom) {
        nextChatBox.__programmaticScrollUntil = Date.now() + 120;
        nextChatBox.scrollTop = savedChatTop;
      }
      chatLastUserScrollY = nextChatBox.scrollTop;
      mayaJumpState(nextChatBox);
    }
    const nextYcScroll = root.querySelector('.page-active-pane .yc-grid-scroll') || root.querySelector('.yc-grid-scroll');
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

  function setMayaModePanel(open, returnFocus=false) {
    const panel=document.getElementById('maya-mode-panel');
    const trigger=document.getElementById('maya-mode-trigger');
    if(!panel || !trigger)return;
    panel.hidden=!open;
    trigger.setAttribute('aria-expanded',String(open));
    if(open){
      panel.querySelector('[aria-pressed="true"], button')?.focus({preventScroll:true});
    }else if(returnFocus)trigger.focus({preventScroll:true});
  }
  function setMayaNavPanel(open,returnFocus=false) {
    const panel=document.getElementById('maya-nav-panel');
    const trigger=document.getElementById('maya-nav-trigger');
    if(!panel||!trigger)return;
    panel.hidden=!open;
    trigger.setAttribute('aria-expanded',String(open));
    if(open){
      panel.scrollTop=0;
      panel.querySelector('button')?.focus({preventScroll:true});
    }else if(returnFocus)trigger.focus({preventScroll:true});
  }
  document.addEventListener('click',e=>{
    if(!e.target.closest('#maya-mode-panel, #maya-mode-trigger'))setMayaModePanel(false);
    if(!e.target.closest('#maya-nav-panel, #maya-nav-trigger'))setMayaNavPanel(false);
  });
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape')return;
    if(document.querySelector('#maya-mode-panel:not([hidden])')){
      e.preventDefault();setMayaModePanel(false,true);
    }else if(document.querySelector('#maya-nav-panel:not([hidden])')){
      e.preventDefault();setMayaNavPanel(false,true);
    }
  });

  // ─── Делегирование событий интерфейса ─────────────────────────────────────

  document.addEventListener('click', async (e) => {
    const ceoButton=e.target.closest('#ceo-widget [data-ceo-work]');
    if(ceoButton)return ceoClick(ceoButton,'');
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
    if (lockedAway || gate) return;
    if (act==='guest-preview') return showGuestPreview();
    if (act.startsWith('balance-')) return balanceAction(btn,act);
    if (btn.closest('#maya-quick-menu'))setMayaMenu(false);
    if (act.startsWith('haircut-'))return haircutClick(btn,act);
    if (act.startsWith('ceo-'))return ceoClick(btn,act);
    if (act==='maya-nav-toggle'){
      const panel=document.getElementById('maya-nav-panel');
      if(panel&&inMaya())setMayaNavPanel(panel.hidden);
      return;
    }
    if (btn.closest('#maya-nav-panel'))setMayaNavPanel(false,true);
    if (act==='maya-nav-performance'||act.startsWith('perf-'))return perfAction(act,btn);
    if (act==='maya-play'){
      if(inMaya())touchMayaSpark(true);
      return;
    }
    if (act==='maya-mode-toggle') {
      if (mayUseWorkChat() || mayUseShiftChat()){
        touchMayaSpark(true);
        const panel=document.getElementById('maya-mode-panel');
        if(panel)setMayaModePanel(panel.hidden);
      }
      return;
    }
    if (act==='chat-ai-mode' && btn.closest('#maya-mode-panel'))setMayaModePanel(false,true);
    if (act==='maya-quick-menu') {
      const panel = document.getElementById('maya-quick-menu');
      if (panel && inMaya() && (ceoAllowed() || (!mayaBusy() && !state.chat.needsConsent))) {
        if(panel.hidden && ceoAllowed())document.getElementById('club-chat-input')?.blur();
        setMayaMenu(panel.hidden);
      }
      return;
    }
    if (act==='maya-bottom') { scrollChatToBottom(); return; }
    if (act==='maya-prompt') {
      const field=document.getElementById('club-chat-input');
      if (field && inMaya() && !field.disabled && !mayaBusy() && !state.chat.needsConsent) {
        const insert=(field.value.trim()?' ':'')+btn.dataset.text;
        if ((field.value+insert).length>field.maxLength) { showToast('Недостаточно места в сообщении.',true);return; }
        field.value+=insert;
        field.focus({preventScroll:true});
        field.dispatchEvent(new Event('input',{bubbles:true}));
        field.scrollTop=field.scrollHeight;
      }
      return;
    }
    if (['maya-copy','maya-read','maya-edit','maya-delete','maya-clear'].includes(act)){
      await mayaControl(act.slice(5),btn);return;
    }
    if (act==='close-modal'&&giftCamera){stopGiftCamera();return;}
    if (act?.startsWith('growth-')) { await growthAction(act.slice(7),btn); return; }
    if (act?.startsWith('gift-')) { await giftAction(act.slice(5),btn); return; }
    if (act==='device-close' && grant) { lockSession(); return; }
    if (act==='device-toggle' && state.me?.role==='guest') {
      const viewer=state.me, next=!viewer.device_lock.enabled;
      if (await requestUnlock(next?'enable':'disable',viewer.device_lock) && viewer===state.me) {
        viewer.device_lock.enabled=next;
        viewer.device_lock.method=next?(nativeAuthenticator()?'native':'web'):null;
        render();
        showToast(next?'Защита включена. Блокировка через минуту в фоне.':'Защита отключена.');
      }
      return;
    }
    if (act && act.startsWith('privacy-')) { void privacyAction(act.slice(8)); return; }
    if (act === 'commit-slot' || act === 'start-yandex-login' || act === 'start-max-login' || act === 'start-tg-oauth' || act === 'maya-live-open') {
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

    if (act === 'maya-live-open') {
      void openMayaLive();
      return;
    }
    if (act === 'maya-live-mute') {
      if (mayaLiveSession && typeof mayaLiveSession.toggleMute === 'function') {
        mayaLiveSession.toggleMute();
      }
      return;
    }
    if (act === 'maya-live-close') {
      closeMayaLive();
      return;
    }

    if (act === 'start-max-login') {
      void startMaxLogin();
    } else if (act === 'start-yandex-login') {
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
      if (state.loginProvider === 'max' && state.loginNonce) {
        const nonce = state.loginNonce;
        endMaxRequest('');
        void api('poll',{nonce, cancel:true}).catch(()=>{});
        return;
      }
      state.loginNonce = '';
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
    } else if (act === 'open-inbox') {
      openNotificationInbox();
    } else if (act === 'inbox-go') {
      const targetUrl = String(btn.getAttribute('data-url') || '');
      state.modal = null;
      const tabMatch = targetUrl.match(/[?&]tab=([a-z0-9_-]+)/i);
      if (tabMatch && ROLE_ALLOWED_VIEWS[(state.me && state.me.role) || 'guest']?.includes(tabMatch[1])) {
        goTab(tabMatch[1]);
      } else {
        render();
      }
    } else if (act === 'ask-logout') {
      state.modal = { type: 'logout', data: {} };
      render();
    } else if (act === 'confirm-logout') {
      performLogout();
    } else if (act === 'close-modal' || (act === 'close-modal-bg' && e.target === btn)) {
      const prevType = state.modal && state.modal.type;
      if (prevType === 'push-onboard') snoozePushOnboarding();
      stopPhoneLinkWatcher();
      state.modal = null;
      render();
      offerAndroidUpdate();
      if (prevType === 'link_phone') {
        setTimeout(() => { maybeOpenPushOnboarding('entry'); }, 220);
      }
    } else if (act === 'push-onboard-later') {
      snoozePushOnboarding();
      state.modal = null;
      render();
    } else if (act === 'push-onboard-enable') {
      enableMasterPushByClick();
    } else if (act === 'open-loyalty-care') {
      if (!state.card.data && !state.card.loading) loadGuestCard(true);
      state.modal = { type: 'loyalty-care' };
      render();
    } else if (act === 'start-care-booking') {
      state.modal = null;
      state.activeTab = 'book';
      state.booking.serviceCategory = 'care';
      state.booking.wizardOpen = true;
      state.booking.confirmedVisit = null;
      if (!state.booking.masters.length && !state.booking.mastersLoading) {
        loadBookingMasters();
      }
      const usual = findUsualMaster();
      if (usual) {
        selectMasterForBooking(usual.id);
      } else {
        state.booking.step = 1;
        render();
      }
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
      openShopCertCheckout();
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
      if(state.booking.invitation&&state.me?.role==='guest')state.me.invitation=state.booking.invitation;
      state.booking.invitation=null;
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
    } else if (act === 'master-reviews') {
      openMasterReviews(Number(btn.getAttribute('data-mid')));
    } else if (act === 'pick-master') {
      selectMasterForBooking(btn.getAttribute('data-mid'));
    } else if (act === 'reload-services') {
      if (state.booking.selectedMaster) loadServicesForMaster(state.booking.selectedMaster.id);
    } else if (act === 'toggle-multi') {
      state.booking.selectedServiceIds = [];
      state.booking.activeRequestId = '';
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
      state.booking.repeatMode = false;
      state.booking.repeatBaseIds = [];
      state.booking.repeatAddonIds = [];
      state.booking.repeatAddonsOpen = false;
      render();
    } else if (act === 'toggle-repeat-addons') {
      state.booking.repeatAddonsOpen = !state.booking.repeatAddonsOpen;
      render();
    } else if (act === 'toggle-repeat-addon') {
      const sid = Number(btn.getAttribute('data-sid'));
      if (Number.isSafeInteger(sid) && sid > 0 && state.booking.repeatMode) {
        const cur = Array.isArray(state.booking.repeatAddonIds) ? [...state.booking.repeatAddonIds] : [];
        const idx = cur.indexOf(sid);
        if (idx >= 0) cur.splice(idx, 1);
        else cur.push(sid);
        state.booking.repeatAddonIds = cur;
        state.booking.selectedServiceIds = [...(state.booking.repeatBaseIds || []), ...cur];
        state.booking.activeRequestId = '';
        proceedToSlotsStep();
      }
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
    } else if (act === 'confirm-grid-drag-move') {
      if (state.modal && state.modal.type === 'drag_move_confirm' && !state.modal.data.busy) {
        const dm = state.modal.data;
        dm.busy = true;
        dm.error = '';
        render();
        (async () => {
          try {
            const res = await api('schedule', {
              mode: 'staff_move',
              record_id: dm.rid,
              date: dm.date,
              time: dm.targetHHMM,
              target_staff_id: dm.targetSid,
            });
            const newTime = res.time || dm.targetHHMM;
            state.modal = null;
            state.masterSchedule.lastMoved = {
              rid: dm.rid,
              clientName: dm.clientName || 'Гость',
              date: dm.date,
              fromSid: dm.origSid,
              fromName: dm.origName || '',
              fromHHMM: dm.origHHMM,
              toSid: dm.targetSid,
              toName: dm.targetName || '',
              toHHMM: newTime,
              busy: false,
              ts: Date.now(),
            };
            const movedMsg = dm.targetSid !== dm.origSid && dm.targetName
              ? ('Запись перенесена: ' + dm.targetName + ' · ' + newTime)
              : ('Запись перенесена на ' + newTime);
            showToast(movedMsg);
            await loadMasterSchedule();
          } catch (err) {
            if (state.modal && state.modal.type === 'drag_move_confirm') {
              state.modal.data.busy = false;
              state.modal.data.error = (err && err.message) || 'Не удалось перенести запись в YClients.';
              render();
            } else {
              showToast((err && err.message) || 'Не удалось перенести запись в YClients.', true);
            }
          }
        })();
      }
    } else if (act === 'undo-grid-drag-move') {
      const lm = state.masterSchedule.lastMoved;
      if (lm && !lm.busy) {
        lm.busy = true;
        render();
        (async () => {
          try {
            await api('schedule', {
              mode: 'staff_move',
              record_id: lm.rid,
              date: lm.date,
              time: lm.fromHHMM,
              target_staff_id: lm.fromSid,
            });
            state.masterSchedule.lastMoved = null;
            showToast('Запись возвращена на ' + lm.fromHHMM + (lm.fromSid !== lm.toSid && lm.fromName ? (' (' + lm.fromName + ')') : '') + '.');
            await loadMasterSchedule();
          } catch (err) {
            if (state.masterSchedule.lastMoved) state.masterSchedule.lastMoved.busy = false;
            showToast((err && err.message) || 'Не удалось вернуть запись назад.', true);
            render();
          }
        })();
      }
    } else if (act === 'dismiss-undo-move') {
      state.masterSchedule.lastMoved = null;
      render();
    } else if (act === 'book-last') {
      const last = lastRegularVisit();
      if (last && state.activeTab === 'book' && state.booking.wizardOpen && state.booking.step === 1 &&
          String(last.record_id) === btn.getAttribute('data-rid')) startRepeatVisit(last);
    } else if (act === 'repeat-visit') {
      const rid = Number(btn.getAttribute('data-rid'));
      const hist = (state.card.data && state.card.data.history) || [];
      const found = hist.find((x) => Number(x.record_id) === rid);
      if (found) startRepeatVisit(found);
    } else if (act === 'reload-card') {
      loadGuestCard(false);
    } else if (act === 'save-wishes') {
      saveGuestWishes();
    } else if (act === 'set-visit-atmosphere') {
      saveVisitAtmosphere(btn.getAttribute('data-rid'), btn.getAttribute('data-mood'));
    } else if (act === 'purchase-tab') {
      state.card.purchaseTab = btn.getAttribute('data-ptab') || 'cert';
      render();
    } else if (act === 'open-cert-checkout') {
      openShopCertCheckout(btn.getAttribute('data-amount'));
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
      if (state.chat.sending||mayaSheet) return;
      const md = btn.dataset.mode;
      if (md !== 'client' && !(md === 'personal' && mayUseShiftChat()) &&
          !(md === 'staff' && mayUseWorkChat())) return;
      if (state.chat.aiMode !== md) {
        const viewer=state.me;
        if (md==='staff' && (!await requestUnlock('finance',viewer.device_lock) || state.me!==viewer)) return;
        Object.assign(state.chat, {aiMode:md, shiftContext:null, shiftRequest:null, seenAdvice:'',
          aiLoading:false, aiError:'', needsConsent:false});
        state.chat.draft = '';
        state.chat.aiMessages = [];
        state.chat.aiLoadedMode = '';
        state.chat.sendError = '';
        loadAiChatHistory(true);
      }
    } else if (act === 'shift-quick') {
      askShiftMaya(btn.dataset.text);
    } else if (act === 'request-window-fill') {
      submitWindowFillRequest(btn, Number(btn.getAttribute('data-msgidx') || -1));
    } else if (act === 'resolve-window-fill') {
      dismissWindowFillRequest(Number(btn.getAttribute('data-reqid') || 0));
    } else if (act === 'shift-choice') {
      askShiftMaya('Карточка гостя', {date:btn.dataset.day, record_id:Number(btn.dataset.record), label:btn.textContent});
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
    } else if (act === 'dialogue-search') {
      const source=state.chat.aiMessages.find(m=>m.id===btn.dataset.source&&m.search);
      if(source)sendAiChatMessage(source);
    } else if (act === 'payroll-recheck') {
      if(!opsActive()||mayaBusy()||mayaRecording||state.chat.needsConsent)return;
      const source=state.chat.aiMessages.find(m=>m.id===btn.dataset.source&&m.role==='bot'&&m.payroll_day);
      if(source)sendAiChatMessage(null,null,{operation:'payroll_recheck',source});
    } else if (act === 'dialogue-yclients-confirm') {
      const m=state.chat.aiMessages.find(x=>x.id===btn.dataset.source&&x.yclients_action&&!x.yclients_action.done);
      if(m)sendAiChatMessage({__ycConfirm:true,m});
    } else if (act === 'dialogue-push-confirm') {
      const m=state.chat.aiMessages.find(x=>x.id===btn.dataset.source&&x.push_action&&!x.push_action.done);
      if(m)sendAiChatMessage({__pushConfirm:true,m});
    } else if (act === 'copy-guest-phone') {
      const ph = String(btn.getAttribute('data-phone') || '').trim();
      if (ph) {
        void navigator.clipboard?.writeText(ph).then(() => {
          try { if (window.__nativeHaptic) window.__nativeHaptic('light'); } catch (_) {}
          showToast('Номер ' + ph + ' скопирован.');
        }).catch(() => showToast('Не удалось скопировать номер.', true));
      }
    } else if (act === 'chat-quick') {
      const preset = btn.getAttribute('data-text') || '';
      if (preset) {
        state.chat.draft = preset;
        if (state.chat.aiMode === 'client') safeStorageSet(STORAGE_KEYS.chatDraft, preset);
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
      if (Date.now() < suppressDossierClickUntil) return;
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
      closeStaffBook();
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
    } else if (act === 'secure') {
      securityAction(btn);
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
    } else if (act === 'set-salary-goal-preset') {
      const rub = Number(btn.getAttribute('data-rub') || 0);
      state.masterSalary.goalDraft = String(rub);
      saveMasterWeeklyGoal(rub);
    } else if (act === 'save-salary-goal') {
      const inp = document.getElementById('salary-goal-input');
      saveMasterWeeklyGoal(inp ? inp.value : state.masterSalary.goalDraft);
    } else if (act === 'reload-my-salary') {
      loadMasterSalary();
    } else if (act === 'native-settings' && nativePushAvailable()) {
      nativePush('settings').then(result => {
        if (result.error) throw new Error();
      }).catch(() => {
        state.masterPush.error = 'Откройте настройки телефона → Приложения → Мужская Эстетика → Уведомления.';
        render();
      });
    } else if (act === 'enable-push') {
      enableMasterPushByClick();
    } else if (act === 'disable-push') {
      disableMasterPush();
    } else if (act === 'test-push') {
      sendTestMasterPush();
    } else if (act === 'brief-reload') {
      loadDailyBrief();
      loadOwnerOverview();
    } else if (act === 'guest-index') {
      openGuestIndex({staff_id:Number(btn.dataset.sid||0),status:btn.dataset.status||'all'});
    } else if (act === 'ask-maya' && mayUseWorkChat()) {
      if(state.chat.aiMode!=='staff'){
        state.chat.aiMode='staff';
        state.chat.draft='';
      }
      switchTab('chat');
    } else if (act === 'owner-period') {
      loadOwnerOverview(btn.getAttribute('data-period'));
    } else if (act === 'reload-owner-overview') {
      loadOwnerOverview();
    } else if (act === 'owner-sal-period') {
      loadOwnerSalaries(btn.getAttribute('data-period'));
    } else if (act === 'owner-sal-date-nav') {
      const delta = Number(btn.getAttribute('data-delta') || 0);
      const base = state.ownerSalaries.date || todayMoscowISO();
      const period=state.ownerSalaries.period;
      loadOwnerSalaries(period,period==='month'?shiftMonthYM(base.slice(0,7),delta)+'-01':addDaysISO(base,delta*(period==='week'?7:1)));
    } else if (act === 'owner-sal-today') {
      loadOwnerSalaries(state.ownerSalaries.period, btn.getAttribute('data-date') || todayMoscowISO());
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

  document.addEventListener('paste', (e) => {
    if (e.target.id !== 'sbook-phone-inp' || !e.clipboardData) return;
    const key = staffBookPhone(e.clipboardData.getData('text'));
    if (!key) return;
    e.preventDefault();
    e.target.value = '+' + key;
    staffPhoneChanged(e.target.value);
  });

  document.addEventListener('input', (e) => {
    const t = e.target;
    if (!t) return;
    if (t.id?.startsWith('haircut-')) return haircutInput(t);
    if (t.id === 'club-wishes-input') {
      state.card.wishesDraft = t.value;
    } else if (t.id === 'club-chat-input') {
      if(voiceDraft){endPlayback();voiceDraft=null;t.form.querySelector('.maya-transcribed')?.remove()}
      state.chat.draft = t.value;
      fitMayaDraft(t);
      syncOwnerComposerPrimaryBtn(t.form);
      if (state.chat.aiMode === 'client') safeStorageSet(STORAGE_KEYS.chatDraft, t.value);
      if (state.chat.sendError) {
        state.chat.sendError = '';
        state.chat.pendingMsgId = '';
        safeStorageSet(STORAGE_KEYS.chatDraftMsgId, '');
      }
    } else if (t.id === 'master-note-textarea') {
      state.dossier.noteDraft = t.value;
    } else if (t.id === 'salary-goal-input') {
      state.masterSalary.goalDraft = t.value;
    } else if (t.id === 'dossier-move-time') {
      state.dossier.moveTime = t.value;
    } else if (t.id === 'sbook-time-inp') {
      state.staffBook.time = t.value;
    } else if (t.id === 'sbook-name-inp') {
      cancelStaffLookup(state.staffBook);
      state.staffBook.autoName = false;
      state.staffBook.clientName = t.value;
      syncStaffContact(state.staffBook);
    } else if (t.id === 'sbook-phone-inp') {
      staffPhoneChanged(t.value);
    } else if (t.id === 'sbook-ad') {
      state.staffBook.adId=t.value.trim();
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
    if (t.id?.startsWith('haircut-')) return haircutInput(t);
    if (privacyPanel && !privacyPanel.busy) {
      if (t.name === 'privacy-ad-choice') {
        privacyPanel.chosen = t.value === 'true';
        privacyPanel.checked = false;
        privacyPanel.error = '';
        render();
        const current = document.querySelector('input[name="privacy-ad-choice"]:checked');
        if (current) current.focus({ preventScroll: true });
        return;
      }
      if(t.id==='privacy-msgdata'||t.id==='privacy-messenger'){
        privacyPanel[t.id==='privacy-msgdata'?'data':'checked']=t.checked;
        const save=document.querySelector('[data-act="privacy-msgsave"]');
        if(save)save.disabled=!(privacyPanel.checked&&privacyPanel.data);
        return;
      }
      if (t.id === 'privacy-account' || t.id === 'privacy-promotion') {
        privacyPanel.checked = t.checked;
        const operation = t.id === 'privacy-account' ? 'account' : 'ads';
        const submit = document.querySelector('[data-act="privacy-' + operation + '"]');
        if (submit) submit.disabled = !t.checked;
        return;
      }
    }
    if (t.id === 'master-date-picker' && t.value) {
      loadMasterSchedule(t.value);
    } else if (t.id === 'sbook-phone-inp') {
      staffPhoneChanged(t.value);
    } else if (t.id === 'sbook-source' && !state.staffBook.busy) {
      const sb=state.staffBook;
      sb.adSource=t.value;sb.adId='';
      document.getElementById('sbook-origin').innerHTML=staffOriginFields(sb);
    } else if (t.id === 'sbook-date-inp' && t.value) {
      state.staffBook.date = t.value;
      refreshStaffBookSlots();
    } else if (t.id === 'dossier-move-date' && t.value) {
      state.dossier.moveDate = t.value;
      loadDossierMoveSlots();
    } else if (t.id === 'client-limit' && state.me && state.me.role === 'owner') {
      t.disabled = true;
      api('report',{mode:'client_limit',days:Number(t.value)}).then(loadDailyBrief).catch(() => {
        t.value = String(state.dailyBrief.data.limit);
        t.disabled = false;
        showToast('Не удалось изменить пороги.',true);
      });
    } else if (t.id === 'owner-overview-date' && t.value) {
      loadOwnerOverview(null, t.value);
    } else if (t.id === 'owner-salaries-date' && t.value) {
      loadOwnerSalaries(state.ownerSalaries.period, t.value);
    } else if (t.id === 'owner-shifts-date' && t.value) {
      loadOwnerShifts(t.value);
    }
  });

  document.addEventListener('submit', (e) => {
    if (e.target && e.target.id === 'club-chat-form') {
      e.preventDefault();
      if (!inMaya() || state.modal || state.chat.sending || state.chat.needsConsent ||
          !e.target.closest('#me-page-active')) return;
      const field=e.target.querySelector('#club-chat-input');
      if (!field || (field.disabled && !mayaRecording)) return;
      if (!mayaRecording) state.chat.draft=field.value;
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

  let chatHeaderIdleTimer = null;
  let chatFingerDown = false;
  let chatLastUserScrollY = null;

  function setChatHeaderHidden(next) {
    const flag = Boolean(next);
    if (flag) {setMayaModePanel(false);setMayaNavPanel(false);}
    if (state.chatHeaderHidden === flag) return;
    state.chatHeaderHidden = flag;
    const hdr = document.getElementById('club-chat-header');
    if (hdr) {
      hdr.classList.toggle('is-hidden', flag);
    }
  }

  function scheduleChatHeaderRestore(delayMs) {
    if (chatHeaderIdleTimer) clearTimeout(chatHeaderIdleTimer);
    chatHeaderIdleTimer = setTimeout(() => {
      if (chatFingerDown) {
        scheduleChatHeaderRestore(140);
        return;
      }
      chatHeaderIdleTimer = null;
      setChatHeaderHidden(false);
    }, typeof delayMs === 'number' ? delayMs : 210);
  }

  document.addEventListener(
    'scroll',
    (ev) => {
      const el = ev.target;
      if (!el || !el.classList || el.closest('.page-outgoing-pane')) return;

      // В чате с MAYA: при скролле прячем боковые кнопки, оставляя робота и имя на месте
      if (el.id === 'club-chat-messages') {
        mayaJumpState(el);
        const curY = typeof el.scrollTop === 'number' ? el.scrollTop : 0;
        if (el.__programmaticScrollUntil && Date.now() < el.__programmaticScrollUntil) {
          chatLastUserScrollY = curY;
          return;
        }
        const dyChat = chatLastUserScrollY === null ? 0 : Math.abs(curY - chatLastUserScrollY);
        chatLastUserScrollY = curY;
        if (dyChat >= 1 || state.chatHeaderHidden) {
          setChatHeaderHidden(true);
          scheduleChatHeaderRestore(340);
        }
        return;
      }

      if (!el.classList.contains('screen-scroll')) return;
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

      if (clampedY <= 16) {
        navScrollMemory.accDy.set(el, 0);
        setBottomNavShrunk(false);
        return;
      }

      if (Math.abs(dy) < 0.5) return;

      const prevAcc = navScrollMemory.accDy.get(el) || 0;
      const nextAcc = (prevAcc * dy < 0 ? 0 : prevAcc) + dy;
      navScrollMemory.accDy.set(el, nextAcc);

      if (nextAcc > 10 && clampedY > 18) {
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
      if (target.closest('.reviews-sheet')) {
        rotatedTouchScroll.active = null;
        return;
      }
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

  // ─── Drag & Drop переноса записи в графике (долгое нажатие 280 мс → перетащить в свободный слот) ───
  let suppressDossierClickUntil = 0;
  (function initScheduleDragDrop() {
    let drag = null;

    function fireDragHaptic(kind) {
      try {
        if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.haptic) {
          window.webkit.messageHandlers.haptic.postMessage(kind || 'medium');
        } else if (navigator.vibrate) {
          navigator.vibrate(kind === 'success' ? [12, 30, 12] : 16);
        }
      } catch (_e) {}
    }

    function cleanupDrag() {
      if (!drag) return;
      if (drag.timer) clearTimeout(drag.timer);
      if (drag.sourceEl) drag.sourceEl.classList.remove('is-drag-source');
      if (drag.scrollEl) drag.scrollEl.classList.remove('yc-is-dragging');
      if (drag.floatEl && drag.floatEl.parentNode) drag.floatEl.parentNode.removeChild(drag.floatEl);
      if (drag.ghostEl && drag.ghostEl.parentNode) drag.ghostEl.parentNode.removeChild(drag.ghostEl);
      drag = null;
    }

    function updateDropTarget(clientX, clientY) {
      if (!drag || !drag.active) return;
      drag.floatEl.style.left = Math.round(clientX - drag.grabX) + 'px';
      drag.floatEl.style.top = Math.round(clientY - drag.grabY) + 'px';

      const canvasRect = drag.canvasEl.getBoundingClientRect();
      const canCrossMaster = Boolean(state.me && (state.me.role === 'owner' || state.me.role === 'admin'));
      const tracks = Array.from(drag.canvasEl.querySelectorAll('.yc-col-track'));
      let targetTrack = drag.originTrack;
      if (canCrossMaster) {
        for (const tr of tracks) {
          const r = tr.getBoundingClientRect();
          if (clientX >= r.left && clientX <= r.right) {
            targetTrack = tr;
            break;
          }
        }
      }

      const targetSid = Number(targetTrack.getAttribute('data-track-sid') || drag.origSid);
      const isWorking = targetTrack.getAttribute('data-track-working') === '1';
      const targetName = targetTrack.getAttribute('data-track-name') || '';
      const workFrom = Number(targetTrack.getAttribute('data-work-from') || drag.startMin);
      const workTo = Number(targetTrack.getAttribute('data-work-to') || drag.endMin);

      const relY = (clientY - drag.grabY) - canvasRect.top - 10;
      const rawMin = drag.startMin + (relY / drag.hourPx) * 60;
      let snapped = Math.round(rawMin / 15) * 15;
      const minAllowed = Math.max(drag.startMin, workFrom);
      const maxAllowed = Math.min(drag.endMin, workTo) - drag.durMin;
      snapped = Math.max(minAllowed, Math.min(Math.max(minAllowed, maxAllowed), snapped));

      const targetEnd = snapped + drag.durMin;
      let conflict = !isWorking || (snapped + drag.durMin > workTo);
      if (!conflict) {
        const others = targetTrack.querySelectorAll('.yc-appt[data-rid]');
        for (const el of others) {
          if (Number(el.getAttribute('data-rid')) === drag.rid) continue;
          const oStart = Number(el.getAttribute('data-start-min'));
          const oDur = Number(el.getAttribute('data-dur-min') || 60);
          if (Number.isFinite(oStart) && snapped < oStart + oDur && targetEnd > oStart) {
            conflict = true;
            break;
          }
        }
      }

      if (drag.ghostEl.parentNode !== targetTrack) {
        targetTrack.appendChild(drag.ghostEl);
      }
      const gTop = Math.round(10 + ((snapped - drag.startMin) / 60) * drag.hourPx + 1);
      const gH = Math.max(36, Math.round((drag.durMin / 60) * drag.hourPx - 3));
      drag.ghostEl.style.top = gTop + 'px';
      drag.ghostEl.style.height = gH + 'px';
      drag.ghostEl.classList.toggle('is-invalid', conflict);

      const hhmm = minToHHMM(snapped);
      if (!isWorking) {
        drag.ghostEl.textContent = 'Выходной';
      } else if (conflict) {
        drag.ghostEl.textContent = hhmm + ' · Занято';
      } else {
        drag.ghostEl.textContent = targetSid !== drag.origSid && targetName
          ? ('→ ' + hhmm + ' · ' + targetName)
          : ('→ ' + hhmm);
      }

      drag.targetSid = targetSid;
      drag.targetName = targetName;
      drag.targetMin = snapped;
      drag.targetHHMM = hhmm;
      drag.valid = !conflict;
    }

    function activateDrag() {
      if (!drag || drag.active) return;
      drag.active = true;
      suppressDossierClickUntil = Date.now() + 800;
      fireDragHaptic('medium');
      const rect = drag.sourceEl.getBoundingClientRect();
      drag.grabX = Math.max(12, Math.min(rect.width - 12, drag.lastX - rect.left));
      drag.grabY = Math.max(12, Math.min(rect.height - 12, drag.lastY - rect.top));

      drag.sourceEl.classList.add('is-drag-source');
      if (drag.scrollEl) drag.scrollEl.classList.add('yc-is-dragging');

      const clone = drag.sourceEl.cloneNode(true);
      clone.classList.remove('is-drag-source');
      clone.classList.add('yc-drag-floating');
      clone.style.width = Math.round(rect.width) + 'px';
      clone.style.height = Math.round(rect.height) + 'px';
      clone.style.left = Math.round(rect.left) + 'px';
      clone.style.top = Math.round(rect.top) + 'px';
      document.body.appendChild(clone);
      drag.floatEl = clone;

      const ghost = document.createElement('div');
      ghost.className = 'yc-drop-ghost';
      drag.ghostEl = ghost;
      updateDropTarget(drag.lastX, drag.lastY);
    }

    async function finishDrag() {
      if (!drag) return;
      const d = drag;
      cleanupDrag();
      if (!d.active) return;
      suppressDossierClickUntil = Date.now() + 500;
      if (!d.valid) {
        showToast('Это время занято или выходной — запись осталась на месте.', true);
        return;
      }
      if (d.targetMin === d.origStartMin && d.targetSid === d.origSid) {
        return;
      }
      fireDragHaptic('medium');
      state.modal = {
        type: 'drag_move_confirm',
        data: {
          rid: d.rid,
          clientName: d.clientName || 'Гость',
          date: d.date,
          origSid: d.origSid,
          origName: d.origName || '',
          origHHMM: d.origHHMM || minToHHMM(d.origStartMin),
          targetSid: d.targetSid,
          targetName: d.targetName || d.origName || '',
          targetHHMM: d.targetHHMM,
          busy: false,
          error: '',
        },
      };
      render();
    }

    document.addEventListener('pointerdown', (e) => {
      if (e.button && e.button !== 0) return;
      const appt = e.target && e.target.closest ? e.target.closest('.yc-appt.is-draggable[data-rid]') : null;
      if (!appt) return;
      const canvas = appt.closest('.yc-canvas');
      const track = appt.closest('.yc-col-track');
      if (!canvas || !track) return;
      cleanupDrag();
      drag = {
        pointerId: e.pointerId,
        active: false,
        sourceEl: appt,
        canvasEl: canvas,
        originTrack: track,
        scrollEl: appt.closest('.yc-grid-scroll'),
        rid: Number(appt.getAttribute('data-rid') || 0),
        clientName: String((appt.querySelector('.yc-appt-client') && appt.querySelector('.yc-appt-client').textContent) || 'Гость').trim(),
        origSid: Number(appt.getAttribute('data-sid') || track.getAttribute('data-track-sid') || 0),
        origName: String(track.getAttribute('data-track-name') || '').trim(),
        origStartMin: Number(appt.getAttribute('data-start-min') || 0),
        origHHMM: minToHHMM(Number(appt.getAttribute('data-start-min') || 0)),
        durMin: Math.max(15, Number(appt.getAttribute('data-dur-min') || 60)),
        startMin: Number(canvas.getAttribute('data-start-min') || 600),
        endMin: Number(canvas.getAttribute('data-end-min') || 1320),
        hourPx: Number(canvas.getAttribute('data-hour-px') || 62),
        date: String(canvas.getAttribute('data-date') || state.masterSchedule.date || ''),
        startX: e.clientX,
        startY: e.clientY,
        lastX: e.clientX,
        lastY: e.clientY,
        grabX: 0,
        grabY: 0,
        valid: false,
        targetSid: 0,
        targetMin: 0,
        targetHHMM: '',
        targetName: '',
        timer: setTimeout(activateDrag, 280),
      };
    }, { passive: true });

    document.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      drag.lastX = e.clientX;
      drag.lastY = e.clientY;
      if (!drag.active) {
        if (Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) > 10) {
          cleanupDrag();
        }
        return;
      }
      e.preventDefault();
      updateDropTarget(e.clientX, e.clientY);
    }, { passive: false });

    document.addEventListener('touchmove', (e) => {
      if (drag && drag.active) e.preventDefault();
    }, { passive: false });

    document.addEventListener('pointerup', (e) => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      finishDrag();
    }, { passive: true });

    document.addEventListener('pointercancel', (e) => {
      if (!drag || e.pointerId !== drag.pointerId) return;
      cleanupDrag();
    }, { passive: true });
  })();

  // ─── Адаптация высоты под экранную клавиатуру телефона (visualViewport) + защита чата от rubber-band рывков ───

  let baseFullHeight = window.innerHeight || document.documentElement.clientHeight || 0;
  let appliedClubVvh = -1;
  let appliedClubVvt = -1;
  let focusSyncTimer = null;
  let chatTouchActiveUntil = 0;
  let chatGuardTouch = null;

  document.addEventListener(
    'scrollend',
    (ev) => {
      const el = ev.target;
      if (el && el.id === 'club-chat-messages' && !chatFingerDown && state.chatHeaderHidden) {
        scheduleChatHeaderRestore(100);
      }
    },
    { capture: true, passive: true }
  );

  document.addEventListener(
    'touchstart',
    (ev) => {
      if (state.activeTab !== 'chat' || document.documentElement.classList.contains('ios-portrait-lock')) {
        chatGuardTouch = null;
        return;
      }
      if (!ev.touches || ev.touches.length !== 1) {
        chatGuardTouch = null;
        return;
      }
      const target = ev.target;
      if (!target || !target.closest) return;
      if (target.closest('dialog[open], .modal-backdrop')) {
        chatGuardTouch = null;
        return;
      }
      if (target.closest('.chat-send-circle, #maya-quick-menu, #maya-mode-panel, #maya-nav-panel, #ceo-widget')) { chatGuardTouch=null; return; }
      const chatBox = target.closest('#club-chat-messages');
      const hBar = target.closest('.chat-channel-pills, .shift-tools');
      const inputEl = target.closest('#club-chat-input');
      if (chatBox) {
        chatFingerDown = true;
        chatTouchActiveUntil = Date.now() + 450;
      }
      const t = ev.touches[0];
      chatGuardTouch = {
        x: t.clientX,
        y: t.clientY,
        chatBox,
        hBar,
        inputEl,
      };
    },
    { passive: true }
  );

  document.addEventListener(
    'touchmove',
    (ev) => {
      const g = chatGuardTouch;
      if (!g || state.activeTab !== 'chat' || document.documentElement.classList.contains('ios-portrait-lock')) return;
      if (!ev.touches || ev.touches.length !== 1) return;
      const t = ev.touches[0];
      const dx = t.clientX - g.x;
      const dy = t.clientY - g.y;
      if (g.chatBox) {
        chatFingerDown = true;
        chatTouchActiveUntil = Date.now() + 450;
        if (Math.abs(dy) >= 10 && Math.abs(dy) > Math.abs(dx)) {
          setChatHeaderHidden(true);
          if (chatHeaderIdleTimer) {
            clearTimeout(chatHeaderIdleTimer);
            chatHeaderIdleTimer = null;
          }
        }
        const maxScroll = Math.max(0, (g.chatBox.scrollHeight || 0) - (g.chatBox.clientHeight || 0));
        // Если сообщений мало (нечего скроллить) или достигнут край при открытой клавиатуре —
        // блокируем перехват скролла внешним окном iOS WebKit, чтобы вся страница чата не дёргалась.
        if (maxScroll <= 1) {
          if (ev.cancelable) ev.preventDefault();
        } else if (state.keyboardOpen) {
          const atTop = g.chatBox.scrollTop <= 0 && dy > 0;
          const atBot = g.chatBox.scrollTop >= maxScroll - 1 && dy < 0;
          if ((atTop || atBot) && Math.abs(dy) > Math.abs(dx) && ev.cancelable) {
            ev.preventDefault();
          }
        }
        return;
      }
      if (g.hBar) return;
      if (g.inputEl) {
        const inpMax = Math.max(0, (g.inputEl.scrollHeight || 0) - (g.inputEl.clientHeight || 0));
        if (inpMax > 2) return;
      }
      // Свайп по шапке чата или панели ввода не должен тянуть внешний viewport страницы
      if (Math.abs(dy) > 4 && ev.cancelable) {
        ev.preventDefault();
      }
    },
    { passive: false }
  );

  function onChatTouchFinish() {
    chatFingerDown = false;
    if (chatGuardTouch && chatGuardTouch.chatBox) {
      chatTouchActiveUntil = Date.now() + 300;
    }
    if (state.chatHeaderHidden) {
      scheduleChatHeaderRestore(260);
    }
    chatGuardTouch = null;
  }

  document.addEventListener('touchend', onChatTouchFinish, { passive: true });
  document.addEventListener('touchcancel', onChatTouchFinish, { passive: true });

  function isTextEntryFocused() {
    const el = document.activeElement;
    if (!el || el.disabled || el.readOnly) return false;
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const tp = String(el.type || 'text').toLowerCase();
      return ['text', 'search', 'tel', 'email', 'url', 'password', 'number'].includes(tp);
    }
    return Boolean(el.isContentEditable);
  }

  // Move only the form being edited. Scrolling the document also moves the
  // screen behind the sheet in WebKit. Chat has its own composer and cards.
  let revealFrame = 0;
  const formResize = window.ResizeObserver ? new ResizeObserver(scheduleFormReveal) : null;
  function focusedFormBox() {
    const field = document.activeElement;
    if (!isTextEntryFocused() || field.closest('#club-chat-input, #ceo-widget')) return null;
    return field.closest('.modal-sheet, .screen-scroll, dialog.maya-sheet');
  }

  function scheduleFormReveal() {
    if (revealFrame || !focusedFormBox()) return;
    revealFrame = requestAnimationFrame(() => {
      revealFrame = 0;
      const box = focusedFormBox();
      const field = document.activeElement;
      if (!box || !box.clientHeight || document.documentElement.classList.contains('ios-portrait-lock')) return;
      const vv = window.visualViewport;
      const viewTop = vv?.offsetTop || 0;
      const viewBottom = viewTop + (vv?.height || window.innerHeight);
      const edge = box.getBoundingClientRect().top + box.clientTop;
      const header = parseFloat(getComputedStyle(box).scrollPaddingTop) || 0;
      let top = Math.max(viewTop + 8, edge + Math.max(10, header));
      let bottom = Math.min(viewBottom, edge + box.clientHeight);
      if (box.matches('.screen-scroll')) {
        const bar = box.parentElement.querySelector(':scope > .app-topbar.is-glass-topbar, :scope > .account-scroll > .app-topbar');
        if (bar?.offsetHeight) top = Math.max(top, bar.getBoundingClientRect().bottom + 8);
        if (!state.keyboardOpen) {
          const dock = box.closest('.app-shell')?.querySelector('.bottom-bar-wrap');
          if (dock?.offsetHeight) bottom = Math.min(bottom, dock.getBoundingClientRect().top);
        }
      }
      bottom -= 16;
      if (bottom <= top) return;

      // Keep a long textarea scrollable inside the available space. The native
      // editor follows its caret without rewriting the text or the selection.
      if (field.tagName === 'TEXTAREA') {
        // Allow for fractional bounds on screens where scrollTop is rounded.
        const limit = Math.max(54, Math.floor(bottom - top) - 2) + 'px';
        if (field.style.getPropertyValue('--editing-height') !== limit) {
          field.style.setProperty('--editing-height', limit);
        }
      }
      const r = field.getBoundingClientRect();
      let start = r.top;
      const label = field.labels?.[0]?.getBoundingClientRect();
      if (label && label.top < start && r.bottom - label.top <= bottom - top - 2) start = label.top;
      const delta = r.bottom > bottom ? Math.ceil(r.bottom - bottom) : Math.min(0, Math.floor(start - top));
      if (delta) {
        box.__programmaticScrollUntil = Date.now() + 160;
        box.scrollTop += delta;
      }
    });
  }

  // Switching fields need not resize the keyboard. Avoid polling the scroll
  // position so the user can still scroll away to read the rest of the form.
  document.addEventListener('focusin', () => {
    formResize?.disconnect();
    if (document.activeElement?.matches('#ceo-widget :is(input, select, textarea)')) return ceoShowField();
    const box = focusedFormBox();
    if (!box) return;
    scheduleFormReveal();
    formResize?.observe(box);
    formResize?.observe(document.activeElement);
  }, true);
  document.addEventListener('focusout', e => {
    formResize?.disconnect();
    if (revealFrame) cancelAnimationFrame(revealFrame);
    revealFrame = 0;
    if (e.target.tagName === 'TEXTAREA') e.target.style.removeProperty('--editing-height');
  }, true);
  document.addEventListener('input', e => {
    if (e.target !== document.activeElement) return;
    if (e.target.closest('#ceo-widget')) ceoShowField();
    else scheduleFormReveal();
  }, true);

  let lastDuoFoldState = null;

  function syncViewportMetrics(fromVvScroll) {
    if (fromVvScroll !== true && typeof window.__meSyncOrientation === 'function') {
      window.__meSyncOrientation();
    }
    const duoNow = isDuoUnfolded();
    document.documentElement.classList.toggle('is-duo-fold', duoNow);
    if (lastDuoFoldState !== null && lastDuoFoldState !== duoNow && fromVvScroll !== true) {
      lastDuoFoldState = duoNow;
      render();
    } else {
      lastDuoFoldState = duoNow;
    }
    const root = document.getElementById('app');
    const isPortraitLocked = document.documentElement.classList.contains('ios-portrait-lock');
    if (isPortraitLocked) {
      document.documentElement.style.removeProperty('--club-vvh');
      document.documentElement.style.removeProperty('--club-vvt');
      appliedClubVvh = -1;
      appliedClubVvt = -1;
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
    const nativeKbH = Number(window.__meNativeKeyboardHeight || 0);
    const wasKbdOpen = state.keyboardOpen;
    const kbdNow = (isTextEntryFocused() && baseFullHeight > 0 && (baseFullHeight - vvH > 110)) || nativeKbH > 100;

    const prevVvh = appliedClubVvh;
    const prevVvt = appliedClubVvt;
    if (kbdNow && nativeKbH <= 100) {
      if (appliedClubVvh < 0 || Math.abs(vvH - appliedClubVvh) >= 2) {
        appliedClubVvh = vvH;
        document.documentElement.style.setProperty('--club-vvh', vvH + 'px');
      }
      if (appliedClubVvt < 0 || Math.abs(vvTop - appliedClubVvt) >= 2) {
        appliedClubVvt = vvTop;
        document.documentElement.style.setProperty('--club-vvt', vvTop + 'px');
      }
    } else if (appliedClubVvh !== -1 || appliedClubVvt !== -1) {
      appliedClubVvh = -1;
      appliedClubVvt = -1;
      document.documentElement.style.removeProperty('--club-vvh');
      document.documentElement.style.removeProperty('--club-vvt');
    }
    if (root) root.classList.toggle('kbd-active', kbdNow && nativeKbH <= 100);

    if (kbdNow !== wasKbdOpen) {
      state.keyboardOpen = kbdNow;
      const shell = document.querySelector('.app-shell');
      if (shell) shell.classList.toggle('kbd-open', kbdNow);
    }

    if (prevVvh !== appliedClubVvh || prevVvt !== appliedClubVvt) scheduleFormReveal();

    // Автодокрутку вниз выполняем ТОЛЬКО при открытии клавиатуры (или её заметном росте >= 24px),
    // если пользователь сейчас сам не скроллит переписку пальцем.
    if(kbdNow && document.activeElement?.closest?.('#ceo-widget')){
      if(!wasKbdOpen||prevVvh!==vvH)ceoShowField();
    }else if (kbdNow && document.activeElement?.id === 'club-chat-input' && state.activeTab === 'chat' && Date.now() > chatTouchActiveUntil) {
      const kbdJustOpened = !wasKbdOpen;
      const kbdGrewNoticeably = prevVvh > 0 && (prevVvh - vvH >= 24);
      if (kbdJustOpened) {
        scrollChatToBottom();
      } else if (kbdGrewNoticeably) {
        const box = document.getElementById('club-chat-messages');
        if (box && (box.scrollHeight - box.scrollTop - box.clientHeight) < 90) {
          scrollChatToBottom();
        }
      }
    }

    // Сбрасываем смещение окна только один раз при закрытии клавиатуры (не во время активного скролла с клавиатурой!)
    if (wasKbdOpen && !kbdNow) {
      window.scrollTo(0, 0);
    }
  }

  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', () => syncViewportMetrics(false), { passive: true });
    window.visualViewport.addEventListener('scroll', () => syncViewportMetrics(true), { passive: true });
  }
  window.addEventListener('resize', () => {
    if (!isTextEntryFocused()) {
      baseFullHeight = Math.max(baseFullHeight, window.innerHeight || 0);
    }
    syncViewportMetrics(false);
  }, { passive: true });
  window.addEventListener('orientationchange', () => {
    setTimeout(() => {
      baseFullHeight = window.innerHeight || 0;
      syncViewportMetrics(false);
    }, 180);
  }, { passive: true });
  document.addEventListener('focusin', (e) => {
    if (e.target && (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT')) {
      if (focusSyncTimer) clearInterval(focusSyncTimer);
      let ticks = 0;
      focusSyncTimer = setInterval(() => {
        syncViewportMetrics(true);
        ticks++;
        if (ticks > 12) {
          clearInterval(focusSyncTimer);
          focusSyncTimer = null;
        }
      }, 80);
    }
  });
  document.addEventListener('focusout', () => {
    if (focusSyncTimer) {
      clearInterval(focusSyncTimer);
      focusSyncTimer = null;
    }
    setTimeout(() => syncViewportMetrics(false), 120);
  });

  // ─── Возврат из Telegram / ЮKassa и Service Worker ────────────────────────

  function onAppResume() {
    if (guestDemo) return;
    void checkLiveBuildAndSwUpdate(false);
    if (lockedAway || gate) return;
    opsNext();
    opsTaskNext(true);
    offerAndroidUpdate();
    const nowStandalone = isStandaloneMode();
    if (nowStandalone !== state.standalone) {
      state.standalone = nowStandalone;
      bootstrapSession();
      return;
    }
    if (privacyPanel?.mode==='settings' && state.me?.role==='guest') syncMasterPushStatus();
    if (!state.standalone) return;
    if (state.authStatus === 'polling' || state.loginNonce) {
      pollTelegramLoginOnce();
    } else if (state.authStatus === 'authed' && state.me) {
      if (state.me.role==='guest') {
        refreshHaircutNotice();
        if (['book', 'records', 'card'].includes(state.activeTab) &&
            (nativePushAvailable() || (!androidPushBridge() && directPushAvailable()))) {
          void syncMasterPushStatus();
        }
      }
      if (androidPushBridge() && ['notifications', 'schedule'].includes(state.activeTab) &&
          ['owner', 'master', 'admin'].includes(state.me.role)) syncMasterPushStatus();
      if (!state.me.phone_linked) {
        checkPhoneLinkedOnce();
      }
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { onAppResume(); checkShiftAdvice(); }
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

  if (guestDemo) {
    syncViewportMetrics();
    void startGuestDemo();
    return;
  }

  if (window.matchMedia) {
    try {
      window.matchMedia('(display-mode: standalone)').addEventListener('change', (e) => {
        state.standalone = Boolean(e.matches) || window.navigator.standalone === true;
        bootstrapSession();
      });
    } catch (_e) {}
  }

  let activeSwReg = null;
  let buildCheckBusy = false;
  let lastBuildCheckAt = 0;
  let pendingBuildReload = false;
  let pendingBuildIdleTimer = 0;
  const loadedBuildId = String(document.querySelector('meta[name="me-build"]')?.content || '').trim();

  function isSafeToApplyLiveReload() {
    if (document.hidden || window.__clubBusy || state.modal || state.booking.submitting || state.chat.sending ||
        state.chat.aiLoading || sparkState.waiting || mayaRecording || (mayaLiveSession && !mayaLiveSession.closed) ||
        document.querySelector('dialog[open], .modal-backdrop, .kbd-open, .login-run, #club-chat-messages .maya-directory, #club-chat-messages .yc-confirm-card:not(.is-done)')) {
      return false;
    }
    if (inMaya() && (Date.now() - sparkState.lastTouch) < 90000) {
      return false;
    }
    const ae = document.activeElement;
    if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.isContentEditable)) {
      return false;
    }
    return true;
  }

  function scheduleIdleBuildReload() {
    pendingBuildReload = true;
    if (isSafeToApplyLiveReload()) {
      pendingBuildReload = false;
      location.reload();
      return;
    }
    if (pendingBuildIdleTimer) return;
    pendingBuildIdleTimer = setInterval(() => {
      if (!pendingBuildReload) {
        clearInterval(pendingBuildIdleTimer);
        pendingBuildIdleTimer = 0;
        return;
      }
      if (isSafeToApplyLiveReload()) {
        clearInterval(pendingBuildIdleTimer);
        pendingBuildIdleTimer = 0;
        pendingBuildReload = false;
        location.reload();
      }
    }, 2500);
  }

  async function checkLiveBuildAndSwUpdate(force) {
    if (guestDemo || buildCheckBusy || navigator.onLine === false) return;
    const now = Date.now();
    if (!force && (now - lastBuildCheckAt) < 25000) return;
    lastBuildCheckAt = now;
    buildCheckBusy = true;
    try {
      if (activeSwReg && typeof activeSwReg.update === 'function') {
        void activeSwReg.update().catch(() => null);
      }
      if (!loadedBuildId) return;
      const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const tmr = ctrl ? setTimeout(() => ctrl.abort(), 4500) : 0;
      try {
        const res = await fetch('/app/index.html?_mb=' + now, {
          method: 'GET',
          cache: 'no-store',
          credentials: 'same-origin',
          signal: ctrl ? ctrl.signal : undefined,
        });
        if (!res || !res.ok) return;
        const html = await res.text();
        const m = /<meta\s+name=["']me-build["']\s+content=["']([^"']+)["']/i.exec(html);
        const serverBuild = m ? String(m[1] || '').trim() : '';
        if (serverBuild && serverBuild !== loadedBuildId) {
          if (activeSwReg && typeof activeSwReg.update === 'function') {
            await activeSwReg.update().catch(() => null);
          }
          scheduleIdleBuildReload();
        }
      } finally {
        if (tmr) clearTimeout(tmr);
      }
    } catch (_e) {
    } finally {
      buildCheckBusy = false;
    }
  }

  if (navigator.serviceWorker) {
    navigator.serviceWorker
      .register('/app/service-worker.js', { scope: '/app/', updateViaCache: 'none' })
      .then((reg) => {
        activeSwReg = reg;
        void reg.update().catch(() => null);
      })
      .catch(() => null);
    setInterval(() => {
      if (!document.hidden) void checkLiveBuildAndSwUpdate(false);
    }, 4 * 60 * 1000);
    navigator.serviceWorker.addEventListener('message', (event) => {
      if (!document.hidden && !lockedAway) reveal();
      if (lockedAway || gate) return;
      const msg = event.data || {};
      if (msg.type === 'CLUB_PUSH_NAVIGATE') {
        const parsed = (() => {
          try { return new URL(msg.url || '/app/', location.origin); }
          catch (_) { return new URL('/app/', location.origin); }
        })();
        const tab = parsed.searchParams.get('tab') || '';
        const mode = msg.chatMode || parsed.searchParams.get('mode') || '';
        const isClientBookingEvent = mode === 'client' || ['create', 'reschedule', 'cancel'].includes(String(msg.event || ''));
        if (msg.maya && mayUseShiftChat()) {
          if (state.activeTab !== 'chat' || state.chat.aiMode !== 'personal') {
            Object.assign(state.chat, {aiMode:'personal', aiMessages:[], aiLoadedMode:'', draft:'',
              shiftContext:null, shiftRequest:null, seenAdvice:'', sending:false, needsConsent:false});
            switchTab('chat');
          } else checkShiftAdvice();
          return;
        }
        if (isClientBookingEvent && state.me && ROLE_ALLOWED_VIEWS[state.me.role]?.includes('chat')) {
          loadGuestCard(true);
          if (state.activeTab !== 'chat' || state.chat.aiMode !== 'client') {
            if (mayaLiveSession && !mayaLiveSession.closed) closeMayaLive();
            Object.assign(state.chat, {aiMode:'client', aiMessages:[], aiLoadedMode:'', draft:'',
              shiftContext:null, shiftRequest:null, sending:false, needsConsent:false, aiError:'', sendError:''});
            switchTab('chat');
          } else if (!state.chat.sending) {
            loadAiChatHistory(true);
          }
          return;
        }
        if (tab === 'schedule' && state.me && ROLE_ALLOWED_VIEWS[state.me.role]?.includes('schedule')) {
          if ((mayaLiveSession && !mayaLiveSession.closed) || state.chat.sending) {
            loadGuestCard(true);
            return;
          }
          const d = msg.date || parsed.searchParams.get('date') || '';
          state.masterSchedule.date = /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : todayMoscowISO();
          if (state.me.role === 'admin') state.masterSchedule.staffFilter = 'all';
          switchTab('schedule');
          return;
        }
        if (tab && state.me && ROLE_ALLOWED_VIEWS[state.me.role]?.includes(tab)) {
          switchTab(tab);
        } else {
          render();
        }
        return;
      }
      if (msg.type === 'CLUB_PUSH_OPEN_MAYA' && mayUseShiftChat()) {
        if (state.activeTab !== 'chat' || state.chat.aiMode !== 'personal') {
          Object.assign(state.chat, {aiMode:'personal', aiMessages:[], aiLoadedMode:'', draft:'',
            shiftContext:null, shiftRequest:null, seenAdvice:'', sending:false, needsConsent:false});
          switchTab('chat');
        } else checkShiftAdvice();
        return;
      }
      if (msg.type === 'CLUB_PUSH_OPEN_SCHEDULE' && state.me && ROLE_ALLOWED_VIEWS[state.me.role]?.includes('schedule')) {
        if ((mayaLiveSession && !mayaLiveSession.closed) || state.chat.sending) return;
        state.masterSchedule.date = /^\d{4}-\d{2}-\d{2}$/.test(msg.date) ? msg.date : todayMoscowISO();
        if (state.me.role === 'admin') state.masterSchedule.staffFilter = 'all';
        switchTab('schedule');
      }
    });
  }

  syncViewportMetrics();
  capturePerfRef();
  const openingParams = new URLSearchParams(location.search);
  const returningToApp = ['order_id', 'order_type', 'code', 'tg_nonce', 'state'].some(key => openingParams.has(key)) ||
    location.hash.includes('tgAuthResult=');
  bootstrapSession().then(() => {
    apkPromptPending = apkUpdateAvailable && !returningToApp && !safeStorageGet(STORAGE_KEYS.pendingOrder);
    offerAndroidUpdate();
  });
})();
