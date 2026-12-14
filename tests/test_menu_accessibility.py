"""WCAG 2.2 AA: мобільне меню кероване з клавіатури й не пропускає фокус на фон."""


def test_mobile_menu_exposes_modal_semantics_and_return_focus(page_factory):
    pg = page_factory(390, 844, mobile=True, reduced=True)
    pg.click(".burger")
    assert pg.get_attribute("#menu", "role") == "dialog"
    assert pg.get_attribute("#menu", "aria-modal") == "true"
    assert pg.get_attribute(".burger", "aria-expanded") == "true"
    assert pg.evaluate("document.querySelector('#main').inert && document.querySelector('.foot').inert && document.querySelector('#nav').inert")
    assert pg.evaluate("document.activeElement.id") == "menuClose"
    size = pg.locator("#menuClose").bounding_box()
    assert size["width"] >= 44 and size["height"] >= 44

    pg.keyboard.press("Shift+Tab")
    assert pg.evaluate("document.activeElement.closest('#menu') !== null")
    assert pg.evaluate("document.activeElement.tagName") == "A"
    pg.keyboard.press("Tab")
    assert pg.evaluate("document.activeElement.id") == "menuClose"

    pg.keyboard.press("Escape")
    assert pg.locator("#menu").is_hidden()
    assert pg.evaluate("document.activeElement.classList.contains('burger')")
    assert pg.get_attribute(".burger", "aria-expanded") == "false"
    assert pg.evaluate("!document.querySelector('#main').inert && !document.querySelector('.foot').inert && !document.querySelector('#nav').inert")
    assert pg.evaluate("document.body.style.overflow") == ""


def test_menu_link_closes_dialog_and_focuses_destination(page_factory):
    pg = page_factory(390, 844, mobile=True, reduced=True)
    pg.click(".burger")
    pg.click('#menu a[href="#tekhnika"]')
    pg.wait_for_timeout(100)
    assert pg.locator("#menu").is_hidden()
    assert pg.evaluate("document.activeElement.id") == "tekhnika"
    assert pg.evaluate("!document.getElementById('main').inert")


def test_menu_closes_if_viewport_changes_to_desktop(page_factory):
    pg = page_factory(390, 844, mobile=True)
    pg.click(".burger")
    pg.set_viewport_size({"width": 1280, "height": 800})
    # main 5654d41 (CI 14.12): фіксовані 300 мс під навантаженням раннера не встигали за подією resize → «assert False».
    # Чекаємо сам стан (до 10 с); властивість та сама.
    pg.locator("#menu").wait_for(state="hidden", timeout=10000)        # без eval рядка: CSP сторінки його забороняє
    assert pg.locator("#menu").is_hidden()
    assert pg.evaluate("!document.querySelector('#nav').inert")


def test_opening_the_menu_skips_rendering_the_page_beneath_without_moving_it(page_factory):
    """Аудит 13.12 (Ф1): під непрозорим меню основа не малюється (content-visibility: hidden з точним розміром) — так
    відкриття не перераховує стилі всієї сторінки (INP 224–496 → 3–11 мс при 4× CPU). Прокрутка й висота документа
    ті самі; після закриття основа знову видима."""
    pg = page_factory(390, 844, mobile=True, reduced=True)
    pg.evaluate("window.scrollTo(0, 3000)")
    before = pg.evaluate("[Math.round(scrollY), document.documentElement.scrollHeight]")
    pg.evaluate("document.querySelector('.burger').click()")              # шапка прихована прокруткою вниз — клік скриптом
    assert pg.evaluate("getComputedStyle(document.getElementById('main')).contentVisibility") == "hidden"
    assert pg.evaluate("[Math.round(scrollY), document.documentElement.scrollHeight]") == before
    pg.keyboard.press("Escape")
    assert pg.evaluate("getComputedStyle(document.getElementById('main')).contentVisibility") == "visible"
    assert pg.evaluate("[Math.round(scrollY), document.documentElement.scrollHeight]") == before
