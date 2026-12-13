"""Обсяг витримки (tools/soak_scope.py, аудит CI 13.12 №2): повні 1800 с — коли PR чіпає те, що витримка міряє, і завжди
поза PR (push у main, ручний запуск); інакше smoke 8 с. Невідомий перелік змін — повна витримка (fail-closed)."""
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _scope():
    path = ROOT / 'tools' / 'soak_scope.py'
    assert path.exists(), 'tools/soak_scope.py відсутній'
    spec = importlib.util.spec_from_file_location('soak_scope', path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def test_full_soak_for_everything_the_soak_measures_and_outside_pull_requests():
    m = _scope()
    for path in ('server/app.py', 'server/domain.py', 'ops/backup.py', 'ops/statepath.py', 'tools/runtime_soak.py',
                 'config/runtime-soak-budgets.json', 'config/business.json', 'web/js/data.js', 'requirements.txt',
                 '.github/workflows/runtime-soak.yml'):
        assert m.scope('pull_request', ['web/css/site.css', path]) == 'soak', path
    for event in ('push', 'workflow_dispatch', 'schedule'):
        assert m.scope(event, ['web/css/site.css']) == 'soak', event          # main — завжди повна (evidence-closure)
    assert m.scope('pull_request', None) == 'soak'                           # переліку немає — повна


def test_a_pull_request_that_touches_only_pages_styles_or_docs_gets_the_short_profile():
    m = _scope()
    assert m.scope('pull_request', ['web/js/site.js', 'web/css/karta.css', 'docs/MAP.md', 'tests/test_site.py']) == 'smoke'
    assert m.scope('pull_request', ['web/js/serverish.js', 'docs/server/x.md']) == 'smoke'   # префікс — лише від кореня


def test_the_cli_writes_profile_and_duration_and_fails_closed_on_an_unknown_base(tmp_path):
    m = _scope()
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    env = tmp_path / 'env'
    assert m.main(['--event', 'pull_request', '--base', '0' * 40, '--head', head, '--github-env', str(env)]) == 0
    assert env.read_text() == 'SOAK_PROFILE=soak\nSOAK_DURATION=1800\n'          # база невідома — повна витримка
    env.unlink()
    assert m.main(['--event', 'pull_request', '--base', head, '--head', head, '--github-env', str(env)]) == 0
    assert env.read_text() == 'SOAK_PROFILE=smoke\nSOAK_DURATION=8\n'             # змін немає — короткий профіль
