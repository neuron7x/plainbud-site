#!/usr/bin/env python3
"""Обсяг витримки (.github/workflows/runtime-soak.yml): повні 1800 с — коли зміна чіпає те, що витримка міряє; інакше —
профіль smoke (8 с, той самий прилад і та сама перевірка доказу).

Аудит CI 13.12 (№2): 30-хвилинна витримка йшла на КОЖЕН PR і після паралельного гейта стала нижньою межею циклу злиття.
Витримка міряє процес сервера (server/), резервну копію (ops/backup.py), шлях до бази (ops/statepath.py), сам прилад і
його бюджети. PR, що змінює лише сторінки, стилі, скрипти браузера чи документи, процесу сервера не змінює.

Fail-closed:
- push у main, ручний запуск, розклад — завжди повні 1800 с (саме їх бере evidence-closure);
- не вдалося отримати перелік змін — повні 1800 с.

    soak_scope.py --event pull_request --base <sha> --head <sha> [--github-env <файл>]
"""
import argparse
import subprocess
import sys

FULL = ('server/', 'ops/backup.py', 'ops/statepath.py', 'tools/runtime_soak.py', 'tools/verify_soak_evidence.py',
        'tools/soak_scope.py', 'config/runtime-soak-budgets.json', 'config/business.json', 'web/js/data.js', 'requirements.txt',
        '.github/workflows/runtime-soak.yml')   # усе, що процес сервера читає під час витримки (app.py: CONFIG, каталог асистента)
PROFILES = {'soak': 1800, 'smoke': 8}


def scope(event, changed):
    """'soak' або 'smoke' за подією й переліком змінених шляхів (None — переліку немає)."""
    if event != 'pull_request' or changed is None:
        return 'soak'
    return 'soak' if any(path == p or path.startswith(p) for path in changed for p in FULL) else 'smoke'


def changed_paths(base, head, cwd=None):
    out = subprocess.run(['git', 'diff', '--name-only', base, head], cwd=cwd, capture_output=True, text=True, check=False)
    return None if out.returncode else [line for line in out.stdout.splitlines() if line]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--event', required=True)
    ap.add_argument('--base', default='')
    ap.add_argument('--head', default='HEAD')
    ap.add_argument('--github-env')
    a = ap.parse_args(argv)
    changed = changed_paths(a.base, a.head) if a.event == 'pull_request' and a.base else None
    profile = scope(a.event, changed)
    hits = sorted({path for path in (changed or []) for p in FULL if path == p or path.startswith(p)})
    print(f'soak scope: {profile} ({PROFILES[profile]} s); подія {a.event}; змін {"?" if changed is None else len(changed)}; '
          f'зачеплено вимірюване: {hits[:8]}')
    if a.github_env:
        with open(a.github_env, 'a', encoding='utf-8') as env:
            env.write(f'SOAK_PROFILE={profile}\nSOAK_DURATION={PROFILES[profile]}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
