/* Норми України для габаритів і маси автопоїзда — чиста функція без DOM. Числа й джерела: docs/geo/NORMS.md
   (ПДР п. 22.5 у редакції на 11.12.2026; постанови КМУ № 30 від 18.01.2001 і № 879 від 27.06.2007).
   Це підказка для планування, не юридичний висновок: дозвіл і маршрут погоджують органи, названі в актах. */
export const LIMIT = Object.freeze({ w: 2.6, h: 4.0, l: 18.75, t: 40 });   // без дозволу: тягач із напівпричепом (трал), дороги державного значення; ПДР п. 22.5а: 18,75 м (22 м — для автопоїзда з причепом)
export const LOCAL_T = 24;                                                  // місцеві дороги (обласні, районні): маса, т
/* Межі введення — ті самі, що server/geo.py TRUCK_LIMITS і min/max полів сторінки (паритет: tests/test_karta_page.py). */
export const RANGE = Object.freeze({ h: Object.freeze([2, 6]), w: Object.freeze([2, 6]), l: Object.freeze([6, 30]), t: Object.freeze([3.5, 150]) });
const FIELD = { h: ['висота', 'м'], w: ['ширина', 'м'], l: ['довжина', 'м'], t: ['маса', 'т'] };
const DECIMAL = /^\d+(?:\.\d+)?$/;
const n = v => String(v).replace('.', ',');

/** Сирі рядки полів → габарити. Порожнє поле — типове значення (ключа немає). Непорожнє, що не є десятковим числом
 *  у межах RANGE, потрапляє в bad: рахувати за типовим замість введеного — хибна відповідь, тому розрахунок зупиняють.
 *  @param {Record<string, unknown>} raw  @returns {{dims: {h?: number, w?: number, l?: number, t?: number}, bad: string[]}} */
export function parse(raw) {
  const dims = {}, bad = [];
  for (const [key, [lo, hi]] of Object.entries(RANGE)) {
    const text = String(raw[key] ?? '').trim().replace(',', '.');
    if (text === '') continue;
    const v = DECIMAL.test(text) ? Number(text) : NaN;
    if (v >= lo && v <= hi) dims[key] = v; else bad.push(key);
  }
  return { dims, bad };
}

/** @param {string[]} bad  ключі з parse().bad  @returns {string[]}  що виправити — назва поля і його межі */
export const refusal = bad => bad.map(k => `${FIELD[k][0]} — число від ${n(RANGE[k][0])} до ${n(RANGE[k][1])} ${FIELD[k][1]}`);

/** @param {{h?: number, w?: number, l?: number, t?: number}} d  висота, ширина, довжина (м), маса (т)
 *  @returns {{key: string, text: string}[]}  від загального до найсуворішого; порожні параметри = типові, у межах норми */
export function assess(d) {
  const h = d.h ?? 4, w = d.w ?? 2.55, l = d.l ?? 16.5, t = d.t ?? 40, out = [];
  const over = [w > LIMIT.w && `ширина ${n(w)} м понад ${n(LIMIT.w)} м`, h > LIMIT.h && `висота ${n(h)} м понад ${n(LIMIT.h)} м`,
    l > LIMIT.l && `довжина ${n(l)} м понад ${n(LIMIT.l)} м`, t > LIMIT.t && `маса ${n(t)} т понад ${LIMIT.t} т`].filter(Boolean);
  out.push(over.length ? { key: 'permit', text: `Потрібен дозвіл на проїзд: ${over.join('; ')}.` }
    : { key: 'ok', text: `У межах норми без дозволу: до ${n(LIMIT.w)} × ${n(LIMIT.h)} × ${n(LIMIT.l)} м і ${LIMIT.t} т на дорогах державного значення.` });
  if (w > 3.5 || l > 24) out.push({ key: 'escort', text: 'Автомобіль прикриття: ширина понад 3,5 м або довжина понад 24 м.' });
  if (w > 3.75 || l > 30) out.push({ key: 'police', text: 'Супровід патрульної поліції: ширина понад 3,75 м або довжина понад 30 м.' });
  if (h > 4.5) out.push({ key: 'wires', text: 'Висота понад 4,5 м: погодження з власниками електромереж і мостів.' });
  if (w > 5 || l > 26 || h > 4.5 || t > 52) out.push({ key: 'rail', text: 'Погодження із залізницею (переїзди): ширина понад 5 м, довжина понад 26 м, висота понад 4,5 м або маса понад 52 т.' });
  if (t > 60) out.push({ key: 'survey', text: 'Понад 60 т: обстеження мостів і споруд на маршруті коштом замовника.' });
  if (t > LOCAL_T) out.push({ key: 'local', text: `На місцевих дорогах (обласних, районних) межа — ${LOCAL_T} т і 7 т на вісь: понад це — лише дорогами державного значення або з дозволом.` },
    { key: 'heat', text: 'Удень за температури понад +28 °C рух обмежують для маси понад 24 т і осі понад 7 т.' });
  return out;
}
