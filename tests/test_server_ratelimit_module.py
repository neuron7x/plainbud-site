"""Аудит сервера №11, крок 1: квоти — окремий модуль server/ratelimit.py; server/app.py лише прив'язує до своїх глобалів
імена, якими користуються обробники (тож підміна app.rate_commit у тестах і далі доходить до коду запиту)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNCTIONS = ('_prune', 'rate_identity', '_history', '_touch', '_aggregate', '_touch_agg', '_quota_key', 'rate_ok', 'rate_commit')
STATE = ('_hits', '_hits_lock', '_active_ips', '_overflow', '_agg', 'LIMITS', '_BUCKETS', 'RATE_IP_CAP', 'RATE_OVERFLOW_CAP',
         'RATE_AGG_CAP', '_last_prune', '_last_pressure_prune')
BOUND = ('_hits_lock', 'rate_identity', 'rate_ok', 'rate_commit')


def _assigned(tree):
    return [(target.id, node.value) for node in tree.body if isinstance(node, ast.Assign)
            for top in node.targets for target in ast.walk(top) if isinstance(target, ast.Name)]


def test_rate_limit_lives_in_its_own_module_and_the_server_keeps_no_copy():
    module = ROOT / 'server' / 'ratelimit.py'
    assert module.is_file(), 'server/ratelimit.py відсутній'
    rate = ast.parse(module.read_text(encoding='utf-8'))
    app = ast.parse((ROOT / 'server' / 'app.py').read_text(encoding='utf-8'))
    functions = lambda tree: {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert set(FUNCTIONS) <= functions(rate), set(FUNCTIONS) - functions(rate)
    assert not functions(app) & set(FUNCTIONS), functions(app) & set(FUNCTIONS)
    assert set(STATE) <= {name for name, _ in _assigned(rate)}
    in_app = {}
    for name, value in _assigned(app):
        in_app.setdefault(name, []).append(ast.unparse(value))
    copies = (set(STATE) - set(BOUND)) & set(in_app)
    assert not copies, copies
    for name in BOUND:
        assert in_app.get(name) == [f'_rate.{name}'], (name, in_app.get(name))
