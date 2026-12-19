"""SBOM інструментів (NIST SP 800-218 PS.3): docs/sbom.cdx.json — точно те, що tools/sbom.py виводить із закріплених
файлів залежностей. Умова спростування: залежність змінено без оновлення SBOM; компонент без версії чи хешу;
компонент позначено як рантайм (рантайм сервера — лише stdlib)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_sbom_matches_the_pinned_inputs_exactly():
    r = subprocess.run([sys.executable, 'tools/sbom.py', '--check'], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout


def test_every_component_is_versioned_and_hashed_and_none_ships_at_runtime():
    assert (ROOT / 'docs' / 'sbom.cdx.json').exists(), 'SBOM відсутній у репозиторії'
    bom = json.loads((ROOT / 'docs' / 'sbom.cdx.json').read_text(encoding='utf-8'))
    comps = bom['components']
    assert bom['bomFormat'] == 'CycloneDX' and len(comps) > 100, len(comps)
    assert [c['name'] for c in comps if not c['version'] or not c['hashes']] == []
    assert {c['scope'] for c in comps} == {'excluded'}                      # інструменти, не рантайм


def test_check_catches_a_drifted_sbom(tmp_path):
    """Змінена версія залежності → інший SBOM (генератор справді читає закріплені файли, а не кешує)."""
    assert (ROOT / 'tools' / 'sbom.py').exists(), 'генератора SBOM немає'
    import importlib.util
    import shutil
    spec = importlib.util.spec_from_file_location('sbom', ROOT / 'tools' / 'sbom.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    for rel in (*m.PY, m.NPM):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    m.ROOT = tmp_path
    same = m.render()
    req = tmp_path / 'requirements.txt'
    req.write_text(req.read_text(encoding='utf-8').replace('pytest-xdist==3.9.0', 'pytest-xdist==3.9.1'), encoding='utf-8')
    drifted = m.render()
    assert same == (ROOT / 'docs' / 'sbom.cdx.json').read_text(encoding='utf-8')
    assert drifted != same and 'pkg:pypi/pytest-xdist@3.9.1' in drifted
