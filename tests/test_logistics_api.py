"""POST /api/v1/logistics/assess — контракт сайт → CRM (docs/geo/CRM_LOGISTICS_API.md) на справжньому процесі сервера
з підставним рушієм маршрутів: підпис, відмови з поясненням, склад відповіді, недоступний рушій."""
import hashlib
import hmac
import json
import urllib.error
import urllib.request

import pytest

from test_geo_api import Engine, geo_dir  # noqa: F401
from test_leads import srv  # noqa: F401

PATH = '/api/v1/logistics/assess'
SECRET = 'test-logistics-secret'
TRAWL = {'axles': [{'t': 7}, {'t': 9.5, 'twin': True}, {'t': 9.5, 'twin': True},
                   {'t': 8.4, 'twin': True, 'trailer': True}, {'t': 8.4, 'twin': True, 'trailer': True}, {'t': 8.4, 'twin': True, 'trailer': True}],
         'gaps': [3.6, 1.35, 5, 1.31, 1.31], 'h': 4.3, 'w': 3.2, 'l': 20}
BODY = {'from': {'lat': 49.5883, 'lon': 34.5514}, 'to': {'lat': 49.9935, 'lon': 36.2304}, 'vehicle': TRAWL, 'eur_rate': 44.5}


def call(base, body, secret=SECRET, ctype='application/json', sign=None):
    raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
    h = {'Content-Type': ctype}
    sig = sign if sign is not None else (hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest() if secret else None)
    if sig:
        h['X-PBT-Signature'] = sig
    try:
        with urllib.request.urlopen(urllib.request.Request(base + PATH, raw, h, method='POST'), timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def test_without_a_configured_secret_the_endpoint_does_not_exist(srv, geo_dir):  # noqa: F811
    s = srv(GEO_DIR=geo_dir, LOGISTICS_SECRET='')
    assert call(s.base, BODY)[0] == 404                                   # навіть підписаний запит: секрету немає — точки немає


def test_unsigned_or_wrongly_signed_requests_are_refused_before_any_computation(srv, geo_dir):  # noqa: F811
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        assert call(s.base, BODY, secret='')[0] == 401
        assert call(s.base, BODY, secret='other-secret')[0] == 401
        assert call(s.base, BODY, sign='0' * 64)[0] == 401
        assert eng.seen == []                                             # рушій не чіпали
        assert call(s.base, BODY, ctype='text/plain')[0] == 415
        assert call(s.base, b'{' + b' ' * 17000 + b'}')[0] == 413
        assert call(s.base, b'{not json')[0] == 400                       # підписаний, але не JSON
    finally:
        eng.close()


def test_signed_request_returns_route_sheet_axles_and_fee_in_contract_v1(srv, geo_dir):  # noqa: F811
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, BODY)
        assert code == 200 and out['ok'] is True and out['contract'] == 'logistics/v1' and out.get('scope') == 'truck'
        assert out['from'] == {'lat': 49.5883, 'lon': 34.5514, 'region': None}     # шару меж у фікстурі немає — null, не вгадане
        assert out['data'] == {'osm_timestamp': '2026-12-10T21:20:00Z', 'tiles_sha256': 'ab' * 8}     # походження відповіді
        assert out['route']['truck'] == {'km': 151.2, 'min': 152, 'shape': 'shape-truck', 'min_model': 227, 'speed_kmh': 40} and out['route']['auto']['km'] == 145.0
        assert out['route']['truck']['min_model'] == round(151.2 / 40 * 60)   # Д1: час моделі власника км÷40, min рушія лишається довідково
        st = out['axles']['state']
        assert st['mass'] == 51.2 and st['grossLimit'] == 40 and st['permit'] is True
        assert st['overDims'] == ['висота', 'ширина', 'довжина']
        assert st['feePerKm'] == pytest.approx(0.4 + 0.1 + 0.06 * 3)         # маса (44;52], строєні +5 % (0;5], три габарити
        assert out['axles']['local']['grossLimit'] == 24
        # лист: 4 ділянки підставного рушія без шару доріг → усе «без номера», плата за маршрут — 0 грн з поясненням
        assert out['sheet']['kinds'] == {'state': 0, 'local': 0, 'unknown': 19.8} and out['sheet']['noData'] == 19.8
        assert out['fee']['state_km'] is None and out['fee']['uah'] is None   # Д4: 0 ≠ null — без шару доріг км державними НЕВІДОМІ
        assert 'шару дорожніх ознак немає' in out['fee']['note']
        (_, truck_req), = [(a, r) for a, r in eng.seen if a == 'route' and r['costing'] == 'truck']
        assert truck_req['costing_options']['truck'] | {} == {'height': 4.3, 'width': 3.2, 'length': 20.0, 'weight': 51.2, 'axle_load': 9.5}   # Д2: найважча вісь зі схеми, не типові 10
    finally:
        eng.close()


def test_without_vehicle_only_the_road_distance_and_no_truck_is_invented(srv, geo_dir):  # noqa: F811
    """15.12 (CRM T10): у CRM немає осей і габаритів — довідка «Полтава → Лубни · км дорогами · не ціна». Без vehicle:
    лише легковий маршрут, рушій автопоїзда не викликається; трал, лист, осі й плата — null, scope каже чому."""
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, {'from': BODY['from'], 'to': BODY['to']})
        assert code == 200 and out['ok'] is True and out['contract'] == 'logistics/v1' and out.get('scope') == 'route', out
        assert out['route']['auto'] == {'km': 145.0, 'min': out['route']['auto']['min']} and out['route']['truck'] is None
        assert out['sheet'] is None and out['axles'] is None and out['fee'] is None
        assert out['data'] == {'osm_timestamp': '2026-12-10T21:20:00Z', 'tiles_sha256': 'ab' * 8}
        assert [r['costing'] for a, r in eng.seen if a == 'route'] == ['auto']          # трал не рахували зовсім
        code, out = call(s.base, {'from': BODY['from'], 'to': BODY['to'], 'eur_rate': 44.5})
        assert code == 422 and out['error'] == 'eur_rate', out                          # курс без автопоїзда — не мовчки
    finally:
        eng.close()


def test_from_and_to_name_their_oblast_to_tell_homonyms_apart(srv, geo_dir):  # noqa: F811
    """15.12 (CRM T10): «с. Миколаївка» є в багатьох областях — from/to несуть region за межами OSM; поза межами — null."""
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]   # noqa: E731
    levels = {'4': [{'name': 'Полтавська область', 'katottg': '', 'bbox': [33, 48, 36, 51], 'polygons': [[sq(33, 48, 36, 51)]]}], '6': [], '7': []}
    (geo_dir / 'admin.json').write_text(json.dumps({'levels': levels}, ensure_ascii=False), encoding='utf-8')
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, {'from': BODY['from'], 'to': BODY['to']})
        assert code == 200, out
        assert out['from'].get('region') == 'Полтавська область', out['from']                  # 49.59 N 34.55 E — у межах
        assert 'region' in out['to'] and out['to']['region'] is None, out['to']                # Харків — поза підставними межами
    finally:
        eng.close()


def test_place_names_resolve_through_the_settlement_list_and_the_answer_says_which(srv, geo_dir):  # noqa: F811
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, {**BODY, 'from': {'place': 'полтава'}, 'to': {'place': 'Харків'}})
        assert code == 200 and out['from']['place'] == 'Полтава' and out['to']['place'] == 'Харків'
        code, out = call(s.base, {**BODY, 'to': {'place': 'Ніде-Нема'}})
        assert code == 422 and out['error'] == 'to_not_found' and 'Ніде-Нема' in out['detail']
    finally:
        eng.close()


@pytest.mark.parametrize('patch, error', [
    ({'vehicle': {**TRAWL, 'gaps': [3.6]}}, 'vehicle'),                   # осі й відстані не узгоджені
    ({'vehicle': {**TRAWL, 'h': 9}}, 'vehicle'),
    ({'vehicle': {**TRAWL, 'colour': 'red'}}, 'vehicle'),
    ({'vehicle': {**TRAWL, 'axles': [{'t': 7, 'twin': 'yes'}, {'t': 9}]}}, 'vehicle'),
    ({'from': {'lat': 55.75, 'lon': 37.61}}, 'from'),                     # поза Україною
    ({'eur_rate': 0}, 'eur_rate'),
    ({'extra': 1}, 'body'),
])
def test_bad_input_is_422_with_a_human_reason_and_the_engine_untouched(srv, geo_dir, patch, error):  # noqa: F811
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, {**BODY, **patch})
        assert code == 422 and out['error'] == error and out['detail'], out
        assert [a for a, _ in eng.seen if a == 'route'] == []
    finally:
        eng.close()


@pytest.mark.parametrize('fail, code, error', [(500, 503, 'geo'), (400, 422, 'no_route')])
def test_engine_down_is_503_and_no_road_between_points_is_422(srv, geo_dir, fail, code, error):  # noqa: F811
    eng = Engine(fail=fail)
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        got = call(s.base, BODY)
        assert got[0] == code and got[1]['error'] == error, got
    finally:
        eng.close()


def test_the_reference_crm_client_speaks_the_contract_against_the_real_server(srv, geo_dir):  # noqa: F811
    """integrations/crm/logistics_client.py — файл, який CRM копіює до себе; тут він говорить зі справжнім процесом сайту."""
    import importlib.util
    assert (__import__('pathlib').Path(__file__).resolve().parents[1] / 'integrations' / 'crm' / 'logistics_client.py').exists(), \
        'integrations/crm/logistics_client.py відсутній'
    spec = importlib.util.spec_from_file_location('crm_logistics_client', __import__('pathlib').Path(__file__).resolve().parents[1] / 'integrations' / 'crm' / 'logistics_client.py')
    assert spec is not None and spec.loader is not None, 'integrations/crm/logistics_client.py відсутній'
    client = importlib.util.module_from_spec(spec); spec.loader.exec_module(client)
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        out = client.assess(s.base, SECRET, {**BODY, 'from': {'place': 'Полтава'}})
        assert out['contract'] == 'logistics/v1' and out['from']['place'] == 'Полтава' and out['axles']['state']['permit'] is True
        with pytest.raises(client.LogisticsError) as bad:
            client.assess(s.base, SECRET, {**BODY, 'eur_rate': -1})
        assert bad.value.status == 422 and bad.value.error == 'eur_rate' and bad.value.detail and not bad.value.retryable
        with pytest.raises(client.LogisticsError) as wrong:
            client.assess(s.base, 'not-the-secret', BODY)
        assert wrong.value.status == 401
        with pytest.raises(client.LogisticsError) as none:
            client.assess(s.base, '', BODY)
        assert none.value.error == 'no_secret'
        assert [a for a, _ in eng.seen if a == 'route'] == ['route', 'route']       # до рушія дійшов лише один запит (легковий + автопоїзд)
    finally:
        eng.close()


def test_a_truncated_road_sheet_leaves_the_route_fee_unknown_instead_of_understating_it():
    """Рецензія PR 191: обрізаний лист (complete=false) знає лише частину км державними — плата з них занижена.
    Тоді state_km і гривні — None, а примітка пояснює чому. Повний лист — плата рахується."""
    import types
    from pathlib import Path
    assert (Path(__file__).resolve().parents[1] / 'server' / 'logistics_api.py').exists(), 'server/logistics_api.py відсутній'
    import server.geo as real
    import server.logistics_api as api
    runs = [{'from_km': 0, 'km': 50.0, 'osm': {'ref': 'М-03', 'class': 'primary'}}]

    def fake(complete):
        g = types.SimpleNamespace(BadRequest=real.BadRequest, Unavailable=real.Unavailable, point=real.point)
        g.truck = lambda dims: {'costing': 'truck'}
        g.route = lambda a, b, routing: {'geodesic_km': 40, 'auto': {'km': 50, 'min': 40},
                                         'truck': {'km': 50, 'min': 50, 'shape': 's', 'sheet': {'km': 50, 'runs': runs, 'complete': complete}}}
        g.meta = lambda: {'osm_timestamp': 't', 'tiles_sha256': 'h'}
        g.admin_at = lambda p: None                                       # шару меж немає — region: null (інтерфейс geo)
        return g
    whole = api.assess(BODY, fake(True))
    assert whole['fee']['state_km'] == 50 and whole['fee']['uah'] is not None
    cut = api.assess(BODY, fake(False))
    assert cut['fee']['state_km'] is None and cut['fee']['uah'] is None
    # Д4 (аудит 15.12): 0 ≠ null. Маршрут суто місцевими дорогами (шар є, державних 0) → state_km 0, uah 0 («безкоштовно»),
    # а НЕ null: відрізняти «проїзд державними безкоштовний» від «невідомо».
    local = [{'from_km': 0, 'km': 50.0, 'osm': {'ref': 'О-1801', 'class': 'secondary'}}]
    g = fake(True); g.route = lambda a, b, routing: {'geodesic_km': 40, 'auto': {'km': 50, 'min': 40},
        'truck': {'km': 50, 'min': 50, 'shape': 's', 'sheet': {'km': 50, 'runs': local, 'complete': True}}}
    loc = api.assess(BODY, g)
    assert loc['sheet']['kinds']['state'] == 0 and loc['sheet']['noData'] == 0        # шар є, державних немає
    assert loc['fee']['state_km'] == 0 and loc['fee']['uah'] == 0                      # 0 грн державними — відомо, не null
    assert loc['route']['truck'].get('min_model') == round(50 / 40 * 60) and loc['route']['truck'].get('speed_kmh') == 40   # Д1 (.get: на базі ключа нема → assert-збій, не KeyError)
    # Мутант M-LOGISTICS-API-unknown-km-in-fee-silent: повний лист із тегами, але частина км — дороги без номера в OSM.
    # has_tags True (noData<km), kinds.unknown>0 → примітка мусить назвати ці км як не включені в плату (інакше занижено мовчки).
    mixed = [{'from_km': 0, 'km': 30.0, 'osm': {'ref': 'М-03', 'class': 'primary'}}, {'from_km': 30.0, 'km': 20.0, 'osm': {'class': 'tertiary'}}]
    g2 = fake(True); g2.route = lambda a, b, routing: {'geodesic_km': 40, 'auto': {'km': 50, 'min': 40},
        'truck': {'km': 50, 'min': 50, 'shape': 's', 'sheet': {'km': 50, 'runs': mixed, 'complete': True}}}
    mix = api.assess(BODY, g2)
    assert mix['sheet']['kinds']['unknown'] == 20 and mix['sheet']['noData'] == 0 and mix['fee']['state_km'] == 30   # теги є, 20 км без номера
    assert 'км доріг без номера в OSM у плату не включено' in mix['fee']['note']                 # не мовчазне заниження
    assert 'лист маршруту обрізано' in cut['fee']['note']


def test_the_endpoint_runs_under_the_shared_map_deadline():
    """Рецензія PR 191: без begin() кожен виклик рушія мав власні 6 с — маршрут, автопоїзд і лист разом виходили за
    спільний бюджет GEO_DEADLINE_S і довше тримали слоти карти."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / 'server' / 'app.py').read_text(encoding='utf-8')
    assert 'def logistics_assess' in src, 'кінцевої точки логістики немає'
    body = src[src.index('def logistics_assess'):]
    body = body[:body.index('\n    def ', 1)]
    assert body.index('_geo.begin(GEO_DEADLINE_S)') < body.index('_logistics_api.assess(body, _geo)')


def test_homonym_place_without_oblast_is_422_ambiguous_with_candidates(srv, geo_dir):  # noqa: F811
    """Д6 (аудит 15.12): «Миколаївка» є в багатьох областях — мовчазний перший збіг давав чужу. Без region у запиті
    і кількох областях → 422 ambiguous_place зі списком кандидатів {place, kind, region}; region у запиті розв'язує."""
    import json as _json
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]   # noqa: E731
    places = [['Миколаївка', 'village', 49.50, 34.50, 1200, ''], ['Миколаївка', 'village', 48.00, 37.50, 900, ''], ['Полтава', 'city', 49.5883, 34.5514, 279593, '']]
    (geo_dir / 'places.json').write_text(_json.dumps({'places': places}, ensure_ascii=False), encoding='utf-8')
    levels = {'4': [{'name': 'Полтавська область', 'katottg': '', 'bbox': [33, 48.5, 36, 51], 'polygons': [[sq(33, 48.5, 36, 51)]]},
                    {'name': 'Донецька область', 'katottg': '', 'bbox': [36.5, 47, 39, 49], 'polygons': [[sq(36.5, 47, 39, 49)]]}], '6': [], '7': []}
    (geo_dir / 'admin.json').write_text(_json.dumps({'levels': levels}, ensure_ascii=False), encoding='utf-8')
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        code, out = call(s.base, {'from': {'place': 'Миколаївка'}, 'to': BODY['to'], 'vehicle': TRAWL})
        assert code == 422 and out['error'] == 'ambiguous_place', out
        regions = sorted(c['region'] for c in out['candidates'])
        assert regions == ['Донецька область', 'Полтавська область'] and all(c['place'] == 'Миколаївка' for c in out['candidates'])
        assert [a for a, _ in eng.seen if a == 'route'] == []                 # неоднозначність — рушій не викликали
        # з областю — розв'язано саме на полтавську
        code, out = call(s.base, {'from': {'place': 'Миколаївка', 'region': 'Полтавська'}, 'to': BODY['to'], 'vehicle': TRAWL})
        assert code == 200 and out['from']['region'] == 'Полтавська область' and abs(out['from']['lat'] - 49.50) < .01, out
    finally:
        eng.close()


def test_same_request_on_same_release_gives_identical_km(srv, geo_dir):  # noqa: F811
    """Детермінізм (аудит А 15.12): CRM зберігає км + tiles_sha256 і перераховує лише при зміні релізу. Тож той самий
    запит на тих самих геоданих мусить давати побайтно ті самі route.auto/truck і той самий data.tiles_sha256."""
    eng = Engine()
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, LOGISTICS_SECRET=SECRET)
        first = call(s.base, BODY)[1]
        second = call(s.base, BODY)[1]
        assert first['route'] == second['route'] and first['data'] == second['data'], (first['route'], second['route'])
        assert first['fee'] == second['fee'] and first['sheet'] == second['sheet']
        assert first['data']['tiles_sha256']                                    # провенанс присутній — CRM прив'язує км до версії
    finally:
        eng.close()
