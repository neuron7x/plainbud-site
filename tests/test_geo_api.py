"""Гео-API (docs/geo/SPEC.md): фасад над рушієм маршрутів і файлами геоданих. Рушій тут — підставний (форма відповідей
Valhalla); справжній граф перевіряє ops/geo/verify_routes.py у geo-build.yml. Немає даних чи рушія → 503, не число."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.request

import pytest

import server.geo as geo
import server.geodesy as geodesy
from test_leads import srv  # noqa: F401

POLTAVA, KHARKIV = (49.5883, 34.5514), (49.9935, 36.2304)
PLACES = [['Харків', 'city', 49.9935, 36.2304, 1421125, 'UA63120270010096107'], ['Полтава', 'city', 49.5883, 34.5514, 279593, ''],
          ['Полтавка', 'village', 47.6, 36.0, 800, ''], ["Слов'янськ", 'city', 48.85, 37.6, 105000, ''],
          ['Яреськи', 'village', 49.8567, 33.9011, 1900, ''], ['Абазівка', 'village', 49.6312, 34.4212, 1300, '']]


class Engine:
    """Підставний рушій: запам'ятовує запити; route — довжина за costing; locate — одне ребро."""

    def __init__(self, fail=None, shapes=('shape-auto', 'shape-truck'), truck_fail=False, fail_actions=(), empty_trace=False, delay=0):
        self.seen, outer = [], self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                action = self.path.strip('/'); outer.seen.append((action, req))
                time.sleep(delay)                                  # повільний рушій: запит тримає свій слот
                if fail or action in fail_actions:
                    self.send_response(fail or 500); self.send_header('Content-Length', '0'); return self.end_headers()
                if action == 'route' and truck_fail and req['costing'] == 'truck':
                    self.send_response(400); self.send_header('Content-Length', '0'); return self.end_headers()
                if action == 'route':
                    truck = req['costing'] == 'truck'
                    out = {'trip': {'summary': {'length': 151.234 if truck else 144.96, 'time': 9100 if truck else 6840},
                                    'legs': [{'shape': shapes[truck]}]}}
                elif action == 'trace_attributes' and empty_trace:
                    out = {'edges': []}
                elif action == 'trace_attributes':                 # форма маршруту ребро за ребром: лінія 882849313 двома ребрами, міст 100, ребро без лінії
                    out = {'edges': [{'way_id': 882849313, 'length': 10.0, 'road_class': 'trunk'}, {'way_id': 882849313, 'length': 5.5, 'road_class': 'trunk'},
                                     {'way_id': 100, 'length': 3.0, 'road_class': 'secondary'}, {'length': 1.25, 'road_class': 'service_other'}]}
                elif action == 'locate':
                    out = [{'edges': [{'edge_info': {'names': ['М-03', 'Харківське шосе'], 'way_id': 882849313},
                                       'edge': {'classification': {'classification': 'trunk', 'surface': 'paved_smooth', 'use': 'road'}, 'bridge': True}}]}]
                else:
                    out = {'features': [{'geometry': {'type': 'Polygon', 'coordinates': [[[34.5, 49.5], [34.6, 49.5], [34.6, 49.6], [34.5, 49.5]]]},
                                         'properties': {'fillColor': '#f00'}}, {'geometry': None}]}
                raw = json.dumps(out).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'

    def close(self):
        self.httpd.shutdown(); self.httpd.server_close()


@pytest.fixture
def geo_dir(tmp_path):
    d = tmp_path / 'geo'; d.mkdir()
    (d / 'places.json').write_text(json.dumps({'places': PLACES}, ensure_ascii=False), encoding='utf-8')
    (d / 'ukraine.pmtiles').write_bytes(bytes(range(256)) * 64)
    (d / 'manifest.json').write_text(json.dumps({'osm': {'timestamp': '2026-12-10T21:20:00Z', 'license': '© учасники OpenStreetMap, ODbL 1.0'},
                                                 'tools': {'planetiler': 'v0.11.2'}, 'files': {'ukraine.pmtiles': {'sha256': 'ab' * 32}}}), encoding='utf-8')
    return d


def get(base, path, headers=None, method='GET'):
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers or {}, method=method), timeout=10) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_route_returns_both_profiles_and_the_wgs84_geodesic(srv, geo_dir):
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304&h=4.5&t=62')
        out = json.loads(raw)
        assert code == 200 and out['ok'] is True
        assert out['auto'] == {'km': 145.0, 'min': 114, 'shape': 'shape-auto'}
        assert {k: out['truck'][k] for k in ('km', 'min', 'shape')} == {'km': 151.2, 'min': 152, 'shape': 'shape-truck'}
        assert out['geodesic_km'] == round(geodesy.inverse(*POLTAVA, *KHARKIV) / 1000, 2) and 125 < out['geodesic_km'] < out['auto']['km']
        (_, car), (_, truck) = [(a, req) for a, req in eng.seen if a == 'route']
        assert car['costing'] == 'auto' and car['locations'] == [{'lat': 49.5883, 'lon': 34.5514}, {'lat': 49.9935, 'lon': 36.2304}]
        assert truck['costing_options']['truck'] == {**geo.TRUCK, 'height': 4.5, 'weight': 62.0}      # габарити на запит
    finally:
        eng.close()


@pytest.mark.parametrize('query', ['from=49.58,34.55&to=55.75,37.61', 'from=49.58,34.55', 'from=nan,34.5&to=49.9,36.2',
                                   'from=49.58,34.55&to=49.99,36.23&h=40', 'from=49.58;34.55&to=49.99,36.23',
                                   'from=49.58,34.55&to=49.99,36.23&t=abc'])
def test_route_rejects_points_outside_ukraine_and_absurd_dimensions_before_the_engine(srv, geo_dir, query):
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        code, raw, _ = get(s.base, '/api/geo/route?' + query)
        assert code == 400 and json.loads(raw)['ok'] is False and eng.seen == []
    finally:
        eng.close()


def test_engine_down_or_failing_is_503_and_no_route_is_400(srv, geo_dir):
    s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL='http://127.0.0.1:9')                    # ніхто не слухає
    assert get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')[0] == 503
    for status, want in ((500, 503), (400, 400)):
        eng = Engine(fail=status)
        try:
            s.kill()                                                                 # одна база — один процес (flock)
            s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
            code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')
            assert code == want and json.loads(raw)['ok'] is False
        finally:
            eng.close()


def test_point_reachable_by_car_but_not_by_truck_is_reported_per_profile(srv, geo_dir):
    """Виміряно 11.12.2026 на графі: вул. Римарська, Харків — легковий 145,6 км, автопоїзд «шляху немає»."""
    eng = Engine(truck_fail=True)
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')
        out = json.loads(raw)
        assert code == 200 and out['auto']['km'] == 145.0 and out['truck'] is None and out['geodesic_km'] > 100
    finally:
        eng.close()


def test_locate_gives_nearest_settlement_and_road_class_and_surface(srv, geo_dir):
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        out = json.loads(get(s.base, '/api/geo/locate?at=49.6300,34.4300')[1])
        assert out['place']['name'] == 'Абазівка' and 0.3 < out['place']['km'] < 1.5      # не Полтава за 9 км
        assert out['road'] == {'names': ['М-03', 'Харківське шосе'], 'way': 882849313, 'osm': None, 'class': 'trunk',
                               'surface': 'paved_smooth', 'use': 'road', 'bridge': True, 'tunnel': False}   # шару ознак немає — osm порожній
    finally:
        eng.close()


def test_search_ranks_prefix_then_kind_then_population_and_folds_apostrophes(srv, geo_dir):
    s = srv(GEO_DIR=geo_dir)
    names = lambda q: [p['name'] for p in json.loads(get(s.base, '/api/geo/search?q=' + urllib.request.quote(q))[1])['places']]  # noqa: E731
    assert names('полтав') == ['Полтава', 'Полтавка']
    assert names('слов’янськ') == ["Слов'янськ"] and names('ськи') == ['Яреськи']
    assert get(s.base, '/api/geo/search?q=x')[0] == 400


def _naive_search(rows, q, limit=8):
    """Еталон — пошук до аудиту 13.12 (сервер №9): згортання кожної назви на кожен запит, повне сортування."""
    q = ' '.join(str(q).casefold().replace('ʼ', "'").replace('’', "'").split())
    if not 2 <= len(q) <= 60:
        return 'bad'
    hits = []
    for r in rows:
        n = r[0].casefold().replace('ʼ', "'").replace('’', "'")
        if q in n:
            hits.append((not n.startswith(q), geo.KINDS[r[1]], -r[4], r[0], r))
    hits.sort(key=lambda h: h[:4])
    return [{'name': h[4][0], 'kind': h[4][1], 'lat': h[4][2], 'lon': h[4][3], 'population': h[4][4], 'katottg': h[4][5]}
            for h in hits[:limit]]


SEARCH_PLACES = PLACES + [["Пʼятихатки", 'town', 48.4, 33.7, 18000, ''], ['П’ятигори', 'village', 49.7, 30.0, 600, ''],
                          ["П'ятничани", 'village', 49.2, 28.5, 3000, ''], ['Ґалаґанівка', 'hamlet', 51.0, 31.0, 40, ''],
                          ['Гвоздів', 'village', 50.2, 30.6, 2100, ''], ['Kyiv Test', 'city', 50.45, 30.52, 2900000, '']] + \
                [[f'Полтавське {i}', ('city', 'town', 'village', 'hamlet')[i % 4], 49.0, 34.0, i * 7 % 50, ''] for i in range(40)]
SEARCH_QUERIES = ['полтав', 'ПОЛТАВ', 'п’ят', "п'ят", 'пʼят', 'ґала', 'гала', 'kyiv', 'KYIV t', '  полтавське   1 ', 'ськ', 'ка',
                  '', 'x', 'я' * 60, 'я' * 61, 'zz', 'Полтавське 3']


def _bind_places(monkeypatch, tmp_path, rows):
    monkeypatch.setattr(geo, '_places', {'mtime': None, 'rows': [], 'grid': {}, 'names': []})
    for name in ('_geodesy', '_dir', '_engine_url'):
        monkeypatch.setattr(geo, name, getattr(geo, name))
    (tmp_path / 'places.json').write_text(json.dumps({'places': rows}, ensure_ascii=False), encoding='utf-8')
    geo.bind(geodesy, tmp_path, 'http://127.0.0.1:9')


def _search(q):
    try:
        return geo.search(q)
    except geo.BadRequest:
        return 'bad'


def test_search_matches_the_naive_reference_on_every_query(monkeypatch, tmp_path):
    assert hasattr(geo, '_fold'), 'згортання назв — окрема функція, назви згортаються раз на версію файла'
    _bind_places(monkeypatch, tmp_path, SEARCH_PLACES)
    for q in SEARCH_QUERIES:
        assert _search(q) == _naive_search(SEARCH_PLACES, q), q
    assert _search('ка') != 'bad' and len(_search('полтавське')) == 8               # набір справді перевіряє ліміт і хвіст сортування


def test_search_folds_names_once_per_file_version_not_per_request(monkeypatch, tmp_path):
    assert hasattr(geo, '_fold'), 'згортання назв — окрема функція, назви згортаються раз на версію файла'
    calls = []
    fold = geo._fold
    monkeypatch.setattr(geo, '_fold', lambda text: calls.append(text) or fold(text))
    _bind_places(monkeypatch, tmp_path, SEARCH_PLACES)
    for _ in range(5):
        assert [p['name'] for p in geo.search('пʼятих')] == ["Пʼятихатки"]
    assert len(calls) == len(SEARCH_PLACES) + 5                                      # назви — раз; запит — щоразу
    path = tmp_path / 'places.json'                                                  # нова версія файла → кеш назв оновлюється
    path.write_text(json.dumps({'places': [['Нова Пʼятихатка', 'village', 48.0, 33.0, 10, '']]}, ensure_ascii=False), encoding='utf-8')
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert [p['name'] for p in geo.search("п'ятих")] == ['Нова Пʼятихатка']


def test_isochrone_passes_one_polygon_and_rejects_unknown_contours(srv, geo_dir):
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        out = json.loads(get(s.base, '/api/geo/iso?at=49.5883,34.5514&min=30&profile=truck')[1])
        assert len(out['features']) == 1 and out['features'][0]['properties'] == {'minutes': 30, 'costing': 'truck'}
        assert eng.seen[0][1]['contours'] == [{'time': 30}] and eng.seen[0][1]['costing'] == 'truck'
        assert get(s.base, '/api/geo/iso?at=49.5883,34.5514&min=31')[0] == 400
        assert get(s.base, '/api/geo/iso?at=49.5883,34.5514&min=30&profile=plane')[0] == 400
    finally:
        eng.close()


def test_isochrone_for_the_truck_uses_the_same_dimensions_as_the_route(srv, geo_dir):
    """Без costing_options рушій рахує власний типовий вантажний, а не наш автопоїзд 4,0 × 2,55 × 16,5 м, 40 т:
    зона досяжності й маршрут розходились би для того самого введеного вантажу."""
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        for query in ('profile=truck', 'profile=truck&h=4.5&t=62', 'profile=auto&h=4.5'):
            assert get(s.base, f'/api/geo/iso?at=49.5883,34.5514&min=60&{query}')[0] == 200
        typical, asked, car = (req for _, req in eng.seen)
        assert typical.get('costing_options') == {'truck': geo.TRUCK}
        assert asked.get('costing_options') == {'truck': {**geo.TRUCK, 'height': 4.5, 'weight': 62.0}}
        assert 'costing_options' not in car                                   # легковому габарити автопоїзда ні до чого
        assert get(s.base, '/api/geo/iso?at=49.5883,34.5514&min=60&profile=truck&w=9')[0] == 400
        assert len(eng.seen) == 3                                             # абсурдний габарит до рушія не йде
    finally:
        eng.close()


def test_reach_zone_by_road_distance_is_one_exclusive_contour_within_model_limits(srv, geo_dir):
    """Модель сталої швидкості автопоїзда (web/js/karta-travel.mjs): зона за час T при швидкості v — шлях дорогами
    не довший за v·T. Сервер приймає радіус у км і просить рушій ізодистанцію; час і відстань разом — відмова."""
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        code, raw, _ = get(s.base, '/api/geo/iso?at=49.5883,34.5514&km=40&profile=truck&t=62')
        assert code == 200, (code, raw[:200])
        assert json.loads(raw)['features'][0]['properties'] == {'km': 40.0, 'costing': 'truck'}
        sent = eng.seen[0][1]
        assert sent['contours'] == [{'distance': 40.0}] and sent['costing_options'] == {'truck': {**geo.TRUCK, 'weight': 62.0}}
        for bad in ('km=0.5', 'km=181', 'km=nan', 'km=abc', 'km=40&min=60', 'km='):
            assert get(s.base, f'/api/geo/iso?at=49.5883,34.5514&profile=truck&{bad}')[0] == 400, bad
        assert len(eng.seen) == 1                                             # жоден хибний запит не дійшов до рушія
    finally:
        eng.close()


def test_meta_shows_the_data_date_and_missing_data_is_503(srv, geo_dir, tmp_path):
    full = srv(GEO_DIR=geo_dir)
    out = json.loads(get(full.base, '/api/geo/meta')[1])
    assert out['osm_timestamp'] == '2026-12-10T21:20:00Z' and out['tiles_bytes'] == 16384 and out['tiles_sha256'] == 'ab' * 8
    full.kill()
    empty = srv(GEO_DIR=tmp_path / 'none')
    assert get(empty.base, '/api/geo/meta')[0] == 503 and get(empty.base, '/api/geo/search?q=' + urllib.request.quote('полтава'))[0] == 503
    assert get(empty.base, '/geo/ukraine.pmtiles', {'Range': 'bytes=0-9'})[0] == 404


def test_tiles_are_served_only_as_one_bounded_range(srv, geo_dir):
    s = srv(GEO_DIR=geo_dir)
    code, raw, h = get(s.base, '/geo/ukraine.pmtiles', {'Range': 'bytes=250-260'})
    assert code == 206 and raw == bytes([250, 251, 252, 253, 254, 255, 0, 1, 2, 3, 4]) and h['Content-Range'] == 'bytes 250-260/16384'
    assert h['Accept-Ranges'] == 'bytes' and h['ETag'] and h['Cache-Control'] == 'public, max-age=3600'
    code, raw, h = get(s.base, '/geo/ukraine.pmtiles', {'Range': 'bytes=16380-99999'})
    assert code == 206 and len(raw) == 4 and h['Content-Range'] == 'bytes 16380-16383/16384'
    for bad in ({}, {'Range': 'bytes=5-3'}, {'Range': 'bytes=0-9,20-29'}, {'Range': 'bytes=-5'}, {'Range': 'bytes=99999-100000'}):
        code, raw, h = get(s.base, '/geo/ukraine.pmtiles', bad)
        assert code == 416 and raw == b'' and h['Content-Range'] == 'bytes */16384', bad
    code, raw, h = get(s.base, '/geo/ukraine.pmtiles', method='HEAD')
    assert code == 200 and h['Content-Length'] == '16384' and raw == b''


def together(calls):
    """Запити, що стартують одночасно: [(base, path, headers)] → [(код, секунди, заголовки)] у тому ж порядку."""
    out, gate = [None] * len(calls), threading.Barrier(len(calls))

    def one(i, base, path, headers):
        gate.wait(timeout=30)
        t0 = time.monotonic()
        code, _, h = get(base, path, headers)
        out[i] = (code, time.monotonic() - t0, h)
    threads = [threading.Thread(target=one, args=(i, *call)) for i, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return out


def test_engine_calls_have_a_per_client_and_a_site_wide_ceiling_and_refusal_is_immediate(srv, geo_dir):
    """Запит у рушій тримає потік-з'єднання сайту до 12 с. Без стелі 128 таких запитів займали всі слоти — статика й
    /api/lead ставали недоступні (аудит 12.12). Тепер понад стелю клієнта — 429, понад стелю сайту — 503, обидва одразу
    й із Retry-After; запити без рушія (дата даних, статика, здоров'я) слота не беруть."""
    eng = Engine(delay=2.0)
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, TRUST_PROXY='1', GEO_PER_CLIENT='2', GEO_PARALLEL='3')
        at = '/api/geo/locate?at=49.6,34.6'
        one = together([(s.base, at, {'X-Forwarded-For': '203.0.113.5'})] * 5)
        assert sorted(code for code, _, _ in one) == [200, 200, 429, 429, 429], one
        assert all(sec < 1.5 and h['Retry-After'] == '2' for code, sec, h in one if code == 429), one    # відмова не чекає рушія
        many = together([(s.base, at, {'X-Forwarded-For': f'198.51.100.{i}'}) for i in range(1, 6)]
                        + [(s.base, '/api/geo/meta', {'X-Forwarded-For': '192.0.2.9'}), (s.base, '/', {}), (s.base, '/api/health', {})])
        assert sorted(code for code, _, _ in many[:5]) == [200, 200, 200, 503, 503], many                # п'ять різних клієнтів, три слоти сайту
        assert all(sec < 1.5 and h['Retry-After'] == '2' for code, sec, h in many[:5] if code == 503), many
        assert [code for code, _, _ in many[5:]] == [200, 200, 200] and all(sec < 1.5 for _, sec, _ in many[5:]), many
        assert get(s.base, at, {'X-Forwarded-For': '203.0.113.5'})[0] == 200                             # слоти повернулись
    finally:
        eng.close()


def test_tile_ranges_are_streamed_under_the_media_share_of_one_client(srv, tmp_path):
    """До 12.12 діапазон тайлів (до 8 МіБ) читався в пам'ять цілком і не мав межі на клієнта: кількадесят повільних
    читачів вичерпували MemoryMax=512M разом із прийомом заявок. Тепер тіло йде потоком під спільним із /media/
    лічильником клієнта й абсолютним дедлайном; байти — ті самі."""
    d = tmp_path / 'geo'; d.mkdir()
    blob = bytes(range(256)) * 4096 * 6                                         # 6 МіБ: більше за буфери сокета
    (d / 'ukraine.pmtiles').write_bytes(blob)
    s = srv(GEO_DIR=d, TRUST_PROXY='1', MEDIA_PER_CLIENT='2', MEDIA_BASE_S='1', MEDIA_MIN_RATE='1000000000', REQUEST_TIMEOUT='2')

    def slow(xff):                                                              # читач, що не читає: сервер упирається в запис
        c = socket.socket(); c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        c.connect(('127.0.0.1', s.port))
        c.sendall(f'GET /geo/ukraine.pmtiles HTTP/1.1\r\nHost: x\r\nRange: bytes=0-{len(blob) - 1}\r\nX-Forwarded-For: {xff}\r\n\r\n'.encode())
        c.settimeout(5)
        head = b''
        while b'\r\n' not in head:
            chunk = c.recv(1)
            if not chunk:
                break
            head += chunk
        return c, int(head.split()[1]) if head else 0
    held = [slow('203.0.113.5') for _ in range(2)]
    assert [code for _, code in held] == [206, 206]
    extra, code = slow('203.0.113.5')
    assert code == 429                                                          # третя відповідь тому самому клієнтові
    code, raw, h = get(s.base, '/geo/ukraine.pmtiles', {'Range': 'bytes=1048570-1048585', 'X-Forwarded-For': '192.0.2.9'})
    assert code == 206 and raw == blob[1048570:1048586] and h['Content-Length'] == '16'   # інший клієнт не постраждав; байти ті самі
    for _ in range(100):                                                        # дедлайн обриває повільних — слот повертається сам
        code = get(s.base, '/geo/ukraine.pmtiles', {'Range': 'bytes=0-9', 'X-Forwarded-For': '203.0.113.5'})[0]
        if code == 206:
            break
        time.sleep(.1)
    for c, _ in held + [(extra, 0)]:
        c.close()
    assert code == 206


def test_engine_url_must_be_loopback_http():
    for bad in ('https://127.0.0.1:4181', 'http://example.org:4181', 'http://user:pw@127.0.0.1:4181', 'file:///etc/passwd'):
        with pytest.raises(ValueError):
            geo.bind(geodesy, None, bad)


def test_module_scripts_and_glyphs_get_types_the_browser_accepts_under_nosniff(srv):
    s = srv()
    assert get(s.base, '/vendor/maplibre-gl.mjs')[2]['Content-Type'].startswith('text/javascript')
    assert get(s.base, '/fonts/glyphs/Noto%20Sans%20Regular/1024-1279.pbf')[2]['Content-Type'] == 'application/x-protobuf'


def test_missing_glyph_range_of_a_known_font_is_an_empty_pbf_not_a_404(srv):
    s = srv()
    code, raw, h = get(s.base, '/fonts/glyphs/Noto%20Sans%20Regular/1024-1279.pbf')
    assert code == 200 and len(raw) > 50_000                                      # вендорений діапазон — справжній файл
    code, raw, h = get(s.base, '/fonts/glyphs/Noto%20Sans%20Medium/19968-20223.pbf')
    assert code == 200 and raw == b'' and h['Content-Type'] == 'application/x-protobuf'
    for path in ('/fonts/glyphs/Other%20Font/0-255.pbf', '/fonts/glyphs/Noto%20Sans%20Regular/../../index.html', '/fonts/glyphs/Noto%20Sans%20Regular/abc.pbf'):
        assert get(s.base, path)[0] in (404, 200) and get(s.base, path)[1] != b'' or get(s.base, path)[0] == 404, path
    assert get(s.base, '/fonts/glyphs/Other%20Font/0-255.pbf')[0] == 404


SQUARE = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]   # noqa: E731


def test_click_names_hromada_raion_oblast_by_point_in_polygon_with_holes(srv, geo_dir):
    """Громада з «діркою» (місто-анклав — окрема громада): точка в дірці належить внутрішній громаді, не зовнішній."""
    outer = {'name': 'Диканська селищна громада', 'katottg': 'UA53080050000012345', 'bbox': [34.0, 49.0, 35.0, 50.0],
             'polygons': [[SQUARE(34.0, 49.0, 35.0, 50.0), SQUARE(34.4, 49.4, 34.6, 49.6)]]}
    inner = {'name': 'Полтавська міська громада', 'katottg': 'UA53080370000011111', 'bbox': [34.4, 49.4, 34.6, 49.6], 'polygons': [[SQUARE(34.4, 49.4, 34.6, 49.6)]]}
    levels = {'4': [{'name': 'Полтавська область', 'katottg': '', 'bbox': [33, 48, 36, 51], 'polygons': [[SQUARE(33, 48, 36, 51)]]}],
              '6': [{'name': 'Полтавський район', 'katottg': '', 'bbox': [34.0, 49.0, 35.0, 50.0], 'polygons': [[SQUARE(34.0, 49.0, 35.0, 50.0)]]}], '7': [outer, inner]}
    (geo_dir / 'admin.json').write_text(json.dumps({'levels': levels}, ensure_ascii=False), encoding='utf-8')
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        at = lambda q: json.loads(get(s.base, '/api/geo/locate?at=' + q)[1]).get('admin')   # noqa: E731
        assert at('49.5,34.5') == {'oblast': {'name': 'Полтавська область', 'katottg': ''}, 'raion': {'name': 'Полтавський район', 'katottg': ''},
                                   'hromada': {'name': 'Полтавська міська громада', 'katottg': 'UA53080370000011111'}}
        assert (at('49.2,34.2') or {}).get('hromada', {}).get('name') == 'Диканська селищна громада'
        assert at('48.5,35.5') == {'oblast': {'name': 'Полтавська область', 'katottg': ''}, 'raion': None, 'hromada': None}
    finally:
        eng.close()


def test_without_the_admin_layer_locate_still_answers_and_says_nothing_about_units(srv, geo_dir):
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        out = json.loads(get(s.base, '/api/geo/locate?at=49.63,34.43')[1])
        assert out.get('admin', 'ключа немає') is None and out['place']['name'] == 'Абазівка'
    finally:
        eng.close()


def test_restriction_layer_is_served_compressed_with_etag_and_missing_is_404(srv, geo_dir):
    s = srv(GEO_DIR=geo_dir)
    assert get(s.base, '/geo/restrictions.json')[0] == 404
    rows = {'fields': ['kind', 'value', 'lat', 'lon'], 'rows': [['h', 3.5, 49.6, 34.53]] * 400}
    (geo_dir / 'restrictions.json').write_text(json.dumps(rows), encoding='utf-8')
    code, raw, h = get(s.base, '/geo/restrictions.json')
    assert code == 200 and json.loads(raw) == rows and h['ETag'] and h.get('Content-Encoding') is None
    code, gz, h2 = get(s.base, '/geo/restrictions.json', {'Accept-Encoding': 'gzip'})
    import gzip
    assert code == 200 and h2['Content-Encoding'] == 'gzip' and json.loads(gzip.decompress(gz)) == rows and len(gz) < len(raw) / 5
    assert get(s.base, '/geo/restrictions.json', {'If-None-Match': h['ETag']})[0] == 304


def test_locate_adds_the_verbatim_osm_tags_of_the_way_under_the_point(srv, geo_dir):
    """Рушій дає категорію покриття (часто припущення за класом дороги); шар roads.sqlite — справжні теги лінії OSM
    за її ідентифікатором. Зламаний шар чи лінія без рядка — це «даних немає», а не помилка й не вигадка."""
    def layer(rows):
        path = geo_dir / 'roads.sqlite'
        path.unlink(missing_ok=True)
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE road(id INTEGER PRIMARY KEY, tags TEXT NOT NULL)')
            db.executemany('INSERT INTO road VALUES (?, ?)', rows)
        db.close()
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        road = lambda: json.loads(get(s.base, '/api/geo/locate?at=49.6300,34.4300')[1])['road']   # noqa: E731
        layer([(882849313, json.dumps({'surface': 'asphalt', 'smoothness': 'good', 'lanes': '3', 'maxweight': '30 t', 'bridge': 'yes'}))])
        got = road()
        assert got.get('way') == 882849313 and got.get('osm') == {'surface': 'asphalt', 'smoothness': 'good', 'lanes': '3', 'maxweight': '30 t', 'bridge': 'yes'}, got
        assert got['surface'] == 'paved_smooth'                               # категорія рушія лишається поруч
        layer([(1, json.dumps({'surface': 'gravel'}))])                       # лінії під точкою в шарі немає
        assert road()['osm'] is None
        layer([(882849313, 'не JSON')])
        assert road()['osm'] is None
        layer([(882849313, json.dumps(['surface', 'asphalt']))])              # не об'єкт
        assert road()['osm'] is None
        layer([(882849313, json.dumps({'surface': 'x' * 90, 'k' * 50: 'v'}))])
        assert road()['osm'] == {'surface': 'x' * 40, 'k' * 20: 'v'}          # обрізається й на виході сервера
        (geo_dir / 'roads.sqlite').write_bytes(b'not a database')
        assert road()['osm'] is None
    finally:
        eng.close()


def test_the_truck_route_carries_a_route_sheet_of_osm_lines_with_kilometres_from_the_start(srv, geo_dir):
    """Лист маршруту (план карти логіста, І1): рушій проходить форму маршруту автопоїзда ребро за ребром (trace_attributes),
    ребра однієї лінії OSM поспіль зливаються в ділянку з кілометром від старту, і кожна ділянка несе теги шару доріг.
    Так логіст бачить усі обмеження на шляху, а не лише під кліком."""
    with sqlite3.connect(geo_dir / 'roads.sqlite') as db:
        db.execute('CREATE TABLE road(id INTEGER PRIMARY KEY, tags TEXT NOT NULL)')
        db.execute('INSERT INTO road VALUES (100, ?)', (json.dumps({'bridge': 'yes', 'maxweight': '30', 'ref': 'Р-17'}),))
    db.close()
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')
        sheet = json.loads(raw)['truck'].get('sheet')
        assert code == 200 and sheet is not None, raw[:300]
        assert sheet == {'km': 19.8, 'complete': True, 'runs': [
            {'way': 882849313, 'from_km': 0.0, 'km': 15.5, 'class': 'trunk', 'osm': None},
            {'way': 100, 'from_km': 15.5, 'km': 3.0, 'class': 'secondary', 'osm': {'bridge': 'yes', 'maxweight': '30', 'ref': 'Р-17'}},
            {'way': None, 'from_km': 18.5, 'km': 1.25, 'class': 'service_other', 'osm': None}]}, sheet
        traced = [req for a, req in eng.seen if a == 'trace_attributes']
        assert len(traced) == 1 and traced[0]['encoded_polyline'] == 'shape-truck' and traced[0]['shape_match'] == 'edge_walk'
        assert set(traced[0]['filters']['attributes']) == {'edge.way_id', 'edge.length', 'edge.road_class'}
    finally:
        eng.close()


def test_without_the_engine_trace_the_route_stays_and_the_sheet_is_honestly_absent(srv, geo_dir):
    """Рушій не дав трейсу (помилка або порожній список ребер) — маршрут лишається, а листа немає: порожній трейс не може
    стати «0 км, обмежень немає, лист повний» (рецензія PR 160)."""
    for engine in (Engine(fail_actions=('trace_attributes',)), Engine(empty_trace=True)):
        try:
            s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=engine.url)
            code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')
            out = json.loads(raw)
            assert code == 200 and out['truck']['km'] == 151.2 and 'sheet' in out['truck'] and out['truck']['sheet'] is None, out
            s.kill()
        finally:
            engine.close()


def test_by_default_only_the_calls_the_public_map_uses_are_reachable(srv, geo_dir):  # noqa: F811
    """Рішення власника 15.12 + аудит 18.12: публічна /karta/ кличе лише locate і search (+ meta). route (3 виклики рушія
    до 2000 км), iso і шар обмежень трала — інструмент логіста, з інтернету — 404 без звернення до рушія."""
    (geo_dir / 'restrictions.json').write_text('{"type":"FeatureCollection","features":[]}')   # 404 — від перемикача, не від відсутнього файла
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, GEO_PUBLIC='')       # '' = не задано → типове meta,locate,search
        for path in ('/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304', '/api/geo/iso?at=49.5883,34.5514&min=30',
                     '/geo/restrictions.json'):
            code, raw, _ = get(s.base, path)
            assert (code, json.loads(raw)) == (404, {'ok': False, 'error': 'not_found'}), (path, code)
        assert eng.seen == [], eng.seen
        assert get(s.base, '/api/geo/meta')[0] == 200
        assert get(s.base, '/api/geo/locate?at=49.5883,34.5514')[0] == 200
    finally:
        eng.close()
