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


def watch(script):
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
               'HEALTH_PAUSE_S': '0.05', 'HEALTH_TIMEOUT_S': '3'}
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
    assert "ExecStart=/bin/sh -c '/usr/bin/python3 ops/health.py; rc=$?; [ $rc -ne 1 ] || exec /usr/bin/systemctl --user restart pbt-site.service; exit $rc'" in user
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
