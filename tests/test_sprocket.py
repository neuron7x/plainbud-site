"""Зірочка гусениці (tools/sprocket.py): кінематика, відтворюваність, нерухоме світло, видимість, шари-зображення."""
import math
import re
from pathlib import Path
# Змінні кадру гусениці (17.12.2026) живуть на своїх власниках: --tx/--tp/--smear/--tw — .track__belt, --rot/--spin/--tp/--tw —
# .track__sprocket; запис на корінь #track інвалідував стиль усього піддерева на кожен кадр (docs/design/KINEMATICS.md).


import tools.sprocket as sp

ROOT = Path(__file__).resolve().parent.parent


def test_tooth_count_follows_track_kinematics():
    pitch = float(re.search(r'pitch:\s*([0-9.]+)', (ROOT / 'web/js/physics.js').read_text(encoding='utf-8')).group(1))
    turn = re.search(r'const TURN = (\d+) \* PHYS\.pitch', (ROOT / 'web/js/site.js').read_text(encoding='utf-8'))
    assert turn, 'оберт зірочки мусить бути N кроків траку (const TURN = N * PHYS.pitch)'
    assert sp.N == int(turn.group(1)) == 9               # кожен зуб — у свій проміжок траків
    # Ділильне коло (де пальці ланцюга лежать у гніздах) мусить бути на самій зірочці — між дном гнізд і вершинами
    # зубів. Інакше зуби котяться повільніше/швидше за ланцюг і око бачить ковзання («пливе»): так було з кроком 16 px.
    size = float(re.search(r'\.track__sprocket\{[^}]*width:(\d+)px', (ROOT / 'web/css/site.css').read_text(encoding='utf-8')).group(1))
    r_pitch = pitch / (2 * math.sin(math.pi / sp.N)) / size * 100
    assert sp.R_ROOT < r_pitch < sp.R_TIP, (r_pitch, sp.R_ROOT, sp.R_TIP)
    assert sp.tooth_path().count('A') == sp.N            # N гнізд під пальці


def test_markup_is_exactly_the_generator_output():
    html = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    block = re.search(r'<!-- sprocket:begin[^>]*-->(.*?)<!-- sprocket:end -->', html, re.S).group(1)
    layers = re.findall(r'<img[^>]*src="media/track/([a-z-]+\.svg)\?v=[0-9a-f]{12}"', block)
    assert len(set(layers)) == 5 and '<mask' not in block, layers                    # геометрія й матеріал — у шарах-зображеннях, не в critical
    assert block == sp.svg()
    for name, content in sp.files().items():                # шари на диску — саме те, що пише генератор
        assert (ROOT / 'web' / sp.DIR / name).read_text(encoding='utf-8') == content, name
        assert sp.href(name, content) in block or name not in block, name


def test_every_layer_is_served_as_svg_and_painted(page_factory):
    """Каркас посилається на шари-зображення: кожен має віддаватися 200 як image/svg+xml, інакше зірочка зникне мовчки."""
    page = page_factory(reduced=True)
    got = page.evaluate("""(async () => {
        const hrefs = [...new Set([...document.querySelectorAll('.track__sprocket img')].map(i => i.getAttribute('src')))];
        return Promise.all(hrefs.map(async h => { const r = await fetch(h); return [h, r.status, r.headers.get('content-type')]; }));
    })()""")
    assert len(got) == 5, got
    assert all(st == 200 and ct.startswith('image/svg+xml') for _, st, ct in got), got


def test_only_teeth_rotate_light_and_round_parts_stay_still(page_factory):
    page = page_factory(reduced=True)
    got = page.evaluate("""(() => {
        document.querySelector('.track__sprocket').style.setProperty('--rot', '33deg');
        const sp = document.querySelector('.track__sprocket'), tr = e => getComputedStyle(e).transform;
        return { svg: tr(sp), rot: [...sp.querySelectorAll('.rot')].map(tr),
                 still: [...sp.querySelectorAll('.spr-blur, .spr-body, .spr-hub')].map(tr) };
    })()""")
    assert re.fullmatch(r'matrix\(1, 0, 0, 1, [-\d.]+, [-\d.]+\)', got['svg']), got                 # каркас лише їде (без повороту)
    assert len(got['rot']) == 2 and all(t != 'none' for t in got['rot']) and len(got['still']) == 3, got
    assert all(t == 'none' for t in got['still']), got


def test_sprocket_is_whole_inside_the_viewport_at_the_top(page_factory):
    page = page_factory(reduced=True)
    box = page.evaluate("(() => { const r = document.querySelector('.track__sprocket').getBoundingClientRect(); return [r.top, r.height] })()")
    assert box[0] >= 0 and box[1] >= 28, box


def test_sprocket_is_steel_with_bronze_hub_and_no_blue():
    """Рішення власника 09.12.2026: без синього світіння; увечері того ж дня — «сталева, бронзова, реалістична».
    Кожен колір зірочки (каркас у сторінці й усі шари-зображення) — або сіра сталь (хрома OKLab < 0,03), або тепла
    бронза/латунь/золото гусениці (хрома ≥ 0,03, тон 55…100°). Синій сектор (215…295°) — ніде. Бронза справді присутня."""
    layers = sorted((ROOT / 'web/media/track').glob('spr-*.svg'))
    assert len(layers) == 5, layers                          # перевіряємо те, що віддається, а не лише генератор
    html = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    block = re.search(r'<!-- sprocket:begin[^>]*-->(.*?)<!-- sprocket:end -->', html, re.S).group(1)
    colours = re.findall(r'#[0-9A-Fa-f]{6}\b', block + ''.join(p.read_text(encoding='utf-8') for p in layers))
    assert len(colours) > 20, colours

    def chroma(c):
        r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
        lin = lambda v: (v / 255) / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4
        r, g, b = lin(r), lin(g), lin(b)
        l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
        m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
        s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
        a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
        bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
        return (a * a + bb * bb) ** .5, math.degrees(math.atan2(bb, a)) % 360

    warm = [c for c in colours if chroma(c)[0] >= 0.03 and 55 <= chroma(c)[1] <= 100]
    other = [c for c in colours if chroma(c)[0] >= 0.03 and not 55 <= chroma(c)[1] <= 100]
    assert other == [], other
    assert len(set(warm)) >= 5, colours                  # кришка-бронза, побіжалість, латунна маслянка, рефлекс золота
    assert chroma('#3A7BD5')[0] >= 0.03 and not 55 <= chroma('#3A7BD5')[1] <= 100   # контроль: синій справді впіймався б



def test_teeth_mesh_with_the_track_and_rotation_is_a_compositor_transform(page_factory):
    """Власник 10.12 (iPhone XR, двічі): «пливе, а не крутиться — має крутитись як шестерні в коробці передач».
    Кочення без ковзання: верхні зуби зірочки в ланцюгу, тож за будь-який відрізок прокрутки зміщення зуба на ділильному
    колі (центр + R·Δθ) дорівнює зміщенню ланцюга. Перевіряється сумою покадрових зміщень за плавну прокрутку й інерційний
    доїзд; R = 9·крок/2π. Обертаються цілі зображення transform-ом (шар GPU), без масок і фільтрів."""
    pg = page_factory(1440, 900)
    pg.evaluate("scrollTo(0, 1500)")
    pg.wait_for_timeout(1500)
    got = pg.evaluate("""async () => {
        const t = document.getElementById('track'), f = () => new Promise(r => requestAnimationFrame(r)), P = window.PBTPhysics.PHYS.pitch;
        const v = n => parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))(n)), tw = t.clientWidth, R = 9 * P / (2 * Math.PI);
        const wrap = (d, m) => ((d % m) + 1.5 * m) % m - m / 2;
        let tx = v('--tx'), rot = v('--rot'), tp = v('--tp'), chain = 0, centre = 0, turn = 0;
        const sample = () => { const x = v('--tx'), r = v('--rot'), p = v('--tp');
          chain += wrap(x - tx, P); turn += wrap(r - rot, 360); centre += (p - tp) * tw; tx = x; rot = r; tp = p; };
        // повільно (2 px на кадр): траки не змазані — видно зачеплення. Скільки кадрів — за станом, а не за годинником: щонайменше
        // 120, далі доки ланцюг не пройде 80 px (до 600 кадрів). CI 12.12 (прогін 48970808126): за 120 кадрів під навантаженням
        // ланцюг пройшов лише 44 px — зуб і ланцюг збіглись до 0,03 px, але перевірка «справді котилося» (> 60) не пройшла.
        for (let i = 0; i < 600 && (i < 120 || Math.abs(chain) <= 80); i++) { scrollBy(0, 2); await f(); sample(); }
        for (let i = 0; i < 300 && (n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') !== '0'; i++) { await f(); sample(); }
        for (let i = 0; i < 60; i++) { await f(); sample(); }
        const sp = t.querySelector('.track__sprocket');
        return { chain, centre, tooth: centre + R * turn * Math.PI / 180, turn,
                 masks: sp.querySelectorAll('mask, svg, [mask], [filter]').length, filter: getComputedStyle(sp).filter,
                 tags: [...sp.querySelectorAll('.rot')].map(e => e.tagName) }; }""")
    assert got['masks'] == 0 and got['filter'] == 'none' and got['tags'] == ['IMG', 'IMG'], got
    assert abs(got['chain']) > 60 and abs(got['turn']) > 90, got              # справді котилося
    assert abs(got['tooth'] - got['chain']) <= .03 * abs(got['chain']), got    # без ковзання: ≤ 3 % шляху ланцюга


def test_sprocket_spins_with_the_real_chain_on_a_fast_scroll(page_factory):
    """Власник 11.12: «шестерня не дуже крутиться». На швидкій прокрутці зірочка крутиться від справжнього ходу ланцюга
    на межі 15°/кадр (менше половини кроку зубів 20° — без «колеса воза»), а понад неї зуби розмиваються в кільце
    (--spin → нерухомий шар spr-blur), як у справжньої шестерні; у спокої змаз зникає."""
    pg = page_factory(390, 844, mobile=True)
    pg.evaluate("scrollTo(0, 1500)")
    pg.wait_for_timeout(1500)
    got = pg.evaluate("""async () => {
        const t = document.getElementById('track'), f = () => new Promise(r => requestAnimationFrame(r));
        const v = n => parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))(n) || '0'), wrap = (d, m) => ((d % m) + 1.5 * m) % m - m / 2;
        /* межа рушія — 15° на кадр 16,7 мс і масштабується тривалістю кадру: lim = 15·min(dt, dtMax)/16,7 (site.js, roll).
           Пропущений кадр на завантаженому раннері (dt = 33,3 мс) дає чесний крок 29,9° — CI 48863435463 упав саме так.
           Тому крок міряємо в частках межі для фактичного кадру; зірочка оновлюється до або після цього зворотного
           виклику, тож беремо довший із двох сусідніх інтервалів. Для звичайного кадру межа та сама, що й була: 15,5°. */
        const dtMax = window.PBTPhysics.PHYS.dtMax;
        /* база: два кадри розгону дають і тривалість попереднього кадру (gap), і кут, знятий на тому самому кадрі, з якого
           починається відлік (at) — перший крок порівнюється зі справжнім інтервалом, а не з припущеними 16,7 мс */
        const t0 = await f(), start = await f();
        let at = start, gap = start - t0, rot = v('--rot'), turn = 0, maxStep = 0, fast = 0, blur = 0;
        for (let i = 0; i < 40; i++) { scrollTo({top: scrollY + 60, behavior: 'instant'}); const now = await f(), dt = now - at, r = v('--rot'), d = wrap(r - rot, 360);
          const lim = 15 * Math.min(Math.max(dt, gap, 16.7), dtMax) / 16.7;
          turn += d; rot = r; at = now; gap = dt; maxStep = Math.max(maxStep, Math.abs(d) / lim * 15); if (Math.abs(d) >= 12) fast++; blur = Math.max(blur, v('--spin')); }
        for (let i = 0; i < 200 && ((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') !== '0'); i++) await f();
        for (let i = 0; i < 30; i++) await f();
        const bl = t.querySelector('.spr-blur');
        return { turn, maxStep, fast, blur, rest: v('--spin'), blurOpacity: bl ? getComputedStyle(bl).opacity : 'absent' }; }""")
    assert got['turn'] < 0, got                                              # униз — проти годинникової (верх іде з ланцюгом)
    assert got['maxStep'] <= 15.5 and got['fast'] >= 25, got                 # крутиться на межі, без «колеса воза»
    assert got['blur'] >= .5 and got['rest'] == 0 and got['blurOpacity'] == '0', got


def test_sprocket_rest_frame_depends_on_scroll_not_on_history(page_factory):
    """Власник 11.12: «більш детерміновано надійний». Кут спокою — функція прокрутки: після повільного шляху й після
    кидка (де межа 15°/кадр недокручує) та сама позиція дає той самий кадр з точністю до симетрії обертових шарів
    (120°: 9 зубів, 3 стики), а докрутка після кидка коротка (≤ 10 кадрів)."""
    pg = page_factory(390, 844, mobile=True)
    got = pg.evaluate("""async () => {
        const t = document.getElementById('track'), f = () => new Promise(r => requestAnimationFrame(r));
        const rest = async () => { for (let i = 0; i < 400 && ((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') !== '0' || (n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--spin') !== '0'); i++) await f();
          for (let i = 0; i < 20; i++) await f(); return parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--rot')); };
        scrollTo({top: 1200, behavior: 'instant'}); const a = await rest();
        for (let i = 0; i < 40; i++) { scrollTo({top: scrollY + 70, behavior: 'instant'}); await f(); }   // кидок
        let tail = 0; for (let i = 0; i < 400 && (n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--smear') !== '0'; i++) await f();
        for (let r = parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--rot')), i = 0; i < 200; i++) { await f(); const n = parseFloat((n => t.querySelector(['--rot', '--spin'].includes(n) ? '.track__sprocket' : '.track__belt').style.getPropertyValue(n))('--rot')); if (n !== r) tail = i + 1; r = n; }
        for (let i = 0; i < 30; i++) { scrollTo({top: scrollY - 50, behavior: 'instant'}); await f(); }
        scrollTo({top: 1200, behavior: 'instant'}); const b = await rest();
        return { a, b, tail }; }""")
    d = (got['b'] - got['a'] + 60) % 120 - 60
    assert abs(d) < .1, got
    assert got['tail'] <= 10, got
