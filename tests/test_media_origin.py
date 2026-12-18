"""Сховище кліпів на піддомені власного домену (server/media_origin.py, config/media.json) — крок до Cloudflare R2.

18.12.2026: умови Cloudflare забороняють роздавати відео через CDN безкоштовного плану; дозволено — з R2. Інваріанти:
  М1 origin = null → data.js і CSP байт у байт як були (жодної зміни до рішення власника);
  М2 заданий → бази кліпів origin/v/<хеш набору>/video|cine/, CSP media-src і img-src — рівно цей origin, більше нічого;
  М3 будь-який змінений байт медіа → новий хеш набору (кеш не віддасть старе); той самий вміст → той самий хеш;
  М4 fail-closed: не https, порт, шлях, облікові дані, чужий домен, origin без власного домену — відмова збірки й сервера."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _mo():
    sys.path.insert(0, str(ROOT / 'server'))
    try:
        import media_origin
    except ImportError:
        raise AssertionError('немає server/media_origin.py') from None
    return media_origin


def _tree(tmp_path, origin, url='https://plainbud.com.ua'):
    """Мінімальна копія: конфіги, дані, генератор і медіа (жорсткі посилання — без копіювання 100 МБ)."""
    root = tmp_path / 'r'
    for rel in ('config', 'content', 'data', 'tools', 'server'):
        shutil.copytree(ROOT / rel, root / rel, ignore=shutil.ignore_patterns('__pycache__', '*.db'))
    for d in ('video', 'cine'):
        (root / 'web/media' / d).mkdir(parents=True)
        for f in (ROOT / 'web/media' / d).iterdir():
            if f.is_file():
                (root / 'web/media' / d / f.name).hardlink_to(f)
    (root / 'web/js').mkdir(parents=True)
    biz = json.loads((root / 'config/business.json').read_text(encoding='utf-8'))
    biz['url'] = url
    (root / 'config/business.json').write_text(json.dumps(biz, ensure_ascii=False), encoding='utf-8')
    (root / 'config/media.json').write_text(json.dumps({'origin': origin}), encoding='utf-8')
    return root


def _data_build(root):
    return subprocess.run([sys.executable, 'tools/data_build.py', '--write'], cwd=root, capture_output=True, text=True, timeout=60)


def test_default_changes_nothing():
    """М1: у репозиторії origin = null — data.js збігається з генератором, а сторінка бере кліпи зі свого сервера."""
    mo = _mo()
    assert json.loads((ROOT / 'config/media.json').read_text(encoding='utf-8'))['origin'] is None
    assert mo.bases(ROOT) is None and mo.csp_sources(ROOT) == ''
    assert subprocess.run([sys.executable, 'tools/data_build.py', '--check'], cwd=ROOT, timeout=60).returncode == 0
    assert '"cine"' not in (ROOT / 'web/js/data.js').read_text(encoding='utf-8')


def test_configured_origin_versions_clip_bases_and_is_the_only_csp_addition(tmp_path):
    """М2."""
    mo = _mo()
    root = _tree(tmp_path, 'https://media.plainbud.com.ua')
    run = _data_build(root)
    assert run.returncode == 0, run.stderr
    text = (root / 'web/js/data.js').read_text(encoding='utf-8')
    page = json.loads(text[text.index('{'):text.rindex('}') + 1])
    h = mo.set_hash(root)
    assert page['video'] == f'https://media.plainbud.com.ua/v/{h}/video/'
    assert page['cine'] == f'https://media.plainbud.com.ua/v/{h}/cine/'
    assert mo.csp_sources(root) == ' https://media.plainbud.com.ua'


def test_any_changed_media_byte_changes_the_set_hash_and_same_content_does_not(tmp_path):
    """М3."""
    mo = _mo()
    root = _tree(tmp_path, None)
    h1, h2 = mo.set_hash(root), mo.set_hash(root)
    assert h1 == h2
    victim = sorted((root / 'web/media/cine').iterdir())[0]
    data = victim.read_bytes()
    victim.unlink()                                                     # жорстке посилання — не чіпати оригінал
    victim.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert mo.set_hash(root) != h1


@pytest.mark.parametrize('origin,url', [
    ('http://media.plainbud.com.ua', 'https://plainbud.com.ua'),          # не https
    ('https://media.plainbud.com.ua:8443', 'https://plainbud.com.ua'),    # порт
    ('https://media.plainbud.com.ua/clips', 'https://plainbud.com.ua'),   # шлях
    ('https://u:p@media.plainbud.com.ua', 'https://plainbud.com.ua'),     # облікові дані
    ('https://cdn.evil.example', 'https://plainbud.com.ua'),              # чужий домен
    ('https://plainbud.com.ua.evil.example', 'https://plainbud.com.ua'),  # суфікс-підробка
    ('https://media.plainbud.com.ua', None),                              # домену немає — перевірити нічим
    (42, 'https://plainbud.com.ua'),                                      # не рядок
])
def test_invalid_origin_is_refused_by_build_and_server(tmp_path, origin, url):
    """М4: збірка не пише data.js; сервер не стартує (автодеплой відкотить), а не роздає CSP з чужим джерелом."""
    mo = _mo()
    root = _tree(tmp_path, origin, url)
    with pytest.raises(mo.MediaOriginError):
        mo.load(root)
    run = _data_build(root)
    assert run.returncode == 1 and 'config/media.json' in run.stderr, (run.returncode, run.stderr)
    assert not (root / 'web/js/data.js').exists()


def test_server_refuses_to_start_with_a_foreign_media_origin(tmp_path):
    """М4 для сервера: чуже джерело в CSP краще за відсутність сайту не буває — процес падає на старті, smoke автодеплою
    червоніє, і відкат повертає попередню версію."""
    root = _tree(tmp_path, 'https://cdn.evil.example')
    shutil.copytree(ROOT / 'web', root / 'web', dirs_exist_ok=True, ignore=shutil.ignore_patterns('media'))
    try:
        run = subprocess.run([sys.executable, 'server/app.py'], cwd=root, capture_output=True, text=True, timeout=10,
                             env={'PATH': '/usr/bin:/bin', 'PORT': '0', 'PBT_DATA_DIR': str(tmp_path / 'data')})
    except subprocess.TimeoutExpired:
        raise AssertionError('сервер стартував і роздає сторінку з чужим джерелом у конфігу') from None
    assert run.returncode != 0 and 'MediaOriginError' in run.stderr, (run.returncode, run.stderr[-400:])


def test_missing_config_is_the_strict_default_but_a_broken_one_is_refused(tmp_path):
    """Мінімальні установки (тести, системний кандидат) без config/media.json працюють як були — найсуворіший CSP;
    наявний, але зламаний файл — відмова (не тихе «нічого»)."""
    mo = _mo()
    root = _tree(tmp_path, None)
    (root / 'config/media.json').unlink()
    assert mo.load(root) is None and mo.csp_sources(root) == ''
    (root / 'config/media.json').write_text('{"origin": ', encoding='utf-8')
    with pytest.raises(mo.MediaOriginError):
        mo.load(root)
