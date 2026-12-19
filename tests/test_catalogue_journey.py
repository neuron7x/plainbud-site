"""Маршрути від каталогу до підготовки й чернетки заявки."""
import re

import pytest

from playwright.sync_api import expect


@pytest.mark.parametrize(("unit_id", "kind", "task"), [
    ("e-1", "rent", "Розробити котлован"),
    ("tr-2", "transport", "Перевезти екскаватор"),
])
def test_catalogue_passes_the_selected_machine_into_intake_and_lead(page_factory, unit_id, kind, task):
    page = page_factory(reduced=True)
    card = page.locator(f'#park .unit[data-id="{unit_id}"]')
    action = card.locator("[data-estimate-machine]")
    expect(action).to_be_visible()
    name = card.locator("h3").text_content()   # назва з DOM, а не з вигляду: innerText несе uppercase і перенос display:grid
    expect(card.locator(".unit__price")).to_have_text(re.compile(r"^договірна$", re.IGNORECASE))
    posted = []
    page.on("request", lambda request: posted.append(request) if request.url.endswith("/api/lead") else None)

    action.click()
    expect(page.locator("#cKind")).to_have_value(kind)
    expect(page.locator("#cMachine")).to_have_value(unit_id)
    expect(page.locator("#cTask")).to_be_focused()
    expect(page.locator("#subject")).to_have_value("")
    page.locator("#cTask").fill(task)
    page.locator("#cOrder").click()

    expect(page.locator(f'#lead input[value="{kind}"]')).to_be_checked()
    expect(page.locator("#subject")).to_have_value(task)
    expect(page.locator("#comment")).to_have_value(re.compile(rf"Обрана машина:\s*{re.escape(name)}"))
    expect(page.locator("#contact")).to_be_focused()
    assert not posted, "Підготовка чернетки не надсилає заявку"


def test_mobile_menu_links_and_section_headings_have_readable_names(page_factory):
    page = page_factory(390, 844, mobile=True, reduced=True)
    assert page.locator("#roboty h2").text_content() == "Що саме зробимо"
    page.locator(".burger").click()
    menu = page.locator("#menu nav")
    expect(menu.get_by_role("link", name="Техніка", exact=True)).to_be_visible()
    assert menu.locator("a span").count() == 0



def test_every_section_heading_has_a_label_above_it():
    """Аудит 2: «Кошторис» і «Кадри» були без мітки над заголовком — ритм розділів ламався."""
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / 'web' / 'index.html').read_text(encoding='utf-8')
    heads = re.findall(r'<div class="sec-head[^"]*">\s*(.*?)<h2', html, re.S)
    assert len(heads) == 7, len(heads)                                                 # 6 секцій після 15.12 + «Укриття» (17.12)
    assert all(re.fullmatch(r'\s*<p class="eyebrow">[^<]+</p>\s*', h) for h in heads), heads


@pytest.mark.parametrize('width,height', [(414, 896), (390, 844), (360, 780), (320, 640)])
def test_phone_machine_card_shows_the_whole_frame_not_a_strip(page_factory, width, height):
    """Власник 09.12.2026: на телефоні картка «затиснута», кадр техніки «не такий». Було: кадр 4:3 вписано в колонку
    124 × 322 px (видно 28 % ширини фото). Тепер: кадр на всю ширину картки, пропорція ≥ 1,5 (16:10), кнопка
    «Паспорт» — усередині кадру й займає ≤ 40 % його ширини (було 80 %; на 320 px — 35 %), без горизонтальної прокрутки."""
    page = page_factory(width, height, mobile=True, reduced=True)
    got = page.evaluate("""(() => { const u = document.querySelector('#park .unit'), f = u.querySelector('figure'), p = u.querySelector('.unit__pass');
        const R = e => e.getBoundingClientRect(), ur = R(u), fr = R(f), pr = R(p);
        return {uw: ur.width, fw: fr.width, fh: fr.height, pl: pr.left, pr: pr.right, pw: pr.width, fl: fr.left, frr: fr.right,
                over: document.documentElement.scrollWidth - innerWidth} })()""")
    assert got['fw'] >= got['uw'] - 4, got                       # кадр на всю ширину картки (рамка 1 px з боків)
    # видно машину, а не вузьку смужку. 09.12 — пропорція ≥ 1,5 (16:10); власник 19.12: «має бути видно всю техніку» —
    # 16:10 зрізав 17 % висоти кожного фото 4:3. Тепер рамка = пропорція фото (усі фото парку 4:3), зрізу 0 %.
    assert abs(got['fw'] / got['fh'] - 4 / 3) < .015, got
    assert got['fl'] <= got['pl'] and got['pr'] <= got['frr'] and got['pw'] <= got['fw'] * .4, got
    assert got['over'] <= 0, got
