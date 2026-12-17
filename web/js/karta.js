/* Клієнтська воронка /karta/ (рішення власника 15.12): карта → місце → послуга → обсяг → телефон → «Заявку прийнято».
   Без інструментів логіста (км від бази, трал, осі, норми, плата, ізохрони, шари) — вони живуть у картці CRM.
   Нові поля заявки (service/quantity/unit/points/source) вмикаються одним рядком LEADS_V1 після готовності CRM (T12);
   доти шлемо старий контракт (type + subject + place текстом + comment), нічого не губиться.
   Розмітка — лише createElement/textContent; політика Trusted Types відкриває один стік: URL воркера з нашого origin. */
import * as ml from '../vendor/maplibre-gl.mjs';
import { style, shield, signs } from './karta-style.js';

const LEADS_V1 = true;    // CRM «готова» 16.12 21:44 (L0 увімкнено, канарка зелена). Сервер — LEADS_V1=1 у drop-in; без нього v1-поля відкидаються.

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const api = async (path) => { const r = await fetch(`../api/geo/${path}`); const j = await r.json().catch(() => ({})); if (!r.ok || !j.ok) throw new Error(j.error || String(r.status)); return j; };
const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join(''));

if (window.trustedTypes) {
  ml.setTrustedTypesPolicy(window.trustedTypes.createPolicy('pbt', {
    createHTML: () => { throw new TypeError('HTML sink is closed'); },
    createScriptURL: u => { if (new URL(u, location.href).origin !== location.origin) throw new TypeError('foreign script'); return u; } }));
}
ml.addProtocol('pmtiles', new window.pmtiles.Protocol().tile);

const KIND = { city: 'місто', town: 'місто', village: 'село', hamlet: 'хутір' };

/* ── послуги (контракт leads/v1, підтверджено А 15.12): service → старий type; одиниця за замовчуванням ── */
const SERVICES = [
  { k: 'equipment', type: 'rent', label: 'Техніка з оператором', unit: 'shift' },
  { k: 'bulk', type: 'material', label: 'Пісок, щебінь, ЩПС', unit: 't' },
  { k: 'earthworks', type: 'other', label: 'Котлован і вивіз ґрунту', unit: 'm3' },
  { k: 'haul', type: 'transport', label: 'Перевезти техніку', unit: 'trip', pickup: true },
  { k: 'other', type: 'other', label: 'Інше', unit: '' },
];
const UNITS = { t: 'т', m3: 'м³', trip: 'рейс', hour: 'год', shift: 'зміна' };
const UNIT_ORDER = ['shift', 'hour', 't', 'm3', 'trip'];

const map = new ml.Map({ container: 'ktMap', style: style(location.origin), center: [31.4, 48.9], zoom: 5.4, minZoom: 4, maxZoom: 18, hash: false, attributionControl: false,
  maxBounds: [[18, 42.5], [44.5, 54]], dragRotate: false, pitchWithRotate: false,
  locale: { 'NavigationControl.ZoomIn': 'Збільшити', 'NavigationControl.ZoomOut': 'Зменшити', 'Map.Title': 'Карта',   // SC 3.1.2
            'Marker.Title': 'Мітка на карті', 'AttributionControl.ToggleAttribution': 'Показати джерела карти' } });
map.touchZoomRotate.disableRotation();
map.addControl(new ml.NavigationControl({ showCompass: false }), 'top-left');
map.on('styleimagemissing', e => { if (e.id === 'shield') shield(map); if (e.id.startsWith('sign')) signs(map); });
shield(map); signs(map);
window.pbtMap = map;

/* ── стан воронки ── */
const state = { service: null, to: null, pickup: null, role: 'to' };
const markers = { to: new ml.Marker({ color: '#FDC501' }), pickup: new ml.Marker({ color: '#2C78B8' }) };

/* ── послуги: кнопки-радіо ── */
const svcBox = $('ktServices');
// Кнопки послуг — у статичній розмітці (без зсуву верстки й пізнього LCP); тут лише обробники. Розбіжність розмітки
// й SERVICES — помилка, а не мовчазна відсутність кнопки.
for (const s of SERVICES) {
  const b = svcBox.querySelector(`.kt-svc[data-k="${s.k}"]`);
  if (!b) throw new Error(`немає кнопки послуги ${s.k}`);
  b.addEventListener('click', () => selectService(s.k));
}
function selectService(k) {
  state.service = SERVICES.find(s => s.k === k) || null;
  for (const b of svcBox.children) b.setAttribute('aria-checked', String(b.dataset.k === k));
  const haul = !!(state.service && state.service.pickup);
  $('ktPointFrom').hidden = !haul;
  if (!haul) { state.pickup = null; markers.pickup.remove(); $('ktFromVal').textContent = 'Торкніться карти'; if (state.role === 'pickup') setRole('to'); }
  applyUnitDefault();
  updateNote();
}
function applyUnitDefault() {
  const sel = $('ktUnit'), def = state.service && state.service.unit;
  sel.replaceChildren(el('option', '', '—')); sel.firstChild.value = '';
  for (const u of UNIT_ORDER) { const o = el('option', '', UNITS[u]); o.value = u; sel.append(o); }
  sel.value = def || '';
}
applyUnitDefault();

/* ── точки: яку заповнює наступний дотик карти ── */
function setRole(role) {
  state.role = role;
  $('ktPointTo').setAttribute('aria-pressed', String(role === 'to'));
  $('ktPointFrom').setAttribute('aria-pressed', String(role === 'pickup'));
}
/* Телефон: панель заявки перекриває карту. «Місце робіт» / «Звідки забрати» ховає панель і показує підказку; дотик
   карти ставить точку й повертає панель (16.12: клієнт на телефоні не бачив карти й застрягав на кроці 2). */
const phone = matchMedia('(max-width:820px)');
function sheet(open) {
  const side = $('ktSide');
  side.classList.toggle('is-open', open);
  $('ktGrip').setAttribute('aria-expanded', String(open));
  /* Аудит WCAG 17.12 (SC 2.4.11): згорнута панель зсунута за екран, але її поля лишались у порядку Tab — фокус ішов
     під край екрана. Згорнута на телефоні — inert (грип поза формою, лишається доступним). */
  $('ktFunnel').inert = !open && phone.matches;
}
function pickOnMap(role) {
  setRole(role);
  if (!phone.matches) return;
  sheet(false);
  $('ktMapHint').hidden = false;
  $('ktQ').focus();                                   // клавіатура: місце — пошуком; дотик — по карті
}
phone.addEventListener('change', () => { if (!phone.matches) $('ktFunnel').inert = false; });   // поворот / ширше вікно
$('ktPointTo').addEventListener('click', () => pickOnMap('to'));
$('ktPointFrom').addEventListener('click', () => pickOnMap('pickup'));

async function setPoint(role, lat, lon, name) {
  markers[role].setLngLat([lon, lat]).addTo(map);
  if (!$('ktMapHint').hidden) { $('ktMapHint').hidden = true; sheet(true); }
  state[role] = { lat, lon, place: name || '', region: '' };
  const valEl = role === 'to' ? $('ktToVal') : $('ktFromVal');
  valEl.textContent = name || 'Визначаємо місце…';
  updateNote();                                         // точка вже є — одразу (не після геокодера)
  try {
    const L = await api(`locate?at=${lat.toFixed(6)},${lon.toFixed(6)}`);
    const place = L.place && L.place.name, oblast = L.admin && L.admin.oblast && L.admin.oblast.name;
    if (state[role] && state[role].lat === lat) {
      state[role].place = name || place || '';
      state[role].region = oblast || '';
      valEl.textContent = [name || place || 'Обрана точка', oblast].filter(Boolean).join(', ');
    }
  } catch { /* без геокодера лишаємо назву/координату; місце доповнить диспетчер */ }
  /* CI #279: відповідь геокодера після відмови заявки перезаписувала помилку на «Усе готово». Назва місця на склад
     заявки не впливає (missing() дивиться лише на точку) — після await примітку не чіпаємо. */
}
/* ── «Я тут»: місце бере сам телефон; координата лише в заявку, нікуди більше ── */
const here = $('ktHere');
if ('geolocation' in navigator) {
  here.hidden = false;
  here.addEventListener('click', () => {
    here.disabled = true; here.textContent = 'Визначаємо…';
    const finish = text => { here.disabled = false; here.textContent = 'Я на об’єкті — взяти моє місце'; if (text) $('ktFunnelNote').textContent = text; };
    navigator.geolocation.getCurrentPosition(pos => {
      const { latitude: lat, longitude: lon } = pos.coords;
      if (!(lat >= 44.0 && lat <= 52.4 && lon >= 22.0 && lon <= 40.3)) { finish('Ви поза Україною — торкніться карти, щоб указати об’єкт.'); return; }
      setRole('to');
      map.flyTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), 13) });
      setPoint('to', lat, lon);
      finish('');
    }, () => finish('Не вдалося визначити місце — торкніться карти або знайдіть місто.'), { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });
}
map.on('click', e => { if (!e.originalEvent.defaultPrevented) setPoint(state.role, e.lngLat.lat, e.lngLat.lng); });

/* ── пошук поселення ── */
const q = $('ktQ'), hits = $('ktHits');
let timer = 0, token = 0;
const pick = p => { hits.hidden = true; requestAnimationFrame(() => (state.role === 'pickup' ? $('ktPointFrom') : $('ktPointTo')).focus()); q.value = p.name; map.flyTo({ center: [p.lon, p.lat], zoom: Math.max(map.getZoom(), p.kind === 'city' ? 10.5 : 12.5) }); setPoint(state.role, p.lat, p.lon, p.name); };
const find = async () => {
  const text = q.value.trim(), my = ++token;
  if (text.length < 2) { hits.hidden = true; $('ktHitsNote').textContent = ''; return []; }
  const places = await api(`search?q=${encodeURIComponent(text)}`).then(j => j.places, () => []);
  if (my !== token) return [];
  hits.replaceChildren(...(places.length ? places : [null]).map(p => { const li = el('li');
    if (!p) { li.append(el('small', '', 'Нічого не знайдено')); return li; }
    const b = el('button'); b.type = 'button'; b.append(el('span', '', p.name), ' ', el('small', '', KIND[p.kind] || p.kind)); b.addEventListener('click', () => pick(p)); li.append(b); return li; }));
  hits.hidden = false;
  $('ktHitsNote').textContent = places.length ? `Знайдено: ${places.length}. Tab — до списку.` : 'Нічого не знайдено.';   // SC 4.1.3
  return places;
};
q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(find, 220); });
$('ktSearch').addEventListener('submit', async e => { e.preventDefault(); clearTimeout(timer); const p = await find(); if (p[0]) pick(p[0]); });
addEventListener('keydown', e => { if (e.key === 'Escape') hits.hidden = true; });

/* ── масштабна лінійка ── */
const scale = () => { const mpp = 2 * Math.PI * 6378137 * Math.cos(map.getCenter().lat * Math.PI / 180) / (512 * 2 ** map.getZoom());
  const raw = mpp * 110, pow = 10 ** Math.floor(Math.log10(raw)), len = [5, 2, 1].map(k => k * pow).find(v => v <= raw);
  const box = $('ktScale'); box.firstElementChild.style.width = `${(len / mpp).toFixed(1)}px`; box.lastElementChild.textContent = len >= 1000 ? `${len / 1000} км` : `${len} м`; };
map.on('move', scale); scale();

/* ── нижня панель на телефоні ── */
const side = $('ktSide'), grip = $('ktGrip');
grip.addEventListener('click', () => sheet(!side.classList.contains('is-open')));   // один шлях стану панелі — sheet()

/* ── валідація й підказка кроку ── */
function missing() {
  const m = [];
  if (!state.service) m.push('оберіть послугу');
  if (!state.to) m.push('вкажіть місце на карті');
  if (state.service && state.service.pickup && !state.pickup) m.push('вкажіть, звідки забрати');
  if (!$('ktPhone').value.trim()) m.push('залиште телефон');
  return m;
}
function updateNote() {
  const m = missing();
  $('ktFunnelNote').classList.remove('is-error');
  $('ktFunnelNote').textContent = m.length ? `Лишилось: ${m.join(', ')}.` : 'Усе готово — натисніть «Залишити заявку».';
  $('ktSubmit').disabled = m.length > 0;
}
$('ktPhone').addEventListener('input', () => { $('ktPhone').removeAttribute('aria-invalid'); updateNote(); });
$('ktQty').addEventListener('input', updateNote);
$('ktUnit').addEventListener('change', updateNote);
updateNote();

/* ── збирання заявки ── */
function qtyText() {
  const v = $('ktQty').value.trim(), u = $('ktUnit').value;
  return v ? `${v}${u ? ` ${UNITS[u]}` : ''}` : '';
}
function oldPayload() {
  const s = state.service, place = state.to ? [state.to.place, state.to.region].filter(Boolean).join(', ') : '';
  const comment = [`Послуга: ${s.label}`, qtyText() && `Обсяг: ${qtyText()}`,
    s.pickup && state.pickup ? `Забрати: ${[state.pickup.place, state.pickup.region].filter(Boolean).join(', ') || `${state.pickup.lat.toFixed(5)}, ${state.pickup.lon.toFixed(5)}`}` : '',
    'Заявка з карти'].filter(Boolean).join('. ');
  return { type: s.type, subject: s.label, place: place || 'за точкою на карті', method: 'phone', contact: $('ktPhone').value.trim(), comment, website: '' };
}
function v1Payload() {
  // Увімкнеться при LEADS_V1=true після T12. Додавання до старого тіла — нічого не прибирає.
  const s = state.service, pt = (r, role) => r && { role, lat: +r.lat.toFixed(6), lon: +r.lon.toFixed(6), place: r.place || undefined, region: r.region || undefined };
  const points = [pt(state.to, 'to'), s.pickup ? pt(state.pickup, 'pickup') : null].filter(Boolean);
  const qty = parseFloat($('ktQty').value);
  return { ...oldPayload(), service: s.k, source: 'map',
    quantity: Number.isFinite(qty) && qty > 0 ? qty : undefined, unit: $('ktUnit').value || undefined, points };
}

const form = $('ktFunnel'), note = $('ktFunnelNote');
form.addEventListener('submit', async e => {
  e.preventDefault();
  if (missing().length) { updateNote(); return; }
  const btn = $('ktSubmit'); btn.disabled = true; btn.textContent = 'Надсилаю…';
  const body = JSON.stringify(LEADS_V1 ? v1Payload() : oldPayload());
  const controller = new AbortController(); const deadline = setTimeout(() => controller.abort(), 15000);
  /* Аудит WCAG 17.12 (критично, SC 3.3.1/4.1.3): finally викликав updateNote() і в тому ж такті перезаписував текст
     помилки на «Усе готово» — людина бачила успіх там, де заявку НЕ прийнято. Тепер текст помилки лишається, фокус
     повертається на кнопку (а для 422 — на поле, яке сервер назвав), поле позначене aria-invalid. */
  let failed = '', bad = /** @type {HTMLElement|null} */ (null);
  try {
    const r = await fetch('/api/lead', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': uuid() }, body, signal: controller.signal });
    const j = await r.json().catch(() => ({}));
    if (r.status === 201 && j && j.ok === true) {
      form.hidden = true; const done = $('ktDone'); done.hidden = false; done.focus();
    } else if (r.status === 429) { failed = j.message || 'Забагато запитів. Спробуйте за 10 хв або зателефонуйте.'; }
    else if (r.status === 422) {
      const f = (j && j.fields) || {};
      failed = f.contact ? `Телефон: ${f.contact}` : 'Перевірте телефон і спробуйте ще раз.';
      bad = $('ktPhone'); bad.setAttribute('aria-invalid', 'true');
    }
    else { failed = 'Сервер не прийняв заявку. Спробуйте ще раз або зателефонуйте.'; }
  } catch { failed = 'Немає з’єднання. Зателефонуйте нам — номер на головній сторінці.'; }
  finally {
    clearTimeout(deadline); btn.textContent = 'Залишити заявку';
    if (failed) {
      note.textContent = failed; note.classList.add('is-error');
      btn.disabled = missing().length > 0;
      (bad || btn).focus();
    } else if (form.hidden === false) updateNote();
  }
});
function resetFunnel() {   // спільний пристрій: нова заявка не має підставити точку/телефон попереднього клієнта
  state.service = null; state.to = null; state.pickup = null; state.role = 'to';
  markers.to.remove(); markers.pickup.remove();
  for (const b of svcBox.children) b.setAttribute('aria-checked', 'false');
  $('ktPointFrom').hidden = true; $('ktToVal').textContent = 'Торкніться карти або знайдіть місто'; $('ktFromVal').textContent = 'Торкніться карти';
  setRole('to'); applyUnitDefault(); $('ktMapHint').hidden = true;
  form.reset(); updateNote();
}
$('ktAgain').addEventListener('click', () => { $('ktDone').hidden = true; form.hidden = false; resetFunnel(); });
