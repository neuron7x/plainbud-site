"""Спільний дедлайн запиту карти (аудит 13.12, сервер №2): маршрут — до трьох викликів рушія, і з таймаутом 6 с на кожен
відповідь під навантаженням сягала 18 с. Тепер усі виклики одного запиту вкладаються в GEO_DEADLINE_S; лист, що не встиг, —
відсутній (панель каже «не перевірено»), а маршрут лишається."""
import json
import time

from test_geo_api import Engine, geo_dir, get  # noqa: F401
from test_leads import srv  # noqa: F401


def test_a_slow_engine_cannot_stretch_one_map_request_past_the_deadline(srv, geo_dir):  # noqa: F811
    eng = Engine(delay=0.8)                                       # кожна дія рушія — 0,8 с: легковий + автопоїзд = 1,6 с
    try:
        s = srv(GEO_DIR=geo_dir, GEO_ENGINE_URL=eng.url, GEO_DEADLINE_S='2')
        t = time.monotonic()
        code, raw, _ = get(s.base, '/api/geo/route?from=49.5883,34.5514&to=49.9935,36.2304')
        took = time.monotonic() - t
        out = json.loads(raw)
        assert code == 200 and out['auto'] and out['truck'], out
        assert out['truck']['sheet'] is None, out['truck']                # на лист лишилось 0,4 с — не встиг, а не 2,4 с очікування
        assert took < 2.3, took
    finally:
        eng.close()
