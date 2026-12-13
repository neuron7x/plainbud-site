"""Логістичні ядра карти для сервера й CRM: осі й державна плата, відсів мостів — порт web/js/karta-axles.mjs і
web/js/karta-bridge.mjs один в один (ті самі формули в тому самому порядку). Обидві реалізації тримає один набір
золотих векторів tests/contracts/logistics_vectors.json: JS і Python мусять дати на ньому той самий результат —
розбіжність червонить обидва тести (tests/logistics_parity.test.cjs, tests/test_logistics_parity.py).

Навіщо дві мови: карта рахує в браузері (миттєво, без сервера), а CRM і серверний API — тут, без Node.
Джерела норм — у шапці web/js/karta-axles.mjs; межа застосовності відсіву мостів — у шапці web/js/karta-bridge.mjs.
Без мережі, без стану, детерміновано: та сама вхідна схема → той самий результат."""
from __future__ import annotations

import math
import re

SOURCE = {'axles': 'ПДР п. 22.5 (ред. на 04.11.2026)', 'fee': 'постанова КМУ № 879, п. 30–31 (ставки ред. 21.07.2023)'}
GROUP_GAP_M = 2.5
FEE_MASS = ((44, 0.2), (52, 0.4), (60, 0.54))
FEE_AXLE = ((5, 0.1), (10, 0.2), (20, 0.54))
FEE_DIM = 0.06
SPANS = (5, 10, 15, 20, 25, 30, 40, 50, 60)


def js_round(x):
    """Math.round JavaScript: половина — вгору (до +∞), не банківське округлення Python."""
    return math.floor(x + 0.5)


def js_num(v):
    """String(number) JavaScript для звичайного діапазону: 20 → '20', 11.5 → '11.5'."""
    if v == int(v) and abs(v) < 1e21:
        return str(int(v))
    return repr(float(v))


def _n(v):
    return js_num(js_round(v * 100) / 100).replace('.', ',')


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def group_limit(g, road):
    """Межа групи осей, т, або None — таблиця для такої групи норми не визначає."""
    s = road == 'state'
    if g['count'] == 1:
        return 11.5 if s else 7
    if g['count'] == 2:
        d = g['gaps'][0]
        if d < 1:
            return 11.5 if s else 7
        if d <= 1.3:
            return 16 if s else 10
        if d <= 1.8:
            return (19 if s else 11.5) if g['twin'] and g['eachMax'] <= 9.5 else (18 if s else 10.5)
        if d <= GROUP_GAP_M:
            return (20 if s else 11.5) if g['trailer'] else None
        return None
    if g['count'] == 3:
        d = max(g['gaps'])
        if d <= 1.3:
            return 21 if s else 13
        if d <= 1.4:
            return 24 if s else 14
        return None
    return None


def gross_limit(tractor_axles, trailer_axles, road):
    """Межа загальної маси, т (ПДР 22.5б), або None — 5+ осей без напівпричепа таблиця не нормує."""
    if trailer_axles == 0:
        rigid = {2: (18, 14), 3: (25, 21), 4: (32, 24)}.get(tractor_axles)
        return (rigid[0] if road == 'state' else rigid[1]) if rigid else None
    if road == 'local':
        return 24
    if tractor_axles == 2 and trailer_axles == 2:
        return 36
    return 40


def groups(axles, gaps):
    """Розбити осі на групи за відстанню ≤ 2,5 м; група не переходить з тягача на напівпричіп. ValueError — вхід не узгоджений
    (ті самі тексти, що RangeError у JS)."""
    if not isinstance(axles, list) or len(axles) < 2 or not isinstance(gaps, list) or len(gaps) != len(axles) - 1:
        raise ValueError('осі й відстані не узгоджені')
    for a in axles:
        t = a.get('t') if isinstance(a, dict) else None
        if not (_is_num(t) and 0 < t <= 60):
            raise ValueError('навантаження осі — число від 0 до 60 т')
    for d in gaps:
        if not (_is_num(d) and 0 < d <= 20):
            raise ValueError('відстань між осями — число від 0 до 20 м')
    out, cur = [], {'axles': [axles[0]], 'gaps': []}
    for i in range(1, len(axles)):
        same = gaps[i - 1] <= GROUP_GAP_M and bool(axles[i].get('trailer')) == bool(axles[i - 1].get('trailer'))
        if same:
            cur['axles'].append(axles[i]); cur['gaps'].append(gaps[i - 1])
        else:
            out.append(cur); cur = {'axles': [axles[i]], 'gaps': []}
    out.append(cur)
    res = []
    for g in out:
        load = 0
        for a in g['axles']:
            load += a['t']
        res.append({'count': len(g['axles']), 'gaps': g['gaps'], 'load': js_round(load * 1e6) / 1e6,   # = karta-axles.mjs (1e-6 т)
                    'twin': all(bool(a.get('twin')) for a in g['axles']),
                    'trailer': all(bool(a.get('trailer')) for a in g['axles']),
                    'eachMax': max(a['t'] for a in g['axles'])})
    return res


def check(truck, road='state'):
    """Перевірка автопоїзда й ставка плати за 1 км доріг державного значення (те саме, що check() у karta-axles.mjs)."""
    gs = groups(truck.get('axles'), truck.get('gaps'))
    axles = truck['axles']
    tractor = sum(1 for a in axles if not a.get('trailer'))
    trailer = len(axles) - tractor
    total = 0
    for a in axles:
        total += a['t']
    mass = js_round(total * 1000) / 1000
    gl = gross_limit(tractor, trailer, road)
    rows = []
    for g in gs:
        limit = group_limit(g, road)
        rows.append({**g, 'limit': limit, 'overPct': None if limit is None else max(0, (g['load'] / limit - 1) * 100)})
    h = 4 if truck.get('h') is None else truck['h']
    w = 2.55 if truck.get('w') is None else truck['w']
    length = 16.5 if truck.get('l') is None else truck['l']
    over_dims = [name for name, over in (('висота', h > 4), ('ширина', w > 2.6), ('довжина', length > 18.75)) if over]
    undefined_norm = gl is None or any(r['limit'] is None for r in rows)
    permit = (gl is not None and mass > gl) or any((r['overPct'] or 0) > 0 for r in rows) or len(over_dims) > 0 or undefined_norm
    fee = 0
    unknown = []
    if mass > 40:
        band = next((b for b in FEE_MASS if mass <= b[0]), None)
        if band:
            fee += band[1]
        else:
            unknown.append('маса понад 60 т: ставку «за кожні наступні 10 т» розраховує орган — у карті не вгадуємо')
    for r in rows:
        if not r['overPct']:
            continue
        band = next((b for b in FEE_AXLE if r['overPct'] <= b[0] + 1e-9), None)
        if band:
            fee += band[1] * (2 if r['count'] == 3 and not r['twin'] else 1)
        else:
            unknown.append('перевантаження осі понад 20 %: ставку «за кожні наступні 5 %» розраховує орган — у карті не вгадуємо')
    fee += FEE_DIM * len(over_dims)
    if undefined_norm:
        unknown.append('схему осей таблиця ПДР не нормує — межу й плату визначає орган під час погодження')
    note = ('; '.join(dict.fromkeys(unknown)) if unknown
            else 'державна плата за 1 км доріг державного значення; гривні — за курсом НБУ на день розрахунку (№ 879 п. 27)')
    return {'mass': mass, 'grossLimit': gl, 'groups': rows, 'overDims': over_dims, 'permit': permit, 'undefinedNorm': undefined_norm,
            'feePerKm': None if unknown else js_round(fee * 1000) / 1000, 'feeNote': note}


def fee_uah(fee_per_km, state_km, eur_rate):
    """Плата за маршрут, грн: ставка × км державними × курс євро НБУ; None — ставку не визначено або вхід хибний."""
    if fee_per_km is None or not (_is_num(state_km) and state_km >= 0) or not (_is_num(eur_rate) and eur_rate > 0):
        return None
    return js_round(fee_per_km * state_km * eur_rate * 100) / 100


def describe_group(g):
    kind = {1: 'одинарна вісь', 2: 'здвоєні осі', 3: 'строєні осі'}.get(g['count'], f"{g['count']} осі поспіль")
    tail = ' — норма не визначена' if g['limit'] is None else (
        f" з {_n(g['limit'])} т" + (f", перевищення {_n(g['overPct'])} %" if g['overPct'] > 0 else ''))
    return f"{kind}: {_n(g['load'])} т{tail}"


def positions(gaps):
    out = [0]
    for g in gaps:
        out.append(out[-1] + g)
    return out


def _moment_at(loads, pos, span, c, x):
    m = 0
    for i in range(len(loads)):
        a = pos[i] - pos[c] + x
        if a < 0 or a > span:
            continue
        m += loads[i] * (a * (span - x) / span if a <= x else x * (span - a) / span)
    return m


def envelope(loads, pos, span):
    """Точний максимум моменту й поперечної сили від рухомих сил на однопрогінній балці (алгоритм — у karta-bridge.mjs)."""
    if not (_is_num(span) and span > 0) or len(loads) != len(pos) or not loads:
        raise ValueError('прогін і осі не узгоджені')
    M = V = 0
    n = len(loads)
    for c in range(n):
        xs = [0, span]
        for i in range(n):
            for b in (pos[c] - pos[i], span + pos[c] - pos[i]):
                if 0 < b < span:
                    xs.append(b)
        xs.sort()
        for k in range(len(xs)):
            m = _moment_at(loads, pos, span, c, xs[k])
            if m > M:
                M = m
            if k + 1 == len(xs) or xs[k + 1] - xs[k] <= 0:
                continue
            mid = (xs[k] + xs[k + 1]) / 2
            sl = dl = sr = er = 0
            for i in range(n):
                d = pos[i] - pos[c]
                a = d + mid
                if a < 0 or a > span:
                    continue
                if d <= 0:
                    sl += loads[i]; dl += loads[i] * d
                else:
                    sr += loads[i]; er += loads[i] * (span - d)
            top = (sl * span - dl + er) / (2 * (sl + sr))
            if xs[k] < top < xs[k + 1]:
                v = _moment_at(loads, pos, span, c, top)
                if v > M:
                    M = v
    for j in range(n):
        for direction in (1, -1):
            v = 0
            for i in range(n):
                a = direction * (pos[i] - pos[j])
                if 0 <= a <= span:
                    v += loads[i] * (span - a) / span
            if v > V:
                V = v
    return {'M': M, 'V': V}


def compare(actual, reference, spans=SPANS):
    pa, pr = positions(actual['gaps']), positions(reference['gaps'])
    rows = []
    for L in spans:
        a, r = envelope(actual['loads'], pa, L), envelope(reference['loads'], pr, L)
        rows.append({'span': L, 'm': a['M'] / r['M'], 'v': a['V'] / r['V']})
    worst = max(x for row in rows for x in (row['m'], row['v']))
    return {'rows': rows, 'worst': js_round(worst * 1000) / 1000, 'worse': worst > 1 + 1e-9}


# ── Теги дороги OSM і лист маршруту: порт web/js/karta-road.mjs (describe, number) і web/js/karta-sheet.mjs ──
SURFACE = {
    'asphalt': 'асфальт', 'concrete': 'бетон', 'concrete:plates': 'бетонні плити', 'concrete:lanes': 'бетонні колії',
    'paving_stones': 'бруківка (плитка)', 'sett': 'бруківка', 'cobblestone': 'бруківка', 'unhewn_cobblestone': 'бруківка (необтесана)',
    'paved': 'тверде покриття', 'compacted': 'ущільнений щебінь', 'fine_gravel': 'дрібний щебінь', 'gravel': 'щебінь',
    'pebblestone': 'галька', 'unpaved': 'без твердого покриття', 'ground': 'ґрунт', 'dirt': 'ґрунт', 'earth': 'ґрунт', 'mud': 'багнюка',
    'sand': 'пісок', 'grass': 'трава', 'wood': 'дерево', 'metal': 'метал', 'rock': 'скеля',
}
SMOOTHNESS = {
    'excellent': 'відмінний', 'good': 'добрий', 'intermediate': 'задовільний', 'bad': 'поганий', 'very_bad': 'дуже поганий',
    'horrible': 'жахливий (лише позашляховики)', 'very_horrible': 'дуже жахливий (лише трактори)', 'impassable': 'непроїзний',
}
TRACKTYPE = {'grade1': 'тверде', 'grade2': 'переважно тверде (щебінь)', 'grade3': 'змішане', 'grade4': 'переважно ґрунт',
             'grade5': 'ґрунт або трава'}
LIMIT = (('maxweight', 't', 'маса', 'т'), ('maxaxleload', None, 'навантаження на вісь', 'т'), ('maxheight', 'h', 'висота', 'м'),
         ('maxwidth', 'w', 'ширина', 'м'), ('maxlength', 'l', 'довжина', 'м'))
SANE = {'maxweight': (1, 200), 'maxaxleload': (1, 30), 'maxheight': (1.5, 8), 'maxwidth': (1.5, 8), 'maxlength': (3, 40)}
HGV_OPEN = {'yes', 'designated', 'permissive'}
_NUM = re.compile(r'\s*([0-9]+(?:[.,][0-9]+)?)\s*(t|т|m|м)?\s*', re.I)     # JS \d — лише ASCII-цифри; fullmatch = ^…$ JS
_UNIT = {'t': 'т', 'т': 'т', 'm': 'м', 'м': 'м'}
_STATE, _LOCAL = re.compile(r'[МНРТ]-'), re.compile(r'[ОС]-')
LOCAL_T = 24


def _c(v):
    return js_num(v).replace('.', ',', 1)


def number(text, unit=None):
    """Число з тега обмеження (т / м або без одиниці); фути, «default», чужа одиниця → None."""
    m = _NUM.fullmatch('' if text is None else str(text))
    if not m or (unit and m.group(2) and _UNIT[m.group(2).lower()] != unit):
        return None
    return float(m.group(1).replace(',', '.'))


def describe(osm, dims=None, engine=None):
    """Рядки панелі й застереження для тегів лінії OSM і габаритів автопоїзда (describe у karta-road.mjs)."""
    dims = dims or {}
    rows, warnings = [], []
    known = osm if isinstance(osm, dict) else {}
    if known is not osm and not engine:
        return {'rows': rows, 'warnings': warnings}

    def tag(k):
        v = known.get(k)
        return v.strip() if isinstance(v, str) and v.strip() else None
    surface, smooth, track = tag('surface'), tag('smoothness'), tag('tracktype')
    if surface:
        rows.append(['Покриття (OSM)', SURFACE.get(surface) or surface])
    elif engine and not track:
        rows.append(['Покриття', 'в OSM не записано' + (f"; оцінка рушія: {engine['surface']}" if engine.get('surface') else '')])
    if smooth:
        rows.append(['Стан покриття', SMOOTHNESS.get(smooth) or smooth])
    if track and not surface:
        rows.append(['Тип ґрунтівки', TRACKTYPE.get(track) or track])
    if tag('lanes'):
        rows.append(['Смуг', tag('lanes')])
    if tag('width'):
        w = number(tag('width'), 'м')
        rows.append(['Ширина проїзної частини', f'{_c(w)} м' if w is not None else tag('width')])
    if tag('maxspeed'):
        rows.append(['Обмеження швидкості', f"{tag('maxspeed')} км/год" if re.fullmatch(r'[0-9]+', tag('maxspeed')) else tag('maxspeed')])

    def on(k):
        return tag(k) and tag(k) != 'no'
    works = [name for name, flag in (('міст', on('bridge')), ('тунель', on('tunnel')), ('брід', on('ford')), ('платна дорога', on('toll'))) if flag]
    if works:
        rows.append(['Споруди', ', '.join(works)])
    elif engine and engine.get('structure'):
        rows.append(['Споруди', engine['structure']])
    truck = {'h': 4, 'w': 2.55, 'l': 16.5, 't': 40, **dims}
    for key, dim, label, unit in LIMIT:
        raw = tag(key)
        if not raw:
            continue
        lim = number(raw, unit)
        lo, hi = SANE[key]
        if lim is None or lim > hi:
            warnings.append({'key': 'unparsed', 'text': f'Обмеження «{label}» записано як «{raw}» — перевірте на місці.'})
            continue
        rows.append([f'Обмеження: {label}', f'{_c(lim)} {unit}'])
        if lim < lo:
            warnings.append({'key': 'unparsed', 'text': f'Обмеження «{label}» {_c(lim)} {unit} — незвично мале значення: перевірте на місці.'})
        have = truck.get(dim) if dim else None
        if dim and _is_num(have) and have > lim:                          # габарити — числа (API їх перевіряє); null/немає — не порівнюємо
            warnings.append({'key': 'over', 'text': f'Автопоїзд не проходить: {label} {_c(have)} {unit} понад {_c(lim)} {unit} на цій дорозі.'})
        elif not dim:
            warnings.append({'key': 'axle', 'text': f'Навантаження на вісь обмежено {_c(lim)} т: звірте зі схемою осей автопоїзда.'})
    hgv = tag('hgv')
    if hgv == 'no':
        warnings.append({'key': 'over', 'text': 'Вантажним рух заборонено (hgv=no).'})
    elif hgv == 'destination':
        warnings.append({'key': 'local', 'text': 'Вантажним — лише під’їзд до місця призначення.'})
    elif hgv == 'delivery':
        warnings.append({'key': 'local', 'text': 'Вантажним — лише для завантаження чи розвантаження на цій дорозі.'})
    elif hgv and hgv not in HGV_OPEN:
        warnings.append({'key': 'local', 'text': f'Доступ вантажним обмежено: hgv={hgv} — уточніть дозвіл.'})
    return {'rows': rows, 'warnings': warnings}


def road_kind(ref):
    first = ('' if ref is None else str(ref)).split(';')[0].strip()
    return 'state' if _STATE.match(first) else 'local' if _LOCAL.match(first) else 'unknown'


def _r1(v):
    return js_round(v * 10) / 10


def _num0(v):
    return v if _is_num(v) else 0                                        # Number(x) || 0 для даних server/geo.py: sheet


def summarize(sheet, dims=None):
    """Зведення листа маршруту: км за типом дороги, без даних OSM, застереження з кілометром (summarize у karta-sheet.mjs)."""
    dims = dims or {}
    if not isinstance(sheet, dict) or not isinstance(sheet.get('runs'), list):
        return None
    kinds, issues, no_data = {'state': 0, 'local': 0, 'unknown': 0}, [], 0
    for run in sheet['runs']:
        length = _num0(run.get('km'))
        osm = run.get('osm') if isinstance(run.get('osm'), dict) else None
        kinds[road_kind(osm.get('ref') if osm else None)] += length
        if not osm:
            no_data += length
            continue
        for w in describe(osm, dims)['warnings']:
            issues.append({'at': _r1(_num0(run.get('from_km'))), 'key': w['key'], 'text': w['text']})
    t = 40 if dims.get('t') is None else dims['t']
    head = []
    if t > LOCAL_T and kinds['local'] > 0:
        head.append({'at': 0, 'key': 'over', 'text': f"{_c(_r1(kinds['local']))} км місцевими дорогами: там межа {LOCAL_T} т, "
                                                     f"а маса {_c(t)} т — потрібен дозвіл або інший шлях."})
    if t > LOCAL_T and kinds['unknown'] > 0:    # = karta-sheet.mjs (аудит 13.12, M2): дорога без номера може бути місцевою
        head.append({'at': 0, 'key': 'local', 'text': f"{_c(_r1(kinds['unknown']))} км доріг без номера в OSM: тип невідомий, "
                                                      f"а на місцевих межа {LOCAL_T} т при масі {_c(t)} т — перевірте ці ділянки."})
    issues[:0] = head
    return {'km': _r1(_num0(sheet.get('km'))), 'complete': sheet.get('complete') is not False,
            'kinds': {k: _r1(v) for k, v in kinds.items()}, 'noData': _r1(no_data), 'issues': issues}
