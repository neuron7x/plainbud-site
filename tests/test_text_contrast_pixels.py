"""Контраст тексту ≥ 4,5:1 за пікселями на всіх секціях, ПК і телефон (tools/text_contrast.py).

axe-core на синій темі вирішує 15 вузлів і лишає 628 «incomplete» (градієнти, сяйво, фото) — його нуль порушень
тут не доказ. Цей тест міряє колір тексту проти справжніх пікселів фону під гліфами (10-й перцентиль), поріг 4,5
для будь-якого розміру (наказ PI 15.12; WCAG дозволяє 3:1 для великого — ми ні). Не порожній: ≥ 150 вимірів.
"""
import tools.text_contrast as text_contrast


def test_every_visible_text_is_at_least_4_5_to_1(server, browser):
    report, bad = text_contrast.run(server['base'], text_contrast.SECTIONS, text_contrast.VIEWS, 4.5, browser=browser)
    assert len(report) >= 150, len(report)                                 # вимір не вироджений
    assert not bad, sorted(((r['p10'], r['view'], r['section'], r['text']) for r in bad))[:20]


def test_label_chips_are_at_least_4_5_even_at_their_lightest_point():
    """Плашки категорій (.unit__cat, .job__n, .tile__group, вибраний фільтр): білий текст на градієнті з відблиском
    угорі. Найсвітліша точка фону — верхній колір + відблиск; до 15.12 — 3,83:1, піксельний тест ловив лише інколи
    (залежно від того, куди лягли гліфи). Тут — детерміновано з CSS: верх + відблиск ≥ 4,5."""
    import re
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / 'web' / 'css' / 'site.css').read_text(encoding='utf-8')
    m = re.search(r'background:linear-gradient\(180deg,rgba\(255,255,255,(\.\d+)\),rgba\(255,255,255,0\) 52%\),'
                  r'linear-gradient\(135deg,(#[0-9A-Fa-f]{6}),(#[0-9A-Fa-f]{6})\);box-shadow:inset 0 1px 0 rgba\(255,255,255,\.38\);color:#FFFFFF\}', css)
    assert m, 'правило плашок не знайдено'
    alpha, top = float(m.group(1)), m.group(2)
    c = [int(top[i:i + 2], 16) for i in (1, 3, 5)]
    c = [x + (255 - x) * alpha for x in c]
    lin = [(v / 255) / 12.92 if v / 255 <= .04045 else (((v / 255) + .055) / 1.055) ** 2.4 for v in c]
    lum = .2126 * lin[0] + .7152 * lin[1] + .0722 * lin[2]
    assert 1.05 / (lum + .05) >= 4.5, round(1.05 / (lum + .05), 2)
