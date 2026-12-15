"""Сім ітерацій синього (10.12.2026): тінь, рельєф і контекст — лише світлом і тінню, тонованими в синій сектор.

Принцип: у синьому середовищі нейтрально-чорна тінь читається як бруд; тінь, тонована кольором середовища
(тон OKLab 215…295°), — як глибина. Тому кожна нова тінь, роздільник, смуга прокрутки, виділення й нижня панель
мають тон у синьому секторі, а рельєф задано напрямком світла: зверху — світлий кант, знизу — затінення.

Умови спростування: (1) хоч один із семи елементів має нейтральну (C < 0,015) або не синю тінь/лінію; (2) шильд не
має пари «світлий кант згори + затінення знизу»; (3) поле форми не втоплене (внутрішня тінь не падає згори вниз)
або фокус не світиться акцентом; (4) перевірка не помічає підкинутої чорної тіні.
"""
import math
import re

import pytest

PROBE = """() => {
  const g = (q, p, ps) => { const e = document.querySelector(q); return e ? getComputedStyle(e, ps || null)[p] : ''; };
  const f = document.querySelector('.field input'); f.focus();
  const focus = getComputedStyle(f).boxShadow; f.blur();
  return {
    h2: g('.sec-head h2', 'textShadow'), card: g('#tekhnika .unit', 'boxShadow', '::before'),
    rule: g('.unit__specs > div', 'borderTopColor'), field: g('.field input', 'boxShadow'), focus,
    scroll: getComputedStyle(document.documentElement).scrollbarColor,
    sel: getComputedStyle(document.querySelector('p'), '::selection').backgroundColor,
    dock: g('.dock', 'backgroundImage') + ' ' + g('.dock', 'boxShadow'),
  };
}"""


def oklab(r, g, b):
    lin = [(v / 255) / 12.92 if v / 255 <= .04045 else ((v / 255 + .055) / 1.055) ** 2.4 for v in (r, g, b)]
    l, m, s = (math.copysign(abs(x) ** (1 / 3), x) for x in (
        .4122214708 * lin[0] + .5363325363 * lin[1] + .0514459929 * lin[2],
        .2119034982 * lin[0] + .6806995451 * lin[1] + .1073969566 * lin[2],
        .0883024619 * lin[0] + .2817188376 * lin[1] + .6299787005 * lin[2]))
    a, bb = 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s, .0259040371 * l + .7827717662 * m - .8086757660 * s
    return math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def colours(s):
    return [tuple(int(v) for v in m) for m in re.findall(r'rgba?\((\d+), (\d+), (\d+)', s)]


def blue(c):
    C, h = oklab(*c)
    return C >= .015 and 215 <= h <= 295


@pytest.mark.parametrize('width,height,mobile', [(1440, 900, False), (390, 844, True)])
def test_seven_iterations_are_tinted_blue_and_lit_from_above(page_factory, width, height, mobile):
    page = page_factory(width, height, mobile=mobile, reduced=True)
    got = page.evaluate(PROBE)
    keys = ['h2', 'card', 'rule', 'field', 'focus', 'scroll', 'sel'] + (['dock'] if mobile else [])
    for k in keys:                                                        # (1)
        cs = [c for c in colours(got[k]) if c != (255, 255, 255)]        # білий — лише кант/кільце фокуса
        assert cs and all(blue(c) for c in cs), (k, got[k])
    card = re.findall(r'rgba?\(([^)]*)\) 0px (-?\d+)px', got['card'])     # (2) світло згори, тінь знизу
    light = lambda c: sum(map(int, c.split(',')[:3])) > 450
    assert any(int(y) > 0 and light(c) for c, y in card), got['card']   # світлий кант біля верхнього краю
    assert any(int(y) < 0 and not light(c) for c, y in card), got['card']   # затінення біля нижнього
    assert re.search(r'rgba\(2, 8, 40, [\d.]+\) 0px [1-9]\d*px \d+px 0px inset', got['field']), got['field']   # (3)
    assert re.search(r'rgba\(40, 120, 255, [\d.]+\) 0px 0px \d+px 0px inset', got['focus']), got['focus']
    # (4) контроль: нейтральна чорна тінь мусить бути спіймана
    page.evaluate("document.querySelector('.sec-head h2').style.textShadow = '0 2px 10px rgb(0, 0, 0)'")
    bad = colours(page.evaluate(PROBE)['h2'])
    assert not all(blue(c) for c in bad)


def test_video_and_cinema_are_never_veiled_blue(page_factory):
    """Слово власника (25.11, 09.12, 10.12): «на анімації та відео синє не натягувати». Вуаль кіносцени «Техніка в
    роботі» й тіні її підписів — нейтрально-темні (хрома OKLab < 0,03), а неонове синє світіння контурних заголовків
    не поширюється на заголовок кіносцени, що лежить на кадрі."""
    page = page_factory(390, 844, mobile=True, reduced=True)
    page.evaluate("document.getElementById('masshtab').scrollIntoView()")
    got = page.evaluate("""() => {
      const s = (q, p, ps) => { const e = document.querySelector(q); return e ? getComputedStyle(e, ps || null)[p] : ''; };
      return {veil: s('.cine__veil', 'backgroundImage'), w: s('.cine__w', 'filter'), l: s('.cine__l', 'textShadow'),
              title: [...document.querySelectorAll('#cineTitle span')].map(e => getComputedStyle(e).filter).join(' ')};
    }""")
    cs = colours(got['veil'] + ' ' + got['w'] + ' ' + got['l'])
    assert len(colours(got['veil'])) >= 4, got
    assert all(oklab(*c)[0] < .03 for c in cs), got
    assert not any(blue(c) for c in colours(got['title'])), got


def test_no_violet_anywhere_in_the_interface_roles(page_factory):
    """Власник 10.12 (вечір): «фіолетовий не хочу, взагалі ні — синє, синьо-блакитне». Ролі дії й акценту, градієнт
    тла секцій (пояси карти областей прибрано 15.12) мають тон OKLab ≤ 265° (синій/блакитний; фіолетове — від ≈ 275°, запас 10° на 8-бітне округлення), а білий на плитках дії
    тримає ≥ 4,5:1. Контроль: справжній фіолетовий #885ED0 оцінка відкидає."""
    page = page_factory(reduced=True)
    got = page.evaluate("""() => { const r = getComputedStyle(document.documentElement);
      const v = (s, k) => s.getPropertyValue(k).trim();
      return {roles: ['--r-icon-a', '--r-cobalt', '--r-accent', '--r-accent-hi'].map(k => v(r, k)),
              floor: v(getComputedStyle(document.getElementById('tekhnika')), '--a-night')}; }""")
    assert page.locator('.geo, #geo').count() == 0                         # пояси карти областей прибрано разом із секцією (15.12)
    hexes = lambda s: [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in re.findall(r'#([0-9A-Fa-f]{6})', s)]
    cs = hexes(' '.join(got['roles'] + [got['floor']]))                    # пояси карти областей прибрано разом із секцією (15.12)
    assert len(cs) >= 9, got                                                            # 4 ролі + 5 стопів тла (без 5 поясів карти, 15.12)
    hue = lambda c: oklab(*c)[1]
    assert all(hue(c) <= 265 for c in cs if oklab(*c)[0] >= .03), [(c, round(hue(c))) for c in cs]
    lum = lambda c: sum(w * ((v / 255) / 12.92 if v / 255 <= .04045 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c))
    for c in hexes(got['roles'][0] + got['roles'][1]):
        assert 1.05 / (lum(c) + .05) >= 4.5, c
    assert hue((0x88, 0x5E, 0xD0)) > 265                                   # контроль: фіолетовий відкидається
