/* Лист маршруту автопоїзда → зведення для логіста. Чиста функція без DOM; дані — server/geo.py: sheet (ділянки ліній OSM
   з кілометром від старту і тегами шару доріг). Тип дороги — за номером: М, Н, Р, Т — державного значення, О, С — місцеві
   (ПДР п. 22.5: на місцевих межа маси 24 т і 7 т на вісь). Номера немає — тип невідомий, і це сказано числом. */
import { describe } from './karta-road.mjs';

const STATE = /^[МНРТ]-/, LOCAL = /^[ОС]-/;
export const LOCAL_T = 24;
const r1 = v => Math.round(v * 10) / 10;

/** @param {string | undefined} ref  @returns {'state' | 'local' | 'unknown'} */
export function roadKind(ref) {
  const first = String(ref ?? '').split(';')[0].trim();
  return STATE.test(first) ? 'state' : LOCAL.test(first) ? 'local' : 'unknown';
}

/** @param {{km: number, complete: boolean, runs: {from_km: number, km: number, osm: Record<string, string> | null}[]} | null | undefined} sheet
 *  @param {{h?: number, w?: number, l?: number, t?: number}} dims
 *  @returns {null | {km: number, complete: boolean, kinds: {state: number, local: number, unknown: number}, noData: number,
 *    issues: {at: number, key: string, text: string}[]}}  null — листа немає */
export function summarize(sheet, dims = {}) {
  if (!sheet || !Array.isArray(sheet.runs)) return null;
  const kinds = { state: 0, local: 0, unknown: 0 }, issues = [];
  let noData = 0;
  for (const run of sheet.runs) {
    const len = Number(run.km) || 0, osm = run.osm && typeof run.osm === 'object' ? run.osm : null;
    kinds[roadKind(osm && osm.ref)] += len;
    if (!osm) { noData += len; continue; }
    for (const w of describe(osm, dims).warnings) issues.push({ at: r1(Number(run.from_km) || 0), key: w.key, text: w.text });
  }
  const t = dims.t ?? 40, head = [], tt = String(t).replace('.', ',');
  if (t > LOCAL_T && kinds.local > 0)
    head.push({ at: 0, key: 'over', text: `${String(r1(kinds.local)).replace('.', ',')} км місцевими дорогами: там межа ${LOCAL_T} т, а маса ${tt} т — потрібен дозвіл або інший шлях.` });
  // аудит 13.12 (M2): дорога без номера (або з номером не за абеткою ДСТУ) може бути місцевою — з межею 24 т; мовчати не можна
  if (t > LOCAL_T && kinds.unknown > 0)
    head.push({ at: 0, key: 'local', text: `${String(r1(kinds.unknown)).replace('.', ',')} км доріг без номера в OSM: тип невідомий, а на місцевих межа ${LOCAL_T} т при масі ${tt} т — перевірте ці ділянки.` });
  issues.unshift(...head);
  return { km: r1(Number(sheet.km) || 0), complete: sheet.complete !== false, kinds: { state: r1(kinds.state), local: r1(kinds.local), unknown: r1(kinds.unknown) },
    noData: r1(noData), issues };
}
