"""Запуск у прод однією командою (ops/deploy/launch.sh, harden.sh, docs/LAUNCH_MORNING.md): вхід перевіряється до
будь-якої дії на сервері, загартування відмовляє без SSH-ключа, кожен крок має перевірку."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
LAUNCH, HARDEN, DOC = ROOT / 'ops/deploy/launch.sh', ROOT / 'ops/deploy/harden.sh', ROOT / 'docs/LAUNCH_MORNING.md'


def _run(*args):
    assert LAUNCH.is_file(), 'ops/deploy/launch.sh відсутній'
    return subprocess.run(['bash', str(LAUNCH), *args], capture_output=True, text=True, timeout=30)


def test_launch_refuses_before_touching_any_host_without_inputs_or_with_open_secrets(tmp_path):
    assert _run().returncode == 2                                          # без домену/IP/секретів
    loose = tmp_path / 'launch.env'
    loose.write_text('LEAD_WEBHOOK_SECRET=x\n'); loose.chmod(0o644)
    r = _run('--domain', 'plainbud.example', '--ip', '203.0.113.7', '--secrets', str(loose))
    assert r.returncode == 2 and '600' in r.stderr                          # секрети, видимі іншим, — відмова
    empty = tmp_path / 'empty.env'
    empty.write_text('TELEGRAM_CHAT_ID=1\n'); empty.chmod(0o600)
    r = _run('--domain', 'plainbud.example', '--ip', '203.0.113.7', '--secrets', str(empty))
    assert r.returncode == 2 and 'LEAD_WEBHOOK_SECRET' in r.stderr


def test_every_launch_step_is_present_with_a_measured_check():
    assert LAUNCH.is_file() and DOC.is_file(), 'launch.sh або LAUNCH_MORNING.md відсутні'
    src = LAUNCH.read_text(encoding='utf-8')
    for needle in ('getent ahostsv4', 'VERSION_ID', 'MemTotal', 'harden.sh', 'deploy.py check', 'deploy.py install --sha',
                   'rollback --to', 'ops/geo/install.py --system', 'cutover_check.py', '--skip canonical', 'shred -u',
                   'https://pbt.taile5d24a.ts.net/api/v1/site/leads', '--tailscale-key', 'auth-key=file:', 'shred -u /root/.tskey',
                   'LOGISTICS_SECRET'):
        assert needle in src, needle
    assert 'cat "$SECRETS"' not in src and 'echo "$LEAD' not in src         # значення секрету не виводиться
    assert 'scp -q -o BatchMode=yes "$SECRETS"' in src                     # секрет їде лише файлом, і знищується на VPS
    doc = DOC.read_text(encoding='utf-8')
    for needle in ('Ubuntu 24.04', '22/80/443', 'TTL 300', 'CAA', 'launch.sh --domain', 'хв'):
        assert needle in doc, needle


def test_harden_is_fail_closed_without_a_root_key_and_checks_each_control():
    assert HARDEN.is_file(), 'harden.sh відсутній'
    src = HARDEN.read_text(encoding='utf-8')
    assert 'exit 2' in src and '/root/.ssh/authorized_keys' in src
    assert src.index('/root/.ssh/authorized_keys') < src.index('PasswordAuthentication no')   # перевірка ключа — до змін
    for needle in ('sshd -t', "passwordauthentication", 'ufw --force enable', 'deny (incoming)', 'fail2ban-client status sshd',
                   'Unattended-Upgrade "1"'):
        assert needle in src, needle
