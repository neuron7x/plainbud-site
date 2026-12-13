'use strict';
/* Лист маршруту → зведення логіста (web/js/karta-sheet.mjs): тип дороги за номером, конфлікти з габаритами за кілометром,
   місцеві дороги для маси понад 24 т, частка без даних — числом. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const FILE = path.join(__dirname, '..', 'web', 'js', 'karta-sheet.mjs');
const load = () => { assert.ok(fs.existsSync(FILE), 'web/js/karta-sheet.mjs відсутній'); return import('../web/js/karta-sheet.mjs'); };

const SHEET = { km: 40.5, complete: true, runs: [
  { from_km: 0, km: 20, osm: { ref: 'М-03', surface: 'asphalt' } },
  { from_km: 20, km: 3.5, osm: { ref: 'Н-31', bridge: 'yes', maxweight: '30' } },
  { from_km: 23.5, km: 7, osm: { ref: 'О-171604', maxheight: '3.8' } },
  { from_km: 30.5, km: 6, osm: null },
  { from_km: 36.5, km: 4, osm: { surface: 'unpaved' } },
] };

test('тип дороги — за номером: М, Н, Р, Т державні; О, С місцеві; кілька номерів — за першим; без номера — невідомо', async () => {
  const { roadKind } = await load();
  for (const ref of ['М-03', 'Н-31', 'Р-17', 'Т-1716', 'М-03;Е-40']) assert.equal(roadKind(ref), 'state', ref);
  for (const ref of ['О-171604', 'С-170101', 'О-171604;С-170101']) assert.equal(roadKind(ref), 'local', ref);
  for (const ref of [undefined, '', 'E-40', 'M-03', '17']) assert.equal(roadKind(ref), 'unknown', String(ref));   // латинська M — не наш номер
});

test('зведення: км за типом доріг, без даних — числом, конфлікти з кілометром від старту', async () => {
  const { summarize } = await load();
  const s = summarize(SHEET, {});
  assert.deepEqual(s.kinds, { state: 23.5, local: 7, unknown: 10 });
  assert.equal(s.noData, 6);
  assert.equal(s.km, 40.5);
  assert.equal(s.complete, true);
  const at = s.issues.map(i => `${i.at}:${i.key}`);
  assert.deepEqual(at, ['0:over', '0:local', '20:over', '23.5:over']);  // 40 т місцевими; 10 км без номера; міст 30 т; висота 3,8 м під 4 м
  assert.match(s.issues[0].text, /^7 км місцевими дорогами: там межа 24 т, а маса 40 т/);
  assert.equal(summarize(SHEET, { t: 24, h: 3.5 }).issues.length, 0);  // 24 т і 3,5 м — проходить скрізь
  assert.equal(summarize(null, {}), null);
  assert.equal(summarize({ km: 1, runs: [] }, {}).complete, true);
  assert.equal(summarize({ km: 1, runs: [], complete: false }, {}).complete, false);
});

test('аудит 13.12: маса понад 24 т і дороги без номера — застереження, бо там може бути межа місцевих 24 т', async () => {
  const { summarize } = await load();
  const sheet = { km: 2.4, runs: [{ from_km: 0, km: 2.4, osm: { highway: 'unclassified' } }] };
  const s = summarize(sheet, { t: 60 });
  assert.equal(s.kinds.unknown, 2.4);
  assert.deepEqual(s.issues.map(i => i.key), ['local']);
  assert.match(s.issues[0].text, /^2,4 км доріг без номера в OSM: тип невідомий, а на місцевих межа 24 т при масі 60 т/);
  assert.equal(summarize(sheet, { t: 24 }).issues.length, 0);                 // 24 т — межа місцевих не перевищена
  assert.deepEqual(summarize({ km: 1, runs: [{ from_km: 0, km: 1, osm: { ref: 'O-170101' } }] }, { t: 40 }).issues.map(i => i.key), ['local']);   // латинська O — тип невідомий
});
