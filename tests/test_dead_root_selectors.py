"""Мертві селектори (зовнішнє зауваження 19.12, підтверджено в браузері): «.js :is(:root…) …» — комбінатор нащадка
перед :root. <html> не має предків, тож такий селектор не збігається ні з чим і мовчки не діє (Selectors 4).
У §19 так було 5 правил від 25.11 (336c587) — ніколи не працювали; видалено без зміни вигляду.
Умова спростування: будь-який селектор site.css має пробіл/комбінатор перед :root або :is(:root."""
import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / 'web' / 'css' / 'site.css'
DEAD = re.compile(r'(?:[\w\])*]\s+|[>+~]\s*)(?::is\(\s*)?:root\b')


def selectors(css):
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    return [m.group(1).strip() for m in re.finditer(r'([^{}@;]+)\{', css)]


def test_no_selector_puts_root_under_an_ancestor():
    bad = [s[:120] for s in selectors(CSS.read_text(encoding='utf-8')) if DEAD.search(s)]
    assert bad == [], bad


def test_the_check_catches_the_original_defect():
    css = '.js :is(:root[data-theme="sky"]) .hero h1{x:1}.js.reveal-ready:is(:root) .rv{x:1}html > :root a{x:1}'
    assert [bool(DEAD.search(s)) for s in selectors(css)] == [True, False, True]
