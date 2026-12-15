"""Ручне повторення застряглих заявок (ops/outbox_requeue.py, аудит А 15.12): failed → pending, рядок не видаляється.
Сухий хід нічого не змінює; --apply скидає attempts і ставить next_at=зараз, щоб воркер узяв у наступному такті."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from test_leads import LEAD, srv  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _requeue(db, *args):
    p = subprocess.run([sys.executable, str(ROOT / 'ops' / 'outbox_requeue.py'), '--db', str(db), *args],
                       capture_output=True, text=True, timeout=30)
    return p.returncode, json.loads(p.stdout or '{}')


def test_failed_leads_are_requeued_not_lost(srv):  # noqa: F811
    s = srv(LEAD_WEBHOOK_URL='http://127.0.0.1:1/x', LEAD_WEBHOOK_SECRET='x' * 16, DELIVERY_WORKER='0')
    assert s.post(LEAD, 'k-requeue-000001')[0] == 201
    con = sqlite3.connect(s.db); con.execute("UPDATE outbox SET status='failed', attempts=20"); con.commit(); con.close()
    rc, dry = _requeue(s.db)                                                  # сухий хід — лише показує
    assert rc == 0 and dry['failed_before'] == 1 and dry['requeued'] == 0 and dry['mode'] == 'dry-run'
    assert s.rows("SELECT status FROM outbox") == [('failed',)]               # без --apply нічого не змінено
    rc, done = _requeue(s.db, '--apply')
    assert rc == 0 and done['requeued'] == 1
    assert s.rows("SELECT status, attempts FROM outbox") == [('pending', 0)]  # назад у чергу, attempts скинуто
    assert s.rows("SELECT count(*) FROM outbox") == [(1,)]                    # НЕ видалено — заявка не втрачена
