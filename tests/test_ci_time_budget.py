"""Запас часу для повного гейта: тайм-аут job має перевищувати виміряну тривалість успішного прогону щонайменше в 1,5 раза.

12.12.2026: успішні прогони «Native contracts → full gate» тривали 35–38 хв при тайм-ауті 40 (запас ≈ 5 %), а прогін
48891190703 скасовано на 40-й хвилині після гейта 36 хв — червоне без жодного дефекту коду. Повільніший раннер не має
перетворюватись на червоне; дефект коду мусить. Тому межу задає вимір, а не звичка. Нові виміри — у --durations звіті гейта."""
from pathlib import Path
import re

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / '.github' / 'workflows' / 'pr-quality.yml'
MEASURED_MIN = {'release-gate': 38, 'baseline-control': 37}   # найдовші успішні прогони, 11–12.12.2026
HEADROOM = 1.5


def job_block(text, job):
    m = re.search(rf'(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [a-z][a-z0-9_-]*:\n|\Z)', text)
    assert m, job
    return m.group(1)


@pytest.mark.parametrize('job', sorted(MEASURED_MIN))
def test_full_gate_jobs_have_measured_headroom(job):
    block = job_block(WORKFLOW.read_text(encoding='utf-8'), job)
    timeout = int(re.search(r'(?m)^    timeout-minutes: (\d+)$', block).group(1))
    assert timeout >= HEADROOM * MEASURED_MIN[job], (job, timeout, MEASURED_MIN[job])


def test_release_gate_reports_the_slowest_tests_every_run():
    block = job_block(WORKFLOW.read_text(encoding='utf-8'), 'release-gate')
    assert re.search(r"(?m)^      PYTEST_ADDOPTS: '[^']*--durations=\d+[^']*'$", block)


def test_the_gate_runs_pytest_in_parallel_with_the_plugin_named_explicitly():
    """Аудит CI 13.12: 87 % гейта — браузерні тести, послідовно 31 хв; -n 4 на всьому наборі локально — 9 хв 14 с
    (2063 passed). CI вимикає автозавантаження плагінів, тож xdist мусить бути названо явно, а в замку — з хешами."""
    root = Path(__file__).resolve().parent.parent
    make = (root / 'Makefile').read_text(encoding='utf-8')
    workers = re.search(r'(?m)^PYTEST_WORKERS \?= (\d+)$', make)
    assert workers and int(workers.group(1)) >= 2, 'make test без паралельних воркерів'
    assert '-p xdist.plugin -n $(PYTEST_WORKERS) --dist loadfile' in make
    assert re.search(r'(?m)^\tPYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \$\(PY\) -m pytest -q -p no:cacheprovider \$\(PYTEST_PAR\)$', make)
    lock = (root / 'requirements.txt').read_text(encoding='utf-8')
    for pkg in ('pytest-xdist==', 'execnet=='):
        block = re.search(rf'(?m)^{re.escape(pkg)}\S+ \\\n((?:    --hash=sha256:[0-9a-f]{{64}}(?: \\)?\n)+)', lock)
        assert block, f'{pkg} без хешів у requirements.txt'
