"""Ергономіка й відгук (аудит живого сайту 19.12: 32 з 202 цілей < 44 px на телефоні; INP не вимірювався).

Умови спростування: (1) на сенсорному телефоні (390 і 320 px) будь-яка самостійна ціль натискання — посилання,
кнопка, summary, поле, підпис із полем — менша за 44×44 CSS px (виняток WCAG 2.5.8: посилання всередині речення;
поле всередині підпису, що сам ≥ 44); (2) з'явився горизонтальний скрол; (3) лабораторна затримка взаємодії
(Event Timing, ЦП ×4) на ключових діях заявки перевищує 200 мс. Ціль догортається й оглядається перед торканням —
рендер прокрутки не приписується натисканню (людина не торкається того, чого ще не бачить)."""


CLICKABLE = r"""(min) => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const hiddenInClosed = e => { const d = e.closest('details:not([open])'); return d && !e.matches('summary') && !(e.closest('summary') && e.closest('summary').parentElement === d); };
  const inProse = e => e.tagName === 'A' && e.closest('p,li') && !e.closest('nav,.foot,ul') && !e.matches('.btn');
  const big = e => { const r = e.getBoundingClientRect(); return r.width >= min && r.height >= min; };
  const covered = e => { const l = e.closest('label'); return l && l !== e && big(l); };
  const all = [...document.querySelectorAll('a[href],button,summary,select,input:not([type=hidden]),label:has(input),[role=button],[tabindex]:not([tabindex="-1"])')]
    .filter(e => vis(e) && !hiddenInClosed(e));
  const own = all.filter(e => !inProse(e));
  const R = own.map(e => [e, e.getBoundingClientRect()]), overlap = [];
  for (let i = 0; i < R.length; i++) for (let j = i + 1; j < R.length; j++) {
    const [a, ra] = R[i], [b, rb] = R[j];
    if (a.contains(b) || b.contains(a) || getComputedStyle(a).position === 'fixed' || getComputedStyle(b).position === 'fixed') continue;
    const x = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), y = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (x > 1 && y > 1) overlap.push(`${a.className || a.tagName} × ${b.className || b.tagName}`);
  }
  return {n: all.length, small: own.filter(e => !big(e) && !covered(e)).map(e => {
    const r = e.getBoundingClientRect(); return `${e.tagName.toLowerCase()}.${e.classList[0] || ''} ${Math.round(r.width)}x${Math.round(r.height)} «${(e.textContent || '').trim().slice(0, 20)}»`; }),
    overlap, overflow: document.documentElement.scrollWidth - innerWidth};
}"""


def test_every_standalone_touch_target_is_at_least_44px_on_phones(page_factory):
    """Шість канонічних ширин телефона; зони не перекриваються (вміст закритих <details> не натискається — поза)."""
    for w, h in ((320, 700), (360, 800), (375, 812), (390, 844), (412, 915), (430, 932)):
        pg = page_factory(w=w, h=h, mobile=True, reduced=True)
        assert pg.evaluate("matchMedia('(pointer: coarse)').matches"), 'емуляція телефона без сенсора'
        got = pg.evaluate(CLICKABLE, 44)
        assert got['n'] > 150, got['n']                               # перевірка справді бачить інтерфейс
        assert got['small'] == [] and got['overlap'] == [] and got['overflow'] <= 0, (w, got['small'][:12], got['overlap'][:6], got['overflow'])


def test_every_target_meets_the_wcag_aa_24px_floor_with_a_mouse(page_factory):
    """WCAG 2.2 SC 2.5.8 (AA): з мишею кожна самостійна ціль ≥ 24×24 (були: підпис-прапорець 20, «Дані — лише…» 17)."""
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    got = pg.evaluate(CLICKABLE, 24)
    assert got['n'] > 150, got['n']
    assert got['small'] == [] and got['overlap'] == [], (got['small'], got['overlap'][:6])


def test_desktop_mouse_layout_is_not_inflated(page_factory):
    """Збільшення лише для сенсора: на ПК з мишею пункти меню лишаються компактними (< 44 px), шапка не розпухає."""
    pg = page_factory(w=1440, h=900, mobile=False, reduced=True)
    assert not pg.evaluate("matchMedia('(pointer: coarse)').matches")
    hs = pg.evaluate("[...document.querySelectorAll('.foot li a')].map(a => Math.round(a.getBoundingClientRect().height))")
    assert hs and max(hs) < 44, hs


INP = r"""async () => {
  const out = [];
  new PerformanceObserver(l => { for (const e of l.getEntries()) if (e.interactionId) out.push([e.name, Math.round(e.duration), e.target && (e.target.id || e.target.className || e.target.tagName)]); })
    .observe({type: 'event', durationThreshold: 16, buffered: true});
  window.__inp = out;
}"""


def _worst_interaction(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, reduced=False)
    cdp = pg.context.new_cdp_session(pg)
    cdp.send('Emulation.setCPUThrottlingRate', {'rate': 4})
    pg.evaluate(INP)

    def tap(loc, settle=900):                                       # як людина: догорнути до цілі, оглянути, торкнутись
        loc.scroll_into_view_if_needed()
        pg.wait_for_timeout(settle)
        loc.tap()
        pg.wait_for_timeout(500)

    tap(pg.locator('#tekhnika .chip').nth(1))                       # фільтр каталогу
    tap(pg.locator('#tekhnika .chip').nth(0))                       # «Уся техніка» — найважче: 32 картки
    tap(pg.locator('#tekhnika .unit:not([hidden]) .btn--sm').first) # «У заявку» → форма
    tap(pg.locator('#lead .seg label').nth(1))                      # вид заявки
    tap(pg.locator('#contact'), 300)
    pg.keyboard.type('0675550317', delay=30)                        # набір номера
    tap(pg.locator('.request-faq summary').first)                   # FAQ
    got = pg.evaluate('window.__inp')
    cdp.send('Emulation.setCPUThrottlingRate', {'rate': 1})
    assert len(got) >= 3, got                                       # Event Timing справді бачить взаємодії
    return max(d for _, d, _ in got), sorted(got, key=lambda x: -x[1])[:5]


def test_key_interactions_respond_within_200ms_on_a_4x_slower_cpu(page_factory):
    """Медіана 3 прогонів ≤ 200 мс (стійка до одного викиду, але не пропускає регресію, що є у 2 з 3). Біжить
    наодинці (make perf, крок gate): у паралельному прогоні виключено conftest-ом — там міряли б сусідів."""
    runs = sorted(_worst_interaction(page_factory) for _ in range(3))
    assert runs[1][0] <= 200, runs


test_key_interactions_respond_within_200ms_on_a_4x_slower_cpu.LAB = True   # лише наодинці: make perf (conftest)


def test_no_transition_animates_layout_properties():
    """Рух лише через transform/opacity: перехід top/left/width/height/margin/padding (і `all`, що їх включає) перераховує розкладку щокадру.
    Згенерований блок крана (tools/crane.py; кран прихований) — поза цим правилом."""
    import re
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / 'web' / 'css' / 'site.css').read_text(encoding='utf-8')
    css = re.sub(r'/\* crane:begin.*?/\* crane:end \*/', '', css, flags=re.S)
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    bad = [m.group(0)[:120] for m in re.finditer(r'transition(?:-property)?\s*:[^;}]*', css)
           if re.search(r'(?<![\w-])(top|left|right|bottom|width|height|margin|padding|all)(?![\w-])', m.group(0))]
    assert bad == [], bad
