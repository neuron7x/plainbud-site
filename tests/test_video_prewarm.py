"""Відео карток робіт вантажиться наперед, на підході (18.12, власник: «секундні затримки, коли прилистую»).

Вимір до правки (390×844 @2, 4G 150 мс / 1,25 МБ/с, через тунель): запит кліпу стартував у мить ≥45 % видимості,
до руху — 189–663 мс (медіана 291). Інваріанти правки:
  П1 картка в межах екрана під видимою областю вже під'єднана й вантажиться, але НЕ грає;
  П2 наперед — лише одна, найближча (Safari падав від кількості декодерів, 16.12);
  П3 без дозволу на відео (reduced-motion, пауза кнопкою, Save-Data, слабкий пристрій) — нічого не вантажиться;
  П4 видима — грає (як і раніше); пройдені звільняються (tests/test_video_release.py)."""
import pytest

ATTACHED = """() => [...document.querySelectorAll('#jobs .job')].map(c => { const v = c.querySelector('video');
  return {id: v.dataset.video, on: !!(v.getAttribute('src') || v.querySelector('source')), paused: v.paused,
          playing: c.classList.contains('is-playing'), top: Math.round(c.getBoundingClientRect().top)}; })"""


def _just_above_first_card(pg, gap=0.5):
    """Перша картка — на gap екрана нижче видимої області (у ближній зоні, але не видима)."""
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate(f"""() => {{ const c = document.querySelector('#jobs .job');
        scrollTo(0, c.getBoundingClientRect().top + scrollY - innerHeight * {1 + gap}); }}""")
    pg.wait_for_timeout(600)


def test_the_next_card_is_attached_ahead_but_does_not_play(page_factory):
    pg = page_factory(390, 844, mobile=True)
    _just_above_first_card(pg)
    cards = pg.evaluate(ATTACHED)
    first = cards[0]
    assert first['top'] > 844, cards                                   # передумова: картка ще під екраном
    assert first['on'], f'картку на підході не під\'єднано заздалегідь: {cards}'
    assert first['paused'] and not first['playing'], first              # П1: вантажиться, але не грає
    pg.wait_for_function("() => document.querySelector('#jobs video').readyState >= 2", timeout=15000)   # дані прийшли наперед
    pg.locator('#jobs .job').first.scroll_into_view_if_needed()
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return !v.paused && v.readyState >= 3 }", timeout=10000)


def test_only_the_nearest_card_is_attached_ahead(page_factory):
    pg = page_factory(390, 844, mobile=True)
    _just_above_first_card(pg, gap=0.05)                                # у зоні дві-три картки
    cards = pg.evaluate(ATTACHED)
    near = [c for c in cards if 844 < c['top'] < 844 * 2]
    assert len(near) >= 2, cards                                        # передумова: кандидатів кілька
    ahead = [c['id'] for c in cards if c['on'] and c['top'] > 844]
    assert ahead == [near[0]['id']], (ahead, cards)                     # П2: рівно одна, найближча


@pytest.mark.parametrize('how', ['reduced', 'paused_by_button'])
def test_no_prefetch_without_permission_to_play_video(page_factory, how):
    pg = page_factory(390, 844, mobile=True, reduced=(how == 'reduced'))
    if how == 'paused_by_button':
        pg.locator('#motionToggle').click()
        pg.wait_for_timeout(200)
    _just_above_first_card(pg)
    cards = pg.evaluate(ATTACHED)
    assert not any(c['on'] for c in cards), cards                       # П3


def test_a_card_leaving_at_the_top_does_not_take_the_slot_from_the_next_one(page_factory):
    """Картка, що вже йде вгору (видима < 45 %, top < 0), — не «наступна»: наперед вантажиться та, що під екраном."""
    pg = page_factory(390, 844, mobile=True)
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate("""() => { const c = document.querySelector('#jobs .job'), r = c.getBoundingClientRect();
        scrollTo(0, r.top + scrollY + r.height * 0.7); }""")                 # перша: 30 % видно, верх за екраном
    pg.wait_for_timeout(700)
    cards = pg.evaluate(ATTACHED)
    assert cards[0]['top'] < 0 and not cards[0]['playing'], cards             # передумова: перша йде вгору, не грає
    nxt = next(c for c in cards if c['top'] >= 0 and not c['playing'])        # наступна, ще не видима на 45 %
    ahead = [c['id'] for c in cards if c['on'] and c['paused'] and not c['playing']]
    assert ahead == [nxt['id']], f'наперед має вантажитись {nxt["id"]}: {cards}'


# --- рецензія PR 291 (ВІДХИЛЕНО: Д1–Д3): плавне гортання, межа під'єднаних, пауза ---

ALL_CLIPS = "() => [...document.querySelectorAll('#jobs video, #reel video')].filter(v => v.getAttribute('src') || v.querySelector('source')).length"


def _glide(pg, px_per_frame, until_y=None):
    """Плавне гортання через rAF (як палець). Повертає порушення інваріанта меж під'єднаних кліпів на кожному кадрі:
    під'єднано ≤ max(4, видимих ≥ 45 % + 1). Видимі грають і не звільняються (на телефоні «Доказів» видно до 4 разом).
    IntersectionObserver за специфікацією повідомляє в НАСТУПНОМУ кадрі — тож «видимих» = максимум за цей і попередній
    кадр (рівно один кадр запізнення, не більше)."""
    return pg.evaluate("""([step, untilY]) => new Promise(res => {
        document.documentElement.style.scrollBehavior = 'auto';
        const bad = []; let prevVis = 0; const target = untilY ?? (document.documentElement.scrollHeight - innerHeight);
        const cards = [...document.querySelectorAll('#jobs .job, #reel .proof-card')].filter(c => c.querySelector('video'));
        const tick = () => {
          let on = 0, vis = 0;
          cards.forEach(c => { const v = c.querySelector('video'), r = c.getBoundingClientRect();
            if (v.getAttribute('src') || v.querySelector('source')) on++;
            const seen = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
            if (r.height && seen / r.height >= .45) vis++; });
          if (on > Math.max(4, Math.max(vis, prevVis) + 1)) bad.push([Math.round(scrollY), on, vis]);
          prevVis = vis;
          if (scrollY >= target - 1) return res(bad);
          scrollTo(0, Math.min(target, scrollY + step)); requestAnimationFrame(tick); };
        requestAnimationFrame(tick); })""", [px_per_frame, until_y])


def test_smooth_scroll_keeps_the_slot_for_the_next_card_not_the_one_leaving(page_factory):
    """Д1: при плавному гортанні картка, що йде вгору (< 45 %), лишалась «наступною» — справжня наступна звільнялась."""
    pg = page_factory(390, 844, mobile=True)
    target = pg.evaluate("(() => { const r = document.querySelector('#jobs .job').getBoundingClientRect(); return r.top + scrollY + r.height * 0.7; })()")
    _glide(pg, 40, until_y=target)
    pg.wait_for_timeout(9500)                                            # довше за RELEASE_MS
    cards = pg.evaluate(ATTACHED)
    nxt = next(c for c in cards if c['top'] >= 0 and not c['playing'])
    assert nxt['on'], f'наступна {nxt["id"]} звільнена, слот у пройденої: {cards}'
    assert not cards[0]['on'], f'пройдена {cards[0]["id"]} тримає декодер: {cards}'


@pytest.mark.parametrize('speed', [30, 60, 90, 150])
def test_attached_clips_never_exceed_the_cap_at_any_scroll_speed(page_factory, speed):
    """Д2 (і стара вада): швидке гортання під'єднувало всі 11 кліпів, Safari падав від 8 (16.12)."""
    pg = page_factory(390, 844, mobile=True)
    bad = _glide(pg, speed)
    assert not bad, f'{speed} px/кадр: кадри (scrollY, під\'єднано, видимих) понад межу: {bad[:5]}'


def test_pausing_releases_the_prewarmed_clip_and_unpausing_restores_it(page_factory):
    """Д3: після паузи картка наперед лишалась під'єднаною з preload=auto і довантажувала кліп; K3: зняття паузи — знову наперед."""
    pg = page_factory(390, 844, mobile=True)
    _just_above_first_card(pg)
    assert pg.evaluate(ATTACHED)[0]['on']                                # передумова: наперед під'єднано
    pg.locator('#motionToggle').click(); pg.wait_for_timeout(300)
    assert not pg.evaluate(ATTACHED)[0]['on'], 'під паузою кліп наперед далі вантажиться'
    pg.locator('#motionToggle').click(); pg.wait_for_timeout(300)
    assert pg.evaluate(ATTACHED)[0]['on'], 'після зняття паузи наперед не відновлено'
