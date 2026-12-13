"""Черга прийому з'єднань сервера (аудит 13.12): сплеск ста з'єднань одночасно не мусить чекати повтору SYN (1 с) —
з типовою чергою 5 ядро відкидало надлишок, і p99 при 50 клієнтах сягав 1,85 с."""
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BURST = 120


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def test_a_burst_of_connections_is_accepted_without_waiting_for_a_syn_retry(tmp_path):
    port = _free_port()
    env = {**os.environ, 'HOST': '127.0.0.1', 'PORT': str(port), 'LEAD_DB': str(tmp_path / 'l.db'), 'PBT_DATA_DIR': str(tmp_path),
           'LEAD_WEBHOOK_URL': '', 'TELEGRAM_BOT_TOKEN': '', 'RATE_ANY_10MIN': '100000', 'PYTHONDONTWRITEBYTECODE': '1'}
    p = subprocess.Popen([sys.executable, str(ROOT / 'server' / 'app.py')], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=.5); break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(.05)
        gate, took, errors = threading.Barrier(BURST), [], []

        def one():
            gate.wait()
            t = time.perf_counter()
            try:
                s = socket.create_connection(('127.0.0.1', port), timeout=5)   # лише з'єднання: прийом ядром, не обробка
                took.append(time.perf_counter() - t)
                s.close()
            except OSError as e:
                errors.append(type(e).__name__)
        threads = [threading.Thread(target=one) for _ in range(BURST)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
    finally:
        p.terminate(); p.wait(10)
    assert not errors, errors
    slow = sorted(x for x in took if x >= 0.9)
    assert not slow, f'{len(slow)} з {BURST} з\'єднань чекали повтору SYN: {slow[:5]}'   # повтор SYN — ≥ 1 с
