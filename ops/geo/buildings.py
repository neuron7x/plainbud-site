#!/usr/bin/env python3
"""Контури будівель Overture Maps (ODbL) для шару карти — ВИМКНЕНО за замовчуванням (fail-closed).

Лише хмара (overture-buildings.yml); на хості не запускається. Політика — ops/geo/buildings_policy.json:
  allow_regions  — явний білий список кодів ISO 3166-2; порожній ⇒ 0 будівель, S3 будівель не читається взагалі;
  allow_sources  — джерела контурів (типово лише OpenStreetMap — модеровані спільнотою); порожній ⇒ 0;
  never_regions  — коди, які не вмикаються навіть зі списку; невідомий код ⇒ виключено й записано у звіт.
Будівля проходить, лише якщо центроїд у дозволеній області і перше джерело дозволене. Незалежна перевірка після
вибірки: 0 центроїдів поза дозволеними областями, інакше файла немає (вихід 1).

  --measure  лише лічильники «область × джерело» для всіх 27 областей (без геометрії) — числа для рішення PI.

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
  WHERE b.bbox.xmin < ? AND b.bbox.xmax > ? AND b.bbox.ymin < ? AND b.bbox.ymax > ?
    AND list_contains(?, b.sources[1].dataset)"""
MEASURE_SQL = """SELECT a.region, b.sources[1].dataset AS src, count(*) AS n
  FROM read_parquet(?, hive_partitioning=1) b JOIN regions a ON ST_Intersects(a.g, ST_Centroid(b.geometry))
  WHERE b.bbox.xmin < ? AND b.bbox.xmax > ? AND b.bbox.ymin < ? AND b.bbox.ymax > ? GROUP BY 1, 2 ORDER BY 1, 3 DESC"""
LEAK_SQL = """SELECT count(*) FROM picked p JOIN regions r ON ST_Intersects(r.g, ST_Centroid(p.geometry))
  WHERE NOT list_contains(?, r.region)"""


def policy_sets(policy):
    regions = set(policy['regions_iso_3166_2'])
    if len(regions) != 27:
        sys.exit('buildings_policy.json: очікується 27 кодів областей')
    asked = list(policy.get('allow_regions') or [])
    never = set(policy.get('never_regions') or {})
    allowed = sorted(c for c in set(asked) if c in regions and c not in never)
    rejected = sorted(set(asked) - set(allowed))                            # невідомі й заборонені — виключено
    return regions, allowed, rejected, sorted(set(policy.get('allow_sources') or []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--report', required=True)
    ap.add_argument('--policy', default=str(ROOT / 'buildings_policy.json'))
    ap.add_argument('--measure', action='store_true')
    ap.add_argument('--root', help='тека з тими самими розділами theme=… (самоперевірка на фікстурі)')
    a = ap.parse_args()
    if not a.root and not RELEASE.fullmatch(a.release):
        ap.error('release: формат YYYY-MM-DD.N')
    if not OUT.fullmatch(a.out):
        ap.error('--out: шлях [A-Za-z0-9_./-]+.fgb')
    policy = json.loads(Path(a.policy).read_text(encoding='utf-8'))
    regions, allowed, rejected, sources = policy_sets(policy)
    report = {'schema': 'pbt-buildings-report-v2', 'release': a.release, 'policy': policy['decision'],
              'allowed': allowed, 'rejected_codes': rejected, 'allow_sources': sources, 'features': 0}
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)

    def write(rep):
        Path(a.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print(json.dumps({k: v for k, v in rep.items() if k not in ('by_region', 'measure')}, ensure_ascii=False))

    if not a.measure and (not allowed or not sources):                      # вимкнено: S3 будівель не читаємо
        report['enabled'] = False
        write(report)
        return 0
    root = a.root or f's3://overturemaps-us-west-2/release/{a.release}'
    con = duckdb.connect()
    for sql in ('INSTALL spatial', 'LOAD spatial', 'SET geometry_always_xy = true') + (
            () if a.root else ('INSTALL httpfs', 'LOAD httpfs', "SET s3_region='us-west-2'")):
        con.execute(sql)
    t0 = time.monotonic()
    con.execute('CREATE TABLE regions AS ' + REGIONS_SQL, [f'{root}/theme=divisions/type=division_area/*'])
    found = {r for (r,) in con.execute('SELECT DISTINCT region FROM regions').fetchall()}
    if not regions <= found:
        sys.exit(f'divisions: бракує областей {sorted(regions - found)}')
    x0, y0, x1, y1 = BBOX
    bld = f'{root}/theme=buildings/type=building/*'
    if a.measure:
        rows = con.execute(MEASURE_SQL, [bld, x1, x0, y1, y0]).fetchall()
        report.update(enabled=False, measure=[{'region': r, 'src': s, 'n': n} for r, s, n in rows],
                      seconds=round(time.monotonic() - t0, 1))
        write(report)
        return 0
    con.execute('CREATE TABLE allowed AS SELECT region, g FROM regions WHERE list_contains(?, region)', [allowed])
    con.execute('CREATE TABLE picked AS ' + SELECT_SQL, [bld, x1, x0, y1, y0, sources])
    leak = con.execute(LEAK_SQL, [allowed]).fetchone()[0]
    by_region = dict(con.execute('SELECT region, count(*) FROM picked GROUP BY 1 ORDER BY 1').fetchall())
    by_src = dict(con.execute('SELECT src, count(*) FROM picked GROUP BY 1 ORDER BY 2 DESC').fetchall())
    report.update(enabled=True, leak_outside_allowed=leak, features=sum(by_region.values()), by_region=by_region,
                  by_source=by_src, seconds=round(time.monotonic() - t0, 1),
                  license='ODbL 1.0 — © учасники OpenStreetMap, Overture Maps Foundation')
    write(report)
    if leak or set(by_region) - set(allowed) or set(by_src) - set(sources):
        sys.exit(f'перевірка політики: витік {leak}; області {sorted(set(by_region) - set(allowed))}; джерела {sorted(set(by_src) - set(sources))}')
    if report['features']:
        con.execute('CREATE VIEW outv AS SELECT id, height, num_floors, src, geometry FROM picked')
        con.execute("COPY outv TO '" + a.out + "' (FORMAT GDAL, DRIVER 'FlatGeobuf')")
    return 0


if __name__ == '__main__':
    sys.exit(main())
