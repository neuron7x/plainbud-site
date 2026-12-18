#!/usr/bin/env python3
"""Проба публічної адреси сайту з ЦЬОГО хоста — тривога про падіння тунелю чи проксі.

18.12.2026: cloudflared quick tunnel ~11 год не обслуговував публічну адресу (QUIC «control stream failure»), процес жив,
127.0.0.1:4180 відповідав 200 — сторож здоров'я мовчав, а зовнішня проба (.github/workflows/uptime.yml) вимкнена, доки
власник не задасть секрет UPTIME_URL. Тут — той самий критерій (ops/uptime_probe.probe: /api/health 200 з {"ok": true} і
головна 200 text/html, 3 спроби), але з хоста через публічний інтернет. Збій → код 1 → OnFailure=plainbud-alert@.

Адреса — один рядок у ~/.config/plainbud-site/public-url (поза репозиторієм: квик-тунель міняє її при перезапуску; з
доменом — рядок домену). Файла немає → 'off', код 0 (не налаштовано). Адреса не друкується (журнал може піти в issue).

    public_probe.py [--config PATH]
"""
import argparse
import json
from pathlib import Path
import sys
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uptime_probe  # noqa: E402

CONFIG = Path.home() / '.config/plainbud-site/public-url'


def read_url(path):
    """Адреса з файла або ValueError: лише https:// (http — тільки loopback, для тестів), без шляху й запиту."""
    url = path.read_text(encoding='utf-8').strip().rstrip('/')
    u = urllib.parse.urlsplit(url)
    loopback = u.hostname in ('127.0.0.1', 'localhost', '::1')
    if not u.hostname or (u.scheme != 'https' and not (u.scheme == 'http' and loopback)) or u.path or u.query:
        raise ValueError('public-url: потрібна https://host без шляху')
    return url


def main(argv=None, probe=uptime_probe.probe):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--config', type=Path, default=CONFIG)
    a = ap.parse_args(argv)
    if not a.config.is_file():
        print(json.dumps({'public': 'off', 'reason': 'немає файла адреси'}, ensure_ascii=False))
        return 0
    try:
        url = read_url(a.config)
    except (OSError, ValueError) as e:
        print(json.dumps({'public': 'invalid', 'reason': type(e).__name__}, ensure_ascii=False))
        return 2
    ok, detail = probe(url)
    print(json.dumps({'public': 'ok' if ok else 'down', 'detail': detail}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
