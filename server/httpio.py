"""Низькорівневий ввід-вивід HTTP сервера: читач сокета з абсолютним дедлайном заголовків і тіла, лічильник одночасних
відповідей на клієнта, тіло 206 з дедлайном і версія вмісту статичного файла. Стану процесу й конфігурації з оточення тут
немає: екземпляри PerClient і межі MEDIA_*/CONN_*/GEO_* живуть у server/app.py."""
import functools, hashlib, io, threading, time


class _HeaderDeadlineReader(io.RawIOBase):
    """SEC-1: сирий читач сокета. Поки йде читання рядка запиту+заголовків, таймаут КОЖНОГО recv = min(timeout, залишок
    абсолютного бюджету) — крапля байта не продовжує життя запиту (timeout сокета скидався на кожному байті)."""
    def __init__(self, h):
        self.h = h

    def readable(self):
        return True

    def readinto(self, b):
        h = self.h
        header_deadline = h._hdr_deadline
        body_deadline = h._body_deadline if header_deadline is None else None
        deadline = header_deadline if header_deadline is not None else body_deadline
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if header_deadline is not None:
                    h._hdr_expired = True
                raise TimeoutError('absolute request read deadline')
            h.connection.settimeout(min(h.timeout, remaining))
        try:
            n = h.connection.recv_into(b)
        except TimeoutError:
            if header_deadline is not None:
                h._hdr_expired = True
            raise
        if header_deadline is not None:
            h._hdr_bytes += n
        return n


class PerClient:
    """Не більше limit одночасних відповідей на одну ідентичність клієнта. Запис живе, лише поки відповідь відкрита,
    тож пам'ять обмежена числом з'єднань сервера."""
    def __init__(self, limit):
        self.limit, self.open, self.lock = limit, {}, threading.Lock()

    def acquire(self, who):
        with self.lock:
            if self.open.get(who, 0) >= self.limit:
                return False
            self.open[who] = self.open.get(who, 0) + 1
            return True

    def release(self, who):
        with self.lock:
            n = self.open.get(who, 0) - 1
            if n > 0:
                self.open[who] = n
            else:
                self.open.pop(who, None)


class _Slice(io.RawIOBase):
    """Читає не більше n байтів із відкритого файлу — тіло 206 для copyfile(); після дедлайну — TimeoutError (з'єднання
    закривається, слот повертається); close() один раз викликає on_close (звільнення квоти клієнта)."""
    def __init__(self, f, n, deadline=None, on_close=None):
        self.f, self.left, self.deadline, self.on_close = f, n, deadline, on_close

    def readable(self):
        return True

    def read(self, size=-1):
        if self.left <= 0:
            return b''
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise TimeoutError('media response deadline exceeded')
        size = self.left if size is None or size < 0 else min(size, self.left)
        b = self.f.read(size); self.left -= len(b)
        return b

    def close(self):
        if not self.closed:
            self.f.close()
            cb, self.on_close = self.on_close, None
            if cb:
                cb()
        super().close()


@functools.lru_cache(maxsize=512)
def _content_version(path, mtime_ns, size):
    """sha256[:12] вмісту; ключ кешу включає mtime і розмір — заміна файла дає нову версію без перезапуску."""
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()[:12]
