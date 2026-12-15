"""POST /api/v1/logistics/assess — оцінка перевезення автопоїздом для CRM (контракт docs/geo/CRM_LOGISTICS_API.md).

Сервер-сервер: тіло підписане HMAC-SHA256 спільним секретом (як заявки сайт → CRM, тільки в інший бік). Секрет не задано —
кінцевої точки немає (404): нічого не відкривається випадково. Відповідь — лише обчислення з відкритих даних (маршрут, лист
доріг, осі, ставка плати); стану не змінює, тож повтор того самого тіла дає той самий результат (за тих самих геоданих).

Тут лише склад відповіді й перевірка входу; HTTP-бар'єри (розмір, медіатип, підпис, квоти) — у server/app.py,
обчислення — у server/logistics.py (порт ядер карти, паритет з JS — tests/test_logistics_parity.py)."""
from __future__ import annotations

import hashlib
import hmac
import math

try:
    from . import logistics as L
except ImportError:                                     # server/app.py, завантажений за шляхом: сусід — теж за шляхом
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    _spec = spec_from_file_location('_pbt_logistics', Path(__file__).with_name('logistics.py'))
    if _spec is None or _spec.loader is None:
        raise ImportError('Cannot load the installed logistics') from None
    L = module_from_spec(_spec)
    _spec.loader.exec_module(L)

CONTRACT = 'logistics/v1'
MODEL_SPEED_KMH = 40   # швидкість моделі власника (docs/geo/SPEC.md): час трала = км ÷ ця швидкість, без зупинок
PATH = '/api/v1/logistics/assess'
SIGNATURE_HEADER = 'X-PBT-Signature'
MAX_BODY = 16 * 1024
PLACE_MAX = 160
REGION_MAX = 80
EUR_RATE = (1.0, 1000.0)
DIMS = {'h': (2.0, 6.0), 'w': (2.0, 6.0), 'l': (6.0, 30.0)}       # ті самі межі, що server/geo.py: TRUCK_LIMITS
MAX_AXLES = 16


class Refused(ValueError):
    """Вхід не прийнято: (код HTTP, error, detail[, extra]) — detail людською мовою для логіста в CRM;
    extra — додаткові поля відповіді (напр. ambiguous_place → candidates)."""

    def __init__(self, code, error, detail, extra=None):
        super().__init__(detail)
        self.code, self.error, self.detail, self.extra = code, error, detail, extra or {}


def signed(body: bytes, presented: str | None, secret: str) -> bool:
    """Підпис — шістнадцятковий HMAC-SHA256 тіла. Порожній секрет чи відсутній підпис — ні (fail-closed)."""
    if not secret or not presented:
        return False
    wanted = hmac.new(secret.encode('utf-8'), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(presented.strip().lower().encode('ascii', 'replace'), wanted.encode('ascii'))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _region(p, geo):
    """Область точки за межами OSM (admin.json) — розрізняє омоніми («с. Миколаївка», 15.12, CRM T10); без шару меж
    або поза межами — null, ніколи не вгадане. Рядок ≤ REGION_MAX."""
    try:
        unit = (geo.admin_at(p) or {}).get('oblast')
    except (OSError, ValueError, KeyError):
        return None
    name = unit and unit.get('name')
    return name[:REGION_MAX] if isinstance(name, str) and name else None


def _point(v, name, geo):
    """{'lat', 'lon'} або {'place': 'назва'} → ((lat, lon), як зрозуміли). Назва — перший збіг довідника населених пунктів;
    у відповіді сказано, який саме, щоб людина в CRM бачила, що порахували."""
    if not isinstance(v, dict):
        raise Refused(422, name, f'{name}: потрібні lat і lon або place')
    if set(v) == {'lat', 'lon'} and _num(v['lat']) and _num(v['lon']):
        try:
            p = geo.point(f"{v['lat']},{v['lon']}")
        except geo.BadRequest:
            raise Refused(422, name, f'{name}: точка поза Україною') from None
        return p, {'lat': p[0], 'lon': p[1], 'region': _region(p, geo)}
    if set(v) <= {'place', 'region'} and isinstance(v.get('place'), str) and v['place'].strip():
        if len(v['place']) > PLACE_MAX:
            raise Refused(422, name, f'{name}: назва довша за {PLACE_MAX} символів')
        want = v.get('region')
        if want is not None and not (isinstance(want, str) and 0 < len(want) <= REGION_MAX):
            raise Refused(422, name, f'{name}.region: назва області, рядок до {REGION_MAX} символів')
        try:
            hits = geo.search(v['place'], limit=10)         # Д6: кандидати з областями, не мовчазний перший збіг
        except geo.BadRequest:
            raise Refused(422, name, f'{name}: назва від 2 до 60 символів') from None
        if not hits:
            raise Refused(422, f'{name}_not_found', f"{name}: населений пункт «{v['place'].strip()}» не знайдено")
        cand = [{'place': h['name'], 'kind': h['kind'], 'region': _region((h['lat'], h['lon']), geo), '_h': h} for h in hits]
        if want is not None:
            fold = want.strip().casefold()
            cand = [c for c in cand if c['region'] and fold in c['region'].casefold()]
            if not cand:
                raise Refused(422, f'{name}_not_found', f"{name}: «{v['place'].strip()}» в області «{want.strip()}» не знайдено")
        elif len({c['region'] for c in cand}) > 1:          # тезки в різних областях і область не задано → не вгадуємо
            raise Refused(422, 'ambiguous_place',
                          f"{name}: «{v['place'].strip()}» є в кількох областях — задайте {name}.region",
                          {'field': name, 'candidates': [{'place': c['place'], 'kind': c['kind'], 'region': c['region']} for c in cand[:10]]})
        h = cand[0]['_h']                                   # довідник уже відсортовано за населенням (geo.search)
        p = (h['lat'], h['lon'])
        return p, {'lat': h['lat'], 'lon': h['lon'], 'place': h['name'], 'kind': h['kind'], 'katottg': h['katottg'],
                   'region': cand[0]['region']}
    raise Refused(422, name, f'{name}: потрібні lat і lon або place')


def _vehicle(v):
    if not isinstance(v, dict) or not set(v) <= {'axles', 'gaps', 'h', 'w', 'l'}:
        raise Refused(422, 'vehicle', 'vehicle: дозволені поля axles, gaps, h, w, l')
    axles = v.get('axles')
    if not isinstance(axles, list) or not 2 <= len(axles) <= MAX_AXLES or not all(
            isinstance(a, dict) and set(a) <= {'t', 'twin', 'trailer'} and all(isinstance(a.get(k, False), bool) for k in ('twin', 'trailer'))
            for a in axles):
        raise Refused(422, 'vehicle', f'vehicle.axles: від 2 до {MAX_AXLES} осей виду {{t, twin, trailer}}')
    out = {'axles': [dict(a) for a in axles], 'gaps': v.get('gaps')}
    for k, (lo, hi) in DIMS.items():
        if k in v:
            if not (_num(v[k]) and lo <= v[k] <= hi):
                raise Refused(422, 'vehicle', f'vehicle.{k}: число від {lo} до {hi} м')
            out[k] = v[k]
    return out


def _data(geo):
    """Походження: на яких даних OSM пораховано (для запису в CRM); рушій мовчить — null."""
    try:
        m = geo.meta()
        return {'osm_timestamp': m['osm_timestamp'], 'tiles_sha256': m['tiles_sha256']}
    except geo.Unavailable:
        return None


def assess(body, geo):
    """Тіло запиту (уже розібраний JSON) → тіло відповіді 200. Refused — відмова з кодом; geo.Unavailable — назовні (503).
    Без vehicle (15.12, CRM T10: довідка «відстань дорогами · не ціна») — лише легковий маршрут: scope='route', а
    route.truck, sheet, axles, fee — null (не рахували; вигаданого трала немає). З vehicle — повна оцінка, scope='truck'."""
    if not isinstance(body, dict) or not set(body) <= {'from', 'to', 'vehicle', 'eur_rate'} or not {'from', 'to'} <= set(body):
        raise Refused(422, 'body', 'потрібні from і to; дозволено ще vehicle і eur_rate')
    a, a_used = _point(body['from'], 'from', geo)
    b, b_used = _point(body['to'], 'to', geo)
    if 'vehicle' not in body:
        if 'eur_rate' in body:                            # курс без автопоїзда нічого не рахує — не ковтаємо мовчки
            raise Refused(422, 'eur_rate', 'eur_rate має сенс лише разом з vehicle (плата за проїзд автопоїзда)')
        try:
            route = geo.route(a, b, truck=False)
        except geo.BadRequest:
            raise Refused(422, 'no_route', 'між точками немає шляху дорогами') from None
        return {'ok': True, 'contract': CONTRACT, 'scope': 'route', 'data': _data(geo), 'from': a_used, 'to': b_used,
                'route': {'geodesic_km': route.get('geodesic_km'),
                          'auto': route.get('auto') and {k: route['auto'][k] for k in ('km', 'min')}, 'truck': None},
                'sheet': None, 'axles': None, 'fee': None, 'sources': L.SOURCE}
    truck = _vehicle(body['vehicle'])
    rate = body.get('eur_rate')
    if rate is not None and not (_num(rate) and EUR_RATE[0] <= rate <= EUR_RATE[1]):
        raise Refused(422, 'eur_rate', f'eur_rate: курс євро НБУ, число від {EUR_RATE[0]} до {EUR_RATE[1]}')
    try:
        state, local = L.check(truck, 'state'), L.check(truck, 'local')
    except ValueError as e:
        raise Refused(422, 'vehicle', f'vehicle: {e}') from None
    axle_max = max((a['t'] for a in truck['axles']), default=None)   # найважча вісь → рушій обходить обмеження осі (Д2)
    dims = {'t': state['mass'], **({'a': axle_max} if axle_max is not None else {}), **{k: truck[k] for k in ('h', 'w', 'l') if k in truck}}
    try:
        routing = geo.truck({k: str(v) for k, v in dims.items()})
    except geo.BadRequest:
        raise Refused(422, 'vehicle', 'vehicle: маса автопоїзда поза межами, які приймає рушій маршрутів') from None
    try:
        route = geo.route(a, b, routing)
    except geo.BadRequest:
        raise Refused(422, 'no_route', 'між точками немає шляху дорогами') from None
    truck_route = route.get('truck')
    sheet = L.summarize(truck_route.get('sheet') if truck_route else None, dims)
    # Обрізаний лист (server/geo.py: понад SHEET_RUNS ділянок, complete=false) — км державними відомі лише частково:
    # плата з них була б заниженою, тож км і гривні — невідомі, а примітка каже чому (рецензія PR 191).
    # Д4: 0 ≠ null. state_km відоме, лише коли лист повний і має хоч якісь теги доріг (noData < km); інакше невідоме.
    has_tags = bool(sheet) and sheet['complete'] and sheet['noData'] < sheet['km']
    state_km = sheet['kinds']['state'] if has_tags else None
    fee_note = state['feeNote']
    if sheet is None or (sheet['complete'] and sheet['noData'] >= sheet['km']):
        fee_note = 'шару дорожніх ознак немає — км державними дорогами невідомі, плату за маршрут не пораховано; ' + fee_note
    elif not sheet['complete']:
        fee_note = 'лист маршруту обрізано (задовгий) — км державними дорогами відомі не всі, плату за маршрут не пораховано; ' + fee_note
    elif sheet['kinds']['unknown'] > 0:
        fee_note = (f"{L._c(sheet['kinds']['unknown'])} км доріг без номера в OSM у плату не включено — "
                    'звірте з органом; ' + fee_note)
    return {
        'ok': True, 'contract': CONTRACT, 'scope': 'truck', 'data': _data(geo),
        'from': a_used, 'to': b_used,
        'route': {'geodesic_km': route.get('geodesic_km'), 'auto': route.get('auto') and {k: route['auto'][k] for k in ('km', 'min')},
                  'truck': truck_route and {**{k: truck_route[k] for k in ('km', 'min', 'shape')},
                            'min_model': round(truck_route['km'] / MODEL_SPEED_KMH * 60), 'speed_kmh': MODEL_SPEED_KMH}},
        'sheet': sheet,
        'axles': {'state': state, 'local': local},
        'fee': {'per_km_eur': state['feePerKm'], 'state_km': state_km, 'eur_rate': rate,
                'uah': None if state_km is None else L.fee_uah(state['feePerKm'], state_km, rate), 'note': fee_note},
        'sources': L.SOURCE,
    }
