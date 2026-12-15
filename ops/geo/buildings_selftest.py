#!/usr/bin/env python3
"""Самоперевірка ops/geo/buildings.py на фікстурі до важкого кроку (fail-closed). 27 квадратних «областей»;
у першій дозволеній області — 2 будівлі OSM і 1 Microsoft ML; у прифронтовій — 1 OSM; поза Україною — 1.
Кожен випадок — окрема політика; очікування записані поруч. Хоч один збіг не той — вихід 1."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import duckdb

HERE = Path(__file__).resolve().parent
POLICY = json.loads((HERE / 'buildings_policy.json').read_text(encoding='utf-8'))
CODES = POLICY['regions_iso_3166_2']
NEVER = sorted(POLICY['never_regions'])
OK_CODE = next(c for c in CODES if c not in NEVER)


def centre(code):
    i = CODES.index(code)
    return 23.0 + (i % 9) * 1.5 + .5, 45.0 + (i // 9) * 1.5 + .5


def fixture(root):
    con = duckdb.connect()
    con.execute('INSTALL spatial')
    con.execute('LOAD spatial')
    (root / 'theme=divisions' / 'type=division_area').mkdir(parents=True)
    (root / 'theme=buildings' / 'type=building').mkdir(parents=True)
    con.execute('CREATE TABLE d(region VARCHAR, geometry GEOMETRY)')
    for i, code in enumerate(CODES):
        x, y = 23.0 + (i % 9) * 1.5, 45.0 + (i // 9) * 1.5
        con.execute('INSERT INTO d VALUES (?, ST_MakeEnvelope(?, ?, ?, ?))', [code, x, y, x + 1, y + 1])
    con.execute("CREATE VIEW dv AS SELECT 'UA' AS country, 'region' AS subtype, 'land' AS class, region, geometry FROM d")
    con.execute("COPY dv TO '" + str(root / 'theme=divisions/type=division_area/d.parquet') + "' (FORMAT PARQUET)")
    (ax, ay), (nx, ny) = centre(OK_CODE), centre(NEVER[0])
    pts = [('a1', ax, ay, 'OpenStreetMap'), ('a2', ax + .1, ay, 'OpenStreetMap'), ('a3', ax - .1, ay, 'Microsoft ML Buildings'),
           ('x1', nx, ny, 'OpenStreetMap'), ('out', 22.5, 44.6, 'OpenStreetMap')]
    con.execute('CREATE TABLE b(id VARCHAR, src VARCHAR, geometry GEOMETRY)')
    for n, x, y, s in pts:
        con.execute('INSERT INTO b VALUES (?, ?, ST_Buffer(ST_Point(?, ?), 0.001))', [n, s, x, y])
    con.execute("CREATE VIEW bv AS SELECT id, NULL::DOUBLE AS height, NULL::INTEGER AS num_floors, [{'dataset': src}] AS sources, "
                "{'xmin': ST_XMin(geometry), 'xmax': ST_XMax(geometry), 'ymin': ST_YMin(geometry), 'ymax': ST_YMax(geometry)} AS bbox, "
                "geometry FROM b")
    con.execute("COPY bv TO '" + str(root / 'theme=buildings/type=building/b.parquet') + "' (FORMAT PARQUET)")


def case(tmp, name, allow, sources, want):
    pol = {**POLICY, 'allow_regions': allow, 'allow_sources': sources}
    slug = f'case{abs(hash(name)) % 10**8}'                            # шлях виходу — лише ASCII (OUT у buildings.py)
    pf = tmp / f'{slug}.json'
    pf.write_text(json.dumps(pol, ensure_ascii=False), encoding='utf-8')
    out, rep = tmp / f'{slug}.fgb', tmp / f'{slug}-r.json'
    r = subprocess.run([sys.executable, str(HERE / 'buildings.py'), '--release', 'fixture', '--root', str(tmp / 'src'),
                        '--out', str(out), '--report', str(rep), '--policy', str(pf)], capture_output=True, text=True)
    got = json.loads(rep.read_text(encoding='utf-8')).get('features') if rep.is_file() else None
    ok = r.returncode == 0 and got == want and out.is_file() == bool(want)
    print(f"{'OK  ' if ok else 'FAIL'} {name}: будівель {got}, очікувано {want}" + ('' if ok else f' · {r.stderr[-300:]}'))
    return ok


def main():
    tmp = Path(tempfile.mkdtemp(prefix='bld-selftest-'))
    try:
        fixture(tmp / 'src')
        results = [
            case(tmp, 'типова-політика-репо', POLICY['allow_regions'], POLICY['allow_sources'], 0),   # вимкнено
            case(tmp, 'дозволена-область-лише-OSM', [OK_CODE], ['OpenStreetMap'], 2),
            case(tmp, 'дозволена-область-усі-джерела', [OK_CODE], ['OpenStreetMap', 'Microsoft ML Buildings'], 3),
            case(tmp, 'невідомий-і-заборонений-код', ['UA-99', NEVER[0]], ['OpenStreetMap'], 0),
            case(tmp, 'заборонений-у-списку-ігнорується', [OK_CODE, NEVER[0]], ['OpenStreetMap'], 2),
            case(tmp, 'порожні-джерела', [OK_CODE], [], 0),
        ]
        if POLICY['allow_regions']:
            print('FAIL типова політика репозиторію вмикає шар — потрібне окреме слово PI')
            results.append(False)
        return 0 if all(results) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
