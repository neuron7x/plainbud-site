#!/usr/bin/env python3
"""Тривога про збій юніта сайту на ЦЬОМУ хості: OnFailure=plainbud-alert@%n.service кожного нагляду ПЛЕЙНБУД.

Ops-аудит 18.12: збій нагляду (заявки не доходять у CRM, бекап не створено, retention exit 3, відкат автодеплою, сайт
перезапущено сторожем) видно було лише в `systemctl --user --failed` — монітора юнітів сайту в CRM немає (відповідь
сесії CRM 18.12), Telegram без токена мовчить. Тут три канали, жоден не несе даних клієнтів — лише ім'я юніта:
  1. журнал тривог <state>/alerts.jsonl (дописується завжди — слід лишається, навіть якщо сповіщення не показалось);
  2. сповіщення робочого столу власника (notify-send, критичне — висить, доки не закриють), не частіше QUIET_S на юніт;
  3. Telegram через ops/alert.py, якщо TELEGRAM_* налаштовано (інакше 'off').
Код: 0 — показано або приглушено; 1 — жоден живий канал не спрацював (журнал systemd цього юніта це покаже).

    local_alert.py <ім'я юніта, що впав> [--state DIR]
Самоперевірка після встановлення — тим самим шляхом, що й справжня тривога (оточення user-менеджера, EnvironmentFile):
    systemctl --user start plainbud-alert@plainbud-alert-selftest.service   (сповіщення «дій не потрібно»)
Без сесії робочого столу (екран входу після перезавантаження) стіл — 'unavailable', код 1; слід лишається в журналі.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alert  # noqa: E402

QUIET_S = 3600
STATE = Path.home() / '.local/state/plainbud-site'
WHAT = {
    'plainbud-outbox-health.service': 'заявки не доходять у CRM (або стан доставки невідомий)',
    'plainbud-site-retention.service': 'є заявки без квитанції CRM понад 30 днів',
    'plainbud-site-backup.service': 'резервну копію бази заявок не створено',
    'plainbud-site-autodeploy.service': 'автодеплой: відкат або збій викатки',
    'plainbud-public-probe.service': 'сайт недоступний ззовні — тунель, проксі чи DNS (або адреса змінилась: ~/.config/plainbud-site/public-url)',
    'plainbud-alert-selftest': 'перевірка каналу тривоги — дій не потрібно',
    'pbt-site-health.service': 'збій перевірки здоров’я сайту',
}
# Код виходу юніта → точна причина (рецензія PR 289, Д1: exit 3 — «юніти не встановлені», сайт здоровий; не «диск»).
BY_CODE = {
    'pbt-site-health.service': {1: 'сайт не відповідав або база зламана — перезапущено сторожем',
                                2: 'немає місця на диску — заявки не зберігаються',
                                3: 'сайт працює, але юніти ops/systemd не встановлені — запустіть ops/install.sh'},
    'plainbud-site-backup.service': {3: 'копію створено, але є знімок із пізнішим часом — годинник позаду або знімок з майбутнього; ротацію зупинено'},
    'plainbud-site-retention.service': {3: 'є заявки без квитанції CRM понад 30 днів'},
    'plainbud-public-probe.service': {2: 'файл адреси ~/.config/plainbud-site/public-url некоректний'},
    'plainbud-outbox-health.service': {2: 'стан доставки заявок невідомий — причина в журналі юніта'},
}
ROTATE_BYTES = 1 << 20                                       # журнал тривог: > 1 МіБ → alerts.jsonl.1 (одна стара копія)


def exit_code(unit, run=subprocess.run):
    """Код виходу юніта, що впав; None — невідомо або процес убито сигналом (ExecMainCode ≠ 1 = CLD_EXITED: тоді
    ExecMainStatus — номер сигналу, і SIGINT=2 читався б як «немає місця на диску», рецензія PR 289, З1)."""
    try:
        out = run(['systemctl', '--user', 'show', '-p', 'ExecMainCode', '-p', 'ExecMainStatus', unit],
                  capture_output=True, text=True, timeout=10, check=False)
        if out.returncode:
            return None
        props = dict(line.split('=', 1) for line in out.stdout.splitlines() if '=' in line)
        if props.get('ExecMainCode') != '1' or not props.get('ExecMainStatus', '').isdigit():
            return None
        return int(props['ExecMainStatus'])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def text_for(unit, code=None):
    return BY_CODE.get(unit, {}).get(code) or WHAT.get(unit, 'збій юніта')


def desktop(unit, run=subprocess.run, which=shutil.which, code=None):
    """True — сповіщення передано демону сповіщень сесії (rc 0). Немає сесії/демона — rc ≠ 0 → False."""
    exe = which('notify-send')
    if not exe:
        return False
    out = run([exe, '--urgency=critical', '--app-name=ПЛЕЙНБУД', '--icon=dialog-warning',
               f'ПЛЕЙНБУД: {text_for(unit, code)}', f'journalctl --user -u {unit} -n 30'],
              capture_output=True, text=True, timeout=15, check=False)
    return out.returncode == 0


def step(unit, state=STATE, now=None, env=os.environ, show=None, telegram=None, code=None):
    """Повертає словник подій каналів; збій одного каналу чи запису стану не скасовує інших (Д5: диск повний — саме
    тоді, коли сторож здоров'я падає з кодом 2)."""
    show = show or (lambda u: desktop(u, code=code))
    telegram = telegram or alert.send
    now = time.time() if now is None else now
    state = Path(state)
    rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(now)), 'unit': unit, 'code': code}
    try:
        state.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    mark = state / f'alert-{unit}'
    try:
        age = now - mark.stat().st_mtime
        quiet = 0 <= age < QUIET_S                           # Д2: мітка з майбутнього (годинник відкотився) не глушить
    except OSError:
        quiet = False
    if quiet:
        rec['desktop'] = 'quiet'
    else:
        try:
            rec['desktop'] = 'shown' if show(unit) else 'unavailable'
        except (OSError, subprocess.SubprocessError) as e:
            rec['desktop'] = f'error:{type(e).__name__}'
        if rec['desktop'] == 'shown':
            try:
                mark.touch()
                os.utime(mark, (now, now))
            except OSError:
                pass
    try:
        rec['telegram'] = telegram(f'unit-{unit}', env, state=state, now=now,
                                   text=f'{text_for(unit, code)} ({unit})', quiet_s=QUIET_S)
    except (Exception, SystemExit) as e:  # noqa: BLE001 — мережа Telegram не скасовує журнал і стіл
        rec['telegram'] = f'error:{type(e).__name__}'
    try:
        log = state / 'alerts.jsonl'
        if log.is_file() and log.stat().st_size > ROTATE_BYTES:   # Д7: без безмежного росту
            os.replace(log, state / 'alerts.jsonl.1')
        with open(log, 'a', encoding='utf-8') as h:
            h.write(json.dumps(rec, ensure_ascii=False) + '\n')
    except OSError as e:
        rec['log'] = f'error:{type(e).__name__}'
    return rec


def _jsonl(path):
    try:
        return path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return []


def _identity(path):
    """(inode, sha256 першого рядка) — ідентичність файла журналу. Лише inode мало: файлова система віддає звільнений
    inode новому журналу (ext4 — одразу: CI 18.12, рецензія PR 290), і тоді «той самий файл» хибний. Перший рядок не
    змінюється від дописування і майже напевно різний у різних файлах (у ньому ts першої тривоги)."""
    import hashlib
    st = path.stat()
    with open(path, 'rb') as h:
        first = h.readline()
    return st.st_ino, hashlib.sha256(first).hexdigest()[:16]


def replay(state=STATE, show_text=None):
    """Тривоги, яких стіл не показав (сесії не було: перезавантаження до входу — рецензія PR 289, Д4), — одним
    сповіщенням при вході (plainbud-alert-replay.service, graphical-session.target). Мітка <state>/replayed —
    «inode хеш-першого-рядка кількість»: розібрано стільки рядків саме цього файла. Інший файл (ротація) → решта .1,
    якщо .1 — файл мітки, інакше .1 цілком (дві ротації між входами, Н1), і новий файл з початку.
    Повертає (кількість пропущених, показано?)."""
    state = Path(state)
    log, old, mark = state / 'alerts.jsonl', state / 'alerts.jsonl.1', state / 'replayed'
    try:
        ident = _identity(log)
    except FileNotFoundError:
        return 0, True                                        # тривог ще не було — нічого пропущеного
    except OSError:
        return 0, False
    try:
        ino, digest, done = mark.read_text().split()
        m_ident, m_done = (int(ino), digest), int(done)
    except (OSError, ValueError):
        m_ident, m_done = ident, 0
    lines = _jsonl(log)
    if m_ident == ident:
        pending = lines[min(m_done, len(lines)):]
    else:
        try:
            same = _identity(old) == m_ident
        except OSError:
            same = None
        old_lines = _jsonl(old) if same is not None else []
        pending = (old_lines[m_done:] if same else old_lines) + lines
    missed = []
    for line in pending:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get('desktop') not in ('shown', 'quiet') and rec.get('unit') != 'plainbud-alert-selftest':
            missed.append(rec)
    shown = True
    if missed:
        units = sorted({str(r.get('unit', '?')) for r in missed})
        text = (f'ПЛЕЙНБУД: {len(missed)} тривог без вас (не було сесії): ' + ', '.join(units))[:300]
        shown = (show_text or _show_text)(text, f'{log} · journalctl --user -u <юніт>')
    if shown:
        try:
            mark.write_text(f'{ident[0]} {ident[1]} {len(lines)}\n')
        except OSError:
            pass
    return len(missed), shown


def _show_text(title, body, run=subprocess.run, which=shutil.which):
    exe = which('notify-send')
    if not exe:
        return False
    return run([exe, '--urgency=critical', '--app-name=ПЛЕЙНБУД', '--icon=dialog-warning', title, body],
               capture_output=True, text=True, timeout=15, check=False).returncode == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('unit', nargs='?')
    ap.add_argument('--state', type=Path, default=STATE)
    ap.add_argument('--replay', action='store_true', help='показати тривоги, пропущені без сесії (при вході)')
    a = ap.parse_args(argv)
    if a.replay:
        n, shown = replay(a.state)
        print(json.dumps({'replay': n, 'shown': shown}, ensure_ascii=False))
        return 0 if shown else 1
    if not a.unit:
        ap.error('потрібне ім’я юніта або --replay')
    rec = step(a.unit, a.state, code=exit_code(a.unit))
    print(json.dumps(rec, ensure_ascii=False))
    return 0 if rec['desktop'] in ('shown', 'quiet') or rec['telegram'] in ('sent', 'quiet') else 1


if __name__ == '__main__':
    sys.exit(main())
