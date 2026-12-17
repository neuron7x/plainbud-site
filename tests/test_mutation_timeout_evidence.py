"""tools/mutation_run.py: TIMEOUT оракула мусить нести доказ. CI #269 (17.12): M-GZIP-level-6 — 240 с, evidence "",
локально той самий мутант гине за 0,4 с — причину не видно. Тепер оракул під faulthandler_timeout вивантажує стеки
до тайм-ауту, а хвіст виводу зберігається в журналі."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import mutation_run  # noqa: E402


def test_a_hanging_oracle_leaves_its_stack_as_evidence(tmp_path):
    (tmp_path / 'test_hang.py').write_text('import time\n\ndef test_hang():\n    time.sleep(60)\n', encoding='utf-8')
    # 12 с, а не 5: дамп faulthandler — через 1 с від старту ТЕСТУ, а запуск pytest під паралельним навантаженням
    # забирав > 4 с — процес вбивався до дампу (повний локальний прогін -n 2, 17.12.2026); окремо тест був зелений.
    code, tail = mutation_run.run_oracle(tmp_path, ['test_hang.py::test_hang'], timeout=12)
    assert code == 'TIMEOUT'
    assert tail.startswith('Timeout ('), tail[:300]                             # дамп faulthandler, не порожній рядок
    assert 'test_hang.py", line 4 in test_hang' in tail, tail[:600]              # рядок, де висить оракул


def test_project_frames_survive_a_deep_library_stack(tmp_path):
    """CI main 5f0d4dd: стек difflib був такий глибокий, що 3000 символів дампу не дійшли до кадру тесту. Глибина 40 —
    у межах faulthandler (друкує не більше 100 кадрів; глибший стек обрізає сам, кадр тесту тоді недосяжний)."""
    tests = tmp_path / 'tests'
    tests.mkdir()
    (tests / 'test_deep.py').write_text('import time\n\ndef deep(n):\n    return deep(n - 1) if n else time.sleep(60)\n\n'
                                        'def test_deep():\n    deep(40)\n', encoding='utf-8')
    code, tail = mutation_run.run_oracle(tmp_path, ['tests/test_deep.py::test_deep'], timeout=12)   # див. вище
    assert code == 'TIMEOUT' and 'test_deep.py", line 7 in test_deep' in tail, tail[-800:]
