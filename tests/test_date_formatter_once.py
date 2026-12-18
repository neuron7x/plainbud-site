"""Аудит вебплатформи 17.12 (довгі задачі завантаження): форматер дати Києва (Intl, ≈ 25–30 мс на CPU ×4) створювався
на кожен виклик і першим ділом — усередині start(). Тепер: один раз на сторінку, межі дати — у простій.
Вимір (390×844, CPU ×4, 8 кіл чергування): медіана start() 258 → 234 мс, медіана парних різниць −26,5 мс."""


def test_kyiv_date_formatter_is_built_once_and_bounds_still_apply(page_factory):
    count = ("(() => { const Real = Intl.DateTimeFormat; window.__kyivFmt = 0;"
             " Intl.DateTimeFormat = function (loc, opts) { if (opts && /Kyiv|Kiev/.test(opts.timeZone || '')) window.__kyivFmt++;"
             " return new Real(loc, opts); }; Intl.DateTimeFormat.prototype = Real.prototype;"
             " Intl.DateTimeFormat.supportedLocalesOf = Real.supportedLocalesOf; })();")
    pg = page_factory(390, 844, mobile=True, init_script=count)
    pg.wait_for_function("() => document.getElementById('date').min !== ''", timeout=5000)
    for _ in range(5):
        assert pg.evaluate("PBTv('date', '2099-12-31')") is True
    assert pg.evaluate("window.__kyivFmt") == 1                       # один форматер на сторінку, не на виклик
    assert pg.evaluate("document.getElementById('cDate').min") == pg.evaluate("document.getElementById('date').min")
