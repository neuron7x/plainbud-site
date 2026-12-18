"""Аудит дизайну 18.12.2026 — виміряні вади, не смак: контраст фокуса на світлій панелі карти (WCAG 1.4.11), ритм і
ієрархія текстових сторінок (політика, області), нижня панель дзвінка на вузькому телефоні."""


def _lum(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _rgb(css):
    nums = css[css.index('(') + 1:css.index(')')].replace('/', ',').split(',')
    return tuple(int(float(x)) for x in nums[:3])


def test_keyboard_focus_on_the_light_map_panel_is_visible(browser, server):
    """Було: золотий контур на #EEF2F8 — 1,42:1 (karta.css), фокус клавіатури майже не видно; потрібно ≥ 3:1."""
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
    pg = ctx.new_page()
    pg.goto(server['base'] + '/karta/', wait_until='load')     # карта тягне тайли без кінця — networkidle не настає
    link = pg.locator('.kt-consent a').first
    link.wait_for(state='visible')
    pg.keyboard.press('Shift')                     # останнє введення — клавіатура: :focus-visible діє і для .focus()
    link.focus()
    assert pg.evaluate('(el) => el.matches(":focus-visible")', link.element_handle())
    outline, bg = pg.evaluate("""(el) => {
        let n = el, bg = 'rgba(0, 0, 0, 0)';
        while (n && (bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent')) { bg = getComputedStyle(n).backgroundColor; n = n.parentElement; }
        return [getComputedStyle(el).outlineColor, bg];
    }""", link.element_handle())
    ctx.close()
    assert _contrast(_rgb(outline), _rgb(bg)) >= 3, (outline, bg)


def test_text_pages_have_rhythm_and_a_title_larger_than_their_sections(page_factory):
    """Було: на /privacy/ і сторінках областей проміжки між блоками 0 px, h1 32 px менший за h2 (78 px), рядок ~120 знаків."""
    for path in ('/privacy/', '/oblast/kharkivska/'):
        pg = page_factory(w=1440, h=900, path=path)
        m = pg.evaluate("""() => {
            const h1 = document.querySelector('h1'), h2 = document.querySelector('h2'), p = document.querySelector('main p:not(.eyebrow)');
            const px = (el, prop) => parseFloat(getComputedStyle(el)[prop]);
            return {h1: px(h1, 'fontSize'), h2: px(h2, 'fontSize'), gap: px(h2, 'marginTop'), line: p.getBoundingClientRect().width,
                    font: px(p, 'fontSize')};
        }""")
        assert m['h1'] > m['h2'] and m['gap'] >= 16, (path, m)
        assert m['line'] / m['font'] <= 45, (path, m)        # ≤ 45 em ≈ 80 знаків у рядку


def test_the_call_dock_labels_fit_on_one_line_on_narrow_phones(page_factory):
    """Було: на 360 px «Передзвоніть мені» переносилась у два рядки й упиралась у край (dock без бічних відступів)."""
    for w, h in ((320, 640), (360, 740)):
        pg = page_factory(w=w, h=h, mobile=True, path='/')
        rows = pg.evaluate("""() => [...document.querySelectorAll('.dock a')].map(a => {
            const r = document.createRange(); r.selectNodeContents(a);
            const rects = [...r.getClientRects()].filter(x => x.width > 0);
            const tops = new Set(rects.map(x => Math.round(x.top)));
            const box = a.getBoundingClientRect(), text = r.getBoundingClientRect();
            return {label: a.textContent.trim(), lines: tops.size, inside: text.left >= box.left && text.right <= box.right};
        })""")
        assert rows and all(r['lines'] == 1 and r['inside'] for r in rows), (w, rows)
