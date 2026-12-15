"""Сторінка /karta/ (docs/geo/SPEC.md, ітерація 1б): MapLibre під суворою CSP і Trusted Types, клік → поселення, дорога,
маршрут від бази двома профілями; прапорець з одного файла даних; пошук. Рушій і тайли — підставні (порожній PMTiles)."""
import json
import sqlite3
import struct

import server.geo as geo
from test_geo_api import PLACES, Engine
from test_leads import srv  # noqa: F401

LINE = [(49.5883, 34.5514), (49.7, 35.0), (49.9935, 36.2304)]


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


def settled(pg, js, tries=50):
    """Чекати на стан до 10 с і сказати, чи він настав: коли стану немає, падає твердження тесту, а не очікування."""
    for _ in range(tries):
        if pg.evaluate(js):
            return True
        pg.wait_for_timeout(200)
    return False


def quiet(pg):
    """Усі запити сторінки до /api/geo/ завершились — отже рушій уже побачив усе, що мав побачити від попередніх дій."""
    for _ in range(50):
        pg.evaluate('1')                                                       # події мережі, надіслані до цього виклику, вже враховано
        if pg.geo['sent'] == pg.geo['done']:
            return True
        pg.wait_for_timeout(200)
    return False


def open_map(browser, srv, tmp_path, engine_url, **ctx):
    d = tmp_path / 'geo'; d.mkdir()
    (d / 'places.json').write_text(json.dumps({'places': PLACES}, ensure_ascii=False), encoding='utf-8')
    (d / 'ukraine.pmtiles').write_bytes(empty_pmtiles())
    (d / 'manifest.json').write_text(json.dumps({'osm': {'timestamp': '2026-12-10T21:20:00Z', 'license': 'ODbL'}, 'tools': {},
                                                 'files': {'ukraine.pmtiles': {'sha256': 'cd' * 32}}}), encoding='utf-8')
    (d / 'restrictions.json').write_text(json.dumps({'fields': ['kind', 'value', 'lat', 'lon'], 'rows': [['h', 3.5, 49.6, 34.9], ['x', 0, 49.61, 34.95], ['a', 8.0, 49.59, 34.85]]}), encoding='utf-8')
    s = srv(GEO_DIR=d, GEO_ENGINE_URL=engine_url)
    c = browser.new_context(viewport={'width': 1280, 'height': 800}, **ctx)
    pg = c.new_page(); pg.errors = []
    pg.on('pageerror', lambda e: pg.errors.append(f'pageerror: {e}'))
    pg.on('console', lambda m: pg.errors.append(f'console: {m.text}') if m.type == 'error' else None)
    pg.on('response', lambda r: pg.errors.append(f'{r.status} {r.url}') if r.status >= 400 else None)
    pg.geo = {'sent': 0, 'done': 0}
    count = lambda key: lambda r: pg.geo.update({key: pg.geo[key] + 1}) if '/api/geo/' in r.url else None   # noqa: E731
    pg.on('request', count('sent')); pg.on('requestfinished', count('done')); pg.on('requestfailed', count('done'))
    pg.goto(s.base + '/karta/#9/49.6/34.9', wait_until='load')
    pg.wait_for_function("() => window.pbtMap && window.pbtMap.loaded()", timeout=60000)
    return c, pg


def test_map_runs_under_strict_csp_and_a_click_gives_place_road_and_the_truck_route(browser, srv, tmp_path):
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE[::2])))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.wait_for_function("() => document.getElementById('ktData').textContent === 'Дані OSM станом на 10.12.2026'")   # дата даних — в інтерфейсі
        assert pg.evaluate("document.querySelectorAll('#ktMap canvas').length") == 1
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        # шару дорожніх ознак тут немає: панель каже це прямо, категорія рушія — оцінка, обмеження — невідомі (вада 12.12)
        for part in ('М-03 · Харківське шосе', 'магістральна', 'в OSM не записано; оцінка рушія: тверде, рівне', 'міст',
                     'обмеження маси й габаритів невідомі', 'не означає, що його немає на дорозі', 'По прямій (WGS84)',
                     '151,2 км · 3 год 47 хв', 'за середньої швидкості 40 км/год'):       # автопоїзд: 151,2 ÷ 40 = 3,78 год
            assert part in text, (part, text)
        assert 'Легковий' not in text                                                            # інструмент важкого транспорту — легкового немає
        route = pg.evaluate("window.pbtMap.getSource('route').getData().then(d => d.features.map(f => [f.properties.profile, f.geometry.coordinates]))")
        assert route == [['truck', [[lon, lat] for lat, lon in LINE[::2]]]]                       # на карті — лише лінія тралу (легковий не малюється)
        sent = [req for action, req in eng.seen if action == 'route']
        assert [r['locations'][0] for r in sent] == [{'lat': 49.5883, 'lon': 34.5514}] * 2      # обидва профілі рахуються від бази, але малюємо тільки трал
        assert pg.evaluate("location.hash").startswith('#9/')                                     # посилання зберігає вигляд
        assert pg.errors == [], pg.errors                                                         # жодного порушення CSP/TT, жодного 4xx
    finally:
        c.close(); eng.close()


def test_flag_card_comes_from_the_data_file_and_search_flies_to_the_place(browser, srv, tmp_path):
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('.kt-flag').click()
        panel = pg.locator('#ktPanel')
        assert 'База ПЛЕЙНБУД · Полтава' in panel.inner_text() and 'Трали' in panel.inner_text()
        pg.wait_for_function("() => { const i = document.querySelector('#ktPanel img.kt-photo'); return i && i.complete && i.naturalWidth > 0; }")   # чекаємо завантаження, не вгадуємо час
        assert not [a for a, _ in eng.seen]                                                       # клік по прапорцю — не клік по карті
        pg.locator('#ktQ').fill('яресь')
        pg.locator('#ktHits button').first.click()
        pg.wait_for_function("() => document.querySelector('#ktPanel .kt-h').textContent === 'Яреськи' && document.querySelector('#ktPanel .is-truck')")
        pg.wait_for_function("() => Math.abs(window.pbtMap.getCenter().lat - 49.8567) < .01 && !window.pbtMap.isMoving()", timeout=60000)
        assert pg.errors == [], pg.errors
    finally:
        c.close(); eng.close()


def test_truck_unreachable_point_is_said_plainly_and_no_route_line_is_drawn(browser, srv, tmp_path):
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)), truck_fail=True)
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        assert geo.TRUCK['weight'] == 40.0                                   # текст панелі називає ті самі 40 т, що й фасад
        assert 'проїзду немає' in text and 'автопоїзд 4 × 2,55 × 16,5 м, 40 т за даними карти не доїде' in text
        assert 'Легковий' not in text                                        # легкового профілю на карті немає
        assert pg.evaluate("window.pbtMap.getSource('route').getData().then(d => d.features.map(f => f.properties.profile))") == []   # трал не доїде → жодної лінії
        assert not [e for e in pg.errors if '/api/geo/route' not in e], pg.errors
    finally:
        c.close(); eng.close()


def test_without_engine_the_page_says_so_instead_of_inventing_a_distance(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path, 'http://127.0.0.1:9')
    try:
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .kt-err')")
        text = pg.locator('#ktPanel').inner_text()
        assert 'Маршрути тимчасово недоступні' in text and 'км ·' not in text
    finally:
        c.close()


def test_main_page_links_to_the_map_from_the_geo_section(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path, 'http://127.0.0.1:9')
    try:
        pg.goto(pg.url.split('/karta/')[0] + '/', wait_until='load')
        # власник 11.12: «знаходжу карту, але не поняв як» — вхід помітний: кнопка в заголовку розділу й пункт меню
        assert pg.locator('.nav__links a[href="karta/"]').count() == 1 and pg.locator('nav[aria-label="Мобільне меню"] a[href="karta/"]').count() == 1
        link = pg.locator('#geo a.btn.geo__open')
        assert link.get_attribute('href') == 'karta/' and 'Відкрити повну карту доріг' in link.inner_text()
        box = link.bounding_box()
        assert box['height'] >= 44                                              # повноцінна кнопка, не дрібне посилання
        link.click()
        pg.wait_for_function("() => location.pathname === '/karta/' && window.pbtMap && window.pbtMap.loaded()", timeout=60000)
        pg.locator('a.kt-back').click()                                         # і явний шлях назад
        pg.wait_for_function("() => location.pathname === '/'", timeout=30000)
    finally:
        c.close()


def test_dimensions_go_to_the_engine_and_the_norms_name_every_threshold(browser, srv, tmp_path):
    """Габарити на запит: рушій отримує саме введені числа; норми (ПДР 22.5, постанова № 30) рахує чиста функція."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        assert pg.locator('#ktTools').count() == 1 and pg.locator('#ktDims input').count() == 4
        pg.locator('#ktTools summary').click()
        assert [li.get_attribute('class') for li in pg.locator('#ktNorms li').all()] == ['is-ok', 'is-local', 'is-heat']
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        pg.locator('#ktDims input[name=w]').fill('3.8')
        pg.locator('#ktDims input[name=t]').fill('62')
        pg.locator('#ktDims input[name=t]').blur()
        pg.wait_for_function("() => document.querySelector('#ktPanel').textContent.includes('4 × 3,8 × 16,5 м, 62 т')")
        trucks = [req['costing_options']['truck'] for a, req in eng.seen if a == 'route' and req['costing'] == 'truck']
        # кожна зміна поля — новий запит; запити йдуть паралельно, тож порядок їх приходу до рушія не гарантований:
        # перевіряємо склад, а не порядок (CI 11.12: trucks[0] виявився пізнішим запитом)
        assert geo.TRUCK in trucks and {**geo.TRUCK, 'width': 3.8, 'weight': 62.0} in trucks, trucks
        assert [li.get_attribute('class') for li in pg.locator('#ktNorms li').all()] == ['is-permit', 'is-escort', 'is-police', 'is-rail', 'is-survey', 'is-local', 'is-heat']
        assert 'ширина 3,8 м понад 2,6 м; маса 62 т понад 40 т' in pg.locator('#ktNorms').inner_text()
        assert quiet(pg), pg.geo
        asked = len(eng.seen)
        pg.locator('#ktDims input[name=h]').fill('9')                          # поза межами: зупинка, а не розрахунок за типовою висотою 4 м
        pg.locator('#ktDims input[name=h]').blur()
        stop = 'Розрахунок зупинено. Виправте: висота — число від 2 до 6 м. За типовими значеннями замість введених не рахуємо.'
        assert settled(pg, "document.querySelector('#ktPanel .kt-err') !== null"), pg.locator('#ktPanel').inner_text()
        assert stop in pg.locator('#ktPanel').inner_text() and pg.locator('#ktPanel .is-truck').count() == 0
        assert [li.get_attribute('class') for li in pg.locator('#ktNorms li').all()] == ['is-stop'] and stop in pg.locator('#ktNorms').inner_text()
        assert pg.evaluate("window.pbtMap.getSource('route').getData().then(d => d.features.length)") == 0   # і лінії старого розрахунку немає
        assert quiet(pg) and len(eng.seen) == asked, eng.seen[asked:]          # жодного запиту до рушія з підміненими габаритами
        pg.locator('#ktDims input[name=h]').fill('4.02')                       # виправлене поле повертає розрахунок; число не кратне жодному кроку
        pg.locator('#ktDims input[name=h]').blur()
        assert settled(pg, "document.querySelector('#ktPanel').textContent.includes('4,02 × 3,8 × 16,5 м, 62 т')"), pg.locator('#ktPanel').inner_text()
        assert 'висота 4,02 м понад 4 м' in pg.locator('#ktNorms').inner_text()
        assert {**geo.TRUCK, 'height': 4.02, 'width': 3.8, 'weight': 62.0} in [req['costing_options']['truck'] for a, req in eng.seen if a == 'route' and req['costing'] == 'truck']
        assert [e for e in pg.errors if '/api/geo/' in e] == [], pg.errors
    finally:
        c.close(); eng.close()


def test_a_decimal_inside_the_limits_is_computed_as_entered_not_as_the_typical_truck(browser, srv, tmp_path):
    """Вада 12.12: крок поля (0,5 т, 0,5 м) робив 41,2 т і 22,3 м «невалідними», і розрахунок мовчки йшов за типовими
    40 т і 16,5 м — «у межах норми без дозволу» для вантажу, якому дозвіл потрібен. Число в межах береться як введено."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktTools summary').click()
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        pg.locator('#ktDims input[name=l]').fill('22.3')
        pg.locator('#ktDims input[name=t]').fill('41.2')
        pg.locator('#ktDims input[name=t]').blur()
        assert settled(pg, "document.querySelector('#ktPanel').textContent.includes('4 × 2,55 × 22,3 м, 41,2 т')"), pg.locator('#ktPanel').inner_text()
        assert [li.get_attribute('class') for li in pg.locator('#ktNorms li').all()] == ['is-permit', 'is-local', 'is-heat']
        assert 'довжина 22,3 м понад 18,75 м; маса 41,2 т понад 40 т' in pg.locator('#ktNorms').inner_text()
        assert {**geo.TRUCK, 'length': 22.3, 'weight': 41.2} in [req['costing_options']['truck'] for a, req in eng.seen if a == 'route' and req['costing'] == 'truck']
        assert pg.evaluate("[...document.querySelectorAll('#ktDims input, #ktSpeed')].every(i => i.checkValidity())")   # і рамка поля не каже «помилка»
        assert [e for e in pg.errors if '/api/geo/' in e] == [], pg.errors
    finally:
        c.close(); eng.close()


def test_reach_zone_layers_and_scale_bar_follow_the_map(browser, srv, tmp_path):
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        assert pg.locator('#ktIsoMin').count() == 1 and pg.locator('#ktScale').count() == 1
        pg.locator('#ktTools summary').click()
        pg.locator('#ktIsoMin').select_option('60')
        pg.wait_for_function("() => document.getElementById('ktIsoNote').textContent.includes('за 1 год 00 хв від бази')")
        iso = [req for a, req in eng.seen if a == 'isochrone']
        assert iso[0]['contours'] == [{'distance': 40.0}] and iso[0]['costing'] == 'truck' and iso[0]['locations'] == [{'lat': 49.5883, 'lon': 34.5514}]
        assert pg.evaluate("window.pbtMap.getSource('iso').getData().then(d => d.features.length)") == 1
        pg.locator('#ktIsoMin').select_option('0')
        pg.wait_for_function("() => window.pbtMap.getSource('iso').getData().then(d => d.features.length === 0)")
        box = pg.locator('#ktLayers input[data-layers^="oblast"]')
        box.uncheck()
        assert pg.evaluate("['oblast', 'raion', 'hromada'].map(id => window.pbtMap.getLayoutProperty(id, 'visibility'))") == ['none'] * 3
        assert pg.evaluate("window.pbtMap.getLayoutProperty('border', 'visibility') || 'visible'") == 'visible'   # державний кордон не вимикається
        box.check()
        assert pg.evaluate("window.pbtMap.getLayoutProperty('raion', 'visibility')") == 'visible'
        # лінійка: довжина відрізка в пікселях × метрів на піксель (Web Mercator, тайл 512) = підписана довжина
        got = pg.evaluate("""() => { const m = window.pbtMap, b = document.getElementById('ktScale');
            const mpp = 2 * Math.PI * 6378137 * Math.cos(m.getCenter().lat * Math.PI / 180) / (512 * 2 ** m.getZoom());
            return { px: parseFloat(b.firstElementChild.style.width), m: Number(b.dataset.m), mpp, label: b.lastElementChild.textContent }; }""")
        assert abs(got['px'] * got['mpp'] - got['m']) <= .001 * got['m'] and got['m'] in (5000, 10000, 20000) and got['px'] <= 110.1, got
        assert got['label'] == f"{got['m'] // 1000} км"
        assert pg.errors == [], pg.errors
    finally:
        c.close(); eng.close()


def test_reach_zone_is_computed_for_the_entered_dimensions_and_names_them(browser, srv, tmp_path):
    """Зміна габаритів без обраної точки теж перераховує зону від бази; підпис називає ті самі числа, що пішли в рушій."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktTools summary').click()
        pg.locator('#ktIsoMin').select_option('60')
        pg.wait_for_function("() => document.getElementById('ktIsoNote').textContent.includes('за 1 год 00 хв від бази')")
        pg.locator('#ktDims input[name=t]').fill('62')
        pg.locator('#ktDims input[name=t]').blur()
        for _ in range(50):                                                    # до 10 с; на базі зміни немає — падає твердження, не очікування
            if '62 т' in pg.locator('#ktIsoNote').inner_text():
                break
            pg.wait_for_timeout(200)
        note = pg.locator('#ktIsoNote').inner_text()
        assert '4 × 2,55 × 16,5 м, 62 т' in note and 'від бази' in note, note
        sent = [req.get('costing_options') for a, req in eng.seen if a == 'isochrone']
        assert sent == [{'truck': geo.TRUCK}, {'truck': {**geo.TRUCK, 'weight': 62.0}}], sent
        assert pg.errors == [], pg.errors
    finally:
        c.close(); eng.close()


def test_truck_time_and_reach_zone_follow_the_entered_travel_speed(browser, srv, tmp_path):
    """Трал із технікою їде повільніше, ніж дозволяє дорога: час автопоїзда = довжина його маршруту ÷ введена середня
    швидкість (типово 40 км/год), зона досяжності — шлях дорогами до v·T; обидва числа — з однієї моделі."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktTools summary').click()
        pg.locator('#ktIsoMin').select_option('90')
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        assert '151,2 км · 3 год 47 хв' in text and 'за середньої швидкості 40 км/год' in text, text      # 226,8 хв → 227
        pg.locator('#ktSpeed').fill('60')
        pg.locator('#ktSpeed').blur()
        pg.wait_for_function("() => document.querySelector('#ktPanel').textContent.includes('за середньої швидкості 60 км/год')")
        assert '151,2 км · 2 год 32 хв' in pg.locator('#ktPanel').inner_text()                              # 151,2 хв → 152
        pg.wait_for_function("() => document.getElementById('ktIsoNote').textContent.includes('зі швидкістю 60 км/год: дорогами до 90 км')")
        zones = [req['contours'] for a, req in eng.seen if a == 'isochrone']
        assert zones[0] == [{'distance': 60.0}] and zones[-1] == [{'distance': 90.0}], zones                # 40 і 60 км/год × 1,5 год
        pg.locator('#ktSpeed').fill('200')                                                                  # поза межами: зупинка, а не час за іншою швидкістю
        pg.locator('#ktSpeed').blur()
        assert settled(pg, "document.querySelector('#ktPanel .kt-err') !== null"), pg.locator('#ktPanel').inner_text()
        text, why = pg.locator('#ktPanel').inner_text(), 'Розрахунок зупинено. Виправте: швидкість — число від 10 до 90 км/год.'
        assert why in text and 'за середньої швидкості' not in text and pg.locator('#ktPanel .is-truck').count() == 0, text
        assert why in pg.locator('#ktIsoNote').inner_text()
        assert pg.evaluate("window.pbtMap.getSource('iso').getData().then(d => d.features.length)") == 0   # і зони за іншою швидкістю немає
        assert [li.get_attribute('class') for li in pg.locator('#ktNorms li').all()] == ['is-ok', 'is-local', 'is-heat']   # габарити тут ні до чого
        pg.locator('#ktSpeed').fill('47.5')                                                                 # дробова швидкість у межах — як введено
        pg.locator('#ktSpeed').blur()
        assert settled(pg, "document.querySelector('#ktPanel').textContent.includes('за середньої швидкості 47,5 км/год')"), pg.locator('#ktPanel').inner_text()
        assert '151,2 км · 3 год 11 хв' in pg.locator('#ktPanel').inner_text()                              # 151,2 ÷ 47,5 = 190,99 хв → 191
        assert [e for e in pg.errors if '/api/geo/' in e] == [], pg.errors
    finally:
        c.close(); eng.close()


def test_restriction_signs_come_from_the_data_layer_with_plain_labels_and_an_honest_note(browser, srv, tmp_path):
    c, pg = open_map(browser, srv, tmp_path, 'http://127.0.0.1:9')
    try:
        assert pg.evaluate("!!window.pbtMap.getSource('restr')")
        pg.wait_for_function("() => window.pbtMap.getSource('restr').getData().then(d => d.features.length === 3)")
        labels = pg.evaluate("window.pbtMap.getSource('restr').getData().then(d => d.features.map(f => [f.properties.kind, f.properties.label, f.geometry.coordinates]))")
        assert labels == [['h', '↕ 3,5 м', [34.9, 49.6]], ['x', 'вантажним зась', [34.95, 49.61]], ['a', 'вісь 8 т', [34.85, 49.59]]]
        note = pg.locator('#ktRestrNote').text_content()
        assert 'Знаків обмежень на карті: 3' in note and 'не означає, що обмеження немає' in note
        assert pg.evaluate("window.pbtMap.hasImage('sign') && window.pbtMap.hasImage('sign-x') && window.pbtMap.hasImage('shield')")
        pg.locator('#ktTools summary').click()
        pg.locator('#ktLayers input[data-layers="restr"]').uncheck()
        assert pg.evaluate("window.pbtMap.getLayoutProperty('restr', 'visibility')") == 'none'
        assert [e for e in pg.errors if '/api/geo/' not in e] == [], pg.errors
    finally:
        c.close()


def test_click_names_the_real_osm_surface_and_warns_when_the_truck_exceeds_a_posted_limit(browser, srv, tmp_path):
    """Шар roads.sqlite: замість категорії рушія «тверде, рівне» панель називає матеріал і стан з OSM, а обмеження
    маси лінії порівнює з введеними габаритами. Без шару панель каже «в OSM не записано» (тест кліку вище)."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        with sqlite3.connect(tmp_path / 'geo' / 'roads.sqlite') as db:
            db.execute('CREATE TABLE road(id INTEGER PRIMARY KEY, tags TEXT NOT NULL)')
            db.execute('INSERT INTO road VALUES (?, ?)', (882849313, json.dumps({'surface': 'asphalt', 'smoothness': 'bad', 'maxweight': '30', 'bridge': 'yes', 'toll': 'no'})))
        db.close()
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        for part in ('асфальт', 'поганий', 'Обмеження: маса', '30 т', 'Автопоїзд не проходить: маса 40 т понад 30 т', 'Дані лінії OSM 882849313'):
            assert part in text, (part, text)
        assert 'тверде, рівне' not in text and 'не записано' not in text, text       # категорія рушія не підміняє даних
        assert 'міст' in text and 'платна дорога' not in text, text                 # toll=no — відсутність ознаки
        pg.locator('#ktTools summary').click()
        pg.locator('#ktDims input[name=t]').fill('24')
        pg.locator('#ktDims input[name=t]').blur()
        pg.wait_for_function("() => document.querySelector('#ktPanel').textContent.includes('24 т') && !document.querySelector('#ktPanel .kt-road-warn')")
        assert pg.errors == [], pg.errors
    finally:
        c.close(); eng.close()


def test_a_long_value_in_the_panel_wraps_inside_the_panel_instead_of_running_off_its_edge(browser, srv, tmp_path):
    """13.12 (живий сайт, знімок 1440 × 900): рядок «Покриття — в OSM не записано; оцінка рушія: тверде, рівне» виходив за
    правий край панелі й обрізався — значення рядка не переносилось (white-space: nowrap). Тепер переноситься."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        assert 'в OSM не записано' in pg.locator('#ktPanel').inner_text()
        over = pg.evaluate("""() => { const p = document.getElementById('ktPanel').getBoundingClientRect();
            return [...document.querySelectorAll('#ktPanel .kt-rows li > *')].map(e => [e.textContent, Math.round(e.getBoundingClientRect().right - p.right)])
              .filter(([, d]) => d > 0); }""")
        assert over == [], over                                              # жоден рядок не виходить за край панелі
        assert pg.evaluate("document.getElementById('ktPanel').scrollWidth <= document.getElementById('ktPanel').clientWidth")
    finally:
        c.close(); eng.close()


def test_when_the_engine_gives_no_route_sheet_the_panel_says_the_route_is_unchecked(browser, srv, tmp_path):
    """Аудит 13.12: рушій не дав листа (довгий маршрут понад межу trace, збій) — панель мовчала, і логіст бачив маршрут без
    жодного застереження, наче перевірений. Тепер прямо: лист не побудовано, обмеження не перевірено."""
    eng = Engine(fail_actions=('trace_attributes',))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        assert 'Лист маршруту не побудовано' in text and 'не перевірено' in text, text
        assert 'Державними дорогами' not in text
    finally:
        c.close(); eng.close()


def test_the_axle_scheme_of_the_truck_gives_the_legal_verdict_and_the_state_fee_per_kilometre(browser, srv, tmp_path):
    """Схема осей трала (типово: законний 3+3 на 40 т — та сама маса, що в полі «Маса») → вердикт за ПДР 22.5б/в і державна
    плата за постановою КМУ № 879 (ядро — web/js/karta-axles.mjs). Курс євро НБУ вводить логіст. Рецензія PR 185: зміна осей
    переносить їх суму в масу маршруту; маса, вписана руками інакше, — застереження, за якою масою рахується маршрут."""
    c, pg = open_map(browser, srv, tmp_path, 'http://127.0.0.1:9')
    try:
        assert pg.locator('#ktAxleOut').count() == 1 and pg.locator('#ktAxleCount').count() == 1, 'панелі осей немає'
        pg.locator('#ktTools summary').click()
        out = pg.locator('#ktAxleOut')
        text = out.inner_text()
        assert 'Осі й маса в нормі: маса 40 т з 40 т' in text and 'строєні осі: 17,5 т з 24 т' in text and '0 €/км' in text, text
        assert pg.locator('#ktDims input[name=t]').input_value() == '40' and 'Маса в габаритах' not in text   # один автопоїзд
        pg.locator('#ktEur').fill('50'); pg.locator('#ktEur').blur()
        for i in (3, 4, 5):
            pg.locator(f'#ktAxles input[name=t{i}]').fill('8.4')
        pg.locator('#ktAxles input[name=t5]').blur()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('Потрібен дозвіл: маса 47,7 т з 40 т')"), out.inner_text()
        assert '0,5 €/км' in out.inner_text() and '≈ 2500 грн за 100 км' in out.inner_text(), out.inner_text()
        assert settled(pg, "document.querySelector('#ktDims input[name=t]').value === '47.7'")          # маса маршруту — сума осей
        pg.locator('#ktDims input[name=t]').fill('45'); pg.locator('#ktDims input[name=t]').blur()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('маршрут і зона рахуються за 45 т')"), out.inner_text()
        assert pg.locator('#ktAxles input[type=number]').count() == 11 and pg.locator('#ktAxles input[type=checkbox]').count() == 12
        assert all(pg.locator('#ktAxles input[type=number]').nth(i).get_attribute('aria-label') for i in range(11))
        # рецензія PR 166: кількість осей змінна — 2+2 має межу 36 т; введені значення перших осей зберігаються
        pg.locator('#ktAxleCount').fill('4'); pg.locator('#ktAxleCount').blur()
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 7")
        assert pg.locator('#ktAxles input[name=t3]').input_value() == '8.4'
        pg.locator('#ktAxles input[name=p2]').check()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('з 36 т')"), out.inner_text()
        pg.locator('#ktAxleCount').fill('9'); pg.locator('#ktAxleCount').blur()
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 17")
        pg.locator('#ktAxleCount').fill('2'); pg.locator('#ktAxleCount').blur()          # одиночний двовісний: межа 18 т
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('з 18 т')"), out.inner_text()
        pg.locator('#ktAxleCount').fill('9'); pg.locator('#ktAxleCount').blur()
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 17")
        pg.locator('#ktAxleCount').fill('0'); pg.locator('#ktAxleCount').blur()          # 14.12: «0» → мінімум 2, а не типові 6
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 3"), pg.locator('#ktAxles input[type=number]').count()
        assert pg.errors == [] or all('/api/geo/' in e for e in pg.errors), pg.errors
    finally:
        c.close()


def test_axle_count_is_held_to_two_to_nine_and_the_mass_warning_and_fee_follow_every_input(browser, srv, tmp_path):
    """Аудит CI №7: рішення karta.js, яких не стосувався жоден мутант. Кількість осей поза 2–9 — межа таблиці, а не
    одна вісь чи десята; маса в габаритах БІЛЬША за суму осей — теж розбіжність; група понад норму — червоним; новий
    курс євро одразу перераховує плату в гривнях."""
    c, pg = open_map(browser, srv, tmp_path, 'http://127.0.0.1:9')
    try:
        pg.locator('#ktTools summary').click()
        out = pg.locator('#ktAxleOut')
        assert '≈' not in out.inner_text(), out.inner_text()                       # курсу ще немає — гривень не вигадуємо
        pg.locator('#ktEur').fill('50'); pg.locator('#ktEur').blur()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('≈ 0 грн за 100 км')"), out.inner_text()
        pg.locator('#ktDims input[name=t]').fill('50'); pg.locator('#ktDims input[name=t]').blur()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('Маса в габаритах — 50 т, а сума осей — 40 т')"), out.inner_text()
        for i in (3, 4, 5):
            pg.locator(f'#ktAxles input[name=t{i}]').fill('8.4')
        pg.locator('#ktAxles input[name=t5]').blur()
        assert settled(pg, "document.getElementById('ktAxleOut').textContent.includes('строєні осі: 25,2 т з 24 т')"), out.inner_text()
        assert out.locator('li', has_text='строєні осі').get_attribute('class') == 'is-permit'
        pg.locator('#ktAxleCount').fill('1'); pg.locator('#ktAxleCount').blur()
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 3"), pg.locator('#ktAxles input[type=number]').count()
        pg.locator('#ktAxleCount').fill('15'); pg.locator('#ktAxleCount').blur()
        assert settled(pg, "document.querySelectorAll('#ktAxles input[type=number]').length === 17"), pg.locator('#ktAxles input[type=number]').count()
    finally:
        c.close()


def test_an_axle_edit_sends_the_new_axle_sum_to_the_engine_for_the_chosen_point(browser, srv, tmp_path):
    """Рецензія PR 185: осі й маршрут — один автопоїзд. Зміна осі переносить суму в поле маси І перераховує маршрут:
    рушій отримує нову масу, панель називає її."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktTools summary').click()
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        for i in (3, 4, 5):
            pg.locator(f'#ktAxles input[name=t{i}]').fill('8.4')
        pg.locator('#ktAxles input[name=t5]').blur()
        assert settled(pg, "document.querySelector('#ktPanel').textContent.includes('4 × 2,55 × 16,5 м, 47,7 т')"), pg.locator('#ktPanel').inner_text()
        assert quiet(pg), pg.geo
        assert {**geo.TRUCK, 'weight': 47.7} in [req['costing_options']['truck'] for a, req in eng.seen if a == 'route' and req['costing'] == 'truck']
    finally:
        c.close(); eng.close()


def test_the_route_sheet_lists_issues_by_kilometre_and_says_when_it_was_cut(browser, srv, tmp_path):
    """Лист маршруту: кожне застереження — з кілометром від бази; лист, обрізаний сервером (complete: false, понад
    SHEET_RUNS ділянок), прямо каже, що скорочений, — інакше хвіст маршруту виглядає перевіреним."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE)))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        with sqlite3.connect(tmp_path / 'geo' / 'roads.sqlite') as db:
            db.execute('CREATE TABLE road(id INTEGER PRIMARY KEY, tags TEXT NOT NULL)')
            db.execute('INSERT INTO road VALUES (?, ?)', (882849313, json.dumps({'maxweight': '30'})))
        db.close()

        def cut(route):
            r = route.fetch(); j = r.json()
            if j.get('truck') and j['truck'].get('sheet'):
                j['truck']['sheet']['complete'] = False
            route.fulfill(response=r, json=j)
        pg.route('**/api/geo/route?*', cut)
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        pg.wait_for_function("() => document.querySelector('#ktPanel .is-truck')")
        text = pg.locator('#ktPanel').inner_text()
        assert 'Державними дорогами' in text and 'Лист скорочено: маршрут довший за межу.' in text, text
        issues = pg.locator('#ktPanel .kt-road-warn').last.locator('li').all_inner_texts()
        assert any(i.startswith('0 км · ') and 'Автопоїзд не проходить: маса 40 т понад 30 т' in i for i in issues), issues
    finally:
        c.close(); eng.close()


def test_a_point_the_engine_cannot_reach_by_any_road_is_named_as_such_not_as_an_outage(browser, srv, tmp_path):
    """Рушій відповів 400 (поруч немає проїзної дороги) — сервер каже no_route, і панель називає саме це, а не «маршрути
    тимчасово недоступні»: логіст має шукати іншу точку, а не чекати."""
    eng = Engine(fail=400)
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        pg.locator('#ktMap canvas').click(position={'x': 300, 'y': 300})
        assert settled(pg, "document.querySelector('#ktPanel .kt-err') !== null"), pg.locator('#ktPanel').inner_text()
        text = pg.locator('#ktPanel').inner_text()
        assert 'Дорогою сюди не доїхати' in text and 'тимчасово недоступні' not in text, text
    finally:
        c.close(); eng.close()


def test_premium_map_style_is_distinct_and_crisp(browser, srv, tmp_path):
    """Стиль «Денна сталь» (15.12): світла основа (не похмура), вода відрізняється від доріг, дороги світлішають за
    класом (ієрархія), маршрут тралу — золото зі сяйвом і білим кантом; легкового шару немає. Перевірка на зібраному
    стилі, тож регресія кольору чи порядку шарів — червона."""
    eng = Engine(shapes=(polyline6(LINE), polyline6(LINE[::2])))
    c, pg = open_map(browser, srv, tmp_path, eng.url)
    try:
        st = pg.evaluate("""() => { const m = window.pbtMap, L = m.getStyle().layers, idx = id => L.findIndex(x => x.id === id);
          const col = (id, p) => { try { return m.getPaintProperty(id, p); } catch (e) { return null; } };
          return { ids: L.map(x => x.id), bg: col('bg','background-color'), water: col('water','fill-color'),
            service: col('service','line-color'), trunk: col('trunk','line-color'),
            route: col('route-truck','line-color'), routeCase: col('route-truck-case','line-color'),
            order: { farmland: idx('lc-farmland'), water: idx('water'), trunk: idx('trunk'),
                     glow: idx('route-glow'), case: idx('route-truck-case'), route: idx('route-truck') } }; }""")
        lum = lambda h: (lambda r, g, b: .2126 * r + .7152 * g + .0722 * b)(*(int(h[i:i+2], 16) for i in (1, 3, 5)))
        assert lum(st['bg']) > 40, ('основа надто темна', st['bg'])                               # не похмура
        assert st['water'] not in (st['service'], st['trunk']), ('вода зливається з дорогою', st)  # вода ≠ дорога
        assert lum(st['trunk']) > lum(st['service']) + 40, ('немає ієрархії доріг', st)            # магістраль світліша
        assert st['route'].lower() == '#fdc501' and st['routeCase'].lower() == '#ffffff'           # золото + білий кант
        assert 'route-auto' not in st['ids'], 'легковий шар має бути прибраний'
        o = st['order']
        assert o['farmland'] < o['water'] < o['trunk'], ('порядок: ландшафт під водою під дорогами', o)
        assert o['glow'] < o['case'] < o['route'], ('маршрут: сяйво під кантом під золотом', o)
        assert pg.errors == [], pg.errors
    finally:
        c.close(); eng.close()
