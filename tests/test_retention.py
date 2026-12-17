"""Строк зберігання заявок на сайті (ops/retention.py; рішення власника 17.12: сайт — не сховище, але заявки не може не
бути ні в CRM, ні на сайті): прийняте CRM — видаляється через GRACE_DAYS, недоставлене — ніколи."""
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ops.retention import retention_days, run  # noqa: E402

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _db(path):
    c = sqlite3.connect(path)
    c.executescript('''
      CREATE TABLE leads(id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL, type TEXT NOT NULL,
        payload TEXT NOT NULL, ip_hash TEXT, ua TEXT, delivered TEXT, idem_key TEXT, payload_hash TEXT);
      CREATE TABLE outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER NOT NULL REFERENCES leads(id),
        channel TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
        next_at REAL NOT NULL DEFAULT 0, last_at REAL, last_error TEXT, delivered_at TEXT, crm_ref INTEGER,
        UNIQUE(lead_id, channel));
      CREATE TABLE lead_tombstones(id INTEGER PRIMARY KEY, crm_ref INTEGER NOT NULL, deleted_at TEXT NOT NULL);''')
    W, T = 'webhook', 'telegram'                       # webhook — CRM: лише його доставка З КВИТАНЦІЄЮ відкриває видалення
    rows = [  # (вік заявки, днів; [(канал, стан, доставлено днів тому)])
        (10, [(W, 'delivered', 10)]),                  # 1 CRM прийняла 10 дн. тому → видаляється
        (40, []),                                      # 2 канал не налаштовано → ціла, назавжди
        (40, [(W, 'failed', None), (T, 'delivered', 40)]),   # 3 CRM відмовила, Telegram дійшов → ціла
        (10, [(W, 'pending', None)]),                  # 4 у черзі → ціла
        (2, [(W, 'delivered', 2)]),                    # 5 CRM прийняла 2 дн. тому → ще у вікні страховки
        (10, [(W, 'delivered', 10), (T, 'pending', None)]),  # 6 Telegram ще чекає → ціла (той читатиме тіло)
        (400, [(T, 'delivered', 400)]),                # 7 лише Telegram (CRM не було) → ціла, назавжди
        (10, [(W, 'delivered-no-receipt', 10)]),       # 8 2xx без квитанції CRM → ціла, назавжди (рецензія PR 284)
    ]
    for age, states in rows:
        cur = c.execute('INSERT INTO leads(created,type,payload) VALUES(?,?,?)',
                        ((NOW - timedelta(days=age)).isoformat(), 'rent', '{"contact":"0671234567"}'))
        for ch, st, d in states:
            receipt = 900 + cur.lastrowid if (ch, st) == (W, 'delivered') else None   # номер рядка в CRM
            c.execute('INSERT INTO outbox(lead_id,channel,status,delivered_at,crm_ref) VALUES(?,?,?,?,?)',
                      (cur.lastrowid, ch, 'delivered' if st.startswith('delivered') else st,
                       None if d is None else (NOW - timedelta(days=d)).isoformat(), receipt))
    c.commit()
    c.close()


def _ids(path):
    with sqlite3.connect(path) as c:
        return [r[0] for r in c.execute('SELECT id FROM leads ORDER BY id')], \
               [r[0] for r in c.execute('SELECT lead_id FROM outbox ORDER BY id')]


ALL = [1, 2, 3, 4, 5, 6, 7, 8]


def test_dry_run_changes_nothing_and_reports(tmp_path):
    db = tmp_path / 'leads.db'
    _db(db)
    r = run(db, 30, apply=False, now=NOW)
    assert {'undelivered_old', 'grace'} <= set(r), r                    # звіт моделі 17.12
    assert r['eligible'] == 1 and r['deleted'] == 0 and r['undelivered_waiting'] == 5 and r['undelivered_old'] == 3   # 2,3,4,7 + 8 без квитанції
    assert r['receipt_requested'] == 1                                  # 8 — буде дослано по квитанцію (сухий хід — лише лік)
    assert _ids(db)[0] == ALL


def test_only_crm_accepted_leads_past_the_grace_window_are_deleted_and_undelivered_never(tmp_path):
    db = tmp_path / 'leads.db'
    _db(db)
    r = run(db, 30, apply=True, now=NOW)
    assert 'undelivered_old' in r, r
    leads, outbox = _ids(db)
    assert r['deleted'] == 1 and leads == [2, 3, 4, 5, 6, 7, 8] and 1 not in outbox    # outbox — разом із заявкою
    run(db, 30, apply=True, now=NOW + timedelta(days=3650))            # і через 10 років: лише прийняті CRM
    assert _ids(db)[0] == [2, 3, 4, 6, 7, 8]                            # 5 — понад вікно; 6 — Telegram чекає; 8 — без квитанції


def test_grace_window_boundary_is_strict(tmp_path):
    """Вікно страховки — 7 днів (буквально, не з константи модуля: інакше тест перевіряв би сам себе)."""
    db = tmp_path / 'leads.db'
    _db(db)
    at = NOW - timedelta(days=2) + timedelta(days=7)                    # заявка 5: рівно 7 днів після доставки
    assert run(db, 30, apply=True, now=at)['deleted'] == 1 and 5 in _ids(db)[0]   # видалено лише 1, заявка 5 — ще ні
    assert run(db, 30, apply=True, now=at + timedelta(seconds=1))['deleted'] == 1 and 5 not in _ids(db)[0]


def test_each_deletion_leaves_a_tombstone_with_the_crm_number_and_no_personal_data(tmp_path):
    """Рецензія PR 284 (M1): відновлення й репетиція мусять відрізняти «видалено, бо в CRM» від «втрачено»."""
    db = tmp_path / 'leads.db'
    _db(db)
    run(db, 30, apply=True, now=NOW)
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM lead_tombstones').fetchall() == [(1, 901, NOW.isoformat())]


def test_a_delivery_without_a_receipt_is_sent_again_for_one(tmp_path):
    """Рецензія PR 284 (H1): доставлене голим 2xx застрягало назавжди. Щодня такий рядок повертається в чергу
    (attempts = 1 — це повтор, тож CRM відповість квитанцією «new: false» і її буде прийнято)."""
    db = tmp_path / 'leads.db'
    _db(db)
    r = run(db, 30, apply=True, now=NOW)
    assert 'receipt_requested' in r, r
    assert r['receipt_requested'] == 1
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT status, attempts, last_error FROM outbox WHERE lead_id=8").fetchall() == [('pending', 1, 'receipt_missing')]


def test_a_crm_number_shared_by_two_leads_blocks_deletion(tmp_path):
    """Рецензія PR 284 (M2): той самий номер CRM у двох заявок (dev і live в одній CRM) — квитанція сумнівна."""
    control, db = tmp_path / 'control.db', tmp_path / 'leads.db'
    _db(control)
    run(control, 30, apply=True, now=NOW + timedelta(days=30))
    assert not {1, 5} & set(_ids(control)[0])                         # контроль: без дубля обидві видалено
    _db(db)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE outbox SET crm_ref = 901 WHERE lead_id = 5 AND channel = 'webhook'")   # як у заявки 1
    run(db, 30, apply=True, now=NOW + timedelta(days=30))
    assert {1, 5} <= set(_ids(db)[0])                                   # з дублем — обидві лишились


def test_a_crm_number_already_in_a_tombstone_blocks_deletion_and_fails_the_unit(tmp_path):
    """Рецензія PR 284 (п.4, п.8): номер CRM, що вже є в надгробку, — сумнівна квитанція: видалення заблоковано, і це
    не мовчки — suspect_receipts і код 3."""
    control, db = tmp_path / 'control.db', tmp_path / 'leads.db'
    _db(control)
    assert 5 not in (lambda: (run(control, 30, apply=True, now=NOW + timedelta(days=30)), _ids(control)[0])[1])()
    _db(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO lead_tombstones VALUES (999, 905, 't')")      # 905 — квитанція заявки 5
    r = run(db, 30, apply=True, now=NOW + timedelta(days=30))
    assert 'suspect_receipts' in r, r
    assert 5 in _ids(db)[0] and r['suspect_receipts'] == 1


def test_a_lead_whose_id_is_already_tombstoned_is_kept_and_flagged_not_a_crash(tmp_path):
    """Неузгоджене відновлення: рядок заявки 1 і надгробок 1 з іншим номером CRM. Було: UNIQUE падав і зупиняв усе
    видалення. Тепер: заявку 1 не чіпаємо (suspect), решта йде своїм порядком."""
    db = tmp_path / 'leads.db'
    _db(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO lead_tombstones VALUES (1, 12345, 't')")
    r = run(db, 30, apply=True, now=NOW + timedelta(days=30))
    assert 1 in _ids(db)[0] and 5 not in _ids(db)[0] and r['suspect_receipts'] >= 1


def test_a_suspect_receipt_fails_the_unit_even_without_old_undelivered(tmp_path):
    """Рецензія PR 284 (п.8): дубль номера CRM блокує видалення — і юніт мусить бути «failed», а не мовчати."""
    db = tmp_path / 'leads.db'
    _db(db)
    with sqlite3.connect(db) as c:
        c.execute("DELETE FROM outbox WHERE lead_id IN (2, 3, 7)"); c.execute("DELETE FROM leads WHERE id IN (2, 3, 7)")  # лише свіжі
        c.execute("INSERT INTO lead_tombstones VALUES (999, 905, 't')")
    env = {**os.environ, 'LEAD_DB': str(db), 'LEAD_RETENTION_DAYS': '30'}
    out = subprocess.run([sys.executable, str(ROOT / 'ops/retention.py'), '--apply'], env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 3 and 'номер CRM повторюється' in out.stderr, (out.returncode, out.stderr[-300:])


def test_resends_for_a_receipt_stop_after_the_warn_age(tmp_path):
    """Рецензія PR 284 (п.6): хибний URL з голим 2xx отримував тіло з даними клієнта вічно. Досилання — лише для
    заявок, молодших за LEAD_RETENTION_DAYS."""
    db = tmp_path / 'leads.db'
    _db(db)
    r = run(db, 5, apply=True, now=NOW)                                 # заявка 8 — 10 днів: старша за 5
    assert 'receipt_requested' in r, r
    assert r['receipt_requested'] == 0


def test_a_bare_2xx_without_a_crm_receipt_never_deletes(tmp_path):
    """Рецензії PR 284: 2xx — лише транспорт (не той шлях, CRM упала до commit). Без квитанції CRM ({"ok": true,
    "id": N} після commit) заявка лежить на сайті скільки завгодно."""
    db = tmp_path / 'leads.db'
    _db(db)
    run(db, 30, apply=True, now=NOW + timedelta(days=3650))
    assert 1 not in _ids(db)[0] and 8 in _ids(db)[0]                    # з квитанцією — видалено; голий 2xx — ні


def test_old_undelivered_fail_the_unit_with_code_3_and_stay(tmp_path):
    """Заявка, якої немає в CRM, лежить ціла; старша за LEAD_RETENTION_DAYS — код 3, юніт «failed» (видно людині)."""
    db = tmp_path / 'leads.db'
    _db(db)
    env = {**os.environ, 'LEAD_DB': str(db), 'LEAD_RETENTION_DAYS': '30'}
    out = subprocess.run([sys.executable, str(ROOT / 'ops/retention.py'), '--apply'], env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 3 and 'WARN' in out.stderr, (out.returncode, out.stderr[-300:])
    assert {2, 3, 7} <= set(_ids(db)[0])


def test_without_the_setting_the_owner_default_applies(tmp_path):
    db = tmp_path / 'leads.db'
    _db(db)
    env = {k: v for k, v in os.environ.items() if k != 'LEAD_RETENTION_DAYS'} | {'LEAD_DB': str(db)}
    out = subprocess.run([sys.executable, str(ROOT / 'ops/retention.py'), '--apply'], env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 3 and 'старших за 30 дн.' in out.stderr     # поріг WARN — 30 (рішення власника)
    assert 2 in _ids(db)[0] and 7 in _ids(db)[0]                        # недоставлені — цілі


@pytest.mark.parametrize('raw,expected', [(None, None), ('', None), (' ', None), ('30', 30), ('1', 1)])
def test_retention_days_parses_only_positive_integers(raw, expected):
    assert retention_days(raw) == expected


@pytest.mark.parametrize('raw', ['0', '-5', '30d', '1.5', 'abc'])
def test_retention_days_rejects_garbage(raw):
    with pytest.raises(ValueError):
        retention_days(raw)


def test_bad_config_and_unmigrated_db_fail_closed(tmp_path):
    db = tmp_path / 'leads.db'
    _db(db)
    base = {**os.environ, 'LEAD_DB': str(db)}
    bad = subprocess.run([sys.executable, str(ROOT / 'ops/retention.py'), '--apply'],
                         env=base | {'LEAD_RETENTION_DAYS': '0'}, capture_output=True, text=True, timeout=30)
    assert bad.returncode == 1 and _ids(db)[0] == ALL
    legacy = tmp_path / 'legacy.db'
    with sqlite3.connect(legacy) as c:
        c.execute('CREATE TABLE leads(id INTEGER PRIMARY KEY, created TEXT, type TEXT, payload TEXT, delivered TEXT)')
    out = subprocess.run([sys.executable, str(ROOT / 'ops/retention.py'), '--apply'],
                         env=base | {'LEAD_DB': str(legacy), 'LEAD_RETENTION_DAYS': '30'},
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 1 and 'outbox' in out.stderr


def test_secure_delete_is_switched_on_before_any_delete(tmp_path, monkeypatch):
    """Затирання звільнених сторінок не можна лишати на розсуд збірки SQLite (у Debian воно ввімкнене за
    замовчуванням, в інших збірках — ні): інструмент вмикає його сам, до першого DELETE."""
    import ops.retention as retention
    db = tmp_path / 'leads.db'
    _db(db)
    seen, real = [], sqlite3.connect

    def spy(*a, **k):
        conn = real(*a, **k)
        conn.set_trace_callback(seen.append)
        return conn
    monkeypatch.setattr(retention.sqlite3, 'connect', spy)
    run(db, 30, apply=True, now=NOW)
    norm = [q.strip().upper() for q in seen]
    first_delete = next((i for i, q in enumerate(norm) if q.startswith('DELETE')), None)
    assert first_delete is not None, 'прийняту CRM заявку понад вікно не видалено'
    assert 'PRAGMA SECURE_DELETE=ON' in norm[:first_delete], norm[:first_delete]


def test_deleted_payload_bytes_do_not_remain_in_the_file(tmp_path):
    db = tmp_path / 'leads.db'
    _db(db)
    marker = 'ОСОБИСТИЙ-ТЕЛЕФОН-0671234567'
    with sqlite3.connect(db) as c:
        c.execute('UPDATE leads SET payload=? WHERE id=1', (marker,))   # 1 — прийнята CRM понад вікно, видаляється
    run(db, 30, apply=True, now=NOW)
    assert marker.encode() not in db.read_bytes()
