"""Форма заявки — одна площина (власник 19.12: «що це за потворство»): без картки в картці й сяйва над формою;
поле, кнопка й вибір виду — одна висота (offset*, бо поява .rv--scale масштабує рамки); обидві кнопки — однакові за шириною; ліва й права лінії спільні для всього."""

GEOM = """() => { const q = s => document.querySelector(s), r = e => e.getBoundingClientRect();
  const form = q('#lead'), quick = q('#lead .quick'), segs = [...document.querySelectorAll('#lead .seg label')].map(e => ({width: e.offsetWidth, height: e.offsetHeight}));
  const ctl = [...document.querySelectorAll('#lead input:not([type=radio]):not(#website), #lead select, #lead .btn')].map(e => e.offsetHeight);
  const lefts = ['.quick__lead', '#contact', '.quick__or', 'legend', '#subject', '#send'].map(s => Math.round(r(q('#lead ' + s)).left));
  return {quickBg: getComputedStyle(quick).backgroundColor, glow: getComputedStyle(form, '::before').content,
    heights: [...new Set(ctl)], segW: [...new Set(segs.map(b => Math.round(b.width)))].length, segH: [...new Set(segs.map(b => Math.round(b.height)))],
    btnW: [...new Set(['#sendQuick', '#send'].map(s => q(s).offsetWidth))].length, lefts: [...new Set(lefts)].length,
    rights: [...new Set(['#sendQuick', '#subject', '.seg'].map(s => Math.round(r(q('#lead ' + s)).right)))].length} }"""


def test_the_request_form_is_one_plane_with_one_control_height_and_symmetric_buttons(page_factory):
    for w, h, mob in ((390, 844, True), (1440, 900, False)):
        pg = page_factory(w=w, h=h, mobile=mob)
        g = pg.evaluate(GEOM)
        assert g == {'quickBg': 'rgba(0, 0, 0, 0)', 'glow': 'none', 'heights': [52], 'segW': 1, 'segH': [52],
                     'btnW': 1, 'lefts': 1, 'rights': 1}, (w, g)


def test_keyboard_focus_on_the_type_choice_is_visible(page_factory):
    """Рецензія 19.12: правило «одна площина» з #lead гасило box-shadow і кільце фокусу сегмента зникало
    (WCAG 2.4.7). Tab до вибору виду — на обраній клітинці є кільце, і воно інше, ніж без фокусу."""
    for w, h, mob in ((390, 844, True), (1440, 900, False)):
        pg = page_factory(w=w, h=h, mobile=mob)
        shadow = "() => getComputedStyle(document.querySelector('#lead .seg label:has(input:checked)')).boxShadow"
        idle = pg.evaluate(shadow)
        pg.focus('#contact')
        pg.keyboard.press('Tab')                   # кнопка «Передзвоніть мені» неактивна — Tab веде до вибору
        for _ in range(4):
            if pg.evaluate("() => document.activeElement.name") == 'type':
                break
            pg.keyboard.press('Tab')
        focused = pg.evaluate(shadow)
        assert pg.evaluate("() => document.activeElement.matches(':focus-visible')"), w
        assert focused != idle and 'inset' in focused, (w, idle, focused)


def test_quiet_card_button_focus_ring_stays_visible_on_the_brighter_cobalt(page_factory):
    """Рецензія 19.12: тло карток посвітлішало до #0063D8…, кільце фокуса #6DACF9 мало 2,91:1 (< 3:1, WCAG 1.4.11).
    Кільце тихих кнопок карток — біле: ≥ 3:1 до найсвітлішого тла картки (обчислено тут же)."""
    pg = page_factory(w=390, h=844, mobile=True, reduced=True)
    pg.evaluate("document.querySelector('#tekhnika').scrollIntoView()")
    pg.focus('#tekhnika .unit .btn--sm')
    pg.keyboard.press('Shift+Tab'); pg.keyboard.press('Tab')          # фокус з клавіатури → :focus-visible
    ring = pg.evaluate("""() => { const e = document.activeElement, s = getComputedStyle(e);
      return [e.matches('.unit .btn--sm'), s.outlineStyle, s.outlineColor] }""")
    lum = lambda c: sum(w * ((v / 255) / 12.92 if v / 255 <= .04045 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c))
    rgb = tuple(int(x) for x in ring[2][4:-1].split(','))
    lightest_card = (0x00, 0x63, 0xD8)
    assert ring[0] and ring[1] == 'solid', ring
    assert (lum(rgb) + .05) / (lum(lightest_card) + .05) >= 3, ring
