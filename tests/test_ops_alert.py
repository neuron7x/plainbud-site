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


def test_vps_outbox_health_alerts_owner_when_leads_stall():
    path = ROOT / 'ops/systemd/system/pbt-site-outbox-health.service'
    assert path.is_file(), 'на VPS немає нагляду за доставкою заявок'
    unit = path.read_text(encoding='utf-8')
    assert 'OnFailure=pbt-site-alert@outbox.service' in unit
    assert '--max-pending-age-s 3600 --max-failed 0' in unit and 'DynamicUser=yes' in unit and 'PrivateNetwork=yes' in unit
    assert 'OnUnitActiveSec=15min' in (ROOT / 'ops/systemd/system/pbt-site-outbox-health.timer').read_text(encoding='utf-8')
    assert 'CRM' in _alert().TEXT['outbox']
