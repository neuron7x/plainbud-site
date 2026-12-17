"""tools/funnel_report.py: воронка лише з наявного журналу й таблиці leads — агрегати, вхід заявки, виключення власних перевірок."""
import json
import sqlite3
import subprocess
import importlib.util
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / 'tools' / 'funnel_report.py'


def _fr():
    assert TOOL.is_file(), 'tools/funnel_report.py відсутній'
    spec = importlib.util.spec_from_file_location('funnel_report', TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

LOG = [
    '2026-12-14 10:00:00,1 INFO http client_hash=aaa method=GET status=200 route=home ttfb_ms=1',
    '2026-12-14 10:01:00,1 INFO http client_hash=aaa method=GET status=200 route=karta ttfb_ms=1',
    '2026-12-14 10:02:00,1 INFO http client_hash=bbb method=GET status=200 route=home ttfb_ms=1',
    '2026-12-14 10:03:00,1 INFO http client_hash=bbb method=GET status=404 route=home ttfb_ms=1',   # не 200 — не рахується
    '2026-12-14 10:04:00,1 INFO http client_hash=ccc method=GET status=200 route=static.css ttfb_ms=1',  # не сторінка
    '2026-12-15 11:00:00,1 INFO http client_hash=me method=GET status=200 route=home ttfb_ms=1',     # власна перевірка
    '2026-12-21 09:00:00,1 INFO http client_hash=ddd method=GET status=200 route=karta ttfb_ms=1',
    '2026-12-21 09:10:00,1 INFO http client_hash=eee method=GET status=200 route=ukryttia ttfb_ms=1',   # сторінка укриття (17.12)
]
ROWS = [
    ('2026-12-14T10:05:00', json.dumps({'type': 'rent', 'subject': 'Передзвоніть мені', 'contact': 'x'})),
    ('2026-12-14T10:06:00', json.dumps({'type': 'material', 'subject': 'Пісок', 'comment': 'Послуга: Пісок. Заявка з карти'})),
    ('2026-12-14T10:07:00', json.dumps({'type': 'rent', 'subject': 'Кран 25 т'})),
    ('2026-12-21T09:05:00', json.dumps({'type': 'other', 'subject': 'Інше', 'source': 'map'})),
    ('2026-12-21T09:12:00', json.dumps({'type': 'other', 'subject': 'Укриття ПМУ-10 на 10 осіб'})),          # вхід розділу укриття
]


def test_weeks_visitors_and_entries_are_counted_from_existing_records_only():
    fr = _fr()
    t = {r['week']: r for r in fr.report(LOG, ROWS, exclude={'me'})}
    assert list(t) == ['2026-W51', '2026-W52']
    w51 = t['2026-W51']
    assert (w51['visitors'], w51['home'], w51['karta']) == (2, 2, 1)          # aaa і bbb; 404, css і «me» — ні
    assert (w51['callback'], w51['map'], w51['form'], w51['leads']) == (1, 1, 1, 3)
    assert w51['conversion'] == 1.5
    assert (t['2026-W52']['map'], t['2026-W52']['visitors']) == (1, 2)
    assert (t['2026-W52']['ukryttia'], t['2026-W52']['shelter'], t['2026-W52']['form']) == (1, 1, 0)   # укриття — окремо, не «форма»


def test_own_checks_count_unless_excluded_and_zero_visitors_has_no_conversion():
    fr = _fr()
    with_me = {r['week']: r for r in fr.report(LOG, [], exclude=set())}
    assert with_me['2026-W52']['visitors'] == 2 and with_me['2026-W51']['visitors'] == 3   # «me» 15.12 — той самий тиждень W51
    only_leads = fr.report([], ROWS[:1])
    assert only_leads == [{'week': '2026-W51', 'visitors': 0, 'home': 0, 'karta': 0, 'ukryttia': 0, 'callback': 1, 'map': 0,
                           'shelter': 0, 'form': 0, 'leads': 1, 'conversion': None}]


def test_cli_prints_only_aggregates_never_client_fields(tmp_path):
    assert TOOL.is_file(), 'tools/funnel_report.py відсутній'
    (tmp_path / 'server.log').write_text('\n'.join(LOG), encoding='utf-8')
    c = sqlite3.connect(tmp_path / 'leads.db')
    c.execute('CREATE TABLE leads(id INTEGER PRIMARY KEY, created TEXT, type TEXT, payload TEXT)')
    c.executemany('INSERT INTO leads(created, type, payload) VALUES (?, ?, ?)',
                  [(d, 'rent', p.replace('"x"', '"0675550317"')) for d, p in ROWS])
    c.commit(); c.close()
    out = subprocess.run([sys.executable, 'tools/funnel_report.py', '--data', str(tmp_path), '--exclude', 'me', '--json'],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out)[0]['leads'] == 3
    for secret in ('0675550317', 'Кран', 'aaa', 'bbb'):
        assert secret not in out
