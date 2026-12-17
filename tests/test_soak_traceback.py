"""tools/runtime_soak.py: неспійманий виняток у доказі — з текстом і file:line, а не лише типом (17.12: «uncaught_OSError»
у CI без місця — корінь не встановити, флейк не відрізнити від вади)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_uncaught_error_in_soak_evidence_carries_message_and_location(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('runtime_soak', ROOT / 'tools/runtime_soak.py')
    soak = importlib.util.module_from_spec(spec); spec.loader.exec_module(soak)

    def boom(*a, **k):
        raise OSError(98, 'Address already in use')
    monkeypatch.setattr(soak, 'exercise', boom)
    monkeypatch.delenv('PBT_HEAD_SHA', raising=False)       # у CI/мутаційній копії інший HEAD — інакше вихід 2 до exercise
    report = tmp_path / 'smoke.json'
    minimum = json.loads(soak.CONFIG.read_text())['smoke']['minimum_duration_s']
    assert soak.main(['--profile', 'smoke', '--duration-s', str(minimum), '--report', str(report)]) == 1
    ev = json.loads(report.read_text())
    assert ev['violations'] == ['uncaught_OSError']
    assert 'Address already in use' in ev.get('error', ''), ev
    assert any(t.startswith('test_soak_traceback.py:') and 'boom' in t for t in ev.get('traceback', [])), ev
