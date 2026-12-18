"""tools/set_domain.py: домен — однією командою; туди й назад без сліду; будь-який збій повертає config як був."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'set_domain.py'


def _tree(tmp_path):
    assert TOOL.is_file(), 'немає tools/set_domain.py'
    tree = tmp_path / 'tree'
    for d in ('config', 'data', 'content', 'tools', 'server'):
        shutil.copytree(ROOT / d, tree / d, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(ROOT / 'web', tree / 'web', ignore=shutil.ignore_patterns('media', 'fonts', 'vendor'))
    for heavy in ('media', 'fonts', 'vendor'):                       # 100+ МБ кадрів — посиланням, генератори їх лише читають
        if (ROOT / 'web' / heavy).exists():
            (tree / 'web' / heavy).symlink_to(ROOT / 'web' / heavy)
    return tree


def _snapshot(tree):
    return {p.relative_to(tree).as_posix(): p.read_bytes() for p in sorted(tree.rglob('*'))
            if p.is_file() and not p.is_symlink() and 'media' not in p.parts and '__pycache__' not in p.parts}


def _run(tree, *args):
    return subprocess.run([sys.executable, '-s', 'tools/set_domain.py', *args], cwd=tree, capture_output=True, text=True)


def test_one_command_sets_the_domain_everywhere_and_clear_leaves_no_trace(tmp_path):
    tree = _tree(tmp_path)
    before = _snapshot(tree)
    run = _run(tree, 'https://plainbud.example')
    assert run.returncode == 0, run.stderr
    assert json.loads((tree / 'config/business.json').read_text(encoding='utf-8'))['url'] == 'https://plainbud.example'
    for page, loc in (('web/index.html', '/'), ('web/ukryttia/index.html', '/ukryttia/'),
                      ('web/oblast/kharkivska/index.html', '/oblast/kharkivska/')):
        assert f'<link rel="canonical" href="https://plainbud.example{loc}">' in (tree / page).read_text(encoding='utf-8'), page
    assert (tree / 'web/sitemap.xml').is_file()
    assert _run(tree, '--clear').returncode == 0
    assert _snapshot(tree) == before


def test_a_bad_url_changes_nothing(tmp_path):
    tree = _tree(tmp_path)
    before = _snapshot(tree)
    for bad in ('http://plainbud.example', 'plainbud.example', 'https://plainbud.example/path', 'https://com.ua',
                'https://plainbud.com.ua:443', 'https://..ua'):
        run = _run(tree, bad)
        assert run.returncode == 1 and 'url' in run.stderr, bad
    assert _snapshot(tree) == before


def test_a_failing_generator_rolls_the_config_back(tmp_path):
    tree = _tree(tmp_path)
    regions = tree / 'data/regions.json'
    data = json.loads(regions.read_text(encoding='utf-8'))
    data['regions'][0]['slug'] = 'BAD'                                  # regions_build відмовить (slug лише [a-z])
    regions.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    before = _snapshot(tree)
    run = _run(tree, 'https://plainbud.example')
    assert run.returncode == 1 and 'url повернуто' in run.stderr
    assert _snapshot(tree) == before                                    # і config, і похідні файли — як були
