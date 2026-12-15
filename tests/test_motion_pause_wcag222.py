"""WCAG 2.2.2 «Призупинити, зупинити, сховати»: рух, що стартує сам і триває довше 5 с, має засіб паузи.

Засіб на сайті — кнопка «Призупинити анімації» (#motionToggle) і системне prefers-reduced-motion. Інваріант:
після натискання (і з reduced-motion від початку) не біжить жодна CSS-анімація з тривалістю > 5 с (нескінченна
теж) і не грає жодне відео. Короткі одноразові появи (≤ 5 с) дозволені — їх 2.2.2 не охоплює.
"""
LONG_RUNNING = """() => document.getAnimations().filter(a => {
  const t = a.effect && a.effect.getTiming ? a.effect.getTiming() : null; if (!t || a.playState !== 'running') return false;
  const total = (Number(t.duration) || 0) * (t.iterations === Infinity ? Infinity : (t.iterations || 1)) + (t.delay || 0);
  return total > 5000; }).map(a => (a.animationName || a.constructor.name) + ' @ ' + (a.effect.target && (a.effect.target.id || a.effect.target.className)))"""
PLAYING = "() => [...document.querySelectorAll('video')].filter(v => !v.paused && !v.ended).map(v => v.id || v.currentSrc.split('/').pop())"


def _tour(pg):
    for sel in ('#hero', '#roboty', '#tekhnika', '#cina', '#dokaz', '#geo', '#zapyt', '#hero'):
        if pg.locator(sel).count():
            pg.evaluate(f"document.querySelector('{sel}').scrollIntoView({{behavior:'instant'}})")
            pg.wait_for_timeout(400)


def test_pause_control_stops_every_long_motion(page_factory):
    pg = page_factory(1440, 900)
    _tour(pg)
    btn = pg.locator('#motionToggle')
    btn.wait_for(state='visible', timeout=10000)                          # засіб паузи мусить бути доступним
    btn.click()
    pg.wait_for_timeout(300)
    assert btn.get_attribute('aria-pressed') == 'true'
    _tour(pg)                                                             # і після паузи нічого не оживає прокруткою
    assert pg.evaluate(LONG_RUNNING) == []
    assert pg.evaluate(PLAYING) == []


def test_reduced_motion_never_starts_long_motion(page_factory):
    pg = page_factory(1440, 900, reduced=True)
    _tour(pg)
    assert pg.evaluate(LONG_RUNNING) == []
    assert pg.evaluate(PLAYING) == []
