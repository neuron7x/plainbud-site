#!/usr/bin/env python3
"""Власні шари поверх тайлів — того, чого немає в схемі OpenMapTiles (docs/geo/SPEC.md): geojsonseq (osmium export) → JSON.

    … | overlays.py restrictions --out restrictions.json [--min N]
    … | overlays.py admin --out admin.json [--min-oblast N --min-hromada N]

restrictions — знаки обмежень з OSM: рядок [вид, значення, широта, довгота]; вид: h висота м, w ширина м, l довжина м,
  t маса т, a вісь т, x — вантажним заборонено (hgv=no; значення 0). Значення без одиниць — метри/тонни (вікі OSM);
  нерозібране (default, none, футы) не вгадується, а рахується у звіті.
barriers — фізичні перешкоди з OSM: рядок [вид, жорстка, широта, довгота]; вид: block (масивний блок/плита, OSM
  barrier=block), jersey (бетонний блок-роздільник, jersey_barrier), debris (завал). «жорстка» = 1, коли access=no/
  private (непроїзно), інакше 0. Воєнні бетонні плити мапляться саме цими тегами. Дані крауд-джерельні (OSM) — шар
  каже «звірте на місці»: відсутність перешкоди тут не доводить, що дорога вільна (fail-closed, docs/geo/OBSTACLES.md).
admin — області (admin_level 4), райони (6), громади (7) як спрощені багатокутники з назвою й КАТОТТГ (тег katotth)
  для визначення «точка → громада, район, область». Спрощення Дугласа–Пекера, допуск ≈ 25 м: біля самої межі
  відповідь може бути сусідньою одиницею — це межа точності, не дефект."""
import argparse
import json
import math
import re
import sys

NUM = re.compile(r'\s*(\d+(?:[.,]\d+)?)\s*(m|м|t|т)?\s*', re.I)
TAGS = (('maxheight', 'h'), ('maxwidth', 'w'), ('maxlength', 'l'), ('maxweight', 't'), ('maxaxleload', 'a'))
LIMITS = {'h': (1.5, 8), 'w': (1.5, 8), 'l': (3, 40), 't': (1, 200), 'a': (1, 30)}     # поза цим — помилка введення в OSM
TOL = 0.00025                                                                          # ≈ 25 м


def features(lines):
    for line in lines:
        line = line.strip().lstrip('\x1e')
        if line:
            yield json.loads(line)


def number(text):
    m = NUM.fullmatch(str(text))
    return float(m.group(1).replace(',', '.')) if m else None


def restrictions(lines):
    rows, skipped = set(), 0
    for f in features(lines):
        p, g = f.get('properties') or {}, f.get('geometry') or {}
        if g.get('type') == 'Point':
            lon, lat = g['coordinates'][:2]
        elif g.get('type') == 'LineString' and g['coordinates']:
            lon, lat = g['coordinates'][len(g['coordinates']) // 2][:2]
        else:
            continue
        for tag, kind in TAGS:
            if tag in p:
                v = number(p[tag])
                if v is None or not LIMITS[kind][0] <= v <= LIMITS[kind][1]:
                    skipped += 1
                    continue
                rows.add((kind, round(v, 2), round(lat, 5), round(lon, 5)))
        if p.get('hgv') == 'no' and p.get('highway'):
            rows.add(('x', 0, round(lat, 5), round(lon, 5)))
    return sorted(rows), skipped


BARRIER = {'block': 'block', 'jersey_barrier': 'jersey', 'debris': 'debris'}
HARD_ACCESS = {'no', 'private'}


def _point(g):
    """Репрезентативна точка: вузол → сам, лінія → середина; інакше None."""
    t, c = g.get('type'), g.get('coordinates') or []
    if t == 'Point' and c:
        return c[0], c[1]
    if t == 'LineString' and c:
        return c[len(c) // 2][0], c[len(c) // 2][1]
    return None


def barriers(lines):
    """Перешкоди barrier=block/jersey_barrier/debris → рядки [вид, жорстка, lat, lon]. Крауд-джерело: не доказ вільності."""
    rows = set()
    for f in features(lines):
        p, g = f.get('properties') or {}, f.get('geometry') or {}
        kind = BARRIER.get(p.get('barrier'))
        pt = _point(g)
        if kind and pt:
            hard = 1 if p.get('access') in HARD_ACCESS else 0
            rows.add((kind, hard, round(pt[1], 5), round(pt[0], 5)))
    return sorted(rows)


def simplify(ring, tol=TOL):
    """Дуглас–Пекер без рекурсії; кільце лишається замкненим і має ≥ 4 точки."""
    if len(ring) <= 5:
        return ring
    keep, stack = {0, len(ring) - 1}, [(0, len(ring) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = ring[a], ring[b]
        dx, dy, far, idx = x2 - x1, y2 - y1, 0.0, -1
        norm = math.hypot(dx, dy)
        for i in range(a + 1, b):
            x, y = ring[i]
            d = abs(dy * (x - x1) - dx * (y - y1)) / norm if norm else math.hypot(x - x1, y - y1)
            if d > far:
                far, idx = d, i
        if far > tol:
            keep.add(idx); stack += [(a, idx), (idx, b)]
    out = [ring[i] for i in sorted(keep)]
    return out if len(out) >= 4 else ring


def admin(lines):
    levels = {'4': [], '6': [], '7': []}
    for f in features(lines):
        p, g = f.get('properties') or {}, f.get('geometry') or {}
        level, name = str(p.get('admin_level', '')), (p.get('name:uk') or p.get('name') or '').strip()
        if p.get('boundary') != 'administrative' or level not in levels or not name or g.get('type') not in ('Polygon', 'MultiPolygon'):
            continue
        polys = [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates']
        rings = [[[[round(x, 5), round(y, 5)] for x, y in simplify([c[:2] for c in ring])] for ring in poly] for poly in polys]
        xs = [x for poly in rings for x, _ in poly[0]]
        ys = [y for poly in rings for _, y in poly[0]]
        levels[level].append({'name': name, 'katottg': (p.get('katotth') or '').strip(), 'bbox': [min(xs), min(ys), max(xs), max(ys)], 'polygons': rings})
    for rows in levels.values():
        rows.sort(key=lambda r: (r['name'], r['katottg'], r['bbox']))
    return levels


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('kind', choices=['restrictions', 'admin', 'barriers'])
    ap.add_argument('--out', required=True)
    ap.add_argument('--min', type=int, default=3000)                 # Україна на 10.12.2026: ≈ 9 тис. тегів обмежень (taginfo)
    ap.add_argument('--min-barriers', type=int, default=200)         # block+jersey_barrier у UA — тисячі (taginfo)
    ap.add_argument('--min-oblast', type=int, default=24)
    ap.add_argument('--min-hromada', type=int, default=1300)         # 1469 громад із межами в OSM
    a = ap.parse_args(argv)
    if a.kind == 'restrictions':
        rows, skipped = restrictions(sys.stdin)
        data, report = {'fields': ['kind', 'value', 'lat', 'lon'], 'rows': rows}, {'restrictions': len(rows), 'unparsed': skipped}
        ok = len(rows) >= a.min
    elif a.kind == 'barriers':
        rows = barriers(sys.stdin)
        data, report = {'fields': ['kind', 'hard', 'lat', 'lon'], 'rows': rows, 'source': 'OSM (ODbL); крауд — звірте на місці'}, {'barriers': len(rows)}
        ok = len(rows) >= a.min_barriers
    else:
        levels = admin(sys.stdin)
        data, report = {'levels': levels}, {f'level_{k}': len(v) for k, v in levels.items()}
        ok = len(levels['4']) >= a.min_oblast and len(levels['7']) >= a.min_hromada
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    print(json.dumps(report, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
