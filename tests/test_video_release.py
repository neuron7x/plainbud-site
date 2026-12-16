"""Відео поза екраном звільняє декодер (16.12, власник: на телефоні після паузи відео «не вантажаться»; WebKit падав,
коли внизу сторінки трималось 8 декодованих відео). Повернення — відео знову грає."""
import re

LOADED = "() => [...document.querySelectorAll('#jobs video, .cine__v')].filter(v => v.getAttribute('src') || v.querySelector('source') || v.readyState > 0).length"


def test_offscreen_videos_are_released_and_come_back_on_return(page_factory):
    pg = page_factory(390, 844, mobile=True)
    src = open('web/js/site.js', encoding='utf-8').read()
    assert re.search(r'const RELEASE_MS = (\d+)', src), 'звільнення відео поза екраном немає'
    release_ms = int(re.search(r'const RELEASE_MS = (\d+)', src).group(1))
    pg.locator('#jobs .job').first.scroll_into_view_if_needed()
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return v && !v.paused && v.readyState >= 2 }", timeout=20000)
    pg.locator('#masshtab').scroll_into_view_if_needed()
    pg.wait_for_timeout(2500)
    assert pg.evaluate(LOADED) >= 2                                   # до звільнення — накопичені
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_timeout(release_ms + 2500)
    assert pg.evaluate(LOADED) == 0, pg.evaluate(LOADED)              # усі поза екраном звільнені
    pg.locator('#jobs .job').first.scroll_into_view_if_needed()
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return v && !v.paused && v.readyState >= 2 }", timeout=20000)
    assert not [e for e in pg.errors if 'media/' not in e], pg.errors


def test_on_a_tall_phone_the_scale_clips_are_shown_whole_not_side_cropped(page_factory):
    pg = page_factory(390, 844, mobile=True)
    pg.locator('#masshtab').scroll_into_view_if_needed()
    pg.wait_for_function("() => [...document.querySelectorAll('.cine__v')].some(v => v.classList.contains('is-on'))", timeout=15000)
    pg.wait_for_timeout(1600)                                          # перехід 1,4 с
    box = pg.evaluate("""() => { const v = [...document.querySelectorAll('.cine__v')].find(x => x.classList.contains('is-on'));
      const s = document.querySelector('.cine__stage');                // розкладка без наїзду (transform)
      return {w: v.offsetWidth, h: v.offsetHeight, sw: s.clientWidth, sh: s.clientHeight, top: v.offsetTop}; }""")
    assert abs(box['w'] - box['sw']) <= 2 and abs(box['h'] - box['w'] * 16 / 9) <= 3, box   # кадр 9:16 цілий за шириною
    assert box['h'] < box['sh'], box                                                          # поля зверху й знизу
