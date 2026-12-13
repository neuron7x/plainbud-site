"""Детермінована надійність рантайму в мінливому середовищі (власник 11.12): стрибок годинника, довгий простій
приймача, необмежений журнал на спільному диску. Приймач — синтетична заглушка; про справжню CRM нічого не доводить."""
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from test_leads import LEAD, Stub, srv  # noqa: F401
from test_outbox_state_machine import SECRET, Receiver, _row

ROOT = Path(__file__).resolve().parent.parent


def test_clock_jump_back_does_not_freeze_a_pending_retry(srv):
    """Годинник відкотили назад на 30 діб (NTP/RTC після простою): next_at, далі за стелю паузи 6 год, неможливий
    без стрибка — заявку слати одразу, а не через 30 діб."""
    r = Receiver([500, 200])
    try:
        s = srv(LEAD_WEBHOOK_URL=r.url, LEAD_WEBHOOK_SECRET=SECRET, DELIVERY_BACKOFF_S='3600')
        assert s.post(LEAD, 'k-clock-jump')[0] == 201
        end = time.monotonic() + 15
        while time.monotonic() < end and s.rows('SELECT attempts FROM outbox') != [(1,)]:
            time.sleep(.05)
        c = sqlite3.connect(s.db)
        c.execute('UPDATE outbox SET next_at = ?', (time.time() + 30 * 86400,))
        c.commit(); c.close()
        end = time.monotonic() + 10
        while time.monotonic() < end and s.rows('SELECT status FROM outbox') != [('delivered',)]:
            time.sleep(.05)
        assert _row(s) == ('delivered', 2, None, 1) and r.attempts == [1, 1]
    finally:
        r.close()


def test_default_retry_window_survives_a_weekend_outage(tmp_path):
    """Типові налаштування: остання спроба не раніше ніж через 48 год після першої (було 8 спроб ≈ 64 хв)."""
    code = (f"import importlib.util as u; s=u.spec_from_file_location('app',{str(ROOT / 'server/app.py')!r}); "
            "a=u.module_from_spec(s); s.loader.exec_module(a); "
            "print(sum(min(a._outbox.DELIVERY_BACKOFF_S * 2 ** (n - 1), a._outbox.DELIVERY_BACKOFF_MAX_S) for n in range(1, a._outbox.DELIVERY_MAX_ATTEMPTS)))")
    env = {'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(tmp_path)}
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env, cwd=ROOT, timeout=60)
    assert out.returncode == 0, out.stderr
    assert float(out.stdout) >= 48 * 3600, out.stdout


def test_log_rotates_within_its_disk_budget(srv):
    """LOG_MAX_MB: журнал ротується сам (user-юніт без logrotate на спільному /home): ≤ 6 поколінь, кожне ≈ межі."""
    s = srv(LOG_MAX_MB='0.002')
    for i in range(60):
        s.post(LEAD, f'k-log-{i}')
    gens = sorted(p.name for p in s.data.glob('server.log*'))
    assert 'server.log.1' in gens and len(gens) <= 6, gens
    assert all(p.stat().st_size <= 2 * 0.002 * 1024 * 1024 for p in s.data.glob('server.log*')), gens


def test_the_delivery_worker_schedules_each_retry_by_the_capped_doubling_rule(tmp_path):
    """Аудит 12.12 (P1-5): тест вище перераховує формулу з констант і не торкається коду, що справді ставить next_at, —
    мутант «2**att» чи прибрана стеля пережили б його. Тут сам воркер (deliver_due) обробляє відмову приймача 503 для
    рядка з n−1 попередніми спробами, а тест читає збережену паузу next_at − last_at: 30 с · 2^(n−1), але не більше 6 год."""
    receiver = Stub([503] * 12)
    code = (f"import importlib.util as u, json; s=u.spec_from_file_location('app',{str(ROOT / 'server/app.py')!r}); "
            "a=u.module_from_spec(s); s.loader.exec_module(a); out=[]\n"
            "for n in range(1, 13):\n"
            "    c=a.db(); cur=c.execute(\"INSERT INTO leads(created,type,payload) VALUES('t','rent',?)\", (json.dumps({'type':'rent','subject':'x','method':'phone','contact':'0671234567'}),))\n"
            "    lid=cur.lastrowid; c.execute(\"INSERT INTO outbox(lead_id,channel,attempts,next_at) VALUES(?,'webhook',?,0)\", (lid, n-1)); c.commit(); c.close()\n"
            "    a._outbox.deliver_due()\n"
            "    c=a.db(); att,last,nxt,st=c.execute('SELECT attempts,last_at,next_at,status FROM outbox WHERE lead_id=?',(lid,)).fetchone()\n"
            "    c.execute(\"UPDATE outbox SET status='failed' WHERE lead_id=?\",(lid,)); c.commit(); c.close()\n"
            "    out.append([n, att, st, round(nxt-last, 3)])\n"
            "print(json.dumps(out))")
    env = {'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(tmp_path), 'LEAD_DB': str(tmp_path / 'l.db'), 'DELIVERY_WORKER': '0',
           'LEAD_WEBHOOK_URL': receiver.url + '/hook', 'LEAD_WEBHOOK_SECRET': 'sec', 'DELIVERY_TIMEOUT': '2', 'PBT_ENV_FILE': '/dev/null'}
    try:
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=120)
    finally:
        receiver.close()
    assert out.returncode == 0, out.stderr[-800:]
    rows = __import__('json').loads(out.stdout.strip().splitlines()[-1])
    assert [r[:3] for r in rows] == [[n, n, 'pending'] for n in range(1, 13)], rows          # 12 < 20 спроб — ще не остаточна відмова
    assert [r[3] for r in rows] == [float(min(30 * 2 ** (n - 1), 6 * 3600)) for n in range(1, 13)], rows
