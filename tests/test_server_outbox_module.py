"""Аудит сервера №11, крок 2: outbox доставки — окремий модуль server/outbox.py. Функції модуля кличуть одна одну за
власними глобалами, тож підміна app.send чи app.DELIVERY_POLL_S до них не дійшла б і тест мовчки перевіряв би не те:
app не тримає копій, а тести й прилади пишуть лише в app._outbox."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNCTIONS = ('_tg_value', 'channels', '_safe_outbound_url', 'send', '_attempt_delivery', '_completed_with_heartbeat',
             'deliver_due', '_record_worker_heartbeat', 'delivery_worker')
CLASSES = ('PermanentDeliveryError', 'TransientDeliveryError')
STATE = ('DELIVERY_TIMEOUT', 'DELIVERY_CONCURRENCY', 'DELIVERY_MAX_ATTEMPTS', 'DELIVERY_BACKOFF_S', 'DELIVERY_BACKOFF_MAX_S',
         'DELIVERY_POLL_S', 'DELIVERY_HEARTBEAT_INTERVAL_S', 'TELEGRAM_API', '_wake', '_TG_BREAKS', '_DELIVERY_CHILD',
         '_DELIVERY_CHILD_ENV')
BOUND = ('channels', '_wake', 'delivery_worker')            # їх кличуть обробник і main через простір імен app
INJECTED = ('db', '_db_lock', 'public_brand_name')          # сховище й бренд — з app, явною передачею


def _assigned(tree):
    return [(target, node.value) for node in tree.body if isinstance(node, ast.Assign)
            for top in node.targets for target in ast.walk(top) if isinstance(target, (ast.Name, ast.Attribute))]


def test_outbox_lives_in_its_own_module_and_the_server_keeps_no_copy():
    module = ROOT / 'server' / 'outbox.py'
    assert module.is_file(), 'server/outbox.py відсутній'
    outbox = ast.parse(module.read_text(encoding='utf-8'))
    app = ast.parse((ROOT / 'server' / 'app.py').read_text(encoding='utf-8'))
    defined = lambda tree: {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert set(FUNCTIONS + CLASSES) <= defined(outbox), set(FUNCTIONS + CLASSES) - defined(outbox)
    assert not defined(app) & set(FUNCTIONS + CLASSES), defined(app) & set(FUNCTIONS + CLASSES)
    assert set(STATE) <= {t.id for t, _ in _assigned(outbox) if isinstance(t, ast.Name)}
    in_app = {}
    for target, value in _assigned(app):
        if isinstance(target, ast.Name):
            in_app.setdefault(target.id, []).append(ast.unparse(value))
    copies = (set(STATE) - set(BOUND)) & set(in_app)
    assert not copies, copies
    for name in BOUND:
        assert in_app.get(name) == [f'_outbox.{name}'], (name, in_app.get(name))
    injected = {ast.unparse(t) for t, _ in _assigned(app) if isinstance(t, ast.Attribute)}
    assert {f'_outbox.{name}' for name in INJECTED} <= injected, injected


def test_no_test_or_tool_patches_outbox_names_through_the_app_namespace():
    assert (ROOT / 'server' / 'outbox.py').is_file(), 'server/outbox.py відсутній: без модуля правило ні про що'
    names = '|'.join(re.escape(n) for n in FUNCTIONS + CLASSES + STATE)
    write = re.compile(rf"\bapp\.(?:{names})\s*=(?!=)|setattr\(\s*app\s*,\s*['\"](?:{names})['\"]")
    hits = [f'{path.relative_to(ROOT)}:{n}' for root in ('tests', 'tools', 'ops') for path in sorted((ROOT / root).rglob('*.py'))
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1) if write.search(line)]
    assert not hits, f'підміна в app не доходить до server/outbox.py — пишіть у app._outbox: {hits}'
