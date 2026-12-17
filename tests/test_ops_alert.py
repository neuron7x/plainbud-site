"""ops/alert.py — сигнал власнику про збій: раз на подію за ALERT_QUIET_S, без даних клієнтів, без токена — нічого."""
import http.server
import importlib.util
import json
from pathlib import Path
import threading

ROOT = Path(__file__).resolve().parent.parent
ALERT = ROOT / 'ops/alert.py'


def _alert():
    assert ALERT.is_file(), 'ops/alert.py відсутній'
    spec = importlib.util.spec_from_file_location('ops_alert', ALERT)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


class _Tg:
    def __init__(self):
        self.hits, tg = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                tg.hits.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok":true}')

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.srv.server_port}'


def test_alert_is_sent_once_per_quiet_window_and_carries_no_client_data(tmp_path):
    mod, tg = _alert(), _Tg()
    env = {'TELEGRAM_BOT_TOKEN': '123:abc', 'TELEGRAM_CHAT_ID': '42', 'TELEGRAM_API_BASE': tg.url}
    try:
        assert mod.send('restart', env, state=tmp_path, now=1000.0) == 'sent'
        assert mod.send('restart', env, state=tmp_path, now=1000.0 + 1799) == 'quiet'
        assert mod.send('restart', env, state=tmp_path, now=1000.0 + 1801) == 'sent'
    finally:
        tg.srv.shutdown()
    assert len(tg.hits) == 2 and tg.hits[0][0] == '/bot123:abc/sendMessage'
    text = tg.hits[0][1]['text']
    assert tg.hits[0][1]['chat_id'] == '42' and 'перезапущено' in text and 'ПЛЕЙНБУД' in text


def test_alert_is_a_noop_without_telegram_and_refuses_plain_http_off_loopback(tmp_path):
    mod = _alert()
    assert mod.send('restart', {}, state=tmp_path) == 'off'
    try:
        mod.send('restart', {'TELEGRAM_BOT_TOKEN': 'x', 'TELEGRAM_CHAT_ID': '1', 'TELEGRAM_API_BASE': 'http://example.org'}, state=tmp_path)
        raised = False
    except SystemExit:
        raised = True
    assert raised and not list(tmp_path.iterdir())


def test_health_failure_starts_restart_and_owner_alert_units():
    unit = (ROOT / 'ops/systemd/system/pbt-site-health.service').read_text(encoding='utf-8')
    assert 'OnFailure=pbt-site-restart.service pbt-site-alert@restart.service' in unit
    template = (ROOT / 'ops/systemd/system/pbt-site-alert@.service').read_text(encoding='utf-8')
    assert 'ExecStart=/usr/bin/python3 ops/alert.py %i' in template and 'DynamicUser=yes' in template


def test_vps_outbox_alert_unit_runs_the_count_alert_and_health_no_longer_double_alerts():
    path = ROOT / 'ops/systemd/system/pbt-site-outbox-alert.service'
    assert path.is_file(), 'на VPS немає тривоги доставки заявок'
    unit = path.read_text(encoding='utf-8')
    assert 'ops/outbox_alert.py --db %S/pbt-site/leads.db --state %S/pbt-site-outbox-alert' in unit and 'DynamicUser=yes' in unit
    assert 'OnUnitActiveSec=5min' in (ROOT / 'ops/systemd/system/pbt-site-outbox-alert.timer').read_text(encoding='utf-8')
    assert 'OnFailure' not in (ROOT / 'ops/systemd/system/pbt-site-outbox-health.service').read_text(encoding='utf-8')


def _db(tmp_path, statuses, created='2026-12-16T09:00:00+00:00'):
    import sqlite3
    db = tmp_path / 'leads.db'
    c = sqlite3.connect(db)
    c.execute('CREATE TABLE leads(id INTEGER PRIMARY KEY, created TEXT, type TEXT, payload TEXT)')
    c.execute('CREATE TABLE outbox(id INTEGER PRIMARY KEY, lead_id INTEGER, channel TEXT, status TEXT, crm_ref INTEGER)')
    for i, st in enumerate(statuses, 1):
        c.execute('INSERT INTO leads VALUES (?, ?, ?, ?)', (i, created, 'rent', '{"contact": "0675550317"}'))
        c.execute('INSERT INTO outbox(lead_id, channel, status, crm_ref) VALUES (?, ?, ?, ?)',
                  (i, 'webhook', st, 700 + i if st == 'delivered' else None))
    c.commit(); c.close()
    return db


def test_outbox_alert_fires_after_15_min_with_count_repeats_hourly_and_says_delivered(tmp_path):
    path = ROOT / 'ops/outbox_alert.py'
    assert path.is_file(), 'ops/outbox_alert.py відсутній'
    import importlib.util, sys
    sys.path.insert(0, str(ROOT / 'ops'))
    spec = importlib.util.spec_from_file_location('outbox_alert', path)
    ob = importlib.util.module_from_spec(spec); spec.loader.exec_module(ob)
    from datetime import datetime
    t0 = datetime.fromisoformat('2026-12-16T09:00:00+00:00').timestamp()
    tg = _Tg()
    env = {'TELEGRAM_BOT_TOKEN': '123:fake', 'TELEGRAM_CHAT_ID': '42', 'TELEGRAM_API_BASE': tg.url}
    st = tmp_path / 'state'
    try:
        db = _db(tmp_path, ['pending', 'failed', 'delivered'])
        assert ob.step(db, env, st, now=t0 + 14 * 60) == 'ok'                    # < 15 хв — тихо
        assert ob.step(db, env, st, now=t0 + 16 * 60) == 'sent'                  # > 15 хв — тривога з числом
        assert ob.step(db, env, st, now=t0 + 50 * 60) == 'quiet'                 # повтор не частіше разу на годину
        assert ob.step(db, env, st, now=t0 + 77 * 60) == 'sent'
        db.unlink(); db = _db(tmp_path, ['delivered', 'delivered'])
        assert ob.step(db, env, st, now=t0 + 80 * 60) == 'resolved'              # знову 0 — одне «доставлено»
        assert ob.step(db, env, st, now=t0 + 85 * 60) == 'ok'                    # і більше нічого
    finally:
        tg.srv.shutdown()
    texts = [h[1]['text'] for h in tg.hits]
    assert len(texts) == 3 and texts[0].startswith('ПЛЕЙНБУД · 2 заявок не доставлено в CRM') and 'доставлено' in texts[2]
    assert all('0675550317' not in t for t in texts)                             # лише агрегати, без даних клієнта


def test_outbox_alert_counts_leads_the_crm_never_got_including_those_without_a_crm_row(tmp_path):
    """Рецензія PR 284 (M1): заявка, прийнята без налаштованого вебхука (лише Telegram), не мала рядка 'webhook' —
    жодна тривога її не бачила. Тривога — про CRM: рахує все, що CRM не отримала; Telegram, що відмовив, — не CRM."""
    import importlib.util, sqlite3, sys
    sys.path.insert(0, str(ROOT / 'ops'))
    spec = importlib.util.spec_from_file_location('outbox_alert', ROOT / 'ops/outbox_alert.py')
    ob = importlib.util.module_from_spec(spec); spec.loader.exec_module(ob)
    db = tmp_path / 'leads.db'
    c = sqlite3.connect(db)
    c.execute('CREATE TABLE leads(id INTEGER PRIMARY KEY, created TEXT, type TEXT, payload TEXT)')
    c.execute('CREATE TABLE outbox(id INTEGER PRIMARY KEY, lead_id INTEGER, channel TEXT, status TEXT, crm_ref INTEGER)')
    rows = {1: [('telegram', 'delivered', None)],                          # лише Telegram — CRM не має
            2: [('webhook', 'delivered', 802), ('telegram', 'failed', None)],  # CRM підтвердила — не тривога
            3: [],                                                          # жодного каналу — CRM не має
            4: [('webhook', 'delivered', None)]}                            # голий 2xx без квитанції — тривога
    for lid, outs in rows.items():
        c.execute('INSERT INTO leads VALUES (?, ?, ?, ?)', (lid, '2026-12-16T09:00:00+00:00', 'rent', '{}'))
        for ch, st, ref in outs:
            c.execute('INSERT INTO outbox(lead_id, channel, status, crm_ref) VALUES (?, ?, ?, ?)', (lid, ch, st, ref))
    c.commit(); c.close()
    n, age = ob.stalled(db, now=1_900_000_000)
    assert n == 3 and age > 0
