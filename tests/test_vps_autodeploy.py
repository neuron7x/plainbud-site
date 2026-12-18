"""deploy.py follow — автодеплой на VPS: «злиття в main — це розгортання» і на сервері, лише з зеленим CI.

Ворота — ті самі, що ops/local_autodeploy.py (gate + REQUIRED); без згоди власника (PBT_AUTODEPLOY=green-main) — нуль дій;
SHA, що вже падав на хості, вдруге не пробуємо (щоб не крутити відкат щоп'ять хвилин)."""
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / 'ops/deploy/deploy.py'
GREEN, OLD = 'a' * 40, 'b' * 40


def _deploy():
    src = DEPLOY.read_text(encoding='utf-8')
    assert 'def cmd_follow(' in src, 'deploy.py follow відсутній'
    spec = importlib.util.spec_from_file_location('deploy_follow', DEPLOY)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _required():
    sys.path.insert(0, str(ROOT / 'ops'))
    from local_autodeploy import REQUIRED
    return sorted(REQUIRED)


class Host:
    def __init__(self, active=OLD, entries=()):
        self.active, self._entries = active, list(entries)

    def active_sha(self):
        return self.active

    def entries(self):
        return self._entries


def _runs(conclusion='success', status='completed', drop=0):
    names = _required()[drop:]
    return [{'name': n, 'status': status, 'conclusion': conclusion, 'app': 'github-actions'} for n in names]


def _follow(mod, monkeypatch, host, facts, runs):
    calls = []
    monkeypatch.setattr(mod, 'cmd_install', lambda h, f, sha: calls.append((f.get('PBT_AUTHORIZED_SHA'), sha)) or 0)
    rc = mod.cmd_follow(host, facts, resolve=lambda f: GREEN, runs_of=lambda sha: runs)
    return rc, calls


def test_green_main_is_installed_with_a_standing_authorization(monkeypatch):
    mod = _deploy()
    rc, calls = _follow(mod, monkeypatch, Host(), {'PBT_AUTODEPLOY': 'green-main'}, _runs())
    assert rc == 0 and calls == [(GREEN, GREEN)]


def test_nothing_happens_without_owner_opt_in_pending_red_or_missing_required(monkeypatch):
    mod = _deploy()
    for facts, runs in (({}, _runs()), ({'PBT_AUTODEPLOY': 'yes'}, _runs()),
                        ({'PBT_AUTODEPLOY': 'green-main'}, _runs(status='in_progress')),
                        ({'PBT_AUTODEPLOY': 'green-main'}, _runs(conclusion='failure')),
                        ({'PBT_AUTODEPLOY': 'green-main'}, _runs(drop=1))):
        rc, calls = _follow(mod, monkeypatch, Host(), facts, runs)
        assert rc == 0 and calls == [], (facts, runs[:1])


def test_active_or_previously_failed_sha_is_not_retried(monkeypatch):
    mod = _deploy()
    for host in (Host(active=GREEN), Host(entries=[{'sha': GREEN, 'result': 'fail'}])):
        rc, calls = _follow(mod, monkeypatch, host, {'PBT_AUTODEPLOY': 'green-main'}, _runs())
        assert rc == 0 and calls == []


def test_autodeploy_unit_is_installed_confined_and_on_a_timer():
    mod = _deploy()
    assert 'pbt-site-autodeploy.timer' in mod.TIMERS and 'pbt-site-autodeploy.service' in mod.UNITS
    unit = (ROOT / 'ops/systemd/system/pbt-site-autodeploy.service').read_text(encoding='utf-8')
    assert 'deploy.py follow' in unit and 'CapabilityBoundingSet=\n' in unit and 'ProtectSystem=strict' in unit
    assert 'UMask=0077' not in unit                 # реліз мусить лишатися читабельним для DynamicUser-сервісу


def test_the_vps_check_runs_keep_the_app_so_the_shared_gate_can_go_green(monkeypatch):
    """Gate PR 295: ворота зараховують зелене лише від github-actions, а github_check_runs відкидав поле app — VPS-деплой
    ніколи б не побачив green (вічне «CI pending»)."""
    mod = _deploy()
    body = json.dumps({'check_runs': [{'name': n, 'status': 'completed', 'conclusion': 'success',
                                        'app': {'slug': 'github-actions'}} for n in _required()]}).encode()

    class Resp:
        status = 200

        def read(self, *a):
            return body

    class Conn:
        def __init__(self, *a, **k):
            pass

        def request(self, *a, **k):
            pass

        def getresponse(self):
            return Resp()

        def close(self):
            pass
    monkeypatch.setattr(mod.http.client, 'HTTPSConnection', Conn)
    sys.path.insert(0, str(ROOT / 'ops'))
    from local_autodeploy import gate
    runs = mod.github_check_runs(GREEN)
    assert {r.get('app') for r in runs} == {'github-actions'} and gate(runs) == 'green'
