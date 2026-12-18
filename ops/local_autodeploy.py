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
     Перед checkout — маркер <state>/activating {to, from}; такт, убитий до вердикту (TimeoutStartSec, живлення, OOM),
     наступний такт повторює активацію і вердикт («…_after_interrupt»), а не вважає HEAD викаченим (ops-аудит 18.12).
     Виняток посеред активації (TimeoutExpired smoke) — збій активації → відкат, а не «такт без події».
     Відкат: спершу <state>/failed і фаза «rollback» у маркері — убитий посеред відкату такт далі лише відкочує;
     відкат не вдався — маркер лишається, такти повторюють ЛИШЕ відкат з кодом 1, не більше ROLLBACK_ATTEMPTS разів.
     Сторож живлення CRM спрацював посеред перевірки — не вирок SHA і без перезапуску сайту; продовжиться після сторожа.
  4. Інваріант між тактами: без маркера HEAD = current (останній SHA, що пройшов smoke). HEAD ≠ current (ручний
     `git switch --detach origin/main` з AGENTS.md) → _adopt: лише предок origin/main, не з failed, раз на SHA, CI
     зелений → smoke (збій → відкат на current); pending → як ціль (код 1 після PENDING_ALERT_S); інакше код 1 без дій.
     Розблокування людиною (rollback_abandoned, head_not_verified): повернути живу теку на перевірений SHA
     (`git switch --detach $(cat <state>/current)`), прибрати <state>/activating — наступний такт продовжить з main.
  5. Тиша, що триває, — код 1 (юніт failed; OnFailure= — окремим PR, plainbud-alert@): ERRORS_TO_ALERT тактів поспіль зі збоєм
     (fetch, gh без токена) або той самий SHA «pending» довше PENDING_ALERT_S (REQUIRED живої копії відстав).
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
# Перевірки ЖИВОГО сайту за розкладом (не коду): GitHub чіпляє їхній run до HEAD main. Сайт лежить → червоний probe на SHA
# виправлення → ворота «red» → виправлення ніколи не викотиться, сайт лежить далі (аудит 18.12). Стан коду вони не описують.
MONITORS = frozenset({'Public /api/health and home page answer'})
# Зелене зараховується лише від GitHub Actions: check-run з тим самим ім'ям може створити будь-який GitHub App із checks:write
# на цьому репо (аудит 18.12). Червоне — від будь-кого (fail-closed: підроблена відмова лише зупиняє викатку, не пропускає код).
ACTIONS_APP = 'github-actions'
# Походження SHA: кожен коміт main, що викочується, — злиття, створене самим GitHub (committer web-flow, підпис GitHub valid;
# 25/25 комітів main першого батька на 18.12). Прямий push повз PR (викрадений токен, обхід ruleset) такого підпису не має.
PROVENANCE = 'GitHub merge provenance (committer web-flow, signature valid)'
HEALTH_WAIT_S = 45
# Ops-аудит 18.12: збої, що досі давали код 0 щотакту (протухлий токен gh, мережа) і «pending» без кінця (ім'я
# обов'язкової перевірки змінилось, а REQUIRED береться з живої, старої копії) — тепер, якщо тривають, код 1
# (юніт failed). Короткий збій мережі (< ERRORS_TO_ALERT тактів) — тиша.
ERRORS_TO_ALERT = 6                                          # 6 × 5 хв
PENDING_ALERT_S = 6 * 3600                                   # повний CI main разом із 1800-с прогоном — < 1 год
ROLLBACK_ATTEMPTS = 3                                        # далі не перезапускати живий сайт щотакту (рецензія PR 288, Н4)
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
    """check-runs → 'green' | 'pending' | 'red'. Немає якоїсь обов'язкової за іменем — 'pending' (CI ще не дійшов).
    Проби живого сайту (MONITORS) не рахуються: вони про сайт, що працює зараз, а не про цей SHA."""
    runs = [r for r in runs if r.get('name') not in MONITORS]
    if any(r.get('status') != 'completed' for r in runs):
        return 'pending'
    if not all(r.get('conclusion') in OK for r in runs):
        return 'red'
    return 'green' if REQUIRED <= {r.get('name') for r in runs if r.get('app') == ACTIONS_APP} else 'pending'


def check_runs(sha):
    """check-runs SHA (з застосунком-автором) + перевірка походження самого SHA як ще один run: не злиття GitHub → 'failure'."""
    # Усі сторінки: проба живого сайту додає ~4 runs/год до HEAD main — за ~21 год без викатки обов'язкові перевірки
    # випадали з першої сотні, ворота назавжди «pending» (рецензія PR 295). Один об'єкт JSON на рядок.
    out = run(['gh', 'api', '--paginate', f'repos/{REPO}/commits/{sha}/check-runs?per_page=100',
               '--jq', '.check_runs[]|{status, conclusion, name, app: .app.slug}'], timeout=60)
    if out.returncode:
        raise RuntimeError(f'gh api: {out.stderr.strip()[:200]}')
    meta = run(['gh', 'api', f'repos/{REPO}/commits/{sha}', '--jq',
                '[.sha, (.committer.login // ""), (.commit.verification.verified|tostring), (.commit.verification.reason // "")]'
                ' | @tsv'], timeout=60)
    if meta.returncode:
        raise RuntimeError(f'gh api: {meta.stderr.strip()[:200]}')
    got = meta.stdout.strip().split('\t')
    signed = len(got) == 4 and got[0] == sha and got[1:] == ['web-flow', 'true', 'valid']
    # web-flow підписує й коміти з вебредактора, Contents API, createCommitOnBranch (рецензія PR 295, раунд 3) — тож
    # ще й PR у main, чий merge_commit_sha — саме цей SHA: ознака злиття PR, а не будь-якого коміту від імені GitHub.
    pulls = run(['gh', 'api', f'repos/{REPO}/commits/{sha}/pulls', '--jq',
                 '.[] | {merge_commit_sha, merged_at, base: .base.ref}'], timeout=60)
    if pulls.returncode:
        raise RuntimeError(f'gh api: {pulls.stderr.strip()[:200]}')
    merged_by_github = signed and _is_pr_merge(sha, pulls.stdout)
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()] + [{'status': 'completed', 'conclusion': 'success' if merged_by_github else 'failure',
                                      'name': PROVENANCE, 'app': 'local'}]


def _is_pr_merge(sha, lines):
    """Рядки gh (один PR на рядок) містять PR у main, злитий саме цим SHA. Предикат — у Python, щоб кожна його умова
    була під тестом (рецензія PR 295, раунд 4: фільтр jq тести не виконували)."""
    for line in lines.splitlines():
        try:
            pr = json.loads(line)
        except ValueError:
            return False                                     # нерозбірна відповідь — не доказ
        if (isinstance(pr, dict) and pr.get('merge_commit_sha') == sha and pr.get('merged_at')
                and pr.get('base') == 'main'):
            return True
    return False


def _provenance_failed(runs):
    return any(r.get('name') == PROVENANCE and r.get('app') == 'local' and r.get('conclusion') not in OK for r in runs)


PROVEN_KEEP = 2000                                            # доведені SHA — незмінний факт; останні 2000 (~2 місяці злиттів)


def _unproven(checkout, state, frm, target, runs_of, dry_run=False):
    """Перший коміт першого батька з frm..target, крім самої цілі (її перевіряє виклик), який не є злиттям PR від GitHub;
    None — усі є. Лише верхівки мало: прямий push C під чесним злиттям M їхав би разом з M (рецензія PR 295, раунд 2).
    Доведені SHA кешуються в state/proven: після довгої перерви такт не перевіряє ті самі сотні комітів щоразу, а
    перерваний за тайм-аутом такт не втрачає зробленого (рецензія PR 295, раунд 3)."""
    out = run(['git', 'rev-list', '--first-parent', f'{frm}..{target}'], cwd=checkout)
    if out.returncode:
        return target                                        # діапазон не порахувати — не викочувати (fail-closed)
    cache = Path(state) / 'proven'
    known = set(cache.read_text(encoding='utf-8').split()) if cache.exists() else set()
    for sha in reversed(out.stdout.split()):                 # від найстаршого: кеш росте в порядку історії
        if sha == target or sha in known:
            continue
        if _provenance_failed(runs_of(sha)):
            return sha
        if not dry_run:
            with open(cache, 'a', encoding='utf-8') as f:
                f.write(sha + '\n')
            known.add(sha)
    if not dry_run and len(known) > 2 * PROVEN_KEEP:
        _write_atomic(cache, '\n'.join(cache.read_text(encoding='utf-8').split()[-PROVEN_KEEP:]) + '\n')
    return None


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


def _write_atomic(path, text):
    """tmp → fsync → rename → fsync теки: після втрати живлення файл або старий, або новий, і rename не губиться."""
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read(path):
    try:
        return path.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        return ''


def _activate_safely(activate_fn, checkout, sha):
    """Виняток посеред активації (TimeoutExpired від smoke, OSError) — це збій активації, а не «такт без події»:
    раніше main ловив його з кодом 0, HEAD лишався на неперевіреному SHA, і наступний такт бачив target == head."""
    try:
        return activate_fn(checkout, sha)
    except Exception as e:  # noqa: BLE001
        return False, f'{type(e).__name__}: {e}'[:200]


def _marker(state, to, frm, phase, attempts=0):
    _write_atomic(state / 'activating', json.dumps({'to': to, 'from': frm, 'phase': phase, 'attempts': attempts}) + '\n')


def _try_write(fn, *a):
    """Запис стану, що не має права зупинити відкат (Н3: ENOSPC на failed лишав маркер у фазі activate — і поганий
    SHA викочувався щотакту). Повертає назву помилки або ''."""
    try:
        fn(*a)
        return ''
    except OSError as e:
        return type(e).__name__


def _load_marker(state, head):
    """(маркер, пошкоджений?). Пошкоджений (обрізаний запис, чужий формат) — невідомо, що крутиться: лише відкат HEAD
    на перевірений current, ніколи не активація невідомого."""
    try:
        m = json.loads((state / 'activating').read_text(encoding='utf-8'))
        if (not isinstance(m, dict) or not isinstance(m.get('to'), str) or not m['to']
                or not isinstance(m.get('from', ''), str) or m.get('phase') not in ('activate', 'rollback')):
            raise ValueError('marker')
        attempts = m.get('attempts', 0)
        if not isinstance(attempts, int):
            raise ValueError('marker')
        return {'to': m['to'], 'from': m.get('from', ''), 'phase': m['phase'], 'attempts': attempts}, False
    except (OSError, ValueError):
        return {'to': head, 'from': _read(state / 'current'), 'phase': 'rollback', 'attempts': 0}, True


def _rollback(checkout, state, to, frm, activate_fn, detail, suffix='', attempts=0):
    """Спершу фаза «rollback» у маркері, потім failed — такт, убитий посеред відкату, далі лише відкочує (Д1); збій
    запису стану відкату не зупиняє (Н3). Відкат не вдався — маркер лишається, наступні такти повторюють ЛИШЕ відкат з
    кодом 1, але не більше ROLLBACK_ATTEMPTS разів (Н4): далі — код 1 без перезапусків, рішення за людиною.
    Сторож живлення CRM зупинив сайт — сайт не піднімати (Н5): маркер лишається, такт після сторожа продовжить."""
    guard = GUARD.exists()                                 # спроба під сторожем не витрачається (без перезапуску)
    errs = [e for e in (_try_write(_marker, state, to, frm, 'rollback', attempts + (0 if guard else 1)),
                        _try_write(_write_atomic, state / 'failed', to + '\n')) if e]
    if guard:
        return 0, {'event': 'rollback_deferred_power_guard', 'to': to, 'from': frm}
    if frm:
        back, back_detail = _activate_safely(activate_fn, checkout, frm)
    else:
        back, back_detail = False, 'немає перевіреного SHA для відкату'
    if back:
        (state / 'activating').unlink(missing_ok=True)
    rec = {'event': ('rolled_back' if back else 'rollback_failed') + suffix, 'to': to, 'from': frm,
           'detail': detail, 'rollback': back_detail, 'attempt': attempts + 1}
    if errs:
        rec['state_write'] = errs
    return 1, rec


def _activate_target(checkout, state, to, frm, activate_fn, suffix=''):
    ok, detail = _activate_safely(activate_fn, checkout, to)
    if not ok and GUARD.exists():
        # Н5: сторож живлення зупинив сайт посеред перевірки — це не вирок SHA; маркер (фаза activate) лишається,
        # перший такт після сторожа повторить активацію.
        return 0, {'event': 'activation_deferred_power_guard', 'to': to, 'from': frm}
    if not ok:
        return _rollback(checkout, state, to, frm, activate_fn, detail, suffix)
    try:
        _write_atomic(state / 'current', to + '\n')
    except OSError as e:
        # ENOSPC тощо (Д5): маркер геть, щоб наступний такт не перезапускав сайт щоразу; HEAD ≠ current → код 1.
        (state / 'activating').unlink(missing_ok=True)
        return 1, {'event': 'state_write_failed', 'to': to, 'from': frm, 'detail': f'{type(e).__name__}'}
    (state / 'activating').unlink(missing_ok=True)
    return 0, {'event': 'deployed' + suffix, 'to': to, 'from': frm, 'detail': detail}


def _bump_errors(state):
    try:
        n = int(_read(state / 'errors') or 0) + 1
    except ValueError:
        n = ERRORS_TO_ALERT
    (state / 'errors').write_text(f'{n}\n')
    return n


def _pending(state, target, now, dry_run):
    """pending того самого SHA довше PENDING_ALERT_S → код 1 (запис — раз на SHA). Відлік скидається зміною SHA і
    будь-яким не-pending вердиктом (червоний → перезапуск CI наступного дня — не тривога, Д3)."""
    if dry_run:
        return 0, None
    mark = state / 'pending'
    try:
        sha, since, told = (mark.read_text().split() + ['', '', ''])[:3]
        since = float(since)
    except (OSError, ValueError):
        sha, since, told = '', 0.0, ''
    if sha != target:
        _write_atomic(mark, f'{target} {now} -\n')
        return 0, None
    if now - since <= PENDING_ALERT_S:
        return 0, None
    if told == 'told':
        return 1, None                                       # юніт лишається failed, доки стоїть (тривога глушить повтори сама)
    _write_atomic(mark, f'{target} {since} told\n')
    return 1, {'event': 'gate_stuck_pending', 'to': target, 'hours': round((now - since) / 3600, 1)}


def _not_verified(state, head, current, why, dry_run):
    if _read(state / 'unverified') == head:
        return 1, None
    if not dry_run:
        _try_write(_write_atomic, state / 'unverified', head + '\n')
    return 1, {'event': 'head_not_verified', 'head': head, 'current': current, 'why': why}


def _adopt(checkout, state, head, current, runs_of, activate_fn, now, dry_run):
    """HEAD ≠ current без маркера. Легітимний шлях — ручний `git switch --detach origin/main` з AGENTS.md (рецензія
    PR 288, Н2): такий HEAD перевірити (smoke; збій → відкат на current) і прийняти. Решта — код 1 без дій:
      HEAD не предок origin/main (гілка PR у живій теці, як 15.12 — Т3); HEAD уже відкочувався (failed — Т4);
      прийняття цього SHA вже пробували (раз на SHA: ENOSPC на current не крутить перезапуски — Т1); CI червоний.
    pending — як для цілі: тривога, якщо довше PENDING_ALERT_S (Т2)."""
    if run(['git', 'merge-base', '--is-ancestor', head, 'origin/main'], cwd=checkout).returncode != 0:
        return _not_verified(state, head, current, 'HEAD не з main', dry_run)
    if _read(state / 'failed') == head:
        return _not_verified(state, head, current, 'цей SHA уже відкочено', dry_run)
    if _read(state / 'adopted') == head:
        return _not_verified(state, head, current, 'прийняття цього SHA вже пробували', dry_run)
    runs = runs_of(head)
    verdict = gate(runs)
    if verdict == 'pending':
        return _pending(state, head, now, dry_run)
    if verdict != 'green':
        return _not_verified(state, head, current, 'CI HEAD червоний', dry_run)
    if _provenance_failed(runs) or _unproven(checkout, state, current, head, runs_of, dry_run):
        return _not_verified(state, head, current, 'коміт не від злиття GitHub', dry_run)
    if dry_run:
        return 0, {'event': 'would_adopt', 'head': head, 'current': current}
    _write_atomic(state / 'adopted', head + '\n')            # до активації: збій запису → жодного перезапуску
    _marker(state, head, current, 'activate')
    return _activate_target(checkout, state, head, current, activate_fn, '_adopted_head')


def step(checkout, state, dry_run=False, runs_of=check_runs, activate_fn=activate, now=None):
    """Один такт. Повертає (код, запис журналу або None, якщо нічого не сталося).

    Інваріант між тактами: немає маркера activating → HEAD живої копії = current (останній SHA, що пройшов smoke).
    Порушено (відкат не вдався й маркер прибрано вручну, ручний checkout, ENOSPC на записі current) → код 1 і жодної дії,
    доки людина не поверне HEAD на current або не запише перевірений SHA у current."""
    if GUARD.exists():
        return 0, None
    now = time.time() if now is None else now
    head = run(['git', 'rev-parse', 'HEAD'], cwd=checkout).stdout.strip()
    if (state / 'activating').exists():
        # Ops-аудит 18.12: такт убито до вердикту (TimeoutStartSec, живлення, OOM) — раніше наступний такт бачив
        # target == head і вважав неперевірений SHA викаченим.
        if dry_run:
            return 0, {'event': 'would_recover', 'marker': _read(state / 'activating')[:200]}
        m, corrupt = _load_marker(state, head)
        if corrupt and m['to'] == m['from']:
            (state / 'activating').unlink(missing_ok=True)   # HEAD уже на перевіреному — нічого відкочувати
            return 0, {'event': 'marker_cleared', 'head': head}
        if m['phase'] == 'activate':
            if m['attempts'] >= 1:
                # Рецензія PR 288 (раунд 4): активацію вже раз перервано й повторено — і знову перервано (кожна довша за
                # TimeoutStartSec). Третьої не буде: відкат на from, а не restart неперевіреного SHA щотакту.
                return _rollback(checkout, state, m['to'], m['from'], activate_fn,
                                 'активацію перервано двічі', '_after_interrupt')
            _marker(state, m['to'], m['from'], 'activate', m['attempts'] + 1)
            return _activate_target(checkout, state, m['to'], m['from'], activate_fn, '_after_interrupt')
        if m['attempts'] >= ROLLBACK_ATTEMPTS:
            if _read(state / 'abandoned') == m['to']:
                return 1, None
            _try_write(_write_atomic, state / 'abandoned', m['to'] + '\n')
            return 1, {'event': 'rollback_abandoned', 'to': m['to'], 'from': m['from'], 'attempts': m['attempts']}
        return _rollback(checkout, state, m['to'], m['from'], activate_fn,
                         'маркер пошкоджено' if corrupt else 'перерваний відкат', '_after_interrupt', m['attempts'])
    fetch = run(['git', 'fetch', '-q', 'origin', 'main'], cwd=checkout, timeout=90)
    if fetch.returncode:
        n = _bump_errors(state) if not dry_run else 1        # тривала мережева аварія — теж тривога (Д4)
        return (1 if n >= ERRORS_TO_ALERT else 0), {'event': 'fetch_failed', 'detail': fetch.stderr.strip()[:200],
                                                    'consecutive': n}
    current = _read(state / 'current')
    if current and head != current:
        return _adopt(checkout, state, head, current, runs_of, activate_fn, now, dry_run)
    (state / 'unverified').unlink(missing_ok=True)
    target = run(['git', 'rev-parse', 'origin/main'], cwd=checkout).stdout.strip()
    if not target or target == head:
        return 0, None
    failed = state / 'failed'
    if failed.exists() and failed.read_text().strip() == target:
        return 0, None                                       # уже відкочений SHA не повторюємо, доки main не зрушить
    runs = runs_of(target)
    verdict = gate(runs)
    if verdict == 'pending':
        return _pending(state, target, now, dry_run)
    (state / 'pending').unlink(missing_ok=True)
    last = (state / 'blocked').read_text().strip() if (state / 'blocked').exists() else ''
    if last == target and verdict == 'red':
        return 0, None                                       # про той самий червоний SHA — один запис, не щотакту
    # Діапазон рахується лише для зеленої цілі: червону й так не викочуємо (і не витрачаємо 2N запитів щотакту).
    bad = target if _provenance_failed(runs) else None if verdict == 'red' else \
        _unproven(checkout, state, head, target, runs_of, dry_run)
    if verdict == 'red' or bad:
        if last == target:
            return 0, None                                   # уже заблоковано й повідомлено
        if not dry_run:                                      # dry-run не з'їдає тривогу справжнього такту (рецензія PR 295)
            (state / 'blocked').write_text(target + '\n')
        if bad:
            # у main є коміт, якого не створило злиття GitHub — інцидент безпеки, а не червоний CI: юніт failed → тривога
            return 1, {'event': 'provenance_failed', 'to': target, 'from': head, 'commit': bad}
        return 0, {'event': 'blocked_red_ci', 'to': target, 'from': head}
    if dry_run:
        return 0, {'event': 'would_deploy', 'to': target, 'from': head}
    frm = current or head                                    # відкат — на перевірений SHA, не на будь-який HEAD (Д2)
    _marker(state, target, frm, 'activate')
    return _activate_target(checkout, state, target, frm, activate_fn)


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
            if not (rec and rec.get('event') == 'fetch_failed'):
                (state / 'errors').unlink(missing_ok=True)   # Н1: скидає лише такт без жодного збою, не сам fetch
        except Exception as e:  # noqa: BLE001 — такт не падає назавжди; наступний повторить
            try:
                n = _bump_errors(state)
            except OSError:
                n = ERRORS_TO_ALERT
            code = 1 if n >= ERRORS_TO_ALERT else 0
            rec = {'event': 'error', 'detail': f'{type(e).__name__}: {e}'[:300], 'consecutive': n}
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
