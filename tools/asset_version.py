#!/usr/bin/env python3
"""Версії статичних ресурсів за вмістом (аудит 2, D9): ?v=<sha256[:12]> у посиланнях на media/ і fonts/.

Сервер (server/app.py) віддає ресурс із правильною версією як public, max-age=31536000, immutable; без версії або з
чужою — no-cache (ревалідація Last-Modified → 304). Так після деплою браузер не тримає стару медіа тиждень, а
незмінені файли з версією не перепитуються зовсім. Посилання, які будує JS (кліпи, кадри каталогу), лишаються без
версії — вони ревалідуються.

Що версіонується: атрибути src/href/poster/srcset у web/index.html, web/404.html і web/ukryttia/index.html, що ведуть на media/, fonts/, css/ або js/
(Ф3, 13.12: після зміни стилю чи скрипта — --write; make assets червоніє, доки версія відстала)
(og:image у content= — ні: це слот tools/contacts_build.py); url(../fonts/…) і url(../media/…) у web/css/*.css.

  python3 tools/asset_version.py --write   — оновити версії
  python3 tools/asset_version.py --check   — вихід 1, якщо хоч одна версія відстала від вмісту файла (fail-closed)
"""
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / 'web'
DIGITS = 12
PAGES = ('index.html', '404.html', 'ukryttia/index.html', 'privacy/index.html', 'karta/index.html')   # аудит 17.12: privacy з застарілими ?v, karta без
STYLES = ('css/fonts.css', 'css/site.css')
ATTR = re.compile(r'\b(src|href|poster|srcset)="([^"]*)"')
REF = re.compile(r'(/?(?:media|fonts|css|js)/[A-Za-z0-9._/-]+?)(?:\?v=[0-9a-f]+)?(?=[\s,"]|$)')   # аудит 13.12 Ф3: і css/, js/
CSS_URL = re.compile(r'url\(\.\./((?:media|fonts)/[A-Za-z0-9._/-]+?)(?:\?v=[0-9a-f]+)?\)')


class AssetError(ValueError):
    pass


def version(rel, web=WEB, stamped=None):
    """stamped — уже оновлені тексти стилів: версія css/site.css рахується з тих байтів, що будуть записані (інакше одна
    --write лишала б сторінку відсталою від щойно проштампованого стилю, і --check червонів би до другого запуску)."""
    key = rel.lstrip('/')
    if stamped and key in stamped:
        return hashlib.sha256(stamped[key].encode('utf-8')).hexdigest()[:DIGITS]
    path = web / key
    if not path.is_file():
        raise AssetError(f'посилання на неіснуючий файл: {rel}')
    return hashlib.sha256(path.read_bytes()).hexdigest()[:DIGITS]


def stamp_page(text, web=WEB, stamped=None):
    def attr(m):
        value = REF.sub(lambda r: f'{r.group(1)}?v={version(r.group(1), web, stamped)}', m.group(2))
        return f'{m.group(1)}="{value}"'
    return ATTR.sub(attr, text)


def stamp_css(text, web=WEB):
    return CSS_URL.sub(lambda m: f'url(../{m.group(1)}?v={version(m.group(1), web)})', text)


def build(web=WEB):
    out = {}
    for rel in STYLES:                                   # стилі першими: їхні версії у сторінках — від проштампованих байтів
        out[rel] = stamp_css((web / rel).read_text(encoding='utf-8'), web)
    for rel in PAGES:
        out[rel] = stamp_page((web / rel).read_text(encoding='utf-8'), web, out)
    return out


def main(argv=None, web=WEB):
    args = sys.argv[1:] if argv is None else argv
    try:
        files = build(web)
    except (AssetError, OSError) as exc:
        print(f'asset_version: {exc}', file=sys.stderr)
        return 1
    stale = [rel for rel, text in files.items() if (web / rel).read_text(encoding='utf-8') != text]
    if '--check' in args:
        if stale:
            print('asset_version: версії відстали від вмісту — python3 tools/asset_version.py --write: ' + ', '.join(stale), file=sys.stderr)
            return 1
        return 0
    if '--write' in args:
        for rel in stale:
            (web / rel).write_text(files[rel], encoding='utf-8')
    print('asset_version: оновлено ' + (', '.join(stale) or 'нічого'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
