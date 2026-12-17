"""Незалежний аудит безпеки 17.12.2026 (OWASP ASVS 5.0, Top 10:2021, RFC 9112): кожна виправлена знахідка має тут
відтворення з аудиту, що падає на коді до правки.
В2 — глибоко вкладений JSON: необроблений RecursionError (500 / обірване з'єднання) і сира адреса клієнта в stderr.
В3 — текст розмови асистента не йде стороньому сервісу без явного підтвердження власника; пошта маскується.
Д1 — потік невдалих підписів logistics/v1 обмежено (429 понад межу, кожна відмова в журналі); правильний підпис не обмежується.
Д3 — obs-fold, пробіл перед «:», NUL у заголовку — 400, а не тлумачення.
Д4 — текстові типи з charset=utf-8 і без gzip.
Д6 — launch.sh вписує секрет у env буквально (\\1, \\n у секреті — не шаблон заміни re)."""
import hashlib
import hmac
import io
import logging
import re
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from test_leads import srv  # noqa: F401
from test_geo_api import geo_dir  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def raw(port, request):
    with socket.create_connection(('127.0.0.1', port), timeout=10) as s:
        s.sendall(request)
        data = b''
        while chunk := s.recv(65536):
            data += chunk
    return data.split(b'\r\n', 1)[0]


@pytest.mark.parametrize('line', [
    b'Content-Type: multipart/form-data; boundary=z\r\n',  # дефект тіла, не заголовків (рецензія PR 278)
    b'Content-Type: multipart/mixed\r\n',
    'X-Name: Петро \u00e9\r\n'.encode('utf-8'),               # obs-text/UTF-8 у значенні
    b'X-Tab: a\tb\r\n', b'X-Empty:\r\n',
    b'CF-Connecting-IP: 203.0.113.9\r\nCF-Ray: 8a1b2c3d4e5f-KBP\r\nCDN-Loop: cloudflare\r\n',
])
def test_ordinary_header_fields_still_pass(server, line):
    port = int(server['base'].rsplit(':', 1)[1])
    got = raw(port, b'GET / HTTP/1.1\r\nHost: x\r\n' + line + b'Connection: close\r\n\r\n')
    assert got.endswith(b'200 OK'), (line, got)


@pytest.mark.parametrize('name,line', [
    ('obs-fold ховає Transfer-Encoding', b'X: a\r\n Transfer-Encoding: chunked\r\n'),
    ('пробіл перед двокрапкою', b'Transfer-Encoding : chunked\r\n'),
    ('NUL у значенні', b'X-Probe: a\x00b\r\n'),
])
def test_malformed_header_fields_are_refused_not_interpreted(server, name, line):
    port = int(server['base'].rsplit(':', 1)[1])
    assert raw(port, b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n').endswith(b'200 OK')
    got = raw(port, b'GET / HTTP/1.1\r\nHost: x\r\n' + line + b'Connection: close\r\n\r\n')
    assert b' 400 ' in got, (name, got)


def test_deeply_nested_json_is_a_clean_400_not_a_crash(server):
    port = int(server['base'].rsplit(':', 1)[1])
    body = b'[' * 24000
    got = raw(port, b'POST /api/assist HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: http://127.0.0.1:%d\r\n'
                    b'Content-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % (port, port, len(body)) + body)
    assert b' 400 ' in got, got


def test_a_crashing_request_logs_no_raw_client_address(caplog, capsys):
    import server.app as app
    srv_obj = object.__new__(app.Server)
    with caplog.at_level(logging.ERROR, logger='pbt'):
        try:
            raise RecursionError('probe')
        except RecursionError:
            srv_obj.handle_error(None, ('203.0.113.77', 51646))
    out = capsys.readouterr()
    assert '203.0.113.77' not in out.err + out.out + caplog.text
    assert 'RecursionError' in caplog.text                     # збій не проковтнуто — у журналі, без адреси


@pytest.mark.parametrize('path', ['/', '/karta/', '/js/site.js', '/css/site.css', '/robots.txt'])
def test_text_types_carry_charset_without_gzip(server, path):
    req = urllib.request.Request(server['base'] + path, headers={'Accept-Encoding': 'identity'})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.headers.get('Content-Encoding') is None
        assert r.headers['Content-Type'].endswith('; charset=utf-8'), r.headers['Content-Type']


def test_signature_guessing_is_throttled_and_a_valid_signature_is_not(srv, geo_dir):  # noqa: F811
    secret = 'test-logistics-secret'
    s = srv(GEO_DIR=geo_dir, LOGISTICS_SECRET=secret, RATE_SIGFAIL_10MIN='3', RATE_GEO_10MIN='10000')
    def call(sig):
        req = urllib.request.Request(s.base + '/api/v1/logistics/assess', b'{}', {'Content-Type': 'application/json',
                                     'X-PBT-Signature': sig}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    good = hmac.new(secret.encode(), b'{}', hashlib.sha256).hexdigest()
    assert [call(good) for _ in range(5)].count(401) == 0      # законний підпис квоти невдач не витрачає
    assert [call('0' * 64) for _ in range(5)] == [401, 401, 401, 429, 429]
    assert call(good) not in (401, 429)                         # чужі невдачі з тієї ж адреси не блокують справжній CRM


def test_assistant_needs_explicit_disclosure_and_masks_email(monkeypatch):
    import server.assistant as A
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key-not-used')
    monkeypatch.setenv('ASSIST_LLM', '1')
    monkeypatch.delenv('ASSIST_THIRD_PARTY_DISCLOSED', raising=False)
    called = []

    class Opener:                                              # будь-яке відкриття з'єднання назовні фіксується
        def open(self, req, timeout=None):
            called.append(req.full_url)
            raise OSError('мережа в тесті заборонена')
    monkeypatch.setattr(A.urllib.request, 'build_opener', lambda *a: Opener())
    monkeypatch.setattr(A, '_day', {'d': None, 'n': 0})
    turn = [{'role': 'user', 'text': 'Потрібен кран'}]
    assert A.llm_turn(turn, {}, date(2099, 1, 15)) is None
    assert called == []                                        # ключ є, підтвердження немає — запиту назовні немає
    monkeypatch.setenv('ASSIST_THIRD_PARTY_DISCLOSED', '1')    # контроль: з підтвердженням той самий виклик іде назовні
    assert A.llm_turn(turn, {}, date(2099, 1, 15)) is None and len(called) == 1
    masked = A.mask('Петро, пошта petro.k@gmail.com, тел 067 123 45 67, @petro_koval')
    assert 'petro' not in masked.lower() and '067' not in masked, masked


def test_launch_writes_secrets_into_env_literally(tmp_path):
    src = (ROOT / 'ops/deploy/launch.sh').read_text(encoding='utf-8')
    block = re.search(r"python3 - <<'PY'\n(.*?)\nPY", src, re.S).group(1)
    env, secrets = tmp_path / 'env', tmp_path / 'launch.secrets'
    env.write_text('LEAD_WEBHOOK_URL=\nLEAD_WEBHOOK_SECRET=\nLOGISTICS_SECRET=\n', encoding='utf-8')
    weird = {'LEAD_WEBHOOK_SECRET': r'ab\ncd\1ef', 'LOGISTICS_SECRET': r'x\g<0>y'}
    secrets.write_text(''.join(f'{k}={v}\n' for k, v in weird.items()), encoding='utf-8')
    code = block.replace('/etc/pbt-site/env', str(env)).replace('/etc/pbt-site/launch.secrets', str(secrets)) \
                .replace('$WEBHOOK', 'https://crm.example/api/v1/site/leads')
    run = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-400:]
    lines = dict(l.split('=', 1) for l in env.read_text(encoding='utf-8').splitlines() if '=' in l)
    for k, v in weird.items():
        assert lines[k] == v, (k, lines.get(k))
