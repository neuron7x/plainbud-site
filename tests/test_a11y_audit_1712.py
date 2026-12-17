"""Незалежний аудит WCAG 2.2 AA і вебплатформи 17.12.2026 — головна, /ukryttia/, /privacy/: відтворення знахідок.
SC 2.4.11 — на телефоні ≤ 440×700 кнопка руху (top:76px) закривала фокус при Shift+Tab (scroll-padding теж 76px).
SC 1.4.12 — з інтервалами тексту за SC на 320 px колонка /ukryttia/ і h1 /privacy/ виходили за екран (обрізались).
SC 3.1.2 — назви кадрів у джерелах німецькою/англійською без lang.
SC 1.3.1 — порожній <li> у списку «Розділи».
Кеш — /privacy/ і /karta/ посилались на застарілі або неверсійовані css/js (зайве повторне завантаження)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
SPACING = ("*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important}"
           "p{margin-bottom:2em!important}")


def test_shift_tab_focus_is_never_hidden_under_the_motion_toggle(page_factory):
    pg = page_factory(320, 568, mobile=True, bypass_csp=True)
    pg.add_style_tag(content='html{scroll-behavior:auto!important}')   # плавна прокрутка — лише час; позиція та сама
    assert pg.evaluate("getComputedStyle(document.querySelector('.motion-toggle')).top") == '76px'
    pg.evaluate("scrollTo(0, document.documentElement.scrollHeight)"); pg.wait_for_timeout(400)
    pg.evaluate("[...document.querySelectorAll('footer a')].pop().focus()")
    hidden = []
    for _ in range(40):
        pg.keyboard.press('Shift+Tab'); pg.wait_for_timeout(120)
        hit = pg.evaluate("""() => { const a = document.activeElement, t = document.querySelector('.motion-toggle');
            if (!a || a === t || t.contains(a) || a === document.body) return null;
            const r = a.getBoundingClientRect(), m = t.getBoundingClientRect();
            if (r.width === 0 || r.bottom < 0 || r.top > innerHeight) return null;
            const ix = Math.max(0, Math.min(r.right, m.right) - Math.max(r.left, m.left));
            const iy = Math.max(0, Math.min(r.bottom, m.bottom) - Math.max(r.top, m.top));
            return ix * iy >= r.width * r.height * .99 ? (a.textContent || a.id).trim().slice(0, 40) : null; }""")
        if hit:
            hidden.append(hit)
    assert not hidden, hidden


@pytest.mark.parametrize('path,sel', [('/ukryttia/', '.pmu-cols'), ('/privacy/', 'h1')])
def test_text_spacing_override_does_not_clip_at_320(page_factory, path, sel):
    pg = page_factory(320, 640, mobile=True, path=path, bypass_csp=True)
    pg.add_style_tag(content=SPACING); pg.wait_for_timeout(300)
    over = pg.evaluate("""s => { let m = 0;                           // межі ТЕКСТУ (Range), не рамки: рамка h1 — 300 px, текст — 358
        for (const n of document.querySelectorAll(s)) { const r = document.createRange(); r.selectNodeContents(n);
          for (const q of r.getClientRects()) if (q.width) m = Math.max(m, q.right); }
        return Math.round(m); }""", sel)
    assert over <= 320, (path, sel, over)


def test_foreign_language_credit_titles_carry_lang(page_factory):
    pg = page_factory(1440, 900)
    langs = pg.evaluate("[...document.querySelectorAll('#cineCredits cite')].map(c => [c.lang, c.textContent])")
    assert langs and all(l in ('de', 'en') for l, _ in langs), langs
    assert {l for l, _ in langs} == {'de', 'en'}


def test_footer_section_list_has_no_empty_items():
    html = (WEB / 'index.html').read_text(encoding='utf-8')
    assert '<li></li>' not in html


@pytest.mark.parametrize('page', ['privacy/index.html', 'karta/index.html', 'ukryttia/index.html', '404.html', 'index.html'])
def test_every_page_references_versioned_local_css_and_js(page):
    html = (WEB / page).read_text(encoding='utf-8')
    refs = re.findall(r'(?:href|src)="((?:\.\./|/)?(?:css|js)/[^"?]+\.(?:css|js))(\?v=[0-9a-f]+)?"', html)
    assert refs, page
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    from asset_version import version
    stale = [(r, v) for r, v in refs if v != f"?v={version(re.sub(r'^(?:\.\./|/)', '', r), WEB)}"]
    assert not stale, stale                                  # версія = поточний вміст файлу (не застаріла, не відсутня)


def test_hero_logo_preload_matches_where_the_logo_is_shown(page_factory):
    html = (WEB / 'index.html').read_text(encoding='utf-8')
    link = re.search(r'<link rel="preload" href="media/logo/plainbud-logo\.webp[^>]*>', html).group(0)
    m = re.search(r'media="\(min-width:(\d+)px\)"', link)
    assert m, link
    edge = int(m.group(1))
    shown = lambda pg: pg.evaluate("getComputedStyle(document.querySelector('.logo-hero')).display") != 'none'   # noqa: E731
    assert not shown(page_factory(edge - 1, 900))
    assert shown(page_factory(edge, 900))
