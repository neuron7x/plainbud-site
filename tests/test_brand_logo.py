"""Власний логотип ПЛЕЙНБУД: цілісність ресурсів, одна назва в шапці, контраст на світлій шапці."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image
from conftest import use_theme

ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / 'web/media/logo'
MANIFEST = json.loads((LOGO / 'plainbud-brand-manifest.json').read_text(encoding='utf-8'))


def test_manifest_matches_every_generated_file_and_generator():
    assert MANIFEST['schema'] == 'plainbud-brand-assets-v2'
    assert MANIFEST['font']['path'] == 'web/fonts/Tektur-var-cyrillic.woff2'
    assert MANIFEST['generator_sha256'] == hashlib.sha256((ROOT / 'tools/logo.py').read_bytes()).hexdigest()
    for name, item in MANIFEST['outputs'].items():
        data = (LOGO / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item['sha256'], name
        assert len(data) == item['bytes'], name
    for name in ('plainbud-wordmark.svg', 'plainbud-lockup.svg', 'plainbud-mark.svg', 'plainbud-nav.svg'):
        assert name in MANIFEST['outputs'], name


def test_icons_are_opaque_ink_tiles_without_black_corners():
    from tools.reference_palette import palette        # ітерація бренду 1: тло знака = роль night палітри сайту
    night = palette()['night']                          # без імпорту tools/logo.py: генератор тягне cairosvg, якого в CI немає
    ink = tuple(int(night[i:i + 2], 16) for i in (1, 3, 5))
    for name in ('favicon.png', 'apple-touch-icon.png', 'icon-512.png'):
        with Image.open(LOGO / name) as image:
            rgb = image.convert('RGB')
            for corner in ((0, 0), (rgb.width - 1, 0), (0, rgb.height - 1), (rgb.width - 1, rgb.height - 1)):
                assert sum(abs(a - b) for a, b in zip(rgb.getpixel(corner), ink)) <= 2, (name, corner)   # рендер дає 0; 12 пропускав старе чорнило #062B5C


def test_header_logo_is_exactly_the_generated_inline_svg_and_footer_keeps_its_raster():
    """Знак шапки 17.12.2026 — вбудований SVG із генератора (tools/logo.py → plainbud-nav.svg), без ручних правок;
    підвал — та сама геометрія растром 62 px (2× слоту 31 px) з правильними пропорціями (без зсуву розкладки)."""
    html = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    header = html[html.index('<header class="nav" id="nav">'):html.index('</a>', html.index('<header class="nav"'))]
    assert (LOGO / 'plainbud-nav.svg').is_file(), 'генератор не записав знак шапки'
    assert (LOGO / 'plainbud-nav.svg').read_text(encoding='utf-8').strip() in header
    with Image.open(LOGO / 'plainbud-logo-nav.webp') as nav:
        assert nav.size[1] == 62
        footer = html[html.index('<footer'):]
        width = int(footer.split('plainbud-logo-nav.webp', 1)[1].split('width="', 1)[1].split('"', 1)[0])
        assert abs(width - nav.size[0] / 2) <= 1, (width, nav.size)


def test_header_carries_the_name_once():
    html = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    header = html[html.index('<header class="nav" id="nav">'):html.index('</a>', html.index('<header class="nav"'))]
    assert 'data-brand' not in header and 'ПЛЕЙНБУД</b>' not in header
    assert header.count('<svg class="brand__logo"') == 1 and 'aria-hidden="true"' in header and '<img' not in header


FILLS = "[...document.querySelectorAll('#nav .brand__logo .pw, #nav .brand__logo .pt')].map(e => getComputedStyle(e).fill)"


def test_solid_light_header_swaps_to_ink_lockup(page_factory):
    """«Графіт»: суцільна шапка світла — слово й плитка знака перефарбовуються в чорнило (#0B255B), Б лишається золотою."""
    page = page_factory(1440, 900, reduced=True)
    use_theme(page, 'precision')
    assert page.locator('#nav .brand__logo').is_visible()
    assert 'rgb(11, 37, 91)' not in page.evaluate(FILLS)
    page.evaluate("document.getElementById('nav').classList.add('is-solid')")
    assert set(page.evaluate(FILLS)) == {'rgb(11, 37, 91)'}
    assert page.evaluate("getComputedStyle(document.querySelector('#nav .brand__logo .lb')).fill") == 'rgb(253, 197, 1)'


def test_solid_steel_header_keeps_light_lockup(page_factory):
    """«Сталь і золото» (sky): суцільна шапка темна — світлий знак лишається, чорнильний прихований."""
    page = page_factory(1440, 900, reduced=True)
    use_theme(page, 'sky')
    page.evaluate("document.getElementById('nav').classList.add('is-solid')")
    assert page.locator('#nav .brand__logo').is_visible()
    fills = page.evaluate(FILLS)
    assert fills and 'rgb(11, 37, 91)' not in fills                           # світлий знак на темній шапці
    bg = page.evaluate("getComputedStyle(document.getElementById('nav')).backgroundColor")
    rgb = [int(x) for x in bg[bg.index('(') + 1:bg.index(')')].split(',')[:3]]
    assert max(rgb) < 40, bg


def test_phone_first_screen_has_no_second_logo_and_skips_its_animation(page_factory):
    """Рішення власника 02.12.2026: на телефоні (≤ 699 px) друге лого першого екрана приховано, знак лишається в шапці;
    анімацію прихованого лого не вантажимо (повний рух, не reduced — інакше відео й так вимкнене)."""
    page = page_factory(390, 844, mobile=True)
    page.wait_for_timeout(2500)
    assert page.locator('#nav .brand__logo').is_visible()
    assert page.locator('.logo-hero').is_hidden()
    assert page.evaluate("!document.querySelector('#heroVideo').paused || !!document.querySelector('#heroVideo').currentSrc")   # рух справді дозволено
    assert page.evaluate("document.getElementById('logoAnim').getAttribute('src')") is None
    desktop = page_factory(1440, 900)
    assert desktop.locator('.logo-hero').is_visible()


WAVE = "[...document.querySelectorAll('#nav .brand__logo .lw')].map(e => getComputedStyle(e).animationName)"


def test_header_logo_waves_and_every_motion_switch_stops_it(page_factory):
    """Хвиля знака шапки (рішення власника 17.12.2026): 10 груп (П, Б, 8 літер) з анімацією pb-wave й затримками, що
    зростають зліва направо; prefers-reduced-motion і data-quality=static — без анімації; кнопка паузи її зупиняє."""
    page = page_factory(1440, 900)
    assert page.evaluate(WAVE) == ['pb-wave'] * 10
    delays = page.evaluate("[...document.querySelectorAll('#nav .brand__logo .lw')].map(e => parseFloat(getComputedStyle(e).animationDelay))")
    assert delays == sorted(delays) and delays[-1] - delays[0] > .5, delays
    page.evaluate("document.documentElement.dataset.motion = 'paused'")
    assert set(page.evaluate("[...document.querySelectorAll('#nav .brand__logo .lw')].map(e => getComputedStyle(e).animationPlayState)")) == {'paused'}
    still = page_factory(1440, 900, reduced=True)
    assert set(still.evaluate(WAVE)) == {'none'}
    page.evaluate("delete document.documentElement.dataset.motion; document.documentElement.dataset.quality = 'static'")
    assert set(page.evaluate(WAVE)) == {'none'}


def test_header_wave_stands_still_while_typing_even_with_the_header_shown(page_factory):
    """Спокій периферії (аудит п.50) для знака шапки: поки людина друкує у формі ([data-typing]), хвиля стоїть — і
    тоді, коли шапка видима (прокрутка вгору під час набору). Окремо від «шапка схована прокруткою», яке теж зупиняє
    хвилю: без цього тесту правило набору не мало б доказу (мутант M-LOGO-wave-ignores-typing жив, 17.12.2026)."""
    page = page_factory(1440, 900)
    states = "[...document.querySelectorAll('#nav .brand__logo .lw')].map(e => getComputedStyle(e).animationPlayState)"
    assert page.evaluate("!document.getElementById('nav').classList.contains('is-hidden')")
    assert set(page.evaluate(states)) == {'running'}
    page.evaluate("document.documentElement.toggleAttribute('data-typing', true)")
    assert set(page.evaluate(states)) == {'paused'}
