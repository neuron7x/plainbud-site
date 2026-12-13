#!/usr/bin/env python3
"""Зведення журналу запитів по маршрутах: кількість, частка 5xx і 4xx, p50/p99 часу до відповіді (ttfb_ms).

Читає рядки `http … route=<клас> ttfb_ms=<мс>` (server/app.py: log_message) — класи закриті, сирих шляхів у журналі немає.

    python3 ops/access_stats.py [--log <server.log>] [--since 'YYYY-MM-DD HH:MM']
"""
import argparse
import re
import sys
from pathlib import Path

ROW = re.compile(r'^(?P<ts>\S+ \S+).*? http client_hash=\S+ method=\w+ status=(?P<status>\d{3}|event) route=(?P<route>[a-z.]+) '
                 r'ttfb_ms=(?P<ms>-?\d+)')


def percentile(values, pct):
    """Найближчий ранг (без інтерполяції): p99 зі 100 значень — 99-те."""
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, -(-pct * len(ordered) // 100) - 1))]


def summarize(lines, since=''):
    stats = {}
    for line in lines:
        m = ROW.match(line)
        if not m or m['ts'] < since:
            continue
        s = stats.setdefault(m['route'], {'n': 0, 'e5': 0, 'e4': 0, 'ms': []})
        s['n'] += 1
        s['e5'] += m['status'].startswith('5')
        s['e4'] += m['status'].startswith('4')
        if int(m['ms']) >= 0:
            s['ms'].append(int(m['ms']))
    return {route: {'n': s['n'], 'p5xx': round(100 * s['e5'] / s['n'], 2), 'p4xx': round(100 * s['e4'] / s['n'], 2),
                    'p50_ms': percentile(s['ms'], 50) if s['ms'] else None, 'p99_ms': percentile(s['ms'], 99) if s['ms'] else None}
            for route, s in stats.items()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--log', default=str(Path.home() / '.local/share/plainbud-site/server.log'))
    ap.add_argument('--since', default='')
    a = ap.parse_args(argv)
    try:
        lines = Path(a.log).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError as e:
        print(f'журнал недоступний: {e}', file=sys.stderr)
        return 2
    rows = summarize(lines, a.since)
    print(f"{'маршрут':16} {'запитів':>8} {'5xx %':>7} {'4xx %':>7} {'p50 мс':>7} {'p99 мс':>7}")
    for route, r in sorted(rows.items(), key=lambda kv: -kv[1]['n']):
        print(f"{route:16} {r['n']:>8} {r['p5xx']:>7} {r['p4xx']:>7} {str(r['p50_ms']):>7} {str(r['p99_ms']):>7}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
