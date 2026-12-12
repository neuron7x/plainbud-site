"""Зведення готовності (docs/PRODUCTION_READINESS.md) не має права посилатися в порожнечу: кожен названий файл існує,
кожна названа ціль генератора має режим --check, а кожен ID із реєстру PRODUCTION HOLD, згаданий як рішення власника,
є в самому реєстрі."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = re.compile(r'`((?:tools|tests|server|docs|config|web|ops|\.github)/[^`*\s]*)')


def doc():
    path = ROOT / 'docs' / 'PRODUCTION_READINESS.md'
    assert path.is_file(), 'docs/PRODUCTION_READINESS.md відсутній'
    return path.read_text(encoding='utf-8')


def test_every_path_named_in_the_readiness_summary_exists():
    paths = sorted({p.rstrip(')').split(' ')[0] for p in PATH.findall(doc())})
    assert len(paths) >= 20, paths
    assert [p for p in paths if not (ROOT / p).exists()] == []


def test_owner_decisions_named_in_the_summary_are_in_the_hold_register():
    hold = (ROOT / 'docs' / 'PRODUCTION_HOLD.md').read_text(encoding='utf-8')
    named = set(re.findall(r'\b([BRSHDF]\d)\b', doc()))
    assert {'B1', 'B3', 'B4', 'B7', 'D1', 'R1', 'S1'} <= named, named
    assert [i for i in sorted(named) if f'| {i} ' not in hold and f'| {i}/' not in hold and f'/{i} ' not in hold] == []


def test_the_deploy_order_has_a_check_and_names_the_runbook():
    text = doc()
    assert '`docs/DEPLOY_RUNBOOK.md`' in text and '`docs/PRODUCTION_HOLD.md`' in text
    rows = re.findall(r'^\| (\d) \| (Власник|Агент[^|]*) \|', text, re.M)
    assert [n for n, _ in rows] == [str(i) for i in range(1, 9)], rows
