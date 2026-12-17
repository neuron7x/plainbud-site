"""Квитанція збереження від CRM (17.12.2026): тіло 2xx вебхука {"ok": true, "id": N} — CRM відповідає лише після commit
(оркестратор CRM: pbt/api/site_leads.py — `_store` у транзакції, відповідь після неї; формат закріплено тестами CRM).
Лише з квитанцією сайт має право видалити заявку (ops/retention.py). Голий 2xx — транспорт: доставлено, без квитанції.
Повільне тіло 2xx не повторює доставку (OK уже в батька) і не дає квитанції."""
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from test_leads import LEAD, srv, wait_for  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import delivery_transport  # noqa: E402


@pytest.mark.parametrize('body,ref', [
    (b'{"ok":true,"id":77,"new":true}', (77, True)), (b'{"ok":true,"id":77,"new":false}', (77, False)),
    (b'{"ok":true,"id":77}', None), (b'{"ok":true,"id":77,"new":"true"}', None), (b'{"ok":true,"id":77,"new":1}', None),
    (b'{"ok":true,"result":{"message_id":5}}', None),        # відповідь Telegram — не квитанція
    (b'{}', None), (b'{"ok":false,"id":77}', None), (b'{"ok":"true","id":77}', None), (b'{"ok":true,"id":"77"}', None),
    (b'{"ok":true,"id":true}', None), (b'{"ok":true,"id":0}', None), (b'{"ok":true,"id":-5}', None),
    (b'{"ok":true,"id":7.0}', None), (b'[{"ok":true,"id":77}]', None), (b'not json', None), (b'\xff\xfe', None),
    (b'{"ok":true,"id":77,"pad":"' + b'x' * 5000 + b'"}', None), (b'', None),
])
def test_only_an_exact_crm_receipt_counts(body, ref):
    assert hasattr(delivery_transport, 'crm_ref'), 'транспорт не читає квитанцію CRM'
    assert delivery_transport.crm_ref(body) == ref


class Receiver:
    """2xx із заданим тілом; mode='drip' — заголовки одразу, тіло по краплі довше за дедлайн доставки."""
    def __init__(self, body, mode='fast'):
        self.hits = []
        rcv = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                rcv.hits.append(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                try:
                    if mode == 'drip':
                        for ch in body:
                            self.wfile.write(bytes([ch])); self.wfile.flush(); time.sleep(.5)
                    else:
                        self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.srv.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.srv.server_address[1]}/hook'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


@pytest.mark.parametrize('body,mode,expected', [
    (b'{"ok":true,"id":4242,"new":true}', 'fast', 4242),   # справжня CRM — квитанція є
    (b'{"ok":true,"id":4242,"new":false}', 'fast', None),  # перша спроба, а CRM уже мала цей id — чужа база, не квитанція
    (b'{}', 'fast', None),                                  # голий 2xx (хибний шлях) — доставлено без квитанції
    (b'{"ok":true,"id":4242,"new":true}', 'drip', None),    # тіло по краплі — без квитанції і без повтору
])
def test_the_crm_number_is_recorded_only_from_a_real_receipt(srv, body, mode, expected):  # noqa: F811
    rcv = Receiver(body, mode)
    s = srv(LEAD_WEBHOOK_URL=rcv.url, LEAD_WEBHOOK_SECRET='sec', DELIVERY_TIMEOUT='2')
    s.post(LEAD, 'k-receipt-000001')
    wait_for(lambda: s.rows("SELECT 1 FROM outbox WHERE status='delivered'"), timeout=15)
    assert 'crm_ref' in {r[1] for r in s.rows('PRAGMA table_info(outbox)')}, 'номер CRM не зберігається'
    row = wait_for(lambda: s.rows("SELECT status, crm_ref, attempts FROM outbox WHERE status='delivered'"), timeout=15)
    time.sleep(.3)
    rcv.close()
    assert row, s.rows('SELECT status, crm_ref, attempts, last_error FROM outbox')
    assert row == [('delivered', expected, 1)], row
    assert len(rcv.hits) == 1                                # 2xx отримано — повтору немає (навіть із повільним тілом)


def test_a_broken_body_after_2xx_is_delivered_once_without_a_receipt(srv):  # noqa: F811
    """Рецензія PR 284 (M1): виняток читання тіла після 2xx (битий chunk, обрив) давав повтор уже прийнятої заявки —
    до 8 запитів у CRM. Тепер: доставлено з першої спроби, без квитанції."""
    hits = []
    lsock = socket.socket(); lsock.bind(('127.0.0.1', 0)); lsock.listen(8)
    port = lsock.getsockname()[1]

    def serve():
        while True:
            try:
                conn, _ = lsock.accept()
            except OSError:
                return
            data = b''
            while b'\r\n\r\n' not in data:
                data += conn.recv(65536)
            head, _, rest = data.partition(b'\r\n\r\n')
            n = int([l for l in head.split(b'\r\n') if l.lower().startswith(b'content-length')][0].split(b':')[1])
            while len(rest) < n:
                rest += conn.recv(65536)
            hits.append(rest)
            conn.sendall(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nZZ\r\nnot-a-chunk')
            conn.close()
    threading.Thread(target=serve, daemon=True).start()
    s = srv(LEAD_WEBHOOK_URL=f'http://127.0.0.1:{port}/hook', LEAD_WEBHOOK_SECRET='sec', DELIVERY_TIMEOUT='2')
    s.post(LEAD, 'k-receipt-broken-1')
    wait_for(lambda: s.rows("SELECT 1 FROM outbox WHERE attempts >= 1"), timeout=10)
    assert 'crm_ref' in {r[1] for r in s.rows('PRAGMA table_info(outbox)')}, 'номер CRM не зберігається'
    row = wait_for(lambda: s.rows("SELECT status, crm_ref, attempts FROM outbox WHERE status='delivered'"), timeout=10)
    time.sleep(1)
    lsock.close()
    assert row == [('delivered', None, 1)], s.rows('SELECT status, crm_ref, attempts, last_error FROM outbox')
    assert len(hits) == 1


class IdempotentCRM:
    """Перша відповідь — голий 2xx (CRM зберегла, але тіло не дійшло); далі — як справжня CRM на повтор того самого id:
    {"ok": true, "id": 555, "new": false} (pbt/api/site_leads.py CRM: ON CONFLICT (site_id) DO NOTHING)."""
    def __init__(self):
        self.hits, crm = [], self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                crm.hits.append(json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0))))
                body = b'{}' if len(crm.hits) == 1 else b'{"ok":true,"id":555,"new":false}'
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.srv.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.srv.server_address[1]}/hook'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def test_a_bare_2xx_is_resent_next_day_and_the_idempotent_reply_becomes_the_receipt(srv):  # noqa: F811
    """Рецензія PR 284 (п.1): механізм досилання не був захищений поведінково. Голий 2xx → retention наступного дня
    повертає рядок у чергу (attempts = 1) → CRM відповідає new:false → квитанцію прийнято → через 7 днів видалено з
    надгробком. Без прийняття new:false на повторі заявка лишалась би «без квитанції» і слалась щодня."""
    from datetime import datetime, timedelta, timezone
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ops.retention import run
    crm = IdempotentCRM()
    s = srv(LEAD_WEBHOOK_URL=crm.url, LEAD_WEBHOOK_SECRET='sec')
    s.post(LEAD, 'k-receipt-resend-1')
    wait_for(lambda: s.rows("SELECT 1 FROM outbox WHERE status='delivered'"), timeout=10)
    assert 'crm_ref' in {r[1] for r in s.rows('PRAGMA table_info(outbox)')}, 'номер CRM не зберігається'
    assert s.rows("SELECT crm_ref FROM outbox") == [(None,)]                 # голий 2xx — без квитанції
    now = datetime.now(timezone.utc)
    r = run(s.db, 30, apply=True, now=now + timedelta(days=2))
    assert r['receipt_requested'] == 1
    row = wait_for(lambda: s.rows("SELECT status, crm_ref FROM outbox WHERE crm_ref IS NOT NULL"), timeout=10)
    assert row == [('delivered', 555)], s.rows('SELECT status, crm_ref, attempts, last_error FROM outbox')
    assert len(crm.hits) == 2 and crm.hits[0]['id'] == crm.hits[1]['id']    # той самий id сайту — CRM без дубля
    assert run(s.db, 30, apply=True, now=now + timedelta(days=10))['deleted'] == 1
    crm.srv.shutdown()
    assert s.rows('SELECT count(*) FROM leads') == [(0,)] and s.rows('SELECT crm_ref FROM lead_tombstones') == [(555,)]


def test_a_fresh_lead_is_not_queued_behind_resends(srv):  # noqa: F811
    """Рецензія PR 284 (п.7): ORDER BY id ставив 50 старих повторів перед новою заявкою. Черга накопичується з вимкненим
    воркером, далі сервер піднімається з воркером: свіжа заявка має бути серед перших запитів (4 паралельні слоти)."""
    rcv = Receiver(b'{"ok":true,"id":1,"new":true}')
    s = srv(LEAD_WEBHOOK_URL=rcv.url, LEAD_WEBHOOK_SECRET='sec', DELIVERY_WORKER='0')
    import sqlite3
    with sqlite3.connect(s.db) as c:
        for _ in range(60):
            lid = c.execute("INSERT INTO leads(created,type,payload) VALUES('2026-01-01T00:00:00+00:00','rent',"
                            "'{\"contact\":\"0670000000\"}')").lastrowid
            c.execute("INSERT INTO outbox(lead_id,channel,status,attempts,next_at) VALUES(?, 'webhook', 'pending', 1, 0)", (lid,))
    fresh = int(s.post(LEAD, 'k-receipt-fresh-1')[1]['ref'].split('-')[1])
    s.kill()
    srv(LEAD_WEBHOOK_URL=rcv.url, LEAD_WEBHOOK_SECRET='sec')
    wait_for(lambda: len(rcv.hits) >= 8, timeout=15)
    rcv.close()
    first = [json.loads(h)['id'] for h in rcv.hits[:4]]
    assert fresh in first, (fresh, first)


def test_an_old_lead_without_a_receipt_has_a_manual_way_out(srv):  # noqa: F811
    """Шоста рецензія PR 284 (M1): заявка, доставлена голим 2xx давніше за вікно автодосилання, не мала виходу —
    requeue/redrive чіпали лише failed, а WARN радив непрацюючу дію. Тепер: ops/outbox_requeue.py --receipt (attempts=1
    — повтор, тож «new: false» CRM стає квитанцією)."""
    import subprocess
    from datetime import datetime, timedelta, timezone
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ops.retention import run
    crm = IdempotentCRM()
    s = srv(LEAD_WEBHOOK_URL=crm.url, LEAD_WEBHOOK_SECRET='sec')
    s.post(LEAD, 'k-receipt-old-1')
    wait_for(lambda: s.rows("SELECT 1 FROM outbox WHERE status='delivered'"), timeout=10)
    assert 'crm_ref' in {r[1] for r in s.rows('PRAGMA table_info(outbox)')}, 'номер CRM не зберігається'
    import sqlite3
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with sqlite3.connect(s.db) as c:
        c.execute('UPDATE outbox SET delivered_at=?', (old,)); c.execute('UPDATE leads SET created=?', (old,))
    assert run(s.db, 30, apply=True)['receipt_requested'] == 0                # поза вікном — автоматично не дошле
    out = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'ops/outbox_requeue.py'),
                          '--receipt', '--apply', '--db', str(s.db)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and json.loads(out.stdout)['requeued'] == 1, out.stdout + out.stderr
    row = wait_for(lambda: s.rows("SELECT status, crm_ref FROM outbox WHERE crm_ref IS NOT NULL"), timeout=10)
    crm.srv.shutdown()
    assert row == [('delivered', 555)], s.rows('SELECT status, crm_ref, attempts, last_error FROM outbox')
