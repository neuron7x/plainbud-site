"""Клавіатурна й мобільна посадка в форму при переході з іншого розділу."""

import re

import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("entry,width,height", [("hero", 1440, 900), ("menu", 390, 844), ("dock", 390, 844)])
def test_request_subject_is_visible_at_the_moment_it_receives_focus(page_factory, entry, width, height):
    page = page_factory(width, height, mobile=entry != "hero")
    page.evaluate("""() => {
      document.addEventListener('focusin', event => {
        if (event.target.id !== 'subject' && event.target.id !== 'contact') return;
        const {top, bottom} = event.target.getBoundingClientRect();
        const style = getComputedStyle(document.documentElement);
        window.requestLanding = {
          top, bottom,
          usableTop: parseFloat(style.scrollPaddingTop),
          usableBottom: innerHeight - parseFloat(style.scrollPaddingBottom),
        };
      });
    }""")
    if entry == "menu":
        page.locator(".burger").click()
        action = page.locator('#menu a[href="#zapyt"]')
    elif entry == "dock":
        action = page.locator('#dock a[href="#zapyt"]')
    else:
        action = page.locator('#heroCenter a[href="#zapyt"]')
    action.press("Enter")

    landing = page.evaluate("window.requestLanding")
    assert landing is not None
    assert landing["usableTop"] <= landing["top"] < landing["bottom"] <= landing["usableBottom"], landing
    # Нижня панель телефону — «Передзвоніть мені»: фокус на номері; інші входи — на темі.
    expect(page.locator("#contact" if entry == "dock" else "#subject")).to_be_focused()
    assert page.url.endswith("#zapyt")
    if entry == "menu":
        expect(page.locator("#menu")).to_be_hidden()


def test_material_order_button_preserves_context_in_browser_history(page_factory):
    page = page_factory(path="/#materialy", reduced=True)
    tile = page.locator("#mats .tile").first
    selected = tile.locator("h3").text_content()
    tile.get_by_role("button", name="У заявку", exact=True).click()

    assert page.url.endswith("#zapyt")
    expect(page.locator("#subject")).to_have_value(selected)
    page.locator("#contact").fill("0675550317")
    page.go_back()

    assert page.url.endswith("#materialy")
    expect(page.locator("#materialy h2")).to_be_in_viewport()
    expect(page.locator("#contact")).to_have_value("0675550317")


def test_catalogue_choice_keeps_the_edited_subject_for_a_generic_request(page_factory):
    page = page_factory(reduced=True)
    subject = page.locator("#subject")
    subject.fill("Потрібна порада щодо котловану")
    card = page.locator('#park .unit[data-id="pe-1"]')
    card.locator("button[data-req]").click()
    expect(subject).to_have_value(card.locator("h3").text_content())

    page.evaluate('scrollTo({top: 0, behavior: "instant"})')
    # без рядкового предиката: wait_for_function з рядком опитує через eval, а CSP сайту eval забороняє
    expect(page.locator("#nav")).not_to_have_class(re.compile(r"\bis-hidden\b"))
    page.locator('.nav__cta[data-req="rent"]').click()

    expect(subject).to_have_value("Потрібна порада щодо котловану")


def test_catalogue_choice_leaves_the_submitting_request_intact(page_factory):
    page = page_factory(reduced=True)
    paused = []
    page.route("**/api/lead", lambda route: paused.append(route))
    subject = page.locator("#subject")
    subject.fill("Розробити котлован")
    page.locator("#contact").fill("0675550317")
    page.locator("#place").fill("Полтава, Левада")
    page.locator("#send").click()
    expect(page.locator("#send")).to_be_disabled()
    expect(page.locator("#send")).to_have_text("Надсилаю…")

    try:
        page.locator('#park .unit[data-id="tr-2"] button[data-req]').click()

        assert len(paused) == 1
        assert paused[0].request.post_data_json["subject"] == "Розробити котлован"
        expect(page.locator('#lead input[value="rent"]')).to_be_checked()
        expect(subject).to_have_value("Розробити котлован")
        expect(page.locator("#place")).to_have_value("Полтава, Левада")
        expect(page.locator("#contact")).to_have_value("0675550317")
    finally:
        if paused:
            paused[0].fulfill(status=201, json={"ok": True, "ref": "PBT-123456"})
    expect(page.locator("#ref")).to_have_text("№ 123456")
