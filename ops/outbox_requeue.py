#!/usr/bin/env python3
"""Ручне повторення застряглих заявок: failed → pending (аудит А 15.12). Коли CRM лягала довше вікна повторів
(≈62,5 год) або мінявся секрет, рядок стає failed і більше не доставляється сам — тривогу б'є plainbud-outbox-health,
а дослати треба людині. Цей інструмент скидає failed назад у pending (attempts=0, next_at=зараз), і воркер бере їх
у наступному такті. Рядок НІКОЛИ не видаляється (без втрати заявки); діє лише на status='failed'.

  python3 ops/outbox_requeue.py --apply [--id N] [--db …]   # без --apply лише показує, скільки failed (сухий хід)

Fail-closed: без --apply нічого не змінює; пише JSON-підсумок; працює під коротшою транзакцією (WAL сумісний із живим
сервером). ID заявки (lead_id) у --id адресує одну; без нього — усі failed.
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from statepath import lead_db  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--db', type=Path, default=None)
    ap.add_argument('--id', type=int, default=None, help='lead_id однієї заявки; без нього — усі failed')
    ap.add_argument('--apply', action='store_true', help='без нього — лише показати (сухий хід)')
    ap.add_argument('--receipt', action='store_true',
                    help='замість failed — вебхук, доставлений голим 2xx без квитанції CRM: дослати по квитанцію '
                         '(attempts=1 — це повтор, тож ідемпотентна відповідь CRM «new: false» стане квитанцією)')
    a = ap.parse_args(argv)
    db = a.db or lead_db()
    if a.receipt:                                                        # рецензія PR 284 (шоста, M1): вихід із глухого кута
        if a.id is not None:
            count_sql = "SELECT count(*) FROM outbox WHERE channel='webhook' AND status='delivered' AND crm_ref IS NULL AND lead_id=?"
            requeue_sql = ("UPDATE outbox SET status='pending', attempts=1, next_at=?, last_error='receipt_missing' "
                           "WHERE channel='webhook' AND status='delivered' AND crm_ref IS NULL AND lead_id=?")
            count_args, requeue_args = (a.id,), (int(time.time()), a.id)
        else:
            count_sql = "SELECT count(*) FROM outbox WHERE channel='webhook' AND status='delivered' AND crm_ref IS NULL"
            requeue_sql = ("UPDATE outbox SET status='pending', attempts=1, next_at=?, last_error='receipt_missing' "
                           "WHERE channel='webhook' AND status='delivered' AND crm_ref IS NULL")
            count_args, requeue_args = (), (int(time.time()),)
        return _apply(db, a, count_sql, requeue_sql, count_args, requeue_args, 'receipt')
    # Статичні запити (без f-string SQL): адресація однієї заявки чи всіх failed — через окремі сталі рядки й зв'язані ?.
    if a.id is not None:
        count_sql = "SELECT count(*) FROM outbox WHERE status='failed' AND lead_id=?"
        requeue_sql = "UPDATE outbox SET status='pending', attempts=0, next_at=?, last_error='requeued' WHERE status='failed' AND lead_id=?"
        count_args, requeue_args = (a.id,), (int(time.time()), a.id)
    else:
        count_sql = "SELECT count(*) FROM outbox WHERE status='failed'"
        requeue_sql = "UPDATE outbox SET status='pending', attempts=0, next_at=?, last_error='requeued' WHERE status='failed'"
        count_args, requeue_args = (), (int(time.time()),)
    return _apply(db, a, count_sql, requeue_sql, count_args, requeue_args, 'all_failed')


def _apply(db, a, count_sql, requeue_sql, count_args, requeue_args, scope):
    con = sqlite3.connect(db, timeout=10)
    try:
        con.execute('PRAGMA busy_timeout=10000')
        failed = con.execute(count_sql, count_args).fetchone()[0]
        changed = 0
        if a.apply and failed:
            with con:                                                        # одна транзакція; WAL — не блокує читачів сервера
                changed = con.execute(requeue_sql, requeue_args).rowcount
    finally:
        con.close()
    print(json.dumps({'ok': True, 'db': str(db), 'failed_before': failed, 'requeued': changed,
                      'mode': 'apply' if a.apply else 'dry-run', 'scope': 'lead_id ' + str(a.id) if a.id is not None else scope},
                     ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
