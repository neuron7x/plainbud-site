/* ПЛЕЙНБУД — сцени, стани, інтерактив. Без залежностей; рух — функція прогресу скролу й видимості.
   Контракт валідації заявки спільний із сервером: tests/contracts/lead_vectors.json (window.PBTv — чиста функція для тестів). */
(function () {
  'use strict';
  const D = window.PBT || {};
  const doc = document.documentElement;
  /** Запити до статичної розмітки: незнайдений вузол — дефект розмітки, який ловлять браузерні тести.
   * @param {string} s @param {ParentNode} [r] @returns {any} */
  const $ = (s, r) => (r || document).querySelector(s);
  /** @param {string} s @param {ParentNode} [r] @returns {any[]} */
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const reduceQuery = matchMedia('(prefers-reduced-motion: reduce)');
  let reduced = reduceQuery.matches, manualPaused = false;
  const MOTION_KEY = 'pbt-motion-paused';
  try { manualPaused = localStorage.getItem(MOTION_KEY) === '1'; } catch { /* приватне сховище */ }
  // Завантажений профіль static — обмеження якості; зміна системної переваги його не скасовує.
  const quality = () => doc.dataset.quality || 'full';
  const motion = () => quality() !== 'static' && !reduced && !manualPaused;
  // CPU-constrained/Save-Data/reduced-motion devices stay poster-first.
  // Browser tests explicitly emulate the full and constrained profiles.
  const videoCapable = () => quality() === 'full' && !reduced;
  const videoAllowed = () => videoCapable() && !manualPaused && !document.hidden;
  const mediaSync = new Set();
  const motionToggle = $('#motionToggle');
  function syncMotion() {
    const paused = !motion();
    doc.dataset.motion = paused ? 'paused' : 'running';
    if (motionToggle) {
      motionToggle.hidden = false;
      motionToggle.disabled = quality() === 'static' || reduced;
      motionToggle.setAttribute('aria-pressed', String(paused));
      const label = motionToggle.disabled ? 'Анімації вимкнено' : paused ? 'Відновити анімації' : 'Призупинити анімації';
      motionToggle.textContent = label;
      motionToggle.setAttribute('aria-label', label);
    }
    if (!videoAllowed()) $$('video').forEach(video => video.pause());
    mediaSync.forEach(sync => sync());
    if (paused) {
      $$('.unit').forEach(unit => { unit.style.removeProperty('--rx'); unit.style.removeProperty('--ry'); });
      $('#glow')?.classList.remove('is-on');
    }
    reveal(); render();
  }
  motionToggle?.addEventListener('click', () => {
    if (quality() === 'static' || reduced) return;
    manualPaused = !manualPaused;
    try { localStorage.setItem(MOTION_KEY, manualPaused ? '1' : '0'); } catch { /* приватне сховище */ }
    syncMotion();
  });
  reduceQuery.addEventListener('change', event => { reduced = event.matches; syncMotion(); });
  // Відкладений play() не повинен обійти паузу або системне обмеження руху.
  document.addEventListener('play', event => {
    const media = /** @type {HTMLElement} */ (event.target);
    if (media instanceof HTMLVideoElement && !videoAllowed()) media.pause();
  }, true);
  const finePointer = matchMedia('(pointer:fine)').matches;
  const fmt = n => Math.round(n).toLocaleString('uk-UA');
  const { el, fill, attrOk } = window.PBTDom;          // web/js/dom.js
  /* єдиний планувальник кадрів: іскри героя, гусениця, масло й курсорне світло ділять один запит кадру (web/js/clock.js) */
  const clock = window.PBTClock.createClock({ raf: cb => requestAnimationFrame(cb), caf: id => cancelAnimationFrame(id) });
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const seg = (p, a, b) => clamp((p - a) / (b - a), 0, 1);
  const ease = t => (t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  /* розміри вікна — MediaQueryList, не innerWidth (без примусової розкладки; tests/test_layout_thrash.py) */
  const wideMQ = matchMedia('(min-width:1024px)'), portraitMQ = matchMedia('(orientation:portrait)');
  const mobileLayout = () => !wideMQ.matches;
  const phoneHuman = p => (p || '').replace(/^\+38(0\d{2})(\d{3})(\d{2})(\d{2})$/, '$1 $2 $3 $4');
  const V_BASE = D.video || 'media/video/';
  const vsrc = (name, ext) => (D.videoData && D.videoData[name + '.' + ext]) || (V_BASE + name + '.' + ext);

  /* ───── профіль за можливостями ───── */
  function profile() {
    const m = q => matchMedia(q).matches;
    const coarse = m('(pointer:coarse)') && !m('(any-pointer:fine)');
    const next = (!coarse && m('(min-width:1024px)') && m('(min-aspect-ratio:105/100)')) ? 'wide-fine'
      : ((coarse && (!m('(min-width:760px)') || m('(max-aspect-ratio:9999/10000)'))) || !m('(min-width:600px)')) ? 'compact-touch' : 'medium-hybrid';
    if (doc.dataset.profile !== next) doc.dataset.profile = next;      // той самий профіль — без інвалідації стилів кореня
  }

  /* ───── відео: джерела підставляються лише з JS, грають лише у кадрі ───── */
  function heroHD() {
    const c = navigator.connection || {};
    if (D.videoData || D.heroSD || c.saveData || /(^|-)2g$|^3g$/.test(c.effectiveType || '')) return false;   // однофайлова збірка несе лише 720
    return innerWidth * (devicePixelRatio || 1) >= 1600;
  }
  /** @type {WeakMap<HTMLVideoElement, {position: number, seek: EventListener}>} */
  const pendingVideoSeeks = new WeakMap();
  const HERO_POSTER_S = 7.2;                                          // = tools/media.py HERO_POSTER_TIME
  /** @param {HTMLVideoElement} video @param {number} position */
  function restoreVideoPosition(video, position) {
    const previous = pendingVideoSeeks.get(video);
    if (previous) video.removeEventListener('loadedmetadata', previous.seek);
    pendingVideoSeeks.delete(video);
    if (position <= 0) return;
    const seek = () => {
      pendingVideoSeeks.delete(video);
      if (Number.isFinite(video.duration)) video.currentTime = Math.min(position, Math.max(0, video.duration - .05));
    };
    pendingVideoSeeks.set(video, { position, seek });
    video.addEventListener('loadedmetadata', seek, { once: true });
  }
  /** @param {HTMLVideoElement} video @param {string} name @param {{ tall?: boolean }} [opt] */
  function attachVideo(video, name, { tall } = {}) {
    if (!video) return false;
    if (!tall && video.dataset.ready) return true;
    let n = tall && mobileLayout() && portraitMQ.matches ? name.replace('-wide', '-tall') : name;
    if (n === 'hero-wide' && !heroHD()) n = 'hero-wide-720';          // 1920 — лише коли екран його покаже й мережа витягне
    if (video.dataset.rendition === n) return true;
    // Бандл без нового формату лишає доступний кліп або постер.
    if (D.videoData && !D.videoData[n + '.mp4']) return !!video.dataset.ready;
    const replacing = !!video.dataset.ready;
    const position = replacing ? (pendingVideoSeeks.get(video)?.position ?? video.currentTime) : 0;
    if (replacing) {
      video.pause();
      video.removeAttribute('src');
      video.replaceChildren();
    }
    video.muted = true; video.loop = true; video.playsInline = true; video.setAttribute('muted', ''); video.preload = 'none';
    if (D.videoData || D.mp4Only || !document.createElement('video').canPlayType('video/webm; codecs="vp9"')) {
      video.src = vsrc(n, 'mp4');
    } else {
      const s1 = document.createElement('source'); s1.src = vsrc(n, 'webm'); s1.type = 'video/webm';
      const s2 = document.createElement('source'); s2.src = vsrc(n, 'mp4'); s2.type = 'video/mp4';
      video.append(s1, s2);
    }
    video.dataset.ready = '1';
    video.dataset.rendition = n;
    if (replacing) {
      restoreVideoPosition(video, position);
      video.load();
    } else if (n.startsWith('hero-')) {
      // Постер першого екрана — кадр із HERO_POSTER_S (tools/media.py: HERO_POSTER_TIME); відео стартує з нього ж, інакше
      // в мить старту кадр стрибав (SSIM постер↔кадр 0 с = 0,33, ↔ кадр 7,2 с = 0,98; 15.12)
      restoreVideoPosition(video, HERO_POSTER_S);
    }
    return true;
  }
  const visibleCards = new Set();
  const cardVideoVisibleRatio = .45;
  function syncCardVideo(card) {
    const v = $('video', card); if (!v) return;
    if (visibleCards.has(card) && videoAllowed() && attachVideo(v, v.dataset.video)) {
      if (!v.poster && v.dataset.poster && attrOk('poster', v.dataset.poster)) v.poster = v.dataset.poster;
      v.preload = 'auto';
      const p = v.play(); if (p && p.catch) p.catch(() => {});
    } else { v.pause(); card.classList.remove('is-playing'); }
  }
  mediaSync.add(() => visibleCards.forEach(syncCardVideo));
  const vio = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(e => {
    if (e.intersectionRatio >= cardVideoVisibleRatio) visibleCards.add(e.target); else visibleCards.delete(e.target);
    syncCardVideo(e.target);
  }), { threshold: cardVideoVisibleRatio }) : null;
  function watchVideo(card) {
    if (!vio) return;
    const video = $('video', card); if (!video) return;
    video.addEventListener('playing', () => {
      if (visibleCards.has(card) && videoAllowed() && !video.paused) card.classList.add('is-playing');
    });
    video.addEventListener('pause', () => { if (video.paused) card.classList.remove('is-playing'); });
    video.addEventListener('error', () => card.classList.remove('is-playing'));
    vio.observe(card);
  }

  /* ───── НАВІГАЦІЯ, МЕНЮ ───── */
  const nav = $('#nav'), burger = $('.burger'), menu = $('#menu'), menuClose = $('#menuClose');
  const menuBackdrop = [nav, $('#main'), $('.foot'), $('#gauge'), motionToggle, $('#dock'), $('.skip')].filter(Boolean);
  const menuInertBefore = new Map();
  /* sy/vh — scrollY/innerHeight із обробника scroll і measure: кадри rAF геометрію не читають */
  let lastY = 0, sy = 0, vh = 0, navHidden = false, returnFocus = /** @type {HTMLElement|null} */ (null);
  function applyTheme(value) {   // тему читає лише передмалювальний скрипт із 'pbt-theme-preview'; сторінка її не записує
    const next = value === 'precision' ? 'precision' : 'sky';
    if (doc.dataset.theme !== next) {
      doc.dataset.theme = next;
      nav.classList.remove('is-hidden');
      navHidden = false;
    }
    const meta = $('meta[name="theme-color"]');
    if (meta) meta.content = next === 'precision' ? '#101820' : '#040A16';
    // Обидві теми спільно використовують DOM і медіа. Після зміни стилю
    // перераховуємо геометрію й не підтримуємо прихований Canvas-цикл.
    requestAnimationFrame(() => { measure(); render(); sparkWake(); });
  }
  // Інші вкладки застосують спільний вибір під час наступного завантаження:
  // миттєва перебудова активної сторінки спричиняє непередбачений CLS.

  function openMenu(on, restoreFocus = true) {
    if (on === !menu.hidden) return;
    if (on) returnFocus = /** @type {HTMLElement|null} */ (document.activeElement);
    /* Розмір основи — ДО блокування прокрутки: overflow:hidden прибирає класичну смугу прокрутки, ширина зростає, і
       вимір після нього вже дав би висоту з іншим переносом рядків (рецензія PR 187). */
    const main = /** @type {HTMLElement|null} */ ($('#main'));
    const box = main && on ? main.getBoundingClientRect() : null;
    menu.hidden = !on;
    burger.setAttribute('aria-expanded', String(on));
    document.body.style.overflow = on ? 'hidden' : '';
    if (on) nav.classList.remove('is-hidden');
    /* Модальний навігаційний шар: фон неактивний для Tab і скринридерів. */
    /* Аудит 13.12 (Ф1): inert на всьому <main> змушував перераховувати стилі сторінки — відкриття й закриття меню
       224–496 мс при 4× сповільненні. Під непрозорим меню основа не видима, тож разом з inert — content-visibility:
       hidden із точним розміром (прокрутка й висота документа не змінюються); без перерахунку — 3–11 мс. */
    if (main && box) {                                               // дробові пікселі: offsetHeight округлює, і документ «стрибав» на 1 px
      main.style.containIntrinsicSize = `${box.width}px ${box.height}px`;
      main.style.contentVisibility = 'hidden';
    }
    menuBackdrop.forEach(node => {
      if (on) { menuInertBefore.set(node, node.inert); node.inert = true; }
      else node.inert = menuInertBefore.get(node) || false;
    });
    if (main && !on) { main.style.contentVisibility = ''; main.style.containIntrinsicSize = ''; }
    if (!on) menuInertBefore.clear();
    if (on) menuClose.focus();
    else if (restoreFocus) (returnFocus && returnFocus.isConnected ? returnFocus : burger).focus({ preventScroll: true });
  }
  burger.addEventListener('click', () => openMenu(true));
  menuClose.addEventListener('click', () => openMenu(false));
  Array.from(menu.querySelectorAll('a')).forEach(a => a.addEventListener('click', () => {
    const hash = a.getAttribute('href');
    openMenu(false, false);
    if (hash && hash.startsWith('#') && hash.length > 1 && !a.matches('[data-req], [data-request-nav]')) {
      const target = document.getElementById(hash.slice(1));
      if (target) requestAnimationFrame(() => {
        target.setAttribute('tabindex', '-1');
        target.focus({ preventScroll: true });
      });
    }
  }));
  addEventListener('keydown', e => {
    if (menu.hidden) return;
    if (e.key === 'Escape') { e.preventDefault(); openMenu(false); return; }
    if (e.key !== 'Tab') return;
    const focusable = Array.from(menu.querySelectorAll('button:not([disabled]), a[href]')).filter(node => node.getClientRects().length);
    if (!focusable.length) { e.preventDefault(); return; }
    if (e.shiftKey && document.activeElement === focusable[0]) {
      e.preventDefault(); focusable[focusable.length - 1].focus();
    } else if (!e.shiftKey && document.activeElement === focusable[focusable.length - 1]) {
      e.preventDefault(); focusable[0].focus();
    }
  });

  /* ───── ГЕРОЙ ───── */
  const sHero = $('.s-hero'), hero = $('#hero'), hVideo = $('#heroVideo'), hCenter = $('#heroCenter'), spark = $('#spark');
  /* слова заголовка розмічено в HTML: перезапис DOM після JS створював новий кандидат LCP (simulate: render delay 4,7 с) */
  let heroTop = 0, heroBottom = 0, heroTravel = 0;
  let syncHeroVideo = () => {}, syncHeroLogo = () => {};
  let heroWasVisible = false;
  const heroInView = () => {
    const visibleEnd = heroTravel > 0 ? heroTop + heroTravel : heroBottom;
    return sy < visibleEnd && sy + vh > heroTop;
  };
  function heroRender(y) {
    if (motion() && heroTravel > 0) {
      const p = clamp((y - heroTop) / heroTravel, 0, 1);
      if (hVideo) hVideo.style.transform = `scale(${(1 + .14 * p).toFixed(4)}) translate3d(0,${(p * 6).toFixed(2)}%,0)`;
      const cp = seg(p, .35, .8);
      hCenter.style.opacity = (1 - cp).toFixed(3);
      hCenter.style.transform = `translate3d(0,calc(-50% - ${(cp * 90).toFixed(1)}px),0) scale(${(1 - .06 * cp).toFixed(4)})`;
      hero.style.setProperty('--wl', (seg(p, .45, .985) * 1.04).toFixed(4));
    } else {
      // Пауза посеред прокручування не залишає заголовок прозорим при поверненні нагору.
      hCenter.style.removeProperty('opacity'); hCenter.style.removeProperty('transform');
      if (hVideo) hVideo.style.removeProperty('transform');
      hero.style.removeProperty('--wl');
    }
  }
  /* блиски на воді — canvas, лише повна якість і лише поки герой у кадрі */
  let ctx = /** @type {CanvasRenderingContext2D|null} */ (null), cW = 0, cH = 0, cLast = 0, dots = [];
  function sparkSize() {
    if (!spark || getComputedStyle(spark).display === 'none') { ctx = null; dots = []; return; }
    const dpr = Math.min(devicePixelRatio || 1, 1.5);
    cW = spark.clientWidth; cH = spark.clientHeight;
    spark.width = Math.round(cW * dpr); spark.height = Math.round(cH * dpr);
    ctx = spark.getContext('2d');
    if (!ctx) { dots = []; return; }   // Decorative canvas may be unavailable; page initialization continues.
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    dots = Array.from({ length: mobileLayout() ? 28 : 60 }, () => ({ x: Math.random() * cW, y: Math.random() * cH, r: .6 + Math.random() * 1.8, s: .15 + Math.random() * .45, ph: Math.random() * 6.28 }));
  }
  /* JS_NOTES §1 */
  let sparkOn = false;
  const sparkWake = () => { if (!sparkOn && ctx && motion() && quality() === 'full' && heroInView() && !document.hidden) { sparkOn = true; clock.request(sparkLoop); } };
  function sparkLoop(t) {
    if (!ctx || quality() !== 'full' || !motion() || !heroInView() || document.hidden) { sparkOn = false; return; }
    clock.request(sparkLoop);
    if (t - cLast < 33) return;
    cLast = t;
    ctx.clearRect(0, 0, cW, cH);
    const s = t / 1000;
    for (const d of dots) {
      d.y -= d.s; d.x += Math.sin(s * .6 + d.ph) * .18;
      if (d.y < -4) { d.y = cH + 4; d.x = Math.random() * cW; }
      const a = .25 + .55 * (.5 + .5 * Math.sin(s * 1.7 + d.ph));
      ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, 6.283);
      ctx.fillStyle = `rgba(253,220,80,${a.toFixed(3)})`; ctx.fill();
    }
  }

  /* ───── СПОКІЙ ПЕРИФЕРІЇ (аудит п.50): декоративний цикл поза в'юпортом — на паузі (CSS [data-off]) ───── */
  if ('IntersectionObserver' in window) {
    const loopIO = new IntersectionObserver(es => es.forEach(e => e.target.toggleAttribute('data-off', !e.isIntersecting)), { rootMargin: '-8% 0px' });   // смуга 8 % біля краю кадру — ще «поза»: край контейнера видно, а маяків у ньому ні
    $$('.hero, .wave, #geoMap, main > .on-deep, main > .on-light').forEach(n => loopIO.observe(n));
  }
  /* JS_NOTES §2 */
  const typingField = t => t && t.matches && t.matches('form :is(input, select, textarea)');
  const setTyping = on => { doc.toggleAttribute('data-typing', on); $$('.hero, .wave, #geoMap').forEach(n => n.toggleAttribute('data-calm', on)); };
  document.addEventListener('focusin', e => { if (typingField(e.target)) setTyping(true); });
  document.addEventListener('focusout', e => { if (typingField(e.target)) setTyping(false); });

  /* ───── ГЛИБИНОМІР, АКТИВНА СЕКЦІЯ, ПРОГРЕС ───── */
  const gauge = $('#gauge'), gFloat = $('.gauge__float'), gOut = $('.gauge__m'), gStops = $$('.gauge__stops a'), navLinks = $$('.nav__links a');
  const sections = $$('main section[id]');
  let docMax = 1, secTops = [], gaugeH = 0;
  function measure() {
    sy = scrollY; vh = innerHeight; oilLastY = sy;                       // кеш вікна: innerHeight теж змушує розкладку
    gaugeH = gauge.clientHeight;                                           // кеш геометрії: кадр скролу лише пише стилі, не читає розкладку
    heroTop = sHero.offsetTop;
    const heroHeight = sHero.offsetHeight;
    heroBottom = heroTop + heroHeight;
    heroTravel = getComputedStyle(hero).position === 'sticky' ? Math.max(0, heroHeight - innerHeight) : 0;
    docMax = Math.max(1, doc.scrollHeight - innerHeight);
    secTops = sections.map(s => ({ id: s.id, top: s.offsetTop }));
    const navH = nav.offsetHeight + 'px', ow = oil ? oil.clientWidth : 0, oh = oil ? oil.clientHeight : 0;
    const w0 = trackW; trackW = track ? track.clientWidth : 0;
    if (w0 && !Number.isNaN(spin)) spin -= trackP * (trackW - w0) / TURN * 360;   // нова ширина: центр стрибає — кут теж, без докрутки
    const tw = trackW + 'px';
    sparkSize();                                                           // усі читання розкладки — до першого запису нижче
    /* зупинки глибиноміра — за id секції, не за індексом: секцій 9 (з «Масштабом»), зупинок 8 (аудит п.14) */
    $$('.gauge__stops li').forEach(li => { const id = li.firstElementChild.getAttribute('href').slice(1), s = secTops.find(x => x.id === id); if (s) li.style.top = (clamp(s.top / docMax, 0, 1) * 100).toFixed(2) + '%'; });
    trackStations();
    if (doc.style.getPropertyValue('--nav-h') !== navH) doc.style.setProperty('--nav-h', navH);   // лише за зміни: змінна кореня інвалідує документ
    if (track && track.style.getPropertyValue('--tw') !== tw) track.style.setProperty('--tw', tw);   // зірочка їде transform, не left
    oilSize(ow, oh);
  }
  /* ───── ГУСЕНИЦЯ: прогрес сторінки як гусеничний ланцюг; траки й зірочка котяться за скролом з інерцією ───── */
  const track = $('#track'), trackStops = $('#trackStops');
  const { PHYS, approach, texStep, oilAdvance } = window.PBTPhysics;   // web/js/physics.js
  /* ланцюг з інерцією; зірочка котиться без ковзання: θ = −(beltTx + X)/R — docs/design/KINEMATICS.md */
  const TURN = 9 * PHYS.pitch;
  let beltPos = 0, beltRaf = 0, beltTx = 0, beltV = 0, beltT = 0, beltSmear = 0, trackP = 0, trackW = 0, spin = NaN, spinOff = 0, spinBlur = 0;
  /* зірочка — від СПРАВЖНЬОГО ходу ланцюга й центру (траки на кидку лише змазані), без ковзання; крок ≤ 15°/кадр —
     нижче половини кроку зубів (20°), щоб не було ефекту «колеса воза». docs/design/KINEMATICS.md */
  /* детермінізм: кут спокою — функція стану (хід ланцюга + центр), не історії. Обертові шари симетричні на SYM = 120°
     (9 зубів, 3 стики), тож борг понад 120°, недокручений на кидку через межу 15°/кадр, списується цілими SYM —
     зображення спокою те саме за тієї ж прокрутки, а докрутка після кидка ≤ 8 кадрів. docs/design/KINEMATICS.md */
  const SYM = 120, ang = () => -(beltPos * PHYS.beltRatio + trackP * trackW) / TURN * 360 + spinOff;
  const putRot = () => track.style.setProperty('--rot', `${(spin % 360).toFixed(2)}deg`);
  const roll = dt => {   // доганяє ang() не швидше 15°/кадр; true — ще доганяє
    const lim = 15 * Math.min(dt, PHYS.dtMax) / 16.7, w = ang() - spin, st = Math.max(-lim, Math.min(lim, w)), r = w - st;
    spin += st; if (Math.abs(r) >= SYM) spinOff -= r - r % SYM; putRot();
    const b = Math.max(0, Math.min(1, (Math.abs(w) / lim - .6) / 1.4));    // змаз вінця: з 9°/кадр, повний — з 30°
    if (Math.abs(b - spinBlur) > .03 || (b === 0) !== (spinBlur === 0)) { spinBlur = b; track.style.setProperty('--spin', b.toFixed(2)); }
    return Math.abs(r) > .01;
  };
  function beltStep(now) {
    const target = sy, dt = beltT ? now - beltT : 16.7; beltT = now;
    const prev = beltPos;
    beltPos = Math.abs(target - beltPos) < .5 ? target : approach(beltPos, target, dt, PHYS.beltTau);
    const raw = (beltPos - prev) * PHYS.beltRatio, { step, smear } = texStep(raw);
    let sm = smear;
    beltTx = (beltTx + step) % TURN;
    beltV = dt > 0 ? step / Math.min(dt, PHYS.dtMax) : 0;               // краплі їдуть з видимим ланцюгом, не зі справжнім
    track.style.setProperty('--tx', `${(-(beltTx % PHYS.pitch)).toFixed(2)}px`);
    const lag = roll(dt);
    if (beltPos === target && !lag) { beltRaf = 0; beltV = 0; beltT = 0; sm = 0; if (spinBlur) { spinBlur = 0; track.style.setProperty('--spin', '0'); } }   // ланцюг став — краплі не їдуть, змаз зник
    else beltRaf = clock.request(beltStep);
    if (sm !== beltSmear && (sm === 0 || Math.abs(sm - beltSmear) > .005)) { beltSmear = sm; track.style.setProperty('--smear', sm.toFixed(3)); }
  }
  function trackRender(p) {
    if (!track) return;
    trackP = p;
    track.style.setProperty('--tp', p.toFixed(4));
    if (Number.isNaN(spin)) { spin = ang(); putRot(); }                    // старт посеред сторінки — одразу кут спокою, без докрутки
    if (!motion()) {
      clock.cancel(beltRaf);
      beltRaf = 0; beltT = 0; beltV = 0; beltPos = sy;
      if (beltSmear) { beltSmear = 0; track.style.setProperty('--smear', '0'); }
      /* пауза/менше руху: без інерції й змазу, але ланцюг і зірочка прив'язані до прокрутки — котиться як шестерня (власник 11.12) */
      beltTx = (sy * PHYS.beltRatio) % TURN;
      track.style.setProperty('--tx', `${(-(beltTx % PHYS.pitch)).toFixed(2)}px`);
      spin = ang(); putRot();
      if (spinBlur) { spinBlur = 0; track.style.setProperty('--spin', '0'); }
    } else if (!beltRaf && (beltPos !== sy || Math.abs(ang() - spin) > .01)) {
      beltRaf = clock.request(beltStep);
    }
    oilFeed(p);
  }
  /* масло: крапля набрякає під ланцюгом і їде разом із ним, тягне в'язку шийку, відривається й падає;
     чорне тіло, дзеркальний відблиск, райдужна плівка по краю. Лише поки ланцюг котиться; rAF спить без крапель. */
  const oil = $('#trackOil'), oilCtx = oil && oil.getContext ? oil.getContext('2d') : null, drops = [];
  let oilRaf = 0, oilLastY = 0, oilW = 0, oilH = 0, oilDpr = 1, oilAcc = 0;
  /** @param {number} [w] @param {number} [h] */   // прочитані в measure до запису
  function oilSize(w, h) {
    if (!oilCtx) return;
    oilDpr = Math.min(2, devicePixelRatio || 1); oilW = w ?? oil.clientWidth; oilH = h ?? oil.clientHeight;
    oil.width = Math.round(oilW * oilDpr); oil.height = Math.round(oilH * oilDpr);
  }
  function oilFeed(p) {
    if (!oilCtx || !motion() || doc.dataset.theme === 'precision') { oilLastY = sy; return; }   // без примусового перерахунку стилів на кадр
    if (!oilW) oilSize();                                                // перший раз; після зміни ширини — measure() на resize
    const v = sy - oilLastY; oilLastY = sy;
    oilAcc += Math.min(Math.abs(v), 160) / 130;                          // ≈ одна крапля на 130 px прокрутки
    while (oilAcc >= 1 && drops.length < 10) {
      oilAcc -= 1;
      drops.push({ x: p * oilW - 6 - Math.random() * 26, y: 0, r: 0, rMax: 2.8 + Math.random() * 1.6,
        phase: 0, t: 0, bead: 270 + Math.random() * 300, vy: 0, vx: 0, rem: 1, life: 0 });
    }
    if (oilAcc > 3) oilAcc = 0;
    if (!oilRaf && drops.length) { oilT = 0; oilRaf = clock.request(oilStep); }
  }
  let oilT = 0;
  function oilBody(c, x, y, r, h) {
    c.beginPath(); c.moveTo(x, y - h);
    c.bezierCurveTo(x + r * .55, y - h * .45, x + r, y - r * .2, x + r, y + r * .15);
    c.bezierCurveTo(x + r, y + r * .85, x - r, y + r * .85, x - r, y + r * .15);
    c.bezierCurveTo(x - r, y - r * .2, x - r * .55, y - h * .45, x, y - h); c.closePath();
  }
  function oilStep(now) {
    const c = oilCtx, k = oilDpr, dt = oilT ? now - oilT : 16.7; oilT = now;
    c.setTransform(k, 0, 0, k, 0, 0); c.clearRect(0, 0, oilW, oilH);
    if (!motion()) { drops.length = 0; oilRaf = 0; return; }                 // пауза/reduced-motion посеред падіння — масло зникає одразу
    for (let i = drops.length - 1; i >= 0; i--) {
      const d = drops[i];
      if (!oilAdvance(d, dt, beltV)) { drops.splice(i, 1); continue; }
      const fade = d.phase === 2 ? Math.max(0, 1 - Math.max(0, d.y - oilH * .45) / (oilH * .55)) : 1;
      if (fade <= 0) { drops.splice(i, 1); continue; }
      const r = d.r, fall = d.phase === 2, h = r, x = d.x, y = d.y, blur = fall ? Math.min(r * 3, d.vy * 16.7) : 0;
      const body = fall ? () => { c.beginPath(); c.ellipse(x, y, r, r * 1.04, 0, 0, Math.PI * 2); } : () => oilBody(c, x, y, r, h);
      c.globalAlpha = fade;
      if (d.phase === 1 || d.rem > 0) {                                  // в'язка шийка: звужується від ланцюга до краплі
        const top = 0, end = d.phase === 1 ? y - h : Math.min(y - h, top + 3 + (1 - d.rem) * 6), w = d.phase === 1 ? r * .55 : r * .4 * d.rem;
        c.fillStyle = '#120C04';
        c.beginPath(); c.moveTo(x - w * 1.6, top); c.quadraticCurveTo(x - w * .35, (top + end) / 2, x - .35, end);
        c.lineTo(x + .35, end); c.quadraticCurveTo(x + w * .35, (top + end) / 2, x + w * 1.6, top); c.closePath(); c.fill();
      }
      if (d.phase === 2 || r > .4) {
        const g = c.createRadialGradient(x - r * .2, y - h * .25, r * .05, x, y + r * .1, h * 1.05);
        g.addColorStop(0, '#3A260A'); g.addColorStop(.45, '#1C1205'); g.addColorStop(.85, '#0A0603'); g.addColorStop(1, '#050302');
        if (blur > .5) {
          const tr = c.createLinearGradient(x, y - blur - r, x, y);
          tr.addColorStop(0, 'rgba(18,12,4,0)'); tr.addColorStop(1, 'rgba(18,12,4,.45)');
          c.fillStyle = tr; c.beginPath(); c.ellipse(x, y - blur / 2, r * .8, blur / 2 + r * .5, 0, 0, Math.PI * 2); c.fill();
        }
        c.fillStyle = g; body(); c.fill();
        const ca = c.createRadialGradient(x + r * .1, y + r * .5, 0, x + r * .1, y + r * .5, r * .75);
        ca.addColorStop(0, "rgba(196,128,28,.55)"); ca.addColorStop(1, "rgba(196,128,28,0)");
        c.fillStyle = ca; body(); c.fill();
        c.fillStyle = 'rgba(255,248,232,.78)';
        c.beginPath(); c.ellipse(x - r * .36, y - h * .2, r * .13, r * .22, -.5, 0, Math.PI * 2); c.fill();
        c.fillStyle = 'rgba(255,248,232,.16)';
        c.beginPath(); c.ellipse(x - r * .15, y - h * .05, r * .5, r * .55, -.4, 0, Math.PI * 2); c.fill();
      }
    }
    c.globalAlpha = 1;
    oilRaf = drops.length ? clock.request(oilStep) : (c.clearRect(0, 0, oilW, oilH), 0);
  }
  function trackStations() {
    if (!trackStops) return;
    const names = { roboty: 'Роботи', tekhnika: 'Техніка', cina: 'Ціна', materialy: 'Матеріали', dokaz: 'Кадри', geo: 'Де працюємо', zapyt: 'Заявка' };
    const list = secTops.filter(s => names[s.id]);
    trackStops.replaceChildren(...list.map((s, i) => {
      const li = document.createElement('li'), a = document.createElement('a');
      a.href = '#' + s.id; a.tabIndex = -1; a.dataset.n = String(i + 1).padStart(2, '0'); a.dataset.name = names[s.id];
      li.style.left = (clamp(s.top / docMax, 0, 1) * 100).toFixed(2) + '%'; li.append(a); return li;
    }));
  }
  let gaugeP = 0, liftTimer = 0;
  /* клік по вантажу: відчіпляється й падає туди, де стояв. Гак — декоративний <i>, тому слухаємо саме нижню частину (вантаж нижче 58 px). */
  gFloat.addEventListener('click', e => {
    if (!gauge.classList.contains('has-load') || e.offsetY < 58) return;
    gauge.classList.remove('has-load', 'is-lifting');
    const fall = (1 - gaugeP) * gauge.clientHeight;
    if (!motion() || fall < 4) { gauge.classList.add('is-splat'); return; }
    gauge.style.setProperty('--drop', (-fall).toFixed(1) + 'px');
    gauge.style.setProperty('--drop-t', (.25 + Math.sqrt(fall) / 40).toFixed(2) + 's');   // t ∝ √h, як у вільному падінні
    gauge.classList.add('is-falling');
  });
  gauge.addEventListener('animationend', e => {
    if (e.animationName !== 'load-drop') return;
    gauge.classList.remove('is-falling');
    gauge.classList.add('is-splat');
  });
  function gaugeRender(y) {
    const p = clamp(y / docMax, 0, 1);
    nav.style.setProperty('--sp', p.toFixed(4));
    trackRender(p);
    gFloat.style.transform = `translate3d(0,${(p * gaugeH).toFixed(1)}px,0)`;
    gOut.value = (p === 0 ? '0,0' : '−' + (p * 6).toFixed(1).replace('.', ',')) + ' м';
    gauge.classList.toggle('is-on', y > 80);
    if (p >= .985 && !gauge.classList.contains('is-falling')) {   // гак дійшов до низу — вантаж підчеплено й далі їде з гаком
      if (gauge.classList.contains('is-splat')) { gauge.classList.remove('is-splat'); gauge.classList.add('is-mush'); }   // після падіння гак підбирає знаки долара
      gauge.classList.add('has-load');
    }
    if (motion() && p < gaugeP - .0004 && gauge.classList.contains('has-load')) {   // підйом: вантаж махає й губить монети, поки гак іде вгору
      gauge.classList.add('is-lifting');
      clearTimeout(liftTimer);
      liftTimer = setTimeout(() => gauge.classList.remove('is-lifting'), 650);
    }
    gaugeP = p;
    let active = secTops[0] ? secTops[0].id : '';
    for (const s of secTops) if (s.top <= y + vh * .42) active = s.id;
    gStops.forEach(a => a.classList.toggle('is-on', a.getAttribute('href').slice(1) === active));
    navLinks.forEach(a => a.classList.toggle('is-on', a.getAttribute('href') === '#' + active));
  }

  /* ───── РЕНДЕР: один контур на подію скролу ───── */
  let ticking = false;
  function render() {
    ticking = false;
    const y = sy;
    const heroVisible = heroInView();
    if (heroVisible !== heroWasVisible) {
      heroWasVisible = heroVisible;
      syncHeroLogo();
    }
    heroRender(y); syncHeroVideo(); sparkWake();
    gaugeRender(y);
    nav.classList.toggle('is-solid', y > 40);
    const dy = y - lastY;
    if (menu.hidden) {
      if (dy > 2 && y > 160 && !navHidden) { navHidden = true; nav.classList.add('is-hidden'); }
      else if ((dy < -2 || y < 160) && navHidden) { navHidden = false; nav.classList.remove('is-hidden'); }
    }
    if (track) track.classList.toggle('is-up', navHidden);   // після рішення про шапку: ланцюг іде за нею
    lastY = y;
  }
  const onScroll = () => { sy = scrollY; if (!ticking) { ticking = true; requestAnimationFrame(render); } };
  addEventListener('scroll', onScroll, { passive: true });
  let rT, syncCineProfile = () => {};
  addEventListener('resize', () => {
    clearTimeout(rT);
    rT = setTimeout(() => {
      if (!mobileLayout() && !menu.hidden) openMenu(false, false);
      profile(); measure(); render(); syncCineProfile();
    }, 120);
  });

  /* ───── ПОЯВА СЕКЦІЙ, ЛІЧИЛЬНИКИ, МАРШРУТИ ───── */
  const rio = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(e => {
    if (!e.isIntersecting) return;
    const t = /** @type {HTMLElement} */ (e.target);
    t.classList.add('is-in'); if (rio) rio.unobserve(t);
    $$('[data-count]', e.target).forEach(countUp);
    if (t.dataset.count !== undefined) countUp(t);
  }), { threshold: 0, rootMargin: '20% 0px 20% 0px' }) : null;   // симетрична зона появи: стрибок до центру високої сітки не пропускає заголовок
  function reveal(root) {
    $$('.rv', root || document).forEach(node => { if (!rio || !motion()) node.classList.add('is-in'); else rio.observe(node); });
    $$('[data-count]', root || document).forEach(node => { if (node.closest('.rv')) return; if (!rio || !motion()) countUp(node); else rio.observe(node); });   /* лічильники поза .rv (герой) */
  }
  function countUp(node) {
    if (node.dataset.done) return; node.dataset.done = '1';
    const to = parseFloat(node.dataset.count), suf = node.dataset.suffix || '', dur = 1400, t0 = performance.now();
    if (!motion()) { node.textContent = fmt(to) + suf; return; }
    const step = t => { const k = motion() ? ease(clamp((t - t0) / dur, 0, 1)) : 1; node.textContent = fmt(to * k) + suf; if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }

  /* ───── ПАРК ───── */
  const catName = id => (D.cats.find(c => c.id === id) || {}).name || '';
  const unitPurpose = u => /мульчер/i.test(u.name) ? 'Мульчування порослі.' :
    /дробарк/i.test(u.name) ? 'Дроблення бетону й каменю.' :
      (D.cats.find(c => c.id === u.cat) || {}).lead || 'Підберемо комплектацію під ваше завдання.';
  // Шильд: тип машини й модель окремо (модель починається з першого слова з цифрою чи латиницею); textContent h3 = u.name.
  const unitTitle = name => {
    const m = name.match(/^(.*?)\s+([0-9A-Za-zÀ-ž].*)$/u);
    return m ? el('h3', null, el('span', { class: 'unit__kind' }, m[1]), ' ', el('span', { class: 'unit__model' }, m[2]))
      : el('h3', null, el('span', { class: 'unit__model' }, name));
  };
  function renderPark() {
    const grid = $('#park'), chips = $('#chips');
    const counts = {};
    D.fleet.forEach(u => counts[u.cat] = (counts[u.cat] || 0) + 1);
    const chip = (cat, name, n, on) => el('button', { class: 'chip', type: 'button', 'data-cat': cat, 'aria-pressed': String(on) }, name, ' ', el('span', { class: 'num' }, String(n)));
    fill(chips, chip('all', 'Уся техніка', D.fleet.length, true), D.cats.map(c => chip(c.id, c.name, counts[c.id] || 0, false)));
    fill(grid, D.fleet.map((u, i) => el('article', { class: 'unit rv rv--scale', style: { '--d': `${(i % 8) * 60}ms` }, 'data-cat': u.cat, 'data-id': u.id },
      el('figure', null,
        el('img', { src: u.img, alt: u.name, width: 800, height: 600, loading: 'lazy', decoding: 'async' }),
        el('span', { class: 'unit__bp', 'aria-hidden': 'true' }),
        el('span', { class: 'unit__cat' }, catName(u.cat)),
        el('button', { class: 'unit__pass', type: 'button', 'data-pass': u.id, 'aria-haspopup': 'dialog', 'aria-label': `Схема й характеристики: ${u.name}` }, 'Схема')),
      el('div', { class: 'unit__body' }, unitTitle(u.name),
        u.specs.length ? el('dl', { class: 'unit__specs' }, u.specs.map(sp => el('div', null, el('dt', null, sp.k), el('dd', null, sp.v))))
          : el('p', { class: 'unit__purpose' }, unitPurpose(u))),
      el('div', { class: 'unit__foot' },
        el('div', null,
          el('p', { class: 'unit__price is-neg' }, 'Договірна'),
          el('a', { class: 'unit__estimate', href: '#cina', 'data-estimate-machine': u.id,
            'aria-label': `Запитати кошторис для ${u.name}` }, 'Кошторис')),
        el('button', { class: 'btn btn--sm', type: 'button', 'data-req': u.cat === 'trans' ? 'transport' : 'rent', 'data-subject': u.name }, 'У заявку')),
      el('p', { class: 'unit__status', role: 'status' }))));
    const reveal1 = b => { if (chips.scrollWidth > chips.clientWidth + 1) b.scrollIntoView({ inline: 'center', block: 'nearest', behavior: motion() ? 'smooth' : 'auto' }); };
    chips.addEventListener('focusin', e => { const b = e.target.closest('.chip'); if (b) reveal1(b); });   // Tab не лишає фокус за краєм (аудит a5951a5: 107 px поза контейнером на 390)
    chips.addEventListener('click', e => {
      const b = e.target.closest('.chip'); if (!b) return;
      reveal1(b);
      if (b.getAttribute('aria-pressed') === 'true') return;            // аудит 13.12 (Ф7): та сама категорія — без перерендеру й мерехтіння
      $$('.chip', chips).forEach(c => c.setAttribute('aria-pressed', String(c === b)));
      const cat = b.dataset.cat;
      $$('.unit', grid).forEach((u, i) => { u.hidden = !(cat === 'all' || u.dataset.cat === cat); if (!u.hidden) { u.classList.remove('is-in'); u.style.setProperty('--d', `${(i % 8) * 50}ms`); requestAnimationFrame(() => requestAnimationFrame(() => u.classList.add('is-in'))); } });
      requestAnimationFrame(() => setTimeout(measure, 0));               // Ф7: розкладку міряємо ПІСЛЯ того, як новий фільтр намальовано (рецензія PR 188: rAF — ще до paint)
    });
    if (finePointer) grid.addEventListener('pointermove', e => {         /* нахил картки за вказівником */
      if (!motion() || doc.dataset.theme === 'precision') return;
      const u = e.target.closest('.unit'); if (!u) return;
      const r = u.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
      u.style.setProperty('--ry', `${(x * 7).toFixed(2)}deg`); u.style.setProperty('--rx', `${(-y * 7).toFixed(2)}deg`);
    });
    initBlueprints(grid);
    grid.addEventListener('pointerleave', e => { $$('.unit', grid).forEach(u => { u.style.removeProperty('--rx'); u.style.removeProperty('--ry'); }); }, true);
    grid.addEventListener('pointerout', e => { const u = e.target.closest('.unit'); if (u && !u.contains(e.relatedTarget)) { u.style.removeProperty('--rx'); u.style.removeProperty('--ry'); } });
  }

  /* ───── СХЕМА КЛАСУ МАШИНИ ───── */
  /* креслення — лише на намір (наведення на парк, «Схема»): поза критичним бюджетом байтів; у бандлі вже вбудовано */
  /* JS_NOTES §3 */
  const ttPolicy = window.trustedTypes && window.trustedTypes.createPolicy
    ? window.trustedTypes.createPolicy('pbt', { createScriptURL: u => { if (u !== 'js/blueprint.js' && u !== 'js/assistant.js') throw new TypeError('script URL'); return u; } }) : null;
  let bpLoad = /** @type {Promise<any>|null} */ (null);
  const loadBP = () => window.PBTBlueprint ? Promise.resolve(window.PBTBlueprint) : (bpLoad = bpLoad || new Promise((ok, fail) => {
    const s = document.createElement('script'); s.src = /** @type {any} */ (ttPolicy ? ttPolicy.createScriptURL('js/blueprint.js') : 'js/blueprint.js');
    const unavailable = () => { bpLoad = null; s.remove(); fail(new Error('blueprint')); };
    s.onload = () => window.PBTBlueprint ? ok(window.PBTBlueprint) : unavailable();
    s.onerror = unavailable;
    document.head.appendChild(s);
  }));
  const unitById = id => D.fleet.find(x => x.id === id);
  /* штрихування заново при кожному наведенні: прибрати клас, змусити перерахунок, повернути */
  const replay = svg => { if (!motion()) return; svg.classList.remove('bp-anim'); void svg.getBoundingClientRect(); svg.classList.add('bp-anim'); };
  function initBlueprints(grid) {
    if (finePointer) grid.addEventListener('pointerover', e => {
      const fig = e.target.closest('.unit figure'); if (!fig || fig.contains(e.relatedTarget)) return;
      const host = $('.unit__bp', fig), card = fig.closest('.unit'); if (!host || !card) return;
      loadBP().then(BP => {
        if (!host.firstChild) { const u = unitById(card.dataset.id), r = u && BP.draw(u); if (!r) return; host.appendChild(r.svg); }
        if (fig.matches(':hover')) replay(host.firstChild);
      }, () => {});
    });
    grid.addEventListener('focusin', e => { if (e.target.closest('[data-pass]')) loadBP().catch(() => {}); });   // клавіатура: модуль їде, поки фокус на кнопці
    grid.addEventListener('click', e => {
      const b = e.target.closest('[data-pass]');
      if (!b) return;
      const status = $('.unit__status', b.closest('.unit'));
      status.textContent = '';
      loadBP().then(BP => openPassport(BP, b.dataset.pass), () => {
        status.textContent = 'Схема тимчасово недоступна. Спробуйте ще раз.';
      });
    });
  }
  const pass = $('#passport');
  function openPassport(BP, id) {
    const u = unitById(id); if (!u || !pass || pass.open || typeof pass.showModal !== 'function') return;
    const r = BP.draw(u, { angle: 38 }); if (!r) return;
    const n = D.fleet.indexOf(u) + 1, total = D.fleet.length;
    $('#passCode').textContent = `ПБ · ${u.id.toUpperCase()} · арк. ${String(n).padStart(2, '0')}/${total}`;
    $('#passTitle').textContent = u.name;
    $('#passCls').textContent = `${r.cls} · контур класу, масштаб умовний`;
    const draw = $('#passDraw'); draw.replaceChildren(r.svg);
    const reachBox = $('#passReach'), angle = $('#passAngle');
    reachBox.hidden = !(r.setAngle && r.boom);
    if (!reachBox.hidden) {
      const upd = () => {
        const a = angle.valueAsNumber, m = r.setAngle(a);
        $('#passAngleOut').textContent = `${a}°`;
        $('#passReachOut').textContent = m ? `Виліт ${m.r.toLocaleString('uk-UA')} м · оголовок на ${m.h.toLocaleString('uk-UA')} м вище п’яти стріли` : '';
      };
      angle.value = '38'; angle.oninput = upd; upd();
    }
    const rows = [['Найменування', u.name], ['Клас', r.cls]].concat((u.specs || []).map(x => [x.k, x.v]))
      .concat([['Вартість', 'Договірна'], ['Аркуш', `${n} з ${total}`], ['Виконавець', 'ПЛЕЙНБУД · Полтава']]);
    $('#passStamp').replaceChildren(...rows.map(([k, v]) => el('tr', null, el('th', { scope: 'row' }, k), el('td', null, v))));
    const req = $('#passReq'); req.dataset.req = u.cat === 'trans' ? 'transport' : 'rent'; req.dataset.subject = u.name;
    pass.showModal();
    replay(r.svg);
  }
  if (pass) {
    pass.addEventListener('click', e => {
      if (e.target === pass || e.target.closest('[data-pass-close]') || e.target.closest('[data-req]')) pass.close();
      else if (e.target.closest('#passPrint')) window.print();
    });
  }

  /* ───── АСИСТЕНТ 24/7: модуль і стилі — лише на намір, поза critical-бюджетом ───── */
  let aiLoad = /** @type {Promise<any>|null} */ (null);
  document.addEventListener('click', e => {
    const b = /** @type {HTMLElement|null} */ (/** @type {HTMLElement} */ (e.target).closest('[data-assist]')); if (!b) return;
    aiLoad = aiLoad || new Promise((ok, fail) => {
      const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = 'css/assistant.css'; document.head.appendChild(l);
      const s = document.createElement('script'); s.src = /** @type {any} */ (ttPolicy ? ttPolicy.createScriptURL('js/assistant.js') : 'js/assistant.js');
      s.onload = () => window.PBTAssist ? ok(window.PBTAssist) : fail(); s.onerror = () => { aiLoad = null; s.remove(); fail(); };
      document.head.appendChild(s);
    });
    aiLoad.then(A => A.open(b), () => { location.href = 'tel:+380675550317'; });
  });

  /* ───── РОБОТИ: відео на картках ───── */
  function renderJobs() {
    $$('#jobs .job').forEach((job, i) => {
      job.classList.add('rv'); job.style.setProperty('--d', `${i * 90}ms`);
      const v = $('video', job); if (v) watchVideo(job);
    });
  }

  /* ───── БРИФ КОШТОРИСУ: збирає текст запиту (ціну не рахує — її погоджує власник) ───── */
  const briefTasks = {
    rent: ['Що треба зробити', 'Наприклад, викопати траншею', 'Обсяг і доступ до об’єкта', 'Наприклад, 60 м траншеї, вузький заїзд'],
    material: ['Який матеріал потрібен', 'Наприклад, гранітний щебінь 5–20 мм', 'Обсяг і умови розвантаження', 'Наприклад, 20 т, самоскид має заїхати у двір'],
    transport: ['Що та куди потрібно перевезти', 'Наприклад, екскаватор з Полтави до Миргорода', 'Маса, габарити й умови завантаження', 'Наприклад, 22 т, техніка заїжджає на трал самостійно'],
    other: ['Опишіть завдання', 'Наприклад, підготувати ділянку до будівництва', 'Обсяг, етапи й обмеження', 'Наприклад, корчування, планування, вивезення ґрунту']
  };
  const fleetRequestKind = u => u.cat === 'trans' ? 'transport' : 'rent';

  function renderBrief() {
    const brief = $('#calcForm'), kind = $('#cKind'), machine = $('#cMachine');
    const task = $('#cTask'), place = $('#cPlace'), date = $('#cDate'), detail = $('#cDetail'), error = $('#cError');
    let route = /** @type {{city: string, text: string}|null} */ (null);
    function syncBrief() {
      const [taskLabel, taskHint, detailLabel, detailHint] = briefTasks[kind.value];
      $('#cTaskLabel').textContent = taskLabel;
      task.placeholder = taskHint;
      $('#cDetailLabel').textContent = detailLabel;
      detail.placeholder = detailHint;
      const units = D.fleet.filter(u => fleetRequestKind(u) === kind.value);
      $('#cMachineField').hidden = !units.length;
      machine.disabled = !units.length;
      const selected = machine.value;
      fill(machine, el('option', { value: '' }, 'Потрібна порада'), units.map(u => el('option', { value: u.id }, u.name)));
      machine.value = units.some(u => u.id === selected) ? selected : '';
      showMachine();
    }
    function showMachine() {
      const summary = $('#cMachineSummary');
      summary.hidden = !machine.value;
      summary.textContent = machine.value ? machine.selectedOptions[0].textContent : '';
    }
    function openBrief() {
      navigateTo('#cina');
      focusRequest(task);
    }
    function showError(message) {
      error.textContent = message;
      error.hidden = !message;
    }
    brief.addEventListener('input', () => showError(''));
    kind.addEventListener('change', syncBrief);
    machine.addEventListener('change', showMachine);
    const dateBounds = input => { input.min = kyivToday(); input.max = kyivLastDate(); };
    [date, $('#date')].filter(Boolean).forEach(input => { dateBounds(input); input.addEventListener('focus', () => dateBounds(input)); });
    $('#park').addEventListener('click', event => {
      const link = event.target.closest('[data-estimate-machine]');
      if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const unit = D.fleet.find(u => u.id === link.dataset.estimateMachine);
      if (!unit) return;
      event.preventDefault();
      kind.value = fleetRequestKind(unit);
      syncBrief();
      machine.value = unit.id;
      showMachine();
      openBrief();
    });
    $('#geoInfo').addEventListener('click', event => {
      const button = event.target.closest('.geo__calc');
      if (!button) return;
      const city = button.dataset.city;
      const km = button.dataset.km;
      place.value = city;
      route = km ? { city, text: `Орієнтир маршруту ${D.routes.from} → ${city}: ${fmt(Number(km))} км` } : null;
      openBrief();
    });
    place.addEventListener('input', () => { route = null; });
    brief.addEventListener('submit', event => {
      event.preventDefault();
      const subject = task.value.trim();
      const startDate = V.date(date.value);
      if (subject.length < 2 || startDate === null) {
        showError(subject.length < 2 ? 'Опишіть завдання кількома словами.' : 'Оберіть сьогоднішню або пізнішу дату.');
        (subject.length < 2 ? task : date).focus();
        return;
      }
      const city = place.value.trim();
      const info = [
        machine.value && `Обрана машина: ${machine.selectedOptions[0].textContent}`,
        detail.value.trim(),
        route && route.city === city && route.text,
        $('#cFlexible').checked && 'Дата гнучка, якщо це зменшить вартість.'
      ].filter(Boolean).join('\n');
      showError(transferBrief(kind.value, { subject, place: city, date: startDate }, info));
    });
    syncBrief();
    $('#calcUnavailable').hidden = true;
    $('#cOrder').disabled = false;
  }

  /* ───── МАТЕРІАЛИ, ДОКАЗ, ГЕОГРАФІЯ ───── */
  const x2 = src => /^media\/.+\.webp$/.test(src) ? `${src} 1x, ${src.replace(/\.webp$/, '@2x.webp')} 2x` : null;   // data:URI однофайлової збірки — без srcset
  function renderMats() {
    fill($('#mats'), el('div', { class: 'tiles' }, D.materials.map((m, i) => el('article', { class: 'tile rv', style: { '--d': `${(i % 4) * 80}ms` } },
      el('figure', null, el('img', { src: m.img, srcset: x2(m.img), alt: m.name, width: 639, height: 396, loading: 'lazy', decoding: 'async' }), el('span', { class: 'tile__group' }, m.group)),
      el('div', { class: 'tile__body' }, el('h3', null, m.name), el('p', { class: 'tile__price' }, 'Договірна'),
        el('p', { class: 'tile__doc' }, `У каталозі: ${m.doc.replace(/(\d)–(\d)/g, '$1\u2060–\u2060$2')}`), el('button', { class: 'btn btn--sm tile__order', type: 'button', 'data-req': 'material', 'data-subject': m.name }, 'У заявку'))))));
  }
  function renderProof() {
    const standalone = window.PBT_BUNDLE && !D.mp4Only;
    fill($('#reel'), D.proof.map((p, i) => el(standalone ? 'article' : 'a', {
      class: 'proof-card rv', style: { '--d': `${(i % 3) * 90}ms` },
      href: standalone ? null : (proofUrl(p.url) || '#roboty'), target: standalone ? null : '_blank', rel: standalone ? null : 'noopener',
      'aria-label': `${p.t}: ${p.s}${standalone ? '' : ' — відкрити відео'}` },
    el('figure', null, el('img', { src: p.poster, alt: '', width: 640, height: 360, loading: 'lazy', decoding: 'async' }),
      el('video', { 'data-video': p.video, 'data-poster': p.poster, 'aria-hidden': 'true', tabindex: '-1' }),
      standalone ? null : el('i', { 'aria-hidden': 'true' }),
      el('figcaption', null, el('b', null, p.t), el('span', null, p.s))))));
    $$('#reel .proof-card').forEach(watchVideo);
  }
  /* назви областей поза зоною виїзду — українською (у SVG-джерелі вони англійською, аудит п.41) */
  const OBL_UA = { 'Autonomous Republic of Crimea': 'Автономна Республіка Крим', 'Sevastopol': 'Севастополь', 'Chernivtsi Oblast': 'Чернівецька область',
    'Donetsk Oblast': 'Донецька область', 'Ivano-Frankivsk Oblast': 'Івано-Франківська область', 'Kherson Oblast': 'Херсонська область',
    'Khmelnytskyi Oblast': 'Хмельницька область', 'Luhansk Oblast': 'Луганська область', 'Lviv Oblast': 'Львівська область',
    'Mykolaiv Oblast': 'Миколаївська область', 'Odessa Oblast': 'Одеська область', 'Rivne Oblast': 'Рівненська область', 'Sumy Oblast': 'Сумська область',
    'Ternopil Oblast': 'Тернопільська область', 'Vinnytsia Oblast': 'Вінницька область', 'Volyn Oblast': 'Волинська область', 'Zakarpattia Oblast': 'Закарпатська область' };
  const geoIndex = {};
  const geoBand = (ua, home, R) => (ua === home ? '0' : !R[ua] ? '' : String(R[ua].km <= 200 ? 1 : R[ua].km <= 250 ? 2 : R[ua].km <= 350 ? 3 : 4));
  function renderGeo() {
    const home = 'Полтавська', svg = $('#geoMap svg');
    const list = $('#geoList');
    const R = (D.routes && D.routes.to) || {};
    // за відстанню від бази; пояс відстані (0 — база) кодує колір на карті, у списку й легенді
    const km = r => (r === home ? -1 : R[r] ? R[r].km : Infinity);
    const regions = D.regions.slice().sort((a, b) => km(a) - km(b));
    fill(list, regions.map((r, i) => el('li', { class: r === home ? 'rv home' : 'rv', 'data-band': geoBand(r, home, R), style: { '--d': `${i * 50}ms` } },
      el('button', { class: 'geo__pick', type: 'button', 'data-ua': r, 'aria-pressed': 'false', 'aria-controls': 'geoInfo' },
        el('b', null, `${r} область`), el('span', null, r === home ? 'база · Полтава' : R[r] ? [el('em', null, fmt(R[r].km)), ' км'] : 'за запитом')))));
    if (!svg) return;
    $('#geoMap').classList.add('rv');
    const hov = $('#geoHover');
    svg.addEventListener('pointerover', e => { const p = e.target.closest('.obl'); if (!p) return; hov.textContent = p.dataset.ua ? `${p.dataset.ua} область — ${p.dataset.ua === home ? 'база' : 'виїзд за погодженням'}` : `${OBL_UA[p.dataset.name] || 'Регіон'} — за запитом`; });
    svg.addEventListener('pointerout', () => { hov.textContent = ''; });
    initRoutes(svg, list, home);
    /* JS_NOTES §4 */
    const NS = 'http://www.w3.org/2000/svg';
    const qlen = (x0, y0, x1, y1, qx, y2) => { let L = 0, px = x0, py = y0; for (let k = 1; k <= 24; k++) { const t = k / 24, u = 1 - t, x = u * u * x0 + 2 * u * t * x1 + t * t * qx, y = u * u * y0 + 2 * u * t * y1 + t * t * y2; L += Math.hypot(x - px, y - py); px = x; py = y; } return L; };
    function mount(map) {
      if (!map || !Array.isArray(map.regions) || svg.querySelector('.obl')) return;
      const shapes = document.createDocumentFragment();
      for (const r of map.regions) {
        const p = document.createElementNS(NS, 'path');
        p.setAttribute('class', r.served ? 'obl served' : 'obl'); p.setAttribute('d', r.d);
        p.dataset.name = r.name; p.dataset.ua = r.ua;
        if (r.ua === home) p.classList.add('home');
        if (r.served) p.dataset.band = geoBand(r.ua, home, R);
        shapes.appendChild(p);
      }
      svg.appendChild(shapes);
      const homeR = map.regions.find(r => r.ua === home); if (!homeR) return;
      const [hx, hy] = homeR.c;
      const served = map.regions.filter(r => r.served && r.ua && r.ua !== home && r.name !== 'Kyiv');
      const g = document.createElementNS(NS, 'g'); g.setAttribute('class', 'routes');
      served.forEach((r, i) => {
        const [x, y] = r.c, mx = (hx + x) / 2, my = (hy + y) / 2 - Math.abs(x - hx) * .18 - 14;
        const path = document.createElementNS(NS, 'path');
        path.setAttribute('d', `M${hx.toFixed(1)},${hy.toFixed(1)} Q${mx.toFixed(1)},${my.toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`);
        path.setAttribute('class', 'route'); path.dataset.ua = r.ua; path.dataset.band = geoBand(r.ua, home, R);
        path.style.setProperty('--len', qlen(hx, hy, mx, my, x, y).toFixed(1)); path.style.setProperty('--d', `${.2 + i * .12}s`);
        g.appendChild(path);
      });
      const ring = document.createElementNS(NS, 'circle'); ring.setAttribute('class', 'beacon-ring'); ring.setAttribute('cx', String(hx)); ring.setAttribute('cy', String(hy)); ring.setAttribute('r', '9');
      const dot = document.createElementNS(NS, 'circle'); dot.setAttribute('class', 'beacon'); dot.setAttribute('cx', String(hx)); dot.setAttribute('cy', String(hy)); dot.setAttribute('r', '6');
      g.append(ring, dot); svg.appendChild(g);
      map.regions.forEach(r => { if (r.ua && r.name !== 'Kyiv') geoIndex[r.ua] = r; });
      svg.dataset.ready = '1';
      svg.dispatchEvent(new Event('mapready'));             // вибір, зроблений до приходу контурів, застосовується до них
    }
    const load = () => D.geoMap ? mount(D.geoMap)
      : fetch('media/map/oblasts.json', { credentials: 'same-origin' }).then(r => (r.ok ? r.json() : null)).then(mount, () => { /* без карти лишається список областей */ });
    if ('IntersectionObserver' in window) {
      const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); load(); } }, { rootMargin: '150% 0px' });
      io.observe($('#geoMap'));
    } else load();
  }

  /* ───── МАРШРУТИ ───── */
  function initRoutes(svg, list, home) {
    const info = $('#geoInfo'), R = D.routes && D.routes.to; if (!info || !R) return;
    const geo = info.closest('.geo');
    // панель — під обраним рядком; мітка «місто · км» — на карті
    const place = li => (li ? li.append(info) : list.after(info));
    const mk = t => document.createElementNS('http://www.w3.org/2000/svg', t);   // атрибути — лише літеральні імена (tools/dom_sinks.py)
    function mark(ua) {
      const r = R[ua], reg = r && geoIndex[ua]; let g = svg.querySelector('.dest');
      if (!reg) { if (g) g.remove(); return; }
      if (!g) { g = svg.appendChild(mk('g')); g.setAttribute('class', 'dest'); }
      g.dataset.band = geoBand(ua, home, R);
      const [x, y] = reg.c, c = mk('circle'), t = mk('text');
      c.setAttribute('cx', String(x)); c.setAttribute('cy', String(y)); c.setAttribute('r', '7');
      t.setAttribute('x', String(x)); t.setAttribute('y', String(y - 16)); t.setAttribute('text-anchor', x > 820 ? 'end' : x < 180 ? 'start' : 'middle');
      t.textContent = `${r.city} · ${fmt(r.km)} км`;
      g.replaceChildren(c, t);
    }
    function bring(n) {
      const b = n.getBoundingClientRect();
      if (b.top < 80 || b.bottom > innerHeight - 80) n.scrollIntoView({ block: 'nearest', behavior: motion() ? 'smooth' : 'auto' });
    }
    function away(name) {
      $$('.geo__pick', list).forEach(b => { b.setAttribute('aria-pressed', 'false'); b.parentNode.classList.remove('is-sel'); });
      $$('.is-sel', svg).forEach(n => n.classList.remove('is-sel'));
      geo.classList.remove('has-sel'); mark();
      info.replaceChildren(el('p', { class: 'geo__leg' }, name), el('p', { class: 'geo__cost' }, 'Поза основною зоною. Вкажіть адресу — перевіримо подачу.'),
        el('button', { class: 'btn btn--sm geo__calc', type: 'button', 'data-city': name }, 'Вказати область у запиті'));
      place(); info.hidden = false; bring(info);
    }
    function pick(ua, fromMap) {
      const r = R[ua], isHome = ua === home;
      $$('.geo__pick', list).forEach(b => { const on = b.dataset.ua === ua; b.setAttribute('aria-pressed', String(on)); b.parentNode.classList.toggle('is-sel', on); });
      $$('.route', svg).forEach(p => p.classList.toggle('is-sel', p.dataset.ua === ua));
      $$('.obl', svg).forEach(p => p.classList.toggle('is-sel', p.dataset.ua === ua));
      const rt = svg.querySelector('.routes'); if (rt) $$('.obl.is-sel', svg).forEach(n => svg.insertBefore(n, rt));   // поверх сусідів
      geo.classList.toggle('has-sel', !!r);
      const kids = [];
      if (isHome) {
        kids.push(el('p', { class: 'geo__leg' }, 'Полтава · база'),
          el('p', { class: 'geo__cost' }, 'Можливість виїзду та вартість подачі погоджуємо за адресою.'),
          el('button', { class: 'btn btn--sm geo__calc', type: 'button', 'data-city': D.routes.from }, 'Використати місто в запиті'));
      } else if (r) {
        kids.push(el('p', { class: 'geo__leg' }, `${D.routes.from} → ${r.city}`),
          el('p', { class: 'geo__km' }, [el('b', null, fmt(r.km)), ' км дорогою']),
          el('p', { class: 'geo__cost' }, 'Орієнтир до міста. Маршрут до об’єкта та вартість подачі погоджуємо за адресою.'),
          el('button', { class: 'btn btn--sm geo__calc', type: 'button', 'data-city': r.city, 'data-km': String(r.km) }, 'Використати місто в запиті'),
          el('p', { class: 'geo__src' }, `Відстань: ${D.routes.source}, ${D.routes.date.split('-').reverse().join('.')}.`));
      }
      info.replaceChildren(...kids);
      info.hidden = false;
      mark(ua);
      const b = $(`.geo__pick[data-ua="${ua}"]`, list);
      place(b && b.parentNode); if (fromMap) bring(b || info);
    }
    list.addEventListener('click', e => { const b = e.target.closest('.geo__pick'); if (b) pick(b.dataset.ua); });
    svg.addEventListener('mapready', () => { const b = $('.geo__pick[aria-pressed="true"]', list); if (b) pick(b.dataset.ua); });
    svg.addEventListener('click', e => {
      const p = e.target.closest('.obl'), ua = p && p.dataset.ua;
      if (ua && (R[ua] || ua === home)) pick(ua, true); else if (p && !p.classList.contains('served')) away(OBL_UA[p.dataset.name] || 'Область');
    });
  }

  /* External links from configuration: https only, parsed by the platform, not by a prefix check. */
  function httpsUrl(value) {
    try { const u = new URL(String(value)); return u.protocol === 'https:' && !/["'<>\s]/.test(String(value)) ? u.href : null; } catch { return null; }
  }

  function proofUrl(value) {
    // Rebranded cards open the existing local clips; source attribution stays in provenance.
    const text = String(value || '');
    return /^media\/video\/[a-z0-9-]+\.mp4$/.test(text) ? text : httpsUrl(text);
  }

  /* ───── КОНФІГУРАЦІЯ БІЗНЕСУ: /api/config → канали, підвал (fallback — вбудовані дані) ───── */
  function applyBusiness(b) {
    const c = b.contacts || {};
    const tel = p => p ? `tel:${String(p).replace(/[^+\d]/g, '')}` : '#zapyt';
    const phoneHref = tel(c.phone);
    $$('[data-phone]').forEach(a => { a.textContent = phoneHuman(c.phone) || 'Телефон уточнюється'; if (a.tagName === 'A') a.href = phoneHref; });
    $$('[data-phone-action]').forEach(a => {
      a.hidden = !c.phone;
      if (c.phone) a.href = phoneHref;
      else a.removeAttribute('href');
    });
    /* другий телефон не наданий — у розмітці <span>-заготовка: <a> без href псувало crawlable-anchors */
    $$('[data-phone2]').forEach(node => {
      const present = !!c.phone2, row = node.closest('[data-phone2-row]') || node;
      row.hidden = !present; node.textContent = phoneHuman(c.phone2) || '';
      if (!present) return;
      let a = node;
      if (node.tagName !== 'A') { a = document.createElement('a'); a.className = node.className; a.dataset.phone2 = ''; a.textContent = node.textContent; node.replaceWith(a); }
      a.href = tel(c.phone2);
    });
    // аудит 10.12: без ?&=%# — інакше «a@b?bcc=x» дописав би заголовки листа в mailto:
    const email = typeof c.email === 'string' && /^[^\s@"<>?&=%#]+@[^\s@"<>?&=%#]+\.[^\s@"<>?&=%#]+$/.test(c.email) ? c.email : '';
    $$('[data-email]').forEach(a => {
      a.hidden = !email; a.textContent = email;
      if (a.tagName === 'A') { if (email) a.href = `mailto:${email}`; else a.removeAttribute('href'); }
    });
    $$('[data-brand]').forEach(e => e.textContent = b.brand?.nameUk || 'ПЛЕЙНБУД');
    const requisites = { director: b.director, 'bank-name': b.bank?.name, 'bank-iban': b.bank?.iban };
    Object.entries(requisites).forEach(([key, value]) => {
      $$(`[data-${key}]`).forEach(e => { e.textContent = value || ''; });
      $$(`[data-${key}-row]`).forEach(e => { e.hidden = !value; });
    });
    $$('[data-address]').forEach(e => e.textContent = b.address || 'Адреса уточнюється');
    $$('[data-legal]').forEach(e => e.textContent = b.legalName || 'ТОВ «ПЛЕЙНБУД»');
    $$('[data-edrpou]').forEach(e => e.textContent = b.edrpou ? `ЄДРПОУ ${b.edrpou}` : '');
    const h = b.hours || {};
    $$('[data-hours]').forEach(e => e.textContent = h['mo-fr'] ? `Пн–Пт ${h['mo-fr']} · Сб ${h.sa || '—'} · Нд ${h.su || '—'}` : 'Графік роботи уточнюється');
    const ch = [];
    if (c.phone) ch.push({ k: 'Телефон', v: phoneHuman(c.phone), href: phoneHref });
    if (c.phone2) ch.push({ k: 'Телефон', v: phoneHuman(c.phone2), href: tel(c.phone2) });
    if (c.viber) ch.push({ k: 'Viber', v: phoneHuman(c.viber), href: `viber://chat?number=${encodeURIComponent(c.viber)}` });
    if (c.telegram) ch.push({ k: 'Telegram', v: c.telegram, href: `https://t.me/${encodeURIComponent(String(c.telegram).replace('@', ''))}` });
    if (email) ch.push({ k: 'Електронна пошта', v: email, href: `mailto:${email}` });
    fill($('#channels'), ch.length ? ch.map(x => el('a', { href: x.href }, el('span', null, x.k), el('b', null, x.v)))
      : el('div', null, el('b', null, 'Канали зв’язку'), el('span', null, 'уточнюються')));
    const soc = [['tiktok', 'TikTok'], ['instagram', 'Instagram'], ['facebook', 'Facebook'], ['youtube', 'YouTube']].filter(([k]) => httpsUrl(c[k]));
    $$('[data-social]').forEach(ul => { ul.hidden = !soc.length; fill(ul, soc.map(([k, n]) => el('li', null, el('a', { href: httpsUrl(c[k]), target: '_blank', rel: 'noopener' }, n)))); });
  }
  function loadBusiness() {
    const fb = () => applyBusiness(D.business || {});
    fb();
    if (window.PBT_BUNDLE || location.protocol === 'file:') return;
    fetch('/api/config', { cache: 'no-store' }).then(r => r.ok ? r.json() : Promise.reject()).then(j => applyBusiness(Object.keys(j).length ? j : D.business)).catch(fb);
  }

  /* ───── ВАЛІДАЦІЯ ЗАЯВКИ: той самий контракт, що й сервер ───── */
  const kyivLastDate = () => '2099-12-31';   // server/domain.py DATE_MAX — технічна межа, сумісна з золотим вектором CRM
  const kyivToday = () => {
    /** @type {Intl.DateTimeFormatOptions} */
    const opts = { year: 'numeric', month: '2-digit', day: '2-digit', calendar: 'iso8601', numberingSystem: 'latn' };
    // Locale fallback can reorder date fields; compare only explicitly assembled ISO dates.
    const iso = formatter => {
      const parts = Object.fromEntries(formatter.formatToParts(new Date()).map(part => [part.type, part.value]));
      return `${parts.year}-${parts.month}-${parts.day}`;
    };
    // Browsers with tzdata older than 2022b know only the old zone name; a RangeError here would silently block the form.
    for (const timeZone of ['Europe/Kyiv', 'Europe/Kiev']) {
      try { return iso(new Intl.DateTimeFormat('en-CA', { ...opts, timeZone })); } catch { /* next name */ }
    }
    return iso(new Intl.DateTimeFormat('en-CA', opts));
  };
  const V = {
    contact(method, s) {
      s = (s || '').trim(); if (!s) return null;
      if (method === 'telegram' && s.startsWith('@')) return /^@[A-Za-z0-9_]{5,32}$/.test(s) ? s : null;
      let d = s.replace(/[\s()-]/g, '');
      if (/^0\d{9}$/.test(d)) d = '+38' + d;
      if (/^380\d{9}$/.test(d)) d = '+' + d;
      if (/^\+3800\d{9}$/.test(d)) d = '+380' + d.slice(5);
      if (d.startsWith('+380') && !/^\+380\d{9}$/.test(d)) return null;
      return /^\+\d{10,15}$/.test(d) ? d : null;
    },
    int(v, lo, hi) { v = String(v == null ? '' : v).replace(/\s/g, ''); if (v === '') return ''; if (!/^\d+$/.test(v)) return null; const n = parseInt(v, 10); return (n >= lo && n <= hi) ? n : null; },
    date(v) {
      v = (v || '').trim(); if (!v) return '';
      const m = v.match(/^(\d{4})-(\d{2})-(\d{2})$/); if (!m) return null;
      const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
      if (d.getUTCFullYear() !== +m[1] || d.getUTCMonth() !== +m[2] - 1 || d.getUTCDate() !== +m[3]) return null;
      return v >= kyivToday() && v <= kyivLastDate() ? v : null;   // ISO dates order lexicographically; same civil date and upper bound as the server.
    }
  };
  window.PBTv = (field, value, type, method) => {
    if (field === 'contact') return V.contact(method || 'phone', value) !== null;
    if (field === 'hours') return V.int(value, 1, 5000) !== null;
    if (field === 'km') return V.int(value, 0, 3000) !== null;
    if (field === 'date') return V.date(value) !== null;
    if (field === 'subject') return !(['rent', 'material', 'transport'].includes(type) && (value || '').trim().length < 2);
    return true;
  };

  /* ───── ЗАЯВКА ───── */
  const MSG = { subject: { rent: 'Вкажіть, яка техніка потрібна.', material: 'Вкажіть матеріал і фракцію.', transport: 'Вкажіть, що й куди перевезти.' },
    hours: 'Ціле число від 1 до 5000.', km: 'Ціле число від 0 до 3000.', date: 'Дата — від сьогодні до 31.12.2099.', contact: 'Перевірте контакт: 0XX XXX XX XX або @нік у Telegram.', comment: 'Опишіть завдання кількома словами.' };
  const form = $('#lead'), done = $('#done'), fallback = $('#fallback'), msg = $('#formMsg');
  const method = $('#method'), contact = $('#contact'), subject = $('#subject');
  const offlineLead = !!window.PBT_BUNDLE || location.protocol === 'file:';
  // Підставлені дані можна замінити вручну або повернути до попередньої чернетки.
  const draftValues = new Map();
  const hoursByType = new Map();
  const subjectsByType = new Map();
  let currentRequestType = form.querySelector('input[name="type"]:checked')?.value || 'rent';
  let subjectIsManual = false;
  ['subject', 'place', 'date', 'comment'].forEach(name => $(`#${name}`).addEventListener('input', () => draftValues.delete(name)));
  subject.addEventListener('input', () => { subjectIsManual = !!subject.value.trim(); });
  function releaseDraftValues() {
    draftValues.forEach((saved, name) => {
      const field = $(`#${name}`);
      if (field.value === saved.automatic) field.value = saved.previous;
    });
    draftValues.clear();
  }
  function draftPrevious(name) {
    const field = $(`#${name}`), saved = draftValues.get(name);
    return saved && field.value === saved.automatic ? saved.previous : field.value;
  }
  function fillDraftValue(name, value) {
    if (!value) return;
    const previous = draftPrevious(name);
    $(`#${name}`).value = value;
    draftValues.set(name, { previous, automatic: value });
  }
  function switchRequestType(next) {
    if (!next || next === currentRequestType) return;
    releaseDraftValues();
    hoursByType.set(currentRequestType, $('#hours').value);
    subjectsByType.set(currentRequestType, { value: subject.value, manual: subjectIsManual });
    $('#hours').value = hoursByType.get(next) || '';
    const saved = subjectsByType.get(next);
    subject.value = saved?.value || '';
    subjectIsManual = saved?.manual || false;
    currentRequestType = next;
    setErr('hours', ''); setErr('subject', '');
  }
  function syncContactMode() {
    const telegram = method.value === 'telegram';
    contact.inputMode = telegram ? 'text' : 'tel';
    contact.autocomplete = telegram ? 'off' : 'tel';
    contact.placeholder = telegram ? '@username або номер телефону' : '067 000 00 00';
  }
  method.addEventListener('change', syncContactMode);
  form.addEventListener('change', e => { if (e.target.name === 'type') switchRequestType(e.target.value); });
  form.addEventListener('reset', () => {
    draftValues.clear(); hoursByType.clear(); subjectsByType.clear();
    subjectIsManual = false;
    queueMicrotask(() => {
      currentRequestType = form.querySelector('input[name="type"]:checked')?.value || 'rent';
      syncContactMode();
    });
  });
  syncContactMode();
  let idemKey = /** @type {string|null} */ (null), idemHash = '';
  /* A reload loses in-memory state, so a lost response would mint a second lead. Only an opaque key,
     a keyed digest of the request and an expiry are kept: no field value, per tab, for 30 minutes. */
  const PENDING = 'pbt.pendingLead', PENDING_TTL_MS = 30 * 60 * 1000;
  const pendingRead = () => {
    try { const r = JSON.parse(sessionStorage.getItem(PENDING) || 'null'); return r && typeof r.k === 'string' && typeof r.d === 'string' && r.x > Date.now() ? r : null; } catch { return null; }
  };
  const pendingWrite = r => { try { sessionStorage.setItem(PENDING, JSON.stringify(r)); } catch { /* blocked storage: in-memory idempotency only */ } };
  const pendingClear = () => { try { sessionStorage.removeItem(PENDING); } catch { /* nothing was stored */ } };
  async function leadDigest(key, body) {
    try {
      const raw = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${key}\n${body}`));
      return Array.from(new Uint8Array(raw), b => b.toString(16).padStart(2, '0')).join('');
    } catch { return null; }   // crypto.subtle needs a secure context; plain HTTP degrades to in-memory.
  }
  async function bindIdempotencyKey(body) {
    if (body !== idemHash) {
      const prior = pendingRead();
      const same = prior && await leadDigest(prior.k, body) === prior.d;
      idemKey = same ? prior.k : uuid();
      idemHash = body;
    }
    const d = await leadDigest(idemKey, body);
    if (d) pendingWrite({ k: idemKey, d, x: Date.now() + PENDING_TTL_MS });
  }
  const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join(''));
  function setErr(name, text) {
    const group = form.querySelector(`[data-field="${name}"]`);
    if (!group) return;
    const active = !!text, field = $('input, select, textarea', group), error = $('.err', group);
    group.classList.toggle('is-err', active);
    if (error) { error.id = `error-${name}`; error.textContent = text || ''; }
    if (!field) return;
    if (active) field.setAttribute('aria-invalid', 'true');
    else field.removeAttribute('aria-invalid');
    if (error) {
      const ids = (field.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean).filter(id => id !== error.id);
      if (active) ids.push(error.id);
      if (ids.length) field.setAttribute('aria-describedby', ids.join(' '));
      else field.removeAttribute('aria-describedby');
    }
  }
  function payload() {
    const fd = new FormData(form), g = k => (fd.get(k) || '').toString();
    return { type: g('type'), subject: g('subject').trim(), hours: g('hours').trim(), km: g('km').trim(), place: g('place').trim(), date: g('date').trim(),
      name: g('name').trim(), method: g('method'), contact: g('contact').trim(), comment: g('comment').trim(), website: g('website') };
  }
  function validate(p) {
    const err = {};
    if (['rent', 'material', 'transport'].includes(p.type) && p.subject.length < 2) err.subject = MSG.subject[p.type];
    if (p.type === 'other' && p.comment.length < 5 && p.subject.length < 2) err.comment = MSG.comment;
    if (V.int(p.hours, 1, 5000) === null) err.hours = MSG.hours;
    if (V.int(p.km, 0, 3000) === null) err.km = MSG.km;
    if (V.date(p.date) === null) err.date = MSG.date;
    if (!V.contact(p.method, p.contact)) err.contact = MSG.contact;
    return err;
  }
  const typeLabel = { rent: 'Оренда техніки', material: 'Сипучі матеріали', transport: 'Перевезення', other: 'Інше' };
  function humanText(p) {
    return [`Заявка · ${typeLabel[p.type] || p.type}`, p.subject && `Що: ${p.subject}`, p.hours && `Обсяг: ${p.hours}`, p.km && `Подача: ${p.km} км`, p.place && `Об’єкт: ${p.place}`,
      p.date && `Дата: ${p.date}`, p.name && `Ім’я: ${p.name}`, `Зв’язок: ${p.method} ${p.contact}`, p.comment && `Коментар: ${p.comment}`].filter(Boolean).join('\n');
  }
  function showLeadFallback(p) {
    form.hidden = true;
    fallback.classList.add('is-on');
    $('#fbText').textContent = humanText(p);
    fallback.focus();
  }
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if ($('#send').disabled) return;
    const p = payload(); const err = validate(p);
    ['subject', 'hours', 'km', 'date', 'contact', 'comment'].forEach(k => setErr(k, err[k]));
    msg.classList.remove('is-on');
    if (Object.keys(err).length) { const first = form.querySelector('.is-err input, .is-err textarea'); if (first) first.focus(); return; }
    if (offlineLead) {
      showLeadFallback(p);
      return;
    }
    const h = JSON.stringify(p);
    const btn = $('#send'); btn.disabled = true; btn.textContent = 'Надсилаю…';
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), 15000);
    try {
      await bindIdempotencyKey(h);
      const r = await fetch('/api/lead', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': String(idemKey) }, body: h, signal: controller.signal });
      const j = await r.json().catch(error => { if (controller.signal.aborted) throw error; return {}; });
      if (r.status === 201) {
        // An HTTP status alone cannot confirm the durable lead receipt or clear safe retry state.
        if (!j || j.ok !== true || typeof j.ref !== 'string' || !/^PBT-[0-9]{6,}$/.test(j.ref) || !/[1-9]/.test(j.ref)) throw new Error('invalid_lead_receipt');
        pendingClear();
        form.hidden = true; done.classList.add('is-on'); $('#ref').textContent = `№ ${j.ref.slice(4)}`; done.focus();
      } else if (r.status === 422 && j.fields) {
        pendingClear();   // Definitively not committed.
        Object.entries(j.fields).forEach(([k, v]) => setErr(k, v));
        msg.textContent = 'Перевірте позначені поля.'; msg.classList.add('is-on');
        const first = form.querySelector('.is-err input, .is-err select, .is-err textarea');
        if (first) first.focus();
      } else if (r.status === 429) { msg.textContent = j.message || 'Забагато запитів. Спробуйте через 10 хвилин або зателефонуйте.'; msg.classList.add('is-on'); }
      else { msg.textContent = 'Сервер не прийняв заявку. Спробуйте ще раз або зателефонуйте — номери поруч.'; msg.classList.add('is-on'); }
    } catch {
      showLeadFallback(p);
    } finally { clearTimeout(deadline); btn.disabled = false; btn.textContent = 'Надіслати заявку'; }
  });
  if (offlineLead) {
    $('#requestLeadDescription').textContent = 'Підготуйте текст заявки та повідомте деталі диспетчеру.';
    $('#requestDeliveryNote').textContent = 'Автономна версія готує текст заявки на вашому пристрої.';
    $('#send').textContent = 'Підготувати заявку';
    $('#fallbackStatus').textContent = 'Заявку не надіслано';
    $('#fallbackTitle').textContent = 'Текст заявки готовий';
    $('#fallbackDetail').textContent = 'Скопіюйте текст або зателефонуйте диспетчеру.';
  }
  $('#send').disabled = false;
  $('#formUnavailable').hidden = true;
  $('#fbCopy').addEventListener('click', async () => {
    const t = $('#fbText').textContent; const b = $('#fbCopy');
    try { await navigator.clipboard.writeText(t); b.textContent = 'Скопійовано'; } catch { const r = document.createRange(); r.selectNodeContents($('#fbText')); const s = getSelection(); if (s) { s.removeAllRanges(); s.addRange(r); } b.textContent = 'Виділено — скопіюй'; }
    setTimeout(() => b.textContent = 'Скопіювати текст', 2500);
  });
  $('#again').addEventListener('click', () => { done.classList.remove('is-on'); form.hidden = false; form.reset(); idemHash = ''; pendingClear(); $('#subject').focus(); });
  $('#fbRetry')?.addEventListener('click', () => {
    fallback.classList.remove('is-on'); form.hidden = false;
    if (!offlineLead) {
      msg.textContent = 'Підтвердження не отримано. Можна повторити надсилання: незмінена заявка не дублюється.';
      msg.classList.add('is-on');
    }
    $('#send').focus();
  });

  function navigateTo(hash) {
    if (location.hash !== hash && /^(https?:|file:)$/.test(location.protocol)) {
      history.pushState(history.state, '', hash);
    }
  }
  function beginRequest(type, freshBrief = false) {
    if (done.classList.contains('is-on')) {
      if (freshBrief) {
        const identity = [$('#name').value, method.value, contact.value];
        form.reset();
        [$('#name').value, method.value, contact.value] = identity;
      }
      idemHash = ''; idemKey = null; pendingClear();
    }
    done.classList.remove('is-on');
    fallback.classList.remove('is-on');
    form.hidden = false;
    releaseDraftValues();
    switchRequestType(type);
    const radio = form.querySelector(`input[name="type"][value="${type}"]`);
    if (radio) radio.checked = true;
  }
  function transferBrief(type, fields, info) {
    if ($('#send').disabled) return 'Дочекайтеся відповіді на попередню заявку.';
    const previous = done.classList.contains('is-on') ? '' : draftPrevious('comment').trim();
    const comment = [info, previous].filter(Boolean).join('\n\n');
    if (comment.length > $('#comment').maxLength) {
      return 'Коментар заявки разом із новими деталями задовгий. Скоротіть його у формі заявки.';
    }
    beginRequest(type, true);
    Object.entries({ ...fields, comment }).forEach(([name, value]) => {
      fillDraftValue(name, value);
      setErr(name, '');
    });
    navigateTo('#zapyt');
    focusRequest($('#contact'));
    return '';
  }

  document.addEventListener('click', e => {
    const b = /** @type {HTMLElement} */ (e.target).closest('[data-req], [data-request-nav]'); if (!(b instanceof HTMLElement)) return;
    if (b.tagName === 'A' && (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)) return;
    e.preventDefault();
    navigateTo('#zapyt');
    if (b.hasAttribute('data-request-nav')) {
      focusRequest(form.hidden ? (done.classList.contains('is-on') ? done : fallback) : subject);
      return;
    }
    if (!$('#send').disabled) {
      beginRequest(b.dataset.req);
      if (b.dataset.subject) {
        if (subjectIsManual) fillDraftValue('subject', b.dataset.subject);
        else subject.value = b.dataset.subject;
        setErr('subject', '');
      }
    }
    focusRequest(subject);
  });

  function focusRequest(target) {
    // Заявка й кошторис можуть бути за кілька екранів. Спочатку показуємо поле, тоді віддаємо йому фокус.
    target.scrollIntoView({ behavior: 'instant', block: 'center' });
    target.focus({ preventScroll: true });
  }

  /* ───── курсорне світло ───── */
  const glow = $('#glow');
  if (glow && finePointer && getComputedStyle(glow).display !== 'none') {
    let gx = 0, gy = 0, tx = 0, ty = 0, on = false;
    addEventListener('pointermove', e => { if (!motion()) return; tx = e.clientX; ty = e.clientY; if (!on || !glow.classList.contains('is-on')) { on = true; glow.classList.add('is-on'); } }, { passive: true });
    let run = false;                                   // цикл живе, лише поки світло доганяє курсор
    const loop = () => { if (!motion()) { run = false; on = false; return; } gx += (tx - gx) * .12; gy += (ty - gy) * .12; glow.style.transform = `translate3d(${gx.toFixed(1)}px,${gy.toFixed(1)}px,0)`;
      if (Math.abs(tx - gx) + Math.abs(ty - gy) > .5) clock.request(loop); else run = false; };
    addEventListener('pointermove', () => { if (motion() && !run) { run = true; clock.request(loop); } }, { passive: true });
  }

  /* ───── МАСШТАБ: кіно-сцена з ілюстративної зйомки (window.PBT_CINE ← config/stock.json) ───── */
  const C_BASE = D.cine || 'media/cine/';
  const cposter = id => (D.cinePosters && D.cinePosters[id]) || C_BASE + id + '-w.webp';   /* бандл: постери як data:URI, відео немає */
  function renderCine() {
    const sec = $('#masshtab'), list = $('#cine'), rail = $('#cineRail'), C = window.PBT_CINE;
    if (!sec || !list || !C || !C.chapters) return;
    const chs = C.chapters, total = String(chs.length).padStart(2, '0');
    fill(list, chs.map((c, i) => el('li', { class: 'cine__ch', id: `cine-${c.id}`, 'data-i': i },
      el('figure', null, el('img', { src: cposter(c.id), alt: `${c.word}: ${c.line}`, width: 1920, height: 1080, loading: 'lazy', decoding: 'async' })),
      el('p', { class: 'cine__n num' }, `${String(i + 1).padStart(2, '0')} / ${total}`),
      el('h3', { class: 'cine__w' }, c.word),
      el('p', { class: 'cine__l' }, c.line))));
    /* атрибуція CC BY / BY-SA — одним списком у підвалі, не поверх кадрів (ліцензія дозволяє «будь-яким розумним способом») */
    const cr = $('#cineCredits');
    const ext = (href, text) => el('a', { href: httpsUrl(href), target: '_blank', rel: 'noopener' }, text);
    if (cr) fill(cr, el('details', { class: 'credits' }, el('summary', null, 'Джерела ілюстративних кадрів «Масштабу»'),
      el('ul', null, chs.map(c => el('li', null, ext(c.credit.page, `«${c.credit.title}»`), `, ${c.credit.author} · `,
        ext(c.credit.license_url, c.credit.license), ' · Wikimedia Commons; кадровано, виконано колірну корекцію')))));
    if (!videoCapable() || D.cinePosters || !('IntersectionObserver' in window)) return;   /* однофайловий бандл: лише постери */
    sec.classList.add('is-pinned');
    fill(rail, chs.map(c => el('a', { href: `#cine-${c.id}` }, el('span', null, c.word))));
    const layers = $$('.cine__v', sec), items = $$('.cine__ch', list), railDots = $$('a', rail);
    let cur = -1, front = 0, inView = false, nextTimer = 0, fadeTimer = 0;
    const dissolveMs = 1400;
    const cineInViewport = () => {
      if (!inView) return false;
      const bounds = sec.getBoundingClientRect();
      return bounds.bottom > 0 && bounds.top < innerHeight;
    };
    const prof = () => (mobileLayout() && portraitMQ.matches ? 'm' : 'w');
    let activeProfile = prof();
    /** @type {WeakMap<HTMLVideoElement, {position: number}>} */
    const clipRequests = new WeakMap();
    /* JS_NOTES §5 */
    const CINE_WEBM = 'video/webm; codecs="vp09.01.41.08"', webmPick = {};
    function webmFor(p) {
      if (webmPick[p]) return webmPick[p];
      const can = !D.mp4Only && !!document.createElement('video').canPlayType(CINE_WEBM);
      const size = p === 'm' ? { width: 720, height: 1280 } : { width: 1920, height: 1080 };
      return (webmPick[p] = !can ? Promise.resolve(false)
        : !(navigator.mediaCapabilities && navigator.mediaCapabilities.decodingInfo) ? Promise.resolve(finePointer)
        : navigator.mediaCapabilities.decodingInfo({ type: 'file', video: { contentType: CINE_WEBM, ...size, bitrate: 4e6, framerate: 30 } })
          .then(i => !!(i.supported && i.smooth && (finePointer || i.powerEfficient)), () => finePointer));
    }
    function load(v, id) {
      if (!cineInViewport() || !videoAllowed()) return;
      const p = prof(), n = id + '-' + p;
      if (v.dataset.clip === n) return;
      const interruptedPosition = pendingVideoSeeks.get(v)?.position;
      const loadingPosition = v.readyState === 0 ? clipRequests.get(v)?.position : undefined;
      const position = v.dataset.clip?.startsWith(id + '-') ? (interruptedPosition ?? loadingPosition ?? v.currentTime) : 0;
      const request = { position };
      clipRequests.set(v, request);
      v.dataset.clip = n; v.removeAttribute('src'); v.replaceChildren();
      v.poster = C_BASE + n + '.webp';
      webmFor(p).then(webm => {
        if (clipRequests.get(v) !== request || v.dataset.clip !== n) return;  // кадр змінився, поки браузер відповідав
        if (!cineInViewport() || !videoAllowed()) { delete v.dataset.clip; return; }
        v.replaceChildren();
        if (webm) { const a = document.createElement('source'); a.src = C_BASE + n + '.webm'; a.type = CINE_WEBM; v.append(a); }
        const b = document.createElement('source'); b.src = C_BASE + n + '.mp4'; b.type = 'video/mp4'; v.append(b);
        v.dataset.codec = webm ? 'vp9-444' : 'h264';
        restoreVideoPosition(v, position);
        v.load();
        // play() з show() міг прийти раніше за джерела (рішення асинхронне) — відтворення відновлюється тут
        if (v.classList.contains('is-on') && inView && videoAllowed()) { const pr = v.play(); if (pr && pr.catch) pr.catch(() => {}); }
      });
    }
    function scheduleNext() {
      clearTimeout(nextTimer);
      const chapter = cur;
      const after = chs[chapter + 1];
      if (!after || !cineInViewport() || !videoAllowed()) return;
      nextTimer = setTimeout(() => {
        if (cur !== chapter || !cineInViewport() || !videoAllowed()) return;
        const spare = layers[1 - front];
        load(spare, after.id);
        spare.preload = 'auto';
      }, dissolveMs + 100);
    }
    function show(i) {
      if (i === cur) return;
      cur = i;
      items.forEach((node, k) => node.classList.toggle('is-cur', k === i));
      railDots.forEach((node, k) => node.classList.toggle('is-on', k === i));
      const next = layers[1 - front], prev = layers[front];
      next.poster = C_BASE + chs[i].id + '-' + prof() + '.webp';
      if (cineInViewport() && videoAllowed()) load(next, chs[i].id);
      else {
        // Новий розділ у паузі показує власний постер, а не кадр попереднього кліпу.
        next.removeAttribute('src'); next.replaceChildren(); delete next.dataset.clip; next.load();
      }
      next.classList.add('is-on'); prev.classList.remove('is-on');
      if (cineInViewport() && videoAllowed()) { const pr = next.play(); if (pr && pr.catch) pr.catch(() => {}); }
      clearTimeout(fadeTimer);
      fadeTimer = setTimeout(() => prev.pause(), dissolveMs);
      front = 1 - front;
      scheduleNext();
      sec.dataset.cur = chs[i].id;
    }
    function syncCine() {
      if (cineInViewport() && videoAllowed()) {
        if (cur < 0) { show(0); return; }
        const v = layers[front]; load(v, chs[cur].id);
        const pr = v.play(); if (pr && pr.catch) pr.catch(() => {});
        scheduleNext();
      } else {
        clearTimeout(nextTimer);
        clearTimeout(fadeTimer);
        layers.forEach(v => v.pause());
      }
    }
    mediaSync.add(syncCine);
    syncCineProfile = () => {
      const nextProfile = prof();
      if (nextProfile === activeProfile) return;
      activeProfile = nextProfile;
      syncCine();
    };
    const cio = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) show(Number(/** @type {HTMLElement} */ (e.target).dataset.i)); }), { rootMargin: '-45% 0px -45% 0px' });
    items.forEach(node => cio.observe(node));
    new IntersectionObserver(es => es.forEach(e => {
      inView = e.isIntersecting;
      syncCine();
    }), { threshold: 0 }).observe(sec);
  }

  /* ───── СТАРТ ───── */
  function start() {
    profile();
    applyTheme(doc.dataset.theme);
    renderPark(); renderJobs(); renderBrief(); renderMats(); renderProof(); renderCine(); renderGeo(); loadBusiness();
    doc.classList.add('reveal-ready');   // клас кореня — до виміру: його інвалідація зливається з єдиним перерахунком старту
    reveal();
    measure(); lastY = sy; beltPos = sy; render();
    /* відео героя — після load і першого простою: до того кадр тримає постер, а 3–5 МБ не конкурують зі шрифтами й скриптами */
    const afterLoad = fn => { const idle = () => ('requestIdleCallback' in window ? requestIdleCallback(fn, { timeout: 800 }) : setTimeout(fn, 1));
      document.readyState === 'complete' ? idle() : addEventListener('load', idle, { once: true }); };
    /* JS_NOTES §6: після LCP або першої дії — одразу в найближчий простій, не чекаючи load (виміряно 12.12: перший кадр
       героя 4,2–4,8 с при LCP 1,3–1,4 с; потокові контейнери — затримку давало саме очікування load). Без API LCP — після load. */
    const soon = fn => ('requestIdleCallback' in window ? requestIdleCallback(fn, { timeout: 300 }) : setTimeout(fn, 1));
    const afterLcp = fn => {
      let started = false;
      const go = () => { if (started) return; started = true; INPUTS.forEach(t => removeEventListener(t, go, true)); soon(fn); };
      const INPUTS = ['pointerdown', 'keydown', 'wheel', 'touchstart', 'scroll'];
      INPUTS.forEach(t => addEventListener(t, go, { capture: true, passive: true, once: true }));
      if (!(window.PerformanceObserver && PerformanceObserver.supportedEntryTypes?.includes('largest-contentful-paint'))) { started = true; return afterLoad(fn); }
      const po = new PerformanceObserver(list => { if (list.getEntries().length) { po.disconnect(); go(); } });
      po.observe({ type: 'largest-contentful-paint', buffered: true });
    };
    /* JS_NOTES §7 */
    const logo = $('.logo-hero'), lv = $('#logoAnim');
    const ua = navigator.userAgent, appleWebKit = /AppleWebKit/.test(ua) && !/Chrome|Chromium|Edg|CriOS|FxiOS|Android/.test(ua);
    if (logo && lv && videoCapable() && !D.videoData && !appleWebKit && lv.canPlayType('video/webm; codecs="vp9"')) afterLoad(() => {
      lv.addEventListener('playing', () => logo.classList.add('is-anim'), { once: true });
      lv.addEventListener('ended', () => logo.classList.remove('is-anim'), { once: true });   // останній кадр = статичний
      const syncLogo = () => {
        if (!videoAllowed() || !heroInView() || !logo.getClientRects().length) { if (!lv.paused) lv.pause(); return; }   // лого приховане (телефон) — анімацію не вантажимо
        if (lv.ended || !lv.paused) return;
        if (!lv.getAttribute('src')) lv.src = 'media/logo/plainbud-logo.webm';
        const pr = lv.play(); if (pr && pr.catch) pr.catch(() => {});
      };
      syncHeroLogo = syncLogo;
      mediaSync.add(syncLogo); syncLogo();
    });
    if (videoCapable() && hVideo) afterLcp(() => {
      /* JS_NOTES §8 */
      let tries = 0, retry = 0, pending = false;
      const go = () => {
        if (!videoAllowed() || !heroInView()) {
          clearTimeout(retry); retry = 0; tries = 0;
          if (pending || !hVideo.paused) hVideo.pause();
          return;
        }
        if (pending) return;
        const previousRendition = hVideo.dataset.rendition;
        if (!attachVideo(hVideo, 'hero-wide', { tall: true })) return;
        if (previousRendition !== hVideo.dataset.rendition) {
          clearTimeout(retry); retry = 0; tries = 0;
        }
        if (retry || tries >= 8 || !hVideo.paused) return;
        hVideo.preload = 'auto';
        pending = true;
        Promise.resolve(hVideo.play()).then(() => { pending = false; tries = 0; go(); }, () => {
          pending = false;
          if (!videoAllowed() || !heroInView()) return;
          if (++tries < 8) retry = setTimeout(() => { retry = 0; go(); }, 200 * tries);
        });
      };
      syncHeroVideo = go;
      mediaSync.add(go); go();
    });
    requestAnimationFrame(() => hero.classList.add('is-lit'));
    sparkWake();
    syncMotion();
    // Якість може змінитися незалежно від системного налаштування руху.
    new MutationObserver(syncMotion).observe(doc, {attributes: true, attributeFilter: ['data-quality']});
    document.addEventListener('visibilitychange', () => { if (document.hidden) $$('video').forEach(v => v.pause()); else syncMotion(); });
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { measure(); render(); });
    addEventListener('load', () => { measure(); render(); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
