"""Відтворення кліпів і стабільний кадр у браузері."""

import pytest
from playwright.sync_api import expect


def test_short_mobile_hero_keeps_playing_while_visible(page_factory):
    page = page_factory(375, 667, mobile=True)
    video = page.locator("#heroVideo")
    page.wait_for_function("() => document.querySelector('#heroVideo').currentTime > 0")
    assert page.locator("#hero").evaluate("node => getComputedStyle(node).position") == "relative"

    page.evaluate("scrollTo({top: 64, behavior: 'instant'})")
    page.wait_for_function("() => scrollY >= 60")
    page.wait_for_timeout(250)
    assert page.locator("#hero").evaluate("node => node.getBoundingClientRect().bottom > 300")
    assert not video.evaluate("node => node.paused")

    page.evaluate("scrollTo({top: document.querySelector('#roboty').offsetTop + 160, behavior: 'instant'})")
    page.wait_for_function("() => document.querySelector('#hero').getBoundingClientRect().bottom <= 0")
    page.wait_for_function("() => document.querySelector('#heroVideo').paused")
    page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
    page.wait_for_function("() => !document.querySelector('#heroVideo').paused")


def test_hero_initially_offscreen_attaches_on_return(page_factory):
    page = page_factory(init_script="""
        addEventListener('load', () => {
          scrollTo({top: document.querySelector('#roboty').offsetTop + 160, behavior: 'instant'});
        }, {once: true});
    """)
    page.wait_for_function("() => document.querySelector('#top').getBoundingClientRect().bottom <= 0")
    page.wait_for_timeout(1100)
    video = page.locator("#heroVideo")
    assert not video.evaluate("node => node.currentSrc")
    logo = page.locator("#logoAnim")
    assert logo.get_attribute("src") is None

    page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
    expect(video).to_have_attribute("data-ready", "1")
    expect(logo).to_have_attribute("src", "media/logo/plainbud-logo.webm")
    page.wait_for_function("() => document.querySelector('#heroVideo').currentTime > 0")
    page.wait_for_function("() => document.querySelector('#logoAnim').ended")
    expect(page.locator(".logo-hero")).not_to_have_class("logo-hero is-anim")


def test_card_keeps_photo_until_clip_can_play(page_factory):
    page = page_factory(init_script="""
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
          if (this.dataset.video === 'proof-amph') {
            this.dataset.blocked = '1';
            return Promise.reject(new DOMException('Test blocks the clip', 'NotAllowedError'));
          }
          return play.call(this);
        };
    """)
    card = page.locator("#reel .proof-card").first
    card.evaluate("node => node.scrollIntoView({behavior: 'instant', block: 'center'})")
    video = card.locator("video")
    expect(video).to_have_attribute("data-blocked", "1")
    assert not card.evaluate("node => node.classList.contains('is-playing')")
    expect(card.locator("img")).to_be_visible()


def test_cine_cancels_next_clip_when_leaving_scene(page_factory):
    page = page_factory()
    first = page.locator("#cine-karier")
    first.evaluate("node => node.scrollIntoView({behavior: 'instant', block: 'center'})")
    expect(page.locator("#masshtab")).to_have_attribute("data-cur", "karier")
    expect(page.locator("#masshtab video.is-on")).to_have_attribute("data-clip", "karier-w")

    page.evaluate("scrollTo({top: 0, behavior: 'instant'})")
    page.wait_for_function("() => document.querySelector('#masshtab').getBoundingClientRect().top > innerHeight")
    page.wait_for_timeout(1650)
    assert page.locator('#masshtab video[data-clip="zemlia-w"]').count() == 0
    assert page.locator("#masshtab video").evaluate_all("nodes => nodes.every(node => node.paused)")

    first.evaluate("node => node.scrollIntoView({behavior: 'instant', block: 'center'})")
    page.wait_for_function("() => !document.querySelector('#masshtab video.is-on').paused")


@pytest.mark.parametrize("reduced", [False, True])
def test_paused_track_is_a_pure_function_of_scroll(page_factory, reduced):
    """Пауза анімацій або «зменшення руху» (власник 11.12, iPhone: «не крутиться, а пливе»): без інерції й змазу, але
    ланцюг і зірочка прив'язані до прокрутки: хід ланцюга = y·beltRatio, Δθ = −(Δy·beltRatio + ΔX)/R, R = 9·крок/2π.
    Детерміновано: та сама прокрутка — той самий кадр, хоч би який шлях до неї."""
    page = page_factory(1440, 900, reduced=reduced)
    if not reduced:
        page.locator("#motionToggle").click()
    track = page.locator("#track")
    state = "() => ['--tx', '--rot', '--tp'].map(name => document.querySelector(name === '--rot' ? '.track__sprocket' : '.track__belt').style.getPropertyValue(name))"
    # Кадр після прокрутки — за подією, а не за 130 мс: рендер іде з requestAnimationFrame обробника scroll, і на
    # завантаженому раннері кадр може запізнитись, тоді читався б старий стан. Чекаємо scroll і два кадри після нього.
    go = lambda y: page.evaluate("""async y => { const y0 = scrollY, moved = new Promise(r => addEventListener('scroll', r, {once: true}));
        scrollTo({top: y, behavior: 'instant'}); if (scrollY !== y0) await moved;
        for (let i = 0; i < 2; i++) await new Promise(r => requestAnimationFrame(r));
        return (""" + state + """)(); }""", y)
    first = page.evaluate(state)
    still = go(517)
    tw, pitch, ratio = page.evaluate("[document.getElementById('track').clientWidth, window.PBTPhysics.PHYS.pitch, window.PBTPhysics.PHYS.beltRatio]")
    px = lambda v: float((v or '0').removesuffix('px'))
    deg = lambda v: float((v or '0').removesuffix('deg'))
    wrap = lambda d, m=360: (d + m / 2) % m - m / 2
    assert all(still) and all(first), (still, first)                  # змінні кадру є на власниках (.track__belt/.track__sprocket)
    assert float(still[2]) > float(first[2])
    assert abs(wrap(px(still[0]) - px(first[0]) + 517 * ratio, pitch)) < .02, (still, first)   # ланцюг іде за прокруткою
    expected = -(517 * ratio + (float(still[2]) - float(first[2])) * tw) / (9 * pitch) * 360
    turned = wrap(deg(still[1]) - deg(first[1]))
    assert abs(expected) > 1000 and abs(wrap(turned - wrap(expected))) < 1, (turned, expected)  # котиться як шестерня
    go(2900)
    again = go(517)
    assert again[0] == still[0] and abs(wrap(deg(again[1]) - deg(still[1]))) < .05, (again, still)

    if not reduced:
        page.locator("#motionToggle").click()
        page.wait_for_timeout(100)
        assert page.evaluate(state)[:2] == again[:2]
        page.evaluate("scrollTo({top: 867, behavior: 'instant'})")
        page.wait_for_function("(previous) => document.querySelector('.track__sprocket').style.getPropertyValue('--rot') !== previous", arg=still[1])
    assert track.get_attribute("aria-hidden") == "true"
