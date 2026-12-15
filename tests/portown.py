"""Хто слухає порт: сервер тестів відповідає саме з нашого процесу, а не сусід, що зайняв той самий порт (Т7, 15.12)."""
import os
from pathlib import Path


def owns_port(pid, port):
    """Т7 (15.12): порт у стані LISTEN належить саме процесу pid. _port() віддає вільний порт і закриває сокет — між
    цим і bind сервер іншого тесту (xdist) може зайняти той самий порт; тоді проба готовності відповідала від ЧУЖОГО
    сервера, наш падав «Address already in use», а заявки йшли в чужу базу (4 кандидати замість 3, порожня черга)."""
    want = f'{port:04X}'
    inodes = set()
    for table in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            rows = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            f = row.split()
            if f[1].rsplit(':', 1)[1] == want and f[3] == '0A':           # 0A — LISTEN
                inodes.add(f[9])
    try:
        fds = os.listdir(f'/proc/{pid}/fd')
    except OSError:
        return False
    for fd in fds:
        try:
            link = os.readlink(f'/proc/{pid}/fd/{fd}')
        except OSError:
            continue
        if link.startswith('socket:[') and link[8:-1] in inodes:
            return True
    return False
