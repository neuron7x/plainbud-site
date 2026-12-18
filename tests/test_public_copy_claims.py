"""Рішення власника 18.12.2026: компанія працює з ПДВ — вартість на сайті подається «з ПДВ»."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent


def test_the_home_page_states_that_the_price_includes_vat():
    footer = re.search(r'<footer.*?</footer>', (ROOT / 'web' / 'index.html').read_text(encoding='utf-8'), re.S)
    assert footer and 'з ПДВ' in footer.group(0)
