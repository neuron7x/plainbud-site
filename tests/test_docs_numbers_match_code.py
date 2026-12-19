"""Дрейф документації (зовнішня оцінка 19.12: «8 vs 20 повторів»): число повторів доставки в документах мусить
дорівнювати значенню за замовчуванням DELIVERY_MAX_ATTEMPTS у коді. Умова спростування: будь-який документ
(AGENTS.md, README.md, docs/**) називає інше число повторів доставки заявки, ніж server/outbox.py."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RETRY = re.compile(r'(?:повтор\w*|outbox повторює)\s+(?:доставки\s+)?до\s+(\d+)\s+раз', re.I)


def code_default():
    m = re.search(r"DELIVERY_MAX_ATTEMPTS = int\(ENV\('DELIVERY_MAX_ATTEMPTS'\) or (\d+)\)", (ROOT / 'server' / 'outbox.py').read_text(encoding='utf-8'))
    assert m, 'DELIVERY_MAX_ATTEMPTS не знайдено в server/outbox.py'
    return int(m.group(1))


def mentions():
    for p in [ROOT / 'AGENTS.md', ROOT / 'README.md', *sorted((ROOT / 'docs').rglob('*.md'))]:
        if p.exists():
            for m in RETRY.finditer(p.read_text(encoding='utf-8')):
                yield p.relative_to(ROOT).as_posix(), int(m.group(1))


def test_documented_delivery_retries_equal_the_code_default():
    n = code_default()
    found = list(mentions())
    assert len(found) >= 2, found                                 # перевірка справді бачить документи
    assert [f for f in found if f[1] != n] == [], (n, found)


def test_the_check_catches_a_stale_number():
    stale = 'повтор до 8 разів з тим самим `id`'
    assert [int(m.group(1)) for m in RETRY.finditer(stale)] == [8]
