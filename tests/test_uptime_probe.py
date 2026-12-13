"""Зовнішня проба доступності (ops/uptime_probe.py, .github/workflows/uptime.yml): збій → одне issue, повтор → коментар у ньому,
відновлення → закриття; адреса сайту не потрапляє ні в журнал, ні в issue; без секрету — вимкнено."""
import importlib.util
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _probe_module():
    spec = importlib.util.spec_from_file_location('uptime_probe', ROOT / 'ops' / 'uptime_probe.py')
    assert spec is not None and (ROOT / 'ops' / 'uptime_probe.py').exists(), 'ops/uptime_probe.py відсутній'
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def _serve(handler):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_port}'


def site(health=200, ok=True, home=200, health_body=None):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = json.dumps({'ok': ok} if health_body is None else health_body).encode()
            status, ctype, body = ((health, 'application/json', payload) if self.path == '/api/health'
                                   else (home, 'text/html; charset=utf-8', b'<html>'))
            self.send_response(status); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
            self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass
    return _serve(H)


class FakeGitHub:
    """Як справжній GitHub: issue з міткою, якої в репозиторії немає, — 422 (рецензія PR 173)."""

    def __init__(self):
        self.issues, self.calls, self.labels = {}, [], set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def _reply(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)

            def _body(self):
                n = int(self.headers.get('Content-Length') or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_GET(self):
                outer.calls.append(('GET', self.path, None))
                self._reply(200, [i for i in outer.issues.values() if i['state'] == 'open' and 'uptime' in i['labels']])

            def do_POST(self):
                body = self._body(); outer.calls.append(('POST', self.path, body))
                if self.path.endswith('/labels'):
                    if body['name'] in outer.labels:
                        return self._reply(422, {'message': 'Validation Failed', 'errors': [{'code': 'already_exists'}]})
                    outer.labels.add(body['name']); return self._reply(201, {'name': body['name']})
                if self.path.endswith('/issues'):
                    if not set(body.get('labels', [])) <= outer.labels:
                        return self._reply(422, {'message': 'Validation Failed'})
                    n = len(outer.issues) + 1
                    outer.issues[n] = {'number': n, 'state': 'open', 'labels': body['labels'], 'title': body['title'], 'body': body['body'], 'comments': []}
                    return self._reply(201, outer.issues[n])
                n = int(self.path.split('/')[-2]); outer.issues[n]['comments'].append(body['body'])
                self._reply(201, {})

            def do_PATCH(self):
                body = self._body(); outer.calls.append(('PATCH', self.path, body))
                outer.issues[int(self.path.split('/')[-1])]['state'] = body['state']
                self._reply(200, {})

            def log_message(self, *a):
                pass
        self.srv, self.url = _serve(H)


def test_probe_sees_up_and_each_kind_of_down_with_retries_and_no_address_in_the_detail():
    m = _probe_module()
    waits = []
    for kwargs, up in (({}, True), ({'health': 503}, False), ({'ok': False}, False), ({'home': 502}, False),
                       ({'health_body': []}, False), ({'health_body': None, 'ok': 'yes'}, False)):   # рецензія PR 185: не-об'єкт — збій, не виняток
        srv, url = site(**kwargs)
        try:
            ok, detail = m.probe(url, tries=3, wait=7, timeout=3, sleep=waits.append)
        finally:
            srv.shutdown()
        assert ok is up, (kwargs, detail)
        assert '127.0.0.1' not in detail
    assert waits == [7, 7] * 5                                     # п'ять збоїв × дві паузи між трьома спробами
    ok, detail = m.probe('http://127.0.0.1:9', tries=1, timeout=1)   # нікого немає — збій з назвою помилки, не виняток
    assert ok is False and 'Error' in detail


def test_down_opens_one_issue_then_comments_then_recovery_closes_it():
    m = _probe_module()
    gh = FakeGitHub()
    try:
        assert m.report(gh.url, 'o/r', 't', False, 'спроба 3: health 503', 'T1') == 'opened'
        assert m.report(gh.url, 'o/r', 't', False, 'спроба 3: health 503', 'T2') == 'commented'
        assert len(gh.issues) == 1 and gh.issues[1]['labels'] == ['uptime'] and 'T2' in gh.issues[1]['comments'][0]
        assert m.report(gh.url, 'o/r', 't', True, 'спроба 1: health 200', 'T3') == 'closed'
        assert gh.issues[1]['state'] == 'closed' and 'Відновлено T3' in gh.issues[1]['comments'][-1]
        assert m.report(gh.url, 'o/r', 't', True, 'ok', 'T4') == 'none'           # усе добре й issue немає — тиша
        assert m.report(gh.url, 'o/r', 't', False, 'x', 'T5') == 'opened' and len(gh.issues) == 2   # мітка вже є — 422 на мітку не заважає
        assert gh.labels == {'uptime'}
    finally:
        gh.srv.shutdown()


def test_main_is_off_without_the_secret_refuses_plain_http_and_never_prints_the_address(monkeypatch):
    m = _probe_module()
    out = io.StringIO()
    assert m.main({}, out) == 0 and 'вимкнена' in out.getvalue()
    assert m.main({'UPTIME_URL': 'http://insecure.example'}, io.StringIO()) == 2
    gh = FakeGitHub()
    secret = 'https://secret-host.example:10000'
    monkeypatch.setattr(m, 'probe', lambda base: (False, 'спроба 3: ConnectionRefusedError'))
    try:
        out = io.StringIO()
        code = m.main({'UPTIME_URL': secret, 'GITHUB_TOKEN': 't', 'GITHUB_REPOSITORY': 'o/r', 'GITHUB_API_URL': gh.url}, out)
    finally:
        gh.srv.shutdown()
    assert code == 1 and 'DOWN' in out.getvalue() and 'issue: opened' in out.getvalue()
    leaked = [c for c in gh.calls if 'secret-host' in json.dumps(c, ensure_ascii=False)]
    assert 'secret-host' not in out.getvalue() and not leaked


def test_the_workflow_reads_the_address_only_from_the_secret_and_may_only_write_issues():
    path = ROOT / '.github' / 'workflows' / 'uptime.yml'
    assert path.exists(), '.github/workflows/uptime.yml відсутній'
    wf = path.read_text(encoding='utf-8')
    assert 'UPTIME_URL: ${{ secrets.UPTIME_URL }}' in wf and 'python3 -I ops/uptime_probe.py' in wf
    assert 'permissions:\n  contents: read\n  issues: write\n' in wf
    assert 'persist-credentials: false' in wf and 'ts.net' not in wf
