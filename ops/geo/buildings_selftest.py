#!/usr/bin/env python3
"""Самоперевірка ops/geo/buildings.py на фікстурі до важкого кроку (fail-closed): 27 квадратних «областей»,
будівлі в дозволеній, у виключеній і поза Україною. Очікування: лише дозволені потрапляють у вихід; зламана
політика (виключення ігнорується) мусить дати вихід ≠ 0 — це перевіряється мутацією копії політики."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import duckdb

HERE = Path(__file__).resolve().parent


def fixture(root):
    pol = json.loads((HERE / 'buildings_policy.json').read_text(encoding='utf-8'))
    con = duckdb.connect()
    con.execute('INSTALL spatial')
    con.execute('LOAD spatial')
    (root / 'theme=divisions' / 'type=division_area').mkdir(parents=True)
    (root / 'theme=buildings' / 'type=building').mkdir(parents=True)
    rows = []
    for i, code in enumerate(pol['regions_iso_3166_2']):
        x = 23.0 + (i % 9) * 1.5
        y = 45.0 + (i // 9) * 1.5
        rows.append(f"('{code}', ST_MakeEnvelope({x}, {y}, {x + 1}, {y + 1}))")
    con.execute('CREATE TABLE d(region VARCHAR, geometry GEOMETRY)')
    con.execute('INSERT INTO d VALUES ' + ', '.join(rows))
    con.execute("COPY (SELECT 'UA' AS country, 'region' AS subtype, 'land' AS class, region, geometry FROM d) TO '"
                + str(root / 'theme=divisions/type=division_area/d.parquet') + "' (FORMAT PARQUET)")
    allowed = sorted(set(pol['regions_iso_3166_2']) - set(pol['exclude']))
    a_code, x_code = allowed[0], sorted(pol['exclude'])[0]
    idx = {c: i for i, c in enumerate(pol['regions_iso_3166_2'])}
    def centre(code):
        i = idx[code]
        return 23.0 + (i % 9) * 1.5 + .5, 45.0 + (i // 9) * 1.5 + .5
    pts = [('a1', *centre(a_code)), ('a2', centre(a_code)[0] + .1, centre(a_code)[1]), ('x1', *centre(x_code)), ('out', 22.5, 44.6)]
    vals = ', '.join(f"('{n}', ST_Buffer(ST_Point({x}, {y}), 0.001))" for n, x, y in pts)
    con.execute('CREATE TABLE b(id VARCHAR, geometry GEOMETRY)')
    con.execute('INSERT INTO b VALUES ' + vals)
    con.execute("COPY (SELECT id, NULL::DOUBLE AS height, NULL::INTEGER AS num_floors, [{'dataset': 'fixture'}] AS sources, "
                "{'xmin': ST_XMin(geometry), 'xmax': ST_XMax(geometry), 'ymin': ST_YMin(geometry), 'ymax': ST_YMax(geometry)} AS bbox, "
                "geometry FROM b) TO '" + str(root / 'theme=buildings/type=building/b.parquet') + "' (FORMAT PARQUET)")


def run(root, out, rep, script):
    return subprocess.run([sys.executable, str(script), '--release', 'fixture', '--root', str(root), '--out', str(out),
                           '--report', str(rep)], capture_output=True, text=True)


def main():
    tmp = Path(tempfile.mkdtemp(prefix='bld-selftest-'))
    try:
        fixture(tmp / 'src')
        r = run(tmp / 'src', tmp / 'o.fgb', tmp / 'r.json', HERE / 'buildings.py')
        rep = json.loads((tmp / 'r.json').read_text(encoding='utf-8')) if (tmp / 'r.json').is_file() else {}
        ok = r.returncode == 0 and rep.get('features') == 2 and rep.get('leak_into_excluded') == 0 and (tmp / 'o.fgb').is_file()
        print('чиста політика:', 'OK' if ok else 'FAIL', rep.get('features'), r.stderr[-400:])
        # мутація: копія скрипта з порожнім списком виключень — мусить провалитись або дати будівлю з виключеної області
        m = tmp / 'm'
        m.mkdir()
        shutil.copy(HERE / 'buildings.py', m / 'buildings.py')
        pol = json.loads((HERE / 'buildings_policy.json').read_text(encoding='utf-8'))
        pol['exclude'] = {}
        (m / 'buildings_policy.json').write_text(json.dumps(pol, ensure_ascii=False), encoding='utf-8')
        r2 = run(tmp / 'src', tmp / 'm.fgb', tmp / 'm.json', m / 'buildings.py')
        rep2 = json.loads((tmp / 'm.json').read_text(encoding='utf-8')) if (tmp / 'm.json').is_file() else {}
        sensitive = rep2.get('features') == 3                                 # без політики прифронтова будівля проходить
        print('мутація «виключень немає» помітна:', 'OK' if sensitive else 'FAIL', rep2.get('features'))
        return 0 if ok and sensitive else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
