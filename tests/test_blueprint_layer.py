"""Креслярський шар (10.12.2026): шкала вильоту стріли, номер аркуша, сигнальна стрічка, номер диспетчера.

Умови спростування:
(1) дуга секцій не є шкалою вильоту з web/media/deco/reach.svg (файл відстав від tools/reach.py або CSS його не
    підвантажує), або на шкалі немає довгих поділок через 15°;
(2) номери аркушів у надзаголовках секцій не йдуть підряд 01, 02, … або читаються допоміжними технологіями
    (у альтернативного тексту content не порожній рядок);
(3) сигнальна стрічка над заявкою й підвалом не видима або має колір поза синім сектором OKLab 215–295°;
(4) номер диспетчера в підвалі дрібніший за 34 px (дефект до 10.12: правило .num.num стискало його до 12 px).
"""
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_reach_scale_file_is_generated_and_has_major_ticks():
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'reach.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr                                      # (1)
    svg = (ROOT / 'web' / 'media' / 'deco' / 'reach.svg').read_text(encoding='utf-8')
    paths = re.findall(r'<path d="([^"]+)"', svg)
    assert len(paths) == 2 and paths[1].count('M') >= 6, paths                        # довгі поділки 90°…180° через 15°
    assert '#FFFFFF' not in svg.upper()                                                 # білих ліній немає


PROBE = """() => {
  const sec = document.getElementById('tekhnika'), a = getComputedStyle(sec, '::after');
  const marks = [...document.querySelectorAll('.sec-head .eyebrow')].map(e => getComputedStyle(e, '::after').content);
  const band = ['.s-act', '.foot'].map(q => { const s = getComputedStyle(document.querySelector(q), '::before');
    return {content: s.content, h: parseFloat(s.height), bg: s.backgroundImage}; });
  return {arc: a.backgroundImage, marks, band, phone: parseFloat(getComputedStyle(document.querySelector('.foot .foot__phone')).fontSize)};
}"""


def oklab(r, g, b):
    lin = [(v / 255) / 12.92 if v / 255 <= .04045 else ((v / 255 + .055) / 1.055) ** 2.4 for v in (r, g, b)]
    l, m, s = (math.copysign(abs(x) ** (1 / 3), x) for x in (
        .4122214708 * lin[0] + .5363325363 * lin[1] + .0514459929 * lin[2],
        .2119034982 * lin[0] + .6806995451 * lin[1] + .1073969566 * lin[2],
        .0883024619 * lin[0] + .2817188376 * lin[1] + .6299787005 * lin[2]))
    a, bb = 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s, .0259040371 * l + .7827717662 * m - .8086757660 * s
    return math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


@pytest.mark.parametrize('width,height,mobile', [(1440, 900, False), (390, 844, True)])
def test_blueprint_layer_in_the_page(page_factory, width, height, mobile):
    page = page_factory(width, height, mobile=mobile, reduced=True)
    got = page.evaluate(PROBE)
    assert 'media/deco/reach.svg?v=' in got['arc'], got['arc']                          # (1)
    # (2) Власник 16.12: «нічого зайвого» — номер аркуша «арк. NN» над заголовками секцій прибрано (тиша); дуга (1) і
    # смуга (3) лишаються. Спростування: будь-який із семи заголовків знову показує «арк.».
    assert len(got['marks']) == 7 and all(m in ('none', 'normal') for m in got['marks']), got['marks']
    for b in got['band']:                                                               # (3)
        assert b['content'] == '""' and b['h'] >= 4, b
        cs = [tuple(int(v) for v in m) for m in re.findall(r'rgba?\((\d+), (\d+), (\d+)', b['bg'])]
        cs = [c for c in cs if c != (0, 0, 0)]
        assert cs and all(oklab(*c)[0] >= .015 and 215 <= oklab(*c)[1] <= 295 for c in cs), b
    assert got['phone'] >= 34, got['phone']                                             # (4)


def test_sheet_numbers_run_in_order(page_factory):
    """Номер аркуша = лічильник sec: скинутий на main, +1 на кожному .sec-head, усі заголовки — в main і не вкладені
    один в одного, тож номери 01…N ідуть по порядку документа без пропусків і повторів."""
    page = page_factory(1440, 900, reduced=True)
    got = page.evaluate("""() => { const m = document.querySelector('main'), hs = [...document.querySelectorAll('.sec-head')];
      return {reset: getComputedStyle(m).counterReset, inc: hs.map(h => getComputedStyle(h).counterIncrement),
              inside: hs.every(h => m.contains(h) && !h.parentElement.closest('.sec-head'))}; }""")
    assert got['reset'] == 'sec 0' and got['inside'], got
    assert len(got['inc']) == 7 and set(got['inc']) == {'sec 1'}, got                   # 6 секцій після 15.12 + «Укриття» (17.12)


def test_fleet_ui_promises_no_machine_passport():
    """Рішення власника 10.12: паспорта машини на сайті немає. Кнопка картки й діалог — «Схема» класу
    машини (контур класу, масштаб умовний); слово «паспорт» лишається тільки в «паспорті якості» матеріалів.
    Спростування: «паспорт» у розмітці сторінки чи в тексті, який будує site.js, поза «паспортом якості»."""
    for rel in ('web/index.html', 'web/js/site.js'):
        text = (ROOT / rel).read_text(encoding='utf-8')
        left = [m.group(0) for m in re.finditer(r'[Пп]аспорт\w*(?! якості)', text)]
        assert not left, (rel, left)
