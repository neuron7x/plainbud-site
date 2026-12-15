"""Будівлі Overture вимкнено до слова PI (15.12.2026): fail-closed на трьох рівнях — політика, сервер, карта.

67 % контурів у bbox України — Microsoft ML зі знімків, не модеровані спільнотою OSM. Інструмент збірки є
(ops/geo/buildings.py, самоперевірка — ops/geo/buildings_selftest.py у хмарі), але шар не публікується й не
показується, доки PI не скаже окремо. Вмикання — окремим PR, який мусить змінити саме ці твердження.
"""
import json
from pathlib import Path
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent


def test_policy_allows_no_region_by_default():
    path = ROOT / 'ops' / 'geo' / 'buildings_policy.json'
    assert path.is_file(), 'політики будівель немає — шар не має явного «вимкнено»'
    pol = json.loads(path.read_text(encoding='utf-8'))
    assert pol['allow_regions'] == [], pol['allow_regions']
    assert set(pol['never_regions']) <= set(pol['regions_iso_3166_2']) and len(pol['regions_iso_3166_2']) == 27


def test_map_has_no_buildings_layer():
    js = (ROOT / 'web' / 'js' / 'karta.js').read_text(encoding='utf-8')
    assert 'buildings.pmtiles' not in js and "'buildings'" not in js and '"buildings"' not in js


def test_server_does_not_serve_buildings(server):
    try:
        urllib.request.urlopen(server['base'] + '/geo/buildings.pmtiles', timeout=10)
        status = 200
    except urllib.error.HTTPError as e:
        status = e.code
    assert status == 404, status
