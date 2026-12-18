"""Сторож здоров'я (ops/health.py) не підсилює перевантаження. До 12.12 одна невдала проба перезапускала сайт; проба
ділить чергу з'єднань із трафіком, тож коротка зайнятість усіх потоків давала перезапуск, а перезапуск скидав квоти в
пам'яті. Брак місця на диску перезапускав сайт щохвилини, хоча перезапуск місця не додає.

Умови спростування: одна-дві невдачі перед успіхом дають перезапуск; сервіс, що мовчить у кожній спробі, не дає коду 1;
відповідь «немає місця» дає код перезапуску; юніти перезапускають на код 2."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OK = (200, {'ok': True, 'db': True, 'disk': True})
NO_DISK = (503, {'ok': False, 'db': False, 'disk': False})            # без місця не вдається й запис у базу
BAD_DB = (503, {'ok': False, 'db': False, 'disk': True})


def watch(script, **extra):
    """Підставний сервіс відповідає за сценарієм (останній крок повторюється) → (код сторожа, скільки було проб)."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            step = script[min(len(seen), len(script) - 1)]
            seen.append(step)
            if step == 'drop':                                        # обрив без відповіді — так виглядає зайнята черга
                self.close_connection = True
                return
            raw = b'not json' if step == 'garbage' else json.dumps(step[1]).encode()
            self.send_response(200 if step == 'garbage' else step[0])
            self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        env = {'PATH': '/usr/bin:/bin', 'HEALTH_URL': f'http://127.0.0.1:{httpd.server_address[1]}/api/health',
               'HEALTH_PAUSE_S': '0.05', 'HEALTH_TIMEOUT_S': '3', **extra}
        run = subprocess.run([sys.executable, str(ROOT / 'ops' / 'health.py')], env=env, capture_output=True, text=True, timeout=60)
    finally:
        httpd.shutdown(); httpd.server_close()
    return run.returncode, len(seen)


def test_a_passing_blip_does_not_ask_for_a_restart():
    assert watch([OK]) == (0, 1)                                      # здоровий — одна проба
    assert watch(['drop', OK]) == (0, 2)
    assert watch(['drop', 'garbage', OK]) == (0, 3)                   # дві невдачі поспіль — ще не вирок


def test_silence_or_a_broken_database_on_every_try_asks_for_a_restart():
    assert watch(['drop']) == (1, 3)
    assert watch(['garbage']) == (1, 3)
    assert watch([BAD_DB]) == (1, 3)
    assert watch([NO_DISK, 'drop']) == (1, 3)                         # вирок — за останньою спробою: зараз сервіс мовчить


def test_no_free_disk_is_reported_but_never_restarted():
    assert watch([NO_DISK]) == (2, 3)
    assert watch(['drop', NO_DISK]) == (2, 3)


def test_units_restart_only_on_the_restart_code():
    user = (ROOT / 'ops' / 'systemd' / 'pbt-site-health.service').read_text(encoding='utf-8')
    # ops-аудит 18.12: після перезапуску — exit 1 (OnFailure= → тривога), а не код restart (0), що маскував збій
    assert "ExecStart=/bin/sh -c '/usr/bin/python3 ops/health.py; rc=$?; [ $rc -ne 1 ] || { [ ! -e %h/.local/state/pbt-power-guard/stopped.json ] || exit 0; /usr/bin/systemctl --user restart pbt-site.service; exit 1; }; exit $rc'" in user
    assert 'ops/health.py ||' not in user                             # «будь-який ненульовий код → перезапуск» більше немає
    system = (ROOT / 'ops' / 'systemd' / 'system' / 'pbt-site-health.service').read_text(encoding='utf-8')
    assert 'ExecStart=/usr/bin/python3 ops/health.py\nSuccessExitStatus=2\n' in system and 'OnFailure=pbt-site-restart.service' in system


def test_the_health_tick_also_brings_the_map_engine_back_after_a_guard_stop():
    """Аудит 13.12 (О2): після зняття маркера сторожа живлення CRM запускає лише сайт; рушій карти мусить піднятися сам —
    щохвилинний такт здоров'я стартує його (ідемпотентно; власні умови юніта рушія тримають маркер і відсутність даних)."""
    user = (ROOT / 'ops' / 'systemd' / 'pbt-site-health.service').read_text(encoding='utf-8')
    assert 'ExecStartPre=-/usr/bin/systemctl --user start --no-block plainbud-geo.service' in user
    geo = (ROOT / 'ops' / 'systemd' / 'plainbud-geo.service').read_text(encoding='utf-8')
    assert 'ConditionPathExists=!%h/.local/state/pbt-power-guard/stopped.json' in geo   # сторож CRM лишається головним


def _drift_env(tmp_path, units, mark_age_s, live=()):
    """Підставний checkout з юнітами репо, порожня/часткова тека юнітів хоста і запис автодеплою віком mark_age_s."""
    import os
    import time
    repo = tmp_path / 'checkout' / 'ops' / 'systemd'; repo.mkdir(parents=True)
    host = tmp_path / 'host'; host.mkdir()
    for u in units:
        (repo / u).write_text('[Unit]\n', encoding='utf-8')
    for u in live:
        (host / u).write_text('[Unit]\n', encoding='utf-8')
    mark = tmp_path / 'units_drift'; mark.write_text('x', encoding='utf-8')
    t = time.time() - mark_age_s; os.utime(mark, (t, t))
    return {'UNITS_DRIFT_GRACE_S': '3600', 'UNITS_CHECKOUT': str(tmp_path / 'checkout'), 'UNITS_DIR': str(host), 'UNITS_MARK': str(mark)}


def test_a_plainbud_unit_left_uninstalled_past_the_grace_raises_a_human_alarm_not_a_restart(tmp_path):
    """15.12: plainbud-outbox-health.timer злили, але наживо його годинами не було — автодеплой лише пише units_drift."""
    env = _drift_env(tmp_path, ['plainbud-outbox-health.timer', 'pbt-site.service'], mark_age_s=7200, live=['pbt-site.service'])
    assert watch([OK], **env) == (3, 1)                                 # код 3: юніт падає → тривога; сайт не чіпаємо
    assert watch(['drop'], **env) == (1, 3)                             # зламаний сайт важливіший: спершу перезапуск


def test_fresh_drift_or_only_the_crm_owned_site_unit_is_not_an_alarm(tmp_path):
    assert watch([OK], **_drift_env(tmp_path / 'a', ['plainbud-site-retention.timer'], mark_age_s=60)) == (0, 1)        # щойно злито — є час поставити
    assert watch([OK], **_drift_env(tmp_path / 'b', ['pbt-site.service'], mark_age_s=7200)) == (0, 1)                   # ім'я тримає CRM
    assert watch([OK], **{k: v for k, v in _drift_env(tmp_path / 'c', ['plainbud-x.timer'], 7200).items()
                          if k != 'UNITS_DRIFT_GRACE_S'}) == (0, 1)                                                      # перевірку не ввімкнено


def _health_shell(tmp_path, health_rc, guard):
    """ExecStart сторожа, виконаний sh з підставними health.py і systemctl (%h → тимчасовий дім)."""
    import re
    import subprocess
    line = next(l for l in (ROOT / 'ops' / 'systemd' / 'pbt-site-health.service').read_text(encoding='utf-8').splitlines()
                if l.startswith('ExecStart='))
    script = re.match(r"ExecStart=/bin/sh -c '(.*)'$", line).group(1).replace('%h', str(tmp_path))
    script = script.replace('/usr/bin/python3 ops/health.py', f'(exit {health_rc})')
    script = script.replace('/usr/bin/systemctl', f'echo >> {tmp_path}/restarts')
    if guard:
        (tmp_path / '.local/state/pbt-power-guard').mkdir(parents=True)
        (tmp_path / '.local/state/pbt-power-guard/stopped.json').write_text('{}')
    rc = subprocess.run(['/bin/sh', '-c', script], timeout=10).returncode
    restarts = (tmp_path / 'restarts').read_text().count('\n') if (tmp_path / 'restarts').exists() else 0
    return rc, restarts


def test_health_shell_semantics_including_a_guard_stop_mid_check(tmp_path):
    """Семантика ExecStart, виконана sh (рецензія PR 289: досі перевірявся лише збіг рядка). Д8: сторож живлення
    зупинив сайт посеред перевірки — не перезапуск і не збій."""
    cases = {(0, False): (0, 0), (1, False): (1, 1), (2, False): (2, 0), (3, False): (3, 0), (1, True): (0, 0)}
    for (hrc, guard), want in cases.items():
        d = tmp_path / f'{hrc}-{guard}'; d.mkdir()
        assert _health_shell(d, hrc, guard) == want, (hrc, guard)
