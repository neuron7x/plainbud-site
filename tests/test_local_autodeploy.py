"""Автодеплой живої копії: викочується лише SHA з повністю зеленим CI main; збій health/smoke → відкат; повтор над
тим самим станом нічого не пише (власник 11.12: «детермінована надійність… автоматизація»)."""
import subprocess

import pytest

import ops.local_autodeploy as D

GREEN = [{'status': 'completed', 'conclusion': 'success', 'name': f'c{i}'} for i in range(D.MIN_RUNS)]


def git(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=t', '-c', 'user.email=t@t.invalid',
                           '-c', 'commit.gpgsign=false', *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(D, 'GUARD', tmp_path / 'no-guard')
    origin = tmp_path / 'origin'; origin.mkdir(); git(origin, 'init', '-q', '-b', 'main')
    (origin / 'f').write_text('1'); git(origin, 'add', 'f'); git(origin, 'commit', '-qm', '1')
    checkout = tmp_path / 'live'
    subprocess.run(['git', 'clone', '-q', str(origin), str(checkout)], check=True)
    (origin / 'f').write_text('2'); git(origin, 'commit', '-qam', '2')
    state = tmp_path / 'state'; state.mkdir()
    return origin, checkout, state


def test_gate_requires_every_run_completed_and_green():
    assert D.gate(GREEN) == 'green'
    assert D.gate(GREEN[:-1]) == 'pending'                                   # CI ще не стартував повністю
    assert D.gate(GREEN[:-1] + [{'status': 'in_progress', 'conclusion': None}]) == 'pending'
    assert D.gate(GREEN[:-1] + [{'status': 'completed', 'conclusion': 'failure'}]) == 'red'
    assert D.gate(GREEN[:-1] + [{'status': 'completed', 'conclusion': 'cancelled'}]) == 'red'


def test_green_target_is_deployed_once_then_idempotent(live):
    origin, checkout, state = live
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha); return True, 'smoke PASS'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    target = git(origin, 'rev-parse', 'HEAD')
    assert code == 0 and rec['event'] == 'deployed' and rec['to'] == target and calls == [target]
    assert (state / 'current').read_text().strip() == target
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act) == (0, None) and calls == [target]


def test_red_or_pending_main_is_never_deployed(live):
    _, checkout, state = live
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    assert D.step(checkout, state, runs_of=lambda sha: GREEN[:2], activate_fn=never) == (0, None)
    red = GREEN[:-1] + [{'status': 'completed', 'conclusion': 'failure'}]
    code, rec = D.step(checkout, state, runs_of=lambda sha: red, activate_fn=never)
    assert code == 0 and rec['event'] == 'blocked_red_ci'
    assert D.step(checkout, state, runs_of=lambda sha: red, activate_fn=never) == (0, None)   # один запис, не щотакту


def test_failed_smoke_rolls_back_to_previous_sha_and_blocks_target(live):
    origin, checkout, state = live
    head, target, seen = git(checkout, 'rev-parse', 'HEAD'), git(origin, 'rev-parse', 'HEAD'), []

    def act(c, sha):
        seen.append(sha); git(c, 'checkout', '-q', '--detach', sha); return sha == head, f'smoke {sha[:7]}'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert code == 1 and rec['event'] == 'rolled_back' and seen == [target, head]
    assert git(checkout, 'rev-parse', 'HEAD') == head and not (state / 'current').exists()
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act) == (0, None) and seen == [target, head]


def test_power_guard_stop_means_no_action(live, monkeypatch, tmp_path):
    _, checkout, state = live
    guard = tmp_path / 'stopped.json'; guard.write_text('{}'); monkeypatch.setattr(D, 'GUARD', guard)
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=lambda c, s: pytest.fail('x')) == (0, None)


def test_units_run_the_tool_from_the_live_checkout_under_the_power_guard():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / 'ops/systemd'
    assert (root / 'plainbud-site-autodeploy.service').is_file() and (root / 'plainbud-geo.service').is_file()
    svc = (root / 'plainbud-site-autodeploy.service').read_text(encoding='utf-8')
    assert 'ExecStart=/usr/bin/python3 ops/local_autodeploy.py' in svc and 'stopped.json' in svc
    assert 'OnUnitActiveSec=5min' in (root / 'plainbud-site-autodeploy.timer').read_text(encoding='utf-8')
    # нові юніти сайту — лише з префіксом plainbud-: префікс pbt-* належить еталону живої CRM (її local_check червоніє на чужий)
    legacy = {'pbt-site.service', 'pbt-site.service.d', 'pbt-site-health.service', 'pbt-site-health.timer', 'pbt-site-restart.service'}
    assert not [p.name for p in root.iterdir() if p.name.startswith('pbt-') and p.name not in legacy], 'новий юніт з префіксом pbt-'


def test_a_change_of_the_map_engine_code_restarts_the_engine_too(live, monkeypatch):
    """13.12 на живому: автодеплой перезапускав лише сайт, рушій карти лишався на коді з 11.12 — лист маршруту не
    будувався. Тепер зміна ops/geo/engine.py між ревізіями → try-restart plainbud-geo.service; інша зміна — ні."""
    origin, checkout, state = live
    real = D.run
    calls = []

    def fake(cmd, cwd=None, timeout=120):
        if cmd[0] == 'systemctl':
            calls.append(cmd[1:])
            return subprocess.CompletedProcess(cmd, 0, '', '')
        return real(cmd, cwd, timeout)
    monkeypatch.setattr(D, 'run', fake)
    monkeypatch.setattr(D, 'verify', lambda checkout: (True, 'smoke PASS'))
    git(checkout, 'fetch', '-q', 'origin')
    assert D.activate(checkout, git(checkout, 'rev-parse', 'origin/main')) == (True, 'smoke PASS')
    assert calls == [['--user', 'restart', D.UNIT]]                          # змінився лише f — рушій не чіпаємо
    (origin / 'ops' / 'geo').mkdir(parents=True)
    (origin / 'ops' / 'geo' / 'engine.py').write_text('ACTIONS = ()\n')
    git(origin, 'add', '-A'); git(origin, 'commit', '-qm', 'engine')
    git(checkout, 'fetch', '-q', 'origin'); calls.clear()
    assert D.activate(checkout, git(checkout, 'rev-parse', 'origin/main'))[0] is True
    assert calls == [['--user', 'restart', D.UNIT], ['--user', 'try-restart', 'plainbud-geo.service']]
    assert D.engine_changed(checkout, '', 'HEAD') is True                    # стара ревізія невідома — перезапуск


def test_a_failed_map_engine_restart_fails_the_activation_so_the_step_rolls_back(live, monkeypatch):
    """Рецензія PR 170: try-restart рушія з ненульовим кодом ігнорувався — викатку записувало успішною, таймер не повторював,
    а рушій лишався старим чи зупиненим. Тепер це збій активації: step() відкочує на попередній SHA."""
    origin, checkout, state = live
    real = D.run

    def fake(cmd, cwd=None, timeout=120):
        if cmd[0] == 'systemctl':
            return subprocess.CompletedProcess(cmd, 1 if 'try-restart' in cmd else 0, '', 'engine failed')
        return real(cmd, cwd, timeout)
    monkeypatch.setattr(D, 'run', fake)
    monkeypatch.setattr(D, 'verify', lambda checkout: (True, 'smoke PASS'))
    (origin / 'ops' / 'geo').mkdir(parents=True)
    (origin / 'ops' / 'geo' / 'engine.py').write_text('ACTIONS = ()\n')
    git(origin, 'add', '-A'); git(origin, 'commit', '-qm', 'engine')
    git(checkout, 'fetch', '-q', 'origin')
    ok, detail = D.activate(checkout, git(checkout, 'rev-parse', 'origin/main'))
    assert ok is False and 'plainbud-geo.service' in detail and 'engine failed' in detail
