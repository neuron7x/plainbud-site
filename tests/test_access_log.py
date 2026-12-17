"""Рядок журналу запиту (аудит 13.12, сервер №3): закритий клас маршруту й час до відповіді — щоб рахувати p99 і частку
помилок по маршрутах; жодного сирого шляху (PII). Раніше рядок мав лише метод і статус."""
import re
import time
import urllib.error
import urllib.request

import server.app as app
from test_leads import srv  # noqa: F401


def test_route_classes_are_a_closed_set_and_never_echo_the_raw_path():
    assert hasattr(app, 'route_class'), 'server/app.py: route_class відсутній'
    cases = {'/': 'home', '/karta/': 'karta', '/ukryttia/': 'ukryttia', '/ukryttia/?tema=x': 'ukryttia', '/api/lead': 'lead', '/api/health?x=1': 'health', '/api/geo/route?from=49.5,34.5': 'geo.route',
             '/api/geo/+380671234567': 'geo.other', '/api/secret': 'api.other', '/geo/ukraine.pmtiles': 'geo.data', '/media/v.mp4': 'media',
             '/css/site.css?v=1': 'static.css', '/js/site.js': 'static.js', '/fonts/glyphs/a/0-255.pbf': 'static.glyph',
             '/вул.Соборності,6': 'other', '/fonts/Onest.woff2': 'static.font'}
    for path, cls in cases.items():
        assert app.route_class(path) == cls, (path, app.route_class(path))
    seen = {app.route_class(p) for p in cases}
    assert all(re.fullmatch(r'[a-z]+(\.[a-z]+)?', c) for c in seen), seen         # лише слова класу, жодних цифр чи символів шляху


def test_each_request_logs_its_route_class_and_time_to_first_byte(srv):  # noqa: F811
    s = srv()
    journal = s.data / 'server.log'
    offset = journal.stat().st_size
    urllib.request.urlopen(s.base + '/api/health', timeout=5).read()
    try:
        urllib.request.urlopen(s.base + '/api/geo/route?from=49.5883,34.5514&to=0,0', timeout=5)
    except urllib.error.HTTPError:
        pass
    time.sleep(0.2)
    delta = journal.read_bytes()[offset:].decode('utf-8')
    rows = re.findall(r'http client_hash=\S+ method=(\w+) status=(\d{3}|event) route=([a-z.]+) ttfb_ms=(\d+)', delta)
    assert ('GET', '200', 'health') in [r[:3] for r in rows], delta
    assert any(r[2] == 'geo.route' for r in rows), delta
    assert '49.5883' not in delta and 'from=' not in delta                     # параметри маршруту не потрапляють у журнал


def test_the_access_summary_gives_counts_error_shares_and_percentiles_per_route(tmp_path):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / 'ops' / 'access_stats.py'
    assert path.exists(), 'ops/access_stats.py відсутній'
    spec = importlib.util.spec_from_file_location('access_stats', path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    lines = [f'2026-12-13 18:{i // 60:02d}:{i % 60:02d},000 INFO http client_hash=ab method=GET status={"503" if i == 99 else "200"} '
             f'route=geo.route ttfb_ms={i + 1}' for i in range(100)]
    lines += ['2026-12-13 18:01:00,000 INFO http client_hash=cd method=POST status=422 route=lead ttfb_ms=3', 'сміття без формату']
    rows = m.summarize(lines)
    assert rows['geo.route'] == {'n': 100, 'p5xx': 1.0, 'p4xx': 0.0, 'p50_ms': 50, 'p99_ms': 99}
    assert rows['lead'] == {'n': 1, 'p5xx': 0.0, 'p4xx': 100.0, 'p50_ms': 3, 'p99_ms': 3}
    assert m.summarize(lines, since='2026-12-13 18:01:30')['geo.route']['n'] == 10   # 18:01:30…18:01:39 — від заданої миті
