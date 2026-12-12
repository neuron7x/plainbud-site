#!/usr/bin/env python3
"""Справжні теги доріг з OSM для лінії під кліком (docs/geo/SPEC.md, «Шар дорожніх ознак»): OPL (osmium cat) → SQLite.

    osmium cat roads.osm.pbf -t way -f opl | roads.py --out roads.sqlite [--min N]

Рушій маршрутів називає під точкою ідентифікатор лінії OSM (edge_info.way_id), але покриття зводить до власних
категорій: «paved_smooth» — часто припущення за класом дороги, а не дані. Тут для кожної проїзної лінії зберігаються
лише теги, потрібні логісту, дослівно, як їх вніс картограф: матеріал і стан покриття, смуги, ширина, швидкість,
обмеження маси й габаритів, міст, тунель, брід, платність, номер дороги. Нічого не домислюється: немає тега — немає значення,
немає жодного тега з переліку — немає рядка. Геометрія не потрібна: ключ — ідентифікатор лінії.
Таблиці: road(id INTEGER PRIMARY KEY, tags TEXT — JSON-об'єкт), meta(key, value) — схема, кількість, перелік ключів."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

SCHEMA = 'pbt-geo-roads-v1'
DRIVABLE = frozenset(('motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential', 'living_street', 'service',
                      'track', 'road', 'motorway_link', 'trunk_link', 'primary_link', 'secondary_link', 'tertiary_link'))
KEYS = ('surface', 'smoothness', 'tracktype', 'lanes', 'width', 'maxspeed', 'maxweight', 'maxheight', 'maxwidth', 'maxlength',
        'maxaxleload', 'hgv', 'bridge', 'tunnel', 'ford', 'toll', 'ref')
# ref — номер дороги (М-03, Н-31, Р-17, Т-1716, О-…, С-…): літера каже, державна дорога чи місцева, а на місцевих межа
# маси 24 т і 7 т на вісь (ПДР п. 22.5) — 40-тонний трал там уже великоваговий. Клас рушія цього не розрізняє.
FLAGS = ('bridge', 'tunnel', 'ford', 'toll')            # «no» тут — відсутність ознаки, а не дані
MAX_VALUE = 40
ESC = re.compile(r'%([0-9a-fA-F]{1,6})%')               # OPL: пробіл, кома, «=», «%» та не-ASCII — як %<шістнадцятковий код>%


def _char(m):
    code = int(m.group(1), 16)
    return chr(code) if code <= 0x10FFFF else m.group(0)


def unescape(text):
    return ESC.sub(_char, text)


def rows(lines):
    """(ідентифікатор, {ключ: значення}) для проїзних ліній із хоча б одним тегом із KEYS — у порядку входу.
    Рядок не лінії, без тегів, з нечисловим ідентифікатором або не проїзного класу мовчки пропускається."""
    wanted = frozenset(KEYS)
    for line in lines:
        fields = line.rstrip('\n').split(' ')
        if not fields[0].startswith('w') or not fields[0][1:].isdigit():
            continue
        packed = next((f[1:] for f in fields[1:] if f.startswith('T')), '')
        highway, kept = None, {}
        for pair in packed.split(','):
            key, sep, value = pair.partition('=')
            if not sep:
                continue
            key = unescape(key)
            if key == 'highway':
                highway = unescape(value)
            elif key in wanted:
                kept[key] = unescape(value)[:MAX_VALUE]
        for flag in FLAGS:
            if kept.get(flag) == 'no':
                del kept[flag]
        if highway in DRIVABLE and kept:
            yield int(fields[0][1:]), kept


def build(lines, out, minimum=0):
    """Пише базу поруч як <out>.part і замінює <out> атомарно лише коли рядків не менше за minimum; інакше ValueError,
    а попередній файл лишається. Повертає звіт: кількість рядків і скільки ліній має кожен ключ."""
    out = Path(out)
    part = out.with_name(out.name + '.part')
    part.unlink(missing_ok=True)
    by_key = dict.fromkeys(KEYS, 0)

    def packed():
        for way, tags in rows(lines):
            for key in tags:
                by_key[key] += 1
            yield way, json.dumps(tags, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    db = sqlite3.connect(part)
    try:
        db.execute('PRAGMA journal_mode=OFF')
        db.execute('CREATE TABLE road(id INTEGER PRIMARY KEY, tags TEXT NOT NULL)')
        db.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db.executemany('INSERT OR REPLACE INTO road VALUES (?, ?)', packed())
        count = db.execute('SELECT COUNT(*) FROM road').fetchone()[0]
        db.executemany('INSERT INTO meta VALUES (?, ?)', [('schema', SCHEMA), ('rows', str(count)), ('keys', ','.join(KEYS))])
        db.commit()
    finally:
        db.close()
    if count < minimum:
        part.unlink()
        raise ValueError(f'roads: {count} ліній із тегами — менше за поріг {minimum}')
    os.replace(part, out)
    return {'roads': count, 'by_key': by_key}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--min', type=int, default=100000)   # уся Україна; мала проба задає свій поріг
    a = ap.parse_args(argv)
    try:
        report = build(sys.stdin, a.out, a.min)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
