"""Сторінка /karta/ — КЛІЄНТСЬКА ВОРОНКА (рішення власника 15.12): карта → послуга → місце → обсяг → телефон →
«Заявку прийнято». Інструмент логіста (км від бази, трал, осі, норми, плата, ізохрони, шари) з публічної сторінки
прибрано — він живе в картці CRM. Рушій і тайли — підставні (порожній PMTiles). MapLibre під суворою CSP і Trusted
Types; жодного порушення й жодного 4xx у сценарії. Стиль «Денна сталь» перевіряється на зібраному стилі."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect
import struct

from test_geo_api import PLACES, Engine
from test_leads import srv  # noqa: F401

LINE = [(49.5883, 34.5514), (49.7, 35.0), (49.9935, 36.2304)]

# Рядки інструмента логіста: жодного не має лишитись на публічній сторінці (рішення власника 15.12).
NO_LOGIST = ('Від бази', 'Автопоїзд', 'автопоїзд', 'трал', 'Трал', 'вісь', 'Осей', 'осі', 'Курс євро', 'Подача',
             'Маршрут легкового', 'км/год', 'Лист маршруту', 'Державна плата', 'постанова', 'Габарити', 'ізохрон',
             'Зона досяжності', 'Легковий', 'Негабарит', 'дозвіл')


def polyline6(points):
    out, prev = [], (0, 0)
    for lat, lon in points:
        cur = (round(lat * 1e6), round(lon * 1e6))
        for d in (cur[0] - prev[0], cur[1] - prev[1]):
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 0x20:
                out.append(chr((0x20 | (d & 0x1f)) + 63)); d >>= 5
            out.append(chr(d + 63))
        prev = cur
    return ''.join(out)


def empty_pmtiles():
    """Валідний PMTiles v3 без жодного тайла: заголовок 127 байтів, порожній кореневий каталог, метадані {}."""
    root, meta = b'\x00', b'{}'
    e7 = lambda v: int(v * 1e7)   # noqa: E731
    head = b'PMTiles' + struct.pack('<B8Q3Q4B2B4iB2i', 3, 127, len(root), 127 + len(root), len(meta), 0, 0, 127 + len(root) + len(meta), 0,
                                    0, 0, 0, 1, 1, 1, 1, 0, 14, e7(22), e7(44), e7(40.5), e7(52.6), 5, e7(31.4), e7(48.9))
    assert len(head) == 127
    return head + root + meta


def open_map(browser, srv, tmp_path, **ctx):
    d = tmp_path / 'geo'; d.mkdir()
    (d / 'places.json').write_text(json.dumps({'places': PLACES}, ensure_ascii=False), encoding='utf-8')
    (d / 'ukraine.pmtiles').write_bytes(empty_pmtiles())
    (d / 'manifest.json').write_text(json.dumps({'osm': {'timestamp': '2026-12-10T21:20:00Z', 'license': 'ODbL'}, 'tools': {},
                                                 'files': {'ukraine.pmtiles': {'sha256': 'cd' * 32}}}), encoding='utf-8')
    s = srv(GEO_DIR=d, GEO_ENGINE_URL='http://127.0.0.1:9')
    c = browser.new_context(viewport=ctx.pop('viewport', {'width': 1280, 'height': 800}), **ctx)
    pg = c.new_page(); pg.errors = []; pg.srv = s
    pg.on('pageerror', lambda e: pg.errors.append(f'pageerror: {e}'))
    # 'Failed to load resource' дублює response-хендлер (який уже виключає /api/geo/, де рушій у тесті вимкнено); решта console.error — справжня
    pg.on('console', lambda m: pg.errors.append(f'console: {m.text}') if m.type == 'error' and not m.text.startswith('Failed to load resource') else None)
    pg.on('response', lambda r: pg.errors.append(f'{r.status} {r.url}') if r.status >= 400 and '/api/geo/' not in r.url else None)
    pg.goto(s.base + '/karta/', wait_until='load')
    pg.wait_for_function("() => window.pbtMap && window.pbtMap.loaded()", timeout=60000)
    return c, pg


def _fill_min(pg, service='bulk'):
    pg.locator(f'.kt-svc[data-k="{service}"]').click()
    pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
    pg.locator('#ktPhone').fill('067 555 03 17')
    pg.wait_for_function("() => !document.getElementById('ktSubmit').disabled", timeout=30000)


def test_funnel_loads_under_strict_csp_and_hides_all_logist_tooling(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path)
    try:
        assert pg.evaluate("document.querySelectorAll('#ktMap canvas').length") == 1            # карта під Trusted Types
        assert pg.locator('.kt-svc').count() == 5                                                # рівно 5 послуг
        body = pg.locator('body').inner_text()
        for part in NO_LOGIST:
            assert part not in body, (part, 'вміст інструмента логіста лишився на публічній сторінці')
        # ODbL 1.0 §4.3: видима атрибуція OSM на карті, з посиланням на ліцензію/авторів
        attr = pg.locator('#ktAttr')
        assert attr.is_visible() and 'OpenStreetMap' in attr.inner_text()
        assert pg.locator('#ktAttr a[href="https://www.openstreetmap.org/copyright"]').count() == 1
        assert pg.errors == [], pg.errors                                                        # жодного порушення CSP/TT, жодного 4xx поза /api/geo/
    finally:
        c.close()


def test_haul_service_reveals_the_pickup_point_and_other_services_hide_it(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path)
    try:
        assert pg.locator('#ktPointFrom').count() == 1                                            # на базі (стара карта) — 0: assert-збій доводить зміну
        assert pg.locator('#ktPointFrom').is_hidden()                                            # типово — лише «куди»
        pg.locator('.kt-svc[data-k="haul"]').click()                                             # «Перевезти техніку» → звідки забрати
        assert pg.locator('#ktPointFrom').is_visible()
        pg.locator('.kt-svc[data-k="bulk"]').click()                                             # інша послуга — поле зникає
        assert pg.locator('#ktPointFrom').is_hidden()
        assert pg.errors == [], pg.errors
    finally:
        c.close()


def test_submit_is_gated_until_service_point_and_phone_are_given(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path)
    try:
        assert pg.locator('#ktSubmit').count() == 1                                              # на базі — 0: assert-збій доводить зміну
        assert pg.locator('#ktSubmit').is_disabled()                                             # нічого не обрано
        pg.locator('.kt-svc[data-k="equipment"]').click()
        assert pg.locator('#ktSubmit').is_disabled()                                             # лише послуга — замало
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.locator('#ktPhone').fill('067 555 03 17')
        pg.wait_for_function("() => !document.getElementById('ktSubmit').disabled", timeout=30000)   # послуга + точка + телефон → відкрито
        assert pg.errors == [], pg.errors
    finally:
        c.close()


def test_a_completed_funnel_stores_a_mapped_lead_and_shows_the_confirmation(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path)
    try:
        assert pg.locator('.kt-svc').count() == 5                                                # на базі — 0: assert-збій доводить зміну
        _fill_min(pg, 'bulk')                                                                    # Пісок, щебінь, ЩПС → material
        pg.locator('#ktQty').fill('20')
        pg.locator('#ktSubmit').click()
        pg.wait_for_function("() => !document.getElementById('ktDone').hidden", timeout=30000)   # «Заявку прийнято»
        assert pg.srv.rows('SELECT count(*) FROM leads') == [(1,)]
        type_, payload = pg.srv.rows('SELECT type, payload FROM leads')[0]
        p = json.loads(payload)
        assert type_ == 'material' and p['subject'] == 'Пісок, щебінь, ЩПС'                       # service→type за контрактом А
        assert 'Заявка з карти' in p['comment'] and 'Обсяг: 20 т' in p['comment']                # обсяг і джерело — у коментарі (LEADS_V1 вимкнено)
        assert pg.errors == [], pg.errors
    finally:
        c.close()


def test_premium_map_style_is_distinct_and_crisp(browser, srv, tmp_path):
    """Стиль «Денна сталь» (15.12): світла основа (не похмура), вода відрізняється від доріг, дороги світлішають за
    класом (ієрархія), маршрут тралу — золото зі сяйвом і білим кантом; легкового шару немає. Стиль спільний із карткою
    CRM, тож регресія кольору чи порядку шарів — червона й тут."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        st = pg.evaluate("""() => { const m = window.pbtMap, L = m.getStyle().layers, idx = id => L.findIndex(x => x.id === id);
          const col = (id, p) => { try { return m.getPaintProperty(id, p); } catch (e) { return null; } };
          return { ids: L.map(x => x.id), bg: col('bg','background-color'), water: col('water','fill-color'),
            service: col('service','line-color'), trunk: col('trunk','line-color'),
            route: col('route-truck','line-color'), routeCase: col('route-truck-case','line-color'),
            order: { farmland: idx('lc-farmland'), water: idx('water'), trunk: idx('trunk'),
                     glow: idx('route-glow'), case: idx('route-truck-case'), route: idx('route-truck') } }; }""")
        lum = lambda h: (lambda r, g, b: .2126 * r + .7152 * g + .0722 * b)(*(int(h[i:i+2], 16) for i in (1, 3, 5)))
        assert lum(st['bg']) > 40, ('основа надто темна', st['bg'])
        assert st['water'] not in (st['service'], st['trunk']), ('вода зливається з дорогою', st)
        assert lum(st['trunk']) > lum(st['service']) + 40, ('немає ієрархії доріг', st)
        assert st['route'].lower() == '#fdc501' and st['routeCase'].lower() == '#ffffff'
        assert 'route-auto' not in st['ids'], 'легковий шар має бути прибраний'
        o = st['order']
        assert o['farmland'] < o['water'] < o['trunk'], ('порядок: ландшафт під водою під дорогами', o)
        assert o['glow'] < o['case'] < o['route'], ('маршрут: сяйво під кантом під золотом', o)
        assert pg.errors == [], pg.errors
    finally:
        c.close()


@pytest.mark.parametrize('w,h,mobile', [(1280, 800, False), (820, 1180, True), (390, 844, True)], ids=['desktop', 'tablet', 'phone'])
def test_funnel_axe_wcag22aa_zero_violations(browser, srv, tmp_path, w, h, mobile):
    """AGENTS.md §4: WCAG 2.2 AA, 0 порушень axe — і на воронці /karta/ (нова публічна сторінка заявки 15.12).
    Перевіряємо стан, у якому клієнт заповнює форму: послугу «Перевезти техніку» обрано (видно обидві точки)."""
    c, pg = open_map(browser, srv, tmp_path, viewport={'width': w, 'height': h}, is_mobile=mobile, has_touch=mobile, bypass_csp=True)
    try:
        pg.locator('.kt-svc[data-k="haul"]').click()
        pg.add_script_tag(path=str(Path(__file__).resolve().parent / 'vendor' / 'axe.min.js'))
        pg.add_style_tag(content='*,*::before,*::after{transition:none!important;animation:none!important}')
        pg.wait_for_timeout(50)
        res = pg.evaluate('axe.run(document, {runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})')
        bad = [(v['id'], v['impact'], [n['target'] for n in v['nodes']][:3]) for v in res['violations']]
        assert not bad, bad
    finally:
        c.close()


def test_service_buttons_and_first_hint_are_in_the_served_html_not_injected_by_js(srv, tmp_path):
    """CWV 15.12: кнопки послуг і перша підказка рендерились JS-ом на ~3-й секунді (мобільний 4G, CPU×4) — блок ріс,
    нижня панель стрибала (CLS 0,316), LCP був пізнім текстом підказки (3,3 с). Тепер вони в розмітці, яку віддає сервер:
    CLS 0,0003, LCP 0,6 с. Регресія назад до JS-рендера тут червоніє."""
    import re
    import urllib.request
    d = tmp_path / 'geo'; d.mkdir()
    (d / 'ukraine.pmtiles').write_bytes(empty_pmtiles())
    s = srv(GEO_DIR=d)
    html = urllib.request.urlopen(s.base + '/karta/', timeout=10).read().decode('utf-8')
    labels = re.findall(r'<button class="kt-svc"[^>]*data-k="(\w+)">([^<]+)</button>', html)
    assert labels == [('equipment', 'Техніка з оператором'), ('bulk', 'Пісок, щебінь, ЩПС'), ('earthworks', 'Котлован і вивіз ґрунту'),
                      ('haul', 'Перевезти техніку'), ('other', 'Інше')], labels
    assert 'id="ktFunnelNote">Лишилось: оберіть послугу' in html


@pytest.mark.parametrize('lat,lon,inside', [(49.5883, 34.5514, True), (52.52, 13.40, False)], ids=['poltava', 'berlin'])
def test_here_button_sets_the_point_from_the_device_only_inside_ukraine(browser, srv, tmp_path, lat, lon, inside):
    """«Я тут»: точку дає сам пристрій; поза Україною точка не ставиться, клієнту — підказка."""
    c, pg = open_map(browser, srv, tmp_path, geolocation={'latitude': lat, 'longitude': lon}, permissions=['geolocation'])
    try:
        assert pg.evaluate("document.featurePolicy ? document.featurePolicy.allowsFeature('geolocation') : true")
        here = pg.locator('#ktHere')
        expect(here).to_be_visible()
        here.click()
        if inside:
            pg.wait_for_function("() => !document.getElementById('ktFunnelNote').textContent.includes('вкажіть місце')", timeout=15000)
            pg.wait_for_function(f"() => {{ const c = window.pbtMap.getCenter(); return Math.abs(c.lat - {lat}) < .01 && Math.abs(c.lng - {lon}) < .01; }}", timeout=15000)
        else:
            pg.wait_for_function("() => document.getElementById('ktFunnelNote').textContent.includes('поза Україною')", timeout=15000)
            assert pg.evaluate("document.querySelector('.maplibregl-marker') === null || getComputedStyle(document.querySelector('.maplibregl-marker')).display === 'none'")
        expect(here).to_be_enabled()
        assert not pg.errors, pg.errors
    finally:
        c.close()


@pytest.mark.parametrize('w,h', [(363, 900), (390, 844), (1280, 800)], ids=['narrow', 'phone', 'desktop'])
def test_funnel_panel_has_no_horizontal_overflow_and_steps_align_with_cards(browser, srv, tmp_path, w, h):
    """Пастка для ботів (.kt-vh) не розтягує панель: без горизонтальної прокрутки; кружки кроків — на лінії карток."""
    c, pg = open_map(browser, srv, tmp_path, viewport={'width': w, 'height': h})
    try:
        m = pg.evaluate("""() => { const s = document.getElementById('ktSide'), r = s.getBoundingClientRect();
          const left = sel => Math.round(document.querySelector(sel).getBoundingClientRect().left);
          return { side: [s.scrollWidth, s.clientWidth], doc: [document.documentElement.scrollWidth, innerWidth],
                   badge: left('#ktStepService legend b'), card: left('.kt-svc'), point: left('#ktPointTo'), phone: left('#ktPhone'),
                   right: Math.round(r.right - document.getElementById('ktServices').getBoundingClientRect().right), pad: left('.kt-svc') - Math.round(r.left) }; }""")
        assert m['side'][0] <= m['side'][1], m
        assert m['doc'][0] <= m['doc'][1], m
        assert m['badge'] == m['card'] == m['point'] == m['phone'], m          # одна вертикаль лівого краю
        assert abs(m['right'] - m['pad']) <= 1 and m['pad'] >= 12, m          # симетричні поля зліва й справа
    finally:
        c.close()


def test_on_a_phone_picking_the_place_reveals_the_map_and_returns_to_the_form(browser, srv, tmp_path):
    """16.12 (власник): на телефоні панель заявки перекривала карту — «Торкніться карти» нікуди не вело. Тепер дотик
    «Місце робіт» ховає панель і показує підказку; дотик карти ставить точку й повертає панель."""
    c, pg = open_map(browser, srv, tmp_path, viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    try:
        hint = pg.locator('#ktMapHint')
        expect(hint).to_be_attached()
        pg.locator('.kt-svc[data-k="bulk"]').click()
        pg.locator('#ktPointTo').click()
        expect(pg.locator('#ktSide')).not_to_have_class(re.compile(r'\bis-open\b'))
        expect(hint).to_be_visible()
        pg.wait_for_function("() => document.getElementById('ktSide').getBoundingClientRect().top > 844 * 0.6", timeout=5000)   # анімація 0,28 с;
        # карта відкрита щонайменше на 60 % екрана
        pg.locator('#ktMap canvas').tap(position={'x': 195, 'y': 300})
        expect(pg.locator('#ktSide')).to_have_class(re.compile(r'\bis-open\b'))
        expect(hint).to_be_hidden()
        expect(pg.locator('#ktToVal')).not_to_have_text('Торкніться карти або знайдіть місто')
        assert not pg.errors, pg.errors
    finally:
        c.close()


def test_the_map_funnel_sends_leads_v1_fields_on_the_wire(browser, srv, tmp_path):
    """CRM «готова» (16.12): заявка з карти несе service/quantity/unit/points/source — за контрактом leads/v1
    (docs/geo/CRM_LEADS_API.md). Сервер без LEADS_V1=1 їх відкидає (test_leads_v1) — порядок увімкнення безпечний."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        sent = []
        pg.on('request', lambda r: sent.append(r.post_data_json) if r.url.endswith('/api/lead') and r.method == 'POST' else None)
        _fill_min(pg, 'bulk')
        pg.locator('#ktQty').fill('20')
        pg.locator('#ktSubmit').click()
        pg.wait_for_function("() => !document.getElementById('ktDone').hidden", timeout=30000)
        assert len(sent) == 1, sent
        body = sent[0]
        assert body.get('service') == 'bulk' and body.get('source') == 'map', body
        assert body.get('quantity') == 20 and body.get('unit') == 't', body
        pts = body.get('points') or []
        assert len(pts) == 1 and pts[0]['role'] == 'to' and 44.0 <= pts[0]['lat'] <= 52.4 and 22.0 <= pts[0]['lon'] <= 40.3, pts
        assert body.get('type') == 'material' and body.get('subject') == 'Пісок, щебінь, ЩПС'      # старі поля лишаються
    finally:
        c.close()


def test_phone_sheet_toggle_is_a_visible_labelled_button(browser, srv, tmp_path):
    """Власник 17.12.2026: на телефоні не помітив, чим згортати/розгортати панель заявки. Тепер на ручці — кнопка-
    пігулка в кольорі дії карти з написом стану; натиск змінює і панель, і напис, і aria-expanded (один шлях — sheet())."""
    c, pg = open_map(browser, srv, tmp_path, viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    try:
        act, grip = pg.locator('#ktGrip .kt-grip__act'), pg.locator('#ktGrip')
        expect(act).to_be_visible()
        look = act.evaluate("e => { const s = getComputedStyle(e), r = e.getBoundingClientRect(); return {bg: s.backgroundColor, fg: s.color, h: r.height, text: e.innerText.trim()}; }")
        assert look['bg'] == 'rgb(47, 85, 212)' and look['fg'] == 'rgb(255, 255, 255)' and look['h'] >= 30, look   # білий на #2F55D4 — 6,3:1
        assert look['text'].startswith('Згорнути'), look                                                         # панель відкрита
        assert grip.bounding_box()['height'] >= 44                                                               # ціль дотику — уся смуга
        grip.click()
        expect(grip).to_have_attribute('aria-expanded', 'false')
        expect(pg.locator('#ktSide')).not_to_have_class(re.compile(r'\bis-open\b'))
        assert act.evaluate("e => e.innerText.trim()").startswith('Розгорнути')
        grip.click()
        expect(grip).to_have_attribute('aria-expanded', 'true')
        assert act.evaluate("e => e.innerText.trim()").startswith('Згорнути')
    finally:
        c.close()


@pytest.mark.parametrize('kind', ['422', '429', 'offline'])
def test_a_refused_lead_keeps_its_error_on_screen_and_focus_on_the_form(browser, srv, tmp_path, kind):
    """Аудит WCAG 2.2, 17.12 (критично, SC 3.3.1 / 4.1.3 / 2.4.3): finally перезаписував текст помилки на «Усе готово»
    у тому ж такті, а фокус падав на body з вимкненої кнопки — людина бачила успіх там, де заявку НЕ прийнято."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        if kind == 'offline':
            pg.route('**/api/lead', lambda r: r.abort('connectionfailed'))
        else:
            body = {'422': '{"ok":false,"error":"validation","fields":{"contact":"номер має 10 цифр"}}',
                    '429': '{"ok":false,"error":"rate"}'}[kind]
            pg.route('**/api/lead', lambda r: r.fulfill(status=int(kind), content_type='application/json', body=body))
        _fill_min(pg)
        pg.locator('#ktSubmit').focus(); pg.keyboard.press('Enter')
        pg.wait_for_function("() => document.getElementById('ktSubmit').textContent === 'Залишити заявку'", timeout=20000)
        pg.wait_for_timeout(400)
        note = pg.locator('#ktFunnelNote').inner_text()
        assert 'Усе готово' not in note and note.strip(), note
        assert pg.get_attribute('#ktFunnelNote', 'aria-live') == 'polite'
        focused = pg.evaluate('document.activeElement.id')
        if kind == '422':
            assert 'номер має 10 цифр' in note
            assert focused == 'ktPhone' and pg.get_attribute('#ktPhone', 'aria-invalid') == 'true'
        else:
            assert focused == 'ktSubmit', focused
        assert pg.locator('#ktFunnel').is_visible()
    finally:
        c.close()


def test_on_a_phone_the_collapsed_sheet_leaves_the_tab_order_and_keyboard_goes_to_search(browser, srv, tmp_path):
    """Аудит WCAG 2.2, 17.12 (SC 2.4.11): Enter на «Місце робіт» згортав панель, а фокус лишався на кнопці під краєм
    екрана; наступний Tab прокручував документ на 650 px. Тепер згорнута форма inert, фокус — у пошуку."""
    c, pg = open_map(browser, srv, tmp_path, viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    try:
        pg.locator('.kt-svc[data-k="bulk"]').click()
        pg.locator('#ktPointTo').focus(); pg.keyboard.press('Enter')
        expect(pg.locator('#ktSide')).not_to_have_class(re.compile(r'\bis-open\b'))
        assert pg.evaluate('document.activeElement.id') == 'ktQ'
        assert pg.evaluate("document.getElementById('ktFunnel').inert") is True
        pg.locator('#ktMap canvas').tap(position={'x': 195, 'y': 300})
        expect(pg.locator('#ktSide')).to_have_class(re.compile(r'\bis-open\b'))
        assert pg.evaluate("document.getElementById('ktFunnel').inert") is False
    finally:
        c.close()


def test_search_results_are_announced_and_picking_one_keeps_focus(browser, srv, tmp_path):
    """Аудит WCAG 2.2, 17.12 (SC 4.1.3, 2.4.3): результати пошуку не оголошувались (aria-expanded на searchbox axe забороняє — лише статус); після вибору фокус падав на body."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        pg.locator('#ktQ').fill('Полтав')
        expect(pg.locator('#ktHitsNote')).to_have_text(re.compile(r'^Знайдено: \d'))
        assert pg.locator('#ktHits').is_visible()
        assert pg.locator('#ktHits button').first.inner_text().replace('\n', ' ').startswith('Полтава ')   # ім'я з пробілом
        pg.keyboard.press('Tab'); pg.keyboard.press('Enter')
        pg.wait_for_function("() => document.activeElement && document.activeElement.id === 'ktPointTo'", timeout=5000)
        assert pg.locator('#ktHits').is_hidden()
        pg.locator('#ktQ').fill('Ххххх')
        expect(pg.locator('#ktHitsNote')).to_have_text('Нічого не знайдено.')
    finally:
        c.close()


def test_map_controls_speak_ukrainian_and_field_borders_reach_3_to_1(browser, srv, tmp_path):
    """Аудит WCAG 2.2, 17.12: «Zoom in»/«Map» англійською без lang (SC 3.1.2); рамки полів 1,59:1 (SC 1.4.11)."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        assert pg.get_attribute('.maplibregl-ctrl-zoom-in', 'aria-label') == 'Збільшити'
        assert pg.get_attribute('.maplibregl-ctrl-zoom-out', 'aria-label') == 'Зменшити'
        ratio = pg.evaluate("""() => { const lum = c => { const v = c.match(/\\d+(\\.\\d+)?/g).slice(0, 3).map(x => +x / 255)
              .map(x => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
            const f = getComputedStyle(document.getElementById('ktPhone')), a = lum(f.borderTopColor), b = lum(f.backgroundColor);
            return (Math.max(a, b) + .05) / (Math.min(a, b) + .05); }""")
        assert ratio >= 3, ratio
    finally:
        c.close()


def test_a_late_geocoder_reply_does_not_overwrite_the_refusal(browser, srv, tmp_path):
    """CI #279 (17.12): після кліку по карті setPoint чекає геокодер і в кінці викликав updateNote(); відповідь, що
    прийшла ПІСЛЯ відмови заявки, перезаписувала помилку на «Усе готово». Відповідь геокодера тут утримується до
    відмови й відпускається після — детерміноване відтворення гонки."""
    c, pg = open_map(browser, srv, tmp_path)
    try:
        held = []
        pg.route('**/api/geo/locate*', lambda r: held.append(r))
        pg.route('**/api/lead', lambda r: r.fulfill(status=429, content_type='application/json', body='{"ok":false,"error":"rate"}'))
        _fill_min(pg)
        pg.locator('#ktSubmit').click()
        pg.wait_for_function("() => document.getElementById('ktSubmit').textContent === 'Залишити заявку'", timeout=20000)
        pg.wait_for_timeout(200)
        assert held, 'геокодер не викликано — гонку не відтворено'
        assert 'Забагато' in pg.locator('#ktFunnelNote').inner_text()   # до відповіді геокодера відмова видна
        for r in held:
            r.fulfill(status=200, content_type='application/json',
                      body='{"ok":true,"place":{"name":"Полтава"},"admin":{"oblast":{"name":"Полтавська"}}}')
        pg.wait_for_function("() => document.getElementById('ktToVal').textContent.includes('Полтав')", timeout=10000)
        pg.wait_for_timeout(300)
        note = pg.locator('#ktFunnelNote').inner_text()
        assert 'Усе готово' not in note and 'Забагато' in note, note
    finally:
        c.close()
