#!/usr/bin/env python3
"""Сигнал власнику про збій сайту — Telegram, без даних клієнтів. Запускає systemd: pbt-site-alert@<подія>.service
(OnFailure= сторожа здоров'я). Не налаштовано TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID → нічого не робить (код 0).
Не частіше ніж раз на ALERT_QUIET_S (типово 1800 с) на подію — щоб збій, що повторюється щохвилини, не засипав чат.

    alert.py restart     сторож здоров'я впав → перезапуск і цей сигнал
    alert.py outbox      заявка чекає доставки > 1 год, є невдала доставка або стан невідомий (pbt-site-outbox-health)
"""
import http.client
import json
import os
from pathlib import Path
import socket
import sys
import time
import urllib.parse

TEXT = {'restart': 'сайт не пройшов перевірку здоров’я — перезапущено автоматично',
        'outbox': 'заявки не доходять до CRM понад 1 год (або стан доставки невідомий) — перевірте, чи працює CRM'}


def send(event, env=os.environ, state=None, now=None, text=None, quiet_s=None):
    """Повертає 'sent' | 'quiet' | 'off'. Помилка мережі — виняток (systemd позначить юніт, журнал це покаже)."""
    if event not in TEXT and text is None:
        raise SystemExit(f'невідома подія: {event!r}')
    token, chat = env.get('TELEGRAM_BOT_TOKEN'), env.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return 'off'
    now = time.time() if now is None else now
    mark = Path(state or env.get('STATE_DIRECTORY') or '/var/lib/pbt-site-alert') / f'last-{event}'
    quiet = float(quiet_s if quiet_s is not None else env.get('ALERT_QUIET_S') or 1800)
    if mark.is_file() and now - mark.stat().st_mtime < quiet:
        return 'quiet'
    base = urllib.parse.urlsplit(env.get('TELEGRAM_API_BASE') or 'https://api.telegram.org')
    loopback = base.hostname in ('127.0.0.1', 'localhost', '::1')
    if base.scheme != 'https' and not (base.scheme == 'http' and loopback):
        raise SystemExit('TELEGRAM_API_BASE: лише https (або loopback для тестів)')
    conn = (http.client.HTTPSConnection if base.scheme == 'https' else http.client.HTTPConnection)(base.netloc, timeout=20)
    body = json.dumps({'chat_id': chat, 'text': f'ПЛЕЙНБУД · {text or TEXT[event]}. Хост: {socket.gethostname()}.'},
                      ensure_ascii=False).encode('utf-8')
    try:
        conn.request('POST', f'{base.path.rstrip("/")}/bot{token}/sendMessage', body, {'Content-Type': 'application/json'})
        status = conn.getresponse().status
    finally:
        conn.close()
    if status != 200:
        raise SystemExit(f'Telegram: HTTP {status}')
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.touch()
    os.utime(mark, (now, now))
    return 'sent'


if __name__ == '__main__':
    print(send(sys.argv[1] if len(sys.argv) > 1 else ''))
