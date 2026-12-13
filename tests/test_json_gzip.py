"""Великі JSON-відповіді й гліфи карти йдуть стиснутими (аудит 13.12, фронт Ф4а/Ф4в): маршрут із листом — 130 КБ сирими,
66 КБ у gzip; гліфи PBF — 208 → 120 КБ, на критичному шляху карти на мобільному. Малі відповіді — як були (стискати
кілобайт дорожче, ніж слати)."""
import gzip
import json
import urllib.request

from test_geo_api import Engine, geo_dir  # noqa: F401
from test_leads import srv  # noqa: F401


def fetch(url, gz=True):
    req = urllib.request.Request(url, headers={'Accept-Encoding': 'gzip'} if gz else {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.headers, r.read()


def test_a_large_json_answer_is_gzipped_for_clients_that_accept_it_and_plain_for_others(srv, geo_dir):  # noqa: F811
    long_shape = '_p~iF~ps|U' * 400                                         # маршрут із довгою формою — понад 1 КБ
    eng = Engine(shapes=(long_shape, long_shape))
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url)
        url = s.base + '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304'
        code, headers, body = fetch(url)
        assert code == 200 and headers.get('Content-Encoding') == 'gzip', dict(headers)
        assert 'Accept-Encoding' in (headers.get('Vary') or '')
        plain = json.loads(gzip.decompress(body))
        assert plain['truck']['shape'] == long_shape and int(headers['Content-Length']) == len(body) < len(json.dumps(plain))
        code, headers, body = fetch(url, gz=False)
        assert headers.get('Content-Encoding') is None and json.loads(body)['truck']['shape'] == long_shape
        code, headers, body = fetch(s.base + '/api/health')
        assert headers.get('Content-Encoding') is None and json.loads(body)['ok'] is True   # мала відповідь — без стиснення
    finally:
        eng.close()


def test_map_glyphs_are_served_gzipped(srv):  # noqa: F811
    s = srv()
    code, headers, body = fetch(s.base + '/fonts/glyphs/Noto%20Sans%20Regular/0-255.pbf')
    assert code == 200 and headers.get('Content-Encoding') == 'gzip' and headers.get('Content-Type') == 'application/x-protobuf'
    assert len(gzip.decompress(body)) > len(body)
