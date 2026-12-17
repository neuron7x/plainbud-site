#!/usr/bin/env python3
"""Сайт — вхідні двері, а не сховище заявок (рішення власника 17.12.2026), і заявки не може не бути ні в CRM, ні на
сайті (його ж інваріант). ЗУ 2297-VI ст. 6: дані — не довше, ніж потрібно для мети; мета сайту — доставити в CRM.

  1. Заявка, збереження якої CRM підтвердила квитанцією (outbox 'webhook' = 'delivered' і crm_ref — номер рядка CRM
     з тіла 2xx {"ok": true, "id": N}; CRM відповідає лише після commit — оркестратор CRM 17.12, формат закріплено
     тестами CRM), і яку жоден канал не чекає ('pending'), видаляється з сайту цілком через GRACE_DAYS після
     delivered_at. Голий 2xx без квитанції — лише транспорт (рецензії PR 284): така заявка не видаляється, а щодня
     дошлеться ще раз по квитанцію (REQUEST_RECEIPT). Номер CRM, що повторюється в іншої заявки чи надгробку, —
     сумнівний: видалення заблоковано.
     GRACE_DAYS = строк копій (ops/backup.py, 14 знімків × 2 на добу = 7 днів).
  2. Недоставлена (без 'delivered' вебхука) НЕ видаляється ніколи. Старшу за LEAD_RETENTION_DAYS звіт називає (WARN)
     і завершується з кодом 3 — юніт «failed». Дослати: ops/outbox_requeue.py / ops/outbox_repair.py.
     Перевірено перебором: tests/test_lead_never_lost.py.

    LEAD_RETENTION_DAYS=<ціле ≥ 1>   — вік недоставленої для WARN; без нього — 30 (рішення власника 17.12)
    python3 ops/retention.py          — лише звіт
    python3 ops/retention.py --apply  — виконати

Одна транзакція BEGIN IMMEDIATE (сервер пише паралельно), спершу outbox (зовнішній ключ), потім leads;
PRAGMA secure_delete=ON — звільнені сторінки затираються (база — rollback journal). Номери не повторюються
(AUTOINCREMENT): CRM не злиє нову заявку зі старою.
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
# «У CRM» = рядок 'webhook' доставлено з квитанцією CRM (crm_ref) і жоден канал не 'pending' (той ще читатиме тіло).
MARK_DOOMED = """CREATE TEMP TABLE doomed AS SELECT l.id FROM leads l
    WHERE EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = 'webhook' AND o.status = 'delivered'
                  AND o.crm_ref IS NOT NULL AND o.delivered_at IS NOT NULL AND o.delivered_at < :grace)
      AND NOT EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.status = 'pending')
      -- той самий номер CRM у двох заявок або вже в надгробку — квитанція сумнівна, не видаляти (рецензія PR 284, M2)
      AND NOT EXISTS (SELECT 1 FROM outbox w JOIN outbox x ON x.crm_ref = w.crm_ref AND x.lead_id != w.lead_id
                      WHERE w.lead_id = l.id AND w.channel = 'webhook' AND x.channel = 'webhook')
      AND NOT EXISTS (SELECT 1 FROM outbox w JOIN lead_tombstones t ON t.crm_ref = w.crm_ref
                      WHERE w.lead_id = l.id AND w.channel = 'webhook')
      -- надгробок із тим самим id сайту вже є (неузгоджене відновлення) — не видаляти й не падати на UNIQUE
      AND NOT EXISTS (SELECT 1 FROM lead_tombstones t WHERE t.id = l.id)"""
# Доставлено голим 2xx (без квитанції) понад добу тому — дослати ще раз: CRM ідемпотентна за id сайту й відповість
# квитанцією {"ok":true,"id":N,"new":false}. Раз на запуск (щодня) — не частіше (рецензія PR 284, H1).
# Лише впродовж LEAD_RETENTION_DAYS після доставки: хибний URL, що завжди дає голий 2xx, не отримує тіло з даними
# клієнта вічно (рецензія PR 284); далі — WARN і код 3, ручний вихід — ops/outbox_requeue.py --receipt (нове вікно).
REQUEST_RECEIPT = """UPDATE outbox SET status = 'pending', attempts = 1, next_at = 0, last_error = 'receipt_missing'
    WHERE channel = 'webhook' AND status = 'delivered' AND crm_ref IS NULL AND delivered_at < :day
      AND delivered_at >= :cutoff"""
# Номер CRM, що повторюється (в іншої заявки чи в надгробку) — видалення заблоковано; рахуємо для WARN/коду 3.
COUNT_SUSPECT = """SELECT count(DISTINCT w.lead_id) FROM outbox w WHERE w.channel = 'webhook' AND w.crm_ref IS NOT NULL
    AND (EXISTS (SELECT 1 FROM outbox x WHERE x.crm_ref = w.crm_ref AND x.lead_id != w.lead_id AND x.channel = 'webhook')
         OR EXISTS (SELECT 1 FROM lead_tombstones t WHERE t.crm_ref = w.crm_ref OR t.id = w.lead_id))"""
# «Без квитанції CRM» — і недоставлені, і доставлені голим 2xx (хибний URL, CRM упала до commit).
COUNT_UNDELIVERED = """SELECT count(*) FROM leads l WHERE NOT EXISTS
    (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = 'webhook' AND o.status = 'delivered' AND o.crm_ref IS NOT NULL)"""
COUNT_UNDELIVERED_OLD = """SELECT count(*) FROM leads l WHERE l.created < :cutoff AND NOT EXISTS
    (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = 'webhook' AND o.status = 'delivered' AND o.crm_ref IS NOT NULL)"""
TOMBSTONE = """INSERT INTO lead_tombstones(id, crm_ref, deleted_at)
    SELECT d.id, o.crm_ref, :now FROM temp.doomed d JOIN outbox o ON o.lead_id = d.id AND o.channel = 'webhook'"""
GRACE_DAYS = 7
DEFAULT_WARN_DAYS = 30


def retention_days(raw):
    """None — не налаштовано; ціле ≥ 1 — строк; будь-що інше — помилка конфігурації (ValueError)."""
    if raw is None or raw.strip() == '':
        return None
    if not raw.strip().isdigit() or int(raw) < 1:
        raise ValueError(f'LEAD_RETENTION_DAYS має бути цілим ≥ 1, отримано {raw!r}')
    return int(raw)


def run(db_path, days, apply, now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()
    grace = (now - timedelta(days=GRACE_DAYS)).isoformat()
    with closing(sqlite3.connect(db_path, timeout=10, isolation_level=None)) as c:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA secure_delete=ON')
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'leads', 'outbox'} <= tables:   # стан доставки невідомий без outbox — не чіпати навмання
            raise sqlite3.DatabaseError('немає таблиць leads/outbox — це не мігрована база заявок (запустіть сервер)')
        if 'crm_ref' not in {r[1] for r in c.execute('PRAGMA table_info(outbox)')} or 'lead_tombstones' not in tables:
            raise sqlite3.DatabaseError('немає outbox.crm_ref / lead_tombstones — база не мігрована (запустіть сервер)')
        c.execute('BEGIN IMMEDIATE')
        try:
            c.execute(MARK_DOOMED, {'grace': grace})
            doomed = c.execute('SELECT count(*) FROM temp.doomed').fetchone()[0]
            if apply and doomed:
                c.execute(TOMBSTONE, {'now': now.isoformat()})
                c.execute('DELETE FROM outbox WHERE lead_id IN (SELECT id FROM temp.doomed)')
                c.execute('DELETE FROM leads WHERE id IN (SELECT id FROM temp.doomed)')
            c.execute('DROP TABLE temp.doomed')
            day = (now - timedelta(days=1)).isoformat()
            asked = c.execute(REQUEST_RECEIPT, {'day': day, 'cutoff': cutoff}).rowcount if apply else \
                c.execute("SELECT count(*) FROM outbox WHERE channel = 'webhook' AND status = 'delivered' AND crm_ref IS NULL "
                          "AND delivered_at < ? AND delivered_at >= ?", (day, cutoff)).fetchone()[0]
            suspect = c.execute(COUNT_SUSPECT).fetchone()[0]
            waiting = c.execute(COUNT_UNDELIVERED).fetchone()[0]
            old = c.execute(COUNT_UNDELIVERED_OLD, {'cutoff': cutoff}).fetchone()[0]
            c.execute('COMMIT')
        except BaseException:
            c.execute('ROLLBACK')
            raise
    return {'grace': grace, 'cutoff': cutoff, 'eligible': doomed, 'deleted': doomed if apply else 0, 'receipt_requested': asked,
            'undelivered_waiting': waiting, 'undelivered_old': old, 'suspect_receipts': suspect}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--apply', action='store_true', help='виконати (без прапорця — лише звіт)')
    args = ap.parse_args(argv)
    try:
        days = retention_days(os.environ.get('LEAD_RETENTION_DAYS')) or DEFAULT_WARN_DAYS
    except ValueError as e:
        print(f'retention FAIL: {e}', file=sys.stderr)
        return 1
    if not DB.is_file():
        print(f'retention FAIL: бази немає: {DB}', file=sys.stderr)
        return 1
    try:
        r = run(DB, days, args.apply)
    except sqlite3.Error as e:
        print(f'retention FAIL: {type(e).__name__}: {e}', file=sys.stderr)
        return 1
    act = 'виконано' if args.apply else 'сухий хід (без --apply нічого не змінено)'
    print(f"retention: {act}; видалено прийнятих CRM понад {GRACE_DAYS} дн.: {r['deleted'] if args.apply else r['eligible']}; "
          f"без квитанції CRM на сайті: {r['undelivered_waiting']} (не видаляються ніколи); "
          f"дослано по квитанцію: {r['receipt_requested']}")
    if r['suspect_receipts']:
        print(f"retention WARN: номер CRM повторюється в {r['suspect_receipts']} заявок — видалення заблоковано; "
              f"звірте з CRM (dev і live в одній CRM?)", file=sys.stderr)
    if r['undelivered_old']:
        print(f"retention WARN: без квитанції CRM старших за {days} дн.: {r['undelivered_old']} — failed: "
              f"відмови — ops/outbox_requeue.py --apply; доставлені голим 2xx — ops/outbox_requeue.py --receipt --apply "
              f"(автоматично — лише {days} дн. після доставки); перевірте LEAD_WEBHOOK_URL",
              file=sys.stderr)
    if r['undelivered_old'] or r['suspect_receipts']:
        return 3   # робота виконана, але юніт — «failed»: застряглі заявки видно (systemctl --failed)
    return 0


if __name__ == '__main__':
    sys.exit(main())
