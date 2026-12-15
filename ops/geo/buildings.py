#!/usr/bin/env python3
"""Контури будівель Overture Maps (ODbL: OSM + Microsoft ML + Esri) для шару карти — лише дозволені області.

Лише хмара (overture-buildings.yml); на хості не запускається. Політика — ops/geo/buildings_policy.json:
пропускаються тільки будівлі, чий центроїд лежить у явно дозволеній області України (білий список = усі 27 кодів
ISO 3166-2 мінус виключені), тож сусідні країни в bbox і прифронтові області відсікаються однаково (fail-closed).
Межі областей — Overture divisions (ODbL), той самий реліз. Після вибірки — незалежна перевірка: 0 центроїдів
у виключених областях, інакше вихід 1 і файла немає.

  python3 ops/geo/buildings.py --release 2026-11-18.0 --out work/buildings.fgb --report out/buildings-report.json
"""
import argparse
import json
from pathlib import Path
import re
import sys
import time

import duckdb

ROOT = Path(__file__).resolve().parent
BBOX = (22.08, 44.38, 40.23, 52.38)
RELEASE = re.compile(r'\d{4}-\d{2}-\d{2}\.\d{1,3}')
OUT = re.compile(r'[A-Za-z0-9_./-]+\.fgb')
REGIONS_SQL = """SELECT region, ST_MakeValid(geometry) AS g FROM read_parquet(?, hive_partitioning=1)
  WHERE country = 'UA' AND subtype = 'region' AND class = 'land' AND region IS NOT NULL"""
SELECT_SQL = """SELECT b.id, b.height, b.num_floors, b.sources[1].dataset AS src, a.region, b.geometry
  FROM read_parquet(?, hive_partitioning=1) b JOIN allowed a ON ST_Intersects(a.g, ST_Centroid(b.geometry))
  WHERE b.bbox.xmin < ? AND b.bbox.xmax > ? AND b.bbox.ymin < ? AND b.bbox.ymax > ?"""
LEAK_SQL = """SELECT count(*) FROM picked p JOIN excluded e ON ST_Intersects(e.g, ST_Centroid(p.geometry))"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--report', required=True)
    ap.add_argument('--root', help='тека з тими самими розділами theme=… (самоперевірка на фікстурі)')
    a = ap.parse_args()
    if not a.root and not RELEASE.fullmatch(a.release):
        ap.error('release: формат YYYY-MM-DD.N')
    policy = json.loads((ROOT / 'buildings_policy.json').read_text(encoding='utf-8'))
    regions, exclude = set(policy['regions_iso_3166_2']), set(policy['exclude'])
    if len(regions) != 27 or not exclude <= regions:
        sys.exit('buildings_policy.json: очікується 27 кодів областей і виключення з їх числа')
    allowed = sorted(regions - exclude)
    root = a.root or f's3://overturemaps-us-west-2/release/{a.release}'
    con = duckdb.connect()
    for sql in ('INSTALL spatial', 'LOAD spatial', 'SET geometry_always_xy = true') + (() if a.root else ('INSTALL httpfs', 'LOAD httpfs', "SET s3_region='us-west-2'")):
        con.execute(sql)
    t0 = time.monotonic()
    con.execute('CREATE TABLE regions AS ' + REGIONS_SQL, [f'{root}/theme=divisions/type=division_area/*'])
    found = {r for (r,) in con.execute('SELECT DISTINCT region FROM regions').fetchall()}
    if not regions <= found:                                               # межа не знайдена — нічого не публікуємо
        sys.exit(f'divisions: бракує областей {sorted(regions - found)} (знайдено {sorted(found)})')
    con.execute('CREATE TABLE allowed AS SELECT region, g FROM regions WHERE list_contains(?, region)', [allowed])
    con.execute('CREATE TABLE excluded AS SELECT region, g FROM regions WHERE list_contains(?, region)', [sorted(exclude)])
    x0, y0, x1, y1 = BBOX
    con.execute('CREATE TABLE picked AS ' + SELECT_SQL, [f'{root}/theme=buildings/type=building/*', x1, x0, y1, y0])
    leak = con.execute(LEAK_SQL).fetchone()[0]
    by_region = dict(con.execute('SELECT region, count(*) FROM picked GROUP BY 1 ORDER BY 1').fetchall())
    by_src = dict(con.execute('SELECT src, count(*) FROM picked GROUP BY 1 ORDER BY 2 DESC').fetchall())
    report = {'schema': 'pbt-buildings-report-v1', 'release': a.release, 'policy': policy['decision'],
              'allowed': allowed, 'excluded': sorted(exclude), 'leak_into_excluded': leak,
              'features': sum(by_region.values()), 'by_region': by_region, 'by_source': by_src,
              'license': 'ODbL 1.0 — © учасники OpenStreetMap, Overture Maps Foundation; Microsoft (ODbL); Esri Community Maps (CC BY 4.0)',
              'seconds_select': round(time.monotonic() - t0, 1)}
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'by_region'}, ensure_ascii=False))
    if leak or set(by_region) - set(allowed) or not by_region:
        sys.exit(f'перевірка політики: {leak} центроїдів у виключених областях; регіони поза дозволом: {sorted(set(by_region) - set(allowed))}')
    if not OUT.fullmatch(a.out):
        sys.exit('--out: шлях [A-Za-z0-9_./-]+.fgb')
    con.execute('CREATE VIEW outv AS SELECT id, height, num_floors, src, geometry FROM picked')
    con.execute("COPY outv TO '" + a.out + "' (FORMAT GDAL, DRIVER 'FlatGeobuf')")
    print(f'{report["features"]} будівель → {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
