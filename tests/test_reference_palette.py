"""Тема «Еталон» (02.12.2026): кольори інтерфейсу взято з docs/design/blue-reference-20261202.jpeg.

Умови спростування: (1) еталон підмінено або блок CSS не збігається з генератором; (2) найтемніше не підняте або
підйом зламав порядок світлості; (3) будь-яка поверхня інтерфейсу теми «Сталь» має колір поза синім сектором OKLab
(крім білого відблиску й жовтого дії); (4) відео чи кадри перефарбовано; (5) перевірка не ловить підкинутий червоний.

19.12.2026 власник («синій замовника + жовтий»; «доведемо до кінця — продакшн»): жовтий дозволено ЛИШЕ на елементах
дії ACT (головні кнопки, нижня панель, обране) і лише як сигнальний жовтий (OKLab h 70…105°, C ≥ 0,1, L ≥ 0,75).
Жовтий на заголовку чи тексті, червоний на кнопці — порушення (контроль чутливості нижче).
"""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

import tools.reference_palette as ref

ROOT = Path(__file__).resolve().parent.parent


def test_reference_image_is_pinned():
    assert hashlib.sha256(ref.REF.read_bytes()).hexdigest() == ref.REF_SHA256


def test_roles_are_sampled_one_to_one_and_surfaces_lifted_only_in_lightness():
    raw, r = ref.sample(), ref.palette()
    assert ref.audit(r) == []
    assert (raw['void'], raw['night'], raw['royal'], raw['accent'], raw['btn-top']) == ('#050D27', '#01144A', '#092471', '#405DFF', '#F9FAFF')
    lab = lambda h: ref.lin_to_oklab(tuple(ref.dec(int(h[i:i + 2], 16)) for i in (1, 3, 5)))
    for k in ref.SURFACES:                                  # «світліше в міру»: лише ΔL = LIFT, відтінок і хрома зразка
        a, b = lab(raw[k]), lab(r[k])
        assert abs(b[0] - a[0] - ref.LIFT) < 0.006 and abs(b[1] - a[1]) < 0.006 and abs(b[2] - a[2]) < 0.006
    assert all(r[k] == raw[k] for k in raw if k not in ref.SURFACES)


def test_accent_hi_is_the_minimal_lightening_that_reaches_aa():
    r = ref.palette()
    lightest = max((r[k] for k in ref.SURFACES), key=lambda h: ref.contrast('#000000', h))
    assert ref.contrast(r['accent-hi'], lightest) >= 4.5
    lab = ref.lin_to_oklab(tuple(ref.dec(int(r['accent-hi'][i:i + 2], 16)) for i in (1, 3, 5)))
    darker = ref.hexc(tuple(ref.enc(v) for v in ref.oklab_to_lin((lab[0] - 0.006, lab[1], lab[2]))))
    assert ref.contrast(darker, lightest) < 4.5                     # на крок темніше — вже нижче порогу


def test_lighten_to_fails_closed_when_contrast_is_unreachable():
    """Аудит 2 (D11): lighten_to('#405DFF', '#BBBBBB', 4.5) крутився безкінечно; тепер — ValueError за межею L = 1."""
    import multiprocessing
    # spawn, не fork: fork у багатопотоковому процесі pytest — DeprecationWarning Python 3.12 і ризик взаємного блокування
    with multiprocessing.get_context('spawn').Pool(1) as pool:
        job = pool.apply_async(ref.lighten_to, ('#405DFF', '#BBBBBB', 4.5))
        with pytest.raises(ValueError, match='недосяжний'):
            job.get(timeout=30)                     # зависання = multiprocessing.TimeoutError, не ValueError; запас — на старт процесу
    assert ref.contrast(ref.lighten_to('#405DFF', '#111B37', 4.5), '#111B37') >= 4.5


def test_audit_rejects_text_roles_below_wcag_thresholds():
    r = ref.palette()
    r['sub'] = '#3A4B6B'
    assert any(b.startswith('sub ') for b in ref.audit(r))
    q = ref.palette()
    q['text'] = '#8090B0'
    assert any(b.startswith('text ') for b in ref.audit(q))


def test_css_block_is_exactly_what_the_generator_writes():
    css = (ROOT / 'web' / 'css' / 'site.css').read_text(encoding='utf-8')
    assert css.count(ref.BEGIN) == 1 and css.count(ref.END) == 1
    assert css[css.index(ref.BEGIN):css.index(ref.END) + len(ref.END)] == ref.css_block(ref.palette())
    assert css.index(ref.BEGIN) > css.index('/* sky:end */')        # шар еталона стоїть після моделі неба й «Атмосфери»
    assert subprocess.run([sys.executable, 'tools/reference_palette.py', '--check'], cwd=ROOT, capture_output=True).returncode == 0


# кадри, кран, лого й темна підкладка відео — зміст, не інтерфейс; #website — прихована пастка ботів.
# Гусениця — фірмове золото логотипа й сира сталь за рішенням власника 09.12.2026 (вечір; скасовує синю гаму 02.12):
# її кольори стереже tests/test_crawler_track.py::test_track_is_plainbud_gold_and_raw_steel_without_blue.
# Зірочка — сталь із бронзою: tests/test_sprocket.py::test_sprocket_is_steel_with_bronze_hub_and_no_blue
SKIP = ('#website,.hero__sky,video,img,picture,canvas,source,.gauge,.gauge *,.brand,.brand *,'
        '.logo-hero,.logo-hero *,.s-cine .cine__stage,.s-cine .cine__stage *,.track,.track *')

# стан помилки форми: лише текст помилки й рамка поля з aria-invalid можуть бути червоними, і лише світлим коралом
# (OKLab h 15…40°, C ≥ 0,08, L ≥ 0,7: --r-err #FF8F85 — L 0,768, C 0,137, h 26°); темний #B42318 (L 0,50) — порушення
ERR_OK = '.field .err,.field.is-err [aria-invalid=true]'
# дія (19.12): лише тут жовтий; тихі кнопки карток і другорядні — білі/сині
ACT = '.btn:not(.btn--ghost):not(.btn--sm):not(.ai-go),.nav__cta,.dock__go,#lead .seg label:has(input:checked),.chip[aria-pressed=true]'

PROBE = r"""(skip, allow = null) => {
  const lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lab = (r, g, b) => { [r, g, b] = [r, g, b].map(lin);
    const l = Math.cbrt(0.4122214708*r + 0.5363325363*g + 0.0514459929*b), m = Math.cbrt(0.2119034982*r + 0.6806995451*g + 0.1073969566*b),
          s = Math.cbrt(0.0883024619*r + 0.2817188376*g + 0.6299787005*b);
    return [0.2104542553*l + 0.7936177850*m - 0.0040720468*s, 1.9779984951*l - 2.4285922050*m + 0.4505937099*s, 0.0259040371*l + 0.7827717662*m - 0.8086757660*s]; };
  const props = ['color', 'backgroundColor', 'backgroundImage', 'borderTopColor', 'borderLeftColor', 'boxShadow', 'outlineColor', 'fill', 'stroke'];
  const bad = []; let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (el.matches(skip) || !el.getBoundingClientRect().width) continue;
    for (const pseudo of [null, '::before', '::after']) {
      const s = getComputedStyle(el, pseudo);
      if ((pseudo && /^(none|normal)$/.test(s.content)) || s.display === 'none' || s.visibility === 'hidden') continue;
      for (const p of props) {
        if (p.startsWith('border') && parseFloat(s[p.replace('Color', 'Width')]) === 0) continue;
        for (const m of (s[p] || '').replace(/url\([^)]*\)/g, '').matchAll(/rgba?\(([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)(?:[ ,/]+([\d.]+))?\)/g)) {
          if ((m[4] === undefined ? 1 : +m[4]) < 0.05) continue;
          n++;
          const [L, A, B] = lab(+m[1], +m[2], +m[3]), C = Math.hypot(A, B), h = (Math.atan2(B, A) * 180 / Math.PI + 360) % 360;
          const err = allow && el.matches(allow) && C >= 0.08 && L >= 0.7 && h >= 15 && h <= 40;
          const act = !pseudo && /^(backgroundColor|backgroundImage|boxShadow)$/.test(p) && el.matches(ACT) && !el.matches(':disabled,[aria-disabled=true]') && C >= 0.1 && L >= 0.75 && h >= 70 && h <= 105;
          if (!err && !act && !(C < 0.03 && (L > 0.9 || L < 0.12)) && !(C >= 0.015 && h >= 215 && h <= 295))
            bad.push(`${el.tagName.toLowerCase()}.${el.className}${pseudo || ''} ${p} ${m[0]}`);
        }
      }
    }
  }
  return {n, bad};
}"""
PROBE = PROBE.replace("const props =", f"const ACT = {ACT!r};\n  const props =", 1)
AUDIT = f"([skip, allow]) => ({PROBE})(skip, allow)"


def audit(page, allow=None):
    return page.evaluate(AUDIT, [SKIP, allow])


@pytest.mark.parametrize('width,height,mobile', [(1440, 900, False), (390, 844, True)])
def test_no_colour_outside_the_blue_reference_on_any_interface_element(page_factory, width, height, mobile):
    page = page_factory(width, height, mobile=mobile, reduced=True)
    assert page.evaluate('document.documentElement.dataset.theme') == 'sky'
    out = audit(page)
    assert out['n'] > 400, out['n']                               # перевірка справді бачить інтерфейс
    # рішення 19.12: головна дія справді жовта (не лише «дозволено») — на базі до рішення вона біла
    hero = page.evaluate("getComputedStyle(document.querySelector('#hero .btn:not(.btn--ghost)')).backgroundImage")
    assert re.findall(r'rgb\((\d+), (\d+), (\d+)\)', hero)[:2] == [('255', '212', '59'), ('255', '191', '15')], hero
    assert out['bad'] == [], out['bad'][:12]
    # контроль чутливості: підкинуті червоний, сірий і золото мусять бути спіймані
    page.evaluate("document.querySelector('#cina').style.backgroundColor = 'rgb(200, 30, 30)'")
    page.evaluate("document.querySelector('.foot').style.backgroundImage = 'linear-gradient(rgb(90,90,90),rgb(60,60,60))'")
    page.evaluate("document.querySelector('#roboty h2').style.color = 'rgb(253, 197, 1)'")
    page.evaluate("document.querySelector('#zapyt .btn:not(.btn--ghost):not(.ai-go)').style.background = 'rgb(210, 40, 40)'")   # червоний на дії
    page.evaluate("document.querySelector('.btn--ghost').style.background = 'rgb(255, 205, 40)'")                   # жовтий на другорядній
    page.evaluate("document.querySelector('#hero .btn').style.color = 'rgb(255, 210, 50)'")                           # жовтий текст на дії
    caught = ' '.join(audit(page)['bad'])
    assert all(c in caught for c in ('rgb(200, 30, 30)', 'rgb(90, 90, 90)', 'rgb(253, 197, 1)', 'rgb(210, 40, 40)',
                                     'rgb(255, 205, 40)', 'rgb(255, 210, 50)'))


STATES = {
    # відкритий паспорт техніки (діалог поверх сторінки)
    'passport': "document.querySelector('#tekhnika').scrollIntoView(); document.querySelector('.unit__pass').click()",
    # порожня заявка надіслана: видно помилки полів (червоний дозволено лише ERR_OK)
    'form-errors': "document.querySelector('#zapyt').scrollIntoView(); document.querySelector('#send').click()",
    # відкрите мобільне меню
    'menu': "document.querySelector('.burger').click()",
}


@pytest.mark.parametrize('state,width,height,mobile', [
    ('passport', 1440, 900, False), ('passport', 390, 844, True),
    ('form-errors', 1440, 900, False), ('form-errors', 390, 844, True),
    ('menu', 390, 844, True), ('404', 1440, 900, False), ('404', 390, 844, True)])
def test_no_colour_outside_the_blue_reference_in_interface_states(page_factory, state, width, height, mobile):
    page = page_factory(width, height, mobile=mobile, reduced=True, path='/nemaie-takoi-storinky' if state == '404' else '/')
    assert page.evaluate('document.documentElement.dataset.theme') == 'sky'
    if state != '404':
        page.evaluate(STATES[state])
        page.wait_for_timeout(700)
    shown = {'passport': '#passport[open]', 'form-errors': '.field.is-err .err', 'menu': '#menu:not([hidden])', '404': 'main.sec--deep'}[state]
    assert page.locator(shown).first.is_visible(), state                   # стан справді настав
    allow = ERR_OK if state == 'form-errors' else None
    out = audit(page, allow)
    assert out['n'] > (20 if state == '404' else 400), out['n']
    assert out['bad'] == [], out['bad'][:12]
    # контроль чутливості в тому самому стані: червоний поза помилкою, темний червоний і золото на помилці ловляться
    target = {'passport': '.pass__title', 'form-errors': '#lead', 'menu': '#menu nav a', '404': 'main h1'}[state]
    page.evaluate(f"document.querySelector('{target}').style.color = 'rgb(200, 30, 30)'")
    if state == 'form-errors':
        page.evaluate("document.querySelectorAll('.field.is-err .err')[0].style.color = 'rgb(180, 35, 24)'")
        page.evaluate("document.querySelectorAll('.field.is-err .err')[1].style.color = 'rgb(253, 197, 1)'")
    page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")   # перехід кольору (1e-5 с) завершується лише на кадрі
    caught = ' '.join(audit(page, allow)['bad'])
    assert 'rgb(200, 30, 30)' in caught
    if state == 'form-errors':
        assert 'rgb(180, 35, 24)' in caught and 'rgb(253, 197, 1)' in caught


def test_video_and_footage_are_not_retinted(page_factory):
    page = page_factory(reduced=True)
    media = page.evaluate("""() => [...document.querySelectorAll('video, .unit figure img, .tile img, .job img')].map(el => {
        const s = getComputedStyle(el); return [el.tagName, s.mixBlendMode, s.filter];
    })""")
    assert media, 'немає медіа для перевірки'
    assert all(blend == 'normal' for _, blend, _ in media), media
    hero = page.evaluate("getComputedStyle(document.querySelector('#hero video')).filter")
    css = (ROOT / 'web' / 'css' / 'site.css').read_text(encoding='utf-8')
    layer = css[css.index(ref.BEGIN):]
    assert not re.search(r'(video|img|picture|\.reel figure)[^{}]*\{[^}]*(filter|mix-blend)', layer)   # шар не тонує кадри
    # кран не перефарбовано; рішенням власника 02.12.2026 його приховано — у шарі для крана дозволено лише display:none
    gauge_rules = re.findall(r'([^{}]*\.gauge[^{}]*)\{([^{}]*)\}', layer)
    assert [body.strip() for _, body in gauge_rules] == ['display:none'], gauge_rules
    # гусениця перефарбована (рішення власника 02.12.2026), але лише кольорами: шар не чіпає геометрію й рух
    COLOUR_ONLY = {'background', 'box-shadow', 'stroke', 'fill', 'filter', 'stop-color', 'color',
                   '--s1', '--s2', '--s3', '--s4', '--pin', '--bolt'}
    track_rules = [(sel, body) for sel, body in re.findall(r'([^{}]*\.track[^{}]*)\{([^{}]*)\}', layer)]
    assert track_rules, 'шар гусениці не знайдено'
    for sel, body in track_rules:
        props = {d.split(':', 1)[0].strip() for d in body.split(';') if ':' in d}
        assert props <= COLOUR_ONLY, (sel.strip()[-60:], props - COLOUR_ONLY)
    assert hero != 'none' and 'hue-rotate' not in hero and 'sepia' not in hero


def test_page_and_headings_use_the_reference_roles_and_onest(page_factory):
    """11.12.2026 власник: «розрізи — булшит, щоб викликало повагу й довіру» (§К13, змінює «Трафарет» 09.12): заголовки —
    суцільний Onest 800; акцент розділу — суцільна заливка роллю accent-hi (не контур); увесь інтерфейс — Onest."""
    page = page_factory(reduced=True)
    r = ref.palette()
    rgb = lambda h: 'rgb({}, {}, {})'.format(*(int(h[i:i + 2], 16) for i in (1, 3, 5)))
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == rgb(r['void'])
    span = page.evaluate("""(() => { const s = getComputedStyle(document.querySelector('#roboty h2 span'));
        return [s.webkitTextStrokeColor, s.webkitTextFillColor, parseFloat(s.webkitTextStrokeWidth)] })()""")
    # 10.12.2026 власник: «фіолетовий взагалі ні» — роль accent-hi зсунуто з 264° у синій (шар §К9 після ref:end, та сама
    # світлість, контраст на найсвітлішій поверхні 4,5 → 4,7); контур бере саме чинну роль, а не сирий зразок
    hi = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--r-accent-hi').trim()")
    assert hi.upper() == '#6DACF9' and ref.contrast(hi, max((r[k] for k in ref.SURFACES), key=lambda h: ref.contrast('#000000', h))) >= 4.5
    # 15.12.2026 наказ PI (через А): контраст ≥ 4,5 для БУДЬ-ЯКОГО тексту за пікселями (tools/text_contrast.py). Роль
    # accent-hi на сяйві секцій давала 3,3:1 (телефон «Кадри», «Ціна») — рядок заголовка бере світлішу роль accent-head
    # #A9D0FF (той самий синій сектор, вища світлість); accent-hi лишається для решти акцентів. Суцільна заливка — як 11.12.
    head = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--r-accent-head').trim()")
    assert head.upper() == '#A9D0FF' and ref.contrast(head, max((r[k] for k in ref.SURFACES), key=lambda h: ref.contrast('#000000', h))) >= 4.5
    assert span[1] == rgb(head) and span[2] == 0, span                   # суцільна заливка акцентом заголовка, без контуру
    assert page.evaluate("getComputedStyle(document.querySelector('#roboty h2')).fontFamily").startswith('Onest')
    assert page.evaluate("getComputedStyle(document.body).fontFamily").startswith('Onest')
    assert page.evaluate("document.fonts.check('800 40px Onest') && document.fonts.check('400 16px Onest')")


BREATH = "document.getAnimations().filter(a => a.animationName === 'ref-breath')"


def test_glow_breath_is_compositor_only_and_stays_inside_sections(page_factory):
    page = page_factory()
    assert page.evaluate(f"{BREATH}.length") == page.evaluate("document.querySelectorAll('main > :is(.on-deep,.on-light)').length") > 0
    keys = page.evaluate(f"[...new Set({BREATH}.flatMap(a => a.effect.getKeyframes().flatMap(Object.keys)))]")
    assert set(keys) - {'offset', 'computedOffset', 'easing', 'composite'} == {'transform', 'opacity'}
    page.evaluate(f"{BREATH}.forEach(a => {{ a.pause(); a.currentTime = 32000; }})")
    assert page.evaluate("document.scrollingElement.scrollWidth") == page.evaluate("innerWidth")


@pytest.mark.parametrize('reduced,static', [(True, False), (False, True)])
def test_glow_breath_off_for_reduced_motion_and_static(page_factory, reduced, static):
    page = page_factory(reduced=reduced)
    if static:
        page.evaluate("document.documentElement.dataset.quality = 'static'")
    assert page.evaluate(f"{BREATH}.length") == 0
