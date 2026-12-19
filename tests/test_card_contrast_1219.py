"""Картки техніки, робіт і матеріалів (аудит контрасту 19.12): дрібний сірий текст #C6CEE8 на яскраво-синьому
rgb(0,78,185) мав WCAG 4,6–5,0, але APCA Lc ≈ 59 — «дешевий» вигляд. Тепер картка — глибокий темно-синій градієнт
(як вхід у CRM), текст світліший, головна дія картки — біла кнопка, активний фільтр не жовтий (жовтий — лише дії).

Спростування: (1) будь-який дрібний текст картки на будь-якій точці градієнта фону має APCA |Lc| < 75 або WCAG < 4,5;
(2) головна кнопка картки не біла / її напис < 7:1; (3) активний фільтр або вибраний вид заявки жовті."""
import re

PAIRS = ('#park .unit dt', '#park .unit__kind', '#jobs .job li', '#jobs .job__v', '#mats .tile__doc')


def lin(c):
    return (c / 255) ** 2.4


def apca(txt, bg):
    def y(rgb):
        v = 0.2126729 * lin(rgb[0]) + 0.7151522 * lin(rgb[1]) + 0.0721750 * lin(rgb[2])
        return v + (0.022 - v) ** 1.414 if v < 0.022 else v
    yt, yb = y(txt), y(bg)
    if yb > yt:
        s = (yb ** 0.56 - yt ** 0.57) * 1.14
        return 0.0 if s < 0.1 else (s - 0.027) * 100
    s = (yb ** 0.65 - yt ** 0.62) * 1.14
    return 0.0 if s > -0.1 else (s + 0.027) * 100


def wcag(a, b):
    def rl(rgb):
        c = [x / 255 for x in rgb]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((rl(a), rl(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def rgb(s):
    return tuple(int(float(v)) for v in re.findall(r'[\d.]+', s)[:3])


def test_apca_reference_value():
    assert round(apca((0, 0, 0), (255, 255, 255)), 1) == 106.0


def test_small_card_text_passes_apca_75_on_every_gradient_stop(page_factory):
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    bg = pg.evaluate("getComputedStyle(document.querySelector('#park .unit'), '::before').backgroundImage")
    stops = [rgb(m) for m in re.findall(r'rgb\([^)]*\)', bg.split('linear-gradient', 1)[1])]
    assert len(stops) >= 2, bg
    assert max(sum(s) for s in stops) < 3 * 130, ('фон картки має бути глибоким, не яскраво-синім', stops)
    for sel in PAIRS:
        txt = rgb(pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).color"))
        worst = min(abs(apca(txt, s)) for s in stops)
        assert worst >= 75 and min(wcag(txt, s) for s in stops) >= 4.5, (sel, txt, round(worst, 1))


def test_card_primary_action_is_white_and_filters_are_not_yellow(page_factory):
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    for sel in ('#park .unit .btn--sm', '#mats .tile .btn--sm', '#jobs .job__go'):
        bg, fg = pg.evaluate(f"[getComputedStyle(document.querySelector('{sel}')).backgroundColor, getComputedStyle(document.querySelector('{sel}')).color]")
        assert rgb(bg) == (255, 255, 255) and wcag(rgb(fg), (255, 255, 255)) >= 7, (sel, bg, fg)
    for sel in ('#chips .chip[aria-pressed=true]', '#lead .seg label:has(input:checked)'):
        r, g, b = rgb(pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).backgroundColor"))
        assert not (r > 200 and g > 150 and b < 120), (sel, (r, g, b))         # жовтий — лише на кнопках дій
