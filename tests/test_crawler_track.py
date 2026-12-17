"""«Гусениця» — фірмовий прогрес сторінки теми «Сталь»: золоті траки = пройдене, зірочка — на межі, станції секцій.

Інваріанти: прогрес = scrollY / (scrollHeight − innerHeight); ланцюг рухається лише за скролом;
reduced-motion — без інерції; у «Графіті» й у друку гусениці немає; декор недоступний для читачів екрана.
"""
import math
# Змінні кадру гусениці (17.12.2026) живуть на своїх власниках: --tx/--tp/--smear/--tw — .track__belt, --rot/--spin/--tp/--tw —
# .track__sprocket; запис на корінь #track інвалідував стиль усього піддерева на кожен кадр (docs/design/KINEMATICS.md).


import pytest
from conftest import use_theme


STATE = """() => { const t = document.getElementById('track'), cs = getComputedStyle(t), sp = t.querySelector('.track__sprocket').getBoundingClientRect();
  return {display: cs.display, tp: parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--tp') || '0'), tx: (n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--tx'),
          up: t.classList.contains('is-up'), top: t.getBoundingClientRect().top, sprocket: sp.left + sp.width / 2,
          p: scrollY / (document.scrollingElement.scrollHeight - innerHeight), w: innerWidth,
          hidden: t.getAttribute('aria-hidden'), stops: [...t.querySelectorAll('#trackStops a')].map(a => a.getAttribute('href'))} }"""


def test_track_reports_true_progress_and_stations(page_factory):
    pg = page_factory(1440, 900, reduced=True)
    s = pg.evaluate(STATE)
    assert s['display'] == 'block' and s['hidden'] == 'true'
    assert s['stops'] == ['#roboty', '#tekhnika', '#cina', '#materialy', '#ukryttia', '#dokaz', '#zapyt']   # #geo прибрано 15.12; #ukryttia — 17.12
    for frac in (.25, .5, .9):
        pg.evaluate(f"scrollTo(0, (document.scrollingElement.scrollHeight - innerHeight) * {frac})")
        for _ in range(40):                                               # кадр рендера під навантаженням може запізнитись — чекаємо стан, не час
            pg.wait_for_timeout(50)
            s = pg.evaluate(STATE)
            if abs(s['tp'] - s['p']) < .002:
                break
        assert abs(s['tp'] - s['p']) < .002, s
        assert abs(s['sprocket'] - s['p'] * s['w']) <= 2, s               # зірочка стоїть точно на межі пройденого


def test_track_follows_the_nav_and_rolls_with_scroll(page_factory):
    # 13.12 (CI PR 189): фіксовані 900 мс під навантаженням раннера не встигали за переходом шапки (top −4,5 px). Тепер
    # чекаємо сам стан (до 10 с), а перевірки ті самі.
    def settle(cond):
        for _ in range(100):
            s = pg.evaluate(STATE)
            if cond(s):
                return s
            pg.wait_for_timeout(100)
        return s
    pg = page_factory(1440, 900)
    pg.mouse.wheel(0, 3000)
    a = settle(lambda s: s['up'] and abs(s['top']) < 1)
    assert a['up'] and abs(a['top']) < 1, a                               # шапка сховалась — ланцюг біля краю екрана
    pg.mouse.wheel(0, 400)
    b = settle(lambda s: s['tx'] != a['tx'])
    assert b['tx'] != a['tx'], (a, b)                                    # траки зсунулись разом зі сторінкою
    pg.mouse.wheel(0, -300)
    c = settle(lambda s: not s['up'] and s['top'] > 30)
    assert not c['up'] and c['top'] > 30, c                              # шапка повернулась — ланцюг під нею


def test_reduced_motion_has_no_inertia(page_factory):
    pg = page_factory(1440, 900, reduced=True)
    pg.evaluate("scrollTo(0, 4000)")
    pg.wait_for_timeout(60)                                               # два кадри: без інерції ланцюг уже на місці
    first = pg.evaluate(STATE)['tx']
    pg.wait_for_timeout(500)
    assert pg.evaluate(STATE)['tx'] == first


@pytest.mark.parametrize('media', ['precision', 'print'])
def test_track_absent_in_graphite_and_print(page_factory, media):
    pg = page_factory(1440, 900)
    if media == 'precision':
        use_theme(pg, 'precision')
    else:
        pg.emulate_media(media='print')
    assert pg.evaluate("getComputedStyle(document.getElementById('track')).display") == 'none'


OIL_INK = """() => { const c = document.getElementById('trackOil'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++; return n }"""


def test_oil_drips_only_while_rolling_and_then_dries(page_factory):
    pg = page_factory(1440, 900)
    assert pg.evaluate(OIL_INK) == 0                                        # спокій — жодної краплі
    for _ in range(6):
        pg.mouse.wheel(0, 260)
        pg.wait_for_timeout(40)
    for _ in range(100):                                                    # крапля набрякає за кадрами, не за мс: стан, не 150 мс (до 10 с)
        ink = pg.evaluate(OIL_INK)
        if ink > 0:
            break
        pg.wait_for_timeout(100)
    assert ink > 0                                                          # ланцюг котиться — масло тече (крапля щойно набрякає: кілька пікселів)
    # краплі тануть, rAF засинає. Час танення рушій рахує кадрами з обмеженим кроком (PHYS.dtMax), тож на повільному
    # раннері воно довше за фіксовані 2,6 с: run 48875299689 (незмінений main b95ce665) — ще 2 пікселі. Чекаємо стану,
    # а не годинника, не довше 15 с: масло, що не висихає взагалі, так само падає (TimeoutError).
    pg.wait_for_function(f"() => ({OIL_INK})() === 0", polling=100, timeout=15000)


def test_no_oil_under_reduced_motion(page_factory):
    pg = page_factory(1440, 900, reduced=True)
    for _ in range(6):
        pg.mouse.wheel(0, 260)
        pg.wait_for_timeout(40)
    pg.wait_for_timeout(150)
    assert pg.evaluate(OIL_INK) == 0


FLING = """async () => {
  const t = document.getElementById('track'), tx = () => parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--tx') || '0'),
        sm = () => parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') || '0'), frame = () => new Promise(r => requestAnimationFrame(r));
  await frame(); await frame();
  let last = tx(), steps = [], smear = 0; const P = window.PBTPhysics.PHYS.pitch;
  scrollTo({top: scrollY + 6000, behavior: 'instant'});                    // кидок: 6000 px за кадр
  for (let i = 0; i < 90; i++) { await frame(); const x = tx(); steps.push(((x - last + 1.5 * P) % P) - P / 2); last = x; smear = Math.max(smear, sm()); }
  for (let i = 0; i < 200 && (n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') !== '0'; i++) await frame();
  return {maxStep: Math.max(...steps.map(Math.abs)), smear, rest: sm(), pitch: P}; }"""


def test_fling_never_strobes_the_chain(page_factory):
    """Аудит п.47: на кидку траки не стоять і не їдуть назад — крок текстури за кадр < 4 px (p/4), різкий шар змазаний;
    у спокої змаз зникає. Старий код: крок ≈ 465 px за перший кадр, зведений до ±8 px — випадковий напрям."""
    pg = page_factory(1440, 900)
    pg.evaluate("scrollTo(0, 2000)")
    pg.wait_for_timeout(1200)
    r = pg.evaluate(FLING)
    assert r['maxStep'] < r['pitch'] / 4, r
    assert r['smear'] > .5, r
    assert r['rest'] == 0, r


def _oklab(rgb):
    lin = lambda v: (v / 255) / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    a, bb = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def test_track_is_plainbud_gold_and_raw_steel_without_blue(page_factory):
    """Рішення власника 09.12.2026 (вечір): гусениця — кольору ПЛЕЙНБУДу. Пройдене — траки у золоті логотипа
    (#FDC501: OKLab тон ≈ 88°), попереду — сира сталь (хрома < 0,03). Жоден колір гусениці (без зірочки — її
    стереже test_sprocket) не лежить у синьому секторі 215…295°; лінія пройденого — саме #FDC501."""
    pg = page_factory(1440, 900, reduced=True)
    got = pg.evaluate(r"""(() => {
        const t = document.getElementById('track'), v = (sel, n) => getComputedStyle(t.querySelector(sel)).getPropertyValue(n).trim();
        const out = [];
        for (const el of [t, ...t.querySelectorAll('*')]) {
            if (el.closest('.track__sprocket')) continue;
            for (const ps of [null, '::before', '::after']) { const s = getComputedStyle(el, ps);
                for (const p of ['backgroundColor', 'backgroundImage', 'boxShadow', 'color'])
                    for (const m of (s[p] || '').matchAll(/rgba?\(([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)(?:[ ,/]+([\d.]+))?\)/g))
                        if ((m[4] === undefined ? 1 : +m[4]) >= .05) out.push([+m[1], +m[2], +m[3]]); } }
        return {all: out, gold: v('.track__gold', '--s2'), steel: v('.track__shoes', '--s2'),
                belt: (s => s.backgroundColor + ' ' + s.backgroundImage)(getComputedStyle(t.querySelector('.track__belt'), '::after'))};   // лінія пройденого — колір + scaleX (17.12), раніше градієнт
    })()""")
    assert len(got['all']) > 10, got
    blue = [c for c in got['all'] if _oklab(c)[1] >= 0.03 and 215 <= _oklab(c)[2] <= 295]
    assert blue == [], blue
    hexrgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    L, C, h = _oklab(hexrgb(got['gold']))
    assert got['gold'].upper() == '#FDC501' and C > .15 and 80 <= h <= 95, got['gold']
    assert _oklab(hexrgb(got['steel']))[1] < 0.03, got['steel']
    assert 'rgb(253, 197, 1)' in got['belt'], got['belt']


def test_frame_writes_stay_on_owners_and_progress_is_composited(page_factory):
    """Ціна кадру (docs/design/KINEMATICS.md, 17.12.2026): змінні кадру — на .track__belt/.track__sprocket, не на корені
    #track (інакше стиль усього піддерева перераховується щокадру); пройдене — трансформації без clip-path, і межа
    золота стоїть рівно на tp·W (геометрія не змінилася)."""
    pg = page_factory(1440, 900)
    pg.mouse.move(700, 450)
    for _ in range(8):
        pg.mouse.wheel(0, 300)
        pg.wait_for_timeout(60)
    pg.wait_for_timeout(900)
    got = pg.evaluate("""() => { const t = document.getElementById('track'), belt = t.querySelector('.track__belt'),
        win = t.querySelector('.track__goldwin'), gold = t.querySelector('.track__gold'), sp = t.querySelector('.track__sprocket');
        if (!win) return {own: [...t.style].filter(k => k.startsWith('--')), win: false};
        const own = [...t.style].filter(k => k.startsWith('--'));
        const tp = parseFloat(belt.style.getPropertyValue('--tp')), w = belt.getBoundingClientRect();
        return {own, tp, rot: sp.style.getPropertyValue('--rot'), clip: getComputedStyle(gold).clipPath,
                edge: win.getBoundingClientRect().right - w.left, width: w.width}; }""")
    assert got.get('win', True), got                                 # пройдене — вікно-трансформація (.track__goldwin)
    assert got['own'] == [], got                                     # корінь без змінних кадру
    assert got['clip'] == 'none' and got['rot'], got
    assert 0 < got['tp'] < 1 and abs(got['edge'] - got['tp'] * got['width']) <= 1.5, got   # межа золота = tp·W
