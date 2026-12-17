#!/usr/bin/env python3
"""Воронка «відвідування → заявки» за тижнями — лише з того, що сервер УЖЕ зберігає. Нових даних не збирає.

Відвідувачі: рядки журналу `route=home|karta|ukryttia status=200` (server/app.py log_message) — унікальні client_hash
(ключований псевдонім IP; сирої IP-адреси в журналі немає). Заявки: таблиця leads (тільки дата й вхід, без полів клієнта).
Вхід заявки: «Передзвоніть мені» (тема-сигнал кнопки #sendQuick) → callback; «Заявка з карти»/source=map → map;
тема «Укриття ПМУ-10…» (кнопки й посилання розділу укриття, docs/UKRYTTIA.md) → shelter; решта → form.

Друкує лише агрегати. Обмеження: власні перевірки машини (смоук, тести) теж відвідувачі — їх псевдонім
передається --exclude; заявки, видалені строком зберігання (ops/retention.py), не враховуються.

  python3 tools/funnel_report.py [--data DIR] [--exclude HASH ...] [--json]
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

LINE = re.compile(r'^(\d{4}-\d{2}-\d{2}) \S+ INFO http client_hash=(\S+) method=GET status=200 route=(home|karta|ukryttia) ')
SHELTER = 'Укриття ПМУ-10'
CALLBACK = 'Передзвоніть мені'


def week(d):
    y, w, _ = (d if isinstance(d, date) else date.fromisoformat(d[:10])).isocalendar()
    return f'{y}-W{w:02d}'


def entry(payload):
    p = json.loads(payload) if isinstance(payload, str) else payload
    if p.get('subject') == CALLBACK:
        return 'callback'
    if p.get('source') == 'map' or 'Заявка з карти' in (p.get('comment') or ''):
        return 'map'
    if (p.get('subject') or '').startswith(SHELTER):
        return 'shelter'
    return 'form'


def visitors(lines, exclude=()):
    seen = defaultdict(lambda: {'home': set(), 'karta': set(), 'ukryttia': set()})
    for line in lines:
        m = LINE.match(line)
        if m and m.group(2) not in exclude:
            seen[week(m.group(1))][m.group(3)].add(m.group(2))
    return seen


def leads(rows):
    out = defaultdict(lambda: defaultdict(int))
    for created, payload in rows:
        out[week(created)][entry(payload)] += 1
    return out


def report(lines, rows, exclude=()):
    v, l = visitors(lines, exclude), leads(rows)
    table = []
    for w in sorted(set(v) | set(l)):
        people = len(v[w]['home'] | v[w]['karta'] | v[w]['ukryttia']) if w in v else 0
        got = dict(l.get(w, {}))
        total = sum(got.values())
        table.append({'week': w, 'visitors': people, 'home': len(v[w]['home']) if w in v else 0,
                      'karta': len(v[w]['karta']) if w in v else 0, 'ukryttia': len(v[w]['ukryttia']) if w in v else 0,
                      'callback': got.get('callback', 0), 'map': got.get('map', 0), 'shelter': got.get('shelter', 0),
                      'form': got.get('form', 0), 'leads': total,
                      'conversion': round(total / people, 4) if people else None})
    return table


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--data', default=os.environ.get('PBT_DATA_DIR') or str(Path(__file__).resolve().parent.parent / 'data'))
    a.add_argument('--exclude', nargs='*', default=[])
    a.add_argument('--json', action='store_true')
    o = a.parse_args(argv)
    d = Path(o.data)
    lines = []
    for f in sorted(d.glob('server.log*')):
        lines += f.read_text(encoding='utf-8', errors='replace').splitlines()
    rows = []
    if (d / 'leads.db').exists():
        c = sqlite3.connect(f'file:{d / "leads.db"}?mode=ro', uri=True)
        try:
            rows = c.execute('SELECT created, payload FROM leads').fetchall()
        finally:
            c.close()
    t = report(lines, rows, set(o.exclude))
    if o.json:
        print(json.dumps(t, ensure_ascii=False, indent=1))
        return 0
    print(f'{"тиждень":9} {"людей":>6} {"голов.":>6} {"карта":>6} {"укр.в":>6} {"дзвін.":>6} {"з карти":>7} {"укр.з":>6} {"форма":>6} {"заявок":>6} {"конв.":>6}')
    for r in t:
        conv = f'{r["conversion"]:.1%}' if r['conversion'] is not None else '—'
        print(f'{r["week"]:9} {r["visitors"]:6} {r["home"]:6} {r["karta"]:6} {r["ukryttia"]:6} {r["callback"]:6} {r["map"]:7} {r["shelter"]:6} {r["form"]:6} {r["leads"]:6} {conv:>6}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
