"""Квоти запитів на ідентичність клієнта (IPv4 — адреса, IPv6 — /64): два обмежені яруси історій і агрегатна квота мережі.

Винесено з server/app.py без зміни поведінки (аудит сервера №11). Стан — у пам'яті цього модуля; server/app.py
вантажить його один раз на процес після load_env(), тож RATE_* читаються з тим самим оточенням, що й раніше.
"""
import ipaddress, os, threading, time

ENV = os.environ.get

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
          'lead_day': (int(ENV('RATE_LEAD_DAY') or 30), 86400),
          # Лише НЕВДАЛІ підписи logistics/v1 (аудит ASVS 17.12, Д1): понад межу — 429 замість 401 (обмежує потік відмов
          # одному джерелу; HMAC-SHA256 і так не перебрати). Правильний підпис цією квотою не обмежується.
          'sigfail': (int(ENV('RATE_SIGFAIL_10MIN') or 20), 600)}
_BUCKETS = tuple(LIMITS)
# Аудит 18.12: квота заявок діяла лише на /64, а агрегат /48 вмикався тільки після заповнення обох ярусів (40 960
# ідентичностей). Одна /48 (тунель-брокер видає безкоштовно) = 65 536 /64 × 5 заявок за 10 хв — повінь у CRM. Тепер прийняті
# заявки з IPv6 списуються ще й з квоти своєї /48. IPv4 — без мережевої квоти: мобільний CGNAT ділить /24 між тисячами
# абонентів, а нові IPv4-адреси коштують атакувальнику дорого.
NET_LIMITS = {'lead': (int(ENV('RATE_LEAD_NET_10MIN') or 20), 600), 'lead_day': (int(ENV('RATE_LEAD_NET_DAY') or 100), 86400)}
RATE_NET_CAP = int(ENV('RATE_NET_CAP') or 8192)
if RATE_NET_CAP < 1 or min(lim for lim, _ in NET_LIMITS.values()) < 1:
    raise ValueError('RATE_NET_CAP and RATE_LEAD_NET_* must be positive')
_net = {}                                               # «/48» → {кошик: [моменти]}; порядок вставки = давність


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
    for key in [k for k, h in _net.items() if not any(ts and now - ts[-1] < NET_LIMITS[b][1] for b, ts in h.items())]:
        del _net[key]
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


def _net_key(identity):
    """Мережа IPv6-ідентичності (/48) для квоти заявок; IPv4 і нерозбірне — None (без мережевої квоти)."""
    try:
        addr = ipaddress.ip_address(identity.split('/', 1)[0])
    except ValueError:
        return None
    return str(ipaddress.ip_network(f'{addr}/48', strict=False)) if addr.version == 6 else None


def _net_ok(identity, buckets, now):
    hist = _net.get(_net_key(identity)) or {}
    return all(len([t for t in hist.get(b, ()) if now - t < NET_LIMITS[b][1]]) < NET_LIMITS[b][0]
               for b in buckets if b in NET_LIMITS)


def _net_charge(identity, buckets, now):
    key, used = _net_key(identity), [b for b in buckets if b in NET_LIMITS]
    if key is None or not used:
        return
    hist = _net.pop(key, None) or {}
    if len(_net) >= RATE_NET_CAP:                       # найдавніша мережа поступається місцем (8192 /48 — не ротація)
        del _net[next(iter(_net))]
    for b in used:
        hist[b] = [t for t in hist.get(b, ()) if now - t < NET_LIMITS[b][1]] + [now]
    _net[key] = hist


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
        if not _net_ok(ip, buckets, now):
            return False
        if key == ip and not _touch(ip, now):
            return False
        if commit:
            _net_charge(ip, buckets, now)
            for b in buckets:
                _hits[(key, b)] = [t for t in _hits.get((key, b), []) if now - t < LIMITS[b][1]] + [now]
        return True


def rate_commit(ip, *buckets):
    """OPS-4: списати квоту після успішного запису (без повторної перевірки — заявка вже прийнята)."""
    ip = rate_identity(ip)
    with _hits_lock:
        now = time.monotonic()
        _net_charge(ip, buckets, now)
        if ip not in _active_ips and ip not in _overflow and _aggregate(ip) in _agg:
            ip = _aggregate(ip)
            _touch_agg(ip)
        elif not _touch(ip, now):
            raise RuntimeError('quota identity was not reserved before durable write')
        for b in buckets:
            _hits[(ip, b)] = [t for t in _hits.get((ip, b), []) if now - t < LIMITS[b][1]] + [now]
