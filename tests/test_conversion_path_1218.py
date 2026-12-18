"""Шлях до заявки (аудит зручності 18.12.2026): вхід з області/укриття — одразу поле номера; реквізити біля форми;
номер-посилання після заявки; без 5 МБ відео на повільній мережі."""


def test_from_a_region_page_and_the_shelter_page_the_request_opens_ready_for_the_number(page_factory):
    """Аудит зручності 18.12: зі сторінки області «Залишити заявку» вела на /#zapyt — область губилась, фокус лишався
    вгорі, поле номера — за ~2 екрани; з /ukryttia/ тема підставлялась, але фокус теж ні. Тепер: область/тема заповнені,
    курсор у полі номера, параметри прибрано з адреси (перезавантаження не перетирає форму)."""
    for start, field, value in (('/oblast/kharkivska/', '#place', 'Харківська область'),
                                ('/ukryttia/', '#subject', 'Укриття ПМУ-10 на 10 осіб')):
        pg = page_factory(w=390, h=844, mobile=True, path=start)
        pg.click('main a[href*="zapyt"]')
        pg.wait_for_load_state('load')
        for _ in range(50):                                   # твердження, а не тайм-аут: на базі фокус не приходить
            if pg.evaluate("() => document.activeElement && document.activeElement.id") == 'contact':
                break
            pg.wait_for_timeout(100)
        state = pg.evaluate(f"""() => {{ const r = document.activeElement.getBoundingClientRect();
            return {{url: location.pathname + location.search + location.hash, value: document.querySelector('{field}').value,
                     visible: r.top >= 0 && r.bottom <= innerHeight}} }}""")
        assert state == {'url': '/#zapyt', 'value': value, 'visible': True}, (start, state)


def test_on_a_slow_network_no_first_screen_video_is_downloaded_and_on_a_fast_one_it_is(page_factory):
    """Аудит зручності 18.12 + рецензія: на 2G/3G/економії трафіку ні hero-tall (5 МБ, телефон), ні hero-wide-720
    (3,8 МБ, широкий екран) не вантажаться — лишається постер; на швидкій мережі відео як було."""
    net = "Object.defineProperty(navigator, 'connection', {configurable: true, value: {effectiveType: '%s', saveData: false}});"
    rend = "() => document.getElementById('heroVideo').dataset.rendition || ''"
    for w, h, mob, want in ((390, 844, True, 'hero-tall'), (1440, 900, False, 'hero-wide')):
        fast = page_factory(w=w, h=h, mobile=mob, init_script=net % '4g')
        got = ''
        for _ in range(50):
            got = fast.evaluate(rend)
            if got:
                break
            fast.wait_for_timeout(100)
        assert got.startswith(want), (w, 'fast', got)
        slow = page_factory(w=w, h=h, mobile=mob, init_script=net % '3g')
        slow.wait_for_timeout(1500)
        videos = slow.evaluate("() => performance.getEntriesByType('resource').filter(e => /media\\/video\\/hero-[a-z0-9-]+\\.(mp4|webm)/.test(e.name)).length")
        assert slow.evaluate(rend) == '' and videos == 0, (w, 'slow', slow.evaluate(rend), videos)


def test_an_unknown_region_in_the_link_fills_nothing_and_other_parameters_survive(page_factory):
    """Рецензія: місце підставляється лише з білого списку областей (D.regions) — довільний ?obl= не потрапляє у форму
    (обійшов би maxlength); obl прибирається з адреси, utm лишається."""
    pg = page_factory(w=390, h=844, mobile=True, path='/?obl=%3Cscript%3E&utm_source=ads#zapyt')
    state = pg.evaluate("() => ({place: document.querySelector('#place').value, url: location.pathname + location.search + location.hash})")
    assert state == {'place': '', 'url': '/?utm_source=ads#zapyt'}, state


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


def test_a_visitor_who_scrolls_before_the_page_finishes_loading_is_not_pulled_back_to_the_form(browser, server):
    """Рецензія: на 3G подія load приходить через секунди; якщо людина за цей час уже гортає (палець чи клавіатура), фокус
    (зі scrollIntoView) не повертає її до форми. Одна картинка тримається, доки не відбудеться дія, — load строго після неї.
    Контроль: без дії фокус приходить (інакше тест довів би лише, що фокусу нема взагалі)."""
    got = {}
    for how in ('touch', 'key', None):
        c = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        try:
            pg = c.new_page()
            held = []
            pg.route('**/*.webp*', lambda route: held.append(route) if not held else route.continue_())
            pg.goto(server['base'] + '/?tema=ukryttia#zapyt', wait_until='domcontentloaded')
            for _ in range(50):
                if held:
                    break
                pg.wait_for_timeout(50)
            assert held and pg.evaluate("document.readyState") != 'complete', how
            if how == 'touch':                                    # свайп пальцем (без «кліку» — фокус ніде не з'являється)
                cdp = c.new_cdp_session(pg)
                for kind, y in (('touchStart', 600), ('touchMove', 450), ('touchMove', 300), ('touchEnd', 300)):
                    cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [] if kind == 'touchEnd' else [{'x': 200, 'y': y}]})
            elif how == 'key':
                pg.keyboard.press('PageDown')
            held[0].continue_()
            pg.wait_for_load_state('load')
            pg.wait_for_timeout(800)
            got[how] = pg.evaluate("() => document.activeElement && document.activeElement.id")
        finally:
            c.close()
    assert got['touch'] != 'contact' and got['key'] != 'contact' and got[None] == 'contact', got


def test_the_offline_single_file_version_keeps_the_requisites_next_to_the_form():
    """Рецензія: автономна збірка переписувала весь опис заявки — реквізити зникали. Тепер переписується лише текст
    (#requestLeadText), рядок «Виконавець — …» поруч лишається."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    js = (root / 'web' / 'js' / 'site.js').read_text(encoding='utf-8')
    html = (root / 'web' / 'index.html').read_text(encoding='utf-8')
    assert "$('#requestLeadDescription').textContent" not in js and "$('#requestLeadText').textContent" in js
    assert re.search(r'id="requestLeadDescription"><span id="requestLeadText">[^<]+</span> Виконавець — <span data-legal>', html)
