/* Карта-інструмент /karta/ (docs/geo/SPEC.md): MapLibre GL + наш файл PMTiles; клік → поселення, дорога, маршрут від бази.
   Розмітка — лише createElement/textContent; політика Trusted Types відкриває один стік: URL воркера з нашого origin. */
import * as ml from '../vendor/maplibre-gl.mjs';
import { style, shield, signs } from './karta-style.js';
import { assess, parse, refusal } from './karta-norms.mjs';
import { check, describeGroup, feeUah } from './karta-axles.mjs';
import { describe as roadFacts } from './karta-road.mjs';
import { summarize } from './karta-sheet.mjs';
import { minutes, reachKm, readSpeed, SPEED } from './karta-travel.mjs';

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const api = async (path) => { const r = await fetch(`../api/geo/${path}`); const j = await r.json().catch(() => ({})); if (!r.ok || !j.ok) throw new Error(j.error || String(r.status)); return j; };
const dec = v => String(v).replace('.', ',');
const km = v => v == null ? '—' : `${dec(v)} км`;
const hm = m => m < 60 ? `${m} хв` : `${Math.floor(m / 60)} год ${String(m % 60).padStart(2, '0')} хв`;

if (window.trustedTypes) {
  ml.setTrustedTypesPolicy(window.trustedTypes.createPolicy('pbt', {
    createHTML: () => { throw new TypeError('HTML sink is closed'); },
    createScriptURL: u => { if (new URL(u, location.href).origin !== location.origin) throw new TypeError('foreign script'); return u; } }));
}
ml.addProtocol('pmtiles', new window.pmtiles.Protocol().tile);

const BASE = { lat: 49.5883, lon: 34.5514 };
const KIND = { city: 'місто', town: 'місто', village: 'село', hamlet: 'хутір' };
const ROAD = { motorway: 'автомагістраль', trunk: 'магістральна', primary: 'головна', secondary: 'регіональна', tertiary: 'місцева',
  unclassified: 'місцева без класу', residential: 'вулиця', service_other: 'під’їзд' };
const SURFACE = { paved_smooth: 'тверде, рівне', paved: 'тверде', paved_rough: 'тверде, розбите', compacted: 'ущільнене', dirt: 'ґрунт',
  gravel: 'гравій', path: 'стежка', impassable: 'непроїзне' };

const map = new ml.Map({ container: 'ktMap', style: style(location.origin), center: [31.4, 48.9], zoom: 5.4, minZoom: 4, maxZoom: 18, hash: true, attributionControl: false,
  maxBounds: [[18, 42.5], [44.5, 54]], dragRotate: false, pitchWithRotate: false });
map.touchZoomRotate.disableRotation();
map.addControl(new ml.NavigationControl({ showCompass: false }), 'top-left');
map.on('styleimagemissing', e => { if (e.id === 'shield') shield(map); if (e.id.startsWith('sign')) signs(map); });
shield(map); signs(map);
window.pbtMap = map;   // не ktMap: id елемента <div id="ktMap"> сам стає window.ktMap до запуску модуля

/* polyline6 рушія → [lon, lat] */
const decode = s => { const out = []; let i = 0, lat = 0, lon = 0;
  const next = () => { let r = 0, sh = 0, b; do { b = s.charCodeAt(i++) - 63; r |= (b & 31) << sh; sh += 5; } while (b >= 32); return r & 1 ? ~(r >> 1) : r >> 1; };
  while (i < s.length) { lat += next(); lon += next(); out.push([lon / 1e6, lat / 1e6]); } return out; };

const panel = $('ktPanel');
let show = (...nodes) => panel.replaceChildren(...nodes.filter(Boolean));
const rows = list => { const ul = el('ul', 'kt-rows'); for (const [k, v, cls] of list) { if (v == null || v === '') continue; const li = el('li', cls); li.append(el('span', '', k), el('b', '', v)); ul.append(li); } return ul; };
const pin = new ml.Marker({ color: '#76CAFC' });
let seq = 0, last = null;

/* Введення логіста. Порожнє поле — типове значення, і текст панелі називає числа, за якими пораховано. Непорожнє поле
   поза межами зупиняє розрахунок (why): за типовим замість введеного вийшло б «у межах норми» для вантажу, якому
   потрібен дозвіл. Поле number віддає '' і для нерозбірливого вводу — його відрізняє validity.badInput. */
const field = i => i.validity.badInput ? '?' : i.value;
const entry = () => {
  const raw = {}; for (const i of $('ktDims').elements) if (i.name) raw[i.name] = field(i);
  const { dims, bad } = parse(raw), v = readSpeed(field($('ktSpeed'))), dimsWhy = refusal(bad);
  return { dims, v, dimsWhy, why: v == null ? [...dimsWhy, `швидкість — число від ${SPEED.min} до ${SPEED.max} км/год`] : dimsWhy };
};
const stopText = why => `Розрахунок зупинено. Виправте: ${why.join('; ')}. За типовими значеннями замість введених не рахуємо.`;
const dimsQuery = d => Object.entries(d).map(([k, v]) => `&${k}=${v}`).join('');
const dimsText = d => `${dec(d.h ?? 4)} × ${dec(d.w ?? 2.55)} × ${dec(d.l ?? 16.5)} м, ${dec(d.t ?? 40)} т`;

async function inspect(lat, lon, title) {
  last = { lat, lon, title };
  const { dims: used, v, why } = entry();                                   // текст панелі — рівно про ті габарити й швидкість, що пішли в розрахунок
  const my = ++seq, at = `${lat.toFixed(6)},${lon.toFixed(6)}`;
  pin.setLngLat([lon, lat]).addTo(map);
  if (why.length) {                                                         // жодного запиту: відповідь про інший автопоїзд гірша за відсутню
    map.getSource('route').setData({ type: 'FeatureCollection', features: [] });
    show(el('p', 'kt-eyebrow', 'Точка'), el('h1', 'kt-h', title || 'Точка на карті'), el('p', 'kt-coord', `${lat.toFixed(5)}° пн. ш., ${lon.toFixed(5)}° сх. д.`),
      el('p', 'kt-note kt-err', stopText(why)));
    reach();
    return;
  }
  show(el('p', 'kt-eyebrow', 'Точка'), el('h1', 'kt-h', title || 'Шукаємо…'), el('p', 'kt-coord', `${lat.toFixed(5)}° пн. ш., ${lon.toFixed(5)}° сх. д.`));
  const [loc, rt] = await Promise.allSettled([api(`locate?at=${at}`), api(`route?from=${BASE.lat},${BASE.lon}&to=${at}${dimsQuery(used)}`)]);
  if (my !== seq) return;                                                   // новіший клік уже в роботі
  const L = loc.status === 'fulfilled' ? loc.value : null, R = rt.status === 'fulfilled' ? rt.value : null;
  const place = L && L.place, rd = L && L.road, adm = L && L.admin;
  const name = title || (place ? place.name : 'Точка на карті');
  const nodes = [el('p', 'kt-eyebrow', place ? `${KIND[place.kind] || place.kind}${place.km > .3 && !title ? ` · за ${km(place.km)}` : ''}` : 'Точка'),
    el('h1', 'kt-h', name), el('p', 'kt-coord', `${lat.toFixed(5)}° пн. ш., ${lon.toFixed(5)}° сх. д.`)];
  if (adm) nodes.push(rows([['Громада', adm.hromada && adm.hromada.name], ['Район', adm.raion && adm.raion.name], ['Область', adm.oblast && adm.oblast.name],
    ['КАТОТТГ громади', adm.hromada && adm.hromada.katottg]]));
  if (rd) {
    /* справжні теги лінії OSM (шар roads.sqlite); чого в них немає — сказано прямо, а категорія рушія позначена як оцінка */
    const osm = roadFacts(rd.osm, used, { surface: SURFACE[rd.surface] || rd.surface, structure: rd.bridge ? 'міст' : rd.tunnel ? 'тунель' : '' });
    nodes.push(rows([['Дорога', rd.names.join(' · ') || 'без назви'], ['Клас', ROAD[rd.class] || rd.class], ...osm.rows]));
    if (osm.warnings.length) {
      const ul = el('ul', 'kt-norms kt-road-warn');
      ul.append(...osm.warnings.map(w => el('li', w.key === 'over' ? 'is-permit' : 'is-local', w.text)));
      nodes.push(ul);
    }
    nodes.push(el('p', 'kt-note', rd.osm ? `Дані лінії OSM ${rd.way}: записи картографів на дату даних; відсутність обмеження тут не означає, що його немає на дорозі.`
      : 'Для цієї лінії в шарі дорожніх ознак OSM записів немає: обмеження маси й габаритів невідомі. Відсутність обмеження тут не означає, що його немає на дорозі.'));
  }
  if (R) {
    nodes.push(el('p', 'kt-eyebrow', 'Від бази · Полтава'), rows([['По прямій (WGS84)', km(R.geodesic_km)],
      ['Автопоїзд із тралом', R.truck ? `${km(R.truck.km)} · ${hm(minutes(R.truck.km, v))}` : 'проїзду немає', 'is-truck']]),
    el('p', 'kt-note', R.truck ? `Автопоїзд: ${dimsText(used)}; час — за середньої швидкості ${dec(v)} км/год без зупинок. Негабарит і дозволи погоджуємо окремо.`
      : `До цієї точки автопоїзд ${dimsText(used)} за даними карти не доїде: обмеження для вантажних. Оберіть точку на ширшій дорозі поруч або зателефонуйте — підберемо під’їзд.`));
    const sh = R.truck && summarize(R.truck.sheet, used);
    if (sh) {                                                               // лист маршруту: усе на шляху автопоїзда, з кілометром
      nodes.push(el('p', 'kt-eyebrow', 'Лист маршруту автопоїзда'), rows([['Державними дорогами', km(sh.kinds.state)], ['Місцевими', km(sh.kinds.local)],
        ['Без номера дороги', km(sh.kinds.unknown)], ['Без даних OSM', km(sh.noData)]]));
      if (sh.issues.length) {
        const ul = el('ul', 'kt-norms kt-road-warn');
        ul.append(...sh.issues.slice(0, 30).map(i => el('li', i.key === 'over' ? 'is-permit' : 'is-local', `${dec(i.at)} км · ${i.text}`)));
        nodes.push(ul);
      }
      nodes.push(el('p', 'kt-note', `${sh.complete ? '' : 'Лист скорочено: маршрут довший за межу. '}Відсутність обмеження в листі не означає, що його немає на дорозі: дані OSM на дату релізу.`));
    } else if (R.truck) {                                                   // аудит 13.12: листа немає — так і сказати, а не мовчати
      nodes.push(el('p', 'kt-note kt-err', 'Лист маршруту не побудовано: обмеження на шляху автопоїзда не перевірено. Перед рейсом звірте маршрут окремо.'));
    }
    map.getSource('route').setData({ type: 'FeatureCollection', features: ['truck'].filter(p => R[p]).map(p => ({ type: 'Feature', properties: { profile: p }, geometry: { type: 'LineString', coordinates: decode(R[p].shape) } })) });
  } else {
    map.getSource('route').setData({ type: 'FeatureCollection', features: [] });
    nodes.push(el('p', 'kt-note kt-err', rt.reason && rt.reason.message === 'no_route' ? 'Дорогою сюди не доїхати: поруч немає проїзної дороги.' : 'Маршрути тимчасово недоступні. Відстань підкажемо телефоном.'));
  }
  show(...nodes);
  reach();
}
const norms = () => { const { dims, dimsWhy } = entry();
  $('ktNorms').replaceChildren(...(dimsWhy.length ? [el('li', 'is-stop', stopText(dimsWhy))] : assess(dims).map(x => el('li', `is-${x.key}`, x.text)))); };
norms();
$('ktDims').addEventListener('change', () => { norms(); axles(); if (last) inspect(last.lat, last.lon, last.title); else reach(); });

/* Пресети техніки: інструмент під важкий транспорт — маса з маси машини плюс тягач і трал; габарити завантаженого
   автопоїзда — типові (уточнюються за паспортом). Легкові авто для цієї карти не мають сенсу й прибрані. */
const PRESETS = [
  { g: 'Екскаватори', items: [
    ['Гусеничний екскаватор 22 т (на тралі 40 т)', 4.3, 3.4, 16.5, 42],
    ['Гусеничний екскаватор 31 т (на тралі 60 т)', 4.4, 3.5, 18, 51],
    ['Гусеничний екскаватор 44 т (на тралі 60 т)', 4.5, 3.6, 22, 64] ] },
  { g: 'Бульдозери', items: [
    ['Бульдозер 22 т (на тралі 40 т)', 4.3, 3.6, 16.5, 42],
    ['Бульдозер 30 т (на тралі 60 т)', 4.4, 3.8, 18, 50] ] },
  { g: 'Дорожня техніка', items: [
    ['Автогрейдер 18 т (на тралі 40 т)', 4.2, 3.0, 16.5, 38],
    ['Асфальтоукладач 21 т (на тралі 40 т)', 4.3, 3.2, 16.5, 41] ] },
  { g: 'Автокрани (самохід)', items: [
    ['Автокран 25 т', 3.9, 2.75, 12, 30],
    ['Автокран 55 т', 4.0, 3.0, 14, 44],
    ['Автокран 70 т', 4.0, 3.0, 15, 48] ] },
  { g: 'Трали (порожні)', items: [
    ['Трал 40 т — тягач із напівпричепом', 4.0, 2.55, 16.5, 20],
    ['Трал 60 т — тягач із напівпричепом', 4.0, 3.0, 22, 26] ] },
];
(function fillPresets() {
  const sel = $('ktPreset'); if (!sel) return;
  sel.append(el('option', '', 'Ввести габарити вручну'));
  for (const { g, items } of PRESETS) {
    const og = document.createElement('optgroup'); og.label = g;
    items.forEach(([name], i) => { const o = el('option', '', name); o.value = `${g}|${i}`; og.append(o); });
    sel.append(og);
  }
  sel.addEventListener('change', () => {
    const [g, i] = sel.value.split('|'); const grp = PRESETS.find(p => p.g === g);
    if (!grp) { $('ktPresetNote')?.remove(); return; }
    const [, h, w, l, t] = grp.items[+i];
    for (const [name, v] of Object.entries({ h, w, l, t })) {
      const inp = $('ktDims').querySelector(`input[name=${name}]`); if (inp) inp.value = String(v);   // number input — крапка
    }
    let note = $('ktPresetNote');
    if (!note) { note = el('p', 'kt-note'); note.id = 'ktPresetNote'; $('ktPresetWrap').after(note); }
    note.textContent = 'Габарити й маса — типові для завантаженого автопоїзда; уточніть за паспортом машини. Розрахунок нижче — за цими числами.';
    $('ktDims').dispatchEvent(new Event('change'));
  });
})();

/* Висувна нижня панель на телефоні: грип відкриває/закриває, клік по карті сам відкриває деталі. */
const side = $('ktSide'), grip = $('ktGrip'), gripLabel = $('ktGripLabel');
const openSheet = (on) => { if (!side) return; side.classList.toggle('is-open', on); grip?.setAttribute('aria-expanded', String(on)); };
grip?.addEventListener('click', () => openSheet(!side.classList.contains('is-open')));
const baseShow = show;
show = (...nodes) => {                                                       // будь-який результат у панелі — відкрити й підписати грип
  baseShow(...nodes);
  const head = panel.querySelector('.kt-h'); if (gripLabel && head) gripLabel.textContent = head.textContent;
  openSheet(true);
};

/* Осі трала: типова схема (тягач 3 осі + напівпричіп 3 осі), кількість осей — 2–9 (рецензія PR 166: 2+2 з межею 36 т,
   одиночний автомобіль, трал 3+4); перевірка — ПДР 22.5б/в, плата — № 879. Ядро — web/js/karta-axles.mjs; тут лише поля й текст. */
// Типова схема — законний 3+3 на 40 т: та сама маса, що в полі «Маса» (рецензія PR 185 — маршрут і осі описують один автопоїзд)
const AXLES = [[6.5, 3.6, false, false], [8, 1.35, true, false], [8, 4.2, true, false], [6, 1.31, true, true], [6, 1.31, true, true], [5.5, 1.31, true, true]];
const NEW_AXLE = [8, 1.31, true, true], AXLES_MAX = 9;
const axBox = $('ktAxles'), axCount = $('ktAxleCount');
// «0» — менше за мінімум, отже 2 осі (як «1»), а не типова схема: `|| AXLES.length` раніше ловив і нуль. Порожнє поле — типова.
const axleCount = () => {
  const v = axCount.value.trim() === '' ? NaN : Math.round(Number(axCount.value));
  return Number.isFinite(v) ? Math.min(AXLES_MAX, Math.max(2, v)) : AXLES.length;
};
function axleRows() {
  const f = /** @type {any} */ (axBox).elements, n = axleCount();
  const vals = Array.from({ length: n }, (_, i) => f[`t${i}`]                     // наявні значення зберігаються, нові осі — типові
    ? [f[`t${i}`].value, f[`g${i}`] ? f[`g${i}`].value : String((AXLES[i] || NEW_AXLE)[1]), f[`w${i}`].checked, f[`p${i}`].checked]
    : (AXLES[i] || NEW_AXLE));
  const num = (name, value, label, min, max) => { const inp = el('input'); inp.type = 'number'; inp.step = 'any'; inp.min = String(min); inp.max = String(max);
    inp.inputMode = 'decimal'; inp.name = name; inp.value = String(value); inp.setAttribute('aria-label', label); return inp; };
  const box = (name, checked, text) => { const l = el('label'); const c = el('input'); c.type = 'checkbox'; c.name = name; c.checked = checked; l.append(c, el('span', '', text)); return l; };
  axBox.replaceChildren(axBox.querySelector('legend'));
  vals.forEach(([t, gap, twin, trailer], i) => axBox.append(el('span', '', `${i + 1}`), num(`t${i}`, t, `Вісь ${i + 1}: навантаження, т`, 0.5, 60),
    i === n - 1 ? el('span') : num(`g${i}`, gap, `Від осі ${i + 1} до осі ${i + 2}, м`, 0.3, 20), box(`w${i}`, twin, 'спарені'), box(`p${i}`, trailer, 'напівпричіп')));
}
axleRows();
function axles() {
  const f = /** @type {any} */ (axBox).elements, out = $('ktAxleOut'), n = axleCount();
  const ax = Array.from({ length: n }, (_, i) => ({ t: Number(f[`t${i}`].value), twin: f[`w${i}`].checked, trailer: f[`p${i}`].checked }));
  const gaps = Array.from({ length: n - 1 }, (_, i) => Number(f[`g${i}`].value));
  const { dims } = entry();
  let r;
  try { r = check({ axles: ax, gaps, h: dims.h, w: dims.w, l: dims.l }); } catch (e) { out.replaceChildren(el('li', 'is-stop', `Схема осей: ${e.message}.`)); return null; }
  const eur = Number($('ktEur').value), per100 = feeUah(r.feePerKm, 100, eur);
  out.replaceChildren(
    el('li', r.permit ? 'is-permit' : 'is-ok', `${r.permit ? 'Потрібен дозвіл' : 'Осі й маса в нормі'}: маса ${dec(r.mass)} т${r.grossLimit == null ? ' — межу маси для такої схеми таблиця не визначає' : ` з ${dec(r.grossLimit)} т`} (дороги державного значення).`),
    ...r.groups.map(g => el('li', g.limit == null || g.overPct > 0 ? 'is-permit' : 'is-local', describeGroup(g))),
    el('li', 'is-local', r.feePerKm == null ? `Державна плата: ${r.feeNote}.`
      : `Державна плата: ${dec(r.feePerKm)} €/км доріг державного значення${per100 == null ? '' : ` ≈ ${dec(per100)} грн за 100 км`} (постанова КМУ № 879).`));
  if (dims.t != null && Math.abs(dims.t - r.mass) > 1e-9)             // маса вписана руками інша — сказати, за якою рахується маршрут
    out.append(el('li', 'is-permit', `Маса в габаритах — ${dec(dims.t)} т, а сума осей — ${dec(r.mass)} т: маршрут і зона рахуються за ${dec(dims.t)} т.`));
  return r;
}
// Змінили осі — маса автопоїзда в габаритах стає їх сумою, і маршрут перераховується для того самого автопоїзда.
function axlesEdited() {
  const r = axles(), mass = /** @type {HTMLInputElement} */ ($('ktDims').querySelector('input[name=t]'));
  if (r && Number(mass.value) !== r.mass) { mass.value = String(r.mass); $('ktDims').dispatchEvent(new Event('change')); }
}
axBox.addEventListener('change', axlesEdited); $('ktEur').addEventListener('change', axles);
axCount.addEventListener('change', () => { axleRows(); axlesEdited(); }); axles();

/* зона досяжності (ізохрона) автопоїздом із введеними габаритами: від обраної точки, а доки її немає — від бази */
let isoSeq = 0;
async function reach() {
  const min = Number($('ktIsoMin').value), my = ++isoSeq, p = last || BASE, { dims: used, v, why } = entry(), empty = { type: 'FeatureCollection', features: [] };
  if (!min) { map.getSource('iso').setData(empty); return; }
  if (why.length) { map.getSource('iso').setData(empty); $('ktIsoNote').textContent = stopText(why); return; }
  const fc = await api(`iso?at=${p.lat.toFixed(6)},${p.lon.toFixed(6)}&km=${reachKm(min, v)}&profile=truck${dimsQuery(used)}`).catch(() => null);
  if (my !== isoSeq) return;
  map.getSource('iso').setData(fc ? { type: 'FeatureCollection', features: fc.features } : empty);
  $('ktIsoNote').textContent = fc ? `Куди автопоїзд ${dimsText(used)} доїде за ${hm(min)} від ${last ? 'обраної точки' : 'бази'} зі швидкістю ${dec(v)} км/год: дорогами до ${km(reachKm(min, v))}.` : 'Зона досяжності тимчасово недоступна.';
}
$('ktIsoMin').addEventListener('change', reach);
$('ktSpeed').addEventListener('change', () => { if (last) inspect(last.lat, last.lon, last.title); else reach(); });

/* знаки обмежень з OSM (власний шар даних): підпис — вид і число, як на знаку */
const SIGN = { h: v => `↕ ${v} м`, w: v => `↔ ${v} м`, l: v => `довжина ${v} м`, t: v => `${v} т`, a: v => `вісь ${v} т`, x: () => 'вантажним зась' };
fetch('../geo/restrictions.json').then(r => r.ok ? r.json() : null).then(d => { if (!d) return;
  const put = () => map.getSource('restr').setData({ type: 'FeatureCollection', features: d.rows.map(([kind, value, lat, lon]) => ({ type: 'Feature',
    properties: { kind, value, label: SIGN[kind](String(value).replace('.', ',')) }, geometry: { type: 'Point', coordinates: [lon, lat] } })) });
  map.loaded() ? put() : map.once('load', put);
  $('ktRestrNote').textContent = `Знаків обмежень на карті: ${d.rows.length}. Позначено не все: відсутність знака тут не означає, що обмеження немає на дорозі.`;
}).catch(() => {});

/* шари */
$('ktLayers').addEventListener('change', e => { const t = e.target; if (!t.dataset.layers) return;
  for (const id of t.dataset.layers.split(',')) for (const l of map.getStyle().layers) if (l.id === id || l.id.startsWith(`${id}-`) && id !== 'route') map.setLayoutProperty(l.id, 'visibility', t.checked ? 'visible' : 'none'); });

/* масштабна лінійка: Web Mercator, тайл 512 px → м/px = 2πa·cos φ / (512·2^z); відрізок — 1, 2 або 5 × 10ⁿ */
const scale = () => { const mpp = 2 * Math.PI * 6378137 * Math.cos(map.getCenter().lat * Math.PI / 180) / (512 * 2 ** map.getZoom());
  const raw = mpp * 110, pow = 10 ** Math.floor(Math.log10(raw)), len = [5, 2, 1].map(k => k * pow).find(v => v <= raw);
  const box = $('ktScale'); box.firstElementChild.style.width = `${(len / mpp).toFixed(1)}px`; box.lastElementChild.textContent = len >= 1000 ? `${len / 1000} км` : `${len} м`; box.dataset.m = String(len); };
map.on('move', scale); scale();
map.on('click', e => { if (!e.originalEvent.defaultPrevented) inspect(e.lngLat.lat, e.lngLat.lng); });

/* наші об'єкти — один файл даних media/map/objects.json */
function card(o) {
  seq++;
  const nodes = [el('p', 'kt-eyebrow', o.kind === 'base' ? 'База' : 'Об’єкт'), el('h1', 'kt-h', o.name)];
  for (const src of o.photos || []) { const img = el('img', 'kt-photo'); img.src = `../${src}`; img.alt = o.name; img.loading = 'lazy'; img.decoding = 'async'; nodes.push(img); }
  nodes.push(rows([['Статус', o.status], ['Роботи', o.work], ['Дата', o.date], ['Замовник', o.client], ['Техніка', (o.machines || []).join(', ')]]), o.note ? el('p', 'kt-note', o.note) : null);
  show(...nodes);
}
fetch('../media/map/objects.json').then(r => r.json()).then(d => {
  for (const o of d.objects) {
    const b = el('button', 'kt-flag'); b.type = 'button'; b.title = o.name; b.setAttribute('aria-label', o.name);
    b.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); card(o); });
    new ml.Marker({ element: b, anchor: 'bottom-left', offset: [-5, 0] }).setLngLat([o.lon, o.lat]).addTo(map);
  }
}).catch(() => {});

/* пошук поселення */
const q = $('ktQ'), hits = $('ktHits');
let timer = 0, token = 0;
const pick = p => { hits.hidden = true; q.value = p.name; map.flyTo({ center: [p.lon, p.lat], zoom: Math.max(map.getZoom(), p.kind === 'city' ? 10.5 : 12.5) }); inspect(p.lat, p.lon, p.name); };
const find = async () => {
  const text = q.value.trim(), my = ++token;
  if (text.length < 2) { hits.hidden = true; return []; }
  const places = await api(`search?q=${encodeURIComponent(text)}`).then(j => j.places, () => []);
  if (my !== token) return [];
  hits.replaceChildren(...(places.length ? places : [null]).map(p => { const li = el('li');
    if (!p) { li.append(el('small', '', 'Нічого не знайдено')); return li; }
    const b = el('button'); b.type = 'button'; b.append(el('span', '', p.name), el('small', '', KIND[p.kind] || p.kind)); b.addEventListener('click', () => pick(p)); li.append(b); return li; }));
  hits.hidden = false;
  return places;
};
q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(find, 220); });
$('ktSearch').addEventListener('submit', async e => { e.preventDefault(); clearTimeout(timer); const p = await find(); if (p[0]) pick(p[0]); });
addEventListener('keydown', e => { if (e.key === 'Escape') hits.hidden = true; });

/* дата даних — прямо в інтерфейсі; без даних кажемо це прямо */
api('meta').then(m => { const d = new Date(m.osm_timestamp);
  $('ktData').textContent = `Дані OSM станом на ${d.toLocaleDateString('uk-UA', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'Europe/Kyiv' })}`; },
() => { const n = $('ktData'); n.textContent = 'Картографічні дані ще не встановлено'; n.classList.add('is-off'); });
