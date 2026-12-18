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
    """Плавне гортання через rAF (як палець). Повертає кадри, де під'єднано БІЛЬШЕ ОДНІЄЇ картки, яку ще не бачили
    (≥ 45 %) з моменту під'єднання. У базі під'єднана картка завжди бачена, тож «≤ 1 непобачена» ⇔ пік ≤ базовий + 1.
    IntersectionObserver повідомляє в наступному кадрі — видимість рахується з одним кадром запізнення."""
    return pg.evaluate("""([step, untilY]) => new Promise(res => {
        document.documentElement.style.scrollBehavior = 'auto';
        const bad = [], seen = new WeakSet(); let prevVis = new Set();
        const target = untilY ?? (document.documentElement.scrollHeight - innerHeight);
        const cards = [...document.querySelectorAll('#jobs .job, #reel .proof-card')].filter(c => c.querySelector('video'));
        const tick = () => {
          const vis = new Set(); let unseen = [];
          cards.forEach(c => { const v = c.querySelector('video'), r = c.getBoundingClientRect();
            const on = !!(v.getAttribute('src') || v.querySelector('source'));
            const shown = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
            if (r.height && shown / r.height >= .45) vis.add(c);
            if (!on) seen.delete(c);
            if (on && (vis.has(c) || prevVis.has(c))) seen.add(c);
            if (on && !seen.has(c)) unseen.push(v.dataset.video); });
          if (unseen.length > 1) bad.push([Math.round(scrollY), unseen]);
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


@pytest.mark.parametrize('vw,vh,speed', [(390, 844, 20), (390, 844, 60), (390, 844, 150), (1440, 900, 60), (1440, 900, 150)])
def test_at_most_one_unseen_card_clip_is_attached_at_any_speed(page_factory, vw, vh, speed):
    """Рецензія PR 291: наперед не має додавати декодерів понад базу більше ніж на один (Safari падав, 16.12)."""
    pg = page_factory(vw, vh, mobile=vw < 700)
    bad = _glide(pg, speed)
    assert not bad, f'{vw}×{vh}, {speed} px/кадр: кадри з > 1 непобаченим кліпом: {bad[:5]}'


def test_returning_to_a_card_seen_seconds_ago_is_warm(page_factory):
    """Н1 (раунд 2): межа з витісненням звільняла щойно бачену картку — повернення через кілька секунд було з постером.
    Відтворення рецензента: від першої картки плавно (20 px/кадр) до четвертої на 25 % від верху."""
    pg = page_factory(390, 844, mobile=True)
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate("document.querySelector('#jobs .job').scrollIntoView({block: 'center'})")
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return !v.paused && v.readyState >= 3 }", timeout=15000)
    _glide(pg, 20, until_y=pg.evaluate("document.querySelectorAll('#jobs .job')[3].getBoundingClientRect().top + scrollY - innerHeight * 0.25"))
    pg.wait_for_timeout(1500)                                              # < RELEASE_MS
    on = pg.evaluate("(() => { const v = document.querySelector('#jobs video'); return !!(v.getAttribute('src') || v.querySelector('source')); })()")
    assert on, 'щойно бачену картку звільнено до RELEASE_MS — повернення буде холодним'


@pytest.mark.parametrize('vw,vh,section,offset,amp', [(1440, 900, '#jobs', 0, 200), (1440, 900, '#jobs', 300, 200),
                                                      (390, 844, '#reel', 0, 150), (390, 844, '#reel', 300, 150)])
def test_no_attach_release_churn_at_the_visibility_boundary(page_factory, vw, vh, section, offset, amp):
    """Н2 (раунд 2): коливання ±amp навколо позиції від'єднувало й під'єднувало кліпи (на відхиленій версії: 18–39 разів
    за 20 коливань — ці самі позиції)."""
    pg = page_factory(vw, vh, mobile=vw < 700)
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate(f"scrollTo(0, document.querySelector('{section}').getBoundingClientRect().top + scrollY + {offset})")
    pg.wait_for_timeout(1200)
    pg.evaluate("""() => { window.__churn = 0; document.querySelectorAll('#jobs video, #reel video')
        .forEach(v => v.addEventListener('emptied', () => window.__churn++)); }""")
    y = pg.evaluate("scrollY")
    for k in range(20):
        pg.evaluate(f"scrollTo(0, {y} + {amp if k % 2 else -amp})"); pg.wait_for_timeout(250)
    assert pg.evaluate("window.__churn") == 0, f'кліпи звільнялись при коливанні: {pg.evaluate("window.__churn")}'


def test_pausing_releases_the_prewarmed_clip_and_unpausing_restores_it(page_factory):
    """Д3: після паузи картка наперед лишалась під'єднаною з preload=auto і довантажувала кліп; K3: зняття паузи — знову наперед."""
    pg = page_factory(390, 844, mobile=True)
    _just_above_first_card(pg)
    assert pg.evaluate(ATTACHED)[0]['on']                                # передумова: наперед під'єднано
    pg.locator('#motionToggle').click(); pg.wait_for_timeout(300)
    assert not pg.evaluate(ATTACHED)[0]['on'], 'під паузою кліп наперед далі вантажиться'
    pg.locator('#motionToggle').click(); pg.wait_for_timeout(300)
    assert pg.evaluate(ATTACHED)[0]['on'], 'після зняття паузи наперед не відновлено'


def test_release_timer_counts_from_leaving_view_not_from_the_last_sync(page_factory):
    """Таймер звільнення стартує, коли картка пішла з виду (< 45 %), і не продовжується пізнішими подіями (повний вихід
    за край, зміна ближньої зони). Інакше картка жила довше, ніж у базі, і пік під'єднаних зростав на 1."""
    pg = page_factory(390, 844, mobile=True)
    src = open('web/js/site.js', encoding='utf-8').read()
    import re
    release_ms = int(re.search(r'const RELEASE_MS = (\d+)', src).group(1))
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    first = "document.querySelector('#jobs .job')"
    pg.evaluate(f"{first}.scrollIntoView({{block: 'center'}})")
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return !v.paused && v.readyState >= 3 }", timeout=15000)
    pg.evaluate(f"(() => {{ const r = {first}.getBoundingClientRect(); scrollBy(0, r.top + r.height * 0.7); }})()")   # 30 % видно
    pg.wait_for_timeout(release_ms - 3000)
    pg.evaluate(f"(() => {{ const r = {first}.getBoundingClientRect(); scrollBy(0, r.bottom + 50); }})()")   # повний вихід
    pg.wait_for_timeout(3000 + 1500)                                       # від виходу з виду минуло RELEASE_MS + 1,5 с
    on = pg.evaluate("(() => { const v = document.querySelector('#jobs video'); return !!(v.getAttribute('src') || v.querySelector('source')); })()")
    assert not on, 'таймер звільнення продовжено пізнішою подією — картка живе довше за RELEASE_MS від виходу з виду'


def test_a_prewarmed_card_jumped_over_unseen_is_released_at_once(page_factory):
    """Стрибок через картку (посилання з меню, якір): наперед під'єднану і НЕ побачену картку тримати 8 с нема чого — у базі
    вона не була б під'єднана взагалі. Звільняється одразу."""
    pg = page_factory(390, 844, mobile=True)
    _just_above_first_card(pg)
    assert pg.evaluate(ATTACHED)[0]['on']                                   # передумова: наперед під'єднано
    pg.evaluate("scrollTo(0, document.querySelector('#reel').getBoundingClientRect().top + scrollY)")   # стрибок униз
    pg.wait_for_timeout(2200)                                                # > UNSEEN_RELEASE_MS (1,5 с), ≪ RELEASE_MS
    assert not pg.evaluate(ATTACHED)[0]['on'], 'проскочену непобаченою картку тримають — зайвий декодер на 8 с'


# --- рецензія PR 291 (раунд 3, Н3/Н4): пакет подій і непобачені при стрибках ---

TRACK = """() => { window.__seen = new Set(); window.__peakUnseen = 0; const cards = [...document.querySelectorAll('#jobs .job, #reel .proof-card')];
  const tick = () => { let unseen = 0; cards.forEach(c => { const r = c.getBoundingClientRect(), v = c.querySelector('video');
      if (r.height && Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)) / r.height >= .45) window.__seen.add(c);
      if (v && (v.getAttribute('src') || v.querySelector('source')) && !window.__seen.has(c)) unseen++; });
    window.__peakUnseen = Math.max(window.__peakUnseen, unseen);
    window.__track = requestAnimationFrame(tick); }; tick(); }"""
UNSEEN_ON = """() => [...document.querySelectorAll('#jobs .job, #reel .proof-card')].filter(c => { const v = c.querySelector('video');
  return v && (v.getAttribute('src') || v.querySelector('source')) && !window.__seen.has(c); }).map(c => c.querySelector('video').dataset.video)"""


def _above(pg, section, screens):
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate(f"scrollTo(0, document.querySelector('{section}').getBoundingClientRect().top + scrollY - innerHeight * {screens})")
    pg.wait_for_timeout(900)


@pytest.mark.parametrize('vw,vh', [(2560, 1440), (1440, 900), (390, 844)])
def test_menu_jump_does_not_cascade_unseen_clips(page_factory, vw, vh):
    """Н3: ряд «Доказів» виходить із зони в одному пакеті подій — кожна подія по черзі робила «наступною» вже вилучену
    картку (на 2560×1440: 11 під'єднаних проти 5 у базі). Відтворення рецензента: 1,5 екрана над «Доказами», клік у меню
    на «Роботи» з плавним гортанням сайту."""
    pg = page_factory(vw, vh, mobile=vw < 700)
    _above(pg, '#reel', 1.5)
    pg.evaluate("document.documentElement.style.scrollBehavior = ''")       # плавне гортання сайту, як у людини
    pg.evaluate(TRACK)
    pg.evaluate("""() => { const a = document.querySelector('a[href="#roboty"]'); a.click(); }""")
    pg.wait_for_timeout(2500 + 1500)                                         # анімація + UNSEEN_RELEASE_MS
    unseen, peak = pg.evaluate(UNSEEN_ON), pg.evaluate("window.__peakUnseen")
    assert len(unseen) <= 1, f'{vw}×{vh}: під\'єднані непобачені після стрибка: {unseen}'
    # під час стрибка: стара непобачена чекає UNSEEN_RELEASE_MS + нова наступна = 2; каскад давав ≥ 3 (кліпи вже вантажились)
    assert peak <= 2, f'{vw}×{vh}: пік непобачених під час стрибка {peak} — каскад у пакеті подій'


@pytest.mark.parametrize('vw,vh', [(1440, 900), (390, 844)])
def test_jump_up_releases_the_prewarmed_unseen_card_left_below(page_factory, vw, vh):
    """Н4: непобачена картка, що вийшла з зони ВНИЗ (стрибок угору), трималась 8 с — 2 непобачені разом."""
    pg = page_factory(vw, vh, mobile=vw < 700)
    _above(pg, '#reel', 1.5)
    pg.evaluate(TRACK)
    _above(pg, '#jobs', 1.5)                                                 # стрибок угору
    pg.wait_for_timeout(2200)
    unseen = pg.evaluate(UNSEEN_ON)
    assert len(unseen) <= 1, f'{vw}×{vh}: {unseen}'


def test_a_released_card_counts_as_unseen_again(page_factory):
    """Звільнена картка знову «непобачена»: якщо її знову вантажать наперед і проскакують, — коротке звільнення, а не 8 с
    (вижилий мутант рецензента N4: releaseVideo не скидав «бачену»)."""
    pg = page_factory(390, 844, mobile=True)
    pg.evaluate("document.documentElement.style.scrollBehavior = 'auto'")
    pg.evaluate("document.querySelector('#jobs .job').scrollIntoView({block: 'center'})")
    pg.wait_for_function("() => { const v = document.querySelector('#jobs video'); return !v.paused && v.readyState >= 3 }", timeout=15000)
    pg.evaluate("scrollTo(0, document.querySelector('#reel').getBoundingClientRect().top + scrollY)")
    pg.wait_for_timeout(8000 + 1500)                                         # RELEASE_MS + запас: звільнена
    assert not pg.evaluate(ATTACHED)[0]['on']
    _just_above_first_card(pg)                                               # знову наперед (непобачена)
    assert pg.evaluate(ATTACHED)[0]['on']
    pg.evaluate("scrollTo(0, document.querySelector('#reel').getBoundingClientRect().top + scrollY)")   # проскок униз
    pg.wait_for_timeout(2200)
    assert not pg.evaluate(ATTACHED)[0]['on'], 'раніше бачена й звільнена картка тримається 8 с після проскоку'
