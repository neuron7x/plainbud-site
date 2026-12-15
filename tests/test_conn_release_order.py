"""Т6 (15.12): місце під стелею з'єднань звільняється ДО того, як клієнт бачить кінець відповіді.

Корінь нестабільності test_one_direct_peer_holds…: Server закривав сокет (shutdown_request), а лічильник клієнта
звільняв у finally потоку — пізніше. Клієнт, що отримав EOF і одразу відкрив N з'єднань, натрапляв на ще зайняте
місце: N-те хибно відкидалось (CI: 2/100, завжди останнє, 0,0 с, EOF). Тут вікно розтягнуто штучно (затримка після
звільнення), тож порядок перевіряється детерміновано, а не імовірністю гонки.
"""
from http.server import BaseHTTPRequestHandler
import socket
import threading
import time

import server.app as app


class _Ok(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def do_GET(self):
        self.send_response(200); self.send_header('Content-Length', '2'); self.end_headers(); self.wfile.write(b'ok')

    def log_message(self, *a):
        pass


class _SlowTail(app.Server):
    """Звільнення місця триває 0,4 с: якщо сокет закривається раніше (старий порядок — finally потоку, або закриття
    перед звільненням у shutdown_request), клієнт бачить EOF, поки місце ще зайняте."""
    def _release(self, request):
        time.sleep(0.4)
        super()._release(request)


def test_client_slot_is_free_when_the_client_sees_eof():
    srv = _SlowTail(('127.0.0.1', 0), _Ok, max_conn=4, slot_wait=1.0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        who = app.rate_identity('127.0.0.1')
        c = socket.create_connection(srv.server_address, timeout=5)
        c.sendall(b'GET / HTTP/1.0\r\n\r\n')
        data = b''
        while chunk := c.recv(4096):
            data += chunk                                                  # до EOF: клієнт бачить кінець відповіді
        c.close()
        assert data.startswith(b'HTTP/1.0 200'), data[:40]
        assert app._conns.open.get(who, 0) == 0, ('місце під стелею ще зайняте після EOF', app._conns.open.get(who))
        assert srv._slots._value == srv.max_conn, ('глобальний слот не повернуто після EOF', srv._slots._value)
    finally:
        srv.shutdown(); srv.server_close()
