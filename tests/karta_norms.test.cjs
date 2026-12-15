'use strict';
/* Норми габаритів (web/js/karta-norms.mjs): пороги — рівно з актів (docs/geo/NORMS.md); межа включно не є перевищенням. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const FILE = path.join(__dirname, '..', 'web', 'js', 'karta-norms.mjs');
const load = () => { assert.ok(fs.existsSync(FILE), 'web/js/karta-norms.mjs відсутній'); return import('../web/js/karta-norms.mjs'); };
const keys = (assess, d) => assess(d).map(x => x.key);

test('типовий автопоїзд 4,0 × 2,55 × 16,5 м, 40 т — без дозволу, але з межею місцевих доріг і спеки', async () => {
  const { assess } = await load();
  assert.deepEqual(keys(assess, {}), ['ok', 'local', 'heat']);
  assert.deepEqual(keys(assess, { h: 4, w: 2.6, l: 18.75, t: 40 }), ['ok', 'local', 'heat']);       // рівно на межі — ще норма
  assert.deepEqual(keys(assess, { t: 24 }), ['ok']);                                             // 24 т — і місцеві дороги в нормі
});

test('кожне перевищення називається числом, дозвіл потрібен від першого сантиметра понад норму', async () => {
  const { assess } = await load();
  const [first] = assess({ h: 4.05, w: 2.65, l: 18.8, t: 40.5 });
  assert.equal(first.key, 'permit');
  for (const part of ['ширина 2,65 м понад 2,6 м', 'висота 4,05 м понад 4 м', 'довжина 18,8 м понад 18,75 м', 'маса 40,5 т понад 40 т']) assert.ok(first.text.includes(part), part);
});

test('пороги супроводу й погоджень — постанова № 30: прикриття 3,5/24, поліція 3,75/30, залізниця 5/26/4,5/52, обстеження 60', async () => {
  const { assess } = await load();
  assert.deepEqual(keys(assess, { w: 3.5, l: 24, t: 24 }), ['permit']);                          // рівно пороги — без супроводу
  assert.deepEqual(keys(assess, { w: 3.51, t: 24 }), ['permit', 'escort']);
  assert.deepEqual(keys(assess, { l: 24.5, t: 24 }), ['permit', 'escort']);
  assert.deepEqual(keys(assess, { w: 3.76, t: 24 }), ['permit', 'escort', 'police']);
  assert.deepEqual(keys(assess, { l: 30.5, t: 24 }), ['permit', 'escort', 'police', 'rail']);
  assert.deepEqual(keys(assess, { h: 4.5, t: 24 }), ['permit']);
  assert.deepEqual(keys(assess, { h: 4.51, t: 24 }), ['permit', 'wires', 'rail']);
  assert.deepEqual(keys(assess, { t: 52 }), ['permit', 'local', 'heat']);
  assert.deepEqual(keys(assess, { t: 52.5 }), ['permit', 'rail', 'local', 'heat']);
  assert.deepEqual(keys(assess, { t: 60 }), ['permit', 'rail', 'local', 'heat']);
  assert.deepEqual(keys(assess, { t: 60.5 }), ['permit', 'rail', 'survey', 'local', 'heat']);
});

test('введення габаритів: порожнє — типове, десяткове число в межах — воно саме, решта зупиняє розрахунок, а не стає типовим', async () => {
  const { parse, refusal, RANGE, assess } = await load();
  assert.equal(typeof parse, 'function', 'parse відсутній');
  assert.deepEqual(parse({}), { dims: {}, bad: [] });
  assert.deepEqual(parse({ h: '', w: '  ', l: null, t: undefined }), { dims: {}, bad: [] });
  // жодної кратності кроку: 41,2 т — це 41,2 т і дозвіл, а не типові 40 т «у межах норми» (вада 12.12)
  assert.deepEqual(parse({ h: '4.02', w: '2,55', l: '16.7', t: '41.2' }), { dims: { h: 4.02, w: 2.55, l: 16.7, t: 41.2 }, bad: [] });
  assert.equal(assess(parse({ t: '41.2' }).dims)[0].key, 'permit');
  for (const [key, [lo, hi]] of Object.entries(RANGE)) {                                         // межі включно; сота частка поза ними — відмова
    assert.deepEqual(parse({ [key]: String(lo) }), { dims: { [key]: lo }, bad: [] }, `${key}=${lo}`);
    assert.deepEqual(parse({ [key]: String(hi) }), { dims: { [key]: hi }, bad: [] }, `${key}=${hi}`);
    for (const out of [(lo - 0.01).toFixed(2), (hi + 0.01).toFixed(2)]) assert.deepEqual(parse({ [key]: out }), { dims: {}, bad: [key] }, `${key}=${out}`);
  }
  for (const junk of ['?', 'abc', '1e1', '0x10', '-40', '+40', '40.', '.5', '40 т', 'NaN', 'Infinity', '1e309', '40.0.1'])
    assert.deepEqual(parse({ t: junk }), { dims: {}, bad: ['t'] }, junk);
  assert.deepEqual(parse({ h: '9', w: '2.55', t: '200' }), { dims: { w: 2.55 }, bad: ['h', 't'] });   // добрі поля лишаються, погані названо всі
  assert.deepEqual(refusal(['h', 't']), ['висота — число від 2 до 6 м', 'маса — число від 3,5 до 150 т']);
  assert.deepEqual(refusal([]), []);
});

test('межі введення одні на трьох рівнях: чиста функція, поля сторінки й сервер; крок поля не обмежує число', async () => {
  const { RANGE } = await load();
  const { SPEED } = await import('../web/js/karta-travel.mjs');
  assert.ok(RANGE, 'RANGE відсутній');
  const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'karta', 'index.html'), 'utf8');
  const geo = fs.readFileSync(path.join(__dirname, '..', 'server', 'geo.py'), 'utf8');
  const attr = (tag, name) => { const m = new RegExp(`\\s${name}="([^"]*)"`).exec(tag); assert.ok(m, `${name} у ${tag}`); return m[1]; };
  const inputs = html.match(/<input name="[hwlt]"[^>]*>/g) || [];
  assert.equal(inputs.length, 4);
  const page = Object.fromEntries(inputs.map(tag => [attr(tag, 'name'), [Number(attr(tag, 'min')), Number(attr(tag, 'max'))]]));
  assert.deepEqual(page, Object.fromEntries(Object.entries(RANGE).map(([k, v]) => [k, [...v]])));
  for (const tag of inputs) assert.equal(attr(tag, 'step'), 'any', tag);
  const limits = /^TRUCK_LIMITS = \{(.+)\}$/m.exec(geo);
  assert.ok(limits, 'TRUCK_LIMITS у server/geo.py');
  const server = Object.fromEntries([...limits[1].matchAll(/'(\w+)': \(([\d.]+), ([\d.]+)\)/g)].map(m => [m[1], [Number(m[2]), Number(m[3])]]));
  const dims = (({ height, width, length, weight }) => ({ height, width, length, weight }))(server);   // axle_load — серверна межа (рушій), не поле сторінки
  assert.deepEqual(dims, { height: [...RANGE.h], width: [...RANGE.w], length: [...RANGE.l], weight: [...RANGE.t] });
  const speedTag = (html.match(/<input id="ktSpeed"[^>]*>/) || [''])[0];
  assert.deepEqual([attr(speedTag, 'min'), attr(speedTag, 'max'), attr(speedTag, 'step')], [String(SPEED.min), String(SPEED.max), 'any']);
  for (const tag of [...inputs, speedTag]) assert.equal(attr(tag, 'inputmode'), 'decimal', tag);    // дробове число — клавіатура з десятковим роздільником
  const longest = Math.max(...[...html.matchAll(/<option value="(\d+)">/g)].map(m => Number(m[1])));
  const reach = /^REACH_KM = \(([\d.]+), ([\d.]+)\)/m.exec(geo);
  assert.ok(reach, 'REACH_KM у server/geo.py');
  assert.equal(Number(reach[2]), SPEED.max * longest / 60);                                      // найбільша зона сторінки ще проходить сервер
});

test('довжина тягача з напівпричепом (трала) без дозволу — 18,75 м, а не 22 м автопоїзда з причепом (ПДР п. 22.5а)', async () => {
  const { assess, LIMIT } = await load();
  assert.equal(LIMIT.l, 18.75);
  assert.deepEqual(keys(assess, { l: 18.75, t: 24 }), ['ok']);
  for (const l of [18.8, 20, 21.9, 22]) {                                  // до 12.12 тут карта казала «у межах норми»
    const [first] = assess({ l, t: 24 });
    assert.equal(first.key, 'permit', String(l));
    assert.match(first.text, new RegExp(`довжина ${String(l).replace('.', ',')} м понад 18,75 м`));
  }
  assert.match(assess({ t: 24 })[0].text, /18,75 м/);                        // і текст норми з комою, а не «18.75»
});
