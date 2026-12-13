"""Лист маршруту довгого рейсу (аудит 13.12): теги беруться для кожної лінії, сусідні лінії з тими самими тегами й класом
зливаються в одну ділянку — 1170 км Полтава → Ужгород дають 3645 ліній OSM, і межа 600 обрізала лист на третині шляху."""
import server.geo as geo

EDGES = [{'way_id': 1, 'length': 2.0, 'road_class': 'trunk'}, {'way_id': 2, 'length': 3.0, 'road_class': 'trunk'},
         {'way_id': 3, 'length': 1.0, 'road_class': 'trunk'}, {'way_id': 4, 'length': 1.0, 'road_class': 'trunk'},
         {'way_id': 5, 'length': 1.0, 'road_class': 'trunk'}, {'way_id': 6, 'length': 0.5, 'road_class': 'primary'}]
TAGS = {1: {'ref': 'М-03'}, 2: {'ref': 'М-03'}, 3: {'ref': 'М-03', 'bridge': 'yes'}, 5: {'ref': 'М-03'}, 6: {'ref': 'М-03'}}   # 5 і 6 — ті самі теги, різний клас


def test_neighbouring_lines_with_equal_tags_merge_but_lines_without_data_and_other_classes_do_not(monkeypatch):
    seen = []
    monkeypatch.setattr(geo, '_engine', lambda action, body: {'edges': EDGES})
    monkeypatch.setattr(geo, 'road_tags_many', lambda ways: seen.append(list(ways)) or TAGS)
    sh = geo.sheet('shape')
    assert [(r['way'], r['from_km'], r['km']) for r in sh['runs']] == [(1, 0.0, 5.0), (3, 5.0, 1.0), (4, 6.0, 1.0), (5, 7.0, 1.0), (6, 8.0, 0.5)]
    assert sh['runs'][0]['osm'] == {'ref': 'М-03'} and sh['complete'] is True and sh['km'] == 8.5
    assert seen == [[1, 2, 3, 4, 5, 6]]                             # теги — для кожної лінії маршруту, а не лише перших N


def test_the_cap_counts_merged_rows_and_an_overlong_sheet_says_it_is_cut(monkeypatch):
    monkeypatch.setattr(geo, '_engine', lambda action, body: {'edges': EDGES})
    monkeypatch.setattr(geo, 'road_tags_many', lambda ways: TAGS)
    monkeypatch.setattr(geo, 'SHEET_RUNS', 5)
    assert geo.sheet('shape')['complete'] is True                   # 6 ліній, але 5 ділянок після злиття
    monkeypatch.setattr(geo, 'SHEET_RUNS', 4)
    sh = geo.sheet('shape')
    assert sh['complete'] is False and len(sh['runs']) == 4
