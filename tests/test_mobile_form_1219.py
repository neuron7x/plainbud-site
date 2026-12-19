"""Форма на телефоні (знімок власника з iPhone, 19.12): з відкритою клавіатурою нижня панель «Подзвонити /
Передзвоніть мені / ‖» їхала над клавіатурою й закривала поля; підказки «16», «30» виглядали як уже введені значення.

Спростування: (1) на сенсорному екрані поле форми у фокусі, а #dock чи #motionToggle видимі; (2) після виходу з поля
панель не повертається; (3) підказка числового поля — голе число; (4) підказка ширша за поле (обрізана)."""
import re

FIELDS = ('#contact', '#subject', '#hours', '#km', '#place', '#name', '#comment')


def shown(pg, sel):
    return pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).display") != 'none'


def test_dock_hides_only_while_the_keyboard_is_open(page_factory):
    """Клавіатура = поле у фокусі + видима область стиснулась (iOS/Android). Фокус без клавіатури панель НЕ ховає —
    інакше після «Назад» на Android «Передзвоніть мені» недосяжна (test_request_and_estimate)."""
    pg = page_factory(w=390, h=844, mobile=True)
    assert shown(pg, '#dock')
    for f in FIELDS:
        pg.locator(f).scroll_into_view_if_needed()
        pg.locator(f).focus()
        assert shown(pg, '#dock'), f                                   # фокус є, клавіатури немає
        pg.set_viewport_size({'width': 390, 'height': 480})           # клавіатура відкрилась
        pg.wait_for_timeout(150)
        assert not shown(pg, '#dock') and not shown(pg, '#motionToggle'), f
        pg.set_viewport_size({'width': 390, 'height': 844})           # клавіатуру сховали, фокус лишився
        pg.wait_for_timeout(150)
        assert shown(pg, '#dock'), f


def test_placeholders_read_as_examples_and_fit_the_field(page_factory):
    pg = page_factory(w=320, h=640, mobile=True)
    for f in ('#hours', '#km'):
        ph = pg.get_attribute(f, 'placeholder')
        assert not re.fullmatch(r'\d+', ph or ''), (f, ph)
    over = pg.evaluate("""[...document.querySelectorAll('#zapyt input[placeholder]')].map(i => {
        const c = document.createElement('canvas').getContext('2d'), s = getComputedStyle(i);
        c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
        const room = i.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
        return [i.id, Math.round(c.measureText(i.placeholder).width), Math.round(room)];
      }).filter(([, w, room]) => w > room)""")
    assert over == [], over
