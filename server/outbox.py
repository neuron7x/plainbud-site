"""Сталий outbox доставки заявок: канали (Telegram / вебхук CRM), одна спроба через дочірній процес, пакет із повторами
й пульс воркера.

Винесено з server/app.py без зміни поведінки (аудит сервера №11, крок 2). DELIVERY_* і TELEGRAM_API_BASE читаються при
імпорті, тож server/app.py вантажить модуль після load_env() і міграції, як і стояв цей блок. Сховище (db, _db_lock) і
назву бренду передає app.py: імпорт app звідси дав би цикл.
"""
import base64, hashlib, hmac, ipaddress, json, logging, math, os, re, subprocess, sys, threading, time, urllib.error, urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = os.environ.get
log = logging.getLogger('pbt')
# Задає server/app.py одразу після завантаження; до того будь-який доступ до БД падає, а не пише мимо сховища app.
db = _db_lock = public_brand_name = None

# ─── продакшн-адаптери: сталий outbox (SQLite) ───────────
# Заявка приймається по коміту в SQLite; доставка (Telegram / вебхук) — окремий потік, поза запитом: рядок outbox на канал,
# повтори з обмеженою експоненційною затримкою, постійні помилки (4xx, крім 408/429) не повторюються. Перезапуск не губить
# незавершену доставку (стан у БД). Семантика — «щонайменше раз»: падіння між відправкою й записом статусу дасть повтор
# (вебхук несе id заявки для ідемпотентного прийому).
DELIVERY_TIMEOUT = float(ENV('DELIVERY_TIMEOUT') or 8)
if not math.isfinite(DELIVERY_TIMEOUT) or not 0.1 <= DELIVERY_TIMEOUT <= 120:
    raise ValueError('DELIVERY_TIMEOUT must be finite and between 0.1 and 120 seconds')
DELIVERY_CONCURRENCY = int(ENV('DELIVERY_CONCURRENCY') or 4)
if not 1 <= DELIVERY_CONCURRENCY <= 8:
    raise ValueError('DELIVERY_CONCURRENCY must be between 1 and 8')
# 20 спроб ≈ 61 год повторів (30 с·2^(n−1), стеля 6 год): приймач, що лежить вихідні, не губить заявку (було 8 ≈ 64 хв)
DELIVERY_MAX_ATTEMPTS = int(ENV('DELIVERY_MAX_ATTEMPTS') or 20)
if not 1 <= DELIVERY_MAX_ATTEMPTS <= 64:
    raise ValueError('DELIVERY_MAX_ATTEMPTS must be between 1 and 64')
DELIVERY_BACKOFF_S = float(ENV('DELIVERY_BACKOFF_S') or 30)        # 30 с · 2^(n−1), стеля — 6 год
if not math.isfinite(DELIVERY_BACKOFF_S) or not 0.001 <= DELIVERY_BACKOFF_S <= 604800:
    raise ValueError('DELIVERY_BACKOFF_S must be finite and between 0.001 and 604800')
DELIVERY_BACKOFF_MAX_S = 6 * 3600
DELIVERY_POLL_S = float(ENV('DELIVERY_POLL_S') or 30)
if not math.isfinite(DELIVERY_POLL_S) or not 0.01 <= DELIVERY_POLL_S <= 300:
    raise ValueError('DELIVERY_POLL_S must be finite and between 0.01 and 300')
DELIVERY_HEARTBEAT_INTERVAL_S = float(ENV('DELIVERY_HEARTBEAT_INTERVAL_S') or 15)
if not 1 <= DELIVERY_HEARTBEAT_INTERVAL_S <= 60:
    raise ValueError('DELIVERY_HEARTBEAT_INTERVAL_S must be between 1 and 60')
TELEGRAM_API = ENV('TELEGRAM_API_BASE') or 'https://api.telegram.org'
_wake = threading.Event()


class PermanentDeliveryError(Exception):
    pass


_TG_BREAKS = re.compile(r'\r\n|[\r\n\u2028\u2029\x85]')


def _tg_value(v):
    """Значення поля в повідомленні оператору. Багаторядковий коментар лишається багаторядковим, але кожен наступний рядок
    має відступ: рядок клієнта «contact: +380…» не може виглядати як окреме поле заявки (аудит 12.12, CWE-117).
    Відступ — два пробіли: найгірший прийнятий коментар (1000 символів, до 999 переносів) дає ≤ 2000 додаткових символів,
    і повне повідомлення з усіма полями на межах лишається в межах text[:4000] — кінець коментаря не обрізається."""
    return '\n  '.join(_TG_BREAKS.split(str(v)))


def channels():
    out = []
    if ENV('TELEGRAM_BOT_TOKEN') and ENV('TELEGRAM_CHAT_ID'):
        out.append('telegram')
    if ENV('LEAD_WEBHOOK_URL'):
        if ENV('LEAD_WEBHOOK_SECRET'):
            out.append('webhook')
        else:                                   # S11: без секрету підпис HMAC з порожнім ключем нічого не доводить
            log.error('webhook skipped: LEAD_WEBHOOK_SECRET not set')
    return out


class TransientDeliveryError(Exception):
    pass


_DELIVERY_CHILD = ROOT / 'server' / 'delivery_transport.py'
_DELIVERY_CHILD_ENV = {
    'PATH', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
    'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
}


def _safe_outbound_url(url):
    """Never transmit accepted lead PII or Telegram tokens over remote plaintext.

    Local synthetic and same-host adapters may use loopback HTTP. All other
    endpoints require TLS and cannot carry embedded URI credentials.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        _ = parsed.port  # Reject malformed numeric ports.
        if parsed.scheme == 'https':
            return True
        if parsed.hostname == 'localhost':
            return True
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except (ValueError, TypeError):
        return False


# Invalid external endpoints are a startup error, not silently omitted delivery.
for _url in (ENV('LEAD_WEBHOOK_URL'), ENV('TELEGRAM_API_BASE')):
    if _url and not _safe_outbound_url(_url):
        raise ValueError('insecure outbound delivery URL: remote HTTPS required')


# Ключ фірми в довіднику живої CRM (потяг 0154, слово PI 09.12: «позначка джерела для заявок із сайту Плейнбуд»;
# ADR-0030 CRM, розділ «Сайт заявки»). Стала сайту, не з форми; невідомий ключ CRM відхиляє 422 — тому рівно 'plainbud'.
CRM_SITE_KEY = 'plainbud'
# Координати й атрибуція — лише підписаним вебхуком у CRM, не в службовий месенджер (docs/geo/CRM_LEADS_API.md).
TG_PRIVATE = frozenset({'points', 'attribution'})
# Telegram — сторонній сервіс поза нашими серверами. Політика конфіденційності: дані клієнта — лише в системі обліку.
# Тому за замовчуванням сповіщення без даних клієнта: «є нова заявка №, вид». Повний текст — лише TELEGRAM_DETAIL=full
# ПІСЛЯ доповнення політики (docs/drafts/privacy-draft.md, тригер «Telegram»).
TG_KIND = {'rent': 'оренда техніки', 'material': 'сипучі матеріали', 'transport': 'перевезення', 'other': 'інше'}


def send(channel, lead_id, data):
    """One *absolute-deadline* outbound attempt; no unkillable socket threads.

    The Linux child owns DNS, TLS and reading response headers. Parent's
    communicate(timeout) kills and reaps it on deadline, preserving durable
    at-least-once retries even if the receiver already accepted the request.
    Payload/Telegram credentials travel via stdin, never argv or logs.
    """
    if channel == 'telegram':
        brand = public_brand_name()
        if ENV('TELEGRAM_DETAIL') == 'full':
            text = f"{brand} · заявка №{lead_id:06d}\n" + '\n'.join(f"{k}: {_tg_value(v)}" for k, v in data.items() if v not in (None, '') and k not in TG_PRIVATE)
        else:
            text = f"{brand} · нова заявка №{lead_id:06d} · {TG_KIND.get(data.get('type'), 'інше')}\nДеталі — у системі обліку заявок."
        # Telegram Bot API accepts application/json. UTF-8 avoids 12-byte
        # percent-encoding per astral emoji and remains below the child 16-KiB
        # body limit for a 4000-character message (<=16000 UTF-8 bytes).
        body = json.dumps({'chat_id': ENV('TELEGRAM_CHAT_ID'), 'text': text[:4000]},
                          ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        url = f"{TELEGRAM_API}/bot{ENV('TELEGRAM_BOT_TOKEN')}/sendMessage"
        headers = {'Content-Type': 'application/json'}
    elif channel == 'webhook':
        # site — останнім ключем: поле форми з тим самим іменем його не перекриє
        body = json.dumps({'id': lead_id, **data, 'site': CRM_SITE_KEY}, ensure_ascii=False).encode()
        signature = hmac.new(ENV('LEAD_WEBHOOK_SECRET').encode(), body, hashlib.sha256).hexdigest()
        url = ENV('LEAD_WEBHOOK_URL')
        headers = {'Content-Type': 'application/json', 'X-PBT-Signature': signature}
    else:
        raise PermanentDeliveryError(f'unknown channel {channel}')

    if not _safe_outbound_url(url):
        raise PermanentDeliveryError('insecure outbound delivery URL')

    wire = json.dumps({
        'url': url, 'body_b64': base64.b64encode(body).decode('ascii'),
        'headers': headers, 'socket_timeout_s': DELIVERY_TIMEOUT,
    }, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    if len(wire) > 65536:
        raise PermanentDeliveryError('delivery payload too large')

    env = {k: v for k, v in os.environ.items() if k in _DELIVERY_CHILD_ENV}
    env['PBT_PARENT_PID'] = str(os.getpid())
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    try:
        child = subprocess.Popen(
            [sys.executable, str(_DELIVERY_CHILD)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env, close_fds=True)
    except OSError as exc:
        raise TransientDeliveryError(type(exc).__name__) from None
    try:
        reply, _ = child.communicate(wire, timeout=DELIVERY_TIMEOUT)
    except subprocess.TimeoutExpired:
        child.kill()
        late, _ = child.communicate()  # Reap; do not strand a process or an executor slot.
        if late.decode('ascii', errors='replace').split('\n', 1)[0] == 'OK':
            return None                # 2xx уже отримано; повільне тіло — без квитанції, без повтору
        raise TransientDeliveryError('outbound_total_deadline') from None

    status = reply.decode('ascii', errors='replace').strip()
    lines = status.split('\n') if status else []
    if lines and lines[0] == 'OK':           # 2xx отримано — доставлено за будь-якого коду виходу (рецензія PR 284, M1)
        # Квитанція CRM — лише вебхуку, лише точного формату; інакше None (доставлено без квитанції).
        m = re.fullmatch(r'RECEIPT ([1-9][0-9]{0,17}) ([01])', lines[1]) if channel == 'webhook' and len(lines) == 2 else None
        return (int(m.group(1)), m.group(2) == '1') if m else None
    if child.returncode == 10 and re.fullmatch(r'HTTP 4\d{2}', status):
        raise PermanentDeliveryError(status)
    if child.returncode == 11 and re.fullmatch(r'(?:HTTP [1-5]\d{2}|[A-Za-z][A-Za-z0-9_]{0,39})', status):
        raise TransientDeliveryError(status)
    raise TransientDeliveryError('delivery_child_failure')


def _attempt_delivery(row):
    """Network I/O only: no SQLite access from sender threads."""
    _, lead_id, channel, attempts, payload = row
    try:
        got = send(channel, lead_id, json.loads(payload))
        # «new: false» на ПЕРШІЙ спробі — CRM уже мала рядок із цим id сайту до нас: чужа база (dev/live пишуть в одну
        # CRM) або колізія номерів — не квитанція (рецензія PR 284, M2). На повторі new:false — нормальна ідемпотентність.
        ref = got[0] if isinstance(got, tuple) and type(got[0]) is int and got[0] > 0 and (got[1] or attempts > 0) else None
        return None, False, ref
    except PermanentDeliveryError as e:
        return str(e), True, None
    except TransientDeliveryError as e:
        return str(e), False, None
    except Exception as e:  # noqa: BLE001
        return type(e).__name__ + (f' {e.code}' if isinstance(e, urllib.error.HTTPError) else ''), False, None


def _completed_with_heartbeat(tasks, heartbeat):
    """Yield completed network futures and refresh worker activity while waiting.

    No SQLite lock is held while waiting. The callback is called on completion
    and on bounded timeout; heartbeat means worker activity, never CRM success.
    """
    if heartbeat is None:
        yield from as_completed(tasks)
        return
    pending = set(tasks)
    while pending:
        done, pending = wait(pending, timeout=DELIVERY_HEARTBEAT_INTERVAL_S,
                             return_when=FIRST_COMPLETED)
        heartbeat()
        yield from done


def deliver_due(now=None, heartbeat=None):
    """One bounded outbox batch; apply results as they complete (at-least-once after crash)."""
    now = now or time.time()
    with _db_lock:
        c = db()
        rows = c.execute("SELECT o.id, o.lead_id, o.channel, o.attempts, l.payload FROM outbox o JOIN leads l ON l.id = o.lead_id "
                         # next_at далі за стелю паузи — неможливий без стрибка годинника назад: такий запис уже час слати
                         # спершу свіжі (attempts = 0): повтори й досилання по квитанцію не відсувають нову заявку (рецензія PR 284)
                         "WHERE o.status = 'pending' AND (o.next_at <= ? OR o.next_at > ? + ?) ORDER BY o.attempts, o.id LIMIT 50",
                         (now, now, DELIVERY_BACKOFF_MAX_S)).fetchall()
        c.close()
    if not rows:
        return 0
    # At most 50 queued and at most 8 in-flight network requests. The sole
    # delivery worker owns this batch; never hold _db_lock across network I/O.
    with ThreadPoolExecutor(max_workers=DELIVERY_CONCURRENCY, thread_name_prefix='pbt-delivery') as executor:
        tasks = {executor.submit(_attempt_delivery, row): row for row in rows}
        for task in _completed_with_heartbeat(tasks, heartbeat):
            oid, lead_id, ch, att, _ = tasks[task]
            err, permanent, ref = task.result()
            att += 1
            t = time.time()
            with _db_lock:
                c = db()
                try:
                    if err is None:
                        # crm_ref — квитанція CRM ({"ok":true,"id":N} у тілі 2xx, після commit); лише вона дає ops/retention.py
                        # право видалити заявку з сайту. NULL — доставлено за заголовками, без доказу збереження.
                        c.execute("UPDATE outbox SET status='delivered', attempts=?, last_at=?, last_error=NULL, delivered_at=?, crm_ref=? WHERE id=?",
                                  (att, t, datetime.now(timezone.utc).isoformat(), ref, oid))
                        sent = [r[0] for r in c.execute("SELECT channel FROM outbox WHERE lead_id=? AND status='delivered' ORDER BY id", (lead_id,))]
                        c.execute('UPDATE leads SET delivered=? WHERE id=?', (','.join(sent), lead_id))
                        log.info('delivery ok lead=%s channel=%s attempt=%s', lead_id, ch, att)
                    elif permanent or att >= DELIVERY_MAX_ATTEMPTS:
                        c.execute("UPDATE outbox SET status='failed', attempts=?, last_at=?, last_error=? WHERE id=?", (att, t, err, oid))
                        log.error('delivery FAILED lead=%s channel=%s attempts=%s err=%s', lead_id, ch, att, err)
                    else:
                        nxt = t + min(DELIVERY_BACKOFF_S * 2 ** (att - 1), DELIVERY_BACKOFF_MAX_S)
                        c.execute('UPDATE outbox SET attempts=?, last_at=?, last_error=?, next_at=? WHERE id=?', (att, t, err, nxt, oid))
                        log.warning('delivery retry lead=%s channel=%s attempt=%s err=%s', lead_id, ch, att, err)
                    c.commit()
                finally:
                    c.close()
    return len(rows)


def _record_worker_heartbeat():
    """Durable *thread activity* marker; never misrepresent as downstream success."""
    with _db_lock:
        c = db()
        try:
            c.execute("""INSERT INTO runtime_heartbeat(name, observed_at)
                         VALUES('delivery', ?)
                         ON CONFLICT(name) DO UPDATE SET observed_at=excluded.observed_at""",
                      (time.time(),))
            c.commit()
        finally:
            c.close()


def delivery_worker():
    last_heartbeat = float('-inf')

    def heartbeat_if_due():
        nonlocal last_heartbeat
        if time.monotonic() - last_heartbeat < DELIVERY_HEARTBEAT_INTERVAL_S:
            return
        try:
            _record_worker_heartbeat()
            last_heartbeat = time.monotonic()
        except Exception as e:  # noqa: BLE001
            log.error('delivery heartbeat error %s', type(e).__name__)

    while True:
        heartbeat_if_due()
        try:
            # Maintain liveness through each 50-row batch and continuously
            # draining backlog. Never wait for all outbound futures to finish.
            while deliver_due(heartbeat=heartbeat_if_due) == 50:
                heartbeat_if_due()
        except Exception as e:  # noqa: BLE001
            log.error('delivery worker error %s', type(e).__name__)
        heartbeat_if_due()
        # Wake often enough to record heartbeat even without new requests.
        _wake.wait(min(DELIVERY_POLL_S, DELIVERY_HEARTBEAT_INTERVAL_S))
        _wake.clear()
