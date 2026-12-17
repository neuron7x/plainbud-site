"""Клієнт рве з'єднання посеред віддачі великого файлу — у журналі сервера немає трасування (аудит 13.12, О8:
BrokenPipeError з повним стеком топив справжні помилки в journald)."""
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIG = max((p for p in (ROOT / 'web' / 'media').rglob('*.mp4')), key=lambda p: p.stat().st_size)


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def test_a_client_that_hangs_up_mid_download_leaves_no_traceback_in_the_log(tmp_path):
    port = _free_port()
    env = {**os.environ, 'HOST': '127.0.0.1', 'PORT': str(port), 'LEAD_DB': str(tmp_path / 'l.db'), 'PBT_DATA_DIR': str(tmp_path),
           'LEAD_WEBHOOK_URL': '', 'TELEGRAM_BOT_TOKEN': '', 'PYTHONDONTWRITEBYTECODE': '1'}
    p = subprocess.Popen([sys.executable, str(ROOT / 'server' / 'app.py')], env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=.5); break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(.05)
        rel = '/' + BIG.relative_to(ROOT / 'web').as_posix()
        assert BIG.stat().st_size > 2_000_000, BIG
        for _ in range(6):                                   # обрив RST після перших байтів: сервер ще пише решту файлу
            s = socket.create_connection(('127.0.0.1', port), timeout=3)
            s.sendall(f'GET {rel} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n'.encode())
            assert s.recv(4096).startswith(b'HTTP/1.')
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            s.close()
        time.sleep(1.0)
        assert urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=3).status == 200   # сервер живий
    finally:
        p.terminate()
        _, err = p.communicate(timeout=10)
    log = (tmp_path / 'server.log').read_text(encoding='utf-8', errors='replace')
    # Обидва місця: stderr (stdlib handle_error) і server.log — з #278 збої обробника пишуться туди з трасуванням
    # (без сирої адреси), тож обрив клієнта мусить лишатись поза ОБОМА.
    for where, text in (('stderr', err), ('server.log', log)):
        assert 'Traceback' not in text and 'BrokenPipeError' not in text and 'ConnectionResetError' not in text, (where, text[-2000:])
    assert 'client closed the connection mid-response' in log      # обрив зафіксовано одним рядком INFO
