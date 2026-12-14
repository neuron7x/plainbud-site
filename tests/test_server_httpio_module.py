"""Аудит сервера №11, крок 3: низькорівневий ввід-вивід HTTP — окремий модуль server/httpio.py. Модуль не читає ні
оточення, ні глобалів app: межі MEDIA_*/CONN_*/GEO_* і екземпляри PerClient лишаються в app, тож їх підміна діє як
раніше. Класи ж прив'язані в app один раз при імпорті, і _conns/_media/_geo_clients створені вже тоді —
підміна класу PerClient у просторі імен app до них мовчки не дійшла б."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMES = ('_HeaderDeadlineReader', 'PerClient', '_Slice', '_content_version')
STDLIB = {'functools', 'hashlib', 'io', 'threading', 'time'}


def test_http_io_lives_in_its_own_module_and_the_server_only_binds_it():
    module = ROOT / 'server' / 'httpio.py'
    assert module.is_file(), 'server/httpio.py відсутній'
    httpio = ast.parse(module.read_text(encoding='utf-8'))
    app = ast.parse((ROOT / 'server' / 'app.py').read_text(encoding='utf-8'))
    defined = lambda tree: {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert set(NAMES) <= defined(httpio), set(NAMES) - defined(httpio)
    assert not defined(app) & set(NAMES), defined(app) & set(NAMES)
    imported = {alias.name for node in httpio.body if isinstance(node, ast.Import) for alias in node.names}
    assert imported == STDLIB and not any(isinstance(node, ast.ImportFrom) for node in httpio.body), imported
    loose = {node.id for node in ast.walk(httpio) if isinstance(node, ast.Name)} & {'ENV', 'os', 'app'}
    assert not loose, f'httpio не читає оточення й app: {loose}'
    bound = {}
    for node in app.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            bound.setdefault(node.targets[0].id, []).append(ast.unparse(node.value))
    for name in NAMES:
        assert bound.get(name) == [f'_httpio.{name}'], (name, bound.get(name))


def test_no_test_or_tool_patches_http_io_names_through_the_app_namespace():
    assert (ROOT / 'server' / 'httpio.py').is_file(), 'server/httpio.py відсутній: без модуля правило ні про що'
    names = '|'.join(re.escape(n) for n in NAMES)
    write = re.compile(rf"\bapp\.(?:{names})\s*=(?!=)|setattr\(\s*app\s*,\s*['\"](?:{names})['\"]")
    hits = [f'{path.relative_to(ROOT)}:{n}' for root in ('tests', 'tools', 'ops') for path in sorted((ROOT / root).rglob('*.py'))
            for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1) if write.search(line)]
    assert not hits, f'екземпляри PerClient створені при імпорті app — підміна класу в app до них не доходить: {hits}'
