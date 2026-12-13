'use strict';
/* Золоті вектори логістичних ядер (tests/contracts/logistics_vectors.json): файл мусить рівно збігатися з тим, що дають ядра JS
   зараз (tools/logistics_vectors.mjs). Зміна ядра без оновлення векторів — червоне тут; Python-порт тримає той самий файл
   (tests/test_logistics_parity.py), тож JS і Python не можуть розійтися непомітно. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.join(__dirname, '..');
const FILE = path.join(ROOT, 'tests', 'contracts', 'logistics_vectors.json');

test('вектори логістичних ядер збігаються з тим, що ядра JS дають зараз (файл не застарів)', async () => {
  assert.ok(fs.existsSync(FILE), 'tests/contracts/logistics_vectors.json відсутній');
  assert.ok(fs.existsSync(path.join(ROOT, 'tools', 'logistics_vectors.mjs')), 'tools/logistics_vectors.mjs відсутній');
  const { build, render } = await import('../tools/logistics_vectors.mjs');
  const text = fs.readFileSync(FILE, 'utf8');
  assert.equal(text, render(build()), 'перегенеруйте: node tools/logistics_vectors.mjs > tests/contracts/logistics_vectors.json');
});

test('вектори покривають кожну функцію ядер, межі таблиць, законні й незаконні автопоїзди та відмови', async () => {
  assert.ok(fs.existsSync(FILE), 'tests/contracts/logistics_vectors.json відсутній');
  const { cases } = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  const fns = new Set(cases.map(c => c.fn));
  for (const fn of ['groupLimit', 'grossLimit', 'check', 'feeUah', 'describeGroup', 'envelope', 'compare', 'number', 'describe', 'roadKind', 'summarize']) assert.ok(fns.has(fn), fn);
  const checks = cases.filter(c => c.fn === 'check' && c.out);
  assert.ok(checks.some(c => !c.out.permit) && checks.some(c => c.out.permit), 'є і законні, і з дозволом');
  assert.ok(checks.some(c => c.out.feePerKm == null) && checks.some(c => c.out.feePerKm > 0), 'є і визначена ставка, і «розраховує орган»');
  assert.ok(cases.filter(c => c.error).length >= 5, 'відмови на неузгодженому вході');
  assert.ok(cases.some(c => c.fn === 'compare' && c.out.worse) && cases.some(c => c.fn === 'compare' && !c.out.worse), 'відсів буває і «гірше», і «не гірше»');
});
