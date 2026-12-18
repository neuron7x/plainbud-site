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
import urllib.parse

MEDIA_DIRS = ('video', 'cine')


class MediaOriginError(ValueError):
    pass


def _business_host(root):
    url = json.loads((root / 'config/business.json').read_text(encoding='utf-8')).get('url')
    if url is None:
        return None
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        raise MediaOriginError('config/business.json url без хоста')
    return host.lower()


def load(root):
    """Перевірений origin (рядок без кінцевого /) або None. Будь-яке відхилення — MediaOriginError."""
    path = Path(root) / 'config/media.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None                                         # немає файла — типове «зі свого сервера»: найсуворіший CSP
    except (OSError, ValueError) as exc:
        raise MediaOriginError(f'config/media.json не читається: {type(exc).__name__}') from exc
    if not isinstance(data, dict) or set(data) - {'origin', '_doc'} or 'origin' not in data:
        raise MediaOriginError('config/media.json: очікується {"origin": null | "https://…"}')
    origin = data['origin']
    if origin is None:
        return None
    if not isinstance(origin, str):
        raise MediaOriginError('origin: рядок або null')
    u = urllib.parse.urlsplit(origin)
    host = (u.hostname or '').lower()
    if (u.scheme != 'https' or not host or u.port is not None or u.username or u.password
            or u.path not in ('', '/') or u.query or u.fragment):
        raise MediaOriginError('origin: лише https://хост, без порту, шляху, запиту й облікових даних')
    own = _business_host(root)
    if own is None:
        raise MediaOriginError('origin заданий, а власного домену (config/business.json url) немає — перевірити піддомен нічим')
    if not host.endswith('.' + own):
        raise MediaOriginError(f'origin: лише піддомен власного домену {own}')
    return f'https://{host}'


def set_hash(root):
    """sha256[:16] по відсортованих «шлях\\tsha256» усіх файлів web/media/{video,cine} — версія всього набору."""
    lines = []
    for d in MEDIA_DIRS:
        for f in sorted((Path(root) / 'web/media' / d).iterdir()):
            if f.is_file():
                lines.append(f'{d}/{f.name}\t{hashlib.sha256(f.read_bytes()).hexdigest()}')
    return hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()[:16]


def bases(root):
    """{'video': …, 'cine': …} для window.PBT, або None, коли origin не задано (сторінка — як була)."""
    origin = load(root)
    if origin is None:
        return None
    prefix = f'{origin}/v/{set_hash(root)}'
    return {'video': f'{prefix}/video/', 'cine': f'{prefix}/cine/'}


def csp_sources(root):
    """Додаткові джерела для media-src і img-src: '' або ' https://хост'."""
    origin = load(root)
    return '' if origin is None else f' {origin}'
