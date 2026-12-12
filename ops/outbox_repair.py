#!/usr/bin/env python3
"""Ремонт черги доставки заявок. Без --apply — лише звіт; жодних даних заявок у виводі, тільки лічильники.

    python3 ops/outbox_repair.py backfill --channel webhook [--after-id N] [--apply]
    python3 ops/outbox_repair.py redrive  --channel webhook [--apply]

backfill — заявки, прийняті до того, як канал налаштували. Рядок черги створюється лише для каналів, налаштованих у
  момент заявки, тож заявка, прийнята без каналу CRM, після його підключення не пішла б туди ніколи. Команда додає
  такий рядок кожній заявці, якій його бракує (--after-id обмежує заявками з id понад N). Повтор нічого не змінює:
  UNIQUE(lead_id, channel).
redrive  — остаточні відмови (status='failed'): одна відповідь 4xx приймача (скажімо, 401 під час його розгортання)
  знімає заявку з черги назавжди. Команда повертає такі рядки в чергу з нульовим лічильником спроб.

Зміна — одна транзакція BEGIN IMMEDIATE; сервер може працювати — воркер підхопить рядки на наступному такті. Приймач
ідемпотентний за id заявки (контракт у AGENTS.md), тому повторна доставка не створює дубля. Чи слати старі заявки в
щойно підключену CRM — рішення власника: звідси --after-id і звіт до --apply.
Код: 0 — виконано або звіт; 2 — база недоступна чи без таблиць черги (нічого не змінено).
"""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from statepath import lead_db  # noqa: E402

CHANNELS = ('telegram', 'webhook')                      # ті самі назви, що дає channels() у server/app.py


# Лише статичні запити з параметрами (bandit B608): жодного складання SQL рядками.
COUNT_MISSING = """SELECT count(*) FROM leads l WHERE l.id > :after
                   AND NOT EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = :channel)"""
ADD_MISSING = """INSERT OR IGNORE INTO outbox(lead_id, channel) SELECT l.id, :channel FROM leads l WHERE l.id > :after
                 AND NOT EXISTS (SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = :channel)"""
COUNT_FAILED = "SELECT count(*) FROM outbox WHERE status = 'failed' AND channel = :channel AND lead_id > :after"
REQUEUE_FAILED = """UPDATE outbox SET status = 'pending', attempts = 0, next_at = 0
                    WHERE status = 'failed' AND channel = :channel AND lead_id > :after"""
QUERIES = {'backfill': (COUNT_MISSING, ADD_MISSING), 'redrive': (COUNT_FAILED, REQUEUE_FAILED)}


def run(db_path, action, channel, after_id=0, apply=False):
    """{'candidates': скільки рядків підпадає, 'changed': скільки змінено}; виняток sqlite3.Error/OSError — база недоступна."""
    if not Path(db_path).is_file():
        raise OSError('missing database')
    with closing(sqlite3.connect(db_path, timeout=30, isolation_level=None)) as c:   # транзакцію ведемо самі
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('BEGIN IMMEDIATE')
        try:
            count, change = QUERIES[action]
            args = {'channel': channel, 'after': after_id}
            found = c.execute(count, args).fetchone()[0]
            changed = c.execute(change, args).rowcount if apply and found else 0
            c.execute('COMMIT')
        except BaseException:
            c.execute('ROLLBACK')
            raise
    return {'candidates': found, 'changed': changed}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('action', choices=('backfill', 'redrive'))
    ap.add_argument('--channel', required=True, choices=CHANNELS)
    ap.add_argument('--after-id', type=int, default=0, help='лише заявки з id понад це число')
    ap.add_argument('--db', type=Path, default=lead_db())
    ap.add_argument('--apply', action='store_true', help='змінити (без прапорця — лише звіт)')
    a = ap.parse_args(argv)
    try:
        out = run(a.db, a.action, a.channel, max(0, a.after_id), a.apply)
    except (OSError, sqlite3.Error) as e:
        print(json.dumps({'ok': False, 'action': a.action, 'reason': 'storage_unavailable', 'error_type': type(e).__name__}))
        return 2
    print(json.dumps({'ok': True, 'action': a.action, 'channel': a.channel, 'applied': a.apply, **out}, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
