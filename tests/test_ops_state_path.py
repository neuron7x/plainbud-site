"""Де лежить база заявок — одне правило (ops/statepath.py) для сервера й усіх інструментів експлуатації.

До 12.12 правило було переписане в шести місцях, і три інструменти (restore, outbox_health, readiness) не знали про
PBT_DATA_DIR. Жива копія задає лише PBT_DATA_DIR (ops/systemd/pbt-site.service), тож без --db вони дивились у
<сайт>/data/leads.db: стан черги читався не з живої бази, а restore відновлював би не туди, звідки читає сервер."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

from test_leads import LEAD, srv  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
READS = re.compile(r"""(?:environ\.get\(|environ\[|getenv\()\s*['"](PBT_DATA_DIR|LEAD_DB)['"]""")


def statepath():
    path = ROOT / 'ops' / 'statepath.py'
    assert path.is_file(), 'ops/statepath.py відсутній'
    spec = importlib.util.spec_from_file_location('statepath_probe', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_rule_state_directory_then_database_holds_for_every_combination():
    sp = statepath()
    assert sp.state_dir({}) == ROOT / 'data' and sp.lead_db({}) == ROOT / 'data' / 'leads.db'
    assert sp.state_dir({'PBT_DATA_DIR': ''}) == ROOT / 'data' and sp.lead_db({'LEAD_DB': ''}) == ROOT / 'data' / 'leads.db'   # порожнє = не задано
    live = {'PBT_DATA_DIR': '/var/lib/site'}                                                    # жива копія: задано лише каталог стану
    assert sp.state_dir(live) == Path('/var/lib/site') and sp.lead_db(live) == Path('/var/lib/site/leads.db')
    assert sp.lead_db({'LEAD_DB': '/srv/x.db'}) == Path('/srv/x.db') and sp.state_dir({'LEAD_DB': '/srv/x.db'}) == ROOT / 'data'
    both = {'PBT_DATA_DIR': '/var/lib/site', 'LEAD_DB': '/srv/x.db'}
    assert (sp.state_dir(both), sp.lead_db(both)) == (Path('/var/lib/site'), Path('/srv/x.db'))


def test_no_ops_tool_reads_the_two_variables_on_its_own():
    assert (ROOT / 'ops' / 'statepath.py').is_file(), 'ops/statepath.py відсутній'
    own = {p.relative_to(ROOT).as_posix(): sorted(set(READS.findall(p.read_text(encoding='utf-8'))))
           for p in sorted((ROOT / 'ops').rglob('*.py'))}
    assert {name: found for name, found in own.items() if found} == {'ops/statepath.py': ['LEAD_DB', 'PBT_DATA_DIR']}
    for tool in ('backup', 'retention', 'restore', 'outbox_health', 'readiness'):              # і кожен справді бере правило звідти
        assert re.search(r'\b(?:lead_db|state_dir)\(\)', (ROOT / 'ops' / f'{tool}.py').read_text(encoding='utf-8')), tool


def test_the_server_resolves_its_state_by_the_same_rule(tmp_path):
    sp = statepath()
    code = (f"import importlib.util as u; s=u.spec_from_file_location('app',{str(ROOT / 'server/app.py')!r}); "
            "a=u.module_from_spec(s); s.loader.exec_module(a); print(a.DATA); print(a.DB)")
    state, other = tmp_path / 'state', tmp_path / 'elsewhere' / 'x.db'
    other.parent.mkdir()
    for extra in ({}, {'LEAD_DB': str(other)}):
        env = {'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(state), 'DELIVERY_WORKER': '0', 'PBT_ENV_FILE': '/dev/null', **extra}
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60)
        assert out.returncode == 0, out.stderr[-600:]
        data, db = (Path(line) for line in out.stdout.strip().splitlines()[-2:])
        assert (data, db) == (sp.state_dir(env).resolve(), sp.lead_db(env).resolve()), (extra, data, db)


def test_ops_tools_find_the_live_database_from_the_state_directory_alone(srv, tmp_path):  # noqa: F811
    """Розкладка живої копії: leads.db лежить у каталозі стану, в оточенні — лише PBT_DATA_DIR, параметра --db немає."""
    server = srv(PBT_DATA_DIR=tmp_path, DELIVERY_WORKER='0', LEAD_WEBHOOK_URL='http://127.0.0.1:9/hook', LEAD_WEBHOOK_SECRET='sec')
    assert server.db == tmp_path / 'leads.db' and server.post(LEAD, 'k-state-path-0001')[0] == 201
    env = {'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(tmp_path)}

    def tool(name, *args):
        p = subprocess.run([sys.executable, str(ROOT / 'ops' / name), *args], env=env, cwd=tmp_path, text=True, capture_output=True, timeout=30)
        assert not p.stderr, p.stderr
        return p.returncode, json.loads(p.stdout)
    code, report = tool('outbox_health.py', '--max-pending-age-s', '600')
    assert (code, report.get('pending'), report.get('failed')) == (0, 1, 0), report            # бачить заявку, яку щойно прийняв сервер
    _, ready = tool('readiness.py', '--max-pending-age-s', '600', '--max-worker-idle-s', '600')
    assert ready['signals']['storage_snapshot'] == 'PASS' and ready['signals']['delivery_backlog'] == 'PASS', ready
