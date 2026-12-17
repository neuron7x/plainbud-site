"""Сховище заявок: з'єднання SQLite з обов'язковими PRAGMA, адитивна міграція схеми, її повтор у фоні й ядерний лок
«один процес на базу».

Винесено з server/app.py без зміни поведінки (аудит сервера №11, крок 4). Шлях бази (DB) лишається в app.py: його
каталог стану береться до load_env(), а права файлів бази виставляються ще до першого відкриття. app.py передає DB
сюди до першого виклику; до того DB не існує і будь-який доступ падає NameError, а не відкриває файл чи лок поруч із
робочим каталогом. Вибір кроків старту (лок, потім міграція) — теж у app.py, де він стояв.
"""
import fcntl, logging, os, sqlite3, threading, time

log = logging.getLogger('pbt')
DB: os.PathLike   # задає server/app.py (див. вище)
_db_lock = threading.Lock()


def db(timeout=10):
    c = sqlite3.connect(DB, timeout=timeout)
    try:
        # Both are per-connection, no-ops inside a transaction, and must precede any statement.
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA secure_delete=ON')   # видалені заявки затираються у файлі, не лишаються читабельними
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
        if 'crm_ref' not in {r[1] for r in c.execute('PRAGMA table_info(outbox)')}:   # квитанція CRM (17.12), адитивно
            c.execute('ALTER TABLE outbox ADD COLUMN crm_ref INTEGER')
        # Надгробки (17.12): номер заявки, видаленої з сайту ЗА КВИТАНЦІЄЮ CRM, — без персональних даних. Відновлення й
        # репетиція відрізняють «видалено, бо в CRM» від «втрачено» (рецензія PR 284, M1).
        c.execute('''CREATE TABLE IF NOT EXISTS lead_tombstones(
            id INTEGER PRIMARY KEY, crm_ref INTEGER NOT NULL, deleted_at TEXT NOT NULL)''')
        # Перевірка дублів номера CRM у ops/retention.py — під BEGIN IMMEDIATE: без індексів SCAN на кандидата
        # (20k кандидатів × 200k надгробків — 154 с блокування запису; рецензія PR 284).
        c.execute('CREATE INDEX IF NOT EXISTS outbox_crm_ref ON outbox(crm_ref) WHERE crm_ref IS NOT NULL')
        c.execute('CREATE INDEX IF NOT EXISTS lead_tombstones_crm_ref ON lead_tombstones(crm_ref)')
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
