"""Quantified Python-heap cardinality stress for the in-memory IP limiter.

Evidence is limited to the deterministic isolated-process Python heap; this
is NOT a server RSS, HTTP throughput or 30-minute soak certification.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_25000_distinct_identities_do_not_expand_active_rate_state(tmp_path):
    script = r'''
import gc
import importlib.util
import json
from pathlib import Path
import tracemalloc

path = Path('server/app.py').resolve()
spec = importlib.util.spec_from_file_location('pbt_memory_probe', path)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
assert app._rate.RATE_IP_CAP == 32
tracemalloc.start()
baseline, _ = tracemalloc.get_traced_memory()
accepted = 0
for n in range(25000):
    accepted += bool(app.rate_ok(f'client-{n}', 'any'))
gc.collect()
current, peak = tracemalloc.get_traced_memory()
assert accepted == 25000, accepted
assert len(app._rate._active_ips) == 32, len(app._rate._active_ips)
assert len(app._rate._hits) == 32, len(app._rate._hits)
assert len(app._rate._overflow) == 24968, len(app._rate._overflow)
assert 'client-24999' in app._rate._active_ips and 'client-0' not in app._rate._active_ips
assert app.rate_ok('new-client-after-cap', 'any') is True
assert len(app._rate._active_ips) == 32 and len(app._rate._hits) == 32
assert peak - baseline < 8 * 1024 * 1024, peak - baseline
print(json.dumps({'attempted_distinct_identities': 25000,
                  'accepted_distinct_identities': accepted,
                  'tracked_active_ips': len(app._rate._active_ips),
                  'tracked_buckets': len(app._rate._hits),
                  'tracemalloc_peak_delta_bytes': peak - baseline,
                  'test_peak_heap_budget_bytes': 8 * 1024 * 1024,
                  'scope': 'isolated_python_heap_not_rss_or_http_soak'}))
'''
    env = {**os.environ, 'LEAD_DB': str(tmp_path / 'rate.db'),
           'IP_HASH_SALT': 'isolated-test', 'RATE_IP_CAP': '32',
           'RATE_ANY_10MIN': '100000', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=25, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads(done.stdout)
    assert result['accepted_distinct_identities'] == 25000
    assert result['tracked_buckets'] == 32
    assert result['tracemalloc_peak_delta_bytes'] < result['test_peak_heap_budget_bytes']


def test_bounded_overflow_recovers_only_after_the_whole_quota_window(tmp_path):
    """No lost history at saturation; a new identity folds into its network quota; capacity recovers after expiry."""
    script = r'''
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('pbt_rate_expiry_probe', Path('server/app.py'))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
clock = [100000.0]
app.time.monotonic = lambda: clock[0]
assert app.rate_ok('a', 'any')
assert app.rate_ok('a', 'lead_day')
assert app.rate_ok('b', 'any')
assert app.rate_ok('c', 'any')
assert app.rate_ok('d', 'any')  # 1 hot + 2 overflow are full: d folds into its network quota, not a refusal (audit 10.12 H2)
assert 'agg:d' in app._rate._agg and len(app._rate._active_ips) == 1 and len(app._rate._overflow) == 2
assert not app.rate_ok('a', 'lead_day')
clock[0] += 601
assert app.rate_ok('e', 'any') and 'e' in app._rate._active_ips  # b/c expired: a new client gets its own identity again
assert 'agg:d' not in app._rate._agg  # the aggregate expired with its window
assert not app.rate_ok('a', 'lead_day')  # but a's daily limit did not
clock[0] += 86400
assert app.rate_ok('a', 'lead_day')
assert len(app._rate._active_ips) <= app._rate.RATE_IP_CAP
assert len(app._rate._overflow) <= app._rate.RATE_OVERFLOW_CAP
'''
    env = {**os.environ, 'LEAD_DB': str(tmp_path / 'expiry.db'),
           'IP_HASH_SALT': 'isolated-test', 'RATE_IP_CAP': '1', 'RATE_OVERFLOW_CAP': '2',
           'RATE_LEAD_DAY': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=10, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_wall_clock_steps_do_not_expire_or_reset_quota(tmp_path):
    script = r'''
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('pbt_rate_clock_probe', Path('server/app.py'))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
wall, elapsed = [100000.0], [10000.0]
app.time.time = lambda: wall[0]
app.time.monotonic = lambda: elapsed[0]
assert app.rate_ok('a', 'any')
assert app.rate_ok('a', 'lead_day')
assert app.rate_ok('b', 'any')
wall[0] += 86401
assert app.rate_ok('c', 'any') and 'agg:c' in app._rate._agg and 'c' not in app._rate._active_ips, \
    'forward wall-clock step prematurely freed capacity'   # повні яруси: c — у мережевій квоті, не власна ідентичність
assert not app.rate_ok('a', 'lead_day'), 'forward wall-clock step reset quota'
wall[0] -= 86401
assert not app.rate_ok('a', 'lead_day'), 'backward wall-clock step reset quota'
elapsed[0] += 86400
assert app.rate_ok('c', 'any') and 'c' in app._rate._active_ips, 'elapsed quota window did not expire'
assert app.rate_ok('a', 'lead_day'), 'elapsed daily quota did not expire'
'''
    env = {**os.environ, 'LEAD_DB': str(tmp_path / 'wall-clock.db'),
           'IP_HASH_SALT': 'isolated-test', 'RATE_IP_CAP': '1', 'RATE_OVERFLOW_CAP': '1',
           'RATE_LEAD_DAY': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=10, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_quota_clock_is_read_after_acquiring_the_state_lock(tmp_path):
    """A waiting writer must not append an old timestamp behind a newer one."""
    script = r'''
import importlib.util
import threading
from pathlib import Path

spec = importlib.util.spec_from_file_location('pbt_rate_lock_clock_probe', Path('server/app.py'))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
clock, read = [1000.0], threading.Event()
def monotonic():
    read.set()
    return clock[0]
app.time.monotonic = monotonic

for commit in (False, True):
    read.clear()
    started = threading.Event()
    errors = []
    def writer():
        started.set()
        try:
            if commit:
                app.rate_commit('a', 'lead')
            else:
                assert app.rate_ok('a', 'any')
        except BaseException as error:
            errors.append(error)

    with app._hits_lock:
        thread = threading.Thread(target=writer)
        thread.start()
        assert started.wait(3)
        assert not read.wait(0.3), 'clock read occurred before acquiring the quota lock'
        clock[0] += 601
    thread.join(timeout=3)
    assert not thread.is_alive() and not errors, errors
    assert read.is_set()
    bucket = 'lead' if commit else 'any'
    assert app._rate._hits[('a', bucket)][-1] == clock[0]
'''
    env = {**os.environ, 'LEAD_DB': str(tmp_path / 'lock-clock.db'),
           'IP_HASH_SALT': 'isolated-test', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=10, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_health_flood_probes_storage_once_per_ttl_not_per_request(tmp_path):
    """Аудит 2 (D2): 64 паралельні GET /api/health — одна перевірка SQLite під _db_lock, а не 64 (інакше флуд health
    ставить у чергу прийом заявок). Після TTL перевірка знову справжня."""
    script = r"""
import importlib.util, threading
from pathlib import Path
spec = importlib.util.spec_from_file_location('pbt_health_probe', Path('server/app.py'))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
opened, real_db = [0], app.db
def counting_db(*a, **k):
    opened[0] += 1
    return real_db(*a, **k)
app.db = counting_db
app._schema_ok.set()
now = [1000.0]
app.time.monotonic = lambda: now[0]
answers = []
class Fake:
    def send_json(self, code, body): answers.append((code, body['ok']))
probe = Fake(); probe._probe_health = lambda: app.Handler._probe_health(probe)
barrier = threading.Barrier(64)
def hit():
    barrier.wait(); app.Handler.health(probe)
threads = [threading.Thread(target=hit) for _ in range(64)]
[t.start() for t in threads]; [t.join() for t in threads]
assert len(answers) == 64 and len(set(answers)) == 1, set(answers)
assert opened[0] == 1, opened[0]
now[0] += app.HEALTH_TTL_S + 0.01
app.Handler.health(probe)
assert opened[0] == 2, opened[0]
"""
    env = {**os.environ, 'LEAD_DB': str(tmp_path / 'health.db'), 'PBT_DATA_DIR': str(tmp_path),
           'IP_HASH_SALT': 'isolated-test', 'HEALTH_MIN_FREE_MB': '0', 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=20, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
