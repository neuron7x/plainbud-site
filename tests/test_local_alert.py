"""Тривога про збій юніта на хості (ops/local_alert.py, plainbud-alert@.service) — ops-аудит 18.12: збої нагляду були
видні лише в systemctl --user --failed, монітора юнітів сайту в CRM немає. Інваріанти: кожен нагляд має OnFailure=,
слід у журналі тривог лишається завжди, сповіщення стола — критичне і не частіше разу на годину на юніт, без даних
клієнтів; немає жодного живого каналу → код 1."""
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops'))


def _la():
    try:
        import local_alert
    except ImportError:
        raise AssertionError('ops/local_alert.py відсутній — збій наглядів ніхто не побачить') from None
    return local_alert

UNITS = ROOT / 'ops' / 'systemd'
WATCHED = ['pbt-site-health.service', 'plainbud-outbox-health.service', 'plainbud-site-backup.service',
           'plainbud-site-retention.service', 'plainbud-site-autodeploy.service', 'plainbud-public-probe.service']


def _off(*a, **k):
    return 'off'


def test_alert_is_logged_shown_once_per_hour_and_carries_only_the_unit(tmp_path):
    local_alert = _la()
    shown = []
    show = lambda u: shown.append(u) or True                                 # noqa: E731
    unit = 'plainbud-outbox-health.service'
    r1 = local_alert.step(unit, tmp_path, now=1_000_000, show=show, telegram=_off)
    r2 = local_alert.step(unit, tmp_path, now=1_000_000 + 600, show=show, telegram=_off)
    r3 = local_alert.step(unit, tmp_path, now=1_000_000 + 3601, show=show, telegram=_off)
    assert (r1['desktop'], r2['desktop'], r3['desktop']) == ('shown', 'quiet', 'shown')
    assert shown == [unit, unit]
    lines = [json.loads(x) for x in (tmp_path / 'alerts.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(lines) == 3 and all(set(x) == {'ts', 'unit', 'code', 'desktop', 'telegram'} for x in lines)


def test_other_unit_is_not_muted_by_the_first(tmp_path):
    local_alert = _la()
    show = lambda u: True                                                    # noqa: E731
    local_alert.step('plainbud-site-backup.service', tmp_path, now=10, show=show, telegram=_off)
    assert local_alert.step('plainbud-site-retention.service', tmp_path, now=20, show=show, telegram=_off)['desktop'] == 'shown'


def test_failed_desktop_is_not_muted_and_telegram_error_does_not_lose_the_log(tmp_path):
    local_alert = _la()
    def boom(*a, **k):
        raise ConnectionResetError
    r = local_alert.step('plainbud-site-backup.service', tmp_path, now=10, show=lambda u: False, telegram=boom)
    assert r['desktop'] == 'unavailable' and r['telegram'] == 'error:ConnectionResetError'
    assert local_alert.step('plainbud-site-backup.service', tmp_path, now=20, show=lambda u: True, telegram=_off)['desktop'] == 'shown'
    assert len((tmp_path / 'alerts.jsonl').read_text(encoding='utf-8').splitlines()) == 2


def test_no_live_channel_exits_1(tmp_path):
    local_alert = _la()
    env = {'PATH': str(tmp_path), 'HOME': str(tmp_path)}                    # notify-send немає, TELEGRAM_* немає
    p = subprocess.run([sys.executable, str(ROOT / 'ops' / 'local_alert.py'), 'plainbud-site-backup.service',
                        '--state', str(tmp_path / 's')], env=env, capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and '"desktop": "unavailable"' in p.stdout, (p.returncode, p.stdout, p.stderr)


def test_desktop_notification_is_critical_and_names_the_unit():
    local_alert = _la()
    seen = {}
    def run(argv, **k):
        seen['argv'] = argv
        return subprocess.CompletedProcess(argv, 0)
    assert local_alert.desktop('plainbud-site-retention.service', run=run, which=lambda n: '/usr/bin/notify-send')
    argv = seen['argv']
    assert '--urgency=critical' in argv and argv[-1].endswith('-u plainbud-site-retention.service -n 30')
    assert 'квитанції CRM' in argv[-2]
    assert not local_alert.desktop('x', run=run, which=lambda n: None)


def test_every_watch_unit_raises_the_alert_on_failure():
    local_alert = _la()
    for name in WATCHED:
        text = (UNITS / name).read_text(encoding='utf-8')
        unit_section = text.split('[Service]')[0]
        assert re.search(r'^OnFailure=plainbud-alert@%n\.service$', unit_section, re.M), name
        assert name in local_alert.WHAT, name


def test_alert_template_runs_the_script_and_cannot_loop():
    tpl = UNITS / 'plainbud-alert@.service'
    assert tpl.is_file(), 'немає шаблону тривоги — OnFailure= нікуди вести'
    text = tpl.read_text(encoding='utf-8')
    assert not re.search(r'^OnFailure=', text, re.M)                       # тривога про тривогу — петля
    assert re.search(r'^ExecStart=/usr/bin/python3 ops/local_alert\.py %i$', text, re.M)
    assert 'plainbud-alert@.service' in (ROOT / 'ops' / 'install.sh').read_text(encoding='utf-8')


def test_health_restart_still_fails_the_unit():
    """Сторож перезапускав сайт через exec systemctl restart — юніт отримував код рестарту (0), і сайт, що висне
    щохвилини, виглядав як success. Тепер після перезапуску — exit 1: OnFailure= спрацьовує."""
    line = next(l for l in (UNITS / 'pbt-site-health.service').read_text(encoding='utf-8').splitlines()
                if l.startswith('ExecStart='))
    assert 'exec /usr/bin/systemctl' not in line and 'restart pbt-site.service; exit 1' in line, line


# --- рецензія PR 289 (ВІДХИЛЕНО: Д1–Д3, Д5–Д7) ---

def test_health_exit_3_names_missing_units_not_a_broken_site():
    """Д1: exit 3 сторожа — «юніти не встановлені», сайт здоровий; не «перезапущено / немає місця»."""
    local_alert = _la()
    t3 = local_alert.text_for('pbt-site-health.service', 3)
    assert 'install.sh' in t3 and 'диск' not in t3 and 'перезапущено' not in t3
    assert 'диск' in local_alert.text_for('pbt-site-health.service', 2)
    assert 'перезапущено' in local_alert.text_for('pbt-site-health.service', 1)


def test_exit_code_is_read_from_the_failed_unit():
    local_alert = _la()
    seen = {}

    def run(argv, **k):
        seen['argv'] = argv
        return subprocess.CompletedProcess(argv, 0, stdout='ExecMainCode=1\nExecMainStatus=3\n')
    assert local_alert.exit_code('pbt-site-health.service', run=run) == 3
    assert seen['argv'][:3] == ['systemctl', '--user', 'show'] and seen['argv'][-1] == 'pbt-site-health.service'
    assert local_alert.exit_code('x', run=lambda a, **k: subprocess.CompletedProcess(a, 1, stdout='')) is None
    killed = lambda a, **k: subprocess.CompletedProcess(a, 0, stdout='ExecMainCode=2\nExecMainStatus=2\n')  # noqa: E731
    assert local_alert.exit_code('pbt-site-health.service', run=killed) is None   # SIGINT ≠ «диск» (З1)


def test_a_mark_from_the_future_does_not_mute(tmp_path):
    """Д2: годинник ішов уперед, потім відкотився — мітка з майбутнім mtime не глушить тривогу на добу."""
    local_alert = _la()
    show = lambda u: True                                                    # noqa: E731
    local_alert.step('plainbud-site-backup.service', tmp_path, now=1_000_000 + 86400, show=show, telegram=_off)
    assert local_alert.step('plainbud-site-backup.service', tmp_path, now=1_000_000, show=show, telegram=_off)['desktop'] == 'shown'


def test_desktop_failure_from_notify_send_is_unavailable_not_shown():
    """Д3: notify-send без сесії/демона (екран входу) → rc ≠ 0 → не «показано» (інакше годинна пауза й тиша)."""
    local_alert = _la()
    assert not local_alert.desktop('x', run=lambda a, **k: subprocess.CompletedProcess(a, 1),
                                   which=lambda n: '/usr/bin/notify-send')


def test_telegram_http_error_still_logs(tmp_path):
    """Д3: alert.send кидає SystemExit на HTTP ≠ 200 — журнал тривог усе одно пишеться."""
    local_alert = _la()
    def http500(*a, **k):
        raise SystemExit('Telegram: HTTP 500')
    r = local_alert.step('plainbud-site-backup.service', tmp_path, now=10, show=lambda u: True, telegram=http500)
    assert r['telegram'] == 'error:SystemExit' and (tmp_path / 'alerts.jsonl').is_file()


def test_template_keeps_private_files_and_the_telegram_env():
    tpl = UNITS / 'plainbud-alert@.service'
    assert tpl.is_file(), 'немає шаблону тривоги'
    text = tpl.read_text(encoding='utf-8')
    assert re.search(r'^UMask=0077$', text, re.M)
    assert re.search(r'^EnvironmentFile=-%h/\.config/plainbud-site/alert\.env$', text, re.M)


def test_unwritable_state_does_not_cancel_the_channels(tmp_path):
    """Д5: диск повний (сторож з кодом 2) — стіл і Telegram усе одно спрацьовують."""
    local_alert = _la()
    state = tmp_path / 'file-not-dir'
    state.write_text('x')                                                  # тека стану недоступна
    sent = []
    r = local_alert.step('pbt-site-health.service', state, now=10, show=lambda u: True,
                         telegram=lambda *a, **k: sent.append(1) or 'sent')
    assert r['desktop'] == 'shown' and sent == [1]


def test_alert_log_is_rotated(tmp_path, monkeypatch):
    """Д7: журнал тривог не росте безмежно."""
    local_alert = _la()
    monkeypatch.setattr(local_alert, 'ROTATE_BYTES', 100)
    for i in range(10):
        local_alert.step(f'u{i}', tmp_path, now=10 + i, show=lambda u: True, telegram=_off)
    assert (tmp_path / 'alerts.jsonl.1').is_file()
    assert (tmp_path / 'alerts.jsonl').stat().st_size < 400


def test_end_to_end_the_exit_code_reaches_the_desktop_text(tmp_path):
    """З3: main → systemctl --user show → код → текст сповіщення. Підставні systemctl і notify-send у PATH."""
    bin_ = tmp_path / 'bin'; bin_.mkdir()
    (bin_ / 'systemctl').write_text('#!/bin/sh\n[ "$1" = --user ] || exit 9\nprintf "ExecMainCode=1\\nExecMainStatus=3\\n"\n')
    (bin_ / 'notify-send').write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTE_OUT"\n')
    for f in bin_.iterdir():
        f.chmod(0o755)
    env = {'PATH': f'{bin_}:/usr/bin:/bin', 'HOME': str(tmp_path), 'NOTE_OUT': str(tmp_path / 'note')}
    p = subprocess.run([sys.executable, str(ROOT / 'ops' / 'local_alert.py'), 'pbt-site-health.service',
                        '--state', str(tmp_path / 's')], env=env, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, (p.stdout, p.stderr)
    note = (tmp_path / 'note').read_text(encoding='utf-8')
    assert 'install.sh' in note and '"code": 3' in p.stdout, (note, p.stdout)


# --- Д4 (рецензія PR 289): тривоги без сесії — при вході ---

def _log(state, *recs):
    state.mkdir(parents=True, exist_ok=True)
    with open(state / 'alerts.jsonl', 'a', encoding='utf-8') as h:
        for r in recs:
            h.write(json.dumps(r, ensure_ascii=False) + '\n')


def test_alerts_missed_without_a_session_are_shown_once_at_login(tmp_path):
    local_alert = _la()
    replay = getattr(local_alert, 'replay', None)
    assert replay is not None, 'немає показу пропущених тривог'
    _log(tmp_path, {'unit': 'plainbud-site-backup.service', 'desktop': 'unavailable'},
         {'unit': 'pbt-site-health.service', 'desktop': 'shown'},
         {'unit': 'plainbud-site-retention.service', 'desktop': 'error:FileNotFoundError'},
         {'unit': 'plainbud-alert-selftest', 'desktop': 'unavailable'})
    seen = []
    n, shown = replay(tmp_path, show_text=lambda t, b: seen.append(t) or True)
    assert (n, shown) == (2, True) and len(seen) == 1
    assert 'plainbud-site-backup.service' in seen[0] and 'plainbud-site-retention.service' in seen[0]
    assert 'pbt-site-health' not in seen[0]                                  # уже показана — не повторюємо
    assert replay(tmp_path, show_text=lambda t, b: seen.append(t) or True) == (0, True) and len(seen) == 1


def test_replay_that_could_not_show_keeps_the_alerts_for_next_login(tmp_path):
    local_alert = _la()
    replay = getattr(local_alert, 'replay', None)
    assert replay is not None, 'немає показу пропущених тривог'
    _log(tmp_path, {'unit': 'plainbud-site-backup.service', 'desktop': 'unavailable'})
    assert replay(tmp_path, show_text=lambda t, b: False) == (1, False)
    assert replay(tmp_path, show_text=lambda t, b: True) == (1, True)


def test_replay_unit_starts_with_the_graphical_session():
    unit = UNITS / 'plainbud-alert-replay.service'
    assert unit.is_file(), 'немає юніта показу при вході'
    text = unit.read_text(encoding='utf-8')
    assert re.search(r'^WantedBy=graphical-session\.target$', text, re.M)
    assert re.search(r'^ExecStart=/usr/bin/python3 ops/local_alert\.py --replay$', text, re.M)
    assert 'enable plainbud-alert-replay.service' in (ROOT / 'ops' / 'install.sh').read_text(encoding='utf-8')


def test_replay_without_any_alert_log_is_a_quiet_success(tmp_path):
    local_alert = _la()
    replay = getattr(local_alert, 'replay', None)
    assert replay is not None, 'немає показу пропущених тривог'
    assert replay(tmp_path / 'never', show_text=lambda t, b: pytest.fail('shown')) == (0, True)


def test_replay_sees_alerts_across_a_log_rotation(tmp_path):
    """Рецензія PR 290 (Д2): мітка-лічильник не бачила ротації, коли новий журнал довший за мітку."""
    local_alert = _la()
    assert hasattr(local_alert, 'replay'), 'немає показу пропущених тривог'
    _log(tmp_path, *[{'unit': 'pbt-site-health.service', 'desktop': 'shown'}] * 3)
    assert local_alert.replay(tmp_path, show_text=lambda t, b: True) == (0, True)       # мітка: inode, 3
    _log(tmp_path, {'unit': 'plainbud-site-backup.service', 'desktop': 'unavailable'})  # без сесії
    (tmp_path / 'alerts.jsonl').rename(tmp_path / 'alerts.jsonl.1')                    # ротація
    _log(tmp_path, *[{'unit': 'plainbud-site-retention.service', 'desktop': 'unavailable'}] * 5)
    seen = []
    n, shown = local_alert.replay(tmp_path, show_text=lambda t, b: seen.append(t) or True)
    assert n == 6 and 'plainbud-site-backup.service' in seen[0], (n, seen)


def test_replay_skips_quiet_and_broken_lines_and_the_cli_reports_failure(tmp_path):
    local_alert = _la()
    assert hasattr(local_alert, 'replay'), 'немає показу пропущених тривог'
    _log(tmp_path, {'unit': 'a', 'desktop': 'quiet'})
    with open(tmp_path / 'alerts.jsonl', 'a', encoding='utf-8') as h:
        h.write('{обрізаний рядок\n')
    assert local_alert.replay(tmp_path, show_text=lambda t, b: pytest.fail('shown')) == (0, True)
    _log(tmp_path, {'unit': 'b', 'desktop': 'unavailable'})
    env = {'PATH': str(tmp_path / 'nobin'), 'HOME': str(tmp_path)}                    # notify-send немає
    p = subprocess.run([sys.executable, str(ROOT / 'ops' / 'local_alert.py'), '--replay', '--state', str(tmp_path)],
                       env=env, capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and '"shown": false' in p.stdout, (p.returncode, p.stdout, p.stderr)


def test_backup_code_3_text_names_the_clock_or_a_future_snapshot():
    local_alert = _la()
    t = local_alert.text_for('plainbud-site-backup.service', 3)
    assert 'годинник' in t and 'з майбутнього' in t and 'ротацію' in t


def test_replay_unit_waits_for_the_session_and_probe_units_are_bounded():
    for name in ('plainbud-alert-replay.service', 'plainbud-public-probe.service', 'plainbud-public-probe.timer'):
        assert (UNITS / name).is_file(), name
    replay = (UNITS / 'plainbud-alert-replay.service').read_text(encoding='utf-8')
    assert re.search(r'^After=graphical-session\.target$', replay, re.M)
    probe = (UNITS / 'plainbud-public-probe.service').read_text(encoding='utf-8')
    assert re.search(r'^TimeoutStartSec=240$', probe, re.M)                              # 3 спроби × (20 с + 30 с) < 240
    timer = (UNITS / 'plainbud-public-probe.timer').read_text(encoding='utf-8')
    assert re.search(r'^Persistent=true$', timer, re.M)


def test_replay_after_two_rotations_reads_the_whole_rotated_file_and_one_rotation_does_not_repeat(tmp_path):
    """Рецензія PR 290 (Н1, Н2): дві ротації між входами — .1 цілком після мітки, читати весь; одна ротація —
    уже показане до мітки (включно з unavailable, показаним на минулому вході) не повторювати."""
    local_alert = _la()
    assert hasattr(local_alert, 'replay'), 'немає показу пропущених тривог'
    _log(tmp_path, {'unit': 'old-unshown.service', 'desktop': 'unavailable'})
    assert local_alert.replay(tmp_path, show_text=lambda t, b: True) == (1, True)        # показано; мітка I0, 1
    (tmp_path / 'alerts.jsonl').rename(tmp_path / 'alerts.jsonl.1')                    # ротація 1 (I0 → .1)
    _log(tmp_path, {'unit': 'mid.service', 'desktop': 'unavailable'})                  # I1
    seen = []
    n, _ = local_alert.replay(tmp_path, show_text=lambda t, b: seen.append(t) or True)
    assert n == 1 and 'old-unshown' not in seen[0] and 'mid.service' in seen[0], seen   # одна ротація: без повтору
    _log(tmp_path, {'unit': 'late.service', 'desktop': 'unavailable'})                 # у I1 після мітки
    (tmp_path / 'alerts.jsonl').rename(tmp_path / 'alerts.jsonl.1')                    # ротація 1 (I1 → .1)
    _log(tmp_path, {'unit': 'x1.service', 'desktop': 'unavailable'})                   # I2
    (tmp_path / 'alerts.jsonl').rename(tmp_path / 'alerts.jsonl.1')                    # ротація 2 (I2 → .1, I1 стерто)
    _log(tmp_path, {'unit': 'x2.service', 'desktop': 'unavailable'})                   # I3
    seen.clear()
    n, _ = local_alert.replay(tmp_path, show_text=lambda t, b: seen.append(t) or True)
    assert n == 2 and 'x1.service' in seen[0] and 'x2.service' in seen[0], (n, seen)


def test_replay_is_not_fooled_by_a_reused_inode(tmp_path, monkeypatch):
    """CI 18.12 (ext4): звільнений inode мітки одразу дістався новому журналу — «той самий файл», .1 пропущено,
    тривоги загублено. Ідентичність файла — inode + хеш першого рядка."""
    local_alert = _la()
    assert hasattr(local_alert, 'replay'), 'немає показу пропущених тривог'
    _log(tmp_path, {'unit': 'first.service', 'desktop': 'shown', 'ts': 'A'})
    assert local_alert.replay(tmp_path, show_text=lambda t, b: True) == (0, True)
    (tmp_path / 'alerts.jsonl').rename(tmp_path / 'alerts.jsonl.1')
    _log(tmp_path, {'unit': 'lost.service', 'desktop': 'unavailable', 'ts': 'B'})
    real_stat = Path.stat
    mark_ino = int((tmp_path / 'replayed').read_text().split()[0])

    def reuse(self, *a, **k):                                   # новий журнал отримав inode мітки
        st = real_stat(self, *a, **k)
        if self.name == 'alerts.jsonl':
            return type('S', (), {'st_ino': mark_ino, 'st_size': st.st_size})()
        if self.name == 'alerts.jsonl.1':
            return type('S', (), {'st_ino': mark_ino + 1, 'st_size': st.st_size})()
        return st
    monkeypatch.setattr(Path, 'stat', reuse)
    seen = []
    n, _ = local_alert.replay(tmp_path, show_text=lambda t, b: seen.append(t) or True)
    assert n == 1 and 'lost.service' in seen[0], (n, seen)
