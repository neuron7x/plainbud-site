"""Проба публічної адреси з хоста (ops/public_probe.py, plainbud-public-probe.timer). 18.12.2026 quick tunnel ~11 год не
обслуговував публічну адресу, а loopback-сторож мовчав. Інваріанти: живий сайт → 0; мертва адреса → 1 (→ тривога);
адреси не налаштовано → 0 «off»; некоректна адреса → 2; адреса не друкується."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops'))


def _pp():
    try:
        import public_probe
    except ImportError:
        raise AssertionError('ops/public_probe.py відсутній — падіння тунелю ніхто не побачить') from None
    return public_probe


@pytest.fixture
def site():
    state = {'health': 200}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/api/health':
                body, ctype, code = b'{"ok": true}', 'application/json', state['health']
            else:
                body, ctype, code = b'<!doctype html><title>x</title>', 'text/html; charset=utf-8', 200
            self.send_response(code); self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}', state
    srv.shutdown()


def _fast(pp):
    import uptime_probe
    return lambda url: uptime_probe.probe(url, tries=1, wait=0, timeout=5)


def test_live_public_address_is_ok(site, tmp_path, capsys):
    pp = _pp()
    url, _ = site
    cfg = tmp_path / 'public-url'; cfg.write_text(url + '/\n')
    assert pp.main(['--config', str(cfg)], probe=_fast(pp)) == 0
    out = capsys.readouterr().out
    assert '"public": "ok"' in out and url not in out


def test_dead_public_address_fails_the_unit(site, tmp_path, capsys):
    pp = _pp()
    url, state = site
    state['health'] = 502                                       # тунель живий, сайт за ним — ні
    cfg = tmp_path / 'public-url'; cfg.write_text(url)
    assert pp.main(['--config', str(cfg)], probe=_fast(pp)) == 1
    cfg.write_text('http://127.0.0.1:9')                       # нікого немає — з'єднання відхилено
    assert pp.main(['--config', str(cfg)], probe=_fast(pp)) == 1
    assert '127.0.0.1' not in capsys.readouterr().out


def test_unconfigured_is_off_and_invalid_is_2(tmp_path):
    pp = _pp()
    assert pp.main(['--config', str(tmp_path / 'none')], probe=lambda u: pytest.fail('probed')) == 0
    cfg = tmp_path / 'public-url'
    for bad in ('http://example.com', 'https://example.com/path', 'https://example.com?x=1', 'ftp://x', 'not a url'):
        cfg.write_text(bad)
        assert pp.main(['--config', str(cfg)], probe=lambda u: pytest.fail('probed')) == 2, bad


def test_unit_and_timer_are_wired_to_the_alert():
    svc = ROOT / 'ops' / 'systemd' / 'plainbud-public-probe.service'
    tmr = ROOT / 'ops' / 'systemd' / 'plainbud-public-probe.timer'
    assert svc.is_file() and tmr.is_file(), 'немає юніта або таймера проби'
    text = svc.read_text(encoding='utf-8')
    assert re.search(r'^OnFailure=plainbud-alert@%n\.service$', text, re.M)
    assert re.search(r'^ExecStart=/usr/bin/python3 ops/public_probe\.py$', text, re.M)
    assert re.search(r'^OnCalendar=\*:0/5:30$', tmr.read_text(encoding='utf-8'), re.M)
    install = (ROOT / 'ops' / 'install.sh').read_text(encoding='utf-8')
    assert 'plainbud-public-probe.service' in install and 'plainbud-public-probe.timer' in install
