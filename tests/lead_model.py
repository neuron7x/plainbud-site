"""Модельна перевірка інваріанта власника 17.12.2026: «не може бути, що заявки нема ні в CRM, ні на сайті».

Справжній код доставки й строку зберігання (server/outbox.py через server/app.py, ops/retention.py, ops/outbox_requeue.py,
ops/outbox_repair.py) у власному процесі; мережу й годинник підмінено: send() — сценарій відповіді каналу, time/datetime
у outbox — модельний годинник. Прийом заявки — прямий запис рядків leads/outbox (без HTTP-шляху app.py).
Після КОЖНОЇ події для кожної прийнятої заявки:
    I1  CRM має її повною  АБО  сайт має її повною (рядок із прийнятим тілом);
    I2  жоден канал ніколи не отримав неповне тіло.
Аксіома моделі: квитанція CRM ({"ok":true,"id":N}) = CRM зберегла (CRM відповідає так лише після commit). Голий 2xx
моделюється як найгірше — CRM НЕ зберегла (подія d_wh_bare), тож видалення без квитанції ця модель ловить. Не змодельовано: кілька серверів, ручний SQL, відкат годинника, часткове збереження
в CRM.
Режими: exhaustive — усі послідовності подій заданої довжини (обмежена перевірка моделі, детермінована);
random — N послідовностей фіксованими зернами (відтворювано: зерно в звіті).
Друк: один рядок JSON {'sequences', 'steps', 'violations': [...перші 5...]}."""
import argparse
import importlib.util
import itertools
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


app = load('app', ROOT / 'server' / 'app.py')
ob = app._outbox
sys.path.insert(0, str(ROOT / 'ops'))
retention = load('retention', ROOT / 'ops' / 'retention.py')
requeue = load('outbox_requeue', ROOT / 'ops' / 'outbox_requeue.py')
repair = load('outbox_repair', ROOT / 'ops' / 'outbox_repair.py')
DB = str(app.DB)


class Clock:
    t = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


class FakeTime:                                  # outbox: time.time() — модельний; monotonic/sleep — справжні
    def __getattr__(self, k):
        return getattr(__import__('time'), k)

    @staticmethod
    def time():
        return Clock.t.timestamp()


class FakeDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return Clock.t


ob.time = FakeTime()
ob.datetime = FakeDatetime
SCRIPT = {}                                      # channel → 'ok' | 'tr' | 'perm'
RECEIVED = {'webhook': {}, 'telegram': {}}       # channel → {lead_id: data}
BAD_SENDS = []


def send(channel, lead_id, data):
    if not (isinstance(data, dict) and data.get('contact')):
        BAD_SENDS.append((channel, lead_id))     # I2: неповне тіло пішло в канал
    outcome = SCRIPT.get(channel, 'ok')
    if outcome == 'tr':
        raise ob.TransientDeliveryError('model transient')
    if outcome == 'perm':
        raise ob.PermanentDeliveryError('model permanent')
    if outcome == 'bare':                        # голий 2xx: хибний шлях / CRM упала до commit — НЕ збережено, квитанції нема
        return None
    RECEIVED[channel][lead_id] = data
    return (1000 + lead_id, True) if channel == 'webhook' else None   # квитанція CRM {"ok":true,"id":N,"new":…} — після commit


ob.send = send
ACCEPTED = {}                                    # lead_id → прийняте тіло


def reset():
    c = app.db()
    c.execute('DELETE FROM outbox'); c.execute('DELETE FROM leads'); c.commit(); c.close()
    for v in RECEIVED.values():
        v.clear()
    ACCEPTED.clear(); BAD_SENDS.clear(); SCRIPT.clear()
    Clock.t = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


def new(channels=('telegram', 'webhook')):
    data = {'type': 'rent', 'subject': 'Модельна заявка', 'method': 'phone', 'contact': '0671234567', 'hours': '16'}
    c = app.db()
    lid = c.execute('INSERT INTO leads(created,type,payload,ip_hash,ua) VALUES(?,?,?,?,?)',
                    (Clock.t.isoformat(), 'rent', json.dumps(data, ensure_ascii=False), 'h', 'ua')).lastrowid
    for ch in channels:
        c.execute('INSERT INTO outbox(lead_id,channel) VALUES(?,?)', (lid, ch))
    c.commit(); c.close()
    data['id'] = lid
    ACCEPTED[lid] = data


def deliver(tg, wh):
    SCRIPT.update(telegram=tg, webhook=wh)
    ob.deliver_due(now=Clock.t.timestamp())


def tick(hours):
    Clock.t += timedelta(hours=hours)


EVENTS = {
    'new': lambda: new(),
    'new_wh_only': lambda: new(('webhook',)),
    'new_tg_only': lambda: new(('telegram',)),        # CRM не налаштовано (рецензія PR 284) — лише Telegram
    'd_ok': lambda: deliver('ok', 'ok'),
    'd_tg_ok_wh_tr': lambda: deliver('ok', 'tr'),
    'd_tg_tr_wh_ok': lambda: deliver('tr', 'ok'),
    'd_wh_perm': lambda: deliver('ok', 'perm'),
    'd_wh_bare': lambda: deliver('ok', 'bare'),
    'd_all_perm': lambda: deliver('perm', 'perm'),
    'tick_7h': lambda: tick(7),
    'tick_8d': lambda: tick(24 * 8),
    'tick_40d': lambda: tick(24 * 40),
    'retention': lambda: retention.run(DB, 30, apply=True, now=Clock.t),
    'requeue': lambda: requeue.main(['--apply', '--db', DB]),
    'redrive_wh': lambda: repair.main(['redrive', '--channel', 'webhook', '--apply', '--db', DB]),
    'backfill_tg': lambda: repair.main(['backfill', '--channel', 'telegram', '--apply', '--db', DB]),
    'backfill_wh': lambda: repair.main(['backfill', '--channel', 'webhook', '--apply', '--db', DB]),
}


def check(trace):
    c = app.db()
    rows = {r[0]: r[1] for r in c.execute('SELECT id, payload FROM leads')}
    c.close()
    out = []
    for lid, data in ACCEPTED.items():
        crm = RECEIVED['webhook'].get(lid)
        crm_full = crm is not None and crm.get('contact') == data['contact']
        site_full = lid in rows and json.loads(rows[lid]).get('contact') == data['contact']
        if not (crm_full or site_full):
            out.append({'I': 'I1 загублено', 'lead': lid, 'trace': trace})
    if BAD_SENDS:
        out.append({'I': 'I2 канал отримав неповне', 'sends': BAD_SENDS[:3], 'trace': trace})
    return out


def run_sequence(seq):
    import contextlib, io
    reset()
    violations, trace = [], []
    for ev in seq:
        trace.append(ev)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            EVENTS[ev]()
        violations += check(list(trace))
        if violations:
            break
    return violations, len(trace)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('exhaustive', 'random'), required=True)
    ap.add_argument('--depth', type=int, default=4)
    ap.add_argument('--count', type=int, default=200)
    ap.add_argument('--length', type=int, default=30)
    ap.add_argument('--events', default=','.join(EVENTS))
    a = ap.parse_args()
    names = a.events.split(',')
    seqs = (('new',) + rest for rest in itertools.product(names, repeat=a.depth)) if a.mode == 'exhaustive' else \
        ((lambda r: ['new'] + [r.choice(names) for _ in range(a.length)])(random.Random(seed)) for seed in range(a.count))
    total = steps = 0
    found = []
    seen = {'crm_received': 0, 'deleted_from_site': 0, 'failed_rows': 0, 'kept_undelivered': 0}
    for seq in seqs:
        v, n = run_sequence(seq)
        total += 1; steps += n
        c = app.db()
        fail = c.execute("SELECT count(*) FROM outbox WHERE status='failed'").fetchone()[0]
        alive = {r[0] for r in c.execute('SELECT id FROM leads')}
        c.close()
        seen['crm_received'] += len(RECEIVED['webhook']); seen['failed_rows'] += fail
        seen['deleted_from_site'] += len([lid for lid in ACCEPTED if lid not in alive])
        seen['kept_undelivered'] += len([lid for lid in ACCEPTED if lid in alive and lid not in RECEIVED['webhook']])
        if v and len(found) < 5:
            found += v[:1]
    print(json.dumps({'sequences': total, 'steps': steps, 'coverage': seen, 'violations': found}, ensure_ascii=False))


if __name__ == '__main__':
    main()
