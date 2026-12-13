"""Еталонний клієнт CRM для POST /api/v1/logistics/assess сайту ПЛЕЙНБУД (контракт docs/geo/CRM_LOGISTICS_API.md).

Лише стандартна бібліотека: CRM копіює файл до себе як є. Тест tests/test_logistics_api.py ганяє його проти справжнього
процесу сервера сайту, тож копія, взята з цього репозиторію, гарантовано говорить тим самим контрактом.

    out = assess('http://127.0.0.1:4180', os.environ['PBT_SITE_LOGISTICS_SECRET'], {
        'from': {'place': 'Полтава'}, 'to': {'lat': 49.9935, 'lon': 36.2304},
        'vehicle': {'axles': [{'t': 7}, {'t': 9.5, 'twin': True}, ...], 'gaps': [3.6, ...], 'h': 4.3, 'w': 3.2, 'l': 20},
        'eur_rate': 44.5})
"""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.error
import urllib.request

CONTRACT = 'logistics/v1'
PATH = '/api/v1/logistics/assess'


class LogisticsError(RuntimeError):
    """Відмова сайту: status — код HTTP, error — машинний код, detail — пояснення людською мовою (показати логістові)."""

    def __init__(self, status: int, error: str, detail: str = ''):
        super().__init__(f'{status} {error}: {detail}' if detail else f'{status} {error}')
        self.status, self.error, self.detail = status, error, detail

    @property
    def retryable(self) -> bool:
        """429/503 — сайт зайнятий або рушій недоступний: повторити пізніше; решта — виправити запит."""
        return self.status in (429, 503)


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode('utf-8'), body, hashlib.sha256).hexdigest()


def assess(base_url: str, secret: str, request: dict, timeout: float = 30.0) -> dict:
    """Запит → відповідь контракту logistics/v1. Порожній секрет — відмова до мережі (fail-closed)."""
    if not secret:
        raise LogisticsError(0, 'no_secret', 'секрет спільний із сайтом не задано')
    body = json.dumps(request, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    req = urllib.request.Request(base_url.rstrip('/') + PATH, data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'X-PBT-Signature': sign(body, secret)})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # лише напряму: сайт на тому ж хості
    try:
        with opener.open(req, timeout=timeout) as r:
            out = json.loads(r.read(4 * 1024 * 1024).decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read(65536) or b'{}')
        except ValueError:
            j = {}
        raise LogisticsError(e.code, str(j.get('error') or 'http'), str(j.get('detail') or '')) from None
    except (OSError, ValueError) as e:
        raise LogisticsError(503, 'unreachable', type(e).__name__) from None
    if not isinstance(out, dict) or out.get('ok') is not True or out.get('contract') != CONTRACT:
        raise LogisticsError(502, 'contract', f"очікувався {CONTRACT}, отримано {out.get('contract') if isinstance(out, dict) else type(out).__name__}")
    return out
