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
