#!/usr/bin/env python3
"""Встановлення геоданих на хост із релізу geo-* (зібрано й перевірено в geo-build.yml). Ідемпотентно, fail-closed.

    install.py [--tag geo-YYYYMMDD-N] [--dir ~/.local/share/plainbud-site/geo] [--no-engine]
    install.py --system [--tag …]      — сервер під системним менеджером (ops/deploy/deploy.py): від root, дані в
                                         /var/lib/pbt-site/geo, юніт plainbud-geo.service; gh не потрібен — реліз
                                         публічний, завантаження за адресою github.com/<repo>/releases/download

Кожен файл (обов'язкові FILES і шари LAYERS, названі маніфестом): уже є з тим самим SHA-256 → пропуск;
шар, якого обраний реліз не називає, прибирається — дані різних релізів не змішуються; інакше завантаження в .part, звірка SHA-256 з маніфестом, атомарна
заміна. manifest.json пишеться ОСТАННІМ — інтерфейс показує нову дату даних лише коли все на місці. Хеш не збігся →
старі дані лишаються, код 1. Рушій: venv із закріпленим pyvalhalla (ops/geo/requirements.txt), перезапуск plainbud-geo.service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

REPO = 'neuron7x/plainbud-site'
ROOT = Path(__file__).resolve().parents[2]
FILES = ('ukraine.pmtiles', 'valhalla_tiles.tar', 'places.json', 'route-check.json', 'restrictions.json', 'admin.json')
LAYERS = ('roads.sqlite',)      # шари, яких немає в релізах до geo-20261210-13 включно: ставляться, коли маніфест їх називає
SYSTEM_DIR = Path('/var/lib/pbt-site/geo')   # StateDirectory=pbt-site юнітів ops/systemd/system: сайт читає DATA/geo
USER_DIR = Path.home() / '.local/share/plainbud-site/geo'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def gh_fetch(tag, name, dest):
    out = subprocess.run(['gh', 'release', 'download', tag, '-R', REPO, '-p', name, '-O', str(dest), '--clobber'],
                         capture_output=True, text=True, timeout=3600, check=False)
    if out.returncode:
        raise RuntimeError(f'gh release download {name}: {out.stderr.strip()[:200]}')


def url_fetch(tag, name, dest, opener=urllib.request.urlopen):
    """Без gh: реліз публічний. Лише https-адреса цього репозиторію; файл пишеться потоком."""
    url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    with opener(url, timeout=600) as r, open(dest, 'wb') as out:
        for chunk in iter(lambda: r.read(1 << 20), b''):
            out.write(chunk)


def latest_tag_public(opener=urllib.request.urlopen):
    with opener(f'https://api.github.com/repos/{REPO}/releases?per_page=30', timeout=60) as r:
        return next((x['tag_name'] for x in json.loads(r.read()) if str(x.get('tag_name', '')).startswith('geo-')), '')


def latest_tag():
    out = subprocess.run(['gh', 'release', 'list', '-R', REPO, '--limit', '30', '--json', 'tagName', '--jq',
                          '[.[].tagName|select(startswith("geo-"))][0]'], capture_output=True, text=True, timeout=60, check=True)
    return out.stdout.strip()


def install(tag, target, fetch=gh_fetch):
    """Повертає список оновлених файлів ([] — нічого не змінилось). ValueError — маніфест або хеш не пройшли."""
    target.mkdir(parents=True, exist_ok=True)
    part = target / 'manifest.json.part'
    fetch(tag, 'manifest.json', part)
    manifest = json.loads(part.read_text(encoding='utf-8'))
    if manifest.get('schema') != 'pbt-geo-manifest-v1' or not set(FILES) <= set(manifest.get('files', {})):
        part.unlink(); raise ValueError('manifest: wrong schema or incomplete file set')
    changed = []
    for name in (*FILES, *(n for n in LAYERS if n in manifest['files'])):
        want, dst = manifest['files'][name], target / name
        if dst.is_file() and dst.stat().st_size == want['bytes'] and sha256(dst) == want['sha256']:
            continue
        tmp = target / (name + '.part')
        fetch(tag, name, tmp)
        if sha256(tmp) != want['sha256']:
            tmp.unlink(); part.unlink(); raise ValueError(f'{name}: sha256 mismatch — старі дані лишаються')
        os.replace(tmp, dst); changed.append(name)
    for name in LAYERS:                                   # шар іншого релізу поруч із цим графом давав би чужі теги
        if name not in manifest['files'] and (target / name).is_file():
            (target / name).unlink(); changed.append(f'-{name}')
    old = target / 'manifest.json'
    if not old.is_file() or old.read_bytes() != part.read_bytes():
        os.replace(part, old); changed.append('manifest.json')
    else:
        part.unlink()
    return changed


def restart_command(system):
    """Користувацький юніт — лише якщо вже біжить; системний — запустити: до першого встановлення даних він стояв
    за ConditionPathExists, тож try-restart його б не підняв."""
    return ['systemctl', 'restart', 'plainbud-geo.service'] if system else ['systemctl', '--user', 'try-restart', 'plainbud-geo.service']


def engine(target, system=False):
    venv = target / 'venv'
    if not (venv / 'bin/python').exists():
        subprocess.run([sys.executable, '-m', 'venv', str(venv)], check=True, timeout=300)
    subprocess.run([str(venv / 'bin/python'), '-m', 'pip', 'install', '-q', '--require-hashes', '-r', str(ROOT / 'ops/geo/requirements.txt')],
                   check=True, timeout=900)
    subprocess.run(restart_command(system), check=False, timeout=60)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag')
    ap.add_argument('--dir')
    ap.add_argument('--no-engine', action='store_true')
    ap.add_argument('--system', action='store_true', help='сервер під системним менеджером: /var/lib/pbt-site/geo, без gh')
    a = ap.parse_args(argv)
    target = Path(a.dir) if a.dir else (SYSTEM_DIR if a.system else USER_DIR)
    try:
        tag = a.tag or (latest_tag_public() if a.system else latest_tag())
        if not tag:
            print('немає релізу geo-*', file=sys.stderr); return 1
        os.umask(0o022)                                   # рушій і сайт читають файли під іншою (динамічною) ідентичністю
        changed = install(tag, target, fetch=url_fetch if a.system else gh_fetch)
    except (ValueError, RuntimeError, OSError) as e:
        print(f'install: {e}', file=sys.stderr); return 1
    if not a.no_engine:
        engine(target, system=a.system)
    print(json.dumps({'tag': tag, 'changed': changed}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
