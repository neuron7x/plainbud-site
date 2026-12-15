"""Контраст тексту ≥ 4,5:1 за пікселями на всіх секціях, ПК і телефон (tools/text_contrast.py).

axe-core на синій темі вирішує 15 вузлів і лишає 628 «incomplete» (градієнти, сяйво, фото) — його нуль порушень
тут не доказ. Цей тест міряє колір тексту проти справжніх пікселів фону під гліфами (10-й перцентиль), поріг 4,5
для будь-якого розміру (наказ PI 15.12; WCAG дозволяє 3:1 для великого — ми ні). Не порожній: ≥ 150 вимірів.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
import text_contrast  # noqa: E402


def test_every_visible_text_is_at_least_4_5_to_1(server):
    report, bad = text_contrast.run(server['base'], text_contrast.SECTIONS, text_contrast.VIEWS, 4.5)
    assert len(report) >= 150, len(report)                                 # вимір не вироджений
    assert not bad, sorted(((r['p10'], r['view'], r['section'], r['text']) for r in bad))[:20]
