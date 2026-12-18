#!/usr/bin/env python3
"""Перемикання сайту на власний домен однією командою (готовність до запуску, власник 18.12.2026).

  python3 tools/set_domain.py https://plainbud.com.ua     записати url і перегенерувати все, що від нього залежить
  python3 tools/set_domain.py --clear                     повернути url = null (без домену нічого не вигадується)

Що змінюється: config/business.json url → web/js/data.js (data_build) → canonical, og:url, og:image, JSON-LD,
robots.txt, sitemap.xml (contacts_build) → ?v= (asset_version) → сторінки областей (regions_build). Після запису —
перевірка всіх чотирьох генераторів (--check): будь-яка розбіжність — код 1, а config повертається як був (fail-closed).
Далі — звичайний PR. Хост (тунель, public-url, зняття Funnel) — docs/MAP.md, запис plainbud-tunnel.service.
"""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import contacts_build as cb  # noqa: E402
sys.path.insert(0, str(ROOT))
from server import media_origin  # noqa: E402

STEPS = (('data_build.py', '--write'), ('contacts_build.py', '--write'), ('asset_version.py', '--write'),
         ('regions_build.py', '--write'))


def run(root, tool, flag):
    return subprocess.run([sys.executable, '-s', str(Path('tools') / tool), flag], cwd=root, capture_output=True, text=True)


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__.strip().split('\n\n')[1], file=sys.stderr)
        return 2
    url = None if args[0] == '--clear' else args[0]
    try:
        if url is not None:
            cb.site_url({'url': url})                      # той самий валідатор, що й у генераторі: https://домен
            host = url.rstrip('/')[len('https://'):]
            # і той, що для сховища медіа: не публічний суфікс (https://com.ua), без порту (рецензія PR 300)
            if ':' in host or not media_origin._host_ok(host) or host in media_origin._PUBLIC_SUFFIXES:
                raise cb.ContactsError(f'url {url!r}: лише https://власний-домен у нижньому регістрі, без порту')
    except cb.ContactsError as exc:
        print(f'set_domain: {exc}', file=sys.stderr)
        return 1
    path = root / 'config' / 'business.json'
    before = path.read_text(encoding='utf-8')
    data = json.loads(before)
    data['url'] = None if url is None else url.rstrip('/')
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for tool, flag in STEPS + tuple((tool, '--check') for tool, _ in STEPS):
        done = run(root, tool, flag)
        if done.returncode:
            path.write_text(before, encoding='utf-8')
            undo = [t for t, _ in STEPS if run(root, t, '--write').returncode]   # повернути похідні файли до старого url
            state = 'url повернуто' if not undo else f'url повернуто, але відкат {undo} не вдався — перевірте git status'
            print(f'set_domain: {tool} {flag} — {done.stderr.strip()[:300]}; {state}', file=sys.stderr)
            return 1
    print(f'set_domain: url = {data["url"]}; data.js, canonical, sitemap, ?v=, сторінки областей — оновлено й перевірено')
    return 0


if __name__ == '__main__':
    sys.exit(main())
