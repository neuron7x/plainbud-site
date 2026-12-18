"""Звідки сторінка бере кліпи: свій сервер (типово) або сховище медіа на піддомені власного домену (Cloudflare R2).

Навіщо (18.12.2026): умови Cloudflare забороняють роздавати відео через CDN безкоштовного плану (домен можуть обмежити), а
віддача ноутбука-сервера ~1 МБ/с — кілька відвідувачів з відео її вичерпують. Дозволений шлях — відео в R2 на піддомені.

Інваріанти (fail-closed; спільні для tools/data_build.py і server/app.py — одна перевірка, не дві):
  * config/media.json — {"origin": null} або {"origin": "https://<піддомен>.<домен з config/business.json url>"};
  * origin — лише https, без шляху/запиту/порту/облікових даних, і ЛИШЕ піддомен власного домену; без домену — лише null;
  * бази кліпів — origin + /v/<хеш набору>/video/ і …/cine/: хеш — sha256 по відсортованих (шлях, sha256 вмісту) усіх
    файлів web/media/video і web/media/cine; змінився хоч один байт → новий префікс → кеш ніколи не віддасть старе;
  * origin = null або файла немає → нічого не змінюється: бази відносні ('media/video/'), CSP — лише 'self'
    (мінімальні установки й тести без config/media.json працюють як були; помилка — лише наявний, але хибний файл).
"""
import hashlib
import json
from pathlib import Path
import re

MEDIA_DIRS = ('video', 'cine')
# Рецензія PR 292 (H1, M1): лише канонічний ASCII-хост — жоден символ, що розриває CSP (';', пробіл, табуляція, лапки, кома,
# '*') або не кодується в заголовок (кирилиця), не проходить. Мітка — RFC 1035/1123 у нижньому регістрі.
_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
# Власний домен не може бути публічним суфіксом (L1: url «https://com.ua» дозволив би будь-який *.com.ua).
_PUBLIC_SUFFIXES = frozenset({'ua', 'com', 'net', 'org', 'info', 'biz', 'eu', 'io', 'dev', 'app', 'com.ua', 'org.ua', 'net.ua',
                              'in.ua', 'pp.ua', 'kiev.ua', 'kyiv.ua', 'gov.ua', 'edu.ua', 'co.ua', 'biz.ua', 'poltava.ua', 'pl.ua',
                              'lviv.ua', 'lv.ua', 'odesa.ua', 'od.ua', 'kharkiv.ua', 'kh.ua', 'dp.ua', 'dnipro.ua', 'co.uk',
                              'github.io', 'pages.dev', 'workers.dev', 'r2.dev', 'trycloudflare.com', 'ts.net'})


def _host_ok(host):
    labels = host.split('.')
    return (0 < len(host) <= 253 and len(labels) >= 2 and all(_LABEL.fullmatch(x) for x in labels)
            and not labels[-1].isdigit())                   # IP-літерал (127.0.0.1) — не домен


class MediaOriginError(ValueError):
    pass


def _business_host(root):
    url = json.loads((Path(root) / 'config/business.json').read_text(encoding='utf-8')).get('url')
    if url is None:
        return None
    m = re.fullmatch(r'https://([a-z0-9.-]+)/?', url) if isinstance(url, str) else None
    if not m or not _host_ok(m.group(1)) or m.group(1) in _PUBLIC_SUFFIXES:
        raise MediaOriginError('config/business.json url: лише https://власний-домен (не публічний суфікс), без порту й шляху')
    return m.group(1)


def _read(root):
    path = Path(root) / 'config/media.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None                                         # немає файла — типове «зі свого сервера»: найсуворіший CSP
    except (OSError, ValueError) as exc:
        raise MediaOriginError(f'config/media.json не читається: {type(exc).__name__}') from exc


def load(root):
    """Перевірений origin (рядок без кінцевого /) або None. Будь-яке відхилення — MediaOriginError."""
    return validate(root, _read(root))


def validate(root, data):
    """Те саме, що load, для вмісту config/media.json, ще не записаного на диск (tools/media_publish.py перевіряє до
    вивантаження). «set» — хеш набору, опублікований у сховище (tools/media_publish.py); перевіряє його bases()."""
    if data is None:
        return None
    if not isinstance(data, dict) or set(data) - {'origin', '_doc', 'set'} or 'origin' not in data:
        raise MediaOriginError('config/media.json: очікується {"origin": null | "https://…", "set": "<16 hex>"}')
    if data['origin'] is None and data.get('set') is not None:
        raise MediaOriginError('set без origin — опубліковано куди?')
    # Формат — якщо set є; відсутній set ловить bases() (збірка), а не load(): живий сервер (CSP) від нього не залежить.
    if 'set' in data and data['set'] is not None and not (isinstance(data['set'], str) and re.fullmatch(r'[0-9a-f]{16}', data['set'])):
        raise MediaOriginError('set: рівно 16 hex (хеш набору, який вивантажив і перевірив tools/media_publish.py)')
    origin = data['origin']
    if origin is None:
        return None
    if not isinstance(origin, str):
        raise MediaOriginError('origin: рядок або null')
    m = re.fullmatch(r'https://([a-z0-9.-]+)/?', origin)       # точний канонічний вигляд — ніякої нормалізації
    host = m.group(1) if m else ''
    if not m or not _host_ok(host):
        raise MediaOriginError('origin: лише https://хост у нижньому регістрі ASCII, без порту, шляху, облікових даних і пробілів')
    own = _business_host(root)
    if own is None:
        raise MediaOriginError('origin заданий, а власного домену (config/business.json url) немає — перевірити піддомен нічим')
    if not host.endswith('.' + own) or len(host.split('.')) <= len(own.split('.')):
        raise MediaOriginError(f'origin: лише піддомен власного домену {own}')
    return f'https://{host}'


def set_hash(root):
    """sha256[:16] по відсортованих «шлях\\tsha256» усіх файлів web/media/{video,cine} — версія всього набору."""
    lines = []
    for d in MEDIA_DIRS:
        base = Path(root) / 'web/media' / d
        if not base.is_dir():
            raise MediaOriginError(f'немає теки web/media/{d}')
        for f in sorted(base.iterdir(), key=lambda x: x.name):
            if f.name.startswith('.'):
                continue                                    # службові (.DS_Store, swap) — не медіа сайту (L3)
            if f.is_symlink() or not f.is_file():
                raise MediaOriginError(f'web/media/{d}/{f.name}: лише звичайні файли (без посилань і підтек)')
            lines.append(f'{d}/{f.name}\t{hashlib.sha256(f.read_bytes()).hexdigest()}')
    return hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()[:16]


def bases(root):
    """{'video': …, 'cine': …} для window.PBT, або None, коли origin не задано (сторінка — як була).
    Рецензія PR 299: сторінка просить v/<хеш поточного набору>; якщо кліпи змінились після публікації, у сховищі такого
    префікса немає — 404 на всі відео. Тому опублікований хеш (set) мусить дорівнювати поточному, інакше збірка data.js
    (make gate) червона, доки набір не перепубліковано tools/media_publish.py. Живий сервер (CSP) цього не перевіряє."""
    origin = load(root)
    if origin is None:
        return None
    current, published = set_hash(root), (_read(root) or {}).get('set')
    if published != current:
        raise MediaOriginError(f'медіа змінено після публікації в сховище (опубліковано {published}, зараз {current}) — '
                               'запустіть tools/media_publish.py')
    prefix = f'{origin}/v/{current}'
    return {'video': f'{prefix}/video/', 'cine': f'{prefix}/cine/'}


def csp_sources(root):
    """Додаткові джерела для media-src і img-src: '' або ' https://хост'."""
    origin = load(root)
    return '' if origin is None else f' {origin}'
