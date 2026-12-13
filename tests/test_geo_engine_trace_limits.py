"""Межі trace рушія карти під лист маршруту (ops/geo/engine.py: tune): уся Україна, а не 1000 км (аудит 13.12,
виміряно на живому рушії: Полтава → Ужгород 1170 км — «Path distance exceeds the max distance limit: 1000000 meters»)."""
import importlib


def test_trace_limits_cover_the_longest_route_in_ukraine_and_never_lower_a_larger_default():
    engine = importlib.import_module('ops.geo.engine')
    assert hasattr(engine, 'tune'), 'ops/geo/engine.py: tune відсутній'
    cfg = engine.tune({'service_limits': {'trace': {'max_distance': 200000.0, 'max_shape': 16000, 'max_gps_accuracy': 100.0}}})
    trace = cfg['service_limits']['trace']
    assert trace['max_distance'] * 5 >= 2_000_000                   # edge_walk Valhalla: 5× max_distance; Україна ≤ ≈1700 км
    assert trace['max_shape'] >= 50_000 and trace['max_gps_accuracy'] == 100.0
    bigger = engine.tune({'service_limits': {'trace': {'max_distance': 9e6, 'max_shape': 10**6}}})['service_limits']['trace']
    assert bigger == {'max_distance': 9e6, 'max_shape': 10**6}       # більшу межу не зменшуємо
