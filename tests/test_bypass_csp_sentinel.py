"""bypass_csp — лише там, де CSP не предмет суду (вимір контрасту, вставка axe/модуля для перевірки іншого).

Тест, що судить CSP або Trusted Types з вимкненим CSP, проходить завжди — це вироджений доказ. Сторож: (1) жодна
тестова функція, що вмикає bypass_csp, не містить тверджень про CSP/Trusted Types; (2) поза тестами bypass_csp
дозволено лише вимірювальному інструменту tools/text_contrast.py.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSP_WORDS = ('Content-Security-Policy', 'securitypolicyviolation', 'trustedTypes', 'Trusted Type', 'TrustedScript',
             'TrustedHTML', 'require-trusted-types', "'csp'", '"csp"')
TOOLS_ALLOWED = {'tools/text_contrast.py'}


def _bypasses(fn):
    for node in ast.walk(fn):
        if isinstance(node, ast.keyword) and node.arg == 'bypass_csp' and not (
                isinstance(node.value, ast.Constant) and node.value.value is False):
            return True
    return False


def test_no_csp_judging_test_runs_with_csp_bypassed():
    bad = []
    for path in sorted((ROOT / 'tests').glob('test_*.py')):
        if path.name == Path(__file__).name:
            continue
        src = path.read_text(encoding='utf-8')
        for fn in ast.walk(ast.parse(src)):
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith('test') and _bypasses(fn):
                body = ast.get_source_segment(src, fn) or ''
                hits = [w for w in CSP_WORDS if w in body]
                if hits:
                    bad.append(f'{path.name}::{fn.name} {hits}')
    assert not bad, bad


def test_bypass_csp_outside_tests_only_in_the_contrast_meter():
    users = {p.relative_to(ROOT).as_posix() for d in ('tools', 'server', 'ops') for p in (ROOT / d).rglob('*.py')
             if 'bypass_csp' in p.read_text(encoding='utf-8', errors='replace')}
    assert users <= TOOLS_ALLOWED, users - TOOLS_ALLOWED
