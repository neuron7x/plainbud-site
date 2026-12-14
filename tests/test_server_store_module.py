"""Аудит сервера №11, крок 4: сховище — окремий модуль server/store.py. Міграція кличе db/migrate/_db_lock самого модуля,
тож підміна app.migrate чи app._db_lock до неї не дійшла б і тест мовчки перевіряв би не те: app тримає лише прив'язки
до об'єктів модуля, а шлях бази передає йому до першого виклику."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNCTIONS = ('db', 'migrate', '_try_migrate', 'migrate_retry_worker', '_take_guard')
STATE = ('_db_lock', '_schema_ok', '_single_process_guard')
BOUND = ('_db_lock', 'db', '_schema_ok', '_try_migrate', 'migrate_retry_worker')   # обробник, health, main, старт
# app.db підміняють навмисно (tests/test_rate_resource_bound.py рахує відкриття бази health) — це доходить до обробника
# й health, як і раніше; решта імен у просторі app мертва для міграції й лока.
WRITABLE_IN_APP = ('db',)


def _assigned(tree):
    return [(target, node.value) for node in tree.body if isinstance(node, ast.Assign)
            for top in node.targets for target in ast.walk(top) if isinstance(target, (ast.Name, ast.Attribute))]


def test_storage_lives_in_its_own_module_and_the_server_keeps_no_copy():
    module = ROOT / 'server' / 'store.py'
    assert module.is_file(), 'server/store.py відсутній'
    store = ast.parse(module.read_text(encoding='utf-8'))
    app = ast.parse((ROOT / 'server' / 'app.py').read_text(encoding='utf-8'))
    defined = lambda tree: {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert set(FUNCTIONS) <= defined(store), set(FUNCTIONS) - defined(store)
    assert not defined(app) & set(FUNCTIONS), defined(app) & set(FUNCTIONS)
    assert set(STATE) <= {t.id for t, _ in _assigned(store) if isinstance(t, ast.Name)}
    # DB у модулі лише оголошено: до передачі з app доступ падає NameError, а не відкриває 'None.server-lock' у cwd.
    declared = [n for n in store.body if isinstance(n, ast.AnnAssign) and ast.unparse(n.target) == 'DB']
    assert len(declared) == 1 and declared[0].value is None, ast.dump(declared[0]) if declared else 'DB не оголошено'
    assert 'DB' not in {t.id for t, _ in _assigned(store) if isinstance(t, ast.Name)}
    in_app = {}
    for target, value in _assigned(app):
        if isinstance(target, ast.Name):
            in_app.setdefault(target.id, []).append(ast.unparse(value))
    copies = (set(FUNCTIONS + STATE) - set(BOUND)) & set(in_app)
    assert not copies, copies
    for name in BOUND:
        assert in_app.get(name) == [f'_store.{name}'], (name, in_app.get(name))
    # Шлях передано раніше за перший виклик модуля (лок і міграція на старті).
    lines = [(node.lineno, ast.unparse(node)) for node in app.body]
    passed = [n for n, text in lines if text == '_store.DB = DB']
    first_call = min(n for n, text in lines if re.search(r'_store\._take_guard\(\)|\b_try_migrate\(', text))
    assert len(passed) == 1 and passed[0] < first_call, (passed, first_call)


def test_no_test_or_tool_patches_storage_names_through_the_app_namespace():
    assert (ROOT / 'server' / 'store.py').is_file(), 'server/store.py відсутній: без модуля правило ні про що'
    names = '|'.join(re.escape(n) for n in FUNCTIONS + STATE + ('DB',) if n not in WRITABLE_IN_APP)
    write = re.compile(rf"\bapp\.(?:{names})\s*=(?!=)|setattr\(\s*app\s*,\s*['\"](?:{names})['\"]")
    hits = [f'{path.relative_to(ROOT)}:{n}' for root in ('tests', 'tools', 'ops') for path in sorted((ROOT / root).rglob('*.py'))
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1) if write.search(line)]
    assert not hits, f'підміна в app не доходить до server/store.py — пишіть у app._store: {hits}'


def test_path_loaded_server_shares_one_store_with_outbox_and_migration(tmp_path):
    assert (ROOT / 'server' / 'store.py').is_file(), 'server/store.py відсутній'
    code = r"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location('pbt_store_probe', sys.argv[1])
app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
store = app._store
assert store.DB == app.DB and app._schema_ok.is_set() and app._guard_state == 'held'
assert app._outbox.db is store.db and app._outbox._db_lock is store._db_lock is app._db_lock
seen = []
store.migrate = lambda timeout: seen.append(timeout)
app._schema_ok.clear()
assert app._try_migrate(3) and seen == [3] and store._schema_ok.is_set()
print('ok')
"""
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'PBT_DATA_DIR': str(tmp_path), 'PBT_ENV_FILE': os.devnull,
           'DELIVERY_WORKER': '0', 'IP_HASH_SALT': 'isolated-test', 'PYTHONDONTWRITEBYTECODE': '1'}
    run = subprocess.run([sys.executable, '-c', code, str(ROOT / 'server' / 'app.py')], env=env,
                         capture_output=True, text=True, timeout=20, check=False)
    assert run.returncode == 0 and run.stdout.strip() == 'ok', run.stdout + run.stderr
