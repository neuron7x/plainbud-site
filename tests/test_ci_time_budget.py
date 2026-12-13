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


def test_mobile_lab_runs_in_its_own_job_beside_the_gate_with_the_same_command_and_artifact():
    """Аудит CI 13.12: проба LCP/CLS ішла після make gate у release-gate — +3,3 хв критичного шляху. Вона бере лише web/
    через server/app.py, тому окрема job без needs. Артефакт мусить лишитися тим, що збирач доказу бере за префіксом."""
    import sys
    sys.path.insert(0, str(WORKFLOW.parents[2]))
    from tools.evidence_collect import ARTIFACT_PREFIX
    text = WORKFLOW.read_text(encoding='utf-8')
    assert re.search(r'(?m)^  mobile-lab:$', text), 'проба LCP/CLS не винесена в окрему job'
    lab, gate = job_block(text, 'mobile-lab'), job_block(text, 'release-gate')
    assert not re.search(r'(?m)^    (needs|if):', lab), 'mobile-lab знову чекає чогось і подовжує критичний шлях'
    assert 'perf_probe' not in gate, 'проба лишилась у послідовному release-gate'
    assert ("python tools/perf_probe.py --url http://127.0.0.1:4180/ --runs 3 --media-network \\\n"
            "            --out artifacts/perf/dual-theme-mobile.json") in lab
    workflow, prefix = ARTIFACT_PREFIX['mobile']
    assert workflow == 'full' and f'name: {prefix}${{{{ github.run_id }}}}-${{{{ github.run_attempt }}}}' in lab
    assert 'path: artifacts/perf/dual-theme-mobile.json\n          if-no-files-found: error' in lab
    assert 'ref: ${{ github.event.pull_request.head.sha || github.sha }}' in lab
    assert 'test "$(git rev-parse HEAD)" = "$PBT_HEAD_SHA"' in lab
    assert re.search(r'(?m)^    timeout-minutes: \d+$', lab)
    assert re.search(r'(?m)^    name: Native contracts → full gate → offline bundles / lab metrics$', gate)


def test_a_failed_mobile_lab_still_blocks_the_merge_through_a_required_check():
    """mobile-lab не в ruleset. Обов'язковий храповик мусить чекати її й червоніти, а не пропускатись: пропущена через
    упалу needs обов'язкова перевірка для ruleset читається як зелена."""
    text = WORKFLOW.read_text(encoding='utf-8')
    ratchet = job_block(text, 'junit-ratchet')
    needs = re.search(r'(?m)^    needs: \[([^\]]*)\]$', ratchet)
    assert needs and 'mobile-lab' in [n.strip() for n in needs.group(1).split(',')], 'храповик не чекає mobile-lab'
    assert re.search(r"(?m)^    if: github\.event_name == 'pull_request' && !cancelled\(\)$", ratchet)
    assert ('PBT_NEEDS: ${{ needs.baseline-control.result }} ${{ needs.release-gate.result }} '
            '${{ needs.mobile-lab.result }}') in ratchet
    first = re.search(r'(?m)^      - name: .*\n        run: (.*)$', ratchet)
    assert first and first.group(1) == "test \"$PBT_NEEDS\" = 'success success success'"
