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
    media = {'origin': origin}
    if origin is not None:                       # опублікований набір = поточний (tools/media_publish.py вписує обидва)
        media['set'] = _mo().set_hash(root)
    (root / 'config/media.json').write_text(json.dumps(media), encoding='utf-8')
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
    # рецензія PR 292 (H1): ін'єкція в CSP і нестандартні хости
    ("https://x;script-src 'unsafe-inline' 'unsafe-eval' .plainbud.com.ua", 'https://plainbud.com.ua'),
    ('https://media.plainbud.com.ua\t', 'https://plainbud.com.ua'),
    ('https://m\nedia.plainbud.com.ua', 'https://plainbud.com.ua'),
    (' https://media.plainbud.com.ua', 'https://plainbud.com.ua'),
    ('https://*.plainbud.com.ua', 'https://plainbud.com.ua'),
    ('https://.plainbud.com.ua', 'https://plainbud.com.ua'),
    ('https://media..plainbud.com.ua', 'https://plainbud.com.ua'),
    ('https://Media.plainbud.com.ua', 'https://plainbud.com.ua'),          # не канонічний регістр
    ('https://media.plainbud.com.ua.', 'https://plainbud.com.ua'),         # кінцева крапка
    ('https://медіа.plainbud.com.ua', 'https://plainbud.com.ua'),          # M1: не latin-1 — заголовок не кодується
    ('https://media.plainbud.com.ua?x=1', 'https://plainbud.com.ua'),
    ('https://media.plainbud.com.ua#x', 'https://plainbud.com.ua'),
    ('https://media_x.plainbud.com.ua', 'https://plainbud.com.ua'),
    ("https://a'b.plainbud.com.ua", 'https://plainbud.com.ua'),
    ('https://evilplainbud.com.ua', 'https://plainbud.com.ua'),            # без крапки-межі
    ('https://x.evilplainbud.com.ua', 'https://plainbud.com.ua'),          # піддомен суфікса-двійника
    ('https://' + 'a' * 60 + '.' + 'b' * 60 + '.' + 'c' * 60 + '.' + 'd' * 60 + '.plainbud.com.ua', 'https://plainbud.com.ua'),  # > 253
    ('https://media.x.lviv.ua', 'https://lviv.ua'),                        # власний url — регіональний суфікс
    ('https://media.x.github.io', 'https://github.io'),                    # власний url — приватний суфікс
    ('https://media.127.0.0.1', 'https://127.0.0.1'),                      # власний url — IP-літерал
    ('https://plainbud.com.ua', 'https://plainbud.com.ua'),                # сам домен — не піддомен
    ('https://media.x.com.ua', 'https://com.ua'),                          # L1: власний домен — публічний суфікс
    ('https://media.plainbud.com.ua', 'http://plainbud.com.ua'),           # власний url не https
    ('https://media.plainbud.com.ua', 'https://plainbud.com.ua:8443'),     # власний url з портом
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


def _csp(root):
    """Заголовок CSP, який зібрав би server/app.py у цьому дереві (імпорт без запуску сервера)."""
    code = ("import sys; from importlib.util import spec_from_file_location, module_from_spec; "
            "s = spec_from_file_location('app', 'server/app.py'); m = module_from_spec(s); s.loader.exec_module(m); "
            "sys.stdout.write(m.SEC_HEADERS['Content-Security-Policy'])")
    run = subprocess.run([sys.executable, '-c', code], cwd=root, capture_output=True, text=True, timeout=60,
                         env={'PATH': '/usr/bin:/bin', 'PBT_DATA_DIR': str(root / 'data-dir')})
    assert run.returncode == 0, run.stderr[-500:]
    return dict(d.strip().split(' ', 1) for d in run.stdout.split(';') if d.strip())


def test_server_csp_adds_exactly_the_origin_to_media_and_img_and_nowhere_else(tmp_path):
    """M2: CSP із заданим origin — рівно одне джерело в media-src і img-src; script-src та решта — без змін."""
    plain = _csp(_tree(tmp_path / 'a', None))
    configured = _csp(_tree(tmp_path / 'b', 'https://media.plainbud.com.ua'))
    assert configured['media-src'] == plain['media-src'] + ' https://media.plainbud.com.ua'
    assert configured['img-src'] == plain['img-src'] + ' https://media.plainbud.com.ua'
    assert {k: v for k, v in configured.items() if k not in ('media-src', 'img-src')} == \
           {k: v for k, v in plain.items() if k not in ('media-src', 'img-src')}
    assert list(configured) == list(plain)                              # жодної нової директиви (H1)


def test_unknown_keys_in_media_config_are_refused(tmp_path):
    mo = _mo()
    root = _tree(tmp_path, None)
    (root / 'config/media.json').write_text('{"origin": null, "bucket": "x"}', encoding='utf-8')
    with pytest.raises(mo.MediaOriginError):
        mo.load(root)


def test_set_hash_covers_names_ignores_hidden_files_and_refuses_links(tmp_path):
    """Перейменування — новий хеш; службові .DS_Store — ні; посилання — відмова (L3)."""
    mo = _mo()
    root = _tree(tmp_path, None)
    h = mo.set_hash(root)
    (root / 'web/media/video/.DS_Store').write_bytes(b'x')
    assert mo.set_hash(root) == h
    f = root / 'web/media/video/hero-tall.webp'
    f.rename(f.with_name('hero-tall2.webp'))                            # той самий порядок сортування, інше ім'я
    assert mo.set_hash(root) != h
    f = root / 'web/media/video/hero-tall2.webp'
    f.rename(f.with_name('zz-hero-tall.webp'))
    (root / 'web/media/cine/link.mp4').symlink_to(root / 'web/media/video/zz-hero-tall.webp')
    with pytest.raises(mo.MediaOriginError):
        mo.set_hash(root)


def test_dom_factory_allows_absolute_media_only_under_the_exact_registered_base():
    """H2: фабрика DOM відкидала абсолютні https — постери «Масштабу» зі сховища не з'являлись. Дозволено лише точний
    префікс сховища (зареєстрований сторінкою) і просте ім'я файла; решта — як була."""
    code = r"""
const d = require('./web/js/dom.js');
const base = 'https://media.plainbud.com.ua/v/0123456789abcdef/cine/';
const out = {};
out.before = d.attrOk('src', base + 'a-m.webp');
d.allowMediaBase(base); d.allowMediaBase('https://evil.example/');        // друге — не формат сховища, ігнорується
out.ok = d.attrOk('src', base + 'a-m.webp') && d.attrOk('poster', base + 'a-m.webp');
out.traversal = d.attrOk('src', base + '../x.webp');
out.query = d.attrOk('src', base + 'a.webp?x=1');
out.other = d.attrOk('src', 'https://evil.example/a.webp');
out.otherbase = d.attrOk('src', 'https://media.plainbud.com.ua/v/ffffffffffffffff/cine/a.webp');
out.href = d.attrOk('href', 'javascript:alert(1)');
process.stdout.write(JSON.stringify(out));
"""
    run = subprocess.run(['node', '-e', code], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    r = json.loads(run.stdout)
    assert r == {'before': False, 'ok': True, 'traversal': False, 'query': False, 'other': False, 'otherbase': False,
                 'href': False}, r


def test_multifile_artifact_keeps_local_media_bases():
    """M3: офлайн-артефакт везе медіа поруч — сховище медіа в ньому не діє."""
    src = (ROOT / 'tools/inline.py').read_text(encoding='utf-8')
    assert "window.PBT.video = 'media/video/'" in src and 'delete window.PBT.cine' in src


def test_cine_posters_from_the_media_store_reach_the_page(browser, server):
    """H2 у браузері: з базою сховища (як дасть config/media.json) постери «Масштабу» отримують src, а не порожні <img>.
    Профіль reduced-motion — лише постери, без відео."""
    base = 'https://media.plainbud.com.ua/v/0123456789abcdef/'
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, reduced_motion='reduce')
    try:
        page = ctx.new_page()
        def patch(route):
            body = route.fetch().text() + f"\nwindow.PBT.video = '{base}video/';\nwindow.PBT.cine = '{base}cine/';\n"
            route.fulfill(body=body, headers={'content-type': 'application/javascript; charset=utf-8'})
        page.route('**/js/data.js*', patch)
        page.route('https://media.plainbud.com.ua/**', lambda r: r.fulfill(status=404))   # мережу не чіпати
        page.goto(server['base'], wait_until='load')
        page.wait_for_timeout(500)
        srcs = page.evaluate("[...document.querySelectorAll('#cine img')].map(i => i.getAttribute('src'))")
        assert srcs and all(s and s.startswith(base + 'cine/') for s in srcs), srcs
    finally:
        ctx.close()


def test_clips_changed_after_publication_turn_the_build_red_until_republished(tmp_path):
    """Рецензія PR 299: сторінка просить v/<хеш поточного набору>; кліп змінено після публікації — у сховищі такого
    префікса немає, 404 на всі відео. Збірка data.js (make gate) мусить червоніти, доки набір не перепубліковано."""
    mo = _mo()
    root = _tree(tmp_path, 'https://media.plainbud.com.ua')
    assert _data_build(root).returncode == 0
    victim = sorted((root / 'web/media/cine').iterdir())[0]
    data = victim.read_bytes()
    victim.unlink()                                                     # жорстке посилання — не чіпати оригінал
    victim.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    run = _data_build(root)
    assert run.returncode == 1 and 'media_publish' in run.stderr, run.stderr
    media = json.loads((root / 'config/media.json').read_text(encoding='utf-8'))
    media['set'] = mo.set_hash(root)                                     # перепубліковано
    (root / 'config/media.json').write_text(json.dumps(media), encoding='utf-8')
    assert _data_build(root).returncode == 0


def test_the_published_set_is_bound_to_an_origin_and_has_the_exact_hash_shape(tmp_path):
    mo = _mo()
    assert callable(getattr(mo, 'validate', None)), 'media_origin.validate — перевірки опублікованого набору немає'
    root = _tree(tmp_path, 'https://media.plainbud.com.ua')
    for bad in ({'origin': None, 'set': 'a' * 16}, {'origin': 'https://media.plainbud.com.ua', 'set': 'A' * 16},
                {'origin': 'https://media.plainbud.com.ua', 'set': '../../evil'}, {'origin': 'https://media.plainbud.com.ua', 'set': 7}):
        with pytest.raises(mo.MediaOriginError):
            mo.validate(root, bad)
    assert mo.validate(root, {'origin': 'https://media.plainbud.com.ua', 'set': 'a' * 16}) == 'https://media.plainbud.com.ua'
