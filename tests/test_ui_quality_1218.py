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


def test_from_a_region_page_and_the_shelter_page_the_request_opens_ready_for_the_number(page_factory):
    """Аудит зручності 18.12: зі сторінки області «Залишити заявку» вела на /#zapyt — область губилась, фокус лишався
    вгорі, поле номера — за ~2 екрани; з /ukryttia/ тема підставлялась, але фокус теж ні. Тепер: область/тема заповнені,
    курсор у полі номера, параметри прибрано з адреси (перезавантаження не перетирає форму)."""
    for start, field, value in (('/oblast/kharkivska/', '#place', 'Харківська область'),
                                ('/ukryttia/', '#subject', 'Укриття ПМУ-10 на 10 осіб')):
        pg = page_factory(w=390, h=844, mobile=True, path=start)
        pg.click('main a[href*="zapyt"]')
        pg.wait_for_load_state('load')
        pg.wait_for_function("() => document.activeElement && document.activeElement.id === 'contact'", timeout=5000)
        state = pg.evaluate(f"""() => {{ const r = document.activeElement.getBoundingClientRect();
            return {{url: location.pathname + location.search + location.hash, value: document.querySelector('{field}').value,
                     visible: r.top >= 0 && r.bottom <= innerHeight}} }}""")
        assert state == {'url': '/#zapyt', 'value': value, 'visible': True}, (start, state)


def test_a_region_page_sells_with_a_phone_bar_photo_cards_and_the_call_dock(page_factory):
    """Аудит дизайну 18.12: сторінка області була текстом без шапки, підвалу й закріпленого дзвінка."""
    pg = page_factory(w=390, h=844, mobile=True, path='/oblast/kharkivska/')
    m = pg.evaluate("""() => ({
        bar: getComputedStyle(document.querySelector('.rp-bar')).position,
        barTel: document.querySelector('.rp-bar a[href^="tel:"]').getBoundingClientRect().height,
        cards: document.querySelectorAll('.rp-cat img').length,
        cardText: getComputedStyle(document.querySelector('.rp-cat h3')).color,
        dock: getComputedStyle(document.querySelector('.dock')).display,
        dockGo: document.querySelector('.dock__go').getAttribute('href')})""")
    assert m['bar'] == 'sticky' and m['barTel'] >= 44 and m['cards'] >= 6, m
    assert m['cardText'] != 'rgb(255, 255, 255)' and m['dock'] == 'grid', m      # текст картки на білому тлі — не білий
    assert m['dockGo'].startswith('/?obl=') and m['dockGo'].endswith('#zapyt'), m


def test_the_two_region_actions_are_a_symmetric_pair_without_clipping(page_factory):
    """Власник 18.12: «не велетенські кнопки… симетрично, геометрично». Дві дії сторінки області — однакової ширини й
    висоти (48 px: мінімум для пальця, не більше), підпис в один рядок і не обрізаний — від 320 px до десктопа."""
    for w, h, mob in ((320, 640, True), (390, 844, True), (1440, 900, False)):
        pg = page_factory(w=w, h=h, mobile=mob, path='/oblast/kharkivska/')
        b = pg.evaluate("""() => [...document.querySelectorAll('main .row .btn')].map(e => { const r = e.getBoundingClientRect();
            return [Math.round(r.width), Math.round(r.height), e.scrollWidth <= e.clientWidth + 1] })""")
        assert len(b) == 2 and b[0][:2] == b[1][:2] and b[0][1] <= 52 and all(x[2] for x in b), (w, b)
        if mob:   # рецензія #301: нижня панель області (без кнопки руху) — теж рівна пара, а не 0,8fr/1,2fr
            d = pg.evaluate("() => [...document.querySelectorAll('.dock--plain a')].map(e => Math.round(e.getBoundingClientRect().width))")
            assert len(d) == 2 and abs(d[0] - d[1]) <= 1, (w, d)


def test_on_a_slow_mobile_network_the_tall_hero_video_is_not_downloaded(page_factory):
    """Аудит зручності 18.12: hero-tall.webm (5 МБ) вантажився на телефоні без перевірки мережі — широка версія мала
    перевірку, висока ні. На 3G/економії трафіку лишається постер; на швидкій мережі відео як було."""
    slow = "Object.defineProperty(navigator, 'connection', {configurable: true, value: {effectiveType: '3g', saveData: false}});"
    fast = "Object.defineProperty(navigator, 'connection', {configurable: true, value: {effectiveType: '4g', saveData: false}});"
    got = {}
    for name, script in (('slow', slow), ('fast', fast)):
        pg = page_factory(w=390, h=844, mobile=True, init_script=script)
        pg.wait_for_timeout(1500)
        got[name] = pg.evaluate("() => document.getElementById('heroVideo').dataset.rendition || ''")
    assert got['slow'] != 'hero-tall' and got['fast'] == 'hero-tall', got


def test_the_request_section_shows_who_you_deal_with_and_the_accepted_message_has_a_tappable_number():
    """Аудит зручності 18.12: реквізити були лише в підвалі (на телефоні — 41 екран нижче форми); після відправки —
    «зателефонуйте за номерами в розділі зв’язку» без номера. Обидва — зі слотів contacts_build (config/business.json)."""
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / 'web' / 'index.html').read_text(encoding='utf-8')
    zapyt = html[html.index('id="zapyt"'):html.index('id="zapyt"') + 6000]
    assert re.search(r'Виконавець — <span data-legal>[^<]+</span>, <span class="num" data-edrpou>ЄДРПОУ \d{8}</span>', zapyt)
    done = html[html.index('id="done"'):html.index('id="again"')]
    assert re.search(r'Якщо терміново — <a class="num" href="tel:\+380\d{9}" data-phone>', done)
