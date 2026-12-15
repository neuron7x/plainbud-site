"""Гео-API сайту: валідований фасад над локальним рушієм маршрутів (ops/geo/engine.py, лише loopback) і файлами
геоданих у GEO_DIR (ukraine.pmtiles, places.json, manifest.json — реліз geo-*, docs/geo/SPEC.md). Лише stdlib.

Немає даних або рушій мовчить → Unavailable (503), ніколи не вигадане число. Відстань по прямій — еліпсоїд WGS84."""
from contextlib import closing
import heapq
import json
import math
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BBOX = (44.0, 52.6, 22.0, 40.5)            # Україна з запасом: широта від–до, довгота від–до
TIMEOUT_S = 6.0
# Спільний дедлайн одного запиту карти (аудит 13.12, сервер №2): маршрут — до трьох викликів рушія (легковий, автопоїзд,
# лист), і з таймаутом 6 с на кожен виклик під навантаженням відповідь сягала 18 с. Тепер кожен виклик отримує залишок.
DEADLINE_S = 8.0
_req = threading.local()


def begin(seconds=None):
    """Почати запит карти в цьому потоці: дедлайн = зараз + seconds (типово DEADLINE_S)."""
    _req.deadline = time.monotonic() + (DEADLINE_S if seconds is None else seconds)


def _left():
    deadline = getattr(_req, 'deadline', None)
    return TIMEOUT_S if deadline is None else min(TIMEOUT_S, deadline - time.monotonic())
TRUCK = {'height': 4.0, 'width': 2.55, 'length': 16.5, 'weight': 40.0, 'axle_load': 10.0}   # типовий автопоїзд із тралом
TRUCK_LIMITS = {'height': (2.0, 6.0), 'width': (2.0, 6.0), 'length': (6.0, 30.0), 'weight': (3.5, 150.0), 'axle_load': (1.0, 30.0)}
REACH_KM = (1.0, 180.0)                    # радіус зони дорогами: швидкість ≤ 90 км/год × час ≤ 2 год
KINDS = {'city': 0, 'town': 1, 'village': 2, 'hamlet': 3}
CELL = 4                                    # клітинок сітки на градус (0,25° ≈ 18–28 км)

_geodesy = _dir = _engine_url = None
_places = {'mtime': None, 'rows': [], 'grid': {}, 'names': []}
_admin = {'mtime': None, 'levels': None}
LEVELS = (('4', 'oblast'), ('6', 'raion'), ('7', 'hromada'))
_lock = threading.Lock()


class BadRequest(ValueError):
    pass


class Unavailable(RuntimeError):
    pass


def bind(geodesy, geo_dir, engine_url):
    """Рушій — лише http на loopback: фасад не стає відкритим проксі, хоч би що стояло в оточенні."""
    global _geodesy, _dir, _engine_url
    u = urllib.parse.urlsplit(engine_url)
    if u.scheme != 'http' or u.hostname not in ('127.0.0.1', 'localhost') or u.username or u.password:
        raise ValueError('GEO_ENGINE_URL must be http on loopback')
    _geodesy, _dir, _engine_url = geodesy, geo_dir, engine_url.rstrip('/')


def point(text):
    """'широта,довгота' → (lat, lon) у межах України; інакше BadRequest."""
    try:
        lat, lon = (float(x) for x in str(text).split(','))
    except ValueError:
        raise BadRequest('point') from None
    if not (math.isfinite(lat) and math.isfinite(lon) and BBOX[0] <= lat <= BBOX[1] and BBOX[2] <= lon <= BBOX[3]):
        raise BadRequest('point')
    return round(lat, 6), round(lon, 6)


def truck(params):
    """Габарити на запит (h, w, l, t — метри й тонни) поверх типових; поза межами здорового глузду → BadRequest."""
    out = dict(TRUCK)
    for key, name in (('h', 'height'), ('w', 'width'), ('l', 'length'), ('t', 'weight'), ('a', 'axle_load')):
        if params.get(key) in (None, ''):
            continue
        try:
            v = float(params[key])
        except ValueError:
            raise BadRequest(name) from None
        lo, hi = TRUCK_LIMITS[name]
        if not (math.isfinite(v) and lo <= v <= hi):
            raise BadRequest(name)
        out[name] = v
    return out


def _engine(action, body):
    left = _left()
    if left <= 0.05:                                    # дедлайн запиту вичерпано — рушій не кличемо
        raise Unavailable('deadline')
    req = urllib.request.Request(f'{_engine_url}/{action}', data=json.dumps(body).encode('utf-8'), method='POST',
                                 headers={'content-type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPHandler)
    try:
        with opener.open(req, timeout=left) as r:
            return json.loads(r.read(8 * 1024 * 1024).decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 400:
            raise BadRequest('no_route') from None      # рушій: точка поза дорогами або шляху немає
        raise Unavailable(f'engine HTTP {e.code}') from None
    except (OSError, ValueError) as e:                  # відмова з'єднання, таймаут, зламаний JSON
        raise Unavailable(type(e).__name__) from None


def route(a, b, dims=None, truck=True):
    """Маршрут дорогами a → b двома профілями + геодезична пряма. Форма лінії — polyline6 рушія.
    truck=False — лише легковий профіль (довідка «відстань дорогами» без автопоїзда, logistics/v1 без vehicle):
    рушій автопоїзда не викликається, а ключа 'truck' у відповіді немає — «не рахували», а не «шляху немає».
    Профілі незалежні: точка буває досяжна легковим і недосяжна автопоїздом (обмеження для вантажних — виміряно
    11.12.2026 у центрі Харкова). Тоді truck = None: це відомість, а не помилка. Немає й легкового → BadRequest."""
    geo = _geodesy.inverse(*a, *b)
    out = {'geodesic_km': None if geo is None else round(geo / 1000, 2)}
    loc = [{'lat': a[0], 'lon': a[1]}, {'lat': b[0], 'lon': b[1]}]
    profiles = (('auto', {'costing': 'auto'}),
                ('truck', {'costing': 'truck', 'costing_options': {'truck': dims or TRUCK}}))
    for name, extra in profiles[:2 if truck else 1]:
        try:
            trip = _engine('route', {'locations': loc, 'units': 'kilometers', **extra})['trip']
        except BadRequest:
            if name == 'auto':
                raise
            out[name] = None
            continue
        s = trip['summary']
        out[name] = {'km': round(s['length'], 1), 'min': round(s['time'] / 60), 'shape': trip['legs'][0]['shape']}
    if out.get('truck'):
        out['truck']['sheet'] = sheet(out['truck']['shape'])
    return out


SHEET_RUNS = 2500           # ділянок у листі маршруту (1170 км Полтава → Ужгород ≈ 1500); довший — лист обрізано й це сказано


def sheet(shape):
    """Лист маршруту автопоїзда: ділянки однієї лінії OSM поспіль — кілометр від старту, довжина, клас рушія і теги з шару
    дорожніх ознак (roads.sqlite). Рушій проходить форму маршруту ребро за ребром (trace_attributes, edge_walk).
    Рушій недоступний або не впізнав форму → None: маршрут лишається, листа немає — це відомість, не помилка."""
    body = {'encoded_polyline': shape, 'shape_match': 'edge_walk', 'costing': 'truck',
            'filters': {'attributes': ['edge.way_id', 'edge.length', 'edge.road_class'], 'action': 'include'}}
    try:
        edges = _engine('trace_attributes', body).get('edges')
    except (BadRequest, Unavailable, AttributeError):
        return None
    if not isinstance(edges, list) or not edges:         # порожній трейс — маршрут не перевірено, а не «0 км без обмежень»
        return None
    runs, km = [], 0.0
    for e in edges:
        length = e.get('length') if isinstance(e, dict) else None
        if not isinstance(length, (int, float)) or not math.isfinite(length) or length < 0:
            continue
        way = e.get('way_id') if type(e.get('way_id')) is int else None
        if runs and runs[-1]['way'] == way and way is not None:
            runs[-1]['km'] += length
        else:
            runs.append({'way': way, 'from_km': km, 'km': length, 'class': e.get('road_class')})
        km += length
    tags = road_tags_many([r['way'] for r in runs])
    merged = []                                           # сусідні лінії з тими самими тегами й класом — одна ділянка листа:
    for r in runs:                                        # 1170 км — 3645 ліній OSM, але значно менше різних ділянок
        osm = tags.get(r['way'])
        if merged and merged[-1]['osm'] == osm and merged[-1]['class'] == r['class'] and osm is not None:
            merged[-1]['km'] += r['km']
        else:
            merged.append({'way': r['way'], 'from_km': r['from_km'], 'km': r['km'], 'class': r['class'], 'osm': osm})
    out = [{**r, 'from_km': round(r['from_km'], 2), 'km': round(r['km'], 2)} for r in merged[:SHEET_RUNS]]
    return {'km': round(km, 1), 'runs': out, 'complete': len(merged) <= SHEET_RUNS}


def reach(text):
    """Радіус зони досяжності дорогами, км (до десятих); порожньо → None (зона за часом рушія)."""
    if text in (None, ''):
        return None
    try:
        v = float(text)
    except ValueError:
        raise BadRequest('km') from None
    if not (math.isfinite(v) and REACH_KM[0] <= v <= REACH_KM[1]):
        raise BadRequest('km')
    return round(v, 1)


def isochrone(p, minutes, costing, dims=None, km=None):
    """Зона досяжності: за час рушія (minutes) або за довжиною шляху дорогами (km — модель сталої швидкості
    автопоїзда, web/js/karta-travel.mjs); рівно одне з двох. Автопоїзд — з тими самими габаритами, що й маршрут:
    без costing_options рушій рахував би власний типовий вантажний, і зона розходилася б із маршрутом."""
    if costing not in ('auto', 'truck') or (km is None) == (minutes == 0) or (km is None and minutes not in (15, 30, 60, 90, 120)):
        raise BadRequest('isochrone')
    body = {'locations': [{'lat': p[0], 'lon': p[1]}], 'costing': costing,
            'contours': [{'time': minutes} if km is None else {'distance': km}], 'polygons': True, 'denoise': 0.5, 'generalize': 150}
    if costing == 'truck':
        body['costing_options'] = {'truck': dims or TRUCK}
    fc = _engine('isochrone', body)
    props = {'minutes': minutes, 'costing': costing} if km is None else {'km': km, 'costing': costing}
    return {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': props,
                                                       'geometry': f['geometry']} for f in fc.get('features', [])[:1]]}


def _load_places():
    path = _dir / 'places.json'
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        raise Unavailable('places') from None
    with _lock:
        if _places['mtime'] != mtime:
            rows = json.loads(path.read_text(encoding='utf-8'))['places']
            grid = {}
            for i, r in enumerate(rows):
                grid.setdefault((int(r[2] * CELL), int(r[3] * CELL)), []).append(i)
            # Згорнуті назви для пошуку — раз на версію файла (аудит 13.12, сервер №9): раніше ~30 тис. назв
            # згорталися на кожен запит пошуку.
            _places.update(mtime=mtime, rows=rows, grid=grid, names=[_fold(r[0]) for r in rows])
        return _places['rows'], _places['grid'], _places['names']


def _fold(text):
    """Назва для порівняння: регістр і апострофи (ʼ ’ → ')."""
    return text.casefold().replace('ʼ', "'").replace('’', "'")


def _place(r, **extra):
    return {'name': r[0], 'kind': r[1], 'lat': r[2], 'lon': r[3], 'population': r[4], 'katottg': r[5], **extra}


def nearest_place(p):
    """Найближче поселення: кандидати з клітинок сітки довкола (кільцями, поки не знайдеться), відстань — WGS84."""
    rows, grid, _ = _load_places()
    cy, cx = int(p[0] * CELL), int(p[1] * CELL)
    best = None
    for ring in range(0, 5):
        for y in range(cy - ring, cy + ring + 1):
            for x in range(cx - ring, cx + ring + 1):
                if max(abs(y - cy), abs(x - cx)) != ring:
                    continue
                for i in grid.get((y, x), ()):
                    d = _geodesy.inverse(p[0], p[1], rows[i][2], rows[i][3])
                    if d is not None and (best is None or d < best[0]):
                        best = (d, i)
        if best and best[0] <= ring * 111_000 / CELL * 0.6:   # далі за це кільце ближчого вже не буде
            break
    return None if best is None else _place(rows[best[1]], km=round(best[0] / 1000, 2))


def _in_ring(lon, lat, ring):
    """Парність перетинів променя (ray casting) — точка всередині замкненого кільця [[lon, lat], …]."""
    inside, (x1, y1) = False, ring[-1]
    for x2, y2 in ring:
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
        x1, y1 = x2, y2
    return inside


def admin_at(p):
    """Область, район, громада точки за межами з OSM (admin.json, спрощення ≈ 25 м). Немає файла шару → None:
    стара збірка даних без меж — панель просто не показує цих рядків."""
    path = _dir / 'admin.json'
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    with _lock:
        if _admin['mtime'] != mtime:
            _admin.update(mtime=mtime, levels=json.loads(path.read_text(encoding='utf-8'))['levels'])
        levels = _admin['levels']
    lat, lon = p
    out = {}
    for level, key in LEVELS:
        out[key] = None
        for unit in levels.get(level, ()):
            b = unit['bbox']
            if b[0] <= lon <= b[2] and b[1] <= lat <= b[3] and any(
                    _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, hole) for hole in poly[1:]) for poly in unit['polygons']):
                out[key] = {'name': unit['name'], 'katottg': unit['katottg']}
                break
    return out


def search(q, limit=8):
    q = ' '.join(_fold(str(q)).split())
    if not 2 <= len(q) <= 60:
        raise BadRequest('q')
    rows, _, names = _load_places()
    hits = []
    for r, n in zip(rows, names):
        if q in n:
            hits.append((not n.startswith(q), KINDS[r[1]], -r[4], r[0], r))
    # Коротке q збігається з тисячами назв: повне сортування заради limit рядків — хвіст p99; nsmallest = sorted()[:limit].
    return [_place(h[4]) for h in heapq.nsmallest(limit, hits, key=lambda h: h[:4])]


def road_tags_many(ways):
    """{way_id: теги} для кількох ліній одним відкриттям шару; чого немає — немає ключа."""
    ids = sorted({w for w in ways if type(w) is int and w > 0})
    path = _dir / 'roads.sqlite' if _dir else None
    if not ids or path is None or not path.is_file():
        return {}
    out = {}
    try:
        with closing(sqlite3.connect(f'file:{urllib.parse.quote(str(path))}?mode=ro&immutable=1', uri=True, timeout=1)) as db:
            for way in ids:                               # сталий запит із параметром; до 600 пошуків за ключем — мілісекунди
                row = db.execute('SELECT tags FROM road WHERE id = ?', (way,)).fetchone()
                tags = json.loads(row[0]) if row else None
                if isinstance(tags, dict) and tags:
                    out[way] = {str(k)[:20]: str(v)[:40] for k, v in tags.items()}
    except (sqlite3.Error, ValueError):
        return {}
    return out


def road_tags(way_id):
    """Теги лінії OSM із шару дорожніх ознак (roads.sqlite, ops/geo/roads.py) — дослівно, як їх вніс картограф.
    Немає файла шару, рядка чи ідентифікатора → None: панель показує категорію рушія і не називає матеріалу."""
    if type(way_id) is not int or way_id <= 0:
        return None
    path = _dir / 'roads.sqlite'
    if not path.is_file():
        return None
    try:   # лише читання й без блокувань: файл замінюється цілим (os.replace), кожен запит відкриває чинний
        with closing(sqlite3.connect(f'file:{urllib.parse.quote(str(path))}?mode=ro&immutable=1', uri=True, timeout=1)) as db:
            row = db.execute('SELECT tags FROM road WHERE id = ?', (way_id,)).fetchone()
        tags = json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None
    return {str(k)[:20]: str(v)[:40] for k, v in tags.items()} if isinstance(tags, dict) and tags else None


def locate(p):
    """Клік по довільній точці: найближче поселення й найближча дорога з графа (назва, клас, категорія покриття)
    плюс ідентифікатор лінії OSM і її справжні теги з шару дорожніх ознак (osm; None — шару чи тегів немає)."""
    out = {'lat': p[0], 'lon': p[1], 'place': nearest_place(p), 'admin': admin_at(p), 'road': None}
    res = _engine('locate', {'locations': [{'lat': p[0], 'lon': p[1]}], 'costing': 'auto', 'verbose': True})
    edges = (res[0] if isinstance(res, list) and res else {}).get('edges') or []
    if edges:
        e = edges[0]
        info, edge = e.get('edge_info') or {}, e.get('edge') or {}
        cls = edge.get('classification') or {}
        way = info.get('way_id') if type(info.get('way_id')) is int else None
        out['road'] = {'names': [str(n)[:120] for n in (info.get('names') or [])][:4], 'way': way, 'osm': road_tags(way),
                       'class': cls.get('classification'), 'surface': cls.get('surface'), 'use': cls.get('use'),
                       'bridge': bool(edge.get('bridge')), 'tunnel': bool(edge.get('tunnel'))}
    return out


def meta():
    """Дата даних і стан перевірки — прямо в інтерфейс. Без маніфесту карта чесно каже, що даних немає."""
    try:
        m = json.loads((_dir / 'manifest.json').read_text(encoding='utf-8'))
        tiles = (_dir / 'ukraine.pmtiles').stat().st_size
    except (OSError, ValueError):
        raise Unavailable('manifest') from None
    return {'osm_timestamp': m['osm']['timestamp'], 'license': m['osm']['license'], 'tiles_bytes': tiles,
            'tiles_sha256': m['files']['ukraine.pmtiles']['sha256'][:16], 'tools': m.get('tools', {})}
