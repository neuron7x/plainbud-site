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
    const r = envelope([P, P], [0, d], L, 0.0005);
    near(r.M, P * (2 * L - d) ** 2 / (8 * L), 1e-3, `M d=${d} L=${L}`);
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
