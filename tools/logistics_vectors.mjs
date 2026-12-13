/* Золоті вектори логістичних ядер: вхід → вихід web/js/karta-axles.mjs і web/js/karta-bridge.mjs.
   Той самий файл перевіряє Python-порт (server/logistics.py, tests/test_logistics_parity.py), а Node-тест
   (tests/logistics_parity.test.cjs) — що файл збігається з тим, що ядра JS дають зараз (не застарів).
   Запуск: node tools/logistics_vectors.mjs > tests/contracts/logistics_vectors.json
   Детерміновано: псевдовипадкові схеми з фіксованим зерном + ручні межові випадки таблиць ПДР і № 879. */
import * as A from '../web/js/karta-axles.mjs';
import * as B from '../web/js/karta-bridge.mjs';
import * as R from '../web/js/karta-road.mjs';
import * as S from '../web/js/karta-sheet.mjs';

function rng(seed) {                                       // mulberry32 — відтворюваний і в Python, але тут потрібен лише JS
  return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}
const r2 = v => Math.round(v * 100) / 100;
// Еталон для векторів порівняння — типовий законний 3+3 на 40 т. Це лише вхід векторів, а не норма: еталон для відсіву мостів
// (схема НК-80 / НК-100 ДБН В.1.2-15:2009 п. 8.4.1 — осі 20 / 25 т; відстань між осями — рисунок 8.2, ще не звірено) — ітерація Л6.
const REF = { loads: [6.5, 8, 8, 6, 6, 5.5], gaps: [3.4, 1.35, 5.5, 1.31, 1.31] };

export function build() {
  const cases = [];
  const run = (fn, args, call) => {
    try { cases.push({ fn, args, out: call() }); } catch (e) { cases.push({ fn, args, error: e.message }); }
  };
  // межі груп: відстані на межах смуг таблиці ПДР 22.5в
  for (const d of [0.9, 1, 1.29, 1.3, 1.31, 1.4, 1.41, 1.8, 1.81, 2.5, 2.51])
    for (const twin of [false, true]) for (const trailer of [false, true]) for (const eachMax of [9.5, 9.6]) for (const road of ['state', 'local']) {
      run('groupLimit', [{ count: 2, gaps: [d], twin, trailer, eachMax }, road], () => A.groupLimit({ count: 2, gaps: [d], twin, trailer, eachMax }, road));
      run('groupLimit', [{ count: 3, gaps: [d, 1], twin, trailer, eachMax }, road], () => A.groupLimit({ count: 3, gaps: [d, 1], twin, trailer, eachMax }, road));
    }
  for (const c of [1, 4, 5]) for (const road of ['state', 'local']) run('groupLimit', [{ count: c, gaps: Array(c - 1).fill(1.3), twin: true, trailer: true, eachMax: 8 }, road], () => A.groupLimit({ count: c, gaps: Array(c - 1).fill(1.3), twin: true, trailer: true, eachMax: 8 }, road));
  for (let t = 1; t <= 6; t++) for (let s = 0; s <= 4; s++) for (const road of ['state', 'local']) run('grossLimit', [t, s, road], () => A.grossLimit(t, s, road));
  // плата: маса й перевантаження рівно на межах смуг № 879
  const tri = (t, twin) => [{ t: 7 }, { t: 9.5, twin: true }, { t: 9.5, twin: true }, { t, trailer: true, twin }, { t, trailer: true, twin }, { t, trailer: true, twin }];
  const triGaps = [3.6, 1.35, 5, 1.31, 1.31];
  for (const t of [6, 8, 8.4, 8.8, 9.2, 9.6, 10.08, 10.4, 12, 13.5, 14.4, 15, 20]) for (const twin of [true, false]) for (const road of ['state', 'local'])
    run('check', [{ axles: tri(t, twin), gaps: triGaps }, road], () => A.check({ axles: tri(t, twin), gaps: triGaps }, road));
  for (const dims of [{ h: 4 }, { h: 4.01 }, { w: 2.6 }, { w: 2.61 }, { l: 18.75 }, { l: 18.76 }, { h: 4.5, w: 3.2, l: 22 }])
    run('check', [{ axles: tri(8, true), gaps: triGaps, ...dims }, 'state'], () => A.check({ axles: tri(8, true), gaps: triGaps, ...dims }, 'state'));
  for (const n of [2, 3, 4, 5]) {
    const axles = Array.from({ length: n }, (_, i) => ({ t: i ? 9 : 7, twin: i > 0 })), gaps = Array.from({ length: n - 1 }, (_, i) => i ? 1.35 : 3.8);
    for (const road of ['state', 'local']) run('check', [{ axles, gaps }, road], () => A.check({ axles, gaps }, road));
  }
  // законні типові автопоїзди (дозвіл не потрібен): 2+3 40 т, 3+3 40 т, 2+2 36 т, одиночні 18 / 25 т
  for (const [axles, gaps] of [
    [[{ t: 7 }, { t: 11, twin: true }, { t: 7.5, trailer: true, twin: true }, { t: 7.5, trailer: true, twin: true }, { t: 7, trailer: true, twin: true }], [3.6, 6, 1.31, 1.31]],
    [[{ t: 6.5 }, { t: 8, twin: true }, { t: 8, twin: true }, { t: 6, trailer: true, twin: true }, { t: 6, trailer: true, twin: true }, { t: 5.5, trailer: true, twin: true }], [3.4, 1.35, 5.5, 1.31, 1.31]],
    [[{ t: 7 }, { t: 11, twin: true }, { t: 9, trailer: true, twin: true }, { t: 9, trailer: true, twin: true }], [3.6, 6.5, 1.81]],
    [[{ t: 7 }, { t: 11, twin: true }], [4]], [[{ t: 7 }, { t: 9, twin: true }, { t: 9, twin: true }], [3.8, 1.35]]])
    for (const road of ['state', 'local']) {
      run('check', [{ axles, gaps }, road], () => A.check({ axles, gaps }, road));
    }
  // неузгоджений вхід — той самий текст відмови
  for (const truck of [{ axles: [{ t: 7 }], gaps: [] }, { axles: [{ t: 7 }, { t: 9 }], gaps: [] }, { axles: [{ t: 0 }, { t: 9 }], gaps: [3] },
    { axles: [{ t: 61 }, { t: 9 }], gaps: [3] }, { axles: [{ t: 7 }, { t: 9 }], gaps: [0] }, { axles: [{ t: 7 }, { t: 9 }], gaps: [21] }])
    run('check', [truck, 'state'], () => A.check(truck, 'state'));
  // псевдовипадкові автопоїзди: 2–9 осей, тягач + напівпричіп або одиночний
  const rand = rng(20261213);
  for (let k = 0; k < 80; k++) {
    const n = 2 + Math.floor(rand() * 8), tractor = 1 + Math.floor(rand() * Math.min(4, n - 1)) + (rand() < 0.15 ? n : 0);
    const axles = Array.from({ length: n }, (_, i) => ({ t: r2(3 + rand() * 13), twin: rand() < 0.6, trailer: i >= Math.min(tractor, n) }));
    const gaps = Array.from({ length: n - 1 }, () => r2(rand() < 0.6 ? 0.9 + rand() * 1.8 : 2.6 + rand() * 6));
    const truck = { axles, gaps, h: r2(3.5 + rand() * 1.5), w: r2(2.4 + rand() * 1), l: r2(12 + rand() * 10) };
    const road = rand() < 0.75 ? 'state' : 'local';
    run('check', [truck, road], () => A.check(truck, road));
    run('compare', [{ loads: axles.map(a => a.t), gaps }, REF], () => B.compare({ loads: axles.map(a => a.t), gaps }, REF));
  }
  for (const [fee, km, rate] of [[0.2, 100, 44.5], [0.66, 37.4, 47.12], [null, 100, 44.5], [0.2, -1, 44.5], [0.2, 100, 0], [0, 0, 1], [0.123, 333.3, 45.678]])
    run('feeUah', [fee, km, rate], () => A.feeUah(fee, km, rate));
  for (const g of [{ count: 1, load: 11.5, limit: 11.5, overPct: 0 }, { count: 2, load: 20.4, limit: 19, overPct: 7.368421052631584 }, { count: 3, load: 30, limit: null, overPct: null }, { count: 4, load: 40, limit: null, overPct: null }])
    run('describeGroup', [g], () => A.describeGroup(g));
  // мости: аналітичні випадки, внутрішня важка вісь, неузгоджений вхід
  for (const [loads, gaps, span] of [[[10], [], 8], [[9, 9], [1.35], 10], [[1, 10, 1], [3, 3], 10], [[1, 20, 1], [10, 10], 5], [[7, 9, 9, 8, 8, 8], [3.6, 1.35, 4.2, 1.31, 1.31], 25], [[1], [], 0], [[1, 2], [1], 7]])
    run('envelope', [loads, B.positions(gaps), span], () => B.envelope(loads, B.positions(gaps), span));
  run('envelope', [[1, 2], [0], 7], () => B.envelope([1, 2], [0], 7));
  // теги дороги OSM: числа знаків, одиниці, межі здорового глузду, доступ вантажних
  for (const [text, unit] of [['4', 'м'], ['4.2', 'м'], ['4,2 м'], ['4.2 m', 'м'], ['4.2 t', 'м'], ['12 т', 'т'], ['12t', 'т'], ['3500', 'т'], ['14\'0"', 'м'], ['default', 'т'], ['none'], [''], [null], ['  7 Т ', 'т'], ['٣', 'т']])
    run('number', [text, unit], () => R.number(text, unit));
  const tagSets = [{}, { surface: 'asphalt', smoothness: 'good', lanes: '2', width: '7.5', maxspeed: '90' }, { surface: 'щось', tracktype: 'grade3' }, { tracktype: 'grade4' },
    { bridge: 'yes', toll: 'no', ford: 'yes' }, { maxweight: '20' }, { maxweight: '3500' }, { maxweight: '0.5' }, { maxaxleload: '8' }, { maxheight: '3.8' }, { maxheight: '1.4' },
    { maxwidth: '2,5 м' }, { maxlength: '12 m' }, { maxheight: '4.2 t' }, { hgv: 'no' }, { hgv: 'destination' }, { hgv: 'delivery' }, { hgv: 'agricultural' }, { hgv: 'yes' },
    { maxspeed: 'UA:urban' }, { surface: ' ', maxweight: ' 40 ' }, { ref: 'М-03', maxweight: '40', maxheight: '4.5', maxwidth: '3', maxlength: '20', hgv: 'permit' }];
  const dimSets = [{}, { h: 4.6, w: 3.2, l: 22, t: 55 }, { h: 3.5, t: 18 }, { t: 40.5, l: 12.5 }];
  for (const osm of tagSets) for (const dims of dimSets) run('describe', [osm, dims], () => R.describe(osm, dims));
  for (const engine of [{ surface: 'тверде, рівне', structure: 'міст' }, { surface: '' }]) for (const osm of [null, {}, { tracktype: 'grade2' }, { bridge: 'no' }])
    run('describe', [osm, {}, engine], () => R.describe(osm, {}, engine));
  for (const ref of ['М-03', 'Н-31;Е40', 'Р-17', 'Т-1709', 'О-170301', 'С-210615', 'E40', '', null, ' Т-17 ;М-03', 'M-03'])
    run('roadKind', [ref], () => S.roadKind(ref));
  const run_ = (from_km, km, osm) => ({ way: 1, from_km, km, class: 'primary', osm });
  const sheets = [null, {}, { km: 0, runs: [], complete: true },
    { km: 84.4, complete: true, runs: [run_(0, 3.2, { ref: 'О-170301' }), run_(3.2, 60.1, { ref: 'М-03', maxweight: '40' }), run_(63.3, 2, null), run_(65.3, 19.1, { ref: 'С-210615', hgv: 'destination', maxheight: '4' })] },
    { km: 1200.5, complete: false, runs: [run_(0, 600.25, { ref: 'Н-31' }), run_(600.25, 600.25, { bridge: 'yes', maxweight: '25' })] }];
  for (const sh of sheets) for (const dims of dimSets) run('summarize', [sh, dims], () => S.summarize(sh, dims));
  return { _: 'Золоті вектори логістичних ядер (tools/logistics_vectors.mjs). JS і Python мусять давати рівно це; числа з рухомою комою — з допуском 1e-12 відносно.', cases };
}

/** Канонічний текст файла: один випадок — один рядок (diff читається по випадках). */
export const render = v => `{"_": ${JSON.stringify(v._)},\n "cases": [\n${v.cases.map(c => '  ' + JSON.stringify(c)).join(',\n')}\n ]\n}\n`;

if (import.meta.url === `file://${process.argv[1]}`) process.stdout.write(render(build()));
