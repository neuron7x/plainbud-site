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
