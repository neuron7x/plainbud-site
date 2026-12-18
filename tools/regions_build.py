#!/usr/bin/env python3
"""Сторінки областей роботи: web/oblast/<slug>/index.html і перелік web/oblast/index.html — з data/regions.json,
config/business.json і data/catalog.json. Людина шукає «екскаватор Харків» — бачить сторінку саме про Харківську
область з телефоном (рішення власника 18.12.2026: «хто шукає послуги, які ми надаємо, — дзвонить нам»).

Чесність понад охоплення: на сторінці лише факти з джерел. Міста області автоматично НЕ перелічуються — частина громад
Запорізької, Харківської й Чернігівської областей окупована або прифронтова, і «працюємо в …» було б неправдою.
Унікальне для області — назва, обласний центр і відстань дорогами від Полтави (data/regions.json, OpenStreetMap).

  python3 tools/regions_build.py --write    згенерувати сторінки
  python3 tools/regions_build.py --check    сторінки = вихід генератора (make gate), інакше код 1
  python3 tools/regions_build.py --refresh  перерахувати відстані живим рушієм маршрутів (лише локально)
"""
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
REGIONS = Path('data/regions.json')
OUT = Path('web/oblast')
sys.path.insert(0, str(ROOT / 'tools'))
import contacts_build as cb  # noqa: E402
import asset_version as av  # noqa: E402

SLUG = re.compile(r'[a-z]{3,20}')


class RegionsError(ValueError):
    pass


def locative(oblast):
    """«Харківська» → «Харківській», «Запорізька» → «Запорізькій»: місцевий відмінок прикметника на -ька."""
    if not oblast.endswith('ька'):
        raise RegionsError(f'область {oblast!r}: очікується прикметник на -ька')
    return oblast[:-1] + 'ій'


def load(root=ROOT):
    data = json.loads((root / REGIONS).read_text(encoding='utf-8'))
    business = json.loads((root / 'config/business.json').read_text(encoding='utf-8'))
    catalog = json.loads((root / 'data/catalog.json').read_text(encoding='utf-8'))
    regions = data['regions']
    names = [r['oblast'] for r in regions]
    if names != business['regions']:
        raise RegionsError(f'області data/regions.json {names} ≠ config/business.json {business["regions"]}')
    for r in regions:
        if not SLUG.fullmatch(r['slug']):
            raise RegionsError(f'slug {r["slug"]!r}')
        km = r['road_km']
        if r['center'] == data['origin'] and km is not None or r['center'] != data['origin'] and not (
                isinstance(km, int) and 1 <= km <= 2000):
            raise RegionsError(f'{r["oblast"]}: відстань {km!r} не відповідає центру {r["center"]!r}')
    if len({r['slug'] for r in regions}) != len(regions):
        raise RegionsError('slug повторюється')
    return data, business, catalog


def _head(title, description, url, loc, extra=''):
    seo = cb.page_seo({'url': url}, loc) if url else ''
    return ('<!doctype html>\n<html lang="uk" data-theme="sky">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{escape(title)}</title>\n<meta name="description" content="{escape(description)}">\n'
            f'{seo}<meta name="theme-color" content="#040A16">\n'
            '<link rel="icon" href="/media/logo/favicon.png" type="image/png">\n'
            '<link rel="stylesheet" href="/css/fonts.css">\n<link rel="stylesheet" href="/css/site.css">\n'
            f'{extra}</head>\n<body>\n<main class="sec on-light legal">\n  <div class="wrap">\n')


TAIL = '  </div>\n</main>\n</body>\n</html>\n'


def page(region, data, business, catalog, regions):
    phone = business['contacts']['phone']
    shown = cb.shown_phone(phone)
    obl, loc_name, center = region['oblast'], locative(region['oblast']), region['center']
    url = cb.site_url(business)
    where = ('Ми в Полтаві — працюємо по всій області.' if center == data['origin'] else
             f'{center} — {region["road_km"]} км дорогами від Полтави; працюємо по всій області.')
    description = (f'Оренда спецтехніки з оператором у {loc_name} області: екскаватори, амфібії, бульдозери, автокрани '
                   f'25–120 т, навантажувачі, трали. Вартість з ПДВ під ваш об’єкт. ☎ {shown}')
    ld = {'@context': 'https://schema.org', '@type': 'Service', 'serviceType': 'Оренда спецтехніки з оператором',
          'areaServed': {'@type': 'AdministrativeArea', 'name': f'{obl} область'},
          'provider': {'@type': 'LocalBusiness', 'name': business['brand']['name'], 'legalName': business['legalName'],
                       'telephone': phone}}
    if url:
        ld['url'] = f'{url}/oblast/{region["slug"]}/'
        ld['provider']['url'] = url + '/'
    extra = ('<script type="application/ld+json">\n' + json.dumps(ld, ensure_ascii=False, separators=(',', ':'))
             + '\n</script>\n')
    cats = ''.join(f'      <li><strong>{escape(c["name"])}</strong> — {escape(c["lead"])}</li>\n' for c in catalog['cats'])
    others = ' · '.join(f'<a href="/oblast/{r["slug"]}/">{escape(r["oblast"])}</a>' for r in regions if r is not region)
    body = (f'    <p class="eyebrow">ПЛЕЙНБУД · {escape(obl)} область</p>\n'
            f'    <h1>Оренда спецтехніки з оператором у {escape(loc_name)} області</h1>\n'
            f'    <p>{escape(where)} Подамо техніку на ваш об’єкт, вартість — з ПДВ, погоджується під об’єкт.</p>\n'
            f'    <p class="row"><a class="btn" href="tel:{phone}">Зателефонувати {escape(shown)}</a>'
            f'<a class="btn btn--ghost" href="/#zapyt">Залишити заявку</a></p>\n'
            f'    <h2>Техніка</h2>\n    <ul>\n{cats}    </ul>\n'
            '    <h2>Матеріали</h2>\n    <p>Пісок, гранітний щебінь, відсів, ЩПС і бут. Доставку у ваш район '
            'уточнить менеджер.</p>\n'
            '    <h2>Укриття ПМУ-10</h2>\n    <p>Первинне укриття на 10 осіб: виготовляємо, доставляємо й монтуємо. '
            '<a href="/ukryttia/">Комплектація і ціна</a>.</p>\n'
            f'    <h2>Інші області</h2>\n    <p>{others}</p>\n'
            f'    <p><small>Відстань — маршрут дорогами за даними OpenStreetMap станом на {data["osm"][:10]}. '
            f'{escape(business["legalName"])}, ЄДРПОУ {escape(business["edrpou"])}.</small></p>\n')
    title = f'Оренда спецтехніки — {obl} область | ПЛЕЙНБУД'
    return _head(title, description, url, f'/oblast/{region["slug"]}/', extra) + body + TAIL


def hub(data, business, regions):
    url = cb.site_url(business)
    items = ''.join(f'      <li><a href="/oblast/{r["slug"]}/">{escape(r["oblast"])} область</a> — '
                    + (f'{escape(r["center"])}, {r["road_km"]} км від Полтави' if r['road_km'] else escape(r['center']))
                    + '</li>\n' for r in regions)
    body = ('    <p class="eyebrow">ПЛЕЙНБУД</p>\n    <h1>Області роботи</h1>\n'
            '    <p>Оренда спецтехніки з оператором, матеріали з доставкою й укриття ПМУ-10.</p>\n'
            f'    <ul>\n{items}    </ul>\n'
            '    <p class="row"><a class="btn" href="/">На головну</a><a class="btn btn--ghost" href="/#zapyt">'
            'Залишити заявку</a></p>\n')
    return _head('Області роботи — ПЛЕЙНБУД', 'Оренда спецтехніки з оператором у Полтавській та восьми сусідніх '
                 'областях: відстані дорогами від Полтави.', url, '/oblast/') + body + TAIL


def build(root=ROOT):
    """{відносний шлях: вміст} — усі файли web/oblast/ (з версіями ?v= ресурсів, як у решти сторінок)."""
    data, business, catalog = load(root)
    regions = data['regions']
    files = {OUT / 'index.html': hub(data, business, regions)}
    for r in regions:
        files[OUT / r['slug'] / 'index.html'] = page(r, data, business, catalog, regions)
    return {rel: av.stamp_page(text, root / 'web') for rel, text in files.items()}


def refresh(root=ROOT):
    """Перерахувати road_km живим рушієм (локально: ~/.local/share/plainbud-site/geo, рушій на 127.0.0.1:4181)."""
    import server.geo as g
    import server.geodesy as gd
    geo = Path.home() / '.local/share/plainbud-site/geo'
    g.bind(gd, geo, 'http://127.0.0.1:4181')
    data = json.loads((root / REGIONS).read_text(encoding='utf-8'))
    pick = lambda c: next(h for h in g.search(c) if h['name'] == c and h['kind'] == 'city')   # noqa: E731
    origin = pick(data['origin'])
    for r in data['regions']:
        if r['center'] == data['origin']:
            r['road_km'] = None
            continue
        c = pick(r['center'])
        g.begin(60)
        r['road_km'] = round(g.route((origin['lat'], origin['lon']), (c['lat'], c['lon']), truck=False)['auto']['km'])
    data['osm'] = json.loads((geo / 'manifest.json').read_text(encoding='utf-8'))['osm']['timestamp']
    (root / REGIONS).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    try:
        if '--refresh' in args:
            sys.path.insert(0, str(root))
            refresh(root)
        files = build(root)
    except (RegionsError, OSError, ValueError, KeyError) as exc:
        print(f'regions_build: {exc}', file=sys.stderr)
        return 1
    on_disk = {p.relative_to(root) for p in (root / OUT).rglob('*') if p.is_file()} if (root / OUT).exists() else set()
    if '--check' in args:
        stale = sorted(str(p) for p in on_disk - set(files))
        wrong = sorted(str(rel) for rel, text in files.items()
                       if not (root / rel).is_file() or (root / rel).read_text(encoding='utf-8') != text)
        if stale or wrong:
            print(f'regions_build: застарілі {stale}, не відповідають {wrong} — запустіть --write', file=sys.stderr)
            return 1
        return 0
    for rel in on_disk - set(files):
        (root / rel).unlink()
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding='utf-8')
    print(f'regions_build: {len(files)} сторінок у {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
