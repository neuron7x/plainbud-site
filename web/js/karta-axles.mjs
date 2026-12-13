/* Осі автопоїзда й державна плата за перевищення — чиста детермінована функція без DOM і мережі.
   Джерела (звірено 12.12.2026 на zakon.rada.gov.ua, чинні редакції воєнного стану):
   — ПДР п. 22.5 пп. «б», «в» (постанова КМУ № 1306 від 10.10.2001; зміни № 1427 від 04.11.2026) — межі маси й осей;
   — постанова КМУ № 879 від 27.06.2007, пп. 27, 30, 31 і ставки плати (ред. № 105 від 09.02.2022 з № 748 від 21.07.2023).
   Межі таблиць, які текст актів не визначає однозначно, — fail-closed: на перетині смуг береться суворіша межа,
   а для «понад 60 т» і «понад 20 %» плата не рахується, а позначається як «потребує розрахунку органом» (null). */

export const SOURCE = Object.freeze({ axles: 'ПДР п. 22.5 (ред. на 04.11.2026)', fee: 'постанова КМУ № 879, п. 30–31 (ставки ред. 21.07.2023)' });
export const GROUP_GAP_M = 2.5;                         // № 879 п. 30: осі здвоєні/строєні, якщо відстань між суміжними ≤ 2,5 м
const n = v => String(Math.round(v * 100) / 100).replace('.', ',');

/** Межа групи осей, т, або null — таблиця для такої групи норми не визначає (погоджувати окремо).
 *  @param {{count: number, gaps: number[], twin: boolean, trailer: boolean, eachMax: number}} g  @param {'state'|'local'} road */
export function groupLimit(g, road) {
  const s = road === 'state';
  if (g.count === 1) return s ? 11.5 : 7;
  if (g.count === 2) {
    const d = g.gaps[0];
    if (d < 1) return s ? 11.5 : 7;
    if (d <= 1.3) return s ? 16 : 10;                   // «від 1 до 1,3»; на 1,3 смуги перетинаються — суворіша межа
    if (d <= 1.8) return g.twin && g.eachMax <= 9.5 ? (s ? 19 : 11.5) : (s ? 18 : 10.5);
    if (d <= GROUP_GAP_M) return g.trailer ? (s ? 20 : 11.5) : null;   // 1,8–2,5 м нормовано лише для причепів і напівпричепів
    return null;
  }
  if (g.count === 3) {
    const d = Math.max(...g.gaps);
    if (d <= 1.3) return s ? 21 : 13;
    if (d <= 1.4) return s ? 24 : 14;
    return null;                                          // строєні з відстанню понад 1,4 м таблиця не нормує
  }
  return null;                                            // 4 і більше осей поспіль — схема на розсуд органу (№ 879 п. 31)
}

/** Межа загальної маси, т (ПДР 22.5б). Без осей напівпричепа — одиночний автомобіль: 2 осі — 18 / 14, 3 осі — 25 / 21,
 *  4 осі — 32 / 24 (особливі рядки 26 т і 38 т вимагають умов, яких схема не описує, — береться суворіша межа).
 *  Тягач із напівпричепом: 2 + 2 — 36 т; інші — 40 т; на місцевих — 24 т. 5+ осей без напівпричепа — таблиця не нормує.
 *  @param {number} tractorAxles  @param {number} trailerAxles  @param {'state'|'local'} road  @returns {number | null} */
export function grossLimit(tractorAxles, trailerAxles, road) {
  if (trailerAxles === 0) {
    const rigid = { 2: [18, 14], 3: [25, 21], 4: [32, 24] }[tractorAxles];
    return rigid ? rigid[road === 'state' ? 0 : 1] : null;
  }
  if (road === 'local') return 24;
  if (tractorAxles === 2 && trailerAxles === 2) return 36;
  return 40;
}

/** Розбити осі на групи за відстанню ≤ 2,5 м. Кожна вісь: {t: навантаження, т; twin: спарені колеса; trailer: на напівпричепі}.
 *  gaps — відстані між суміжними осями, м (на одну менше, ніж осей).
 *  @param {{t: number, twin?: boolean, trailer?: boolean}[]} axles  @param {number[]} gaps */
export function groups(axles, gaps) {
  if (!Array.isArray(axles) || axles.length < 2 || !Array.isArray(gaps) || gaps.length !== axles.length - 1) throw new RangeError('осі й відстані не узгоджені');
  for (const a of axles) if (!(typeof a.t === 'number' && Number.isFinite(a.t) && a.t > 0 && a.t <= 60)) throw new RangeError('навантаження осі — число від 0 до 60 т');
  for (const d of gaps) if (!(typeof d === 'number' && Number.isFinite(d) && d > 0 && d <= 20)) throw new RangeError('відстань між осями — число від 0 до 20 м');
  const out = [];
  let cur = { axles: [axles[0]], gaps: [] };
  for (let i = 1; i < axles.length; i++) {
    const same = gaps[i - 1] <= GROUP_GAP_M && !!axles[i].trailer === !!axles[i - 1].trailer;   // група не переходить з тягача на напівпричіп
    if (same) { cur.axles.push(axles[i]); cur.gaps.push(gaps[i - 1]); } else { out.push(cur); cur = { axles: [axles[i]], gaps: [] }; }
  }
  out.push(cur);
  return out.map(g => ({ count: g.axles.length, gaps: g.gaps, load: Math.round(g.axles.reduce((s, a) => s + a.t, 0) * 1000) / 1000, twin: g.axles.every(a => !!a.twin),
    trailer: g.axles.every(a => !!a.trailer), eachMax: Math.max(...g.axles.map(a => a.t)) }));
}

const FEE_MASS = [[44, 0.2], [52, 0.4], [60, 0.54]];   // (40; 44], (44; 52], (52; 60] — €/км
const FEE_AXLE = [[5, 0.1], [10, 0.2], [20, 0.54]];     // перевищення осі, % від межі: (0; 5], (5; 10], (10; 20] — €/км
export const FEE_DIM = 0.06;                             // за кожен перевищений габарит — €/км

/** Перевірка автопоїзда й ставка плати за 1 км доріг державного значення.
 *  @param {{axles: {t: number, twin?: boolean, trailer?: boolean}[], gaps: number[], h?: number, w?: number, l?: number}} truck
 *  @param {'state'|'local'} [road]
 *  @returns {{mass: number, grossLimit: number, groups: object[], overDims: string[], permit: boolean, undefinedNorm: boolean,
 *             feePerKm: number | null, feeNote: string}} */
export function check(truck, road = 'state') {
  const gs = groups(truck.axles, truck.gaps);
  const tractor = truck.axles.filter(a => !a.trailer).length, trailer = truck.axles.length - tractor;
  const mass = Math.round(truck.axles.reduce((s, a) => s + a.t, 0) * 1000) / 1000;
  const gl = grossLimit(tractor, trailer, road);
  const rows = gs.map(g => { const limit = groupLimit(g, road); return { ...g, limit, overPct: limit == null ? null : Math.max(0, (g.load / limit - 1) * 100) }; });
  const overDims = [(truck.h ?? 4) > 4 && 'висота', (truck.w ?? 2.55) > 2.6 && 'ширина', (truck.l ?? 16.5) > 18.75 && 'довжина'].filter(Boolean);
  const undefinedNorm = gl == null || rows.some(r => r.limit == null);
  const permit = (gl != null && mass > gl) || rows.some(r => r.overPct > 0) || overDims.length > 0 || undefinedNorm;
  let fee = 0;
  const unknown = [];                                     // чому ставку не визначено — усі причини, не лише перша
  if (mass > 40) {
    const band = FEE_MASS.find(([top]) => mass <= top);
    if (band) fee += band[1]; else unknown.push('маса понад 60 т: ставку «за кожні наступні 10 т» розраховує орган — у карті не вгадуємо');
  }
  for (const r of rows) {
    if (!r.overPct) continue;
    const band = FEE_AXLE.find(([top]) => r.overPct <= top + 1e-9);
    if (band) fee += band[1] * (r.count === 3 && !r.twin ? 2 : 1);   // строєні з одиночними шинами — удвічі (№ 879 п. 31)
    else unknown.push('перевантаження осі понад 20 %: ставку «за кожні наступні 5 %» розраховує орган — у карті не вгадуємо');
  }
  fee += FEE_DIM * overDims.length;
  if (undefinedNorm) unknown.push('схему осей таблиця ПДР не нормує — межу й плату визначає орган під час погодження');
  const feeNote = unknown.length ? [...new Set(unknown)].join('; ')
    : 'державна плата за 1 км доріг державного значення; гривні — за курсом НБУ на день розрахунку (№ 879 п. 27)';
  return { mass, grossLimit: gl, groups: rows, overDims, permit, undefinedNorm, feePerKm: unknown.length ? null : Math.round(fee * 1000) / 1000, feeNote };
}

/** Плата за маршрут, грн: ставка × км державними дорогами × курс євро НБУ (вводить логіст). null — ставку не визначено.
 *  @param {number | null} feePerKm  @param {number} stateKm  @param {number} eurRate */
export function feeUah(feePerKm, stateKm, eurRate) {
  if (feePerKm == null || !(stateKm >= 0) || !(eurRate > 0)) return null;
  return Math.round(feePerKm * stateKm * eurRate * 100) / 100;
}

export const describeGroup = g => `${g.count === 1 ? 'одинарна вісь' : g.count === 2 ? 'здвоєні осі' : g.count === 3 ? 'строєні осі' : `${g.count} осі поспіль`}: ${n(g.load)} т` +
  (g.limit == null ? ' — норма не визначена' : ` з ${n(g.limit)} т${g.overPct > 0 ? `, перевищення ${n(g.overPct)} %` : ''}`);
