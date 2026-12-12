'use strict';
/* Теги дороги OSM → панель карти (web/js/karta-road.mjs): дослівно, без домислів; обмеження порівнюються з габаритами. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const FILE = path.join(__dirname, '..', 'web', 'js', 'karta-road.mjs');
const load = () => { assert.ok(fs.existsSync(FILE), 'web/js/karta-road.mjs відсутній'); return import('../web/js/karta-road.mjs'); };

test('матеріал, стан, смуги, ширина, швидкість і споруди — українськими словами; невідоме значення — як записано', async () => {
  const { describe } = await load();
  const { rows, warnings } = describe({ surface: 'asphalt', smoothness: 'bad', lanes: '2', width: '7.5', maxspeed: '90', bridge: 'yes', toll: 'yes' });
  assert.deepEqual(rows, [['Покриття (OSM)', 'асфальт'], ['Стан покриття', 'поганий'], ['Смуг', '2'], ['Ширина проїзної частини', '7,5 м'],
    ['Обмеження швидкості', '90 км/год'], ['Споруди', 'міст, платна дорога']]);
  assert.deepEqual(warnings, []);
  assert.deepEqual(describe({ surface: 'plastic', maxspeed: 'UA:urban' }).rows, [['Покриття (OSM)', 'plastic'], ['Обмеження швидкості', 'UA:urban']]);
  assert.deepEqual(describe({ tracktype: 'grade4' }).rows, [['Тип ґрунтівки', 'переважно ґрунт']]);
  assert.deepEqual(describe({ tracktype: 'grade4', surface: 'dirt' }).rows, [['Покриття (OSM)', 'ґрунт']]);   // матеріал важливіший за клас ґрунтівки
});

test('немає шару, тегів або сміття замість тегів — немає рядків, а не помилка', async () => {
  const { describe } = await load();
  for (const bad of [null, undefined, 'asphalt', 42, {}, { surface: '' }, { surface: '   ' }, { surface: 7 }]) assert.deepEqual(describe(bad), { rows: [], warnings: [] }, JSON.stringify(bad));
});

test('обмеження маси й габаритів — проти введених габаритів; межа включно ще проходить', async () => {
  const { describe } = await load();
  const keys = (osm, dims) => describe(osm, dims).warnings.map(w => w.key);
  assert.deepEqual(keys({ maxweight: '30' }), ['over']);                       // типовий автопоїзд 40 т
  assert.match(describe({ maxweight: '30 t' }).warnings[0].text, /маса 40 т понад 30 т/);
  assert.deepEqual(keys({ maxweight: '40' }), []);                             // рівно межа
  assert.deepEqual(keys({ maxweight: '30' }, { t: 24 }), []);
  assert.deepEqual(keys({ maxheight: '4,2 м' }, { h: 4.5 }), ['over']);
  assert.deepEqual(keys({ maxheight: '4.5' }, { h: 4.5 }), []);
  assert.deepEqual(keys({ maxwidth: '2.5' }), ['over']);                       // типова ширина 2,55 м
  assert.deepEqual(keys({ maxlength: '12' }), ['over']);
  assert.deepEqual(keys({ maxaxleload: '8' }), ['axle']);                      // схеми осей карта не знає — лише застереження
  assert.deepEqual(describe({ maxweight: '30' }).rows, [['Обмеження: маса', '30 т']]);
});

test('нерозібране обмеження й заборони для вантажних — окремі застереження, не мовчання', async () => {
  const { describe, number } = await load();
  for (const raw of ["12'6\"", 'default', 'none', '3500 lbs', '']) assert.equal(number(raw), null, raw);
  for (const [raw, v] of [['30', 30], ['4,2 м', 4.2], ['12.5 t', 12.5], [' 7 т ', 7]]) assert.equal(number(raw), v, raw);
  const odd = describe({ maxheight: "12'6\"" });
  assert.deepEqual(odd.rows, []);
  assert.equal(odd.warnings[0].key, 'unparsed');
  assert.match(odd.warnings[0].text, /висота.*12'6"/);
  assert.deepEqual(describe({ hgv: 'no' }).warnings.map(w => w.key), ['over']);
  assert.deepEqual(describe({ hgv: 'destination' }).warnings.map(w => w.key), ['local']);
  for (const open of ['yes', 'designated', 'permissive']) assert.deepEqual(describe({ hgv: open }).warnings, [], open);
  for (const closed of ['private', 'agricultural', 'forestry', 'permit', 'unknown_value']) {      // рецензія PR 140: не мовчати
    const [w] = describe({ hgv: closed }).warnings;
    assert.equal(w.key, 'local', closed); assert.match(w.text, new RegExp(`hgv=${closed}`));
  }
});

test('без запису покриття в OSM панель каже це прямо, а категорію рушія називає оцінкою, не фактом', async () => {
  const { describe } = await load();
  const guess = { surface: 'тверде, рівне', structure: 'міст' };
  assert.deepEqual(describe(null, {}, guess), { rows: [['Покриття', 'в OSM не записано; оцінка рушія: тверде, рівне'], ['Споруди', 'міст']], warnings: [] });
  assert.deepEqual(describe({ lanes: '2' }, {}, guess).rows, [['Покриття', 'в OSM не записано; оцінка рушія: тверде, рівне'], ['Смуг', '2'], ['Споруди', 'міст']]);
  assert.deepEqual(describe({ maxheight: 'default', hgv: 'yes' }, {}, { surface: 'тверде' }).rows, [['Покриття', 'в OSM не записано; оцінка рушія: тверде']]);
  assert.deepEqual(describe(undefined, {}, {}).rows, [['Покриття', 'в OSM не записано']]);        // рушій теж мовчить — не вигадуємо
  // запис OSM завжди важливіший за оцінку: ні другого рядка покриття, ні другої споруди
  assert.deepEqual(describe({ surface: 'asphalt', tunnel: 'yes' }, {}, guess).rows, [['Покриття (OSM)', 'асфальт'], ['Споруди', 'тунель']]);
  assert.deepEqual(describe({ tracktype: 'grade4' }, {}, { surface: 'тверде, рівне' }).rows, [['Тип ґрунтівки', 'переважно ґрунт']]);
  assert.deepEqual(describe(null), { rows: [], warnings: [] });                                   // без категорій рушія — як і було
});

test('число на знаку поза межами здорового глузду або з чужою одиницею — нерозібране застереження, а не «проходить»', async () => {
  const { describe, number, SANE } = await load();
  assert.ok(SANE, 'SANE відсутній');
  const one = osm => { const d = describe(osm); return [d.rows.length, d.warnings.map(w => w.key).join()]; };
  assert.deepEqual(one({ maxweight: '3500' }), [0, 'unparsed']);                // кілограми, записані як тонни: до 12.12 — «3500 т», і 40 т «проходило»
  assert.deepEqual(one({ maxheight: '420' }), [0, 'unparsed']);                 // сантиметри
  assert.deepEqual(one({ maxheight: '4.2 t' }), [0, 'unparsed']);               // тонни у висоті
  assert.deepEqual(one({ maxweight: '30 m' }), [0, 'unparsed']);                // метри в масі
  assert.match(describe({ maxweight: '3500' }).warnings[0].text, /маса.*«3500».*перевірте на місці/);
  for (const [key, [lo, hi]] of Object.entries(SANE)) {                         // межі включно; понад верхню — нерозібране
    for (const inside of [lo, hi]) assert.equal(describe({ [key]: String(inside) }).rows.length, 1, `${key}=${inside}`);
    assert.deepEqual(one({ [key]: (hi + 0.1).toFixed(1) }), [0, 'unparsed'], `${key} понад ${hi}`);
  }
  // рецензія PR 151: дивно мале — все одно обмеження; «не проходить» не зникає, а значення позначено як підозріле
  for (const [osm, want] of [[{ maxheight: '1.4' }, 'over,unparsed'], [{ maxweight: '0.5' }, 'over,unparsed'], [{ maxwidth: '1.2' }, 'over,unparsed'],
    [{ maxlength: '2.5' }, 'over,unparsed'], [{ maxaxleload: '0.8' }, 'axle,unparsed']]) {
    const d = describe(osm);
    assert.equal(d.rows.length, 1, JSON.stringify(osm));
    assert.equal(d.warnings.map(w => w.key).sort().join(), want, JSON.stringify(osm));
  }
  assert.match(describe({ maxheight: '1.4' }).warnings.find(w => w.key === 'over').text, /висота 4 м понад 1,4 м/);
  assert.equal(number('4.2 t', 'м'), null); assert.equal(number('4,2 м', 'м'), 4.2); assert.equal(number('30 T', 'т'), 30); assert.equal(number('30', 'т'), 30);
  assert.deepEqual(describe({ width: '7 t' }).rows, [['Ширина проїзної частини', '7 t']]);       // чужа одиниця — дослівно, без «м»
  // ті самі межі, що в шарі знаків на карті: два розбирачі не можуть відповідати по-різному на одне значення
  const py = fs.readFileSync(path.join(__dirname, '..', 'ops', 'geo', 'overlays.py'), 'utf8');
  const limits = /^LIMITS = \{(.+?)\}/m.exec(py);
  assert.ok(limits, 'LIMITS в ops/geo/overlays.py');
  const layer = Object.fromEntries([...limits[1].matchAll(/'(\w)': \(([\d.]+), ([\d.]+)\)/g)].map(m => [m[1], [Number(m[2]), Number(m[3])]]));
  assert.deepEqual(layer, { h: [...SANE.maxheight], w: [...SANE.maxwidth], l: [...SANE.maxlength], t: [...SANE.maxweight], a: [...SANE.maxaxleload] });
});

test('прапорець зі значенням «no» — відсутність ознаки: ні моста, ні платної дороги', async () => {
  const { describe } = await load();
  assert.deepEqual(describe({ surface: 'asphalt', bridge: 'no', tunnel: 'no', ford: 'no', toll: 'no' }).rows, [['Покриття (OSM)', 'асфальт']]);
  assert.deepEqual(describe({ bridge: 'viaduct', toll: 'no' }).rows, [['Споруди', 'міст']]);
});

test('hgv=delivery — лише завантаження чи розвантаження; hgv=destination — під’їзд до місця призначення', async () => {
  const { describe } = await load();
  const text = v => describe({ hgv: v }).warnings.map(w => `${w.key}: ${w.text}`).join();
  assert.equal(text('delivery'), 'local: Вантажним — лише для завантаження чи розвантаження на цій дорозі.');
  assert.equal(text('destination'), 'local: Вантажним — лише під’їзд до місця призначення.');
});
