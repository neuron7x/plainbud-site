#!/usr/bin/env python3
"""Вивантаження відео сайту в сховище R2 з перевіркою кожного байта — перш ніж сторінка почне брати кліпи звідти.

  python3 tools/media_publish.py r2:plainbud-media https://media.<домен>

Шлях у сховищі — той самий, що й у server/media_origin.py: v/<хеш набору>/{video,cine}/<файл> (змінився байт — новий
префікс, кеш не віддасть старе). Кожен файл: rclone copyto з Cache-Control immutable → GET за публічною адресою → sha256
збігається з локальним → Range bytes=0-0 дає 206 (без нього відео не перемотується). Хоч одна розбіжність — код 1,
config/media.json не змінюється. Лише після повної перевірки інструмент сам вписує origin у config/media.json (далі — PR;
media_origin.load перевіряє, що origin — піддомен власного домену).
"""
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server import media_origin  # noqa: E402

REMOTE = re.compile(r'[A-Za-z0-9_-]{1,64}:[A-Za-z0-9_.-]{3,63}')
CACHE = 'Cache-Control: public, max-age=31536000, immutable'


class PublishError(RuntimeError):
    pass


def files(root):
    for d in media_origin.MEDIA_DIRS:
        for f in sorted((Path(root) / 'web/media' / d).iterdir(), key=lambda x: x.name):
            if not f.name.startswith('.'):
                yield d, f


def rclone_copy(src, dst):
    done = subprocess.run(['rclone', 'copyto', '--header-upload', CACHE, str(src), dst], capture_output=True, text=True,
                          timeout=1800)
    if done.returncode:
        raise PublishError(f'rclone copyto {dst}: {done.stderr.strip()[:200]}')


def http_get(url, headers=None):
    """GET лише https (TLS з перевіркою сертифіката — типово http.client); без переадресацій: інша адреса — не доказ."""
    m = re.fullmatch(r'https://([a-z0-9.-]+)(/[A-Za-z0-9_./-]*)', url)
    if not m:
        raise PublishError(f'адреса перевірки не https: {url[:80]}')
    conn = http.client.HTTPSConnection(m.group(1), timeout=120)
    try:
        conn.request('GET', m.group(2), headers={'User-Agent': 'plainbud-media-publish', **(headers or {})})
        r = conn.getresponse()
        return r.status, r.read()
    finally:
        conn.close()


def publish(root, remote, origin, copy=rclone_copy, get=http_get):
    if not REMOTE.fullmatch(remote):
        raise PublishError('remote: очікується «назва:бакет»')
    if not re.fullmatch(r'https://[a-z0-9.-]+', origin):
        raise PublishError('origin: https://піддомен без шляху')
    prefix = f'v/{media_origin.set_hash(root)}'
    done = []
    for d, f in files(root):
        key = f'{prefix}/{d}/{f.name}'
        copy(f, f'{remote}/{key}')
        status, body = get(f'{origin}/{key}')
        if status != 200 or hashlib.sha256(body).hexdigest() != hashlib.sha256(f.read_bytes()).hexdigest():
            raise PublishError(f'{key}: за публічною адресою не той вміст (HTTP {status}, {len(body)} Б)')
        status, body = get(f'{origin}/{key}', {'Range': 'bytes=0-0'})
        if status != 206 or len(body) != 1:
            raise PublishError(f'{key}: Range не підтримується (HTTP {status}) — відео не перемотуватиметься')
        done.append(key)
    return prefix, done


def write_config(root, origin):
    path = Path(root) / 'config/media.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    before = data.get('origin')
    data['origin'] = origin
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    try:
        media_origin.load(root)                             # піддомен власного домену — інакше назад
    except media_origin.MediaOriginError:
        data['origin'] = before
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        raise


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(__doc__.strip().split('\n\n')[1], file=sys.stderr)
        return 2
    remote, origin = args[0], args[1].rstrip('/')
    try:
        prefix, done = publish(root, remote, origin)
        write_config(root, origin)
    except (PublishError, media_origin.MediaOriginError, OSError, subprocess.TimeoutExpired) as exc:
        print(f'media_publish: {exc}', file=sys.stderr)
        return 1
    print(f'media_publish: {len(done)} файлів у {origin}/{prefix}/ перевірено (sha256, Range); config/media.json → {origin}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
