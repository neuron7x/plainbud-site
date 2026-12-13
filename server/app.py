#!/usr/bin/env python3
"""ПЛЕЙНБУД — статичний фронтенд + API заявок (успадковано з lube-avto server/app.py, доменні поля замінено).

Лише stdlib. Заявка вважається прийнятою ТІЛЬКИ після запису в SQLite.
Продакшн-адаптери (Telegram / вебхук CRM) — з env, після запису, помилки логуються.
Безпека (OWASP Input Validation / CSRF): JSON-only, ліміт тіла, allowlist для
скінченних полів, нормалізація, довжини, honeypot, rate limit, перевірка Origin.
"""
import base64, email.utils, fcntl, functools, gzip, hashlib, hmac, io, ipaddress, json, logging, logging.handlers, math, os, posixpath, re, sqlite3, subprocess, sys, threading, time, urllib.parse, urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from . import domain as _domain
else:
    # Entrypoint і завантаження за шляхом беруть домен з тієї самої інсталяції.
    _domain_spec = spec_from_file_location('_pbt_lead_domain', ROOT / 'server' / 'domain.py')
    if _domain_spec is None or _domain_spec.loader is None:
        raise ImportError('Cannot load the installed lead domain')
    _domain = module_from_spec(_domain_spec)
    _domain_spec.loader.exec_module(_domain)

# Асистент заявок 24/7 (server/assistant.py): та сама схема завантаження, що й домен. Каталог — web/js/data.js; без нього
# асистент вимкнений (503), а сайт і форма працюють як раніше.
if __package__:
    from . import assistant as _assist
else:
    _assist_spec = spec_from_file_location('_pbt_assistant', ROOT / 'server' / 'assistant.py')
    if _assist_spec is None or _assist_spec.loader is None:
        raise ImportError('Cannot load the installed assistant')
    _assist = module_from_spec(_assist_spec)
    _assist_spec.loader.exec_module(_assist)
try:
    _assist.bind(_domain, _assist.load_catalog(ROOT / 'web' / 'js' / 'data.js'))
    ASSIST_READY = True
except (OSError, ValueError):
    ASSIST_READY = False
ASSIST_MAX_BODY = 24 * 1024     # історія до 20 реплік по ≤ 800 символів кирилицею

# Карта-інструмент (docs/geo/SPEC.md): server/geo.py — фасад над локальним рушієм маршрутів і файлами геоданих.
# Немає даних чи рушія — /api/geo/* відповідає 503, решта сайту працює як раніше.
def _load_sibling(name):
    spec = spec_from_file_location(f'_pbt_{name}', ROOT / 'server' / f'{name}.py')
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load the installed {name}')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __package__:
    from . import geo as _geo, geodesy as _geodesy, logistics_api as _logistics_api
else:
    _geo, _geodesy, _logistics_api = _load_sibling('geo'), _load_sibling('geodesy'), _load_sibling('logistics_api')

CTRL = _domain.CTRL
KYIV = _domain.KYIV
METHODS = _domain.METHODS
MSG = _domain.MSG
MSG_SUBJECT = _domain.MSG_SUBJECT
TYPES = _domain.TYPES
_contact = _domain._contact
_date = _domain._date
_int = _domain._int
clean = _domain.clean
date_allowed = _domain.date_allowed
kyiv_date = _domain.kyiv_date
validate = _domain.validate

WEB = ROOT / 'web'
# Каталог стану (журнал, сіль IP, база за замовчуванням): PBT_DATA_DIR з оточення процесу, інакше <repo>/data як і раніше.
# Береться ДО .env навмисно: шлях до стану — властивість розгортання (systemd/тести), а не файла в робочому дереві.
DATA = Path(os.environ.get('PBT_DATA_DIR') or ROOT / 'data').resolve()
CONFIG = ROOT / 'config' / 'business.json'
os.umask(0o077)  # PII, logs and SQLite sidecars must not inherit permissive host modes.
DATA.mkdir(mode=0o700, exist_ok=True)
DATA.chmod(0o700)


def load_env():
    """Файл оточення: PBT_ENV_FILE, типово <сайт>/.env. Явний шлях потрібен тестам (os.devnull — жодного файла):
    інакше .env із дерева, де біжать тести, повертав би в процес ключі й адреси живого сайту."""
    f = Path(os.environ.get('PBT_ENV_FILE') or ROOT / '.env')
    if f.exists():
        for line in f.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
ENV = os.environ.get
GEO_DIR = Path(ENV('GEO_DIR') or DATA / 'geo')        # ukraine.pmtiles, places.json, manifest.json — реліз geo-* (ops/geo)
GEO_TILES_PATH = '/geo/ukraine.pmtiles'
GEO_RANGE_MAX = 8 * 1024 * 1024
GEO_RESTRICTIONS_PATH = '/geo/restrictions.json'
GLYPH_RANGE = re.compile(r'/fonts/glyphs/Noto Sans (?:Regular|Medium)/(?:\d{1,5})-(?:\d{1,5})\.pbf')
_geo.bind(_geodesy, GEO_DIR, ENV('GEO_ENGINE_URL') or 'http://127.0.0.1:4181')
class _OneLineFormatter(logging.Formatter):
    """Один запис = один рядок: CR/LF та інші розривачі рядка в повідомленні (зокрема з obs-fold заголовків клієнта)
    екрануються, тож клієнт не може підробити окремий запис журналу (ops/restore.py читає з нього 'lead stored id=N')."""
    BREAK = re.compile(r'[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029]')

    def format(self, record):
        return self.BREAK.sub(lambda m: m.group().encode('unicode_escape').decode('ascii'), super().format(record))


# LOG_MAX_MB > 0 — власна ротація (user-юніт на спільному /home без logrotate): ≤ (1+5)·LOG_MAX_MB на диску;
# 0 — як було: зовнішній logrotate copytruncate (ops/deploy/logrotate.pbt-site). .1 лишається нестисненим для ops/restore.py.
LOG_MAX_MB = float(ENV('LOG_MAX_MB') or 0)
if not math.isfinite(LOG_MAX_MB) or not 0 <= LOG_MAX_MB <= 1024:
    raise ValueError('LOG_MAX_MB must be finite and between 0 and 1024')
_log_h = (logging.handlers.RotatingFileHandler(DATA / 'server.log', maxBytes=int(LOG_MAX_MB * 1024 * 1024), backupCount=5)
          if LOG_MAX_MB else logging.FileHandler(DATA / 'server.log'))
os.fchmod(_log_h.stream.fileno(), 0o600)
_log_h.setFormatter(_OneLineFormatter('%(asctime)s %(levelname)s %(message)s'))
logging.basicConfig(level=logging.INFO, handlers=[_log_h])
log = logging.getLogger('pbt')

def _ip_salt():
    """S10: без IP_HASH_SALT хеш IP солився константою — простір IPv4 перебирається за хвилини. Тепер — випадкова сіль,
    збережена один раз у data/.ip_salt (0600)."""
    if ENV('IP_HASH_SALT'):
        return ENV('IP_HASH_SALT')
    f = DATA / '.ip_salt'
    if not f.exists():
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as h:
            h.write(os.urandom(24).hex())
    return f.read_text().strip()


IP_SALT = _ip_salt()


def _ip_hash(ip):
    """Keyed pseudonymous client identifier; never write a raw address to logs."""
    return hmac.new(IP_SALT.encode(), ip.encode(), hashlib.sha256).hexdigest()[:16]


MAX_BODY = 8 * 1024

# ─── сховище ─────────────────────────────────────────────
DB = Path(ENV('LEAD_DB') or DATA / 'leads.db')
for _suffix in ('', '-wal', '-shm', '-journal'):
    _private_db_file = Path(f'{DB}{_suffix}')
    if _private_db_file.is_file():
        _private_db_file.chmod(0o600)
_db_lock = threading.Lock()


def db(timeout=10):
    c = sqlite3.connect(DB, timeout=timeout)
    try:
        # Both are per-connection, no-ops inside a transaction, and must precede any statement.
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA synchronous=FULL')  # HTTP 201 relies on commit durability.
        if c.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
            raise sqlite3.DatabaseError('foreign_keys enforcement unavailable')
        c.execute('''CREATE TABLE IF NOT EXISTS leads(
            id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL, type TEXT NOT NULL,
            payload TEXT NOT NULL, ip_hash TEXT, ua TEXT, delivered TEXT)''')
    except BaseException:
        c.close()
        raise
    return c


def migrate(timeout=10):
    """Адитивна міграція (старі рядки й старі бази лишаються валідними): ключ ідемпотентності + відбиток корисного навантаження
    на заявці (унікальність — рівнем БД, частковий індекс: у старих рядків NULL) і outbox доставки — рядок на (заявка, канал).

    Atomic: SQLite DDL is transactional, so a failure leaves the previous schema intact.
    Legacy foreign-key violations are reported, never repaired or deleted: enforcement applies
    to new writes, and reconciling an old anomaly is an operator decision (ops/outbox_health.py).
    """
    c = db(timeout)
    try:
        c.execute('BEGIN IMMEDIATE')
        cols = {r[1] for r in c.execute('PRAGMA table_info(leads)')}
        for col in ('idem_key', 'payload_hash'):
            if col not in cols:
                c.execute(f'ALTER TABLE leads ADD COLUMN {col} TEXT')
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS leads_idem_key ON leads(idem_key) WHERE idem_key IS NOT NULL')
        c.execute('''CREATE TABLE IF NOT EXISTS outbox(
            id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER NOT NULL REFERENCES leads(id), channel TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL DEFAULT 0,
            last_at REAL, last_error TEXT, delivered_at TEXT, UNIQUE(lead_id, channel))''')
        c.execute("CREATE INDEX IF NOT EXISTS outbox_due ON outbox(status, next_at)")
        c.execute("""CREATE TABLE IF NOT EXISTS runtime_heartbeat(
            name TEXT PRIMARY KEY, observed_at REAL NOT NULL)""")
        c.commit()
        violations = {}
        for table, *_ in c.execute('PRAGMA foreign_key_check'):
            violations[table] = violations.get(table, 0) + 1
        for table, count in sorted(violations.items()):
            log.error('legacy foreign key violations=%s table=%s', count, table)
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


_schema_ok = threading.Event()   # OPS-3: міграція пройшла; до того /api/lead → 503, health → db false


def _try_migrate(timeout):
    try:
        with _db_lock:
            migrate(timeout)
        _schema_ok.set(); return True
    except sqlite3.Error as e:  # Includes a corrupt file: static site stays up, /api/lead answers 503.
        log.error('migrate failed err=%s %s', type(e).__name__, e); return False


def migrate_retry_worker():
    while not _try_migrate(10):
        time.sleep(5)


# OPS-3: лок БД на старті не валить процес (раніше — OperationalError на імпорті, лягала й статика): обмежені спроби,
# далі сервер стартує, а міграція повторюється у фоні (main).
_single_process_guard = []


def _take_guard():
    """Rate limits and the delivery worker live in one process's memory. A second server on the same
    database would silently double every quota, and ops/restore.py holds this lock while it swaps files.
    A kernel lock: SIGKILL releases it, leaving nothing to clean up. Taken before the first write."""
    try:
        fd = os.open(f'{DB}.server-lock', os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        log.error('single_process_guard unavailable err=%s', type(e).__name__)
        return 'unavailable'
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return 'contended'
    _single_process_guard.append(fd)
    return 'held'


_guard_state = _take_guard()
# Without the guard nothing may write: not schema, not leads. Static pages still serve, /api/lead answers 503.
if _guard_state == 'held':
    for _i in range(int(ENV('MIGRATE_BOOT_ATTEMPTS') or 3)):
        if _try_migrate(2):
            break
        time.sleep(0.5)

# ─── rate limit на IP: POST /api/lead (кошик 'any' — кожна спроба, 'lead'/'lead_day' — прийняті заявки).
#     GET статики й /api/config не лімітуються; /api/health має власний глобальний бар'єр (HEALTH_TTL_S нижче) ───
_hits, _hits_lock = {}, threading.RLock()
# One identity per client, independently of its three quota buckets; insertion order = least recently seen first.
_active_ips = {}
RATE_IP_CAP = int(ENV('RATE_IP_CAP') or 8192)
if RATE_IP_CAP < 1:
    raise ValueError('RATE_IP_CAP must be positive')
# Keep evicted quota histories in a second bounded tier.  At its capacity a
# new identity is refused until an existing history expires; otherwise an
# attacker could reset another client's quota merely by rotating identities.
RATE_OVERFLOW_CAP = int(ENV('RATE_OVERFLOW_CAP') or 32768)
if RATE_OVERFLOW_CAP < 1:
    raise ValueError('RATE_OVERFLOW_CAP must be positive')
_overflow = {}
# Аудит 10.12 (H2): коли обидва яруси повні, нову ідентичність раніше відкидали (429 усім новим відвідувачам — 65 536 /64
# з однієї /48 вистачало, щоб зупинити прийом заявок). Тепер вона потрапляє в агрегатну квоту своєї мережі (/24 IPv4,
# /48 IPv6): ротація адрес однієї мережі зливається в ОДНУ квоту, а клієнти інших мереж і далі отримують власні.
RATE_AGG_CAP = int(ENV('RATE_AGG_CAP') or 4096)
if RATE_AGG_CAP < 1:
    raise ValueError('RATE_AGG_CAP must be positive')
_agg = {}
LIMITS = {'any': (int(ENV('RATE_ANY_10MIN') or 60), 600), 'geo': (int(ENV('RATE_GEO_10MIN') or 240), 600), 'lead': (int(ENV('RATE_LEAD_10MIN') or 5), 600),
          'lead_day': (int(ENV('RATE_LEAD_DAY') or 30), 86400)}
_BUCKETS = tuple(LIMITS)


_last_prune = [0.0]
_last_pressure_prune = [0.0]


def _prune(now, force=False):
    """S3: словник лімітів не росте без меж — ключі з порожнім вікном видаляються (не частіше ніж раз на хвилину)."""
    if not force and now - _last_prune[0] < 60:
        return
    _last_prune[0] = now
    for key in [k for k, ts in _hits.items() if not ts or now - ts[-1] >= LIMITS[k[1]][1]]:
        del _hits[key]
    live = {ip for ip, _ in _hits}
    for ip in [ip for ip in _active_ips if ip not in live]:
        del _active_ips[ip]
    for key in [k for k in _agg if k not in live]:
        del _agg[key]
    for ip, values in list(_overflow.items()):
        kept = tuple(ts if ts and now - ts[-1] < LIMITS[b][1] else None
                     for b, ts in zip(_BUCKETS, values))
        if any(kept):
            _overflow[ip] = kept
        else:
            del _overflow[ip]


def rate_identity(ip):
    """IPv6 clients are limited per /64: one subscriber routinely owns the whole prefix, so per-address keys would
    let a single sender mint unlimited identities. IPv4 (and anything unparsable) stays per address."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6:
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f'{addr}/64', strict=False))
    return str(addr)


def _history(ip, bucket):
    if ip in _overflow:
        return _overflow[ip][_BUCKETS.index(bucket)] or []
    return _hits.get((ip, bucket), [])


def _touch(ip, now):
    """Move an identity to the hot tier without ever discarding live quotas."""
    if ip in _active_ips:
        _active_ips.pop(ip)
        _active_ips[ip] = None
        return True
    restored = _overflow.pop(ip, None)
    if len(_active_ips) >= RATE_IP_CAP:
        if len(_overflow) >= RATE_OVERFLOW_CAP and now - _last_pressure_prune[0] >= 1:
            _last_pressure_prune[0] = now
            _prune(now, force=True)
        if len(_active_ips) >= RATE_IP_CAP and len(_overflow) >= RATE_OVERFLOW_CAP:
            return False
        if len(_active_ips) >= RATE_IP_CAP:
            old = next(iter(_active_ips))
            del _active_ips[old]
            values = tuple(_hits.pop((old, b), None) for b in _BUCKETS)
            if any(values):
                _overflow[old] = values
    _active_ips[ip] = None
    if restored is not None:
        for b, values in zip(_BUCKETS, restored):
            if values:
                _hits[(ip, b)] = values
    return True


def _aggregate(ip):
    try:
        addr = ipaddress.ip_address(ip.split('/', 1)[0])
    except ValueError:
        return 'agg:' + ip
    return 'agg:' + str(ipaddress.ip_network(f'{addr}/{48 if addr.version == 6 else 24}', strict=False))


def _touch_agg(key):
    _agg.pop(key, None)
    if len(_agg) >= RATE_AGG_CAP:                       # найдавніша агрегатна квота поступається місцем
        old = next(iter(_agg))
        del _agg[old]
        for b in _BUCKETS:
            _hits.pop((old, b), None)
    _agg[key] = None


def _quota_key(ip, now):
    """Ключ квоти: власна ідентичність, якщо вона вже в ярусах або для неї є місце; інакше — агрегат мережі."""
    if ip in _active_ips or ip in _overflow:
        return ip
    agg = _aggregate(ip)
    if agg in _agg or not _touch(ip, now):
        _touch_agg(agg)
        return agg
    return ip


def rate_ok(ip, *buckets, commit=True):
    ip = rate_identity(ip)
    with _hits_lock:
        # Quota windows measure elapsed time, independent of wall-clock steps.
        # Read after acquiring the lock to preserve timestamp ordering.
        now = time.monotonic()
        _prune(now)
        key = _quota_key(ip, now)
        for b in buckets:
            lim, win = LIMITS[b]
            if len([t for t in _history(key, b) if now - t < win]) >= lim:
                return False
        if key == ip and not _touch(ip, now):
            return False
        ip = key
        if commit:
            for b in buckets:
                _hits[(ip, b)] = [t for t in _hits.get((ip, b), []) if now - t < LIMITS[b][1]] + [now]
        return True


def rate_commit(ip, *buckets):
    """OPS-4: списати квоту після успішного запису (без повторної перевірки — заявка вже прийнята)."""
    ip = rate_identity(ip)
    with _hits_lock:
        now = time.monotonic()
        if ip not in _active_ips and ip not in _overflow and _aggregate(ip) in _agg:
            ip = _aggregate(ip)
            _touch_agg(ip)
        elif not _touch(ip, now):
            raise RuntimeError('quota identity was not reserved before durable write')
        for b in buckets:
            _hits[(ip, b)] = [t for t in _hits.get((ip, b), []) if now - t < LIMITS[b][1]] + [now]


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
HEALTH_MIN_FREE_MB = float(ENV('HEALTH_MIN_FREE_MB') or 50)
if not math.isfinite(HEALTH_MIN_FREE_MB) or HEALTH_MIN_FREE_MB < 0:
    raise ValueError('HEALTH_MIN_FREE_MB must be finite and non-negative')
# Аудит 2 (D2): кожен GET /api/health відкривав SQLite і писав під глобальним _db_lock — флуд health ставив у чергу заявки.
# Тепер справжня перевірка сховища — не частіше ніж раз на HEALTH_TTL_S для всіх клієнтів разом (single-flight),
# решта отримує той самий свіжий результат. Сторож опитує раз на хвилину — TTL 1 с його не стосується.
HEALTH_TTL_S = float(ENV('HEALTH_TTL_S') or 1.0)
if not math.isfinite(HEALTH_TTL_S) or not 0 <= HEALTH_TTL_S <= 10:
    raise ValueError('HEALTH_TTL_S must be finite and between 0 and 10')
_health_lock, _health_last = threading.Lock(), [float('-inf'), None]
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


def send(channel, lead_id, data):
    """One *absolute-deadline* outbound attempt; no unkillable socket threads.

    The Linux child owns DNS, TLS and reading response headers. Parent's
    communicate(timeout) kills and reaps it on deadline, preserving durable
    at-least-once retries even if the receiver already accepted the request.
    Payload/Telegram credentials travel via stdin, never argv or logs.
    """
    if channel == 'telegram':
        brand = public_brand_name()
        text = f"{brand} · заявка №{lead_id:06d}\n" + '\n'.join(f"{k}: {_tg_value(v)}" for k, v in data.items() if v not in (None, ''))
        # Telegram Bot API accepts application/json. UTF-8 avoids 12-byte
        # percent-encoding per astral emoji and remains below the child 16-KiB
        # body limit for a 4000-character message (<=16000 UTF-8 bytes).
        body = json.dumps({'chat_id': ENV('TELEGRAM_CHAT_ID'), 'text': text[:4000]},
                          ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        url = f"{TELEGRAM_API}/bot{ENV('TELEGRAM_BOT_TOKEN')}/sendMessage"
        headers = {'Content-Type': 'application/json'}
    elif channel == 'webhook':
        body = json.dumps({'id': lead_id, **data}, ensure_ascii=False).encode()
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
        child.communicate()  # Reap; do not strand a process or an executor slot.
        raise TransientDeliveryError('outbound_total_deadline') from None

    status = reply.decode('ascii', errors='replace').strip()
    if child.returncode == 0 and not status:
        return
    if child.returncode == 10 and re.fullmatch(r'HTTP 4\d{2}', status):
        raise PermanentDeliveryError(status)
    if child.returncode == 11 and re.fullmatch(r'(?:HTTP [1-5]\d{2}|[A-Za-z][A-Za-z0-9_]{0,39})', status):
        raise TransientDeliveryError(status)
    raise TransientDeliveryError('delivery_child_failure')


def _attempt_delivery(row):
    """Network I/O only: no SQLite access from sender threads."""
    _, lead_id, channel, _, payload = row
    try:
        send(channel, lead_id, json.loads(payload))
        return None, False
    except PermanentDeliveryError as e:
        return str(e), True
    except TransientDeliveryError as e:
        return str(e), False
    except Exception as e:  # noqa: BLE001
        return type(e).__name__ + (f' {e.code}' if isinstance(e, urllib.error.HTTPError) else ''), False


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
                         "WHERE o.status = 'pending' AND (o.next_at <= ? OR o.next_at > ? + ?) ORDER BY o.id LIMIT 50",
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
            err, permanent = task.result()
            att += 1
            t = time.time()
            with _db_lock:
                c = db()
                try:
                    if err is None:
                        c.execute("UPDATE outbox SET status='delivered', attempts=?, last_at=?, last_error=NULL, delivered_at=? WHERE id=?",
                                  (att, t, datetime.now(timezone.utc).isoformat(), oid))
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


def public_config():
    try:
        c = json.loads(CONFIG.read_text(encoding='utf-8'))
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(c, dict):
        return {}
    c.pop('_status', None)
    return c


def public_brand_name():
    """Missing identity must not interrupt startup or lead delivery."""
    brand = public_config().get('brand')
    name = brand.get('name') if isinstance(brand, dict) else None
    return name if isinstance(name, str) and name.strip() else 'Сайт'


# ─── HTTP ────────────────────────────────────────────────
def _inline_script_hashes():
    """S5: CSP без 'unsafe-inline' для скриптів — дозволено лише точні вбудовані скрипти сторінок (sha256)."""
    out = set()
    for f in WEB.glob('*.html'):
        for m in re.finditer(r'<script>(.*?)</script>', f.read_text(encoding='utf-8'), re.S):
            out.add("'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'")
    return ' '.join(sorted(out))


WEB_REAL = os.path.realpath(WEB)


def in_web(path):
    """Реальний (після розіменування symlink) шлях — сам web/ або його нащадок. Порівняння з роздільником: 'web_x' не є нащадком 'web'."""
    try:
        real = os.path.realpath(path)
    except ValueError:                           # %00 або непарний сурогат у шляху: ОС такого імені не приймає — файла немає
        return False
    return real == WEB_REAL or real.startswith(WEB_REAL + os.sep)


SEC_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'X-Frame-Options': 'DENY',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self'; "
                               f"script-src 'self' {_inline_script_hashes()}; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; "
                               "object-src 'none'; require-trusted-types-for 'script'; trusted-types pbt",
}


def trusted_proxy_peer(peer):
    """S14: заголовки проксі (X-Forwarded-For/-Proto) довіряються лише за явного TRUST_PROXY=1 (конфіг розгортання: ops/systemd,
    Tailscale Funnel) і лише від loopback-піра. Раніше довіра була увімкнена кодом за замовчуванням → без проксі клієнт сам обирав
    собі ідентичність для лімітів."""
    return peer in ('127.0.0.1', '::1') and (ENV('TRUST_PROXY') or '0') == '1'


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


# Аудит 10.12 (H1): тайм-аут сокета обмежує лише бездіяльність — клієнт, що читає по 64 КБ раз на 19 с, тримав потік
# годинами, і 128 таких запитів займали всі слоти. Відповідь медіа тепер має абсолютний дедлайн (база + обсяг / мінімальна
# швидкість), а один клієнт — не більше MEDIA_PER_CLIENT одночасних відповідей медіа.
MEDIA_BASE_S = float(ENV('MEDIA_BASE_S') or 30)
MEDIA_MIN_RATE = float(ENV('MEDIA_MIN_RATE') or 16384)          # байт/с: 2G-клієнт ≈ 30 КБ/с ще встигає
MEDIA_PER_CLIENT = int(ENV('MEDIA_PER_CLIENT') or 12)
if not (math.isfinite(MEDIA_BASE_S) and MEDIA_BASE_S > 0 and math.isfinite(MEDIA_MIN_RATE) and MEDIA_MIN_RATE > 0
        and 1 <= MEDIA_PER_CLIENT <= 200):
    raise ValueError('MEDIA_BASE_S, MEDIA_MIN_RATE must be positive; MEDIA_PER_CLIENT 1..200')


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


# Аудит 13.12 (H1, ч. 2): глобальна стеля MAX_CONNECTIONS спільна — один клієнт, що тримає 128 з'єднань (повільні заголовки,
# недосланий POST), забирав усі слоти. Тепер одна ідентичність (rate_identity) — не більше CONN_PER_CLIENT одночасних
# з'єднань: прямий пір рахується від прийому (Server), клієнт за довіреним проксі — від заголовків (Handler.parse_request).
CONN_PER_CLIENT = int(ENV('CONN_PER_CLIENT') or 32)
if not 1 <= CONN_PER_CLIENT <= 200:
    raise ValueError('CONN_PER_CLIENT must be 1..200')
_conns = PerClient(CONN_PER_CLIENT)

_media = PerClient(MEDIA_PER_CLIENT)                           # спільний лічильник /media/ і тайлів карти
media_acquire, media_release = _media.acquire, _media.release

# Запити карти, що йдуть у рушій маршрутів (спільний дедлайн GEO_DEADLINE_S на запит), мають стелю одночасності: від одного клієнта й з усього
# сайту. Понад стелю — негайна відмова, а не черга: потік-з'єднання повертається статиці й заявкам (аудит 12.12).
GEO_ENGINE_CALLS = frozenset({'route', 'locate', 'iso'})
GEO_PER_CLIENT = int(ENV('GEO_PER_CLIENT') or 6)                # клік = locate + route, далі зона; запас на швидкі кліки
GEO_PARALLEL = int(ENV('GEO_PARALLEL') or 12)
GEO_DEADLINE_S = float(ENV('GEO_DEADLINE_S') or 8)          # усі виклики рушія одного запиту разом (server/geo.py: begin)
if not (1 <= GEO_PER_CLIENT <= GEO_PARALLEL <= 64):
    raise ValueError('GEO_PER_CLIENT 1..GEO_PARALLEL, GEO_PARALLEL ..64')
_geo_clients, _geo_slots = PerClient(GEO_PER_CLIENT), threading.BoundedSemaphore(GEO_PARALLEL)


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


class Handler(SimpleHTTPRequestHandler):
    server_version = 'pbt'
    sys_version = ''
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, '.webp': 'image/webp', '.avif': 'image/avif',
                      '.woff2': 'font/woff2', '.json': 'application/json', '.webm': 'video/webm', '.mp4': 'video/mp4',
                      '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml',
                      '.mjs': 'text/javascript', '.pbf': 'application/x-protobuf'}

    timeout = float(ENV('REQUEST_TIMEOUT') or 20)   # S7: bounded per-socket inactivity
    header_timeout = float(ENV('HEADER_TIMEOUT') or 10)   # SEC-1: absolute total header budget
    body_timeout = float(ENV('REQUEST_BODY_DEADLINE') or 10)  # R1: absolute body budget
    if not math.isfinite(timeout) or not 0.1 <= timeout <= 120:
        raise ValueError('REQUEST_TIMEOUT must be finite and between 0.1 and 120')
    if not math.isfinite(header_timeout) or not 0.1 <= header_timeout <= 60:
        raise ValueError('HEADER_TIMEOUT must be finite and between 0.1 and 60')
    if not 0.1 <= body_timeout <= 60:
        raise ValueError('REQUEST_BODY_DEADLINE must be between 0.1 and 60 seconds')
    _hdr_deadline = None
    _body_deadline = None
    _conn_who = None

    def setup(self):
        super().setup()
        self.rfile = io.BufferedReader(_HeaderDeadlineReader(self))

    def handle_one_request(self):
        self._vary_encoding = False
        self._t0 = time.monotonic()
        self._hdr_deadline, self._hdr_expired, self._hdr_bytes = time.monotonic() + self.header_timeout, False, 0
        try:
            super().handle_one_request()      # stdlib ковтає TimeoutError і мовчки закриває з'єднання
        finally:
            self._disarm()
            who, self._conn_who = self._conn_who, None
            if who is not None:
                _conns.release(who)
        if self._hdr_expired and self._hdr_bytes:   # почав запит, не встиг за бюджет → 408 (без байтів — тихе закриття, як було)
            self.close_connection = True
            for a, v in (('requestline', ''), ('command', None)):
                if not hasattr(self, a):
                    setattr(self, a, v)
            try:
                self.send_error(HTTPStatus.REQUEST_TIMEOUT)
                self.wfile.flush()
            except OSError:
                pass

    def _disarm(self):
        if self._hdr_deadline is not None:
            self._hdr_deadline = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass

    def parse_request(self):
        ok = super().parse_request()
        self._disarm()                        # тіло (POST) читається вже з поштучним timeout, не з бюджетом заголовків
        if ok and self.behind_trusted_proxy():   # за проксі всі з'єднання з loopback: ідентичність — лише із заголовків
            who = rate_identity(self.client_ip())
            if not _conns.acquire(who):
                log.warning('connection refused: %s per-client connections ip_hash=%s', CONN_PER_CLIENT, _ip_hash(who))
                self.close_connection = True
                self.send_json(503, {'ok': False, 'error': 'busy'}, headers=(('Retry-After', '2'),))
                return False
            self._conn_who = who              # звільняє finally в handle_one_request
        return ok

    def send_response_only(self, code, message=None):
        self._status = code                   # SEC-3: Cache-Control залежить від статусу
        super().send_response_only(code, message)

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WEB), **k)

    def send_head(self):
        """S13: статика — лише файли, чий РЕАЛЬНИЙ шлях усередині web/. SimpleHTTPRequestHandler іде за символьними посиланнями:
        web/x → ../secret віддавав зовнішній файл (200). Тепер — 404 (без розкриття структури ФС). Діє для GET і HEAD."""
        if not in_web(self.translate_path(self.path)):
            self.send_error(404)
            return None
        if self.url_path().startswith('/media/'):
            who = rate_identity(self.client_ip())
            if not media_acquire(who):
                log.warning('media rejected: %s concurrent responses ip_hash=%s', MEDIA_PER_CLIENT, _ip_hash(who))
                self.send_response(429); self.send_header('Retry-After', '2'); self.send_header('Content-Length', '0')
                self.end_headers(); self.close_connection = True
                return None
            try:
                body = self.send_media(lambda: media_release(who))
            except BaseException:
                media_release(who)
                raise
            if body is None:
                media_release(who)
            return body
        return super().send_head()

    RANGE = re.compile(r'bytes=([0-9]*)-([0-9]*)$', re.I)      # одиниця діапазону нечутлива до регістру (RFC 9110 §14.1)

    @staticmethod
    def _bounded_range_number(value, size):
        """Normalized decimal strings need no unbounded integer conversion."""
        limit = str(size)
        return size if (len(value), value) >= (len(limit), limit) else int(value)

    def url_path(self):
        """Нормалізований шлях запиту (як його бачить translate_path): /media/../js/x.js → /js/x.js. Гілки статики й кешу — лише за ним."""
        p = posixpath.normpath(urllib.parse.unquote((getattr(self, 'path', None) or '').split('?', 1)[0].split('#', 1)[0]))
        return '/' if p in ('.', '//') else p

    def not_modified(self, mtime):
        """If-Modified-Since як ДАТА (RFC 9110 §13.1.3); нерозбірна — ігнорується."""
        ims = self.headers.get('If-Modified-Since')
        if not ims or self.headers.get('If-None-Match'):
            return False
        try:
            return int(mtime) <= email.utils.parsedate_to_datetime(ims).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            return False

    def copyfile(self, source, outputfile):
        try:
            super().copyfile(source, outputfile)
        except TimeoutError:                                   # дедлайн медіа (H1): обриваємо мовчки, без трасування в журнал
            self.close_connection = True
            log.warning('media response cut at deadline ip_hash=%s', _ip_hash(rate_identity(self.client_ip())))

    def send_media(self, on_close=None):
        """P14: медіа з HTTP Range (RFC 9110 §14). Safari/iOS не відтворює mp4 без 206; Chromium без нього не перемотує
        (кліп після seek скидається на 0). Один діапазон; кілька, зламаний або If-Range від іншої версії → увесь файл 200;
        за межами файлу → 416. Тіло — зріз файлу без читання в пам'ять."""
        path = self.translate_path(self.path)
        if not os.path.isfile(path):
            self.send_error(404)
            return None
        f = open(path, 'rb')
        try:
            st = os.fstat(f.fileno()); size = st.st_size
            lm = self.date_time_string(int(st.st_mtime))
            if self.not_modified(st.st_mtime):                   # §13.2.2: If-Modified-Since перевіряється ДО Range
                f.close(); self.send_response(304); self.send_header('Last-Modified', lm); self.end_headers(); return None
            m = self.RANGE.match(', '.join(self.headers.get_all('Range') or []).strip())
            if_range = self.headers.get('If-Range')
            if m and (m.group(1) or m.group(2)) and (not if_range or if_range == lm):
                a, b = m.group(1), m.group(2)
                a = (a.lstrip('0') or '0') if a else ''
                b = (b.lstrip('0') or '0') if b else ''
                if a:
                    start = self._bounded_range_number(a, size)
                    end = min(self._bounded_range_number(b, size), size - 1) if b else size - 1
                else:                                           # суфікс: останні N байтів
                    start, end = size - self._bounded_range_number(b, size), size - 1
                if a and b and (len(b), b) < (len(a), a):        # синтаксично невалідний (5-3) → ігнорувати Range, увесь файл
                    start, end = None, None
                elif start >= size or start > end:
                    f.close()
                    self.send_response(416); self.send_header('Content-Range', f'bytes */{size}')
                    self.send_header('Content-Length', '0'); self.end_headers(); return None
            if m and (m.group(1) or m.group(2)) and (not if_range or if_range == lm) and start is not None:
                f.seek(start)
                self.send_response(206)
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                length = end - start + 1
            else:
                self.send_response(200)
                length = size
            self.send_header('Content-Type', self.guess_type(path))
            self.send_header('Content-Length', str(length))
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Last-Modified', lm)
            self.end_headers()
            return _Slice(f, length, time.monotonic() + MEDIA_BASE_S + length / MEDIA_MIN_RATE, on_close)
        except Exception:
            f.close()
            raise

    def list_directory(self, path):   # S4: без лістингу каталогів (/media/ тощо)
        self.send_error(404)
        return None

    def client_ip(self):
        """S1: за локальним реверс-проксі (Tailscale Funnel / serve) усі з'єднання йдуть з 127.0.0.1 — ліміти ставали спільними
        для всього світу. Довіряємо X-Forwarded-For ЛИШЕ від loopback-піра і беремо крайній правий запис (доданий проксі)."""
        peer = self.client_address[0]
        if self.behind_trusted_proxy():
            # All header lines: a proxy may append its own line rather than merge into the client's.
            lines = (getattr(self, 'headers', None) and self.headers.get_all('X-Forwarded-For')) or []
            xff = [p.strip() for line in lines for p in line.split(',') if p.strip()]
            if xff and re.fullmatch(r'[0-9A-Fa-f:.]{2,45}', xff[-1]):
                try:
                    return str(ipaddress.ip_address(xff[-1]))
                except ValueError:
                    pass
        return peer

    def behind_trusted_proxy(self):
        return trusted_proxy_peer(self.client_address[0])

    def log_message(self, fmt, *args):
        # Do not persist query-string PII, URLs, Origin headers or raw peer IP.
        # Only log bounded, server-derived metadata and a keyed IP pseudonym.
        status = str(args[1]) if fmt == '"%s" %s %s' and len(args) == 3 else ''
        if not re.fullmatch(r'[1-5][0-9]{2}', status):
            status = 'event'
        method = self.command if getattr(self, 'command', None) in ('GET', 'HEAD', 'POST', 'OPTIONS') else 'OTHER'
        # Аудит 13.12 (сервер №3): маршрут — ЗАКРИТИЙ клас (ніколи сирий шлях: PII), ttfb — від початку запиту до статусу.
        # Тепер із журналу рахуються p50/p99 і частка помилок по класах (раніше рядок мав лише метод і статус).
        t0 = getattr(self, '_t0', None)
        ttfb = round((time.monotonic() - t0) * 1000) if t0 is not None else -1
        log.info('http client_hash=%s method=%s status=%s route=%s ttfb_ms=%s', _ip_hash(self.client_ip()), method, status,
                 route_class(getattr(self, 'path', '') or ''), ttfb)

    def end_headers(self):
        for k, v in SEC_HEADERS.items():
            self.send_header(k, v)
        if getattr(self, '_vary_encoding', False):
            self.send_header('Vary', 'Accept-Encoding')
        if getattr(self, 'headers', None) and self.behind_trusted_proxy() and self.headers.get('X-Forwarded-Proto') == 'https':   # S6: HSTS лише коли запит прийшов по HTTPS; 2 роки — ASVS 5.0 V3.4.1 (≥ 1 рік), Mozilla hsts_min_age
            self.send_header('Strict-Transport-Security', 'max-age=63072000; includeSubDomains')
        p = self.url_path()   # SEC-2: помилка розбору — path ще не присвоєно (url_path терпить); нормалізовано — /media/../js не кешується тиждень
        if p.startswith(('/media/', '/fonts/', '/css/', '/js/')) and getattr(self, '_status', None) in (200, 206, 304):   # SEC-3: 404 не кешується; Ф3: і css/js
            # Аудит 2 (D9): версія за вмістом (tools/asset_version.py) → рік і immutable; без версії або з чужою —
            # ревалідація (no-cache + Last-Modified), щоб після деплою не жити тиждень зі старим файлом.
            self.send_header('Cache-Control', 'public, max-age=31536000, immutable' if self.version_matches() else 'no-cache')
        elif not p.startswith(('/api/', '/geo/')):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def version_matches(self):
        query = urllib.parse.urlsplit(self.path).query
        wanted = urllib.parse.parse_qs(query).get('v', [''])
        if len(wanted) != 1 or not re.fullmatch(r'[0-9a-f]{12}', wanted[0]):
            return False
        try:
            path = self.translate_path(self.path)
            st = os.stat(path)
        except (OSError, ValueError):
            return False
        return _content_version(path, st.st_mtime_ns, st.st_size) == wanted[0]

    JSON_GZIP_MIN = 1024          # аудит 13.12 (фронт Ф4в, сервер №5): маршрут із листом — 130 КБ, у gzip — 66 КБ (−49 %)

    def send_json(self, code, obj, headers=()):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        packed = len(raw) >= self.JSON_GZIP_MIN
        if packed:
            self._vary_encoding = True
            packed = self.accepts_gzip()
            if packed:
                raw = gzip.compress(raw, 6, mtime=0)
        self.send_response(code)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        if packed:
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def send_error(self, code, message=None, explain=None):
        if getattr(self, 'request_version', None) in (None, 'HTTP/0.9'):   # SEC-2: невалідна версія лишає 0.9 → помилка без статус-рядка
            self.request_version = 'HTTP/1.0'
        if code == 404 and (WEB / '404.html').exists():
            raw = (WEB / '404.html').read_bytes()
            self.send_response(404)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            if getattr(self, 'command', None) != 'HEAD':   # HEAD — без тіла (RFC 9110 §9.3.2)
                self.wfile.write(raw)
            return
        super().send_error(code, message, explain)

    GZIP_TYPES = {'.css', '.js', '.mjs', '.html', '.json', '.svg', '.txt', '.pbf'}   # .pbf — гліфи карти: 208 → 120 КБ (аудит 13.12, Ф4а)
    _gz_cache = {}

    def accepts_gzip(self):
        """Honor exact coding names and q=0 across every field line."""
        explicit, wildcard = [], []
        for line in self.headers.get_all('Accept-Encoding') or []:
            for item in line.split(','):
                coding, *params = (part.strip() for part in item.split(';'))
                coding = coding.lower()
                if coding not in ('gzip', 'x-gzip', '*'):
                    continue
                quality = 1.0
                if params:
                    match = re.fullmatch(r'q\s*=\s*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)',
                                         params[0], re.I) if len(params) == 1 else None
                    quality = float(match.group(1)) if match else 0.0
                (wildcard if coding == '*' else explicit).append(quality)
        values = explicit if explicit else wildcard
        return bool(values) and all(value > 0 for value in values)

    def serve_gzip(self):
        """P12: текстові ресурси стиснуті gzip (CSS 84 КБ, JS 108 КБ блокували рендер на повільній мережі). Кеш за (шлях, mtime, розмір);
        ETag → 304; Vary: Accept-Encoding. Лише файли всередині web/ (той самий translate_path, що й для статики)."""
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            path = os.path.join(path, 'index.html')
        ext = os.path.splitext(path)[1].lower()
        if ext not in self.GZIP_TYPES or not os.path.isfile(path) or not in_web(path):
            return False
        self._vary_encoding = True
        if not self.accepts_gzip():
            return False
        st = os.stat(path); key = (path, st.st_mtime_ns, st.st_size)
        body = self._gz_cache.get(key)
        if body is None:
            with open(path, 'rb') as f:
                body = gzip.compress(f.read(), 6, mtime=0)
            self._gz_cache.clear() if len(self._gz_cache) > 256 else None
            self._gz_cache[key] = body
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}-gz"'
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304); self.send_header('ETag', etag); self.end_headers(); return True
        self.send_response(200)
        self.send_header('Content-Type', self.guess_type(path) + ('; charset=utf-8' if ext in ('.html', '.css', '.js', '.txt') else ''))
        self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body))); self.send_header('ETag', etag)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)
        return True

    def allowed_methods(self):
        p = self.path.split('?')[0]
        return 'POST' if p in ('/api/lead', '/api/assist') else 'GET, HEAD'

    def method_not_allowed(self):
        """RFC 9110 §15.5.6: метод відомий серверу, але не для цього ресурсу — 405 з Allow (раніше 501 або HTML-404).
        Тіло запиту не читаємо — з'єднання закриваємо."""
        self.close_connection = True
        return self.send_json(405, {'ok': False, 'error': 'method'}, headers=[('Allow', self.allowed_methods())])

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = method_not_allowed

    def do_GET(self):
        if self.path.split('?')[0] in ('/api/lead', '/api/assist'):
            return self.method_not_allowed()
        if self.path.split('?')[0] == '/api/config':
            return self.send_json(200, public_config())
        if self.path.split('?')[0] == '/api/health':
            return self.health()
        if self.path.split('?')[0].startswith('/api/geo/'):
            return self.geo_api(self.path.split('?')[0][9:])
        if self.path.split('?')[0] == GEO_TILES_PATH:
            return self.geo_tiles()
        if self.path.split('?')[0] == GEO_RESTRICTIONS_PATH:
            return self.geo_layer('restrictions.json')
        if GLYPH_RANGE.fullmatch(self.url_path()) and not os.path.isfile(self.translate_path(self.path)):
            return self.empty_glyphs()
        if self.serve_gzip():
            return
        return super().do_GET()

    def do_HEAD(self):
        if self.path.split('?')[0] in ('/api/lead', '/api/assist'):
            return self.method_not_allowed()
        if self.path.split('?')[0] in ('/api/config', '/api/health', GEO_TILES_PATH, GEO_RESTRICTIONS_PATH) or self.path.split('?')[0].startswith('/api/geo/'):
            return self.do_GET()
        if self.serve_gzip():
            return
        return super().do_HEAD()

    def health(self):
        """O1: здоров'я = сховище заявок справді працює (читання й запис у транзакції з відкатом) і на диску є місце.
        Раніше /api/health завжди відповідав {ok: true} — сторож не бачив би зламаної бази."""
        with _health_lock:                       # single-flight: паралельні запити чекають одну перевірку, а не _db_lock
            if time.monotonic() - _health_last[0] < HEALTH_TTL_S and _health_last[1] is not None:
                ok, checks = _health_last[1]
                return self.send_json(200 if ok else 503, {'ok': ok, **checks})
            ok, checks = self._probe_health()
            _health_last[:] = [time.monotonic(), (ok, checks)]
        return self.send_json(200 if ok else 503, {'ok': ok, **checks})

    def _probe_health(self):
        checks = {}
        try:
            with _db_lock:
                c = db(); c.execute('BEGIN'); c.execute("INSERT INTO leads(created,type,payload) VALUES('health','health','{}')")
                c.execute('ROLLBACK'); checks['db'] = c.execute('SELECT count(*) FROM leads').fetchone()[0] >= 0 and _schema_ok.is_set(); c.close()
        except Exception as e:  # noqa: BLE001
            checks['db'] = False; log.error('health: db %s', type(e).__name__)
        try:
            st = os.statvfs(DB.parent); checks['disk'] = st.f_bavail * st.f_frsize > HEALTH_MIN_FREE_MB * 1024 * 1024
        except OSError as e:   # A vanished data directory must answer 503, not drop the connection.
            checks['disk'] = False; log.error('health: disk %s', type(e).__name__)
        return all(checks.values()), checks

    def origin_ok(self):
        origin = self.headers.get('Origin')
        if not origin:
            return False
        allowed = {o.strip() for o in (ENV('ALLOWED_ORIGINS') or '').split(',') if o.strip()}
        host = self.headers.get('Host', '')
        own = {f'http://{host}', f'https://{host}'}
        return origin in own or origin in allowed

    def reject_media_or_framing(self):
        """Спільні бар'єри тіла POST /api/lead і /api/assist. True — відповідь уже надіслано, тіло не читати."""
        # Parsed media type (case-insensitive, RFC 9110 §8.3.1), never a substring of the raw header.
        if self.headers.get('Content-Type') is None or self.headers.get_content_type() != 'application/json':
            self.send_json(415, {'ok': False, 'error': 'content_type'})
            return True
        # Ambiguous framing is rejected before any body byte or quota is consumed (RFC 9112 §6.3).
        lengths = self.headers.get_all('Content-Length') or []
        if self.headers.get('Transfer-Encoding') is not None or len(lengths) > 1 or (
                lengths and not re.fullmatch(r'[0-9]{1,10}', lengths[0].strip())):
            self.close_connection = True
            self.send_json(400, {'ok': False, 'error': 'framing'})
            return True
        return False

    def assist(self):
        """POST /api/assist — один хід асистента. Стан розмови тримає браузер; сервер нічого не зберігає й заявку не
        створює (її надсилає браузер у /api/lead після «Надіслати»). Ті самі бар'єри, що й у заявки: власне походження,
        JSON, однозначне кадрування, межа тіла, абсолютний час читання, квота 'any' на IP."""
        ip = self.client_ip()
        if not self.origin_ok():
            return self.send_json(403, {'ok': False, 'error': 'origin'})
        if self.reject_media_or_framing():
            return None
        lengths = self.headers.get_all('Content-Length') or []
        n = int(lengths[0]) if lengths else 0
        if n <= 0 or n > ASSIST_MAX_BODY:
            return self.send_json(413, {'ok': False, 'error': 'size'})
        if not ASSIST_READY:
            return self.send_json(503, {'ok': False, 'error': 'assistant'})
        if not rate_ok(ip, 'any'):
            return self.rate_limited(ip)
        self._body_deadline = time.monotonic() + self.body_timeout
        try:
            raw = self.rfile.read(n)
        except TimeoutError:
            self.close_connection = True
            return self.send_json(408, {'ok': False, 'error': 'request_timeout'})
        except Exception:  # noqa: BLE001
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        finally:
            self._body_deadline = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        if len(raw) != n:
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        try:
            req = json.loads(raw.decode('utf-8'))
            if not isinstance(req, dict) or not isinstance(req.get('message'), str) or not req['message'].strip():
                raise ValueError('message')
            out = _assist.turn(req)
        except (UnicodeDecodeError, ValueError, TypeError, AttributeError):
            return self.send_json(400, {'ok': False, 'error': 'json'})
        except Exception as e:  # noqa: BLE001 — запобіжник: жоден вхід не валить обробник
            log.error('assist crashed ip_hash=%s err=%s', _ip_hash(ip), type(e).__name__)
            return self.send_json(500, {'ok': False, 'error': 'assistant'})
        return self.send_json(200, {'ok': True, **out})

    def logistics_assess(self):
        """POST /api/v1/logistics/assess для CRM (server/logistics_api.py, docs/geo/CRM_LOGISTICS_API.md). Без секрету — 404:
        кінцевої точки немає. Порядок бар'єрів: медіатип і рамка → розмір → тіло → підпис → JSON → квоти карти → обчислення."""
        secret = ENV('LOGISTICS_SECRET') or ''
        if not secret:
            return self.send_json(404, {'ok': False, 'error': 'not_found'})
        ip = self.client_ip()
        if self.reject_media_or_framing():
            return None
        lengths = self.headers.get_all('Content-Length') or []
        n = int(lengths[0]) if lengths else 0
        if n <= 0 or n > _logistics_api.MAX_BODY:
            return self.send_json(413, {'ok': False, 'error': 'size'})
        self._body_deadline = time.monotonic() + self.body_timeout
        try:
            raw = self.rfile.read(n)
        except TimeoutError:
            self.close_connection = True
            return self.send_json(408, {'ok': False, 'error': 'request_timeout'})
        except Exception:  # noqa: BLE001
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        finally:
            self._body_deadline = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        if len(raw) != n:
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        if not _logistics_api.signed(raw, self.headers.get(_logistics_api.SIGNATURE_HEADER), secret):
            log.warning('logistics refused: signature ip_hash=%s', _ip_hash(ip))
            return self.send_json(401, {'ok': False, 'error': 'signature'})
        try:
            body = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return self.send_json(400, {'ok': False, 'error': 'json'})
        who = rate_identity(ip)
        if not _geo_clients.acquire(who):                     # квоти рушія спільні з /api/geo/*: CRM не витіснить карту
            return self.geo_busy(429, who)
        try:
            if not _geo_slots.acquire(blocking=False):      # усі слоти рушія зайняті — негайна відмова, не черга
                return self.geo_busy(503, who)
            try:
                _geo.begin(GEO_DEADLINE_S)                  # один дедлайн на всі виклики рушія, як у /api/geo/* (рецензія PR 191)
                code, out = 200, _logistics_api.assess(body, _geo)
            except _logistics_api.Refused as e:
                code, out = e.code, {'ok': False, 'error': e.error, 'detail': e.detail}
            except _geo.Unavailable as e:
                log.warning('logistics unavailable: %s', e)
                code, out = 503, {'ok': False, 'error': 'geo'}
            except Exception as e:  # noqa: BLE001 — запобіжник: жоден вхід не валить обробник
                log.error('logistics crashed ip_hash=%s err=%s', _ip_hash(ip), type(e).__name__)
                code, out = 500, {'ok': False, 'error': 'logistics'}
            finally:
                _geo_slots.release()
        finally:
            _geo_clients.release(who)
        return self.send_json(code, out)

    def do_POST(self):
        if self.path.split('?')[0] == _logistics_api.PATH:
            return self.logistics_assess()
        if self.path.split('?')[0] == '/api/assist':
            return self.assist()
        if self.path.split('?')[0] != '/api/lead':
            return self.send_json(404, {'ok': False, 'error': 'not_found'})
        ip = self.client_ip()
        if not self.origin_ok():
            log.warning('lead rejected: origin ip_hash=%s', _ip_hash(ip))
            return self.send_json(403, {'ok': False, 'error': 'origin'})
        if self.reject_media_or_framing():
            return None
        lengths = self.headers.get_all('Content-Length') or []
        # A request has one idempotency identity. Choosing the first of
        # multiple header lines could give a retry a different durable key.
        if len(self.headers.get_all('Idempotency-Key') or []) > 1:
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'idempotency_key'})
        n = int(lengths[0]) if lengths else 0
        if n <= 0 or n > MAX_BODY:
            return self.send_json(413, {'ok': False, 'error': 'size'})
        if not rate_ok(ip, 'any'):
            return self.rate_limited(ip)
        self._body_deadline = time.monotonic() + self.body_timeout
        try:
            raw = self.rfile.read(n)
        except TimeoutError:
            # Абсолютний час вичерпано: ніколи не приймати недочитаний JSON.
            self.close_connection = True
            return self.send_json(408, {'ok': False, 'error': 'request_timeout'})
        except Exception:  # noqa: BLE001
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        finally:
            self._body_deadline = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass
        if len(raw) != n:
            self.close_connection = True
            return self.send_json(400, {'ok': False, 'error': 'json'})
        try:
            body = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return self.send_json(400, {'ok': False, 'error': 'json'})
        try:
            data, err = validate(body)
        except Exception as e:  # noqa: BLE001 — запобіжник: жоден вхід не валить обробник (S12)
            log.error('lead validation crashed ip_hash=%s err=%s', _ip_hash(ip), type(e).__name__)
            return self.send_json(400, {'ok': False, 'error': 'validation'})
        if err.get('_') == 'spam':
            log.warning('lead dropped: honeypot ip_hash=%s', _ip_hash(ip))
            return self.send_json(200, {'ok': True, 'ref': 'PBT-000000'})  # тиха відмова ботам
        if err:
            return self.send_json(422, {'ok': False, 'error': 'validation', 'fields': err})
        idem = self.headers.get('Idempotency-Key')
        if idem is not None and not re.fullmatch(r'[A-Za-z0-9_-]{8,100}', idem):
            return self.send_json(400, {'ok': False, 'error': 'idempotency_key'})
        ph = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if not _schema_ok.is_set():
            log.error('lead storage unavailable: schema not migrated ip_hash=%s', _ip_hash(ip))
            return self.send_json(503, {'ok': False, 'error': 'storage'})
        if idem:
            replay = self.idem_replay(idem, ph)
            if replay:
                return replay()
        # Fast-reject only unkeyed leads. A keyed caller can observe its
        # key absent, then another caller can commit that same key and exhaust
        # quota before this caller reaches the old fast-path check. Keyed
        # requests must reach the lock-scoped replay/conflict check first,
        # preserving 201 replay and 409 conflict instead of a false 429.
        if not idem and not rate_ok(ip, 'lead', 'lead_day', commit=False):
            return self.rate_limited(ip)
        ip_hash = _ip_hash(ip)
        chans = channels()
        quota_raced = False
        existing = None
        lead_id = None
        try:
            # Keep the quota reservation stable across the durable insert and
            # its charge, even while other IPs concurrently fill both tiers.
            with _db_lock, _hits_lock:
                c = db()
                try:
                    c.execute('BEGIN IMMEDIATE')
                    # A matching request may have committed since idem_replay().
                    # Recheck inside the same lock, before enforcing the quota.
                    if idem:
                        existing = c.execute(
                            'SELECT id, payload_hash FROM leads WHERE idem_key=?',
                            (idem,)).fetchone()
                    if existing is None:
                        # Check + SQLite commit + quota charge are serialized.
                        # Previously these were separate critical sections:
                        # simultaneous new keys could all pass a quota of one.
                        if not rate_ok(ip, 'lead', 'lead_day', commit=False):
                            quota_raced = True
                        else:
                            cur = c.execute(
                                'INSERT INTO leads(created,type,payload,ip_hash,ua,idem_key,payload_hash) '
                                'VALUES(?,?,?,?,?,?,?)',
                                (datetime.now(timezone.utc).isoformat(), data['type'],
                                 json.dumps(data, ensure_ascii=False), ip_hash,
                                 (self.headers.get('User-Agent') or '')[:200], idem, ph))
                            lead_id = cur.lastrowid
                            c.executemany('INSERT INTO outbox(lead_id, channel) VALUES(?, ?)',
                                          [(lead_id, ch) for ch in chans])
                            c.commit()
                            # Charge only after durability, before another
                            # request can check the same limit under _db_lock.
                            rate_commit(ip, 'lead', 'lead_day')
                finally:
                    c.close()
        except sqlite3.IntegrityError:
            # Shared SQLite file across app processes: preserve existing
            # database-enforced key uniqueness and replay behavior.
            replay = self.idem_replay(idem, ph) if idem else None
            if replay:
                return replay()
            log.error('lead storage integrity error ip_hash=%s', _ip_hash(ip))
            return self.send_json(500, {'ok': False, 'error': 'storage'})
        except Exception as e:  # noqa: BLE001
            log.error('lead storage failed ip_hash=%s err=%s', _ip_hash(ip), type(e).__name__)
            return self.send_json(500, {'ok': False, 'error': 'storage'})
        if existing is not None:
            if existing[1] != ph:
                log.warning('lead idempotency conflict id=%s', existing[0])
                return self.send_json(409, {'ok': False, 'error': 'idempotency_conflict'})
            return self.send_json(201, {'ok': True, 'ref': f'PBT-{existing[0]:06d}', 'replayed': True})
        if quota_raced:
            return self.rate_limited(ip)
        _wake.set()
        log.info('lead stored id=%s type=%s outbox=%s', lead_id, data['type'], ','.join(chans) or 'local')
        return self.send_json(201, {'ok': True, 'ref': f'PBT-{lead_id:06d}'})

    def geo_api(self, name):
        """GET /api/geo/{meta,route,locate,search,iso} — карта-інструмент. Вхід валідує server/geo.py (точки в межах
        України, габарити в межах здорового глузду); квота 'geo' на IP; рушій недоступний → 503, не вигадане число."""
        ip = self.client_ip()
        if not rate_ok(ip, 'geo'):
            return self.rate_limited(ip)
        if name not in GEO_ENGINE_CALLS:
            return self.send_json(*self.geo_answer(name, ip))
        who = rate_identity(ip)
        if not _geo_clients.acquire(who):
            return self.geo_busy(429, who)
        try:
            if not _geo_slots.acquire(blocking=False):
                return self.geo_busy(503, who)
            try:
                answer = self.geo_answer(name, ip)
            finally:
                _geo_slots.release()
        finally:
            _geo_clients.release(who)
        return self.send_json(*answer)                          # відповідь пишемо вже без слота: повільний читач його не тримає

    def geo_busy(self, code, who):
        log.warning('geo refused: busy code=%s ip_hash=%s', code, _ip_hash(who))
        return self.send_json(code, {'ok': False, 'error': 'busy'}, headers=(('Retry-After', '2'),))

    def geo_answer(self, name, ip):
        """(код, тіло JSON) для /api/geo/<name>; жоден вхід не дає винятку назовні."""
        _geo.begin(GEO_DEADLINE_S)
        try:
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query, max_num_fields=8))
            if name == 'meta':
                out = _geo.meta()
            elif name == 'route':
                out = _geo.route(_geo.point(q.get('from')), _geo.point(q.get('to')), _geo.truck(q))
            elif name == 'locate':
                out = _geo.locate(_geo.point(q.get('at')))
            elif name == 'search':
                out = {'places': _geo.search(q.get('q', ''))}
            elif name == 'iso':
                out = _geo.isochrone(_geo.point(q.get('at')), int(q.get('min') or 0), q.get('profile') or 'auto', _geo.truck(q),
                                     _geo.reach(q.get('km')))
            else:
                return 404, {'ok': False, 'error': 'not_found'}
        except _geo.BadRequest as e:
            return 400, {'ok': False, 'error': str(e)}
        except ValueError:
            return 400, {'ok': False, 'error': 'query'}
        except _geo.Unavailable as e:
            log.warning('geo unavailable: %s', e)
            return 503, {'ok': False, 'error': 'geo'}
        except Exception as e:  # noqa: BLE001 — запобіжник: жоден вхід не валить обробник
            log.error('geo crashed ip_hash=%s err=%s', _ip_hash(ip), type(e).__name__)
            return 500, {'ok': False, 'error': 'geo'}
        return 200, {'ok': True, **out}

    def geo_layer(self, name):
        """Шар даних із GEO_DIR цілим файлом: gzip (кеш за mtime і розміром), ETag → 304. Немає файла → 404 JSON."""
        try:
            st = os.stat(GEO_DIR / name)
            key = (name, st.st_mtime_ns, st.st_size)
            body = self._gz_cache.get(key)
            if body is None:
                body = gzip.compress((GEO_DIR / name).read_bytes(), 6, mtime=0)
                self._gz_cache[key] = body
        except OSError:
            return self.send_json(404, {'ok': False, 'error': 'geo'})
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}-gz"'
        self._vary_encoding = True
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304); self.send_header('ETag', etag); self.send_header('Cache-Control', 'public, max-age=3600')
            return self.end_headers()
        if not self.accepts_gzip():
            body, enc = (GEO_DIR / name).read_bytes(), None
        else:
            enc = 'gzip'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        if enc:
            self.send_header('Content-Encoding', enc)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('ETag', etag); self.send_header('Cache-Control', 'public, max-age=3600')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def empty_glyphs(self):
        """Назви в OSM бувають будь-яким письмом, а вендорено лише діапазони для української й латинки. Відсутній діапазон
        відомого шрифту — порожня відповідь 200 (валідний PBF без гліфів): підпис без цих знаків, а не помилка 404 у консолі."""
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-protobuf')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def geo_tiles(self):
        """Векторні тайли одним файлом PMTiles: лише один діапазон ≤ GEO_RANGE_MAX (клієнт PMTiles інакше не просить).
        Увесь файл (≈1 ГБ) одним запитом не віддаємо — 416. Тіло йде потоком, як медіа (_Slice): у пам'яті лише буфер
        копіювання, відповідь має абсолютний дедлайн, а один клієнт — не більше MEDIA_PER_CLIENT відповідей одночасно.
        До 12.12 діапазон читався в пам'ять цілком: кількадесят повільних читачів по 8 МіБ вичерпували MemoryMax."""
        try:
            f = open(GEO_DIR / 'ukraine.pmtiles', 'rb')
        except OSError:
            return self.send_json(404, {'ok': False, 'error': 'geo'})
        try:
            st = os.fstat(f.fileno())
            etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
            head = [('ETag', etag), ('Accept-Ranges', 'bytes'), ('Cache-Control', 'public, max-age=3600')]
            if self.command == 'HEAD':
                self.send_response(200); self.send_header('Content-Type', 'application/octet-stream')
                self.send_header('Content-Length', str(st.st_size))
                for k, v in head:
                    self.send_header(k, v)
                return self.end_headers()
            m = re.fullmatch(r'bytes=(\d{1,12})-(\d{1,12})', (self.headers.get('Range') or '').strip())
            start, end = (int(m.group(1)), min(int(m.group(2)), st.st_size - 1)) if m else (0, -1)
            if not m or start > end or end - start >= GEO_RANGE_MAX:
                self.send_response(416); self.send_header('Content-Range', f'bytes */{st.st_size}')
                self.send_header('Content-Length', '0')
                return self.end_headers()
            who = rate_identity(self.client_ip())
            if not media_acquire(who):
                log.warning('tiles rejected: %s concurrent responses ip_hash=%s', MEDIA_PER_CLIENT, _ip_hash(who))
                self.send_response(429); self.send_header('Retry-After', '2'); self.send_header('Content-Length', '0')
                self.end_headers(); self.close_connection = True
                return None
            length = end - start + 1
            f.seek(start)
            body, f = _Slice(f, length, time.monotonic() + MEDIA_BASE_S + length / MEDIA_MIN_RATE, lambda: media_release(who)), None
        finally:
            if f is not None:
                f.close()
        try:                                                    # файл і слот клієнта тепер закриває body
            self.send_response(206)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Range', f'bytes {start}-{end}/{st.st_size}')
            self.send_header('Content-Length', str(length))
            for k, v in head:
                self.send_header(k, v)
            self.end_headers()
            self.copyfile(body, self.wfile)
        finally:
            body.close()

    def rate_limited(self, ip):
        log.warning('lead rejected: rate ip_hash=%s', _ip_hash(ip))
        return self.send_json(429, {'ok': False, 'error': 'rate', 'message': 'Забагато запитів. Спробуйте через 10 хвилин або зателефонуйте.'})

    def idem_replay(self, idem, ph):
        """Повтор того самого логічного запиту → та сама заявка (201, той самий ref, "replayed": true); той самий ключ з іншим
        змістом → 409. None — ключ ще не бачений."""
        try:
            with _db_lock:
                c = db()
                try:
                    row = c.execute('SELECT id, payload_hash FROM leads WHERE idem_key=?', (idem,)).fetchone()
                finally:
                    c.close()
        except Exception as e:  # noqa: BLE001 — OPS-2: помилка БД тут рвала з'єднання без відповіді й без запису в журнал
            log.error('lead storage failed (idempotency lookup) ip_hash=%s err=%s', _ip_hash(self.client_ip()), type(e).__name__)
            return lambda: self.send_json(500, {'ok': False, 'error': 'storage'})
        if not row:
            return None
        if row[1] != ph:
            log.warning('lead idempotency conflict id=%s', row[0])
            return lambda: self.send_json(409, {'ok': False, 'error': 'idempotency_conflict'})
        return lambda: self.send_json(201, {'ok': True, 'ref': f'PBT-{row[0]:06d}', 'replayed': True})


GEO_NAMES = frozenset({'meta', 'route', 'locate', 'search', 'iso'})
STATIC_CLASSES = (('.css', 'static.css'), ('.js', 'static.js'), ('.mjs', 'static.js'), ('.woff2', 'static.font'), ('.pbf', 'static.glyph'),
                  ('.webp', 'static.img'), ('.avif', 'static.img'), ('.png', 'static.img'), ('.jpg', 'static.img'), ('.svg', 'static.img'),
                  ('.mp4', 'static.video'), ('.webm', 'static.video'), ('.json', 'static.json'))


def route_class(path):
    """Шлях запиту → закритий клас для журналу: жодного сирого шляху чи параметра (там буває PII — телефон, адреса)."""
    p = path.split('?', 1)[0].split('#', 1)[0]
    if p in ('', '/', '/index.html'):
        return 'home'
    if p in ('/karta', '/karta/', '/karta/index.html'):
        return 'karta'
    if p in ('/api/lead', '/api/assist', '/api/health', '/api/config'):
        return p[5:]
    if p.startswith('/api/geo/'):
        name = p[9:]
        return f'geo.{name}' if name in GEO_NAMES else 'geo.other'
    if p.startswith('/api/'):
        return 'api.other'
    if p.startswith('/geo/'):
        return 'geo.data'
    if p.startswith('/media/'):
        return 'media'
    for ext, name in STATIC_CLASSES:
        if p.endswith(ext):
            return name
    return 'other'


class Server(ThreadingHTTPServer):
    """SEC-1: не більше MAX_CONNECTIONS потоків-з'єднань (systemd TasksMax=256). Дозвіл береться до створення потоку і
    повертається у finally самого потоку; не отримали за CONN_SLOT_WAIT с — з'єднання закривається."""
    def __init__(self, addr, handler, max_conn=128, slot_wait=10.0):
        self._slots, self.max_conn, self.slot_wait = threading.BoundedSemaphore(max_conn), max_conn, slot_wait
        self._who = {}                        # сокет → ідентичність прямого піра, чий лічильник звільняє потік з'єднання
        # Черга прийому ядра (listen backlog): типова 5 у socketserver. Сплеск з'єднань (сторінка = 8–13 файлів, HTTP/1.0)
        # переповнював її, ядро відкидало SYN, і клієнт чекав повтору 1 с: p99 при 50 клієнтах 1,85 с проти 29 мс (аудит 13.12).
        self.request_queue_size = max(max_conn, 128)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        # Прямий пір відомий до заголовків — рахуємо з прийому, тож і повільні заголовки не займуть усі слоти; відмова — тихе
        # закриття без потоку й без глобального слота (як і за вичерпаної стелі). Довірений проксі — у Handler.parse_request.
        who = None if trusted_proxy_peer(client_address[0]) else rate_identity(client_address[0])
        if who is not None and not _conns.acquire(who):
            log.warning('connection dropped: %s per-client connections ip_hash=%s', CONN_PER_CLIENT, _ip_hash(who))
            self.shutdown_request(request)
            return
        if not self._slots.acquire(timeout=self.slot_wait):
            log.warning('connection dropped: all %s slots busy', self.max_conn)
            if who is not None:
                _conns.release(who)
            self.shutdown_request(request)
            return
        self._who[request] = who
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release(request)            # потік не стартував — його finally не спрацює
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(request)

    def _release(self, request):
        self._slots.release()
        who = self._who.pop(request, None)
        if who is not None:
            _conns.release(who)

    def handle_error(self, request, client_address):
        """Клієнт закрив з'єднання посеред відповіді (закрив вкладку, перемотав відео) — це не збій сервера: один рядок
        INFO замість трасування в журнал, де воно топило справжні помилки (аудит 13.12, О8). Решта винятків — як раніше."""
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            log.info('client closed the connection mid-response')
            return
        super().handle_error(request, client_address)


def acquire_single_process_guard():
    if _guard_state == 'contended':
        raise SystemExit('single_process_guard: another process holds this lead database')


def main():
    acquire_single_process_guard()
    host, port = ENV('HOST') or '127.0.0.1', int(ENV('PORT') or 4180)
    max_conn = int(ENV('MAX_CONNECTIONS') or 128)
    if not 1 <= max_conn <= 200:
        raise SystemExit('MAX_CONNECTIONS must be 1..200 (systemd TasksMax=256)')
    slot_wait = float(ENV('CONN_SLOT_WAIT') or Handler.header_timeout)
    if not math.isfinite(slot_wait) or not 0 <= slot_wait <= 120:
        raise SystemExit('CONN_SLOT_WAIT must be finite and between 0 and 120')
    srv = Server((host, port), Handler, max_conn, slot_wait)
    if not _schema_ok.is_set() and _guard_state == 'held':
        threading.Thread(target=migrate_retry_worker, name='migrate', daemon=True).start()
    if (ENV('DELIVERY_WORKER') or '1') != '0':      # 0 — лише для тестів («падіння до доставки»)
        threading.Thread(target=delivery_worker, name='delivery', daemon=True).start()
    brand = public_brand_name()
    print(f'{brand} → http://{host}:{port}/')
    srv.serve_forever()


if __name__ == '__main__':
    main()
