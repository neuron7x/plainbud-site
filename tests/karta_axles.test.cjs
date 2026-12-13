'use strict';
/* Осі й державна плата (web/js/karta-axles.mjs): таблиці ПДР п. 22.5 і ставки постанови КМУ № 879 — на кожній межі,
   плюс властивості, яких мусить триматися будь-яка правильна реалізація (Chen et al. 2018, метаморфні відношення). */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const FILE = path.join(__dirname, '..', 'web', 'js', 'karta-axles.mjs');
const load = () => { assert.ok(fs.existsSync(FILE), 'web/js/karta-axles.mjs відсутній'); return import('../web/js/karta-axles.mjs'); };
const G = (count, gaps, o = {}) => ({ count, gaps, twin: false, trailer: false, eachMax: 9, ...o });

test('межі груп осей — рівно за таблицею ПДР 22.5в, на перетині смуг — суворіша; поза таблицею — норма не визначена', async () => {
  const { groupLimit } = await load();
  const both = (g, st, lo) => { assert.equal(groupLimit(g, 'state'), st, JSON.stringify(g)); assert.equal(groupLimit(g, 'local'), lo, JSON.stringify(g)); };
  both(G(1, []), 11.5, 7);
  both(G(2, [0.99]), 11.5, 7);
  both(G(2, [1]), 16, 10);
  both(G(2, [1.3]), 16, 10);                                       // «від 1 до 1,3» і «від 1,3» перетинаються — суворіша
  both(G(2, [1.31]), 18, 10.5);
  both(G(2, [1.5], { twin: true, eachMax: 9.5 }), 19, 11.5);       // спарені колеса, кожна вісь ≤ 9,5 т
  both(G(2, [1.5], { twin: true, eachMax: 9.6 }), 18, 10.5);       // умова не виконана — нижчий рядок
  both(G(2, [1.8]), 18, 10.5);
  both(G(2, [1.81], { trailer: true }), 20, 11.5);
  both(G(2, [2.5], { trailer: true }), 20, 11.5);
  both(G(2, [1.81]), null, null);                                  // 1,8–2,5 м на тягачі таблиця не нормує
  both(G(3, [1.3, 1.2]), 21, 13);
  both(G(3, [1.31, 1.4]), 24, 14);
  both(G(3, [1.3, 1.41]), null, null);
  both(G(4, [1.3, 1.3, 1.3]), null, null);
});

test('маса: тягач 2+2 — 36 т, інші тягачі з напівпричепом — 40 т на державних, 24 т на місцевих', async () => {
  const { grossLimit, check } = await load();
  // одиночний автомобіль (рецензія PR 165): 2 осі — 18 / 14, 3 — 25 / 21, 4 — 32 / 24; 5+ — не нормовано
  assert.deepEqual([2, 3, 4].map(n => grossLimit(n, 0, 'state')), [18, 25, 32]);
  assert.deepEqual([2, 3, 4].map(n => grossLimit(n, 0, 'local')), [14, 21, 24]);
  assert.equal(grossLimit(5, 0, 'state'), null);
  const rigid = check({ axles: [{ t: 10 }, { t: 10 }], gaps: [4] });
  assert.equal(rigid.grossLimit, 18); assert.equal(rigid.permit, true);      // 20 т на двовісному — дозвіл, а не «в нормі»
  assert.equal(check({ axles: [{ t: 8 }, { t: 9 }], gaps: [4] }).permit, false);
  assert.equal(grossLimit(2, 2, 'state'), 36);
  assert.equal(grossLimit(2, 3, 'state'), 40);
  assert.equal(grossLimit(3, 3, 'state'), 40);
  assert.equal(grossLimit(3, 3, 'local'), 24);
});

const TRAL = {   // тягач 3 осі (передня + здвоєні 1,35 м зі спареними колесами) + напівпричіп 3 осі по 1,31 м
  axles: [{ t: 7 }, { t: 9, twin: true }, { t: 9, twin: true }, { t: 8, trailer: true, twin: true }, { t: 8, trailer: true, twin: true }, { t: 8, trailer: true, twin: true }],
  gaps: [3.6, 1.35, 4.2, 1.31, 1.31],
};

test('типовий трал 49 т: групи за 2,5 м, осі в нормі, маса понад 40 т — дозвіл і 0,4 €/км', async () => {
  const { check, groups, feeUah } = await load();
  assert.deepEqual(groups(TRAL.axles, TRAL.gaps).map(g => [g.count, g.load]), [[1, 7], [2, 18], [3, 24]]);
  const r = check(TRAL);
  assert.equal(r.mass, 49); assert.equal(r.grossLimit, 40);
  assert.deepEqual(r.groups.map(g => [g.limit, g.overPct]), [[11.5, 0], [19, 0], [24, 0]]);
  assert.equal(r.permit, true); assert.equal(r.feePerKm, 0.4);
  assert.equal(feeUah(r.feePerKm, 100, 50), 2000);
  assert.equal(feeUah(null, 100, 50), null);
  assert.equal(check({ ...TRAL, h: 4.5, w: 3.2 }).feePerKm, 0.52);           // + 2 габарити × 0,06
  const light = check({ axles: TRAL.axles.map(a => ({ ...a, t: 6 })), gaps: TRAL.gaps });
  assert.equal(light.permit, false); assert.equal(light.feePerKm, 0);
});

test('строєні з одиночними шинами — плата за перевантаження осі вдвічі; понад 60 т і понад 20 % — не вгадуємо', async () => {
  const { check } = await load();
  const single = TRAL.axles.map((a, i) => (i >= 3 ? { t: 26 / 3, trailer: true } : a));     // 26 т на строєних: +8,33 %
  const r = check({ axles: single, gaps: TRAL.gaps });
  assert.equal(r.groups[2].limit, 24); assert.ok(Math.abs(r.groups[2].overPct - 8.333) < 0.01);
  assert.equal(r.feePerKm, 0.4 + 0.2 * 2);                                    // маса 51 т (0,4) + вісь (5; 10] % × 2
  const heavy = check({ axles: TRAL.axles.map(a => ({ ...a, t: 11 })), gaps: TRAL.gaps });
  assert.equal(heavy.mass, 66); assert.equal(heavy.feePerKm, null); assert.match(heavy.feeNote, /понад 60 т/);
  assert.throws(() => check({ axles: TRAL.axles, gaps: [1] }), RangeError);
  assert.throws(() => check({ axles: [{ t: 0 }, { t: 5 }], gaps: [1] }), RangeError);
});

test('властивість: більше навантаження на будь-яку вісь ніколи не зменшує плату й не скасовує дозволу', async () => {
  const { check } = await load();
  for (let i = 0; i < TRAL.axles.length; i++) {
    let prev = check(TRAL);
    for (let add = 0.25; add <= 3; add += 0.25) {
      const axles = TRAL.axles.map((a, j) => (j === i ? { ...a, t: a.t + add } : a));
      const cur = check({ axles, gaps: TRAL.gaps });
      if (prev.feePerKm != null && cur.feePerKm != null) assert.ok(cur.feePerKm >= prev.feePerKm - 1e-9, `вісь ${i} +${add}: ${cur.feePerKm} < ${prev.feePerKm}`);
      assert.ok(!prev.permit || cur.permit, `вісь ${i} +${add}: дозвіл зник`);
      prev = cur;
    }
  }
});

test('аудит 13.12: сума групи без шуму рухомої коми (до грама) — 6,98 + 9,08 + 7,94 = 24 т рівно на межі; 24,0004 т — уже перевищення', async () => {
  const { check } = await load();
  const r = check({ axles: [{ t: 7 }, { t: 9 }, { t: 6.98, trailer: true }, { t: 9.08, trailer: true }, { t: 7.94, trailer: true }], gaps: [3.6, 6, 1.35, 1.35] });
  const tri = r.groups[2];
  assert.equal(tri.load, 24); assert.equal(tri.limit, 24); assert.equal(tri.overPct, 0);   // без округлення: 24.000000000000004 і «перевищення 0 %»
  assert.equal(r.permit, false); assert.equal(r.feePerKm, 0);
  // рецензія PR 179: округлення не мусить ховати справжнє перевищення в долях кілограма
  const over = check({ axles: [{ t: 7 }, { t: 9 }, { t: 8.0004, trailer: true }, { t: 8, trailer: true }, { t: 8, trailer: true }], gaps: [3.6, 6, 1.35, 1.35] });
  assert.equal(over.groups[2].load, 24.0004); assert.ok(over.groups[2].overPct > 0); assert.equal(over.permit, true);
});
