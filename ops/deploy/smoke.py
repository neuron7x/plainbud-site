#!/usr/bin/env python3
"""Smoke після розгортання. Код 0 лише якщо пройшла КОЖНА перевірка; результат — JSON у stdout.

    smoke.py [--base-url http://127.0.0.1:4180] [--public-url https://<домен>] [--lead --db <leads.db>]

Перевірки (base-url — сам сервіс на loopback, за проксі не дивимось):
  health      GET /api/health → 200 і {"ok": true}
  home        GET / → 200 text/html; рівно один Content-Security-Policy з default-src 'self'; nosniff
  hsts        GET / з X-Forwarded-Proto: https від loopback → рівно один Strict-Transport-Security, max-age ≥ 1 рік
              (доводить, що сервіс бачить TRUST_PROXY=1, як за Caddy)
  seo         robots.txt / sitemap.xml відповідно до config/business.json "url": null → ні відповіді 200 з
              абсолютною адресою (домену не вигадуємо); задано → robots містить Sitemap: <url>/sitemap.xml,
              sitemap містить <loc><url>…
  intake      (з --db — ще й кількість рядків leads до й після однакова) POST /api/lead з порожньою формою і своїм Origin → 422 з полями помилок: обробник заявок живий і перевіряє
              вхід; у базу нічого не пишеться (аудит 13.12, О4 — раніше зламаний прийом заявок проходив smoke)
  lead        (--lead) лише без каналу доставки в оточенні: POST /api/lead → 201 PBT-N; рядок N у SQLite,
              жодного outbox; потім цей рядок видаляється (smoke не лишає заявок). Канал є → відмова.
  public      (--public-url) по справжньому TLS через проксі: 200, рівно один CSP і HSTS, без Server;
              http:// → редирект 301/308 на https://
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from contextlib import closing
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent.parent
ONE_YEAR = 31536000


def fetch(url, method='GET', body=None, headers=None, timeout=10):
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError(f'unsupported url {url!r}')
    kind = http.client.HTTPSConnection if parts.scheme == 'https' else http.client.HTTPConnection
    conn = kind(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.request(method, (parts.path or '/') + (f'?{parts.query}' if parts.query else ''), body=body,
                     headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.headers, resp.read(256 * 1024)
    finally:
        conn.close()


def one(headers, name):
    values = headers.get_all(name) or []
    return values[0] if len(values) == 1 else None


def hsts_ok(value):
    match = re.search(r'max-age=([0-9]+)', value or '')
    return bool(match) and int(match.group(1)) >= ONE_YEAR


def check_health(base):
    status, _, body = fetch(base + '/api/health')
    ok = status == 200 and json.loads(body or b'{}').get('ok') is True
    return ok, f'status={status}'


def check_home(base):
    status, headers, _ = fetch(base + '/')
    csp = one(headers, 'Content-Security-Policy')
    ok = (status == 200 and (headers.get('Content-Type') or '').startswith('text/html')
          and csp is not None and "default-src 'self'" in csp and one(headers, 'X-Content-Type-Options') == 'nosniff')
    return ok, f'status={status} csp_headers={len(headers.get_all("Content-Security-Policy") or [])}'


def check_hsts(base):
    status, headers, _ = fetch(base + '/', headers={'X-Forwarded-Proto': 'https'})
    value = one(headers, 'Strict-Transport-Security')
    return status == 200 and hsts_ok(value), f'status={status} hsts={value!r}'


def site_url(business_path):
    url = json.loads(Path(business_path).read_text(encoding='utf-8')).get('url')
    if url is not None and not re.fullmatch(r'https://[a-z0-9.-]+(/)?', url):
        raise ValueError('config/business.json url must be null or https://<host>[/]')
    return url.rstrip('/') if url else None


def check_seo(base, url):
    robots_status, _, robots = fetch(base + '/robots.txt')
    sitemap_status, _, sitemap = fetch(base + '/sitemap.xml')
    detail = f'url={url} robots={robots_status} sitemap={sitemap_status}'
    if url is None:
        absolute = re.compile(rb'https?://')
        leaks = [name for name, status, body in (('robots', robots_status, robots), ('sitemap', sitemap_status, sitemap))
                 if status == 200 and absolute.search(body)]
        return not leaks, detail + (f' absolute_url_without_domain={leaks}' if leaks else '')
    ok = (robots_status == 200 and f'Sitemap: {url}/sitemap.xml'.encode() in robots
          and sitemap_status == 200 and f'<loc>{url}'.encode() in sitemap)
    return ok, detail


def channel_configured(env):
    return bool((env.get('TELEGRAM_BOT_TOKEN') and env.get('TELEGRAM_CHAT_ID')) or env.get('LEAD_WEBHOOK_URL'))


def check_lead(base, db_path, env):
    if channel_configured(env):
        return False, 'REFUSED: канал доставки налаштовано — тестова заявка пішла б одержувачу (B3: лише авторизований живий тест)'
    host = urlsplit(base).netloc
    body = json.dumps({'type': 'other', 'subject': 'smoke', 'comment': 'Перевірка розгортання (smoke)', 'name': 'smoke',
                       'method': 'phone', 'contact': '+380000000000', 'website': ''}, ensure_ascii=False).encode()
    status, _, raw = fetch(base + '/api/lead', 'POST', body, {
        'Content-Type': 'application/json', 'Origin': f'http://{host}', 'Host': host,
        'Idempotency-Key': 'smoke-' + secrets.token_hex(8)})
    reply = json.loads(raw or b'{}')
    match = re.fullmatch(r'PBT-([0-9]{6,})', str(reply.get('ref', '')))
    if status != 201 or not match or int(match.group(1)) == 0:
        return False, f'status={status} reply={reply}'
    lead_id = int(match.group(1))
    with closing(sqlite3.connect(db_path, timeout=10, isolation_level=None)) as c:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('BEGIN IMMEDIATE')
        try:
            row = c.execute('SELECT type FROM leads WHERE id=?', (lead_id,)).fetchone()
            outbox = c.execute('SELECT count(*) FROM outbox WHERE lead_id=?', (lead_id,)).fetchone()[0]
            if row != ('other',) or outbox:
                c.execute('ROLLBACK')
                return False, f'id={lead_id} row={row} outbox={outbox} (не видалено)'
            c.execute('DELETE FROM leads WHERE id=?', (lead_id,))
            gone = c.execute('SELECT count(*) FROM leads WHERE id=?', (lead_id,)).fetchone()[0] == 0
            c.execute('COMMIT')
        except BaseException:
            if c.in_transaction:
                c.execute('ROLLBACK')
            raise
    return gone, f'status=201 id={lead_id} stored=yes outbox=0 removed={gone}'


def _leads(db_path):
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=10)) as c:
        return c.execute('SELECT count(*) FROM leads').fetchone()[0]


def check_intake(base, db_path=None):
    """Порожня форма → 422 з полями. З --db ще й доводить, що відмова нічого не записала (рецензія PR 172: регресія
    «зберегти рядок, потім відповісти 422» інакше пройшла б, а наступна перевірка lead прибирає лише свій рядок)."""
    before = _leads(db_path) if db_path else None
    host = urlsplit(base).netloc
    status, _, raw = fetch(base + '/api/lead', 'POST', b'{}', {'Content-Type': 'application/json', 'Origin': f'http://{host}', 'Host': host})
    try:
        reply = json.loads(raw or b'{}')
    except ValueError:
        reply = {}
    ok = status == 422 and reply.get('error') == 'validation' and isinstance(reply.get('fields'), dict) and bool(reply['fields'])
    if before is None:
        return ok, f'status={status} error={reply.get("error")!r}'
    after = _leads(db_path)
    return ok and after == before, f'status={status} error={reply.get("error")!r} leads {before}→{after}'


def check_public(public):
    status, headers, _ = fetch(public + '/')
    ok = (status == 200 and one(headers, 'Content-Security-Policy') is not None
          and hsts_ok(one(headers, 'Strict-Transport-Security')) and headers.get('Server') is None)
    plain_status, plain_headers, _ = fetch('http://' + urlsplit(public).netloc + '/')
    redirect = plain_status in (301, 308) and (plain_headers.get('Location') or '').startswith('https://')
    return ok and redirect, f'status={status} http={plain_status} server={headers.get("Server")!r}'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base-url', default='http://127.0.0.1:4180')
    ap.add_argument('--public-url')
    ap.add_argument('--business', default=str(ROOT / 'config/business.json'))
    ap.add_argument('--lead', action='store_true')
    ap.add_argument('--db')
    args = ap.parse_args(argv)
    if args.lead and not args.db:
        ap.error('--lead потребує --db')
    if args.public_url and not re.fullmatch(r'https://[a-z0-9.-]+', args.public_url):
        ap.error('--public-url: https://<host> без шляху')
    base = args.base_url.rstrip('/')
    checks = {'health': lambda: check_health(base), 'home': lambda: check_home(base), 'hsts': lambda: check_hsts(base),
              'seo': lambda: check_seo(base, site_url(args.business)), 'intake': lambda: check_intake(base, args.db)}
    if args.lead:
        checks['lead'] = lambda: check_lead(base, args.db, os.environ)
    if args.public_url:
        checks['public'] = lambda: check_public(args.public_url)
    results = {}
    for name, check in checks.items():
        try:
            ok, detail = check()
        except (OSError, ValueError, sqlite3.Error, http.client.HTTPException) as exc:
            ok, detail = False, f'{type(exc).__name__}: {exc}'
        results[name] = {'ok': bool(ok), 'detail': detail}
    passed = all(r['ok'] for r in results.values())
    print(json.dumps({'smoke': 'PASS' if passed else 'FAIL', 'checks': results}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
