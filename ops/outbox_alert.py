#!/usr/bin/env python3
"""Тривога доставки заявок у CRM (рішення CRM-оркестратора 16.12): недоставлених (pending/failed) > 0 довше ALERT_AFTER_S
(типово 900 с) → Telegram власнику з числом, повтор не частіше разу на годину; коли знову 0 — одне коротке «доставлено».
Лише агрегати (кількість і вік найстаршої), без даних клієнтів. Без TELEGRAM_* — нічого не шле (код 0).
Таймер pbt-site-outbox-alert (5 хв) на VPS; стан «тривогу надіслано» — <--state>/outbox-alert.json (власний каталог юніта).

    outbox_alert.py [--db PATH]
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alert  # noqa: E402
from statepath import lead_db  # noqa: E402

REPEAT_S = 3600


def stalled(db, now):
    """(кількість недоставлених, вік найстаршої, с) — лише агрегати; база відкривається лише для читання."""
    c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    try:
        # Недоставлене В CRM = немає доставленого рядка 'webhook' — і заявка без такого рядка взагалі (прийнята, коли
        # вебхук не був налаштований; рецензія PR 284: її не бачила жодна тривога). Telegram, що відмовив, — не CRM.
        # Квитанція CRM (crm_ref, 17.12): голий 2xx без неї — теж «CRM не підтвердила» (хибний URL, CRM упала до commit).
        n, oldest = c.execute("SELECT count(*), min(l.created) FROM leads l WHERE NOT EXISTS "
                              "(SELECT 1 FROM outbox o WHERE o.lead_id = l.id AND o.channel = 'webhook' AND o.status = 'delivered' "
                              "AND o.crm_ref IS NOT NULL)").fetchone()
    finally:
        c.close()
    if not n:
        return 0, 0.0
    created = datetime.fromisoformat(oldest)
    created = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
    return n, max(0.0, now - created.timestamp())


def step(db, env=os.environ, state=None, now=None):
    now = time.time() if now is None else now
    after = float(env.get('ALERT_AFTER_S') or 900)
    sdir = Path(state or env.get('STATE_DIRECTORY') or '/var/lib/pbt-site-alert')
    flag = sdir / 'outbox-alert.json'
    alerted = flag.is_file() and json.loads(flag.read_text()).get('alerted') is True
    n, age = stalled(db, now)
    if n and age >= after:
        r = alert.send('outbox', env, state=sdir, now=now, quiet_s=REPEAT_S,
                       text=f'{n} заявок не доставлено в CRM довше {int(age // 60)} хв — перевірте, чи працює CRM')
        if r == 'sent':
            sdir.mkdir(parents=True, exist_ok=True)
            flag.write_text(json.dumps({'alerted': True}))
        return r
    if not n and alerted:
        r = alert.send('outbox-ok', env, state=sdir, now=now, quiet_s=0, text='заявки знову доставляються в CRM — доставлено')
        if r in ('sent', 'off'):
            flag.unlink()
        return 'resolved' if r == 'sent' else r
    return 'ok'


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--db', type=Path, default=lead_db())
    a.add_argument('--state', type=Path, help='каталог стану (власний StateDirectory юніта)')
    o = a.parse_args(argv)
    print(step(o.db, state=o.state))
    return 0


if __name__ == '__main__':
    sys.exit(main())
