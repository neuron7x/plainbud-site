"""Сторож рушія карти (ops/geo/engine.py + notify.py): systemd отримує WATCHDOG=1 лише коли справжній запит до рушія
вдається; завислий чи хибний рушій — пінгу немає, і systemd (WatchdogSec) перезапускає юніт."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import threading
import time

import ops.geo.engine as E


def server(status):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(status); self.send_header('Content-Length', '2'); self.end_headers(); self.wfile.write(b'[]')

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def messages(tmp_path, monkeypatch, status, seconds=.5):
    assert hasattr(E, 'watchdog'), 'у рушія немає сторожа'
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    # абстрактний сокет Linux (як у systemd: @…): шлях tmp_path під паралельним pytest довший за межу AF_UNIX у 108 байтів
    name = f'pbt-notify-{tmp_path.name}-{id(sock)}'; sock.bind('\0' + name); sock.settimeout(.05)
    monkeypatch.setenv('NOTIFY_SOCKET', '@' + name)
    httpd = server(status)
    threading.Thread(target=E.watchdog, args=(httpd.server_address[1], .05), daemon=True).start()
    got, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            got.append(sock.recv(64).decode())
        except socket.timeout:
            pass
    httpd.shutdown(); sock.close()
    return got


def test_healthy_engine_reports_ready_then_keeps_pinging(tmp_path, monkeypatch):
    got = messages(tmp_path, monkeypatch, 200)
    assert got[0] == 'READY=1' and got.count('WATCHDOG=1') >= 3, got


def test_failing_engine_never_pings_so_systemd_restarts_it(tmp_path, monkeypatch):
    got = messages(tmp_path, monkeypatch, 500)
    assert got == ['READY=1'], got


def test_outside_systemd_notify_is_a_silent_no_op(monkeypatch):
    monkeypatch.delenv('NOTIFY_SOCKET', raising=False)
    assert hasattr(E, 'notify'), 'у рушія немає sd_notify'
    assert E.notify('WATCHDOG=1') is False
