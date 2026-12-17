#!/usr/bin/env python3
"""One-shot bounded HTTP delivery child.

No imported PBT server state, lead database, logging, or credentials on argv.
Linux parent-death SIGKILL prevents orphaned slow network requests after the
server is killed. The parent enforces a separate absolute wall-clock deadline.
Exit 0=2xx, 10=permanent HTTP 4xx, 11=transient, 12=protocol failure.
"""
import base64
import ctypes
import ipaddress
import json
import math
import os
import signal
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit


def parent_death_guard():
    """PR_SET_PDEATHSIG is set *inside* the child, never in a fork preexec."""
    if sys.platform != 'linux':
        return False
    try:
        expected = int(os.environ.get('PBT_PARENT_PID', '0'))
        if expected < 2:
            return False
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
            return False
        # Parent may have died between Popen and prctl.
        return os.getppid() == expected
    except (OSError, ValueError, AttributeError):
        return False


def safe_outbound_url(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        _ = parsed.port
        if parsed.scheme == 'https':
            return True
        if parsed.hostname == 'localhost':
            return True
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except (ValueError, TypeError):
        return False


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward HMAC headers or Telegram credentials.


def crm_ref(body):
    """(номер у CRM, new) з тіла 2xx або None: лише JSON-об'єкт точно контракту CRM {"ok": true, "id": ціле > 0,
    "new": bool} (≤ 4 КіБ) — без «new» чужий {"ok":true,"id":…} квитанцією не стає (рецензія PR 284, M2)."""
    if not isinstance(body, bytes) or len(body) > 4096:
        return None
    try:
        reply = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    if (isinstance(reply, dict) and reply.get('ok') is True and type(reply.get('id')) is int and reply['id'] > 0
            and type(reply.get('new')) is bool):
        return reply['id'], reply['new']
    return None


def main():
    if not parent_death_guard():
        return 12
    try:
        payload = sys.stdin.buffer.read(65537)
        if len(payload) > 65536:
            return 12
        request = json.loads(payload)
        url = request['url']
        headers = request['headers']
        timeout = request['socket_timeout_s']
        if not isinstance(url, str) or not isinstance(headers, dict):
            return 12
        if not safe_outbound_url(url):
            return 12
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0.1 <= timeout <= 120:
            return 12
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
            return 12
        raw = base64.b64decode(request['body_b64'], validate=True)
        if len(raw) > 16384:
            return 12
    except (ValueError, KeyError, TypeError, UnicodeError):
        return 12

    try:
        handlers = [RejectRedirect]
        if urlsplit(url).scheme == 'http':
            # HTTP дозволений лише для локального приймача: env-проксі не
            # повинен отримувати його незашифроване тіло, HMAC чи шлях Telegram.
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        with opener.open(urllib.request.Request(url, raw, headers), timeout=timeout) as response:
            if 200 <= response.status < 300:
                # Доставку зараховано за заголовками — як і було: рядок OK іде до батька ОДРАЗУ. Далі — лише спроба
                # прочитати квитанцію CRM (≤ 4 КіБ тіла: {"ok": true, "id": <ціле>} — CRM відповідає після commit,
                # оркестратор CRM 17.12). Повільне тіло батьківський дедлайн обриває, але OK уже в нього: доставка
                # не повторюється, просто без квитанції — і заявку з сайту не видаляють (ops/retention.py).
                sys.stdout.write('OK\n')
                sys.stdout.flush()
                try:                         # будь-яка вада тіла — лише «без квитанції», ніколи не повтор (рецензія PR 284, M1)
                    got = crm_ref(response.read(4097))
                except Exception:            # noqa: BLE001 — IncompleteRead, обрив, тайм-аут сокета
                    got = None
                if got is not None:
                    sys.stdout.write(f'RECEIPT {got[0]} {int(got[1])}\n')
                return 0
            sys.stdout.write(f'HTTP {response.status}')
            return 11
    except urllib.error.HTTPError as exc:
        sys.stdout.write(f'HTTP {exc.code}')
        return 10 if 400 <= exc.code < 500 and exc.code not in (408, 429) else 11
    except Exception as exc:
        # Only the type name is emitted; error messages may contain URLs/tokens.
        sys.stdout.write(type(exc).__name__)
        return 11


if __name__ == '__main__':
    sys.exit(main())
