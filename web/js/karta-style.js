/* Стиль карти /karta/ — власний, у палітрі сайту; схема тайлів OpenMapTiles (атрибути звірено на зібраних тайлах 11.12.2026).
   Картографічна генералізація: що дрібніший масштаб, то менше класів; клас дороги читається шириною й яскравістю,
   стан — малюнком лінії: суцільна — тверде покриття, штрих — без твердого покриття, рідкий пунктир — будується,
   бліда — проїзд закрито (access=no), світлий кант — міст, приглушена — тунель. Золото — лише наші об'єкти й маршрут тралу. */
const INK = '#04122A', UK = ['coalesce', ['get', 'name:uk'], ['get', 'name']];
/* Палітра «Денна сталь» (15.12.2026): світла азур-сталева основа, приглушений ландшафт, дороги світлішають за класом
   до білого, маршрут тралу — золото. Низька насиченість ландшафту навмисна: головні — дороги й маршрут. */
const C = {
  land: '#1B3A57', built: '#233E5B', industrial: '#263A52', quarry: '#4E4126',
  farmland: '#213F56', grass: '#244B3D', park: '#1C5038', wood: '#164633', wetland: '#1E4F57',
  water: '#2C78B8', river: '#3C8BCB', waterEdge: '#8FCBF0', building: '#2A4E74', buildingLine: '#3A5E86',
  hromada: '#46617E', raion: '#5E7EA0', oblast: '#AEC9E6', border: '#F3F8FF', rail: '#9FB0C6',
  case: '#0A2135', service: '#6E8EAC', minor: '#8FB0CC', tertiary: '#B6D3EB', secondary: '#DBEDFA',
  primary: '#F1F9FF', trunk: '#FFFFFF', route: '#FDC501', routeGlow: '#FFD84A',
  label: '#FFFFFF', labelHalo: '#0A2135', village: '#DCEAF8', waterName: '#CFEBFF', roadName: '#EAF4FF',
  oblastName: '#9FC2E6', fuel: '#76CAFC', muted: '#9DB7D6',
};
const src = { source: 'ua' };
const w = (z0, w0, w1) => ['interpolate', ['exponential', 1.6], ['zoom'], z0, w0, 16, w1, 18, w1 * 2.2];
const cls = (...c) => ['match', ['get', 'class'], c, true, false];
const line = ['==', ['geometry-type'], 'LineString'];
const state = (extra = []) => ['all', line, ['!=', ['get', 'brunnel'], 'tunnel'], ...extra];

/* одна дорога = кант + заливка; окремо «без твердого покриття» (штрих) і тунель (приглушено) */
function road(id, classes, z0, color, w0, w1) {
  const base = { type: 'line', ...src, 'source-layer': 'transportation', minzoom: z0 };
  const round = { 'line-cap': 'round', 'line-join': 'round' };
  const open = ['case', ['==', ['get', 'access'], 'no'], .3, 1];
  return [
    { id: `${id}-case`, ...base, minzoom: Math.max(z0, 9), filter: state([cls(...classes), ['!=', ['get', 'surface'], 'unpaved']]), layout: round,
      paint: { 'line-color': ['case', ['==', ['get', 'brunnel'], 'bridge'], C.border, C.case], 'line-width': w(z0, w0 + 1.2, w1 + 3),
        'line-opacity': ['case', ['==', ['get', 'brunnel'], 'bridge'], .9, .55] } },
    { id, ...base, filter: state([cls(...classes), ['!=', ['get', 'surface'], 'unpaved']]), layout: round,
      paint: { 'line-color': color, 'line-width': w(z0, w0, w1), 'line-opacity': open } },
    { id: `${id}-unpaved`, ...base, filter: state([cls(...classes), ['==', ['get', 'surface'], 'unpaved']]),
      paint: { 'line-color': color, 'line-width': w(z0, w0 * .8, w1 * .7), 'line-dasharray': [2.2, 1.6], 'line-opacity': open } },
    { id: `${id}-tunnel`, ...base, minzoom: Math.max(z0, 11), filter: ['all', line, ['==', ['get', 'brunnel'], 'tunnel'], cls(...classes)],
      paint: { 'line-color': color, 'line-width': w(z0, w0, w1), 'line-opacity': .35 } },
    { id: `${id}-build`, ...base, filter: ['all', line, cls(...classes.map(c => `${c}_construction`))],
      paint: { 'line-color': '#9DB7D6', 'line-width': w(z0, w0 * .8, w1 * .6), 'line-dasharray': [.6, 2.4], 'line-opacity': .8 } },
  ];
}
const place = (id, classes, z0, z1, size, color, font = 'Noto Sans Regular', extra = {}) => ({ id, type: 'symbol', ...src, 'source-layer': 'place', minzoom: z0, maxzoom: z1,
  filter: cls(...classes),
  layout: { 'text-field': UK, 'text-font': [font], 'text-size': size, 'text-max-width': 8, 'symbol-sort-key': ['get', 'rank'], 'text-padding': 5, ...extra },
  paint: { 'text-color': color, 'text-halo-color': C.labelHalo, 'text-halo-width': 1.7 } });

export const style = origin => ({
  version: 8, glyphs: `${origin}/fonts/glyphs/{fontstack}/{range}.pbf`,
  sources: { ua: { type: 'vector', url: `pmtiles://${origin}/geo/ukraine.pmtiles` },
    route: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    iso: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    restr: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } } },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': C.land } },
    { id: 'built', type: 'fill', ...src, 'source-layer': 'landuse', filter: cls('residential', 'suburb', 'neighbourhood', 'quarter'), paint: { 'fill-color': C.built } },
    { id: 'lc-farmland', type: 'fill', ...src, 'source-layer': 'landcover', filter: cls('farmland'), paint: { 'fill-color': C.farmland } },
    { id: 'lc-grass', type: 'fill', ...src, 'source-layer': 'landcover', filter: cls('grass'), paint: { 'fill-color': C.grass, 'fill-opacity': .9 } },
    { id: 'lu-park', type: 'fill', ...src, 'source-layer': 'park', filter: ['has', 'class'], paint: { 'fill-color': C.park, 'fill-opacity': .55 } },
    { id: 'lu-quarry', type: 'fill', ...src, 'source-layer': 'landuse', minzoom: 10, filter: cls('quarry'), paint: { 'fill-color': C.quarry, 'fill-opacity': .7 } },
    { id: 'industrial', type: 'fill', ...src, 'source-layer': 'landuse', minzoom: 10, filter: cls('industrial', 'commercial', 'retail', 'garages', 'railway'), paint: { 'fill-color': C.industrial } },
    { id: 'wood', type: 'fill', ...src, 'source-layer': 'landcover', filter: cls('wood'), paint: { 'fill-color': C.wood, 'fill-opacity': .85 } },
    { id: 'wetland', type: 'fill', ...src, 'source-layer': 'landcover', minzoom: 9, filter: cls('wetland'), paint: { 'fill-color': C.wetland, 'fill-opacity': .6 } },
    { id: 'water', type: 'fill', ...src, 'source-layer': 'water', paint: { 'fill-color': C.water } },
    { id: 'water-edge', type: 'line', ...src, 'source-layer': 'water', minzoom: 7, paint: { 'line-color': C.waterEdge, 'line-width': 1.1, 'line-opacity': .5 } },
    { id: 'river', type: 'line', ...src, 'source-layer': 'waterway', minzoom: 8, filter: ['!=', ['get', 'brunnel'], 'tunnel'],
      paint: { 'line-color': C.river, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, ['match', ['get', 'class'], 'river', .8, .3], 14, ['match', ['get', 'class'], 'river', 2.6, 1]] } },
    { id: 'iso-fill', type: 'fill', source: 'iso', paint: { 'fill-color': '#76CAFC', 'fill-opacity': .13 } },
    { id: 'iso-line', type: 'line', source: 'iso', paint: { 'line-color': '#76CAFC', 'line-width': 1.6, 'line-dasharray': [3, 2] } },
    { id: 'building', type: 'fill', ...src, 'source-layer': 'building', minzoom: 13.5, paint: { 'fill-color': C.building, 'fill-outline-color': C.buildingLine, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.5, 1] } },
    { id: 'hromada', type: 'line', ...src, 'source-layer': 'boundary', minzoom: 10.5, filter: ['all', ['==', ['get', 'admin_level'], 7], ['!=', ['get', 'maritime'], 1]],
      paint: { 'line-color': C.hromada, 'line-width': .8, 'line-dasharray': [1, 3] } },
    { id: 'raion', type: 'line', ...src, 'source-layer': 'boundary', minzoom: 8.5, filter: ['all', ['==', ['get', 'admin_level'], 6], ['!=', ['get', 'maritime'], 1]],
      paint: { 'line-color': C.raion, 'line-width': 1, 'line-dasharray': [4, 2, 1, 2] } },
    { id: 'oblast', type: 'line', ...src, 'source-layer': 'boundary', filter: ['all', ['==', ['get', 'admin_level'], 4], ['!=', ['get', 'maritime'], 1]],
      paint: { 'line-color': C.oblast, 'line-width': ['interpolate', ['linear'], ['zoom'], 4, .7, 10, 1.6], 'line-dasharray': [5, 2] } },
    { id: 'border', type: 'line', ...src, 'source-layer': 'boundary', filter: ['all', ['==', ['get', 'admin_level'], 2], ['!=', ['get', 'maritime'], 1]],
      paint: { 'line-color': C.border, 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 1, 10, 2.2], 'line-opacity': .75 } },
    { id: 'rail', type: 'line', ...src, 'source-layer': 'transportation', minzoom: 8, filter: ['all', cls('rail'), ['!=', ['get', 'brunnel'], 'tunnel'], ['!', ['has', 'service']]],
      paint: { 'line-color': C.rail, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, .6, 15, 1.8], 'line-dasharray': [5, 3] } },
    { id: 'path', type: 'line', ...src, 'source-layer': 'transportation', minzoom: 15, filter: ['all', line, cls('path')], paint: { 'line-color': '#2C486A', 'line-width': 1, 'line-dasharray': [1, 1.5] } },
    { id: 'track', type: 'line', ...src, 'source-layer': 'transportation', minzoom: 12.5, filter: ['all', line, cls('track')], paint: { 'line-color': '#3F6088', 'line-width': w(12.5, .7, 2.6), 'line-dasharray': [2.2, 1.6] } },
    ...road('service', ['service'], 13.5, C.service, .6, 3.6),
    ...road('minor', ['minor'], 11.5, C.minor, .6, 6),
    ...road('tertiary', ['tertiary'], 9.5, C.tertiary, .7, 8),
    ...road('secondary', ['secondary'], 7.5, C.secondary, .8, 10),
    ...road('primary', ['primary'], 6, C.primary, 1, 13),
    ...road('trunk', ['trunk', 'motorway'], 4, C.trunk, 1.3, 16),
    { id: 'route-glow', type: 'line', source: 'route', filter: ['==', ['get', 'profile'], 'truck'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.routeGlow, 'line-width': 22, 'line-opacity': .2, 'line-blur': 9 } },
    { id: 'route-truck-case', type: 'line', source: 'route', filter: ['==', ['get', 'profile'], 'truck'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.trunk, 'line-width': 10 } },
    { id: 'route-truck', type: 'line', source: 'route', filter: ['==', ['get', 'profile'], 'truck'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.route, 'line-width': 5.5 } },
    { id: 'fuel', type: 'circle', ...src, 'source-layer': 'poi', minzoom: 12, filter: ['==', ['get', 'subclass'], 'fuel'],
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 2.2, 16, 5], 'circle-color': '#76CAFC', 'circle-stroke-color': INK, 'circle-stroke-width': 1.2 } },
    { id: 'fuel-name', type: 'symbol', ...src, 'source-layer': 'poi', minzoom: 14.5, filter: ['==', ['get', 'subclass'], 'fuel'],
      layout: { 'text-field': ['concat', 'АЗС ', UK], 'text-font': ['Noto Sans Regular'], 'text-size': 10.5, 'text-offset': [0, .9], 'text-anchor': 'top', 'text-optional': true },
      paint: { 'text-color': C.muted, 'text-halo-color': C.labelHalo, 'text-halo-width': 1.3 } },
    { id: 'house', type: 'symbol', ...src, 'source-layer': 'housenumber', minzoom: 16.5, layout: { 'text-field': ['get', 'housenumber'], 'text-font': ['Noto Sans Regular'], 'text-size': 10 },
      paint: { 'text-color': '#6F93BD', 'text-halo-color': INK, 'text-halo-width': 1 } },
    { id: 'water-name', type: 'symbol', ...src, 'source-layer': 'water_name', minzoom: 8, layout: { 'text-field': UK, 'text-font': ['Noto Sans Regular'], 'text-size': 11.5, 'text-letter-spacing': .08, 'text-max-width': 6 },
      paint: { 'text-color': C.waterName, 'text-halo-color': C.labelHalo, 'text-halo-width': 1.2 } },
    { id: 'river-name', type: 'symbol', ...src, 'source-layer': 'waterway', minzoom: 10, filter: cls('river'),
      layout: { 'symbol-placement': 'line', 'text-field': UK, 'text-font': ['Noto Sans Regular'], 'text-size': 11, 'text-letter-spacing': .12, 'symbol-spacing': 480 },
      paint: { 'text-color': C.waterName, 'text-halo-color': C.labelHalo, 'text-halo-width': 1.2 } },
    { id: 'road-name', type: 'symbol', ...src, 'source-layer': 'transportation_name', minzoom: 13, filter: ['!', cls('path', 'track')],
      layout: { 'symbol-placement': 'line', 'text-field': UK, 'text-font': ['Noto Sans Regular'], 'text-size': ['interpolate', ['linear'], ['zoom'], 13, 10.5, 17, 13], 'symbol-spacing': 340 },
      paint: { 'text-color': C.roadName, 'text-halo-color': C.labelHalo, 'text-halo-width': 1.4 } },
    { id: 'road-ref', type: 'symbol', ...src, 'source-layer': 'transportation_name', minzoom: 7, filter: ['all', ['has', 'ref'], ['<=', ['get', 'ref_length'], 6]],
      layout: { 'symbol-placement': 'line', 'text-field': ['get', 'ref'], 'text-font': ['Noto Sans Medium'], 'text-size': 10.5, 'text-letter-spacing': .04, 'text-rotation-alignment': 'viewport',
        'icon-image': 'shield', 'icon-text-fit': 'both', 'icon-text-fit-padding': [2, 5, 2, 5], 'icon-rotation-alignment': 'viewport',
        'symbol-spacing': ['interpolate', ['linear'], ['zoom'], 7, 220, 12, 420], 'text-padding': 12 },
      paint: { 'text-color': '#04122A' } },
    { id: 'restr', type: 'symbol', source: 'restr', minzoom: 9.5,
      layout: { 'icon-image': ['case', ['==', ['get', 'kind'], 'x'], 'sign-x', 'sign'], 'icon-size': ['interpolate', ['linear'], ['zoom'], 9.5, .7, 14, 1],
        'text-field': ['get', 'label'], 'text-font': ['Noto Sans Medium'], 'text-size': 10.5, 'text-offset': [0, 1.25], 'text-anchor': 'top', 'text-optional': true,
        'symbol-sort-key': ['get', 'value'], 'icon-padding': 3 },
      paint: { 'text-color': '#FFFFFF', 'text-halo-color': INK, 'text-halo-width': 1.5 } },
    place('hamlet', ['hamlet', 'isolated_dwelling'], 12.5, 24, 11, '#9DB7D6'),
    place('suburb', ['suburb', 'quarter', 'neighbourhood'], 11.5, 24, 11, '#8FA9C9', 'Noto Sans Regular', { 'text-transform': 'uppercase', 'text-letter-spacing': .1 }),
    place('village', ['village'], 9.5, 24, ['interpolate', ['linear'], ['zoom'], 9.5, 10.5, 14, 13.5], C.village),
    place('town', ['town'], 6.5, 24, ['interpolate', ['linear'], ['zoom'], 6.5, 11, 12, 15.5], C.label, 'Noto Sans Medium'),
    place('city', ['city'], 4, 24, ['interpolate', ['linear'], ['zoom'], 4, 11.5, 10, 19], C.label, 'Noto Sans Medium'),
    place('oblast-name', ['state'], 5.2, 8.5, 11, C.oblastName, 'Noto Sans Medium', { 'text-transform': 'uppercase', 'text-letter-spacing': .22, 'text-max-width': 6 }),
  ] });

/* знак обмеження: біле коло з червоним кантом (як заборонні знаки 3.15–3.19), намальоване тут; -x — з косою смугою (3.3) */
export function signs(map) {
  for (const bar of [false, true]) {
    const r = 2, s = 22 * r, c = document.createElement('canvas'); c.width = c.height = s;
    const g = c.getContext('2d'); g.beginPath(); g.arc(s / 2, s / 2, s / 2 - 2 * r, 0, 2 * Math.PI); g.fillStyle = '#FFFFFF'; g.fill();
    g.lineWidth = 3 * r; g.strokeStyle = '#D92B2B'; g.stroke();
    if (bar) { g.beginPath(); g.moveTo(s * .26, s * .26); g.lineTo(s * .74, s * .74); g.stroke(); }
    map.addImage(bar ? 'sign-x' : 'sign', { width: s, height: s, data: g.getImageData(0, 0, s, s).data }, { pixelRatio: r });
  }
}

/* щиток номера дороги: розтяжна плашка, намальована тут (без спрайтів і чужих піктограм) */
export function shield(map) {
  const r = 2, s = 20 * r, c = document.createElement('canvas'); c.width = c.height = s;
  const g = c.getContext('2d'); g.fillStyle = '#C3EBFF'; g.strokeStyle = '#04122A'; g.lineWidth = 1.5 * r;
  g.beginPath(); g.roundRect(r, r, s - 2 * r, s - 2 * r, 4 * r); g.fill(); g.stroke();
  const d = g.getImageData(0, 0, s, s);
  map.addImage('shield', { width: s, height: s, data: d.data }, { pixelRatio: r, stretchX: [[6 * r, 14 * r]], stretchY: [[6 * r, 14 * r]], content: [5 * r, 4 * r, 15 * r, 16 * r] });
}
