"""Посилання специфікації на код — «шлях::символ», і символ мусить існувати там, куди вказує посилання."""
from pathlib import Path
import shutil
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import assurance_check as ac

ROOT = Path(__file__).resolve().parents[1]
MODULE = '''LIMIT = 3


class Handler:
    def version_matches(self):
        return True


def db():
    return None
'''


def _rejected(root, reference):
    try:
        ac.check_source_ref(root, reference)
    except ac.Rejected as exc:
        return str(exc)
    return None


def test_committed_specification_cites_only_existing_symbols():
    assert hasattr(ac, 'check_source_refs'), 'assurance_check не звіряє посилання специфікації на код'
    tasks = ac._load(ROOT, 'assurance/source/tasks.json')
    risks = ac._load(ROOT, 'assurance/source/risks.json')
    ledger = ac._load(ROOT, 'assurance/ledger.json')
    ac.check_source_refs(ROOT, tasks, risks, ledger)
    assert any('::' in r for t in tasks for r in t['source_paths'])


def test_checker_rejects_line_ranges_and_absent_symbols(tmp_path):
    assert hasattr(ac, 'check_source_ref'), 'assurance_check не звіряє посилання специфікації на код'
    (tmp_path / 'server').mkdir()
    (tmp_path / 'server/app.py').write_text(MODULE, encoding='utf-8')
    for present in ('server/app.py::Handler.version_matches', 'server/app.py::db', 'server/app.py::LIMIT', 'server/app.py'):
        assert _rejected(tmp_path, present) is None, present
    assert _rejected(tmp_path, 'server/app.py:5-6') == 'source_ref_line_range_server/app.py:5-6'
    assert _rejected(tmp_path, 'server/app.py::Handler.absent') == 'source_ref_absent_symbol_server/app.py::Handler.absent'
    assert _rejected(tmp_path, 'server/app.py::absent') == 'source_ref_absent_symbol_server/app.py::absent'
    assert _rejected(tmp_path, 'server/gone.py::db') == 'source_ref_absent_file_server/gone.py::db'


def test_schema_mode_fails_closed_when_cited_code_is_missing(tmp_path):
    assert hasattr(ac, 'cited_files'), 'assurance_check не звіряє посилання специфікації на код'
    for name in ('config', 'assurance'):
        shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns('evidence'))
    with pytest.raises(ac.Rejected, match='^source_ref_absent_file_'):
        ac.schema_check(tmp_path)
