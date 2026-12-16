"""Власні шари даних (ops/geo/overlays.py): знаки обмежень і межі з OSM — розбір точний, сміття рахується, не вгадується."""
import json

import ops.geo.overlays as O


def test_restriction_values_are_parsed_exactly_and_garbage_is_counted_not_guessed():
    way = lambda props, coords: json.dumps({'type': 'Feature', 'properties': props, 'geometry': {'type': 'LineString', 'coordinates': coords}})
    node = lambda props, lon, lat: json.dumps({'type': 'Feature', 'properties': props, 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}})
    lines = [way({'maxheight': '3.5', 'maxweight': '12 t', 'highway': 'primary'}, [[34.5, 49.5], [34.6, 49.6], [34.7, 49.7]]),
             node({'maxheight': '4,2 м'}, 34.551234567, 49.588765432), way({'maxaxleload': '8', 'maxwidth': '2.5 m'}, [[30, 50], [30.1, 50.1]]),
             way({'maxheight': 'default'}, [[1, 1], [2, 2]]), way({'maxheight': "12'6\""}, [[1, 1], [2, 2]]), way({'maxweight': '3500'}, [[1, 1], [2, 2]]),
             way({'hgv': 'no', 'highway': 'residential'}, [[31, 49], [31.2, 49.2], [31.4, 49.4]]), way({'hgv': 'no'}, [[1, 1], [2, 2]]),
             way({'maxheight': '3.5', 'highway': 'primary'}, [[34.5, 49.5], [34.6, 49.6], [34.7, 49.7]])]      # дубль — один рядок
    rows, skipped = O.restrictions(lines)
    assert rows == [('a', 8.0, 50.1, 30.1), ('h', 3.5, 49.6, 34.6), ('h', 4.2, 49.58877, 34.55123), ('t', 12.0, 49.6, 34.6),
                    ('w', 2.5, 50.1, 30.1), ('x', 0, 49.2, 31.2)]
    assert skipped == 3                                                         # default, фути, 3500 «тонн» — поза межами


def test_admin_polygons_keep_name_code_and_shape_within_the_simplification_tolerance():
    ring = [[34.0 + i * 0.001, 49.0 + (0.00001 if i % 2 else 0)] for i in range(200)] + [[34.2, 49.2], [34.0, 49.2], [34.0, 49.0]]
    f = lambda level, name, **p: json.dumps({'type': 'Feature', 'properties': {'boundary': 'administrative', 'admin_level': level, 'name': name, **p},
                                             'geometry': {'type': 'Polygon', 'coordinates': [ring]}}, ensure_ascii=False)
    levels = O.admin([f('7', 'Диканська селищна громада', katotth='UA53080050000012345'), f(4, 'Полтавська область'), f('8', 'зайвий рівень'),
                      json.dumps({'type': 'Feature', 'properties': {'boundary': 'national_park', 'admin_level': '4', 'name': 'x'}, 'geometry': {'type': 'Polygon', 'coordinates': [ring]}})])
    assert [r['name'] for r in levels['4']] == ['Полтавська область'] and levels['6'] == []
    h = levels['7'][0]
    assert h['katottg'] == 'UA53080050000012345' and h['bbox'] == [34.0, 49.0, 34.2, 49.2]
    out = h['polygons'][0][0]
    assert out[0] == out[-1] == [34.0, 49.0] and 4 <= len(out) <= 8          # зубці в 1 м зникли, кути лишились
    assert [34.2, 49.2] in out and [34.0, 49.2] in out


def test_barriers_extract_concrete_blocks_and_mark_hard_access():
    """Воєнні бетонні плити мапляться barrier=block/jersey_barrier; завал — debris. access=no/private → жорстка (непроїзно).
    Крауд-джерело: шар лише позначає перешкоду, вільність не доводить (fail-closed)."""
    assert hasattr(O, 'barriers'), 'шару бар’єрів немає'
    node = lambda props, lon, lat: json.dumps({'type': 'Feature', 'properties': props, 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}}, ensure_ascii=False)
    way = lambda props, coords: json.dumps({'type': 'Feature', 'properties': props, 'geometry': {'type': 'LineString', 'coordinates': coords}}, ensure_ascii=False)
    lines = [
        node({'barrier': 'block', 'access': 'no'}, 34.551234567, 49.588765432),         # жорсткий блок
        node({'barrier': 'jersey_barrier'}, 30.5, 50.4),                                 # бетонний роздільник, без access → 0
        node({'barrier': 'jersey_barrier', 'access': 'private'}, 30.6, 50.5),            # приватний → жорсткий
        way({'barrier': 'debris'}, [[31.0, 49.0], [31.2, 49.2], [31.4, 49.4]]),          # завал на лінії → середина
        node({'barrier': 'gate'}, 32, 48),                                               # не наш вид — пропустити
        node({'barrier': 'block', 'access': 'no'}, 34.551234567, 49.588765432),          # дубль — один рядок
    ]
    rows = O.barriers(lines)
    assert rows == [
        ('block', 1, 49.58877, 34.55123),
        ('debris', 0, 49.2, 31.2),
        ('jersey', 0, 50.4, 30.5),
        ('jersey', 1, 50.5, 30.6),
    ], rows


def test_barriers_main_fails_closed_below_floor(tmp_path, capsys):
    assert hasattr(O, 'barriers'), 'шару бар’єрів немає'
    import sys
    node = lambda props, lon, lat: json.dumps({'type': 'Feature', 'properties': props, 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}}, ensure_ascii=False)
    out = tmp_path / 'barriers.json'
    sys.stdin = type('S', (), {'__iter__': lambda s: iter([node({'barrier': 'block'}, 30, 50)])})()
    try:
        rc = O.main(['barriers', '--out', str(out), '--min-barriers', '5'])    # 1 < 5 → fail-closed
    finally:
        sys.stdin = sys.__stdin__
    assert rc == 1                                                             # замало — не зелене
    data = json.loads(out.read_text(encoding='utf-8'))
    assert data['fields'] == ['kind', 'hard', 'lat', 'lon'] and 'звірте на місці' in data['source']
