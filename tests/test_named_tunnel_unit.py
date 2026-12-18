"""Постійний тунель для домену (ops/systemd/plainbud-tunnel.service): без токена — пропуск, а не збій; токен лише у файлі
поза репо; HTTP/2 (QUIC 18.12 мовчки відмовив на ~11 год); перезапуск і тривога — як у решти наглядів."""
from pathlib import Path
import re

UNIT = Path(__file__).resolve().parent.parent / 'ops' / 'systemd' / 'plainbud-tunnel.service'
TOKEN_FILE = '%h/.config/plainbud-site/tunnel.env'


def _directives():
    assert UNIT.is_file(), 'немає юніта постійного тунелю'
    out = {}
    for line in UNIT.read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith(('#', ';', '[')):
            k, v = line.split('=', 1)
            out.setdefault(k.strip(), []).append(v.strip())
    return out


def test_without_a_token_file_the_tunnel_is_skipped_and_the_token_never_lives_in_the_unit():
    d = _directives()
    assert d.get('ConditionPathExists') == [TOKEN_FILE] and d.get('EnvironmentFile') == [TOKEN_FILE]
    assert not re.search(r'eyJ[A-Za-z0-9_-]{20,}|--token', UNIT.read_text(encoding='utf-8'))


def test_the_tunnel_runs_over_http2_restarts_and_alarms_like_the_other_watchers():
    d = _directives()
    exec_start = d.get('ExecStart', [''])[0].split()
    assert exec_start[:2] == ['%h/bin/cloudflared', 'tunnel'] and exec_start[-1] == 'run'
    assert exec_start[exec_start.index('--protocol') + 1] == 'http2' and '--no-autoupdate' in exec_start
    assert d.get('Restart') == ['always'] and d.get('OnFailure') == ['plainbud-alert@%n.service']
    assert d.get('WantedBy') == ['default.target']
