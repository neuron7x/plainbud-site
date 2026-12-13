#!/usr/bin/env python3
"""Зовнішня проба доступності сайту з GitHub Actions (.github/workflows/uptime.yml) — тривога, якої не було (аудит 13.12, О3).

Ззовні, тим шляхом, яким ходить клієнт (публічна адреса через проксі), а не з loopback, як сторож здоров'я:
ловить і падіння сайту, і падіння проксі чи тунелю. Збій → відкрите issue з міткою `uptime` (GitHub сам сповіщає власника
поштою й у застосунку); повторний збій — коментар у тому ж issue, а не нове; відновлення — коментар і закриття.

Адреса — лише з секрету UPTIME_URL і ніде не друкується (публічний репозиторій, публічні журнали дій).
Секрету немає — проба нічого не робить і виходить з 0: вимкнено, доки власник не задав адресу.

    UPTIME_URL=https://… GITHUB_TOKEN=… GITHUB_REPOSITORY=owner/repo python3 ops/uptime_probe.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

LABEL = 'uptime'
TITLE = 'Сайт недоступний ззовні'
TRIES, WAIT_S, TIMEOUT_S = 3, 30.0, 20.0


def _get(url, timeout):
    req = urllib.request.Request(url, headers={'User-Agent': 'plainbud-uptime-probe'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.headers.get('Content-Type') or '', r.read(64 * 1024)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get('Content-Type') or '', b''


def probe(base, tries=TRIES, wait=WAIT_S, timeout=TIMEOUT_S, sleep=time.sleep):
    """(живий, опис без адреси). Живий — /api/health 200 з {"ok": true} і головна 200 text/html; до tries спроб."""
    detail = ''
    for n in range(1, tries + 1):
        try:
            hs, _, hb = _get(base + '/api/health', timeout)
            try:
                body = json.loads(hb or b'{}')
            except ValueError:
                body = None
            healthy = hs == 200 and isinstance(body, dict) and body.get('ok') is True   # рецензія PR 185: [] чи null — не здоров'я
            ps, ptype, _ = _get(base + '/', timeout)
            if healthy and ps == 200 and ptype.startswith('text/html'):
                return True, f'спроба {n}: health 200, головна 200'
            detail = f'спроба {n}: health {hs}, головна {ps}'
        except (OSError, ValueError) as e:                       # DNS, з'єднання, TLS, тайм-аут
            detail = f'спроба {n}: {type(e).__name__}'
        if n < tries:
            sleep(wait)
    return False, detail


def _api(api, token, method, path, body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(api + path, data=data, method=method, headers={
        'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json', 'User-Agent': 'plainbud-uptime-probe',
        **({'Content-Type': 'application/json'} if data else {})})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def _ensure_label(api, repo, token):
    """Мітка `uptime` мусить існувати до першого issue: невідому мітку GitHub відхиляє (422), і тривога не відкрилася б
    саме тоді, коли сайт упав уперше (рецензія PR 173). Уже є — 422 «already_exists», це не помилка."""
    try:
        _api(api, token, 'POST', f'/repos/{repo}/labels', {'name': LABEL, 'color': 'B60205', 'description': 'Сайт недоступний ззовні'})
    except urllib.error.HTTPError as e:
        if e.code != 422:
            raise


def report(api, repo, token, ok, detail, now):
    """Стан issue за результатом проби; повертає зроблене: opened | commented | closed | none."""
    issues = _api(api, token, 'GET', f'/repos/{repo}/issues?labels={LABEL}&state=open&per_page=5') or []
    issues = [i for i in issues if 'pull_request' not in i]
    if ok:
        if not issues:
            return 'none'
        for i in issues:
            _api(api, token, 'POST', f"/repos/{repo}/issues/{i['number']}/comments", {'body': f'Відновлено {now}: {detail}.'})
            _api(api, token, 'PATCH', f"/repos/{repo}/issues/{i['number']}", {'state': 'closed'})
        return 'closed'
    if issues:
        _api(api, token, 'POST', f"/repos/{repo}/issues/{issues[0]['number']}/comments", {'body': f'Досі недоступний {now}: {detail}.'})
        return 'commented'
    _ensure_label(api, repo, token)
    _api(api, token, 'POST', f'/repos/{repo}/issues', {'title': TITLE, 'labels': [LABEL], 'body': (
        f'Зовнішня проба {now}: {detail}.\n\nСайт не відповідає ззовні (сайт, проксі або тунель). Перевірка на хості: '
        '`systemctl --user status pbt-site.service`, `python3 ops/health.py`, стан тунелю. Issue закриється саме, '
        'щойно проба пройде.')})
    return 'opened'


def main(env=os.environ, out=sys.stdout):
    base = (env.get('UPTIME_URL') or '').strip().rstrip('/')
    if not base:
        print('uptime: UPTIME_URL не задано — проба вимкнена', file=out)
        return 0
    if not base.startswith('https://'):
        print('uptime: UPTIME_URL мусить бути https://…', file=out)
        return 2
    ok, detail = probe(base)
    now = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())
    action = 'none'
    if env.get('GITHUB_TOKEN') and env.get('GITHUB_REPOSITORY'):
        action = report(env.get('GITHUB_API_URL') or 'https://api.github.com', env['GITHUB_REPOSITORY'], env['GITHUB_TOKEN'],
                        ok, detail, now)
    print(f"uptime: {'UP' if ok else 'DOWN'} — {detail}; issue: {action}", file=out)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
