"""Т7: перевірка «порт слухає саме наш процес» розрізняє свій сокет і чужий — інакше проба готовності приймала
відповідь сусіднього тестового сервера на тому самому порту."""
import os
import socket
import subprocess
import sys

import portown


def test_own_listening_socket_is_recognised_and_a_foreign_one_is_not():
    owns = getattr(portown, 'owns_port', None)
    assert owns is not None, 'немає перевірки власника порту'
    s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)
    port = s.getsockname()[1]
    try:
        assert owns(os.getpid(), port), 'власний сокет не впізнано'
        other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        try:
            assert not owns(other.pid, port), 'чужий процес визнано власником порту'
        finally:
            other.kill(); other.wait(5)
    finally:
        s.close()
    assert not owns(os.getpid(), port), 'закритий сокет досі «слухає»'
