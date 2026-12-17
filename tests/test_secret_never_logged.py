"""AGENTS.md §1: LEAD_WEBHOOK_SECRET — «ніколи не в коді, не в комітах, не в логах». Інваріант як канарка: сервер із
секретом-міткою доставляє заявку в приймач, що відмовляє (5xx), і в приймач, що висне (дедлайн) — тобто проходить
шляхи помилок, де секрет найімовірніше потрапив би в повідомлення. Мітки не має бути ніде, куди сервер пише чи що
віддає: журнал і stderr процесу, файли каталогу даних, рядки бази (outbox.last_error тощо), відповіді API.
(Звірка старих мета-задач 17.12.2026: тесту на це не було.)"""
import json
import secrets
import sqlite3
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from test_leads import LEAD, srv, wait_for  # noqa: F401


def receiver(mode):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            if mode == 'hang':
                time.sleep(3)
                return
            self.send_response(503); self.send_header('Content-Length', '5'); self.end_headers(); self.wfile.write(b'nope!')

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(('127.0.0.1', 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f'http://127.0.0.1:{s.server_address[1]}/hook'


def everything_the_server_wrote(s):
    out = [Path(s.stderr_path).read_bytes()]
    out += [p.read_bytes() for p in Path(s.data).rglob('*') if p.is_file()]
    con = sqlite3.connect(s.db)
    try:
        out.append('\n'.join(con.iterdump()).encode())
    finally:
        con.close()
    for path in ('/api/health', '/api/config', '/'):
        try:
            with urllib.request.urlopen(s.base + path, timeout=5) as r:
                out.append(r.read())
        except Exception as exc:                                             # noqa: BLE001 — відповідь помилкою теж перевіряється
            out.append(str(exc).encode())
    return b'\n'.join(out)


def test_webhook_secret_never_reaches_logs_database_or_responses(srv):
    canary = 'canary-' + secrets.token_hex(16)
    for mode in ('refuse', 'hang'):
        rec, url = receiver(mode)
        try:
            s = srv(LEAD_WEBHOOK_URL=url, LEAD_WEBHOOK_SECRET=canary, DELIVERY_TIMEOUT='0.5',
                    DELIVERY_MAX_ATTEMPTS='3', DELIVERY_BACKOFF_S='0.05', DELIVERY_POLL_S='0.1')
            assert s.post(LEAD, f'k-secret-{mode}-0001')[0] == 201
            assert wait_for(lambda: [r for r in s.rows('SELECT attempts FROM outbox') if r[0] >= 2], timeout=15), mode
            wrote = everything_the_server_wrote(s)
            assert len(wrote) > 1000, 'перевірка нічого не прочитала — канарка була б сліпою'
            assert canary.encode() not in wrote, f'секрет вебхука з’явився у виводі сервера ({mode})'
            s.kill()
        finally:
            rec.shutdown()
