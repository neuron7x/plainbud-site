"""Ремонт черги доставки (ops/outbox_repair.py). Дві тихі втрати, знайдені аудитом 12.12:

1. Рядок черги створюється лише для каналів, налаштованих у момент заявки. Заявки, прийняті до підключення CRM, після
   підключення не пішли б туди ніколи — засобу дозаповнити чергу не було.
2. Одна відповідь 4xx приймача (скажімо, 401 під час його розгортання) знімає заявку з черги назавжди — засобу
   повернути її в чергу не було.

Умови спростування: звіт без --apply щось змінює; повтор --apply змінює ще раз; дозаповнені чи повернуті рядки сервер
не доставляє; у виводі є дані заявки."""
import hashlib
import hmac
import importlib.util
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from test_leads import LEAD, Stub, srv, wait_for  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'ops' / 'outbox_repair.py'


def repair(db, *args):
    assert TOOL.is_file(), 'ops/outbox_repair.py відсутній'
    p = subprocess.run([sys.executable, str(TOOL), *args, '--db', str(db)], env={'PATH': '/usr/bin:/bin'}, text=True, capture_output=True, timeout=60)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None)


def test_leads_accepted_before_the_channel_existed_reach_it_after_backfill(srv):  # noqa: F811
    first = srv()                                                              # жодного каналу: заявки лише в базі
    for i in range(3):
        assert first.post({**LEAD, 'subject': f'Кран, заявка {i}'}, f'k-backfill-{i:06d}')[0] == 201
    assert first.rows('SELECT count(*) FROM outbox') == [(0,)]
    first.kill()
    code, report = repair(first.db, 'backfill', '--channel', 'webhook')
    assert (code, report) == (0, {'ok': True, 'action': 'backfill', 'channel': 'webhook', 'applied': False, 'candidates': 3, 'changed': 0})
    assert first.rows('SELECT count(*) FROM outbox') == [(0,)]                 # звіт нічого не змінив
    assert repair(first.db, 'backfill', '--channel', 'webhook', '--after-id', '1', '--apply')[1]['changed'] == 2   # лише заявки 2 і 3
    assert repair(first.db, 'backfill', '--channel', 'webhook', '--after-id', '1', '--apply')[1] == {
        'ok': True, 'action': 'backfill', 'channel': 'webhook', 'applied': True, 'candidates': 0, 'changed': 0}    # повтор — нуль змін
    assert repair(first.db, 'backfill', '--channel', 'webhook', '--apply')[1]['changed'] == 1
    assert first.rows('SELECT lead_id, channel, status, attempts FROM outbox ORDER BY lead_id') == [(i, 'webhook', 'pending', 0) for i in (1, 2, 3)]
    crm = Stub()
    second = srv(LEAD_WEBHOOK_URL=crm.url + '/hook', LEAD_WEBHOOK_SECRET='sec')   # та сама база, канал уже налаштовано
    try:
        assert wait_for(lambda: second.rows("SELECT count(*) FROM outbox WHERE status='delivered'") == [(3,)], timeout=30)
    finally:
        crm.close()
    assert len(crm.hits) == 3
    for _, body, headers in crm.hits:                                          # доставлено справжнім шляхом: підпис HMAC тіла
        signature = next(v for k, v in headers.items() if k.lower() == 'x-pbt-signature')
        assert hmac.compare_digest(signature.removeprefix('sha256='), hmac.new(b'sec', body, hashlib.sha256).hexdigest())
    assert second.rows("SELECT count(*) FROM leads WHERE delivered = 'webhook'") == [(3,)]


def test_a_permanent_refusal_is_requeued_and_delivered_by_the_running_server(srv):  # noqa: F811
    crm = Stub([401])                                                          # приймач саме розгортався: одна відмова 401
    s = srv(LEAD_WEBHOOK_URL=crm.url + '/hook', LEAD_WEBHOOK_SECRET='sec')
    try:
        assert s.post(LEAD, 'k-redrive-000001')[0] == 201
        assert wait_for(lambda: s.rows('SELECT status, attempts FROM outbox') == [('failed', 1)], timeout=20)
        assert repair(s.db, 'redrive', '--channel', 'telegram', '--apply')[1]['candidates'] == 0      # чужий канал не чіпаємо
        assert repair(s.db, 'redrive', '--channel', 'webhook')[1] == {
            'ok': True, 'action': 'redrive', 'channel': 'webhook', 'applied': False, 'candidates': 1, 'changed': 0}
        assert s.rows('SELECT status FROM outbox') == [('failed',)]            # звіт нічого не змінив
        assert repair(s.db, 'redrive', '--channel', 'webhook', '--apply')[1]['changed'] == 1
        assert wait_for(lambda: s.rows('SELECT status, attempts FROM outbox') == [('delivered', 1)], timeout=20)   # воркер підхопив сам
    finally:
        crm.close()
    assert len(crm.hits) == 2 and repair(s.db, 'redrive', '--channel', 'webhook', '--apply')[1]['candidates'] == 0


def test_unavailable_storage_and_an_unknown_channel_change_nothing(tmp_path):
    assert repair(tmp_path / 'absent.db', 'backfill', '--channel', 'webhook', '--apply') == (
        2, {'ok': False, 'action': 'backfill', 'reason': 'storage_unavailable', 'error_type': 'OSError'})
    junk = tmp_path / 'junk.db'
    junk.write_bytes(b'not a database' * 100)
    code, report = repair(junk, 'redrive', '--channel', 'webhook', '--apply')
    assert code == 2 and report['reason'] == 'storage_unavailable' and junk.read_bytes() == b'not a database' * 100
    empty = tmp_path / 'empty.db'
    sqlite3.connect(empty).close()
    assert repair(empty, 'backfill', '--channel', 'webhook', '--apply')[0] == 2            # бази без таблиць черги не «ремонтуємо»
    assert repair(empty, 'backfill', '--channel', 'sms', '--apply') == (2, None)             # невідомий канал — відмова до будь-якої дії


def test_channel_names_are_the_ones_the_server_gives():
    assert TOOL.is_file(), 'ops/outbox_repair.py відсутній'
    spec = importlib.util.spec_from_file_location('outbox_repair_probe', TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    outbox = ROOT / 'server' / 'outbox.py'
    assert outbox.is_file(), 'server/outbox.py відсутній (канали доставки — там, аудит №11)'
    body = outbox.read_text(encoding='utf-8').split('def channels():', 1)[1].split('\nclass ', 1)[0]
    assert sorted(re.findall(r"out\.append\('(\w+)'\)", body)) == sorted(tool.CHANNELS) == ['telegram', 'webhook']
