#!/usr/bin/env python3
"""Проба Overture Maps для України: скільки даних, з яких джерел, під якими ліцензіями — до рішення PI про потяг.

Лише читання публічного S3 Overture (анонімно) у GitHub Actions; на хості не запускати. Кожен запит — окремо:
помилка запиту (зміна схеми) записується в звіт як error, а не ховається; зелений крок означає «виміряно або
чесно не виміряно», рішення — за PI.

  python3 ops/geo/overture_probe.py --release 2026-11-18.0 --out overture-probe.json

Обмеження: bbox України (22,08–40,23 E, 44,38–52,38 N) захоплює смуги сусідніх країн — числа будівель завищені
[оцінка]; місця й адреси фільтруються за кодом країни там, де поле є.
"""
import argparse
import json
import re
import sys
import time

import duckdb

BBOX = (22.08, 44.38, 40.23, 52.38)
RELEASE = re.compile(r'\d{4}-\d{2}-\d{2}\.\d{1,3}')
BUILD_SRC = """SELECT sources[1].dataset AS src, count(*) AS n FROM read_parquet(?, hive_partitioning=1)
  WHERE bbox.xmin < ? AND bbox.xmax > ? AND bbox.ymin < ? AND bbox.ymax > ? GROUP BY 1 ORDER BY 2 DESC"""
BUILD_H = """SELECT count(*) FILTER (WHERE height IS NOT NULL) AS with_height, count(*) AS total
  FROM read_parquet(?, hive_partitioning=1) WHERE bbox.xmin < ? AND bbox.xmax > ? AND bbox.ymin < ? AND bbox.ymax > ?"""
PLACES_SRC = """SELECT sources[1].dataset AS src, count(*) AS n, round(avg(confidence), 3) AS mean_conf,
  count(*) FILTER (WHERE confidence >= 0.7) AS n_conf_07 FROM read_parquet(?, hive_partitioning=1)
  WHERE bbox.xmin < ? AND bbox.xmax > ? AND bbox.ymin < ? AND bbox.ymax > ? AND addresses[1].country = 'UA' GROUP BY 1 ORDER BY 2 DESC"""
PLACES_COLS = "SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=1))"
PLACES_CAT = """SELECT basic_category AS cat, count(*) AS n FROM read_parquet(?, hive_partitioning=1)
  WHERE bbox.xmin < ? AND bbox.xmax > ? AND bbox.ymin < ? AND bbox.ymax > ? AND addresses[1].country = 'UA' AND confidence >= 0.7 GROUP BY 1 ORDER BY 2 DESC LIMIT 60"""
ADDR = "SELECT count(*) AS n FROM read_parquet(?, hive_partitioning=1) WHERE country = 'UA'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    con = duckdb.connect()
    for sql in ("INSTALL httpfs", "LOAD httpfs", "SET s3_region='us-west-2'", "SET s3_url_style='path'"):
        con.execute(sql)
    if not RELEASE.fullmatch(a.release):
        ap.error('release: формат YYYY-MM-DD.N (docs.overturemaps.org/release-calendar)')
    src = {t: f's3://overturemaps-us-west-2/release/{a.release}/theme={t}/type={t[:-1]}/*' for t in ('buildings', 'places')}
    src['addresses'] = f's3://overturemaps-us-west-2/release/{a.release}/theme=addresses/type=address/*'
    box = [BBOX[2], BBOX[0], BBOX[3], BBOX[1]]                     # xmin < x1, xmax > x0, ymin < y1, ymax > y0
    q = {   # SQL — сталі рядки з параметрами (шлях і bbox), жодної підстановки тексту в запит
        'buildings_by_first_source': (BUILD_SRC, [src['buildings'], *box]),
        'buildings_with_height': (BUILD_H, [src['buildings'], *box]),
        'places_ua_by_source': (PLACES_SRC, [src['places'], *box]),
        'places_columns': (PLACES_COLS, [src['places']]),                 # схема v2 змінила категорії — фіксуємо фактичну
        'places_ua_top_categories': (PLACES_CAT, [src['places'], *box]),
        'addresses_ua': (ADDR, [src['addresses']]),
    }
    report = {'schema': 'pbt-overture-probe-v1', 'release': a.release, 'bbox': BBOX, 'results': {}}
    for k, (sql, params) in q.items():
        t = time.monotonic()
        try:
            cur = con.execute(sql, params)
            cols = [d[0] for d in cur.description]
            report['results'][k] = {'rows': [dict(zip(cols, r)) for r in cur.fetchall()], 'seconds': round(time.monotonic() - t, 1)}
        except Exception as e:                                     # зміна схеми — дані для рішення, не тихий нуль
            report['results'][k] = {'error': f'{type(e).__name__}: {e}'[:600], 'seconds': round(time.monotonic() - t, 1)}
        print(k, json.dumps(report['results'][k], ensure_ascii=False, default=str)[:600], flush=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1, default=str)
    return 0 if any('rows' in v for v in report['results'].values()) else 1


if __name__ == '__main__':
    sys.exit(main())
