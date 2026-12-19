"""Стрічки на телефоні (власник 19.12: макет v2 після рев'ю — «виконуй фінальні штрихи»).

Умови спростування: (1) на 390 px каталог чи матеріали лишились вертикальним стовпцем (сторінка > 22 екрани); «Роботи» — вертикально
(відео з попереднім розігрівом розраховане на вертикальне гортання);
(2) перша картка техніки разом із «У заявку» не вміщається над нижньою панеллю з запасом 12 px; (3) немає кнопок ← / →
чи лічильника «N / M», або вони не рухають стрічку; (4) фільтр не скидає стрічку на «1 / N» нового набору; (5) стрілки
клавіатури не працюють на сфокусованій стрічці; (6) хоч одна категорія за межами екрана (друга вісь гортання);
(7) на ПК з'явилась стрічка, кнопки чи зайва зупинка Tab."""


def _phone(page_factory):
    return page_factory(w=390, h=844, mobile=True, reduced=True)


def counter(pg, box):
    return pg.evaluate(f"document.querySelector('{box} + .rail .rail__n').textContent")


def test_phone_page_is_compact_and_every_category_is_on_screen(page_factory):
    pg = _phone(page_factory)
    got = pg.evaluate("""() => ({screens: document.documentElement.scrollHeight / innerHeight,
      rails: ['#park', '#mats .tiles'].map(s => { const b = document.querySelector(s); return b.scrollWidth > b.clientWidth + 100; }),
      chipsOut: [...document.querySelectorAll('#chips .chip')].filter(c => { const r = c.getBoundingClientRect(); return r.left < 0 || r.right > innerWidth; }).length,
      chips: document.querySelectorAll('#chips .chip').length})""")
    assert got['rails'] == [True, True], got
    assert pg.evaluate("document.querySelector('#jobs').scrollWidth <= document.querySelector('#jobs').clientWidth + 1"), 'роботи — вертикально (відео)'
    assert got['screens'] <= 22, got                                   # було 41,4 екрана
    assert got['chips'] == 9 and got['chipsOut'] == 0, got


def test_first_catalog_card_with_its_request_button_fits_above_the_dock(page_factory):
    pg = _phone(page_factory)
    pg.evaluate("window.scrollTo(0, document.querySelector('#park').getBoundingClientRect().top + scrollY - 12)")
    pg.wait_for_timeout(200)
    btn, dock = pg.evaluate("""() => [document.querySelector('#park .unit .btn--sm').getBoundingClientRect().bottom,
                                       document.querySelector('.dock').getBoundingClientRect().top]""")
    assert btn <= dock - 12, (btn, dock)


def test_buttons_counter_filter_and_keyboard_drive_the_catalog_rail(page_factory):
    pg = _phone(page_factory)
    assert counter(pg, '#park') == '1 / 32'
    assert pg.locator('#park + .rail .rail__btn').first.is_disabled()
    pg.locator('#park + .rail .rail__btn').nth(1).click()
    pg.wait_for_timeout(300)
    assert counter(pg, '#park') == '2 / 32'
    assert not pg.locator('#park + .rail .rail__btn').first.is_disabled()
    pg.locator('#chips .chip[data-cat="amph"]').click()
    for _ in range(30):                                                # фільтр застосовується кадром пізніше (INP)
        if counter(pg, '#park') == '1 / 4':
            break
        pg.wait_for_timeout(100)
    assert counter(pg, '#park') == '1 / 4'
    pg.locator('#park').focus()
    pg.keyboard.press('ArrowRight')
    pg.wait_for_timeout(300)
    assert counter(pg, '#park') == '2 / 4'
    assert pg.evaluate("[document.querySelector('#park').getAttribute('role'), document.querySelector('#park').getAttribute('aria-label')]") == ['region', 'Техніка']


def test_materials_rail_counts_its_own_cards(page_factory):
    pg = _phone(page_factory)
    assert counter(pg, '#mats .tiles') == f"1 / {pg.evaluate('document.querySelectorAll(\"#mats .tile\").length')}"


def test_desktop_keeps_the_grid_without_rail_controls_or_extra_tab_stops(page_factory):
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    got = pg.evaluate("""() => ({rail: [...document.querySelectorAll('.rail')].map(r => getComputedStyle(r).display),
      park: getComputedStyle(document.querySelector('#park')).display, tab: document.querySelector('#park').getAttribute('tabindex')})""")
    assert set(got['rail']) == {'none'} and got['park'] == 'grid' and got['tab'] is None, got
