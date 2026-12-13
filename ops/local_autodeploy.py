#!/usr/bin/env python3
"""Автодеплой живої копії user-юніта (~/plainbud-site, pbt-site.service): лише SHA, на якому ВЕСЬ CI main зелений.

    local_autodeploy.py [--checkout DIR] [--state DIR] [--dry-run]

Крок (таймер plainbud-site-autodeploy.timer, кожні 5 хв; ідемпотентно — та сама ціль = нуль записів і перезапусків):
  1. git fetch origin main; ціль = origin/main. Ціль = HEAD → вихід 0.
  2. Ворота: кожна обов'язкова перевірка (REQUIRED, за іменем) є, і всі check-runs цілі завершені success/skipped/neutral.
     Якоїсь обов'язкової ще немає чи щось іде → 0 (наступний такт);
     червоні → «blocked» у журнал (раз на SHA; перезапуск CI до зеленого — викотиться), 0.
  3. checkout --detach ціль → restart → health + smoke (ops/deploy/smoke.py) до HEALTH_WAIT_S.
     Збій → checkout попереднього SHA → restart → health; журнал «rolled_back», код 1.
Провенанс: <state>/current (SHA, що крутиться), <state>/history.jsonl (кожна активація/відмова/відкат).
Зупинка сторожем живлення CRM (~/.local/state/pbt-power-guard/stopped.json) → нічого не робимо.
Аудит 13.12 (О1): щотакту — звірка user-юнітів репо (ops/systemd/*.service|*.timer) зі встановленими в
~/.config/systemd/user; зміна набору розбіжностей → запис «units_drift» (або «units_in_sync»). Лише звіт: юніти
ставить людина (systemctl --user daemon-reload), бо ім'я pbt-site.service тримає CRM.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

REPO = 'neuron7x/plainbud-site'
UNIT = 'pbt-site.service'
# Обов'язкові перевірки ruleset main, що виконуються й на push у main (решта трьох — лише на PR: база, red-on-base, храповик).
# Раніше ворота рахували кількість (≥ 6 з 12): шість ранніх зелених при ще не зареєстрованих повільних — викатка (аудит 13.12, О6).
# tests/test_local_autodeploy.py звіряє кожне ім'я з job у .github/workflows, що біжить на push.
REQUIRED = frozenset({
    'Adversarial HTTP → CRM/HMAC invariants',
    'SHA-pinned pip-audit / OSV → immutable receipt',
    'Fail-closed AST policy / server + ops',
    'Pinned broad scanner, SBOM, provenance receipt',
    'Native contracts → full gate → offline bundles / lab metrics',
    'Offline evidence verifier → positive + adversarial mutation controls',
    'Critical fault catalog + assurance decision',
    '1800s+ real socket / SQLite / RSS / HMAC fault-injection',
    'Independent visual proofs → 2 themes × 6 viewports → SHA-256',
})
OK = {'success', 'skipped', 'neutral'}
HEALTH_WAIT_S = 45
GUARD = Path.home() / '.local/state/pbt-power-guard/stopped.json'
UNIT_DIR = Path.home() / '.config/systemd/user'


def units_drift(checkout, unit_dir=UNIT_DIR):
    """Імена юнітів репо, яких на хості немає або вони відрізняються байтами; відсортовано (стабільний запис)."""
    out = []
    for src in sorted((Path(checkout) / 'ops' / 'systemd').glob('*')):
        if src.suffix not in ('.service', '.timer') or not src.is_file():
            continue
        live = Path(unit_dir) / src.name
        if not live.is_file():
            out.append(src.name + ' (немає)')
        elif live.read_bytes() != src.read_bytes():
            out.append(src.name)
    return out


def drift_record(checkout, state, unit_dir=UNIT_DIR):
    """Запис журналу лише коли набір розбіжностей змінився (ідемпотентно: той самий стан — нуль записів)."""
    now = units_drift(checkout, unit_dir)
    mark = Path(state) / 'units_drift'
    before = mark.read_text(encoding='utf-8') if mark.exists() else ''
    text = '\n'.join(now)
    if text == before:
        return None
    mark.write_text(text, encoding='utf-8')
    return {'event': 'units_drift', 'units': now} if now else {'event': 'units_in_sync'}


def run(cmd, cwd=None, timeout=120):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)


def gate(runs):
    """check-runs → 'green' | 'pending' | 'red'. Немає якоїсь обов'язкової за іменем — 'pending' (CI ще не дійшов)."""
    if any(r.get('status') != 'completed' for r in runs):
        return 'pending'
    if not all(r.get('conclusion') in OK for r in runs):
        return 'red'
    return 'green' if REQUIRED <= {r.get('name') for r in runs} else 'pending'


def check_runs(sha):
    out = run(['gh', 'api', f'repos/{REPO}/commits/{sha}/check-runs?per_page=100',
               '--jq', '[.check_runs[]|{status, conclusion, name}]'], timeout=60)
    if out.returncode:
        raise RuntimeError(f'gh api: {out.stderr.strip()[:200]}')
    return json.loads(out.stdout)


def verify(checkout):
    """health + smoke на loopback, з повторами до HEALTH_WAIT_S (старт сервера ~1–3 с)."""
    end = time.monotonic() + HEALTH_WAIT_S
    while True:
        out = run([sys.executable, 'ops/deploy/smoke.py', '--base-url', 'http://127.0.0.1:4180'], cwd=checkout, timeout=60)
        if out.returncode == 0:
            return True, 'smoke PASS'
        if time.monotonic() > end:
            return False, out.stdout.strip()[-300:] or out.stderr.strip()[-300:]
        time.sleep(2)


ENGINE_UNIT = 'plainbud-geo.service'
ENGINE_FILES = ('ops/geo/engine.py', 'ops/geo/notify.py')     # код рушія карти: змінився — рушій мусить перезапуститися


def engine_changed(checkout, old, new):
    """Чи змінився код рушія карти між двома ревізіями. Невідомо (немає старої ревізії) — так: краще зайвий перезапуск."""
    if not old:
        return True
    out = run(['git', 'diff', '--name-only', old, new, '--', *ENGINE_FILES], cwd=checkout)
    return out.returncode != 0 or bool(out.stdout.strip())


def activate(checkout, sha):
    """13.12: перезапускався лише сайт, а рушій карти (окремий юніт) працював зі старим кодом із 11.12 — нова дія
    trace_attributes не існувала, і лист маршруту на живому не будувався. Тепер змінений код рушія — try-restart рушія
    (лише якщо він уже працює; без даних юніт стоїть за умовою)."""
    old = run(['git', 'rev-parse', 'HEAD'], cwd=checkout).stdout.strip()
    for cmd in (['git', 'checkout', '-q', '--detach', sha], ['systemctl', '--user', 'restart', UNIT]):
        out = run(cmd, cwd=checkout)
        if out.returncode:
            return False, f'{cmd[0]}: {out.stderr.strip()[:200]}'
    if engine_changed(checkout, old, sha):
        out = run(['systemctl', '--user', 'try-restart', ENGINE_UNIT], cwd=checkout)
        if out.returncode:                                   # рецензія PR 170: рушій не піднявся — викатка не вдалася, відкат
            return False, f'{ENGINE_UNIT}: {out.stderr.strip()[:200]}'
    return verify(checkout)


def step(checkout, state, dry_run=False, runs_of=check_runs, activate_fn=activate):
    """Один такт. Повертає (код, запис журналу або None, якщо нічого не сталося)."""
    if GUARD.exists():
        return 0, None
    fetch = run(['git', 'fetch', '-q', 'origin', 'main'], cwd=checkout, timeout=90)
    if fetch.returncode:
        return 0, {'event': 'fetch_failed', 'detail': fetch.stderr.strip()[:200]}
    head = run(['git', 'rev-parse', 'HEAD'], cwd=checkout).stdout.strip()
    target = run(['git', 'rev-parse', 'origin/main'], cwd=checkout).stdout.strip()
    if not target or target == head:
        return 0, None
    failed = state / 'failed'
    if failed.exists() and failed.read_text().strip() == target:
        return 0, None                                       # уже відкочений SHA не повторюємо, доки main не зрушить
    verdict = gate(runs_of(target))
    if verdict == 'pending':
        return 0, None
    last = (state / 'blocked').read_text().strip() if (state / 'blocked').exists() else ''
    if verdict == 'red':
        if last == target:
            return 0, None                                   # про той самий червоний SHA — один запис, не щотакту
        (state / 'blocked').write_text(target + '\n')
        return 0, {'event': 'blocked_red_ci', 'to': target, 'from': head}
    if dry_run:
        return 0, {'event': 'would_deploy', 'to': target, 'from': head}
    ok, detail = activate_fn(checkout, target)
    if ok:
        (state / 'current').write_text(target + '\n')
        return 0, {'event': 'deployed', 'to': target, 'from': head, 'detail': detail}
    back, back_detail = activate_fn(checkout, head)
    failed.write_text(target + '\n')
    return 1, {'event': 'rolled_back' if back else 'rollback_failed', 'to': target, 'from': head,
               'detail': detail, 'rollback': back_detail}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--checkout', default=str(Path.home() / 'plainbud-site'))
    ap.add_argument('--state', default=str(Path.home() / '.local/state/pbt-site-deploy'))
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    state = Path(a.state); state.mkdir(parents=True, exist_ok=True)
    with open(state / 'lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0                                         # попередній такт ще йде
        try:
            code, rec = step(Path(a.checkout), state, a.dry_run)
        except Exception as e:  # noqa: BLE001 — такт не падає назавжди; наступний повторить
            code, rec = 0, {'event': 'error', 'detail': f'{type(e).__name__}: {e}'[:300]}
        try:
            drift = drift_record(Path(a.checkout), state)
        except OSError as e:
            drift = {'event': 'units_drift_unreadable', 'detail': f'{type(e).__name__}: {e}'[:200]}
        for item in (rec, drift):
            if item:
                item = {'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **item}
                with open(state / 'history.jsonl', 'a', encoding='utf-8') as h:
                    h.write(json.dumps(item, ensure_ascii=False) + '\n')
                print(json.dumps(item, ensure_ascii=False))
        return code


if __name__ == '__main__':
    sys.exit(main())
