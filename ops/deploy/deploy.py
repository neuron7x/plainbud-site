#!/usr/bin/env python3
"""Розгортання сайту на чистий Ubuntu 24.04 LTS під системним менеджером (R3) і Caddy з ACME (B4). Ідемпотентно.

    deploy.py check                       факти власника є і валідні? (0 — так, 2 — ні; список чого бракує)
    deploy.py bootstrap                   apt: python3, caddy, logrotate, sqlite3, git (один раз на хост)
    deploy.py install --sha <40 hex>      отримати SHA, активувати, health, smoke; збій → автоматичний відкат
    deploy.py rollback [--to <40 hex>]    повернути попередній (або названий) успішний реліз, ціль ≤ 300 с
    deploy.py status                      поточний і попередній реліз з журналу
    deploy.py follow                      автодеплой (таймер pbt-site-autodeploy, 5 хв): origin/main, лише коли ВСІ
                                          обов'язкові перевірки CI зелені (ті самі ворота, що ops/local_autodeploy.py);
                                          вмикає власник рядком PBT_AUTODEPLOY=green-main (постійний дозвіл D1)

Факти власника — /etc/pbt-site/deploy.env (KEY=VALUE, без shell-розкриття; не в репозиторії):
    PBT_DOMAIN          домен сайту (B4). Порожній/зарезервований/IP → відмова.
    PBT_AUTHORIZED_SHA  SHA, який власник дозволив розгорнути (D1). install --sha мусить збігтися.
    PBT_ACME_EMAIL      необов'язково: адреса для ACME-акаунта.
    PBT_REPO_URL        необов'язково: джерело (типово канонічний репозиторій).
    PBT_WWW_REDIRECT    необов'язково: 1 — www.<домен> постійно переадресовується на <домен> (потрібен DNS-запис www).
    PBT_AUTODEPLOY      необов'язково: green-main — постійний дозвіл D1 на кожен SHA main із зеленим CI (follow).
Секрети каналу доставки — /etc/pbt-site/env (шаблон config/env.template); цей інструмент їх лише створює
порожніми, якщо файла немає, і ніколи не перезаписує.

Розкладка: /opt/pbt-site/releases/<sha> (лише читання), /opt/pbt-site/current → releases/<sha> (атомарна заміна
symlink), /opt/pbt-site/repo.git (дзеркало), /var/lib/pbt-site-deploy/history.jsonl (журнал активацій).
Повтор над тим самим станом нічого не пише і нічого не перезапускає.
"""
import argparse
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
DEFAULT_REPO = 'https://github.com/neuron7x/plainbud-site.git'
SHA_RE = re.compile(r'[0-9a-f]{40}')
LABEL_RE = re.compile(r'(?!-)[a-z0-9-]{1,63}(?<!-)')
EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9.-]{1,253})')
RESERVED_SUFFIXES = ('localhost', 'test', 'example', 'invalid', 'local', 'internal', 'lan', 'home.arpa',
                     'example.com', 'example.net', 'example.org')
PLACEHOLDER = re.compile(r'changeme|change-me|todo|tbd|your|domain|placeholder|xxx', re.I)
UNITS = ['pbt-site.service', 'pbt-site-backup.service', 'pbt-site-backup.timer', 'pbt-site-retention.service',
         'pbt-site-retention.timer', 'pbt-site-health.service', 'pbt-site-health.timer', 'pbt-site-restart.service',
         'plainbud-geo.service', 'pbt-site-autodeploy.service', 'pbt-site-autodeploy.timer', 'pbt-site-alert@.service', 'pbt-site-outbox-health.service', 'pbt-site-outbox-health.timer',
         'pbt-site-outbox-alert.service', 'pbt-site-outbox-alert.timer']
TIMERS = ['pbt-site-backup.timer', 'pbt-site-retention.timer', 'pbt-site-health.timer', 'pbt-site-autodeploy.timer', 'pbt-site-outbox-health.timer', 'pbt-site-outbox-alert.timer']
GITHUB_API_PATH = '/repos/neuron7x/plainbud-site'
STATE_PROPS = ['-p', 'DynamicUser=yes', '-p', 'User=pbt-site', '-p', 'Group=pbt-site', '-p', 'StateDirectory=pbt-site',
               '-p', 'EnvironmentFile=-/etc/pbt-site/env', '-p', 'Environment=PBT_DATA_DIR=/var/lib/pbt-site',
               '-p', 'Environment=LEAD_DB=/var/lib/pbt-site/leads.db', '-p', 'UMask=0077']
ROLLBACK_BUDGET_S = 300
STEP_TIMEOUT_S = 600            # стеля одного зовнішнього кроку (systemctl, systemd-run)
CADDY_RELOAD_TIMEOUT_S = 120    # reload чинного Caddy триває секунди; довше — завис


class Refusal(Exception):
    """Fail-closed: бракує факту або передумови. Код виходу 2."""


def read_env_file(path):
    out = {}
    try:
        text = Path(path).read_text(encoding='utf-8')
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            out[key.strip()] = value.strip()
    return out


def domain_problem(domain):
    """None — домен придатний; інакше — причина відмови."""
    if not domain:
        return 'PBT_DOMAIN не задано (B4: домен — рішення власника)'
    if domain != domain.strip().lower() or domain.endswith('.'):
        return 'PBT_DOMAIN має бути в нижньому регістрі, без пробілів і крапки в кінці'
    if PLACEHOLDER.search(domain):
        return 'PBT_DOMAIN схожий на плейсхолдер'
    try:
        ipaddress.ip_address(domain.strip('[]'))
        return 'PBT_DOMAIN — IP-адреса; ACME видає сертифікат на доменне ім’я'
    except ValueError:
        pass
    labels = domain.split('.')
    if len(domain) > 253 or len(labels) < 2 or not all(LABEL_RE.fullmatch(x) for x in labels):
        return 'PBT_DOMAIN не є коректним ASCII-іменем (IDN — у punycode xn--)'
    if not (labels[-1].isalpha() or labels[-1].startswith('xn--')):
        return 'PBT_DOMAIN має нечислову зону верхнього рівня'
    for suffix in RESERVED_SUFFIXES:
        if domain == suffix or domain.endswith('.' + suffix):
            return f'PBT_DOMAIN у зарезервованій зоні {suffix} (RFC 2606/6761)'
    return None


def check_facts(facts, sha=None):
    """Список причин відмови; порожній — факти достатні для install."""
    problems = []
    problem = domain_problem(facts.get('PBT_DOMAIN', ''))
    if problem:
        problems.append(problem)
    authorized = facts.get('PBT_AUTHORIZED_SHA', '')
    if not SHA_RE.fullmatch(authorized):
        problems.append('PBT_AUTHORIZED_SHA не задано або не 40 hex (D1: дозвіл власника на конкретний SHA)')
    elif sha is not None and sha != authorized:
        problems.append('--sha не збігається з PBT_AUTHORIZED_SHA (D1)')
    email = facts.get('PBT_ACME_EMAIL', '')
    if email:
        match = EMAIL_RE.fullmatch(email)
        if not match or domain_problem(match.group(1).lower()):
            problems.append('PBT_ACME_EMAIL некоректна або в зарезервованій зоні')
    bind = facts.get('PBT_CADDY_BIND', '')
    if bind:
        try:
            ipaddress.ip_address(bind)
        except ValueError:
            problems.append('PBT_CADDY_BIND — лише IP-адреса (default_bind Caddy)')
    return problems


def render_caddyfile(template, facts):
    if check_facts({**facts, 'PBT_AUTHORIZED_SHA': '0' * 40}):
        raise Refusal('факти власника невалідні — Caddyfile не рендериться')
    email = facts.get('PBT_ACME_EMAIL', '')
    # PBT_CADDY_BIND (необов'язковий): адреса, на якій Caddy слухає 80/443. Типово — усі інтерфейси (сервер власника).
    # Потрібен, коли :443 на іншій адресі вже зайнятий: раннер GitHub тримає 127.0.0.2:443 (outbound-proxy) — прогони
    # 48965509842 і 49176058057 падали «bind: address already in use» без жодної вади коду.
    bind = facts.get('PBT_CADDY_BIND', '')
    options = ([f'\temail {email}'] if email else []) + ([f'\tdefault_bind {bind}'] if bind else [])
    global_block = '{\n' + '\n'.join(options) + '\n}\n' if options else ''
    out = template.replace('@@GLOBAL@@', global_block).replace('@@DOMAIN@@', facts['PBT_DOMAIN'])
    if facts.get('PBT_WWW_REDIRECT') == '1':
        # www.<домен> → https://<домен> (308, шлях і запит зберігаються); Caddy випускає сертифікат і для www — тому
        # DNS-запис www мусить вказувати на той самий хост (docs/DEPLOY_RUNBOOK.md, перемикання).
        out += f"\nwww.{facts['PBT_DOMAIN']} {{\n\tredir https://{facts['PBT_DOMAIN']}{{uri}} permanent\n}}\n"
    if '@@' in out:
        raise Refusal('у шаблоні Caddyfile лишився незаповнений плейсхолдер')
    return out


class Host:
    """Усі шляхи — під root (у тестах — тимчасовий каталог); зовнішні команди — через задані бінарники."""

    def __init__(self, root='/', systemctl='/usr/bin/systemctl', systemd_run='/usr/bin/systemd-run',
                 health_url='http://127.0.0.1:4180/api/health', health_wait=30.0, log=print, step_timeout=STEP_TIMEOUT_S):
        self.root = Path(root)
        self.step_timeout = step_timeout
        self.systemctl = systemctl
        self.systemd_run = systemd_run
        self.health_url = health_url
        self.health_wait = health_wait
        self.log = log
        self.base = self.p('/opt/pbt-site')
        self.releases = self.base / 'releases'
        self.current = self.base / 'current'
        self.mirror = self.base / 'repo.git'
        self.history = self.p('/var/lib/pbt-site-deploy/history.jsonl')

    def p(self, absolute):
        return self.root / absolute.lstrip('/')

    def run(self, *cmd, check=True, timeout=None, **kw):
        """Завислий крок — це збій кроку з кодом 124, а не трасування: далі діє той самий шлях, що й для ненульового коду."""
        limit = timeout or self.step_timeout
        try:
            return subprocess.run(list(cmd), check=check, capture_output=True, text=True, timeout=limit, **kw)
        except subprocess.TimeoutExpired:
            raise subprocess.CalledProcessError(124, list(cmd), stderr=f'не завершився за {limit:g} с') from None

    def ctl(self, *args, check=True, timeout=None):
        return self.run(self.systemctl, *args, check=check, timeout=timeout)

    # ── журнал ─────────────────────────────────────────────
    def entries(self):
        if not self.history.is_file():
            return []
        return [json.loads(x) for x in self.history.read_text(encoding='utf-8').splitlines() if x.strip()]

    def record(self, **entry):
        self.history.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.history.open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **entry}, ensure_ascii=False) + '\n')
            fh.flush()
            os.fsync(fh.fileno())

    def active_sha(self):
        try:
            target = os.readlink(self.current)
        except OSError:
            return None
        name = Path(target).name
        return name if SHA_RE.fullmatch(name) else None

    def previous_ok(self, exclude):
        """Останній успішно активований SHA, відмінний від exclude і ще наявний у releases/."""
        for entry in reversed(self.entries()):
            sha = entry.get('sha')
            if entry.get('result') == 'ok' and sha != exclude and (self.releases / str(sha) / '.release-sha').is_file():
                return sha
        return None

    # ── джерело ────────────────────────────────────────────
    def fetch(self, source, sha):
        if not self.mirror.is_dir():
            self.mirror.parent.mkdir(parents=True, exist_ok=True)
            self.run('git', 'clone', '--mirror', '--quiet', source, str(self.mirror))
        elif self.run('git', '--git-dir', str(self.mirror), 'cat-file', '-e', f'{sha}^{{commit}}', check=False).returncode:
            self.run('git', '--git-dir', str(self.mirror), 'fetch', '--prune', '--quiet', 'origin')
        if self.run('git', '--git-dir', str(self.mirror), 'cat-file', '-e', f'{sha}^{{commit}}', check=False).returncode:
            raise Refusal(f'коміту {sha} немає в джерелі')

    def extract(self, sha):
        dest = self.releases / sha
        if (dest / '.release-sha').is_file() and (dest / '.release-sha').read_text().strip() == sha:
            return False
        self.releases.mkdir(parents=True, exist_ok=True)
        tmp = self.releases / f'.{sha}.tmp-{os.getpid()}'
        if tmp.exists():
            self.run('rm', '-rf', '--', str(tmp))
        tmp.mkdir(mode=0o755)
        archive = subprocess.Popen(['git', '--git-dir', str(self.mirror), 'archive', '--format=tar', sha],
                                   stdout=subprocess.PIPE)
        untar = subprocess.run(['tar', '-x', '--no-same-owner', '--no-same-permissions', '-C', str(tmp)],
                               stdin=archive.stdout, capture_output=True, timeout=600, check=False)
        archive.stdout.close()
        if archive.wait(timeout=600) or untar.returncode:
            self.run('rm', '-rf', '--', str(tmp))
            raise Refusal(f'не вдалося розпакувати {sha}')
        (tmp / '.release-sha').write_text(sha + '\n', encoding='ascii')
        self.run('chmod', '-R', 'u=rwX,go=rX', '--', str(tmp))
        if os.geteuid() == 0:
            self.run('chown', '-R', 'root:root', '--', str(tmp))
        if dest.exists():
            self.run('rm', '-rf', '--', str(dest))
        os.rename(tmp, dest)
        return True

    # ── конфігурація ───────────────────────────────────────
    def put(self, absolute, data, mode=0o644, overwrite=True):
        """Записати лише якщо вміст відрізняється (атомарно). True — файл змінено."""
        path = self.p(absolute)
        if path.is_file() and not overwrite:
            return False
        if path.is_file() and path.read_bytes() == data and (path.stat().st_mode & 0o777) == mode:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'.{path.name}.tmp-{os.getpid()}')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        return True

    def configure(self, release, facts):
        """Конфіги з ДАНОГО релізу: відкат повертає і його юніти. Повертає множину змінених груп."""
        changed = set()
        for unit in UNITS:
            if self.put(f'/etc/systemd/system/{unit}', (release / 'ops/systemd/system' / unit).read_bytes()):
                changed.add('units')
        caddy = render_caddyfile((release / 'ops/deploy/Caddyfile.template').read_text(encoding='utf-8'), facts)
        if self.put('/etc/caddy/Caddyfile', caddy.encode()):
            changed.add('caddy')
        if self.put('/etc/logrotate.d/pbt-site', (release / 'ops/deploy/logrotate.pbt-site').read_bytes()):
            changed.add('logrotate')
        if self.put('/etc/systemd/journald.conf.d/pbt-site.conf', (release / 'ops/deploy/journald-pbt-site.conf').read_bytes()):
            changed.add('journald')
        if self.put('/etc/pbt-site/env', (release / 'config/env.template').read_bytes(), mode=0o600, overwrite=False):
            changed.add('env')
        return changed

    def switch(self, sha):
        if self.active_sha() == sha:
            return False
        tmp = self.base / f'.current.tmp-{os.getpid()}'
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        os.symlink(f'releases/{sha}', tmp)
        os.replace(tmp, self.current)   # rename(2) — атомарна заміна symlink
        return True

    # ── перевірки ──────────────────────────────────────────
    def healthy(self):
        deadline = time.monotonic() + self.health_wait
        url = re.fullmatch(r'http://([0-9.]+):([0-9]+)(/.*)', self.health_url)
        if not url:
            raise Refusal('health_url має бути http://IP:PORT/шлях')
        while True:
            try:
                conn = http.client.HTTPConnection(url.group(1), int(url.group(2)), timeout=5)
                conn.request('GET', url.group(3))
                resp = conn.getresponse()
                ok = resp.status == 200 and json.loads(resp.read() or b'{}').get('ok') is True
                conn.close()
                if ok:
                    return True
            except (OSError, ValueError, http.client.HTTPException):
                pass
            if time.monotonic() >= deadline:
                return False
            time.sleep(1)

    def smoke(self, lead):
        """Smoke із самого релізу; з --lead — під тією ж динамічною ідентичністю, що й сервіс (доступ до SQLite)."""
        cmd = ['/usr/bin/python3', str(Path('/opt/pbt-site/current/ops/deploy/smoke.py'))]
        if lead:
            cmd += ['--lead', '--db', '/var/lib/pbt-site/leads.db']
        return self.run(self.systemd_run, '--wait', '--pipe', '--collect', '--quiet', *STATE_PROPS,
                        '-p', 'WorkingDirectory=/opt/pbt-site/current', *cmd, check=False)

    # ── активація ──────────────────────────────────────────
    def activate(self, sha, facts, action):
        release = self.releases / sha
        before = self.active_sha()
        changed = self.configure(release, facts)
        switching = before != sha
        if switching and before and self.ctl('is-active', '--quiet', 'pbt-site.service', check=False).returncode == 0:
            self.ctl('start', 'pbt-site-backup.service')   # знімок до перемикання: відкат даних можливий
        self.switch(sha)
        if 'units' in changed:
            self.ctl('daemon-reload')
        if 'journald' in changed:
            self.ctl('restart', 'systemd-journald.service')
        self.ctl('enable', '--quiet', 'pbt-site.service', 'plainbud-geo.service', *TIMERS)
        if switching or changed & {'units', 'env'}:
            self.ctl('restart', 'pbt-site.service')
            self.ctl('try-restart', 'plainbud-geo.service', check=False)   # рушій біжить лише з даними; код — з нового релізу
        else:
            self.ctl('start', 'pbt-site.service')
        self.ctl('start', *TIMERS)
        if 'caddy' in changed:
            self.ctl('enable', '--quiet', 'caddy.service')
            try:
                self.ctl('reload-or-restart', 'caddy.service', timeout=min(self.step_timeout, CADDY_RELOAD_TIMEOUT_S))
            except subprocess.CalledProcessError as exc:
                # CI 11.12.2026, runs 48867006455 і 48887129664: reload Caddy 2.6.2 одразу після старту завис на всі 600 с.
                # Завислу задачу reload systemd не обов'язково замінить новою задачею restart, тож спершу SIGKILL усім
                # процесам юніта (і Caddy, і завислому ExecReload): задача reload завершується, restart стартує з тією
                # самою конфігурацією. Не вдався й він — збій активації (журнал, відкат). Перевірено на справжньому
                # systemd у deploy-e2e: ExecReload підмінено на sleep 900.
                self.log(f'caddy: reload не вдався ({(exc.stderr or "").strip() or exc.returncode}) — перезапуск')
                self.ctl('kill', '--signal=SIGKILL', 'caddy.service', check=False)
                self.ctl('restart', 'caddy.service')
        if not self.healthy():
            return False, before, switching or bool(changed)
        if switching or changed:
            result = self.smoke(lead=switching)
            self.log(result.stdout.rstrip())
            if result.returncode:
                self.log(result.stderr.rstrip())
                return False, before, True
            self.record(sha=sha, action=action, result='ok', previous=before)
        return True, before, switching or bool(changed)


def cmd_check(facts):
    problems = check_facts(facts)
    for problem in problems:
        print(f'deploy REFUSED: {problem}', file=sys.stderr)
    if not problems:
        print(f"deploy facts OK: domain={facts['PBT_DOMAIN']} authorized={facts['PBT_AUTHORIZED_SHA']}")
    return 2 if problems else 0


def preflight(host):
    if host.root == Path('/') and os.geteuid() != 0:
        raise Refusal('потрібен root (sudo)')
    release = read_env_file(host.p('/etc/os-release'))
    if release.get('ID') != 'ubuntu' or release.get('VERSION_ID', '').strip('"') != '24.04':
        raise Refusal('підтримано лише Ubuntu 24.04 LTS (/etc/os-release)')
    for binary in ('/usr/bin/python3', '/usr/bin/caddy', '/usr/sbin/logrotate'):
        if not host.p(binary).exists():
            raise Refusal(f'немає {binary} — спершу deploy.py bootstrap')


def step_failure(exc):
    return f'deploy FAIL: {" ".join(map(str, exc.cmd[:3]))} → код {exc.returncode}: {(exc.stderr or "").strip()[:300]}'


def cmd_install(host, facts, sha):
    problems = check_facts(facts, sha)
    if problems:
        raise Refusal('; '.join(problems))
    preflight(host)
    host.fetch(facts.get('PBT_REPO_URL') or DEFAULT_REPO, sha)
    host.extract(sha)
    before = host.active_sha()
    try:
        ok, before, acted = host.activate(sha, facts, 'install')
    except subprocess.CalledProcessError as exc:
        # Крок активації впав або завис уже після перемикання: хост стоїть на неперевіреному релізі.
        # Це той самий збій, що й непройдений health/smoke, — запис у журнал і автоматичний відкат.
        print(step_failure(exc), file=sys.stderr)
        ok, acted = False, True
    if ok:
        print(f'deploy OK: {sha}' + ('' if acted else ' (без змін)'))
        return 0
    print(f'deploy FAIL: {sha} не пройшов активацію, health або smoke', file=sys.stderr)
    host.record(sha=sha, action='install', result='fail', previous=before)
    if before and before != sha:
        print(f'deploy: автоматичний відкат на {before}', file=sys.stderr)
        return 1 if cmd_rollback(host, facts, before) == 0 else 3
    return 1


def origin_main_sha(facts):
    """SHA гілки main джерела (git ls-remote — без клону)."""
    out = subprocess.run(['git', 'ls-remote', facts.get('PBT_REPO_URL') or DEFAULT_REPO, 'refs/heads/main'],
                         capture_output=True, text=True, timeout=60, check=True).stdout.split()
    if not out or not SHA_RE.fullmatch(out[0]):
        raise Refusal('git ls-remote не дав SHA main')
    return out[0]


def github_check_runs(sha):
    """check-runs SHA з публічного API GitHub (без токена: 60 запитів/год на IP, таймер — 12/год). Хост фіксований,
    TLS із перевіркою сертифіката (http.client типово), SHA — лише 40 hex."""
    if not SHA_RE.fullmatch(sha):
        raise Refusal('SHA для перевірки CI — не 40 hex')
    conn = http.client.HTTPSConnection('api.github.com', timeout=30)
    try:
        conn.request('GET', f'{GITHUB_API_PATH}/commits/{sha}/check-runs?per_page=100',
                     headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'plainbud-deploy'})
        r = conn.getresponse()
        if r.status != 200:
            raise Refusal(f'GitHub API: HTTP {r.status}')
        # Автор run потрібен воротам: зелене зараховується лише від GitHub Actions (ops/local_autodeploy.py ACTIONS_APP).
        return [{**{k: run.get(k) for k in ('status', 'conclusion', 'name')}, 'app': (run.get('app') or {}).get('slug')}
                for run in json.load(r)['check_runs']]
    finally:
        conn.close()


def cmd_follow(host, facts, resolve=origin_main_sha, runs_of=github_check_runs):
    """Автодеплой: «злиття в main — це розгортання» і на VPS. Лише зелений CI; повтор — нуль дій; невдалий SHA
    вдруге не пробуємо (його вже відкотили — чекаємо наступного коміту). Не ввімкнено — 0 без дій (таймер не червоніє)."""
    if facts.get('PBT_AUTODEPLOY') != 'green-main':
        print('follow: вимкнено (PBT_AUTODEPLOY≠green-main у deploy.env)')
        return 0
    sys.path.insert(0, str(HERE.parent))
    from local_autodeploy import gate          # ті самі ворота й той самий перелік обов'язкових перевірок
    sha = resolve(facts)
    if sha == host.active_sha():
        print(f'follow: {sha} уже активний')
        return 0
    if any(e.get('sha') == sha and e.get('result') == 'fail' for e in host.entries()):
        print(f'follow: {sha} уже падав на цьому хості — чекаю наступного коміту main')
        return 0
    verdict = gate(runs_of(sha))
    if verdict != 'green':
        print(f'follow: {sha} — CI {verdict}, не розгортаю')
        return 0
    return cmd_install(host, {**facts, 'PBT_AUTHORIZED_SHA': sha}, sha)


def cmd_rollback(host, facts, target=None):
    started = time.monotonic()
    if check_facts({**facts, 'PBT_AUTHORIZED_SHA': '0' * 40}):
        raise Refusal('; '.join(check_facts({**facts, 'PBT_AUTHORIZED_SHA': '0' * 40})))
    preflight(host)
    current = host.active_sha()
    target = target or host.previous_ok(exclude=current)
    if not target or not SHA_RE.fullmatch(target):
        raise Refusal('немає попереднього успішного релізу для відкату')
    known = {e.get('sha') for e in host.entries() if e.get('result') == 'ok'}
    if target not in known or not (host.releases / target / '.release-sha').is_file():
        raise Refusal(f'{target} не був успішно розгорнутий на цьому хості — відкат лише на відомий реліз')
    try:
        ok, _, _ = host.activate(target, facts, 'rollback')
    except subprocess.CalledProcessError as exc:
        print(step_failure(exc), file=sys.stderr)
        ok = False
    elapsed = time.monotonic() - started
    if not ok:
        host.record(sha=target, action='rollback', result='fail', previous=current)
        print(f'rollback FAIL: {target} не пройшов активацію, health або smoke за {elapsed:.1f} с', file=sys.stderr)
        return 1
    within = elapsed <= ROLLBACK_BUDGET_S
    print(f'rollback {"OK" if within else "SLOW"}: {current} → {target} за {elapsed:.1f} с (бюджет {ROLLBACK_BUDGET_S} с)')
    return 0 if within else 1


def cmd_status(host):
    current = host.active_sha()
    print(json.dumps({'current': current, 'previous_ok': host.previous_ok(exclude=current),
                      'history_tail': host.entries()[-5:]}, ensure_ascii=False, indent=1))
    return 0


def cmd_bootstrap(host):
    preflight_os = read_env_file(host.p('/etc/os-release'))
    if os.geteuid() != 0 or preflight_os.get('ID') != 'ubuntu' or preflight_os.get('VERSION_ID', '').strip('"') != '24.04':
        raise Refusal('bootstrap: потрібні root і Ubuntu 24.04 LTS')
    env = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'}
    host.run('apt-get', 'update', '-q', env=env)
    host.run('apt-get', 'install', '-y', '-q', '--no-install-recommends',
             'python3', 'caddy', 'logrotate', 'sqlite3', 'git', 'ca-certificates', 'unattended-upgrades', env=env)
    print('bootstrap OK')
    return 0


def tree_digest(path):
    """Відбиток дерева (для доказу ідемпотентності в тестах)."""
    digest = hashlib.sha256()
    for item in sorted(Path(path).rglob('*')):
        rel = str(item.relative_to(path))
        digest.update(rel.encode())
        if item.is_symlink():
            digest.update(b'L' + os.readlink(item).encode())
        elif item.is_file():
            digest.update(b'F' + item.read_bytes())
    return digest.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default='/', help=argparse.SUPPRESS)
    ap.add_argument('--systemctl', default='/usr/bin/systemctl', help=argparse.SUPPRESS)
    ap.add_argument('--systemd-run', default='/usr/bin/systemd-run', help=argparse.SUPPRESS)
    ap.add_argument('--health-url', default='http://127.0.0.1:4180/api/health', help=argparse.SUPPRESS)
    ap.add_argument('--health-wait', type=float, default=30.0, help=argparse.SUPPRESS)
    ap.add_argument('--step-timeout', type=float, default=STEP_TIMEOUT_S, help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    sub.add_parser('bootstrap')
    sub.add_parser('status')
    sub.add_parser('follow')
    install = sub.add_parser('install')
    install.add_argument('--sha', required=True)
    rollback = sub.add_parser('rollback')
    rollback.add_argument('--to')
    args = ap.parse_args(argv)
    host = Host(args.root, args.systemctl, args.systemd_run, args.health_url, args.health_wait, step_timeout=args.step_timeout)
    facts = read_env_file(os.environ.get('PBT_DEPLOY_ENV') or host.p('/etc/pbt-site/deploy.env'))
    try:
        if args.cmd == 'check':
            return cmd_check(facts)
        if args.cmd == 'bootstrap':
            return cmd_bootstrap(host)
        if args.cmd == 'status':
            return cmd_status(host)
        if args.cmd == 'install':
            return cmd_install(host, facts, args.sha)
        if args.cmd == 'follow':
            return cmd_follow(host, facts)
        return cmd_rollback(host, facts, args.to)
    except Refusal as exc:
        print(f'deploy REFUSED: {exc}', file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(step_failure(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
