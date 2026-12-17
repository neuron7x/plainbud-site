"""Процедура розгортання (ops/deploy): fail-closed без фактів власника, ідемпотентність, відкат, smoke, юніти.

Хост емулюється тимчасовим коренем (--root), підробним systemctl/systemd-run і справжнім git-джерелом із двома
комітами. Справжній systemd/Caddy на Ubuntu 24.04 — окремий прогін у контейнері (docs/DEPLOY_RUNBOOK.md, «Виміряно»).
"""
import ast
import configparser
import http.server
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / 'ops/deploy/deploy.py'
SMOKE = ROOT / 'ops/deploy/smoke.py'
SYSTEM = ROOT / 'ops/systemd/system'


class _Lazy:
    """Модуль завантажується в самому тесті: відсутній файл — збій твердження, а не помилка збирання."""

    def __init__(self, name, path):
        self._name, self._path, self._module = name, path, None

    def __getattr__(self, attr):
        assert self._path.is_file(), f'{self._path.relative_to(ROOT)} відсутній'
        if self._module is None:
            spec = importlib.util.spec_from_file_location(self._name, self._path)
            self._module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self._module)
        return getattr(self._module, attr)


def _exists(path):
    assert path.is_file(), f'{path.relative_to(ROOT)} відсутній'
    return path


deploy = _Lazy('pbt_deploy', DEPLOY)
GOOD = {'PBT_DOMAIN': 'synthetic-owner-site.com.ua', 'PBT_AUTHORIZED_SHA': 'a' * 40}


# ── факти власника ───────────────────────────────────────────
@pytest.mark.parametrize('domain', ['', 'example.com', 'www.example.org', 'site.test', 'pbt.localhost', 'your-domain.ua',
                                    'changeme.com.ua', '203.0.113.7', '[2001:db8::1]', 'Plainbud.ua', 'plainbud.ua.',
                                    'no_underscore.ua', 'single', 'a.123', '-lead.ua'])
def test_domain_refused(domain):
    assert deploy.check_facts({**GOOD, 'PBT_DOMAIN': domain})


@pytest.mark.parametrize('sha', ['', 'a' * 39, 'A' * 40, 'g' * 40, 'HEAD', 'main'])
def test_authorization_sha_refused(sha):
    assert deploy.check_facts({**GOOD, 'PBT_AUTHORIZED_SHA': sha})


def test_valid_facts_accepted_and_sha_must_match_authorization():
    assert deploy.check_facts(GOOD) == []
    assert deploy.check_facts(GOOD, 'a' * 40) == []
    assert deploy.check_facts(GOOD, 'b' * 40)
    assert deploy.check_facts({**GOOD, 'PBT_ACME_EMAIL': 'ops@example.com'})
    assert deploy.check_facts({**GOOD, 'PBT_ACME_EMAIL': 'not-an-email'})


def test_check_cli_refuses_with_exit_2_until_owner_supplies_facts(tmp_path):
    env_file = tmp_path / 'deploy.env'
    env_file.write_text('# порожньо: власник ще не дав фактів\n', encoding='utf-8')
    run = subprocess.run([sys.executable, str(DEPLOY), 'check'], env={**os.environ, 'PBT_DEPLOY_ENV': str(env_file)},
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 2
    assert 'B4' in run.stderr and 'D1' in run.stderr
    env_file.write_text(''.join(f'{k}={v}\n' for k, v in GOOD.items()), encoding='utf-8')
    run = subprocess.run([sys.executable, str(DEPLOY), 'check'], env={**os.environ, 'PBT_DEPLOY_ENV': str(env_file)},
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr


# ── Caddy: домен-змінна, TLS intermediate, жодного дубля заголовків застосунку ──
def _app_header_names():
    tree = ast.parse((ROOT / 'server/app.py').read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == 'SEC_HEADERS' for t in node.targets):
            return [k.value for k in node.value.keys]
    raise AssertionError('SEC_HEADERS not found')


def test_caddyfile_renders_domain_and_duplicates_no_application_header():
    template = _exists(ROOT / 'ops/deploy/Caddyfile.template').read_text(encoding='utf-8')
    with pytest.raises(deploy.Refusal):
        deploy.render_caddyfile(template, {})
    out = deploy.render_caddyfile(template, {**GOOD, 'PBT_ACME_EMAIL': 'ops@synthetic-owner-site.com.ua'})
    body = '\n'.join(line for line in out.splitlines() if not line.lstrip().startswith('#'))
    assert '@@' not in out and 'synthetic-owner-site.com.ua {' in body and 'email ops@synthetic-owner-site.com.ua' in body
    names = _app_header_names() + ['Strict-Transport-Security']
    assert len(names) >= 8
    for name in names:
        assert not re.search(rf'header(_down)?\s+[+]?{re.escape(name)}\b', body, re.I), name
    assert re.search(r'^\s*header -Server$', body, re.M) and 'header_down -Server' in body
    # аудит 10.12 (M3): відповіді самого Caddy (502/504/413) теж із базовими заголовками — лише «?», без перезапису застосунку
    for name in ('X-Content-Type-Options', 'X-Frame-Options', 'Referrer-Policy', 'Content-Security-Policy'):
        assert re.search(rf'^\s*header \?{name} ', body, re.M), name
    assert re.search(r'^\s*reverse_proxy 127\.0\.0\.1:4180 \{$', body, re.M)
    assert 'PORT=4180' in (ROOT / 'config/env.template').read_text(encoding='utf-8')
    assert re.search(r'^\s*protocols tls1\.2 tls1\.3$', body, re.M)
    mozilla_intermediate_tls12 = {   # ssl-config.mozilla.org guidelines 6.0, intermediate (OpenSSL → Go names)
        'TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256', 'TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256',
        'TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384', 'TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384',
        'TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256', 'TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256'}
    ciphers, = re.findall(r'^\s*ciphers (.+)$', body, re.M)
    assert set(ciphers.split()) == mozilla_intermediate_tls12
    assert 'log {' not in body, 'access log with client IPs needs the owner retention decision (B7)'
    assert 'email' not in deploy.render_caddyfile(template, GOOD).split('# Access log')[-1]


def test_www_redirect_is_rendered_only_on_request_and_keeps_path():
    template = _exists(ROOT / 'ops/deploy/Caddyfile.template').read_text(encoding='utf-8')
    plain = deploy.render_caddyfile(template, GOOD)
    assert 'www.' not in plain                                  # без запису www у DNS — без блоку (ACME не смикається)
    out = deploy.render_caddyfile(template, {**GOOD, 'PBT_WWW_REDIRECT': '1'})
    domain = GOOD['PBT_DOMAIN']
    assert f'www.{domain} {{\n\tredir https://{domain}{{uri}} permanent\n}}' in out
    assert out.count('reverse_proxy') == plain.count('reverse_proxy')   # www лише переадресовує, застосунок не обслуговує


# ── юніти системного менеджера ──────────────────────────────
def _service(name):
    parser = configparser.ConfigParser(strict=False, interpolation=None, delimiters=('=',))
    parser.optionxform = str
    parser.read(SYSTEM / name, encoding='utf-8')
    return parser


def test_unit_set_matches_deploy_and_shares_one_identity():
    assert sorted(p.name for p in SYSTEM.iterdir()) == sorted(deploy.UNITS)
    for name in ('pbt-site.service', 'pbt-site-backup.service', 'pbt-site-retention.service', 'pbt-site-health.service'):
        svc = _service(name)['Service']
        assert (svc['DynamicUser'], svc['User'], svc['Group']) == ('yes', 'pbt-site', 'pbt-site'), name
        assert svc['WorkingDirectory'] == '/opt/pbt-site/current', name
        assert svc['CapabilityBoundingSet'] == '' and svc['NoNewPrivileges'] == 'yes', name
    for name in ('pbt-site.service', 'pbt-site-backup.service', 'pbt-site-retention.service'):
        svc = _service(name)['Service']
        assert svc['StateDirectory'] == 'pbt-site' and svc['EnvironmentFile'] == '-/etc/pbt-site/env', name
    assert _service('pbt-site-retention.service')['Service']['ExecStart'].endswith('ops/retention.py --apply')
    assert _service('pbt-site-backup.service')['Service']['ExecStart'].endswith('ops/backup.py')
    assert _service('pbt-site-health.service')['Unit']['OnFailure'] == 'pbt-site-restart.service pbt-site-alert@restart.service'
    for timer in deploy.TIMERS:
        assert _service(timer)['Timer'].get('OnCalendar') or _service(timer)['Timer'].get('OnUnitActiveSec'), timer
        assert (SYSTEM / timer.replace('.timer', '.service')).is_file()
    assert re.search(r'^LEAD_RETENTION_DAYS=30$', (ROOT / 'config/env.template').read_text(encoding='utf-8'), re.M)   # 17.12: не більше місяця


def test_systemd_analyze_security_exposure_at_most_2():
    analyze = shutil.which('systemd-analyze')
    assert analyze, 'systemd-analyze is required (Ubuntu 24.04: systemd 255)'
    for unit in sorted(SYSTEM.glob('*.service')):
        run = subprocess.run([analyze, 'security', '--offline=true', '--no-pager', str(unit)],
                             capture_output=True, text=True, timeout=60)
        level = re.search(r'Overall exposure level for \S+: ([0-9.]+)', run.stdout)
        assert level, run.stdout + run.stderr
        assert float(level.group(1)) <= 2.0, f'{unit.name}: {level.group(1)}'


def test_logrotate_config_parses(tmp_path):
    logrotate = shutil.which('logrotate') or '/usr/sbin/logrotate'
    assert Path(logrotate).exists(), 'logrotate is required'
    source = _exists(ROOT / 'ops/deploy/logrotate.pbt-site').read_text(encoding='utf-8')
    target = '/var/lib/private/pbt-site/server.log'   # DynamicUser StateDirectory=pbt-site, PBT_DATA_DIR in the unit
    assert target + ' {' in source and 'copytruncate' in source and 'delaycompress' in source
    (tmp_path / 'server.log').write_text('x\n', encoding='utf-8')
    config = tmp_path / 'logrotate.conf'
    config.write_text(source.replace(target, str(tmp_path / 'server.log')), encoding='utf-8')
    config.chmod(0o644)
    run = subprocess.run([logrotate, '--debug', '--state', str(tmp_path / 'state'), str(config)],
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0 and 'error' not in run.stderr.lower(), run.stderr


# ── емульований хост: install → повтор → оновлення → відкат → збій з автовідкатом ──
class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        raw = b'{"ok": true}'
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_host(tmp_path):
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    root = tmp_path / 'root'
    (root / 'etc').mkdir(parents=True)
    (root / 'etc/os-release').write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding='utf-8')
    for binary in ('usr/bin/python3', 'usr/bin/caddy', 'usr/sbin/logrotate'):
        (root / binary).parent.mkdir(parents=True, exist_ok=True)
        (root / binary).write_text('', encoding='utf-8')
    calls = tmp_path / 'calls.log'
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    # ctl-fails / ctl-hangs: «<sha> <точні аргументи>» — systemctl з цими аргументами падає або висне, поки активний цей реліз
    (bin_dir / 'systemctl').write_text(
        f'#!/bin/sh\necho "systemctl $*" >> {calls}\n'
        f'cur="$(basename "$(readlink {root}/opt/pbt-site/current 2>/dev/null)")"\n'
        f'if [ -e {tmp_path}/ctl-fails ]; then read fsha fargs < {tmp_path}/ctl-fails; '
        'if [ "$cur" = "$fsha" ] && [ "$*" = "$fargs" ]; then echo "unit failed" >&2; exit 1; fi; fi\n'
        f'if [ -e {tmp_path}/ctl-hangs ]; then read hsha hargs < {tmp_path}/ctl-hangs; '
        'if [ "$cur" = "$hsha" ] && [ "$*" = "$hargs" ]; then exec sleep 60; fi; fi\n'
        'exit 0\n', encoding='utf-8')
    (bin_dir / 'systemd-run').write_text(
        f'#!/bin/sh\necho "systemd-run $*" >> {calls}\n'
        f'if [ -e {tmp_path}/smoke-fails ] && [ "$(basename "$(readlink {root}/opt/pbt-site/current)")" = '
        f'"$(cat {tmp_path}/smoke-fails)" ]; then echo \'{{"smoke": "FAIL"}}\'; exit 1; fi\n'
        'echo \'{"smoke": "PASS"}\'\n', encoding='utf-8')
    for tool in ('systemctl', 'systemd-run'):
        (bin_dir / tool).chmod(0o755)
    source = tmp_path / 'source'
    for rel in ['config/env.template', *(f'ops/systemd/system/{p.name}' for p in SYSTEM.iterdir()),
                'ops/deploy/Caddyfile.template', 'ops/deploy/logrotate.pbt-site', 'ops/deploy/journald-pbt-site.conf',
                'ops/deploy/smoke.py']:
        if not (ROOT / rel).is_file():   # на базі — тест упаде твердженням _exists(DEPLOY), не в підготовці
            continue
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, source / rel)
    git = ['git', '-C', str(source), '-c', 'user.name=t', '-c', 'user.email=t@t.invalid', '-c', 'commit.gpgsign=false']
    subprocess.run(['git', 'init', '-q', str(source)], check=True)
    shas = []
    for n in range(3):
        (source / 'release.txt').write_text(f'release {n}\n', encoding='utf-8')
        subprocess.run([*git, 'add', '-A'], check=True)
        subprocess.run([*git, 'commit', '-q', '-m', f'r{n}'], check=True)
        shas.append(subprocess.run([*git, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip())
    facts = tmp_path / 'deploy.env'

    def run(*args, authorized=None):
        facts.write_text(f'PBT_DOMAIN={GOOD["PBT_DOMAIN"]}\nPBT_REPO_URL={source}\n'
                         f'PBT_AUTHORIZED_SHA={authorized or ""}\n', encoding='utf-8')
        calls.write_text('', encoding='utf-8')
        out = subprocess.run([sys.executable, str(DEPLOY), '--root', str(root), '--systemctl', str(bin_dir / 'systemctl'),
                              '--systemd-run', str(bin_dir / 'systemd-run'), '--health-wait', '2',
                              '--health-url', f'http://127.0.0.1:{srv.server_port}/api/health', *args],
                             env={**os.environ, 'PBT_DEPLOY_ENV': str(facts)}, capture_output=True, text=True, timeout=120)
        return out, calls.read_text(encoding='utf-8')

    yield {'root': root, 'run': run, 'shas': shas, 'tmp': tmp_path}
    srv.shutdown()



class _Sick(_Health):
    def do_GET(self):
        raw = b'{"ok": false}'
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.mark.parametrize('handler,ok', [(_Health, True), (_Sick, False)], ids=['ok_true', 'ok_false'])
def test_health_needs_ok_true_not_just_status_200(tmp_path, handler, ok):
    """Сервер, що відповідає 200, але сам звітує ok:false (база недоступна), — нездоровий: інакше реліз лишається наживо."""
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        host = deploy.Host(tmp_path, health_url=f'http://127.0.0.1:{srv.server_port}/api/health', health_wait=0)
        assert host.healthy() is ok
    finally:
        srv.shutdown()


def test_a_rollback_over_budget_is_reported_slow_and_fails(tmp_path, monkeypatch, capsys):
    """Ціль відновлення ≤ 300 с — частина контракту відкату: перевищення мусить бути видно кодом виходу, а не лише числом."""
    (tmp_path / 'etc').mkdir()
    (tmp_path / 'etc/os-release').write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding='utf-8')
    for binary in ('usr/bin/python3', 'usr/bin/caddy', 'usr/sbin/logrotate'):
        (tmp_path / binary).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / binary).write_text('', encoding='utf-8')
    host, sha = deploy.Host(tmp_path, log=lambda *a: None), 'a' * 40
    (host.releases / sha).mkdir(parents=True)
    (host.releases / sha / '.release-sha').write_text(sha + '\n', encoding='ascii')
    host.record(sha=sha, action='install', result='ok', previous=None)
    monkeypatch.setattr(host, 'activate', lambda *a: (True, None, True))
    assert deploy.cmd_rollback(host, GOOD, sha) == 0 and 'rollback OK' in capsys.readouterr().out
    monkeypatch.setitem(deploy.cmd_rollback.__globals__, 'ROLLBACK_BUDGET_S', -1)   # будь-який відкат — довший за бюджет
    assert deploy.cmd_rollback(host, GOOD, sha) == 1 and 'rollback SLOW' in capsys.readouterr().out

def _current(root):
    return Path(os.readlink(root / 'opt/pbt-site/current')).name


def test_install_is_idempotent_then_upgrade_and_rollback(fake_host):
    _exists(DEPLOY)
    root, run, (a, b, c) = fake_host['root'], fake_host['run'], fake_host['shas']
    out, calls = run('install', '--sha', a, authorized=b)
    assert out.returncode == 2 and 'D1' in out.stderr and not (root / 'opt').exists()

    out, calls = run('install', '--sha', a, authorized=a)
    assert out.returncode == 0, out.stderr
    assert _current(root) == a and (root / 'opt/pbt-site/releases' / a / 'release.txt').read_text() == 'release 0\n'
    assert 'systemctl restart pbt-site.service' in calls and 'systemctl daemon-reload' in calls
    assert '--lead' in calls and 'User=pbt-site' in calls
    caddy = (root / 'etc/caddy/Caddyfile').read_text(encoding='utf-8')
    assert GOOD['PBT_DOMAIN'] + ' {' in caddy
    assert (root / 'etc/pbt-site/env').stat().st_mode & 0o777 == 0o600

    env = root / 'etc/pbt-site/env'
    env.write_text(env.read_text(encoding='utf-8') + 'OWNER_MARKER=kept\n', encoding='utf-8')
    before = deploy.tree_digest(root)
    out, calls = run('install', '--sha', a, authorized=a)
    assert out.returncode == 0 and 'без змін' in out.stdout, out.stderr
    assert deploy.tree_digest(root) == before, 'a repeated deploy over the same state must write nothing'
    assert 'restart' not in calls and 'daemon-reload' not in calls and 'systemd-run' not in calls

    out, calls = run('install', '--sha', b, authorized=b)
    assert out.returncode == 0, out.stderr
    assert _current(root) == b and 'systemctl start pbt-site-backup.service' in calls
    assert 'OWNER_MARKER=kept' in env.read_text(encoding='utf-8'), 'owner secrets file is never overwritten'

    out, calls = run('rollback')
    assert out.returncode == 0, out.stderr
    assert _current(root) == a and re.search(r'rollback OK: \w+ → \w+ за [0-9.]+ с', out.stdout)
    assert 'systemctl restart pbt-site.service' in calls

    (fake_host['tmp'] / 'smoke-fails').write_text(c, encoding='utf-8')
    out, calls = run('install', '--sha', c, authorized=c)
    assert out.returncode != 0 and 'автоматичний відкат' in out.stderr
    assert _current(root) == a, 'a failed smoke must leave the previous release active'
    history = [json.loads(x) for x in (root / 'var/lib/pbt-site-deploy/history.jsonl').read_text().splitlines()]
    assert [(h['sha'], h['action'], h['result']) for h in history[-2:]] == [(c, 'install', 'fail'), (a, 'rollback', 'ok')]

    out, _ = run('rollback', '--to', c)
    assert out.returncode == 2 and 'не був успішно розгорнутий' in out.stderr


def _history(root):
    return [(h['sha'], h['action'], h['result']) for h in
            map(json.loads, (root / 'var/lib/pbt-site-deploy/history.jsonl').read_text(encoding='utf-8').splitlines())]


def test_a_failed_activation_step_after_the_switch_rolls_back_like_a_failed_smoke(fake_host):
    """Крок systemctl, що впав уже після перемикання symlink, лишав хост на неперевіреному релізі без відкату й без
    запису в журналі: автовідкат діяв лише для непройденого health/smoke."""
    _exists(DEPLOY)
    root, run, (a, b, _) = fake_host['root'], fake_host['run'], fake_host['shas']
    assert run('install', '--sha', a, authorized=a)[0].returncode == 0
    (fake_host['tmp'] / 'ctl-fails').write_text(f'{b} restart pbt-site.service\n', encoding='utf-8')
    out, calls = run('install', '--sha', b, authorized=b)
    assert out.returncode == 1 and 'автоматичний відкат' in out.stderr, (out.returncode, out.stderr)
    assert 'restart pbt-site.service → код 1: unit failed' in out.stderr and 'Traceback' not in out.stderr
    assert _current(root) == a and _history(root)[-2:] == [(b, 'install', 'fail'), (a, 'rollback', 'ok')]


def test_a_hung_step_is_a_bounded_failure_with_rollback_not_a_traceback(fake_host):
    """CI 11.12.2026 (run 48867006455): systemctl завис на 600 с, deploy.py упав трасуванням TimeoutExpired і нічого не відкотив."""
    _exists(DEPLOY)
    root, run, (a, b, _) = fake_host['root'], fake_host['run'], fake_host['shas']
    assert run('install', '--sha', a, authorized=a)[0].returncode == 0
    (fake_host['tmp'] / 'ctl-hangs').write_text(f'{b} restart pbt-site.service\n', encoding='utf-8')
    out, _ = run('--step-timeout', '2', 'install', '--sha', b, authorized=b)
    assert out.returncode == 1 and 'автоматичний відкат' in out.stderr, (out.returncode, out.stderr)
    assert 'код 124: не завершився за 2 с' in out.stderr and 'Traceback' not in out.stderr
    assert _current(root) == a and _history(root)[-2:] == [(b, 'install', 'fail'), (a, 'rollback', 'ok')]


def test_a_hung_caddy_reload_falls_back_to_restart_and_the_deploy_completes(fake_host):
    """Reload Caddy, що завис, не валить розгортання: перезапуск застосовує ту саму конфігурацію; далі health і smoke."""
    _exists(DEPLOY)
    root, run, (a, _, _) = fake_host['root'], fake_host['run'], fake_host['shas']
    (fake_host['tmp'] / 'ctl-hangs').write_text(f'{a} reload-or-restart caddy.service\n', encoding='utf-8')
    out, calls = run('--step-timeout', '2', 'install', '--sha', a, authorized=a)
    assert out.returncode == 0, (out.returncode, out.stderr)
    assert 'caddy: reload не вдався (не завершився за 2 с) — перезапуск' in out.stdout
    order = [line for line in calls.splitlines() if 'caddy.service' in line]
    assert order == ['systemctl enable --quiet caddy.service', 'systemctl reload-or-restart caddy.service',
                     'systemctl kill --signal=SIGKILL caddy.service', 'systemctl restart caddy.service']
    assert _current(root) == a and _history(root)[-1] == (a, 'install', 'ok')
    (fake_host['tmp'] / 'ctl-fails').write_text(f'{a} restart caddy.service\n', encoding='utf-8')     # не вдався й перезапуск
    (root / 'etc/caddy/Caddyfile').write_text('застаріла конфігурація\n', encoding='utf-8')
    out, _ = run('--step-timeout', '2', 'install', '--sha', a, authorized=a)
    assert out.returncode == 1 and 'restart caddy.service → код 1: unit failed' in out.stderr and 'Traceback' not in out.stderr


def test_install_refuses_off_ubuntu_2404(fake_host):
    _exists(DEPLOY)
    (fake_host['root'] / 'etc/os-release').write_text('ID=debian\nVERSION_ID="12"\n', encoding='utf-8')
    a = fake_host['shas'][0]
    out, _ = fake_host['run']('install', '--sha', a, authorized=a)
    assert out.returncode == 2 and 'Ubuntu 24.04' in out.stderr


# ── smoke ────────────────────────────────────────────────────
def test_smoke_passes_against_real_server_and_leaves_no_lead(server):
    import sqlite3
    with sqlite3.connect(server['db']) as c:
        before = c.execute('SELECT count(*) FROM leads').fetchone()[0]
    env = {k: v for k, v in os.environ.items() if k not in ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID', 'LEAD_WEBHOOK_URL')}
    run = subprocess.run([sys.executable, str(_exists(SMOKE)), '--base-url', server['base'], '--lead', '--db', str(server['db'])],
                         env=env, capture_output=True, text=True, timeout=60)
    report = json.loads(run.stdout)
    assert run.returncode == 0, report
    assert set(report['checks']) == {'health', 'home', 'hsts', 'seo', 'intake', 'lead'}
    assert 'stored=yes' in report['checks']['lead']['detail']
    with sqlite3.connect(server['db']) as c:
        assert c.execute('SELECT count(*) FROM leads').fetchone()[0] == before


def test_smoke_refuses_lead_when_a_delivery_channel_is_configured(server):
    env = {**os.environ, 'LEAD_WEBHOOK_URL': 'https://receiver.invalid/hook'}
    run = subprocess.run([sys.executable, str(_exists(SMOKE)), '--base-url', server['base'], '--lead', '--db', str(server['db'])],
                         env=env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 1 and 'REFUSED' in json.loads(run.stdout)['checks']['lead']['detail']


def _serve(routes):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = routes.get(self.path.split('?')[0], (404, [], b''))
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            status, headers, body = routes.get('POST ' + self.path.split('?')[0], (404, [], b''))
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


INTAKE_OK = (422, [], b'{"ok": false, "error": "validation", "fields": {"contact": "required"}}')
GOOD_HTML = [('Content-Type', 'text/html'), ('Content-Security-Policy', "default-src 'self'"),
             ('X-Content-Type-Options', 'nosniff'), ('Strict-Transport-Security', 'max-age=63072000')]


@pytest.mark.parametrize('name,routes,failing', [
    ('baseline', {}, set()),
    ('no_csp', {'/': (200, [h for h in GOOD_HTML if h[0] != 'Content-Security-Policy'], b'<html>')}, {'home'}),
    ('duplicate_csp', {'/': (200, GOOD_HTML + [('Content-Security-Policy', "default-src 'self'")], b'<html>')}, {'home'}),
    ('short_hsts', {'/': (200, [h for h in GOOD_HTML if h[0] != 'Strict-Transport-Security']
                          + [('Strict-Transport-Security', 'max-age=15552000')], b'<html>')}, {'hsts'}),
    ('health_503', {'/api/health': (503, [], b'{"ok": false}')}, {'health'}),
    ('robots_invents_domain', {'/robots.txt': (200, [], b'Sitemap: https://guess.example/sitemap.xml')}, {'seo'}),
    # аудит 13.12, О4: зламаний прийом заявок мусить червонити smoke
    ('intake_500', {'POST /api/lead': (500, [], b'{"ok": false}')}, {'intake'}),
    ('intake_accepts_empty_form', {'POST /api/lead': (201, [], b'{"ok": true, "ref": "PBT-000001"}')}, {'intake'}),
    ('intake_without_fields', {'POST /api/lead': (422, [], b'{"ok": false, "error": "validation"}')}, {'intake'}),
])
def test_smoke_reddens_on_each_broken_property(name, routes, failing, tmp_path):
    base_routes = {'/': (200, GOOD_HTML, b'<html>'), '/api/health': (200, [], b'{"ok": true}'), 'POST /api/lead': INTAKE_OK}
    srv = _serve({**base_routes, **routes})
    business = tmp_path / 'business.json'
    business.write_text('{"url": null}', encoding='utf-8')
    try:
        run = subprocess.run([sys.executable, str(_exists(SMOKE)), '--base-url', f'http://127.0.0.1:{srv.server_port}',
                              '--business', str(business)], capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    report = json.loads(run.stdout)
    assert {k for k, v in report['checks'].items() if not v['ok']} == failing, report
    assert run.returncode == (1 if failing else 0)


def test_smoke_requires_robots_and_sitemap_once_a_domain_is_set(tmp_path):
    url = 'https://synthetic-owner-site.com.ua'
    good = {'/': (200, GOOD_HTML, b'<html>'), '/api/health': (200, [], b'{"ok": true}'), 'POST /api/lead': INTAKE_OK,
            '/robots.txt': (200, [], f'Sitemap: {url}/sitemap.xml\n'.encode()),
            '/sitemap.xml': (200, [], f'<urlset><url><loc>{url}/</loc></url></urlset>'.encode())}
    business = tmp_path / 'business.json'
    business.write_text(json.dumps({'url': url}), encoding='utf-8')
    for routes, expected in ((good, 0), ({k: v for k, v in good.items() if k != '/sitemap.xml'}, 1)):
        srv = _serve(routes)
        try:
            run = subprocess.run([sys.executable, str(_exists(SMOKE)), '--base-url', f'http://127.0.0.1:{srv.server_port}',
                                  '--business', str(business)], capture_output=True, text=True, timeout=60)
        finally:
            srv.shutdown()
        assert run.returncode == expected, run.stdout


def test_e2e_names_the_owner_of_the_web_ports_before_install_and_on_failure():
    """Прогін 48965509842 (deploy-e2e): Caddy не зміг зайняти :443 — «bind: address already in use» — і при reload, і при
    старті, а журнал не казав, хто тримав порт: причину нестабільності не було з чого діагностувати. Тепер прогін друкує
    слухачів 80/443 до першого розгортання і повний перелік слухачів та процеси caddy в кроці діагностики збою."""
    flow = (ROOT / '.github/workflows/deploy-e2e.yml').read_text(encoding='utf-8')
    before, failure = flow.split('- name: Diagnostics on failure')
    assert "ss -ltnpH '( sport = :80 or sport = :443 )' || true" in before.split('- name: install SHA1 (first deploy)')[0]
    assert 'if: failure()' in failure
    for probe in ('sudo ss -ltnp || true', 'pgrep -a caddy || true', 'systemctl status caddy.service --no-pager -l || true'):
        assert probe in failure, probe


def test_the_server_unit_set_carries_the_map_engine_with_the_site_identity_and_the_installer_paths():
    """Аудит 12.12 (Т1): на сервері під системним менеджером рушія карти не було — ні юніта, ні шляху встановлення
    даних, тож /karta/ відповідала б 503. Юніт рушія — у наборі розгортання, з ідентичністю й каталогом стану сайту;
    інсталятор геоданих у режимі --system пише саме туди й не потребує gh."""
    import ops.geo.install as geo_install
    assert 'plainbud-geo.service' in deploy.UNITS and hasattr(geo_install, 'SYSTEM_DIR')
    unit = _service('plainbud-geo.service')
    svc = unit['Service']
    assert (svc['DynamicUser'], svc['User'], svc['Group'], svc['StateDirectory']) == ('yes', 'pbt-site', 'pbt-site', 'pbt-site')
    assert svc['WorkingDirectory'] == '/opt/pbt-site/current' and svc['Type'] == 'notify' and svc['WatchdogSec'] == '90'
    data = str(geo_install.SYSTEM_DIR)
    assert data == '/var/lib/pbt-site/geo'
    assert unit['Unit']['ConditionPathExists'] == f'{data}/valhalla_tiles.tar'
    assert svc['ExecStart'] == f'{data}/venv/bin/python ops/geo/engine.py --tiles {data}/valhalla_tiles.tar --parallel 2'
    assert svc['IPAddressDeny'] == 'any' and svc['IPAddressAllow'] == 'localhost'
    assert 'PBT_DATA_DIR=%S/pbt-site' in (SYSTEM / 'pbt-site.service').read_text(encoding='utf-8')   # сайт читає <стан>/geo
    assert geo_install.restart_command(True) == ['systemctl', 'restart', 'plainbud-geo.service']
    assert geo_install.restart_command(False) == ['systemctl', '--user', 'try-restart', 'plainbud-geo.service']
    source = (ROOT / 'ops/deploy/deploy.py').read_text(encoding='utf-8')
    assert "'enable', '--quiet', 'pbt-site.service', 'plainbud-geo.service'" in source


def test_smoke_intake_with_a_database_reddens_when_a_refused_form_is_still_stored(tmp_path):
    """Рецензія PR 172: сервер відповідає правильним 422, але встигає записати рядок — з --db smoke це бачить."""
    import sqlite3
    db_path = tmp_path / 'leads.db'
    with sqlite3.connect(db_path) as c:
        c.execute('CREATE TABLE leads (id INTEGER PRIMARY KEY, type TEXT)')

    class Leaky(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            with sqlite3.connect(db_path) as c:
                c.execute("INSERT INTO leads(type) VALUES ('other')")       # регресія: спершу записати, потім відмовити
            body = INTAKE_OK[2]
            self.send_response(422); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Leaky)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import inspect
    check = getattr(_smoke_module(), 'check_intake', None)
    assert check is not None and 'db_path' in inspect.signature(check).parameters, 'intake не вміє судити базу'
    try:
        ok, detail = check(f'http://127.0.0.1:{srv.server_port}', db_path)
    finally:
        srv.shutdown()
    assert ok is False and 'leads 0→1' in detail, detail


def _smoke_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location('smoke_for_test', _exists(SMOKE))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def test_caddy_can_be_pinned_to_one_address_when_443_is_held_elsewhere():
    """CI 13–14.12: раннер GitHub тримає 127.0.0.2:443 (outbound-proxy), і Caddy на всіх інтерфейсах падав
    «bind: address already in use». Факт PBT_CADDY_BIND (лише IP) → default_bind; без нього — як і було."""
    template = (ROOT / 'ops' / 'deploy' / 'Caddyfile.template').read_text(encoding='utf-8')
    pinned = deploy.render_caddyfile(template, {**GOOD, 'PBT_CADDY_BIND': '127.0.0.1'})
    assert '\tdefault_bind 127.0.0.1\n' in pinned, pinned[:400]
    both = deploy.render_caddyfile(template, {**GOOD, 'PBT_CADDY_BIND': '127.0.0.1', 'PBT_ACME_EMAIL': 'ops@synthetic-owner-site.com.ua'})
    assert '{\n\temail ops@synthetic-owner-site.com.ua\n\tdefault_bind 127.0.0.1\n}\n' in both
    assert 'default_bind' not in deploy.render_caddyfile(template, GOOD)                 # власник без факту — без змін
    for bad in ('localhost', '127.0.0.1 :443', '0.0.0.0\n\tadmin off', 'x'):
        assert deploy.check_facts({**GOOD, 'PBT_CADDY_BIND': bad}), bad              # лише IP: без ін'єкції в Caddyfile
    workflow = (ROOT / '.github' / 'workflows' / 'deploy-e2e.yml').read_text(encoding='utf-8')
    assert 'PBT_CADDY_BIND=127.0.0.1' in workflow
