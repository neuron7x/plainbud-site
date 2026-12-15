#!/usr/bin/env python3
"""Передпольотний гейт: детерміновані СТАТИЧНІ інваріанти, що ловились лише в CI через ~20 хв (не тести — їх судить
CI). Першопринцип: фальсифікуй локально за секунди, не довіряй наосліп. Fail-closed: будь-яка вада → вихід 1.

Класи дрейфу зі змін 15.12, кожен коштував окремого циклу CI:
  * git diff --check (пробіли в кінці рядків, порожні рядки в кінці файлу — ворота negative control у CI);
  * синтаксис: py_compile змінених .py, node --check змінених .js/.mjs/.cjs, YAML робочих процесів, JSON config/*;
  * перейменований/прибраний test_* у tests/**  ⇒ стара назва НЕ лишилась у assurance/threat-model.json
    і прописана в config/test-removals.json (інакше храповик JUnit і модель загроз червоніють у CI);
  * каталог мутантів канонічний і кожен find застосовний (tools/mutant_new.py check);
  * інвентар DOM-стоків не застарів (tools/dom_sinks.py) і docs/MAP.md називає кожен файл перелічених тек;
  * версії ресурсів за вмістом (tools/asset_version.py --check);
  * bandit (tools/sast_gate.py).

  python3 tools/preflight.py [--base origin/main]
"""
import argparse
import ast
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip() or Path(__file__).resolve().parent.parent)
THREAT = ROOT / 'assurance' / 'threat-model.json'
REMOVALS = ROOT / 'config' / 'test-removals.json'


def git(*a):
    return subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True).stdout


def changed(base):
    return [p for p in git('diff', '--name-only', '--diff-filter=ACMR', base, 'HEAD').split() if (ROOT / p).exists()]


def show(rev, path):
    p = subprocess.run(['git', 'show', f'{rev}:{path}'], cwd=ROOT, capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else None


def test_funcs(src):
    """{назва test_*} верхнього рівня й у класах Test* — для виявлення перейменувань."""
    out = set()
    try:
        tree = ast.parse(src or '')
    except SyntaxError:
        return out
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test'):
            out.add(n.name)
        elif isinstance(n, ast.ClassDef):
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith('test'):
                    out.add(m.name)
    return out


MAP_LISTED = ('server/*.py', 'web/*.html', 'web/karta/*.html', 'web/js/*', 'ops/*.py', 'ops/*.sh', 'ops/*.md', 'ops/deploy/*',
              'ops/geo/*', 'tools/*.py', 'tools/ci/*', 'docs/*.md', 'docs/geo/*.md', 'docs/design/*.md', 'docs/drafts/*.md')


def map_unnamed():
    """Файли перелічених тек, яких немає в docs/MAP.md (той самий двобічний інваріант, що tests/test_agent_map.py)."""
    mp = ROOT / 'docs' / 'MAP.md'
    if not mp.is_file():
        return []
    doc = mp.read_text(encoding='utf-8')
    files = sorted({p.relative_to(ROOT).as_posix() for glob in MAP_LISTED for p in ROOT.glob(glob) if p.is_file()})
    out = [f for f in files if f'`{f}`' not in doc]
    for wf in sorted((ROOT / '.github' / 'workflows').glob('*.yml')):
        if f'`{wf.name}`' not in doc:
            out.append(f'.github/workflows/{wf.name}')
    return out


def run(cmd, label):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    tail = (p.stdout + p.stderr).strip().splitlines()
    return p.returncode == 0, label, (tail[-1] if tail else '')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', default='origin/main')
    a = ap.parse_args()
    base = git('merge-base', a.base, 'HEAD').strip() or a.base
    files = changed(base)
    faults, checks = [], []

    # git diff --check: кінцеві пробіли й зайві порожні рядки в кінці — ворота negative control у CI (двічі 15.12)
    ok, lab, tail = run(['git', 'diff', '--check', f'{base}...HEAD'], 'git diff --check')
    checks.append((ok, lab)); faults += [] if ok else [f'git diff --check: {tail}']

    py = [f for f in files if f.endswith('.py')]
    if py:
        ok, lab, tail = run([sys.executable, '-m', 'py_compile', *py], 'py_compile')
        checks.append((ok, lab)); faults += [] if ok else [f'py_compile: {tail}']
    for f in [f for f in files if f.endswith(('.js', '.mjs', '.cjs'))]:
        ok, lab, tail = run(['node', '--check', f], f'node --check {f}')
        checks.append((ok, lab)); faults += [] if ok else [f'{lab}: {tail}']
    for f in [f for f in files if f.endswith(('.yml', '.yaml'))]:
        try:
            import yaml
            yaml.safe_load((ROOT / f).read_text(encoding='utf-8')); checks.append((True, f'yaml {f}'))
        except Exception as e:  # noqa: BLE001
            faults.append(f'yaml {f}: {e}'); checks.append((False, f'yaml {f}'))
    for f in [f for f in files if f.endswith('.json') and f.startswith('config/')]:
        try:
            json.loads((ROOT / f).read_text(encoding='utf-8')); checks.append((True, f'json {f}'))
        except Exception as e:  # noqa: BLE001
            faults.append(f'json {f}: {e}'); checks.append((False, f'json {f}'))

    threat = THREAT.read_text(encoding='utf-8') if THREAT.is_file() else ''
    removed_ids = set()
    if REMOVALS.is_file():
        try:
            removed_ids = {e['id'].split('::')[-1] for e in json.loads(REMOVALS.read_text(encoding='utf-8')).get('entries', [])}
        except (json.JSONDecodeError, KeyError, TypeError):
            faults.append('config/test-removals.json не читається')
    for f in [f for f in files if re.search(r'(^|/)test_[^/]*\.py$', f)]:
        gone = test_funcs(show(base, f)) - test_funcs(show('HEAD', f))
        for name in sorted(gone):
            if name in threat:
                faults.append(f'перейменований тест {name} ще в assurance/threat-model.json — модель загроз почервоніє в CI')
            if name not in removed_ids:
                faults.append(f'прибраний/перейменований {name} без запису в config/test-removals.json — храповик JUnit почервоніє')
        checks.append((not gone or all(n in removed_ids and n not in threat for n in gone), f'перейменування в {f}'))

    for cmd, label in (([sys.executable, 'tools/mutant_new.py', 'check'], 'каталог мутантів'),
                       ([sys.executable, 'tools/asset_version.py', '--check'], 'версії ресурсів'),
                       ([sys.executable, 'tools/dom_sinks.py', '--root', '.'], 'інвентар DOM-стоків'),
                       ([sys.executable, 'tools/sast_gate.py', '--out', '/dev/null'], 'bandit')):
        ok, lab, tail = run(cmd, label)
        checks.append((ok, lab)); faults += [] if ok else [f'{label}: {tail}']

    # Повнота docs/MAP.md: кожен файл перелічених тек названий у карті (той самий інваріант, що tests/test_agent_map.py).
    unnamed = map_unnamed()
    checks.append((not unnamed, 'повнота docs/MAP.md'))
    faults += [f'docs/MAP.md не називає {f} — test_agent_map почервоніє в CI' for f in unnamed]

    for ok, lab in checks:
        print(f"  {'OK ' if ok else 'ВАДА'} {lab}")
    if faults:
        print('\nПЕРЕДПОЛЬОТ ВІДХИЛЕНО:')
        for x in faults:
            print(' -', x)
        return 1
    print(f'\nпередпольот OK - {len(checks)} перевірок, змінених файлів {len(files)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
