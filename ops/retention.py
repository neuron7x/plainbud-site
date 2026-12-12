#!/usr/bin/env python3
"""Строк зберігання заявок (B7, Закон України 2297-VI «Про захист персональних даних», ст. 6: дані зберігаються
не довше, ніж потрібно для мети). Fail-closed: без рішення власника не видаляється нічого.

    LEAD_RETENTION_DAYS=<ціле ≥ 1>  — строк, затверджений власником (немає → «не налаштовано», код 0, нічого не видалено)
    python3 ops/retention.py         — лише звіт: скільки заявок підпадає під строк
    python3 ops/retention.py --apply — видалити їх

Видаляється лише заявка, що (1) старша за строк і (2) доставлена: leads.delivered не порожнє і жоден рядок outbox
не лишився в стані, відмінному від 'delivered'. Недоставлена заявка (pending/failed, канал не налаштовано) не
видаляється ніколи — це єдина копія звернення клієнта; звіт показує, скільки таких старших за строк.
Видалення — одна транзакція BEGIN IMMEDIATE (сервер пише паралельно), спершу outbox (зовнішній ключ), потім leads;
PRAGMA secure_delete=ON — звільнені сторінки файлу затираються нулями, а не лишаються читабельними.
Резервні копії (ops/backup.py) містять видалене до своєї ротації (BACKUP_KEEP знімків) — звіт це називає.
"""
import argparse
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from statepath import lead_db, state_dir  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = state_dir()
DB = lead_db()

# Лише статичні запити з параметрами (bandit B608): жодного складання SQL рядками.
MARK_ELIGIBLE = """CREATE TEMP TABLE doomed AS SELECT l.id FROM leads l
              WHERE l.created < :cutoff AND l.delivered IS NOT NULL AND l.delivered != ''
              AND NOT EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.status != 'delivered')"""
COUNT_UNDELIVERED_OLD = """SELECT count(*) FROM leads l WHERE l.created < :cutoff AND (l.delivered IS NULL OR l.delivered = ''
              OR EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.status != 'delivered'))"""


def retention_days(raw):
    """None — не налаштовано; ціле ≥ 1 — строк; будь-що інше — помилка конфігурації (ValueError)."""
    if raw is None or raw.strip() == '':
        return None
    if not raw.strip().isdigit() or int(raw) < 1:
        raise ValueError(f'LEAD_RETENTION_DAYS має бути цілим ≥ 1, отримано {raw!r}')
    return int(raw)


def run(db_path, days, apply, now=None):
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat()
    with closing(sqlite3.connect(db_path, timeout=10, isolation_level=None)) as c:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA secure_delete=ON')
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'leads', 'outbox'} <= tables:   # стан доставки невідомий без outbox — не видаляти навмання
            raise sqlite3.DatabaseError('немає таблиць leads/outbox — це не мігрована база заявок (запустіть сервер)')
        c.execute('BEGIN IMMEDIATE')
        try:
            c.execute(MARK_ELIGIBLE, {'cutoff': cutoff})
            eligible = c.execute('SELECT count(*) FROM temp.doomed').fetchone()[0]
            kept = c.execute(COUNT_UNDELIVERED_OLD, {'cutoff': cutoff}).fetchone()[0]
            if apply and eligible:
                c.execute('DELETE FROM outbox WHERE lead_id IN (SELECT id FROM temp.doomed)')
                c.execute('DELETE FROM leads WHERE id IN (SELECT id FROM temp.doomed)')
            c.execute('DROP TABLE temp.doomed')
            c.execute('COMMIT')
        except BaseException:
            c.execute('ROLLBACK')
            raise
    return {'cutoff': cutoff, 'eligible': eligible, 'deleted': eligible if apply else 0, 'kept_undelivered': kept}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--apply', action='store_true', help='видалити (без прапорця — лише звіт)')
    args = ap.parse_args(argv)
    try:
        days = retention_days(os.environ.get('LEAD_RETENTION_DAYS'))
    except ValueError as e:
        print(f'retention FAIL: {e}', file=sys.stderr)
        return 1
    if days is None:
        print('retention: строк не налаштовано (B7 — рішення власника), нічого не видалено')
        return 0
    if not DB.is_file():
        print(f'retention FAIL: бази немає: {DB}', file=sys.stderr)
        return 1
    try:
        r = run(DB, days, args.apply)
    except sqlite3.Error as e:
        print(f'retention FAIL: {type(e).__name__}: {e}', file=sys.stderr)
        return 1
    mode = 'видалено' if args.apply else 'підпадає (без --apply нічого не видалено)'
    print(f"retention: строк {days} дн., межа {r['cutoff']}; {mode}: {r['eligible'] if not args.apply else r['deleted']}; "
          f"недоставлених старших за строк лишено: {r['kept_undelivered']}; "
          f"резервні копії містять видалене до своєї ротації (BACKUP_KEEP)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
