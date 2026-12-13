'use strict';
/* Відсів мостів порівнянням моментів (web/js/karta-bridge.mjs): лінії впливу однопрогінної балки проти аналітичних відповідей. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const FILE = path.join(__dirname, '..', 'web', 'js', 'karta-bridge.mjs');
const load = () => { assert.ok(fs.existsSync(FILE), 'web/js/karta-bridge.mjs відсутній'); return import('../web/js/karta-bridge.mjs'); };
const near = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg}: ${a} проти ${b}`);

test('одна сила P на прогоні L: M = PL/4, V = P (класична відповідь будівельної механіки)', async () => {
  const { envelope } = await load();
  for (const [P, L] of [[10, 8], [11.5, 20], [40, 33]]) {
    const r = envelope([P], [0], L);
    near(r.M, P * L / 4, 1e-9, `M ${P} т на ${L} м`);
    near(r.V, P, 1e-9, `V ${P} т на ${L} м`);
  }
});

test('дві рівні сили P з кроком d < 0,586 L: Mmax = P(2L − d)² / (8L); V = P(2 − d/L)', async () => {
  const { envelope } = await load();
  for (const [P, d, L] of [[9, 1.35, 10], [8, 4, 20], [11.5, 3.6, 12]]) {
    const r = envelope([P, P], [0, d], L);
    near(r.M, P * (2 * L - d) ** 2 / (8 * L), 1e-9, `M d=${d} L=${L}`);        // точний пошук — без похибки сітки
    near(r.V, P * (2 - d / L), 1e-9, `V d=${d} L=${L}`);
  }
});

test('порівняння: еталон проти самого себе — 1 на всіх прогонах; удвічі важчий — 2; той самий поїзд, розтягнутий, — не гірший', async () => {
  const { compare } = await load();
  const ref = { loads: [7, 9, 9, 8, 8, 8], gaps: [3.6, 1.35, 4.2, 1.31, 1.31] };
  const same = compare(ref, ref);
  assert.equal(same.worst, 1); assert.equal(same.worse, false);
  const heavy = compare({ ...ref, loads: ref.loads.map(t => t * 2) }, ref);
  assert.equal(heavy.worst, 2); assert.equal(heavy.worse, true);
  const longer = compare({ ...ref, gaps: ref.gaps.map(g => g * 1.5) }, ref);
  assert.equal(longer.worse, false);                                    // та сама маса на довшій базі — менший момент
  assert.ok(longer.rows.every(r => r.m <= 1 + 1e-9 && r.v <= 1 + 1e-9), JSON.stringify(longer.rows));
  assert.throws(() => compare({ loads: [1], gaps: [] }, ref, [0]), RangeError);
  // поїзд їде в обидва боки: важка вісь позаду дає ту саму поперечну силу, що й попереду
  const { envelope } = await load();
  near(envelope([2, 10], [0, 3], 10).V, envelope([10, 2], [0, 3], 10).V, 1e-9, 'V не залежить від напрямку руху');
});

test('властивість: момент і поперечна сила лінійні за навантаженням і монотонні за прогоном для однієї сили', async () => {
  const { envelope, positions } = await load();
  const pos = positions([3.6, 1.35, 4.2, 1.31, 1.31]);
  const base = envelope([7, 9, 9, 8, 8, 8], pos, 25);
  const scaled = envelope([7, 9, 9, 8, 8, 8].map(t => t * 3), pos, 25);
  near(scaled.M, base.M * 3, 1e-9, 'M лінійний'); near(scaled.V, base.V * 3, 1e-9, 'V лінійна');
  let prev = 0;
  for (let L = 2; L <= 60; L += 2) { const m = envelope([10], [0], L).M; assert.ok(m > prev); prev = m; }
});

test('рецензія PR 168: важка внутрішня вісь на опорі, крайня вже зійшла з прогону — реакція враховується', async () => {
  const { envelope } = await load();
  // осі 1 / 10 / 1 т через 3 м, прогін 10 м: середня на опорі, задня на 3 м, передня поза прогоном → 10 + 0,7 = 10,7 т
  near(envelope([1, 10, 1], [0, 3, 6], 10).V, 10.7, 1e-9, 'V з внутрішньою віссю на опорі');
  // осі 1 / 20 / 1 т через 10 м на прогоні 5 м: лише середня на прогоні — 20 т (стара сітка давала 1 т)
  near(envelope([1, 20, 1], [0, 10, 20], 5).V, 20, 1e-9, 'V: лише важка вісь на короткому прогоні');
  near(envelope([1, 20, 1], [0, 10, 20], 5).M, 20 * 5 / 4, 1e-9, 'M: лише важка вісь на короткому прогоні');
});

test('властивість: точний момент не менший за будь-яке положення поїзда на густій сітці (перебір 0,001 м)', async () => {
  const { envelope, positions } = await load();
  const cases = [[[7, 9, 9, 8, 8, 8], [3.6, 1.35, 4.2, 1.31, 1.31], 12], [[1, 20, 1], [10, 10], 23], [[6, 11, 11, 10, 10, 10, 10], [3.2, 1.4, 5.5, 1.5, 1.5, 1.5], 31]];
  for (const [loads, gaps, L] of cases) {
    const pos = positions(gaps), exact = envelope(loads, pos, L);
    let brute = 0;
    const lo = -pos[pos.length - 1], n = Math.round((L - lo) / 0.001);
    for (let k = 0; k <= n; k++) {                        // зсув поїзда s: вісь i на a = pos[i] + s; момент у кожному перерізі під віссю
      const s = lo + (L - lo) * k / n;
      for (let c = 0; c < loads.length; c++) {
        const x = pos[c] + s; if (x < 0 || x > L) continue;
        let m = 0;
        for (let i = 0; i < loads.length; i++) { const a = pos[i] + s; if (a >= 0 && a <= L) m += loads[i] * (a <= x ? a * (L - x) / L : x * (L - a) / L); }
        if (m > brute) brute = m;
      }
    }
    assert.ok(exact.M >= brute - 1e-9, `точний ${exact.M} < перебору ${brute}`);
    assert.ok(exact.M - brute < 1e-3 * exact.M, `точний ${exact.M} далеко від перебору ${brute}`);
  }
});
