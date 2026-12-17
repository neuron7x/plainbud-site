"""Секція «Масштаб»: ілюстративна зйомка з Wikimedia Commons.
Інваріанти: ліцензія кожного джерела вільна; атрибуція (автор, назва, ліцензія з посиланнями) біля КОЖНОГО кадру;
походження кадрів названо в підвалі (рішення власника 10.12: застереження в самій секції прибрано); web/js/cine.js не розходиться з config/stock.json; кожен кліп існує в обох профілях."""
import hashlib, io, json, re, subprocess, sys
from pathlib import Path
import pytest
from conftest import inject_css

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / 'config' / 'stock.json').read_text(encoding='utf-8'))
CINE_JS = (ROOT / 'web' / 'js' / 'cine.js').read_text(encoding='utf-8')
CINE = json.loads(re.search(r'window\.PBT_CINE = (\{.*\});', CINE_JS, re.S).group(1))
FREE = {'CC0', 'Public domain', 'CC BY 3.0', 'CC BY 4.0', 'CC BY-SA 3.0', 'CC BY-SA 4.0'}


def test_manifest_licenses_are_free_and_complete():
    assert set(CFG['allowed_licenses']) <= FREE, 'allowed_licenses розширено поза вільні'
    used = {c['source'] for c in CFG['chapters']}
    assert used, 'жодного розділу — секція порожня'
    for key in used:
        s = CFG['sources'][key]
        assert s['license'] in FREE, (key, s['license'])
        assert s['page'].startswith('https://commons.wikimedia.org/wiki/File:'), key
        assert s['license_url'].startswith('https://creativecommons.org/'), key
        assert s['author'].strip() and s['title'].strip(), key
        assert re.fullmatch(r'[0-9a-f]{64}', s['sha256']), key


def test_generated_js_matches_manifest():
    """cine.js генерується; ручна правка або забута регенерація = розбіжність атрибуції з джерелом."""
    expected = [{'id': c['id'], 'word': c['word'], 'line': c['line'],
                 'credit': {k: CFG['sources'][c['source']].get(k) for k in ('title', 'title_lang', 'author', 'license', 'license_url', 'page')}}
                for c in CFG['chapters']]
    assert CINE['chapters'] == expected
    assert all(c['credit']['title_lang'] for c in CINE['chapters'])    # мова назви кадру — WCAG 3.1.2 (аудит 17.12)


@pytest.mark.parametrize('cid', [c['id'] for c in CFG['chapters']])
def test_every_clip_exists_in_both_profiles(cid):
    d = ROOT / 'web' / 'media' / 'cine'
    for prof in ('w', 'm'):
        for ext in ('mp4', 'webm', 'webp'):
            f = d / f'{cid}-{prof}.{ext}'
            assert f.exists() and f.stat().st_size > 10_000, f
        assert (d / f'{cid}-{prof}.mp4').stat().st_size < (4.2 if prof == 'w' else 1.6) * 1024 * 1024, f'{cid}-{prof}: стеля бітрейту зламана'


def test_stock_tool_fails_closed_on_forbidden_license(tmp_path):
    """Мутант даних: ліцензія «All rights reserved» → tools/stock.py --emit падає й не пише cine.js."""
    cfg = json.loads(json.dumps(CFG)); first = CFG['chapters'][0]['source']
    cfg['sources'][first]['license'] = 'All rights reserved'
    root = tmp_path / 'r'; (root / 'config').mkdir(parents=True); (root / 'tools').mkdir(); (root / 'web' / 'js').mkdir(parents=True)
    (root / 'config' / 'stock.json').write_text(json.dumps(cfg), encoding='utf-8')
    (root / 'tools' / 'stock.py').write_text((ROOT / 'tools' / 'stock.py').read_text(encoding='utf-8'), encoding='utf-8')
    r = subprocess.run([sys.executable, str(root / 'tools' / 'stock.py'), '--emit'], capture_output=True, text=True)
    assert r.returncode != 0 and 'не дозволена' in r.stderr, r.stderr
    assert not (root / 'web' / 'js' / 'cine.js').exists()



def test_stock_tool_fails_closed_on_hash_mismatch(tmp_path):
    """Мутант даних: підмінений оригінал (байти ≠ sha256 маніфесту) → падіння до будь-якого запису."""
    root = tmp_path / 'r'; (root / 'config').mkdir(parents=True); (root / 'tools').mkdir(); (root / 'web' / 'js').mkdir(parents=True)
    (root / 'references' / 'stock').mkdir(parents=True)
    for s in CFG['sources'].values():
        (root / 'references' / 'stock' / s['file']).write_bytes(b'not the original')
    (root / 'config' / 'stock.json').write_text(json.dumps(CFG), encoding='utf-8')
    (root / 'tools' / 'stock.py').write_text((ROOT / 'tools' / 'stock.py').read_text(encoding='utf-8'), encoding='utf-8')
    r = subprocess.run([sys.executable, str(root / 'tools' / 'stock.py'), '--emit'], capture_output=True, text=True)
    assert r.returncode != 0 and r.stderr.count('sha256 не збігається') == len(CFG['sources']), r.stderr
    assert not (root / 'web' / 'js' / 'cine.js').exists()


def _credits(pg):
    """Атрибуція — у підвалі (#cineCredits), по рядку на кадр; поверх кадрів підписів немає (09.10, вимога власника: «шум»)."""
    return pg.evaluate("""[...document.querySelectorAll('#cineCredits li')].map(li => ({
        links: [...li.querySelectorAll('a')].map(a => a.href), text: li.textContent}))""")


def test_footer_attributes_every_frame_and_page_disclaims_fleet(page_factory):
    pg = page_factory()
    cr = _credits(pg)
    assert len(cr) == len(CFG['chapters'])
    for c, ch in zip(cr, CFG['chapters']):
        s = CFG['sources'][ch['source']]
        assert s['page'] in c['links'], (s['page'], c['links'])
        assert s['license_url'] in c['links'], c
        assert s['author'] in c['text'] and s['license'] in c['text'], c
        assert 'кадровано, виконано колірну корекцію' in c['text'], c          # CC BY §3(a)(1)(B): позначка змін
    assert pg.locator('#masshtab .cine__note').count() == 0                  # власник 10.12: напису в секції немає
    assert 'Wikimedia Commons' in pg.locator('.foot__legal').text_content()
    assert pg.evaluate("document.querySelectorAll('#cine .cine__ch a, #cine .cine__cr').length") == 0, 'підписи поверх кадрів'
    ph = page_factory(390, 844, mobile=True)                       # походження кадрів не може зникати на телефоні
    assert 'Wikimedia Commons' in ph.locator('.foot__legal').text_content()


def test_stage_plays_and_switches_clip_on_scroll(page_factory):
    pg = page_factory()
    assert pg.evaluate("document.getElementById('masshtab').classList.contains('is-pinned')")
    top = pg.evaluate("document.getElementById('cine-karier').offsetTop + document.getElementById('masshtab').offsetTop")
    pg.evaluate(f"scrollTo({{top: {top}, behavior: 'instant'}})")
    pg.wait_for_function("() => { const v = document.querySelector('#masshtab .cine__v.is-on'); return v && !v.paused && v.currentTime > .2 && /karier-w\\.(webm|mp4)$/.test(v.currentSrc) }", timeout=8000)
    last = CFG['chapters'][-1]['id']
    pg.evaluate(f"document.getElementById('cine-{last}').scrollIntoView({{block: 'center'}})")
    pg.wait_for_function(f"() => {{ const v = document.querySelector('#masshtab .cine__v.is-on'); return v && /{last}-w\\.(webm|mp4)$/.test(v.currentSrc) && !v.paused }}", timeout=8000)
    assert pg.evaluate("document.querySelectorAll('#masshtab .cine__v.is-on').length") == 1
    assert pg.evaluate(f"document.querySelector('#cineRail a.is-on').getAttribute('href')") == f'#cine-{last}'
    pg.evaluate("scrollTo({top: 0, behavior: 'instant'})"); pg.wait_for_timeout(500)
    assert pg.evaluate("[...document.querySelectorAll('#masshtab .cine__v')].every(v => v.paused)"), 'сцена грає поза кадром'


def test_phone_takes_portrait_cut(page_factory):
    pg = page_factory(390, 844, mobile=True)
    pg.evaluate("document.getElementById('cine-voda').scrollIntoView({block: 'center'})")
    pg.wait_for_function("() => { const v = document.querySelector('#masshtab .cine__v.is-on'); return v && /voda-m\\.(webm|mp4)$/.test(v.currentSrc) }", timeout=8000)



def _rel_lum(px):
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v / 255) for v in px[:3])
    return .2126 * r + .7152 * g + .0722 * b


@pytest.mark.parametrize('w,h', [(1440, 900), (390, 844)], ids=['desktop', 'phone'])
def test_chapter_line_contrast_on_real_frames(page_factory, w, h):
    """Підпис розділу (білий, 16–21 px) лежить на відео. Вимір на справжніх пікселях: кадр зупинено посередині кліпу,
    текст сховано, 90-й перцентиль яскравості фону під ним → контраст із білим ≥ 4.5:1 (WCAG AA). axe відео не бачить."""
    from PIL import Image
    pg = page_factory(w, h, mobile=w < 700)
    worst = {}
    for c in CFG['chapters']:
        cid = c['id']
        pg.evaluate(f"document.getElementById('cine-{cid}').scrollIntoView({{block: 'center', behavior: 'instant'}})")
        pg.wait_for_function(f"() => document.querySelector('#cine-{cid}.is-cur') && document.querySelector('#masshtab .cine__v.is-on')", timeout=8000)
        pg.evaluate("""async () => { const v = document.querySelector('#masshtab .cine__v.is-on');
            if (v.readyState < 1) await new Promise(r => v.addEventListener('loadedmetadata', r, {once: true}));
            v.pause(); v.currentTime = v.duration / 2; await new Promise(r => v.addEventListener('seeked', r, {once: true})) }""")
        pg.wait_for_timeout(1300)                                   # перехрестя шарів .cine__v — 1.1 с
        inject_css(pg, f'#cine-{cid} .cine__l{{color:transparent!important;text-shadow:none!important}}')
        im = Image.open(io.BytesIO(pg.screenshot(clip=pg.locator(f'#cine-{cid} .cine__l').bounding_box()))).convert('RGB')
        ls = sorted(_rel_lum(px) for px in im.resize((60, 12)).get_flattened_data())
        worst[cid] = round(1.05 / (ls[int(len(ls) * .9)] + .05), 2)
    assert min(worst.values()) >= 4.5, worst


def test_reduced_motion_is_static_poster_grid(page_factory):
    pg = page_factory(reduced=True)
    assert not pg.evaluate("document.getElementById('masshtab').classList.contains('is-pinned')")
    assert pg.evaluate("[...document.querySelectorAll('#masshtab video')].every(v => !v.currentSrc)")
    imgs = pg.locator('#cine figure img')
    assert imgs.count() == len(CFG['chapters'])
    imgs.first.scroll_into_view_if_needed(); pg.wait_for_timeout(300)
    assert pg.evaluate("document.querySelector('#cine figure img').naturalWidth") > 0


def test_look_lut_is_valid_and_wired(tmp_path):
    """config/pbt-look.cube: 33³, у [0,1], сіра вісь монотонна (S-крива без інверсій), чорне/біле не зрізані;
    LUT детермінований (tools/lut.py відтворює файл байт-у-байт) і підключений в обидва конвеєри."""
    import numpy as np
    cube = (ROOT / 'config' / 'pbt-look.cube').read_text(encoding='ascii')
    assert 'LUT_3D_SIZE 33' in cube
    v = np.loadtxt(cube.splitlines()[4:]).reshape(33, 33, 33, 3)
    assert v.min() >= 0 and v.max() <= 1
    grey = np.array([v[i, i, i] for i in range(33)]) @ [0.2126, 0.7152, 0.0722]
    assert np.all(np.diff(grey) > 0), 'сіра вісь немонотонна'
    assert grey[0] < 0.03 and grey[-1] > 0.95, (grey[0], grey[-1])
    out = tmp_path / 'look.cube'                                   # не в ROOT: мутант формул не «лікує» гейт перезаписом файлу
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'lut.py'), str(out)], capture_output=True, text=True)
    sha = lambda b: hashlib.sha256(b).hexdigest()                  # sha, не рядки: diff 36 тис. рядків вішав pytest на 13+ хв
    assert r.returncode == 0 and sha(out.read_bytes()) == sha(cube.encode('ascii')), 'LUT не відтворюється з формул'
    for tool in ('stock.py', 'media.py'):
        assert "lut3d=file={LUT}" in (ROOT / 'tools' / tool).read_text(encoding='utf-8'), tool


def _cine_source(pg, cid):
    pg.evaluate(f"document.getElementById('cine-{cid}').scrollIntoView({{block: 'center'}})")
    pg.wait_for_function(f"() => {{ const v = document.querySelector('#masshtab .cine__v.is-on'); return v && v.dataset.codec && v.currentSrc.includes('/{cid}-') }}", timeout=8000)
    return pg.evaluate("(() => { const v = document.querySelector('#masshtab .cine__v.is-on'); return {src: v.currentSrc, codec: v.dataset.codec} })()")


def test_phone_without_power_efficient_vp9_444_gets_hardware_h264(page_factory):
    """VP9 Profile 1 (4:4:4) декодується програмно (MediaCapabilities.powerEfficient=false у headless Chromium):
    телефон бере апаратний H.264 того самого кадру, а не гріється на програмному 4:4:4."""
    pg = page_factory(390, 844, mobile=True)
    info = pg.evaluate("""navigator.mediaCapabilities.decodingInfo({type: 'file', video: {contentType: 'video/webm; codecs="vp09.01.41.08"',
        width: 720, height: 1280, bitrate: 4e6, framerate: 30}}).then(i => i.powerEfficient)""")
    got = _cine_source(pg, 'voda')
    assert info is False, 'контроль: цей рушій мав би повідомити програмне декодування'
    assert got['codec'] == 'h264' and got['src'].endswith('voda-m.mp4'), got


def test_desktop_keeps_full_chroma_webm_when_smooth(page_factory):
    pg = page_factory(1440, 900)
    got = _cine_source(pg, 'voda')
    assert got['codec'] == 'vp9-444' and got['src'].endswith('voda-w.webm'), got


@pytest.mark.parametrize('theme', ['sky', 'precision'])
@pytest.mark.parametrize('w,h,mobile', [(820, 1180, True), (1440, 900, False)])
def test_static_poster_grid_keeps_words_and_captions_inside_their_column(page_factory, theme, w, h, mobile):
    """Матриця станів PR #91: без руху «Масштаб» — сітка постерів у дві колонки; «Демонтаж» і його підпис виходили за
    правий край в'юпорта (820, 1440), «Вантаж» заходив на сусідню «Вода» на 1,6 px. Тепер кожне слово й підпис —
    у межах своєї колонки й екрана."""
    from conftest import use_theme
    pg = page_factory(w, h, mobile=mobile, reduced=True)
    use_theme(pg, theme)
    out = pg.evaluate("""() => { const bad = [];
      document.querySelectorAll('.cine__w, .cine__l').forEach(e => { const r = e.getBoundingClientRect(), c = e.closest('.cine__ch').getBoundingClientRect();
        if (r.width === 0) bad.push('hidden ' + e.textContent.slice(0, 12));
        if (r.left < c.left - .5 || r.right > c.right + .5 || r.right > innerWidth || r.left < 0) bad.push(e.textContent.slice(0, 12)); });
      return {pinned: document.querySelector('.s-cine').classList.contains('is-pinned'), bad, scroll: document.documentElement.scrollWidth}; }""")
    assert out['pinned'] is False and out['bad'] == [] and out['scroll'] == w, out
