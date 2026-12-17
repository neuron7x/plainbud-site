"""Перевірки першого екрана та читабельності заявки в основних станах."""
import pytest
from conftest import use_theme


def test_first_screen_separates_content_from_worksite_and_does_not_delay_catalogue(page_factory):
    page = page_factory(w=1440, h=900)
    title = page.locator('#heroTitle').bounding_box()
    assert 0 <= title['x'] <= 1440 * .10, title
    assert title['x'] + title['width'] <= 1440 * .56, title
    assert page.locator('#heroCenter a[href="#zapyt"]').is_visible()
    reel = page.locator('#masshtab')
    reel.wait_for(state='visible')
    page.wait_for_function("document.querySelector('#masshtab').classList.contains('is-pinned')")
    assert reel.bounding_box()['height'] <= 4.8 * 900


def test_short_phone_shows_correct_catalogue_statistics_with_unbroken_units(page_factory):
    page = page_factory(w=320, h=568, mobile=True)
    stats = page.locator('.hero__stats b')
    assert [value.replace('\xa0', ' ') for value in stats.all_inner_texts()] == ['32', '120 т', '60 т', '8']   # 8 категорій замість «9 областей» (15.12)
    wrapped = stats.evaluate_all("""items => items.flatMap(item => {
      const range = document.createRange();
      range.selectNodeContents(item);
      return range.getClientRects().length === 1 ? [] : [item.textContent];
    })""")
    assert wrapped == [], wrapped


@pytest.mark.parametrize('theme', ['sky', 'precision'])
def test_form_select_arrow_survives_focus(page_factory, theme):
    page = page_factory(reduced=True)
    use_theme(page, theme)
    select = page.locator('#method')
    arrow = select.evaluate("el => getComputedStyle(el).backgroundImage")
    assert 'gradient' in arrow, arrow
    select.focus()
    assert select.evaluate("el => getComputedStyle(el).backgroundImage") == arrow


@pytest.mark.parametrize('w,h,mobile,limit', [(1440, 900, False, 120), (390, 844, True, 72)])
def test_section_headings_have_one_moderate_top_rhythm(page_factory, w, h, mobile, limit):
    """Аудит 2: над заголовками розділів на ПК було 145–188 px порожнечі (спадок «лімба» Атмосфери, різний для
    розділів після темних). Тепер один ритм: відступ від верху розділу до заголовка однаковий і ≤ limit."""
    page = page_factory(w, h, mobile=mobile, reduced=True)
    gaps = page.evaluate("""() => [...document.querySelectorAll('main > section')].filter(s => s.querySelector(':scope .sec-head'))
      .map(s => Math.round(s.querySelector('.sec-head').getBoundingClientRect().top - s.getBoundingClientRect().top))""")
    assert len(gaps) == 7, gaps                                                        # 6 після прибрання «Де працюємо» + «Укриття» (17.12)
    assert max(gaps) <= limit and max(gaps) - min(gaps) <= 2, gaps



def test_hero_title_words_have_no_transition_delay(page_factory):
    """Аудит 2 (D7): LCP-елемент — слово заголовка героя (span.w), якому шар «Сталі» давав transition-delay .07–.28 с
    поверх 1,05 с виходу з-під маски — штучна затримка LCP на кожному візиті. Тепер усі слова без затримки."""
    page = page_factory(1440, 900)
    delays = page.evaluate("[...document.querySelectorAll('#heroTitle .w')].map(w => getComputedStyle(w).transitionDelay)")
    assert delays and all(d == '0s' for d in delays), delays



def test_hero_clip_is_requested_only_after_lcp_with_poster_first(page_factory):
    """Аудит 2 (D6): кліп героя (до 3,8 МБ) не має конкурувати з першим екраном. Постер і preload=none у розмітці;
    перший запит кліпу — не раніше першого запису LCP (браузер уже намалював найбільший елемент)."""
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / 'web' / 'index.html').read_text(encoding='utf-8')
    tag = html[html.index('<video class="hero__video"'):]
    tag = tag[:tag.index('>')]
    assert 'poster="media/video/hero-wide.webp' in tag and 'preload="none"' in tag and ' src=' not in tag
    page = page_factory(1440, 900)
    page.wait_for_function("() => !!document.getElementById('heroVideo').currentSrc", timeout=10000)
    # Запис Resource Timing з'являється, коли завантаження кліпу ЗАКІНЧИЛОСЬ (до 3,8 МБ): під навантаженням раннера currentSrc
    # уже є, а запису ще немає — тест бачив clip: [] (CI PR 190, 13.12). Чекаємо сам запис; startTime — момент запиту.
    page.wait_for_function("() => performance.getEntriesByType('resource').some(e => /media\\/video\\/hero-/.test(e.name) && !/\\.webp/.test(e.name))",
                           timeout=30000)
    timing = page.evaluate("""() => new Promise(done => new PerformanceObserver(list => {
        const lcp = list.getEntries()[0].startTime;
        const clip = performance.getEntriesByType('resource').filter(e => /media\\/video\\/hero-/.test(e.name) && !/\\.webp/.test(e.name));
        done({lcp, clip: clip.map(e => e.startTime)});
      }).observe({type: 'largest-contentful-paint', buffered: true}))""")
    assert timing['clip'], timing
    assert min(timing['clip']) >= timing['lcp'], timing


@pytest.mark.parametrize('w,h,mobile', [(820, 1180, True), (1440, 900, False)])
def test_hidden_header_is_not_left_as_a_sliver_target(page_factory, w, h, mobile):
    """Матриця станів PR #91: axe target-size (WCAG 2.2, 2.5.8) — після надсилання порожньої заявки шапка «Сталі»
    виїжджає за верхній край, а лого-посилання лишалось ціллю 152×2,2 px. Тепер схована шапка — visibility:hidden
    (після виїзду), і порушень target-size немає; при поверненні шапка знову видима."""
    from pathlib import Path
    page = page_factory(w, h, mobile=mobile, reduced=True, bypass_csp=True)
    page.locator('#send').click()
    page.evaluate("window.scrollBy(0, 400)")
    page.wait_for_function("document.getElementById('nav').classList.contains('is-hidden')")
    page.wait_for_timeout(700)
    assert page.evaluate("getComputedStyle(document.getElementById('nav')).visibility") == 'hidden'
    page.add_script_tag(path=str(Path(__file__).resolve().parent / 'vendor' / 'axe.min.js'))
    bad = page.evaluate("""async () => (await axe.run(document, {runOnly: {type: 'rule', values: ['target-size']}}))
      .violations.flatMap(v => v.nodes.map(n => n.target.join(' ')))""")
    assert bad == [], bad
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_function("!document.getElementById('nav').classList.contains('is-hidden')")
    assert page.evaluate("getComputedStyle(document.getElementById('nav')).visibility") == 'visible'


def test_first_screen_on_a_phone_offers_the_map_request_in_one_tap(page_factory):
    """16.12 (власник): «чому на сайті нема карти, а треба окреме посилання?» — заявка на карті на першому екрані."""
    page = page_factory(390, 844, mobile=True, reduced=True)
    link = page.locator('#heroCenter a[href="karta/"]')
    assert link.count() == 1 and link.is_visible(), 'на першому екрані немає входу в заявку на карті'
    assert link.inner_text().strip() == 'Показати на карті'
    box = link.bounding_box()
    assert box['y'] + box['height'] <= 844 and box['height'] >= 44            # без прокрутки; ціль дотику ≥ 44 px
