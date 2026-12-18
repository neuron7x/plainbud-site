"""Автодеплой живої копії: викочується лише SHA з повністю зеленим CI main; збій health/smoke → відкат; повтор над
тим самим станом нічого не пише (власник 11.12: «детермінована надійність… автоматизація»)."""
import json
import subprocess

import pytest

import ops.local_autodeploy as D

GREEN = [{'status': 'completed', 'conclusion': 'success', 'name': n, 'app': 'github-actions'}
         for n in sorted(getattr(D, 'REQUIRED', ()))]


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


def test_the_gate_waits_for_every_required_check_by_name_not_for_a_count():
    """Аудит 13.12 (О6): ворота рахували ≥ 6 зелених із 12 — шість швидких зелених при ще не зареєстрованому повному гейті
    давали викатку. Тепер кожна обов'язкова — за іменем; зайві зелені її не замінюють."""
    assert hasattr(D, 'REQUIRED'), 'ворота без списку обов\'язкових перевірок'
    early = [r for r in GREEN if not r['name'].startswith('Native contracts')] + [
        {'status': 'completed', 'conclusion': 'success', 'name': f'extra {i}'} for i in range(5)]
    assert len(early) > len(GREEN) and D.gate(early) == 'pending'
    assert D.gate(GREEN + [{'status': 'completed', 'conclusion': 'success', 'name': 'Provider ZIP → exact SHA'}]) == 'green'


def test_every_required_name_is_a_real_job_that_runs_on_push_to_main():
    assert hasattr(D, 'REQUIRED'), 'ворота без списку обов\'язкових перевірок'
    import re
    from pathlib import Path
    jobs = {}
    for wf in (Path(__file__).resolve().parents[1] / '.github' / 'workflows').glob('*.yml'):
        text = wf.read_text(encoding='utf-8')
        on_push = re.search(r'(?m)^  push:', text) is not None
        for m in re.finditer(r"(?ms)^  [a-z][a-z0-9_-]*:\n    name: (.+?)\n(.*?)(?=^  [a-z][a-z0-9_-]*:\n|\Z)", text):
            pr_only = re.search(r"(?m)^    if: github\.event_name == 'pull_request'", m.group(2)) is not None
            jobs[m.group(1).strip()] = on_push and not pr_only
    missing = sorted(n for n in D.REQUIRED if n not in jobs)
    not_on_push = sorted(n for n in D.REQUIRED if n in jobs and not jobs[n])
    assert not missing and not not_on_push, {'немає такого job': missing, 'не біжить на push': not_on_push}


def test_installed_units_that_drift_from_the_repo_are_reported_once_per_change(tmp_path):
    """Аудит 13.12 (О1): юніти на хості розійшлися з репо — сторож рушія без WatchdogSec, сторож здоров'я без нового
    кроку — і ніхто не знав. Тепер автодеплой щотакту звіряє й пише units_drift лише коли набір розбіжностей змінився."""
    assert hasattr(D, 'drift_record'), 'автодеплой не звіряє юніти'
    repo, live, state = tmp_path / 'repo', tmp_path / 'live', tmp_path / 'state'
    (repo / 'ops' / 'systemd' / 'x.service.d').mkdir(parents=True); live.mkdir(); state.mkdir()
    for name, body in (('a.service', b'A'), ('a.timer', b'T'), ('b.service', b'B'), ('notes.md', b'-')):
        (repo / 'ops' / 'systemd' / name).write_bytes(body)
    (live / 'a.service').write_bytes(b'A'); (live / 'a.timer').write_bytes(b'OLD')
    assert D.drift_record(repo, state, live) == {'event': 'units_drift', 'units': ['a.timer', 'b.service (немає)']}
    assert D.drift_record(repo, state, live) is None                       # той самий стан — нуль записів
    (live / 'a.timer').write_bytes(b'T'); (live / 'b.service').write_bytes(b'B')
    assert D.drift_record(repo, state, live) == {'event': 'units_in_sync'}
    assert D.drift_record(repo, state, live) is None


def _mark_interrupted(origin, checkout, state):
    """Такт убито після checkout, до вердикту (TimeoutStartSec / живлення / OOM): HEAD на цілі, current не записано."""
    head = git(checkout, 'rev-parse', 'HEAD')
    git(checkout, 'fetch', '-q', 'origin', 'main')
    target = git(origin, 'rev-parse', 'HEAD')
    (state / 'activating').write_text(json.dumps({'to': target, 'from': head, 'phase': 'activate'}))
    git(checkout, 'checkout', '-q', '--detach', target)
    return head, target


def test_interrupted_activation_is_re_verified_not_taken_as_deployed(live):
    origin, checkout, state = live
    head, target = _mark_interrupted(origin, checkout, state)
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha); return True, 'smoke PASS'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert (code, rec and rec['event'], calls) == (0, 'deployed_after_interrupt', [target])
    assert (state / 'current').read_text().strip() == target and not (state / 'activating').exists()


def test_interrupted_activation_that_fails_verification_rolls_back(live):
    origin, checkout, state = live
    head, target = _mark_interrupted(origin, checkout, state)

    def act(c, sha):
        git(c, 'checkout', '-q', '--detach', sha); return (sha == head), 'smoke FAIL' if sha != head else 'ok'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert (code, rec and rec['event']) == (1, 'rolled_back_after_interrupt')
    assert git(checkout, 'rev-parse', 'HEAD') == head and (state / 'failed').read_text().strip() == target
    assert not (state / 'activating').exists()
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act) == (0, None)   # відкочений не повторює


def test_exception_during_activation_rolls_back_instead_of_leaving_head_unverified(live):
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD')

    def act(c, sha):
        git(c, 'checkout', '-q', '--detach', sha)
        if sha != head:
            raise subprocess.TimeoutExpired(['smoke.py'], 60)
        return True, 'ok'
    try:
        code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    except subprocess.TimeoutExpired:
        raise AssertionError('виняток активації вийшов із такту без відкату') from None
    assert (code, rec['event']) == (1, 'rolled_back') and 'TimeoutExpired' in rec['detail']
    assert git(checkout, 'rev-parse', 'HEAD') == head


def test_gate_pending_for_hours_on_the_same_sha_alerts_once(live, monkeypatch):
    _, checkout, state = live
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    pend = lambda sha: GREEN[:-1]                                           # noqa: E731 — обов'язкової немає ніколи
    limit = getattr(D, 'PENDING_ALERT_S', 6 * 3600)
    clock = [1000.0]
    monkeypatch.setattr(D.time, 'time', lambda: clock[0])

    def tick(t):
        clock[0] = t
        return D.step(checkout, state, runs_of=pend, activate_fn=never)
    assert tick(1000.0) == (0, None)
    assert tick(1000.0 + limit) == (0, None)
    code, rec = tick(1001.0 + limit)
    assert (code, rec and rec['event']) == (1, 'gate_stuck_pending')
    assert tick(2000.0 + limit) == (1, None)


def test_persistent_errors_alert_but_a_blip_does_not(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('gh api: HTTP 401')
    monkeypatch.setattr(D, 'step', boom)
    args = ['--checkout', str(tmp_path / 'none'), '--state', str(tmp_path / 's')]
    n = getattr(D, 'ERRORS_TO_ALERT', 6)
    codes = [D.main(args) for _ in range(n)]
    assert codes == [0] * (n - 1) + [1]


def test_a_clean_tick_resets_the_error_count_but_a_fetch_failure_does_not(tmp_path, monkeypatch):
    args = ['--checkout', str(tmp_path / 'none'), '--state', str(tmp_path / 's')]
    (tmp_path / 's').mkdir(); (tmp_path / 's' / 'errors').write_text('5\n')
    monkeypatch.setattr(D, 'step', lambda *a, **k: (0, {'event': 'fetch_failed', 'consecutive': 5}))
    D.main(args)
    assert (tmp_path / 's' / 'errors').exists()
    monkeypatch.setattr(D, 'step', lambda *a, **k: (0, None))
    D.main(args)
    assert not (tmp_path / 's' / 'errors').exists()


def test_expired_gh_token_alerts_even_though_fetch_succeeds(live, monkeypatch):
    """Н1: успішний git fetch скидав лічильник, а check_runs кидав щотакту — до 6 не доходило ніколи."""
    _, checkout, state = live
    real_step = D.step

    def gh_401(sha):
        raise RuntimeError('gh api: HTTP 401: Bad credentials')
    monkeypatch.setattr(D, 'step', lambda c, s, dry=False: real_step(c, s, dry, runs_of=gh_401))
    n = getattr(D, 'ERRORS_TO_ALERT', 6)
    codes = [D.main(['--checkout', str(checkout), '--state', str(state)]) for _ in range(n)]
    assert codes == [0] * (n - 1) + [1], codes


# --- рецензія PR 288 (ВІДХИЛЕНО, Д1–Д9): кожен сценарій атаки — тест ---

def _act_log(head, good=None):
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha)
        return (sha == head if good is None else sha in good), 'smoke'
    return act, calls


def test_marker_is_written_before_checkout_on_the_normal_path(live):
    """Д9: без цього обидва тести перерваного такту проходять, навіть якщо звичайний шлях маркер не пише."""
    origin, checkout, state = live
    seen = []

    def act(c, sha):
        seen.append((state / 'activating').is_file()); git(c, 'checkout', '-q', '--detach', sha); return True, 'ok'
    D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert seen == [True] and not (state / 'activating').exists()


def test_kill_during_rollback_never_redeploys_the_bad_sha(live):
    """Д1: smoke цілі X упав, такт убито посеред відкату → наступний такт лише відкочує, X не викочує знову."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')

    class Killed(BaseException):
        pass
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha)
        if sha == head:
            raise Killed                                     # SIGKILL посеред відкату
        return False, 'smoke FAIL'
    with pytest.raises(Killed):
        D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    act2, calls2 = _act_log(head)
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act2)
    assert calls2 == [head], calls2                           # жодної активації X
    assert (code, rec and rec['event']) == (1, 'rolled_back_after_interrupt')
    assert git(checkout, 'rev-parse', 'HEAD') == head and not (state / 'activating').exists()


def test_failed_rollback_keeps_retrying_only_the_rollback_and_stays_loud(live):
    """Д2: rollback_failed → HEAD на поганому X; далі кожен такт — код 1 і лише спроба відкату, доки не вдасться."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')

    def act_fail_all(c, sha):
        if sha == target:
            git(c, 'checkout', '-q', '--detach', sha)
        return False, 'fail'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act_fail_all)
    assert (code, rec and rec['event']) == (1, 'rollback_failed')
    calls = []

    def act_fail(c, sha):
        calls.append(sha); return False, 'still failing'
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act_fail)[0] == 1
    act_ok, calls_ok = _act_log(head)
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act_ok)
    assert calls == [head] and calls_ok == [head]
    assert (code, rec and rec['event']) == (1, 'rolled_back_after_interrupt')
    assert D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act_ok) == (0, None)   # X — у failed


def test_head_that_is_not_the_verified_sha_is_loud_and_untouched(live):
    """Інваріант: без маркера HEAD = current. HEAD з червоним CI — код 1 (раз запис), і жодної викатки поверх."""
    origin, checkout, state = live
    (state / 'current').write_text('0' * 40 + '\n')
    head = git(checkout, 'rev-parse', 'HEAD')
    red = GREEN[:-1] + [{'status': 'completed', 'conclusion': 'failure', 'name': 'x'}]
    runs = lambda sha: red if sha == head else GREEN                         # noqa: E731
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    code, rec = D.step(checkout, state, runs_of=runs, activate_fn=never)
    assert (code, rec and rec['event']) == (1, 'head_not_verified')
    assert D.step(checkout, state, runs_of=runs, activate_fn=never) == (1, None)


def test_documented_manual_switch_to_green_main_is_adopted_after_smoke(live):
    """Н2: AGENTS.md велить у живій теці `git switch --detach origin/main` — HEAD ≠ current. Зелений HEAD
    перевіряється (smoke) і стає current, а не заморожує автодеплой назавжди."""
    origin, checkout, state = live
    old = git(checkout, 'rev-parse', 'HEAD'); (state / 'current').write_text(old + '\n')
    git(checkout, 'fetch', '-q', 'origin', 'main'); git(checkout, 'switch', '-q', '--detach', 'origin/main')
    new = git(checkout, 'rev-parse', 'HEAD')
    act, calls = _act_log(old, good={new})
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert (code, rec and rec['event'], calls) == (0, 'deployed_adopted_head', [new])
    assert (state / 'current').read_text().strip() == new


def test_manual_switch_that_fails_smoke_rolls_back_to_the_verified_sha(live):
    origin, checkout, state = live
    old = git(checkout, 'rev-parse', 'HEAD'); (state / 'current').write_text(old + '\n')
    git(checkout, 'fetch', '-q', 'origin', 'main'); git(checkout, 'switch', '-q', '--detach', 'origin/main')
    act, calls = _act_log(old)
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert (code, rec and rec['event']) == (1, 'rolled_back_adopted_head') and git(checkout, 'rev-parse', 'HEAD') == old


def test_red_then_rerun_next_day_is_not_a_false_alarm(live, monkeypatch):
    """Д3: pending → red → (перезапуск CI через > 6 год) → pending — новий відлік, не тривога."""
    _, checkout, state = live
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    limit = getattr(D, 'PENDING_ALERT_S', 6 * 3600)
    clock = [1000.0]
    monkeypatch.setattr(D.time, 'time', lambda: clock[0])
    red = GREEN[:-1] + [{'status': 'completed', 'conclusion': 'failure', 'name': 'x'}]
    assert D.step(checkout, state, runs_of=lambda sha: GREEN[:-1], activate_fn=never)[0] == 0
    clock[0] = 2000.0
    assert D.step(checkout, state, runs_of=lambda sha: red, activate_fn=never)[0] == 0
    clock[0] = 2000.0 + limit + 60
    assert D.step(checkout, state, runs_of=lambda sha: GREEN[:-1], activate_fn=never) == (0, None)


def test_long_fetch_outage_alerts(live, monkeypatch):
    """Д4: збій git fetch — не виняток, а (0, fetch_failed); тривала аварія мусить дати код 1."""
    _, checkout, state = live
    git(checkout, 'remote', 'set-url', 'origin', str(checkout.parent / 'nowhere'))
    n = getattr(D, 'ERRORS_TO_ALERT', 6)
    codes = [D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=lambda c, s: (True, ''))[0] for _ in range(n)]
    assert codes == [0] * (n - 1) + [1]


def test_state_write_failure_after_success_does_not_restart_every_tick(live, monkeypatch):
    """Д5: ENOSPC на записі current → без маркера; наступний такт не активує знову, а гучно стоїть (HEAD ≠ current)."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    act, calls = _act_log(head, good={git(origin, 'rev-parse', 'HEAD')})
    real = getattr(D, '_write_atomic', None)
    disk_full = []

    def full(path, text):                                     # диск заповнився посеред викатки: далі не пишеться ніщо
        if calls:
            disk_full.append(path.name)
            raise OSError(28, 'No space left on device')
        return real(path, text)
    monkeypatch.setattr(D, '_write_atomic', full, raising=False)
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert (code, rec and rec['event']) == (1, 'state_write_failed')
    for _ in range(2):
        try:
            D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
        except OSError:
            pass                                              # main рахує це як збій такту → тривога після 6
    assert len(calls) == 1, calls                             # жодного повторного перезапуску


def test_dry_run_reports_an_interrupted_activation_and_writes_nothing(live):
    """Д6: dry-run не ховає незавершену активацію і не пише стан."""
    origin, checkout, state = live
    _mark_interrupted(origin, checkout, state)
    before = sorted(p.name for p in state.iterdir())
    code, rec = D.step(checkout, state, dry_run=True, runs_of=lambda sha: GREEN[:-1],
                       activate_fn=lambda c, s: pytest.fail('activated'))
    assert rec and rec['event'] == 'would_recover'
    assert sorted(p.name for p in state.iterdir()) == before


def test_corrupt_marker_rolls_back_to_the_verified_sha_never_activates_unknown(live):
    """Д7: обрізаний маркер → відкат HEAD на current, не вічний виняток і не активація невідомого."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    _mark_interrupted(origin, checkout, state)
    (state / 'activating').write_text('{"to": "ab')                            # обрізаний запис
    act, calls = _act_log(head)
    try:
        code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    except ValueError:
        raise AssertionError('пошкоджений маркер — виняток щотакту') from None
    assert calls == [head] and (code, rec and rec['event']) == (1, 'rolled_back_after_interrupt')
    assert git(checkout, 'rev-parse', 'HEAD') == head


# --- повторна рецензія PR 288 (ВІДХИЛЕНО, Н1–Н5) ---

def test_disk_full_at_rollback_still_rolls_back_and_never_loops_the_bad_sha(live, monkeypatch):
    """Н3: ENOSPC на записі failed лишав маркер у фазі activate — поганий SHA викочувався щотакту."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    real = getattr(D, '_write_atomic', None)

    def full(path, text):
        if path.name == 'failed':
            raise OSError(28, 'No space left on device')
        return real(path, text)
    monkeypatch.setattr(D, '_write_atomic', full, raising=False)
    act, calls = _act_log(head)
    try:
        D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    except OSError:
        pass
    assert calls == [target, head], calls                     # відкат відбувся попри збій запису
    assert git(checkout, 'rev-parse', 'HEAD') == head


def test_failed_rollback_stops_restarting_after_a_bounded_number_of_attempts(live):
    """Н4: rollback_failed не перезапускає живий сайт кожні 5 хв без кінця."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    calls = []

    def act(c, sha):
        calls.append(sha)
        if sha == target:
            git(c, 'checkout', '-q', '--detach', sha)
        return False, 'fail'
    codes = [D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)[0] for _ in range(8)]
    limit = getattr(D, 'ROLLBACK_ATTEMPTS', 3)
    assert calls.count(head) == limit, calls                  # рівно стільки спроб відкату
    assert set(codes) == {1}


def test_power_guard_during_activation_is_not_a_verdict_and_does_not_restart_the_site(live, monkeypatch, tmp_path):
    """Н5: сторож живлення зупинив сайт посеред smoke — SHA не в чорний список і відкат сайт не піднімає."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    guard = tmp_path / 'guard.json'
    monkeypatch.setattr(D, 'GUARD', guard)
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha)
        guard.write_text('{}')                                # сторож спрацював посеред перевірки
        return False, 'smoke FAIL: connection refused'
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
    assert calls == [target], calls                           # без відкату-перезапуску під сторожем
    assert _read_or_empty(state / 'failed') != target
    guard.unlink()
    act2, calls2 = _act_log(head, good={target})
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act2)
    assert (code, rec and rec['event'], calls2) == (0, 'deployed_after_interrupt', [target])


def _read_or_empty(path):
    return path.read_text().strip() if path.exists() else ''


# --- третій раунд рецензії PR 288 (ВІДХИЛЕНО, Т1–Т4): гілка прийняття HEAD ---

def _switch_to_main(origin, checkout, state):
    old = git(checkout, 'rev-parse', 'HEAD'); (state / 'current').write_text(old + '\n')
    git(checkout, 'fetch', '-q', 'origin', 'main'); git(checkout, 'switch', '-q', '--detach', 'origin/main')
    return old, git(checkout, 'rev-parse', 'HEAD')


def test_selective_write_failure_on_current_adopts_at_most_once(live, monkeypatch):
    """Т1: запис current падає (а решта — ні) → не перезапуск щотакту через прийняття HEAD."""
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    (state / 'current').write_text(head + '\n')
    act, calls = _act_log(head, good={target})
    real = getattr(D, '_write_atomic', None)

    def full(path, text):
        if path.name == 'current':
            raise OSError(28, 'No space left on device')
        return real(path, text)
    monkeypatch.setattr(D, '_write_atomic', full, raising=False)
    codes = [D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)[0] for _ in range(5)]
    assert len(calls) <= 2, calls
    assert codes[-1] == 1


def test_head_pending_forever_is_loud_after_the_limit(live, monkeypatch):
    """Т2: прийняття HEAD з вічним pending — не тиша з кодом 0, а код 1 після PENDING_ALERT_S."""
    origin, checkout, state = live
    _switch_to_main(origin, checkout, state)
    limit = getattr(D, 'PENDING_ALERT_S', 6 * 3600)
    clock = [1000.0]
    monkeypatch.setattr(D.time, 'time', lambda: clock[0])
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    assert D.step(checkout, state, runs_of=lambda sha: GREEN[:-1], activate_fn=never)[0] == 0
    clock[0] = 1001.0 + limit
    assert D.step(checkout, state, runs_of=lambda sha: GREEN[:-1], activate_fn=never)[0] == 1


def test_head_off_main_is_never_adopted(live):
    """Т3: гілка PR у живій теці (як 15.12) із зеленим CI не стає «перевіреною» ціллю відкату."""
    origin, checkout, state = live
    old = git(checkout, 'rev-parse', 'HEAD'); (state / 'current').write_text(old + '\n')
    git(checkout, 'switch', '-q', '-c', 'pr-branch'); (checkout / 'g').write_text('pr'); git(checkout, 'add', 'g')
    git(checkout, 'commit', '-qm', 'pr')
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=never)
    assert (code, rec and rec['event']) == (1, 'head_not_verified')
    assert (state / 'current').read_text().strip() == old


def test_head_that_was_rolled_back_is_never_adopted(live):
    """Т4: людина прибрала маркер після rollback_abandoned — відкочений SHA не викочується знову."""
    origin, checkout, state = live
    old, new = _switch_to_main(origin, checkout, state)
    (state / 'failed').write_text(new + '\n')
    never = lambda c, sha: pytest.fail('activated')                         # noqa: E731
    code, rec = D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=never)
    assert (code, rec and rec['event']) == (1, 'head_not_verified')


def test_dry_run_reports_would_adopt(live):
    origin, checkout, state = live
    _switch_to_main(origin, checkout, state)
    before = sorted(p.name for p in state.iterdir())
    code, rec = D.step(checkout, state, dry_run=True, runs_of=lambda sha: GREEN,
                       activate_fn=lambda c, s: pytest.fail('activated'))
    assert rec and rec['event'] == 'would_adopt'
    assert sorted(p.name for p in state.iterdir()) == before


def test_rollback_deferred_by_the_power_guard_does_not_use_up_an_attempt(live, monkeypatch, tmp_path):
    origin, checkout, state = live
    head = git(checkout, 'rev-parse', 'HEAD'); target = git(origin, 'rev-parse', 'HEAD')
    guard = tmp_path / 'guard.json'
    monkeypatch.setattr(D, 'GUARD', guard)
    (state / 'activating').write_text(json.dumps({'to': target, 'from': head, 'phase': 'rollback', 'attempts': 1}))
    guard.write_text('{}')                                    # сторож з'явився між вердиктом і відкатом (гонка)
    rollback = getattr(D, '_rollback', None)
    assert rollback is not None, 'немає окремого кроку відкату з фазою в маркері'
    for _ in range(5):
        rollback(checkout, state, target, head, lambda c, s: pytest.fail('restart under guard'), 'x', '', 1)
    assert json.loads((state / 'activating').read_text())['attempts'] == 1


def test_activation_interrupted_twice_rolls_back_instead_of_restarting_forever(live):
    """Рецензія PR 288, раунд 4: кожна активація довша за TimeoutStartSec → не restart неперевіреного SHA щотакту."""
    origin, checkout, state = live
    head, target = _mark_interrupted(origin, checkout, state)
    (state / 'current').write_text(head + '\n')

    class Killed(BaseException):
        pass
    calls = []

    def act(c, sha):
        calls.append(sha); git(c, 'checkout', '-q', '--detach', sha)
        if sha == target:
            raise Killed                                     # TimeoutStartSec убиває такт посеред smoke
        return True, 'ok'
    for _ in range(4):
        try:
            D.step(checkout, state, runs_of=lambda sha: GREEN, activate_fn=act)
        except Killed:
            pass
    assert calls.count(target) == 1, calls                    # одна повторна спроба, далі — відкат
    assert git(checkout, 'rev-parse', 'HEAD') == head and (state / 'failed').read_text().strip() == target


def test_a_red_probe_of_the_live_site_does_not_block_the_fix_for_it():
    """Аудит 18.12: uptime.yml за розкладом чіпляє run до HEAD main. Сайт лежить → червоний probe на SHA виправлення →
    ворота «red» → виправлення не викочується ніколи. Проба живого сайту — не перевірка коду."""
    probe = {'status': 'completed', 'conclusion': 'failure', 'name': 'Public /api/health and home page answer'}
    assert D.gate(GREEN + [probe]) == 'green'
    assert D.gate(GREEN + [{**probe, 'status': 'in_progress', 'conclusion': None}]) == 'green'
    assert D.gate(GREEN + [{**probe, 'name': 'Provider ZIP → exact SHA → independent proof → engineering gate'}]) == 'red'


def test_every_monitor_name_is_a_real_scheduled_job_that_never_runs_on_push():
    import re
    from pathlib import Path
    assert getattr(D, 'MONITORS', None), 'немає переліку проб живого сайту'
    found = {}
    for wf in (Path(__file__).resolve().parents[1] / '.github' / 'workflows').glob('*.yml'):
        text = wf.read_text(encoding='utf-8')
        for m in re.finditer(r"(?m)^    name: (.+)$", text):
            found[m.group(1).strip()] = (re.search(r'(?m)^  schedule:', text) is not None,
                                         re.search(r'(?m)^  (push|pull_request):', text) is not None)
    assert {n: found.get(n) for n in D.MONITORS} == {n: (True, False) for n in D.MONITORS}


def test_green_counts_only_from_github_actions_and_red_from_anyone():
    """Аудит 18.12: ворота рахували ім'я check-run без автора — будь-який GitHub App із checks:write міг «позеленити» SHA."""
    forged = [{**r, 'app': 'some-installed-app'} for r in GREEN]
    assert D.gate(forged) == 'pending'
    assert D.gate(GREEN[:-1] + [forged[-1]]) == 'pending'
    assert D.gate(GREEN + [{'status': 'completed', 'conclusion': 'failure', 'name': 'x', 'app': 'some-installed-app'}]) == 'red'


def _pr(sha, merged_at='2026-12-18T13:26:37Z', base='main'):
    return json.dumps({'merge_commit_sha': sha, 'merged_at': merged_at, 'base': base}) + '\n'


def _fake_gh(monkeypatch, sha, commit_tsv, merged_prs=None):
    merged_prs = _pr(sha) if merged_prs is None else merged_prs
    calls = []

    def fake(cmd, cwd=None, timeout=120):
        calls.append(cmd)
        url = next((c for c in cmd if str(c).startswith('repos/')), '')
        out = (merged_prs if url.endswith('/pulls') else commit_tsv if url.endswith(sha)
               else ''.join(json.dumps(r) + '\n' for r in GREEN))
        return subprocess.CompletedProcess(cmd, 0, out, '')
    monkeypatch.setattr(D, 'run', fake)
    return calls


def test_only_a_merge_made_and_signed_by_github_can_be_deployed(monkeypatch):
    sha, other = 'a' * 40, 'b' * 40
    cases = [(f'{sha}\tweb-flow\ttrue\tvalid\n', 'green'),              # злиття, створене GitHub
             (f'{sha}\tneuron7x\ttrue\tvalid\n', 'red'),               # прямий push власним підписаним комітом
             (f'{sha}\tweb-flow\tfalse\tunsigned\n', 'red'),
             (f'{other}\tweb-flow\ttrue\tvalid\n', 'red'),              # відповідь не про той SHA
             ('', 'red')]
    for tsv, verdict in cases:
        calls = _fake_gh(monkeypatch, sha, tsv)
        try:
            runs = D.check_runs(sha)
        except ValueError as e:                                # стара версія не розбирає рядкову відповідь gh
            pytest.fail(f'check_runs не розібрав відповідь gh: {e}')
        assert (tsv, D.gate(runs)) == (tsv, verdict)
        assert any(c[2] == f'repos/{D.REPO}/commits/{sha}' for c in calls)


def test_check_runs_reads_every_page_so_probes_cannot_push_required_checks_out(monkeypatch):
    """Рецензія PR 295: per_page=100 без пагінації — після ~86 проб живого сайту на HEAD main обов'язкові перевірки
    випадали з першої сторінки, ворота назавжди «pending»."""
    sha = 'c' * 40
    probe = {'status': 'completed', 'conclusion': 'success', 'name': 'Public /api/health and home page answer',
             'app': 'github-actions'}
    seen = []

    def fake(cmd, cwd=None, timeout=120):
        seen.append(cmd)
        if any(str(c).endswith('/check-runs?per_page=100') for c in cmd):
            out = ''.join(json.dumps(r) + '\n' for r in [probe] * 150 + GREEN)
        elif any(str(c).endswith('/pulls') for c in cmd):
            out = _pr(sha)
        else:
            out = f'{sha}\tweb-flow\ttrue\tvalid\n'
        return subprocess.CompletedProcess(cmd, 0, out, '')
    monkeypatch.setattr(D, 'run', fake)
    try:
        runs = D.check_runs(sha)
    except ValueError:                                         # кілька сторінок не розбираються як один JSON
        runs = []
    assert any('--paginate' in c for c in seen), seen
    assert len(runs) == 150 + len(GREEN) + 1 and D.gate(runs) == 'green'


def test_a_commit_not_made_by_a_github_merge_alerts_once_instead_of_a_quiet_red(live):
    """Рецензія PR 295: SHA без підпису злиття GitHub на main — інцидент безпеки; раніше — тихий blocked_red_ci з кодом 0."""
    origin, checkout, state = live
    unproven = GREEN + [{'status': 'completed', 'conclusion': 'failure', 'app': 'local',
                         'name': 'GitHub merge provenance (committer web-flow, signature valid)'}]
    never = lambda *a: pytest.fail('не злиття GitHub не викочується')
    code, rec = D.step(checkout, state, runs_of=lambda sha: unproven, activate_fn=never)
    assert (code, rec['event']) == (1, 'provenance_failed')
    assert D.step(checkout, state, runs_of=lambda sha: unproven, activate_fn=never) == (0, None)


PROVEN_FAIL = {'status': 'completed', 'conclusion': 'failure', 'app': 'local',
               'name': 'GitHub merge provenance (committer web-flow, signature valid)'}


def test_a_direct_push_under_an_honest_merge_is_not_deployed_with_it(live):
    """Рецензія PR 295 (раунд 2): походження перевірялось лише на верхівці main. Прямий push C, поверх нього чесне злиття
    M — C їхав на живий сайт разом з M. Тепер перевіряється кожен коміт першого батька, що поїде."""
    origin, checkout, state = live
    pushed = git(origin, 'rev-parse', 'HEAD')                 # «2» — коміт не від злиття GitHub
    (origin / 'f').write_text('3'); git(origin, 'commit', '-qam', '3')
    merge = git(origin, 'rev-parse', 'HEAD')
    never = lambda *a: pytest.fail('коміт не від злиття GitHub не викочується')
    runs = lambda sha: GREEN + [PROVEN_FAIL] if sha == pushed else GREEN
    code, rec = D.step(checkout, state, runs_of=runs, activate_fn=never)
    assert (code, rec['event'], rec.get('commit'), rec['to']) == (1, 'provenance_failed', pushed, merge)
    assert D.step(checkout, state, runs_of=runs, activate_fn=never) == (0, None)


def test_a_dry_run_does_not_swallow_the_alarm_of_the_real_tick(live):
    """Рецензія PR 295 (раунд 2): dry-run писав blocked — справжній такт після нього мовчав (0, None)."""
    origin, checkout, state = live
    never = lambda *a: pytest.fail('не викочується')
    unproven = lambda sha: GREEN + [PROVEN_FAIL]
    assert D.step(checkout, state, dry_run=True, runs_of=unproven, activate_fn=never)[0] == 1
    code, rec = D.step(checkout, state, runs_of=unproven, activate_fn=never)
    assert (code, rec['event']) == (1, 'provenance_failed')


def test_a_check_named_like_provenance_from_another_app_is_red_ci_not_a_security_alarm(live):
    """Рецензія PR 295 (раунд 2): будь-який застосунок міг назватись PROVENANCE і викликати хибну безпекову тривогу."""
    origin, checkout, state = live
    spoof = lambda sha: GREEN + [{**PROVEN_FAIL, 'app': 'some-installed-app'}]
    code, rec = D.step(checkout, state, runs_of=spoof, activate_fn=lambda *a: pytest.fail('червоний CI'))
    assert (code, rec['event']) == (0, 'blocked_red_ci')


def test_an_uncountable_range_is_treated_as_unproven(tmp_path):
    """git rev-list не вдався (не репозиторій, зіпсований об'єкт) — діапазон не доведено, отже не викочувати."""
    assert hasattr(D, '_unproven'), 'походження діапазону не перевіряється'
    assert D._unproven(tmp_path, tmp_path, 'a' * 40, 'b' * 40, lambda sha: GREEN) == 'b' * 40


def test_a_signed_commit_that_is_not_the_merge_of_a_pr_into_main_is_not_deployed(monkeypatch):
    """Рецензія PR 295 (раунд 3): web-flow підписує й коміти з вебредактора, Contents API, createCommitOnBranch. Ознака
    злиття PR — PR у main, чий merge_commit_sha — саме цей SHA."""
    sha = 'd' * 40
    signed = f'{sha}\tweb-flow\ttrue\tvalid\n'
    cases = ((_pr(sha), 'green'), (_pr(sha, merged_at=None), 'red'), (_pr(sha, base='dev'), 'red'),
             (_pr('e' * 40), 'red'), ('', 'red'), ('not json\n', 'red'), (_pr('e' * 40) + _pr(sha), 'green'))
    for prs, verdict in cases:
        calls = _fake_gh(monkeypatch, sha, signed, merged_prs=prs)
        try:
            runs = D.check_runs(sha)
        except ValueError as e:
            pytest.fail(f'check_runs не розібрав відповідь gh: {e}')
        assert (prs, D.gate(runs)) == (prs, verdict)
        assert any(str(c).endswith(f'commits/{sha}/pulls') for cmd in calls for c in cmd)


def _chain(origin, *labels):
    shas = {}
    for label in labels:
        (origin / 'f').write_text(label); git(origin, 'commit', '-qam', label)
        shas[label] = git(origin, 'rev-parse', 'HEAD')
    return shas


def test_a_direct_push_three_merges_deep_is_still_found(live):
    """Рецензія PR 295 (раунд 3): тест мав один проміжний коміт — мутант «лише коміт під верхівкою» виживав."""
    origin, checkout, state = live
    pushed = git(origin, 'rev-parse', 'HEAD')
    shas = _chain(origin, 'm1', 'm2', 'm3')
    runs = lambda sha: GREEN + [PROVEN_FAIL] if sha == pushed else GREEN
    code, rec = D.step(checkout, state, runs_of=runs, activate_fn=lambda *a: pytest.fail('не викочується'))
    assert (code, rec['event'], rec.get('commit'), rec['to']) == (1, 'provenance_failed', pushed, shas['m3'])


def test_only_the_first_parent_line_is_checked_so_a_normal_merge_deploys(live):
    """Рецензія PR 295 (раунд 3): без --first-parent кожен коміт гілки PR (committer — людина) давав би хибну тривогу."""
    origin, checkout, state = live
    git(origin, 'switch', '-qc', 'feature')
    branch = _chain(origin, 'b1', 'b2')
    git(origin, 'switch', '-q', 'main')
    git(origin, 'merge', '-q', '--no-ff', '-m', 'merge', 'feature')
    runs = lambda sha: GREEN + [PROVEN_FAIL] if sha in branch.values() else GREEN
    def act(c, sha):
        git(c, 'checkout', '-q', '--detach', sha); return True, 'smoke PASS'
    code, rec = D.step(checkout, state, runs_of=runs, activate_fn=act)
    assert (code, rec['event']) == (0, 'deployed'), rec


def test_adopting_a_manually_switched_head_checks_the_whole_range(live):
    """Рецензія PR 295 (раунд 3): шлях _adopt (ручний git switch --detach origin/main) не мав тесту на діапазон."""
    origin, checkout, state = live
    current = git(checkout, 'rev-parse', 'HEAD')
    (state / 'current').write_text(current + '\n')
    pushed = git(origin, 'rev-parse', 'HEAD')
    merge = _chain(origin, 'm1')['m1']
    git(checkout, 'fetch', '-q', 'origin', 'main'); git(checkout, 'switch', '-q', '--detach', merge)
    runs = lambda sha: GREEN + [PROVEN_FAIL] if sha == pushed else GREEN
    code, rec = D.step(checkout, state, runs_of=runs, activate_fn=lambda *a: pytest.fail('не приймається'))
    assert code == 1 and 'злиття' in json.dumps(rec, ensure_ascii=False), rec


def test_a_proven_commit_is_checked_once_across_ticks(live):
    """Рецензія PR 295 (раунд 3): без кешу після довгої перерви кожен такт перевіряв ті самі сотні комітів."""
    assert hasattr(D, '_unproven'), 'походження діапазону не перевіряється'
    origin, checkout, state = live
    shas = _chain(origin, 'm1', 'm2', 'm3')
    asked = []
    runs = lambda sha: asked.append(sha) or GREEN
    D.step(checkout, state, dry_run=False, runs_of=lambda sha: asked.append(sha) or GREEN[:2],
           activate_fn=lambda *a: pytest.fail('pending'))       # ціль pending — діапазон ще не рахується
    def act(c, sha):
        git(c, 'checkout', '-q', '--detach', sha); return True, 'smoke PASS'
    assert D.step(checkout, state, runs_of=runs, activate_fn=act)[1]['event'] == 'deployed'
    first = list(asked)
    asked.clear()
    D._unproven(checkout, state, git(checkout, 'rev-parse', 'HEAD~4'), shas['m3'], runs)
    assert asked == [] and len(first) >= 3, (first, asked)
