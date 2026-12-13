"""Python-порт логістичних ядер (server/logistics.py) проти золотих векторів, які дають ядра JS (tests/contracts/logistics_vectors.json).
CRM і серверний API рахують тут; карта — у браузері. Розбіжність хоч на одному випадку — червоне: дві реалізації
однієї норми не можуть розійтися непомітно."""
import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / 'tests' / 'contracts' / 'logistics_vectors.json'


def _port():
    assert importlib.util.find_spec('server.logistics') is not None, 'server/logistics.py відсутній'
    import server.logistics as L
    return L


def _same(a, b, where):
    """Рівність JSON-значень; числа — з допуском 1e-12 відносно (рухома кома в тому самому порядку операцій)."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str):
        assert a == b, f'{where}: {a!r} != {b!r}'
    elif isinstance(a, (int, float)):
        assert isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12), f'{where}: {a!r} != {b!r}'
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), f'{where}: довжина {len(a) if isinstance(a, list) else a} != {b}'
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f'{where}[{i}]')
    else:
        assert isinstance(b, dict) and set(a) == set(b), f'{where}: ключі {sorted(a)} != {sorted(b) if isinstance(b, dict) else b}'
        for k in a:
            _same(a[k], b[k], f'{where}.{k}')


def _call(L, fn, args):
    table = {'groupLimit': L.group_limit, 'grossLimit': L.gross_limit, 'check': L.check, 'feeUah': L.fee_uah,
             'describeGroup': L.describe_group, 'envelope': L.envelope, 'compare': L.compare, 'number': L.number,
             'describe': L.describe, 'roadKind': L.road_kind, 'summarize': L.summarize}
    return table[fn](*args)


def test_python_port_reproduces_every_golden_vector_of_the_js_kernels():
    L = _port()
    cases = json.loads(VECTORS.read_text(encoding='utf-8'))['cases']
    assert len(cases) > 500
    bad = []
    for n, c in enumerate(cases):
        try:
            got = _call(L, c['fn'], c['args'])
        except ValueError as e:
            if c.get('error') != str(e):
                bad.append(f"#{n} {c['fn']}: відмова {e!s} замість {c.get('error') or 'результату'}")
            continue
        if 'error' in c:
            bad.append(f"#{n} {c['fn']}: результат замість відмови «{c['error']}»"); continue
        try:
            _same(c['out'], got, f"#{n} {c['fn']}")
        except AssertionError as e:
            bad.append(str(e))
    assert not bad, f'{len(bad)} розбіжностей; перші: ' + ' | '.join(bad[:5])


@pytest.mark.parametrize('x, js', [(2.5, 3), (-2.5, -2), (0.5, 1), (1.4999999999999998, 1), (-0.5, 0)])
def test_rounding_follows_javascript_math_round_not_bankers_rounding(x, js):
    assert _port().js_round(x) == js                                     # Python round(2.5) == 2 — тут мусить бути 3


def test_bool_is_not_a_number_and_inputs_are_not_mutated():
    L = _port()
    with pytest.raises(ValueError):
        L.check({'axles': [{'t': True}, {'t': 9}], 'gaps': [3]})        # True — не 1 т
    axles, gaps = [{'t': 7}, {'t': 11, 'twin': True}], [4.0]
    before = json.dumps([axles, gaps])
    L.check({'axles': axles, 'gaps': gaps}); L.compare({'loads': [7, 11], 'gaps': gaps}, {'loads': [7, 11.5], 'gaps': gaps})
    assert json.dumps([axles, gaps]) == before
