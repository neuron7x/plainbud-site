#!/usr/bin/env python3
"""Сторінки областей роботи: web/oblast/<slug>/index.html і перелік web/oblast/index.html — з data/regions.json,
config/business.json і data/catalog.json. Людина шукає «екскаватор Харків» — бачить сторінку саме про Харківську
область з телефоном (рішення власника 18.12.2026: «хто шукає послуги, які ми надаємо, — дзвонить нам»).

Лише факти з джерел. Міста області НЕ перелічуються (частина громад окупована або прифронтова — «працюємо в …» було б
неправдою); відстаней і «від Полтави» немає — компанія працює в усіх областях, не з одного міста (власник 18.12).

  python3 tools/regions_build.py --write    згенерувати сторінки
  python3 tools/regions_build.py --check    сторінки = вихід генератора (make gate), інакше код 1
"""
from html import escape
import json
from pathlib import Path
import re
import sys
import urllib.parse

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
        works = r.get('works', [])
        if not isinstance(works, list) or not all(isinstance(w, str) and 10 <= len(w) <= 200 for w in works):
            raise RegionsError(f'{r["oblast"]}: works — перелік реальних робіт (рядки 10–200 знаків)')
    if len({r['slug'] for r in regions}) != len(regions):
        raise RegionsError('slug повторюється')
    return data, business, catalog


def indexable(region):
    """Сторінка області йде в пошук лише з власним змістом — хоча б одна реальна робота в області (works від власника).
    Без нього 9 сторінок збігаються на ~97 % і за політикою Google — «сторінки-ворота» (doorway, рецензія PR 296):
    тоді noindex, поза sitemap, але сторінка є — для людей і для реклами на область."""
    return bool(region.get('works'))


def _bar(business):
    """Верхня смуга як на /ukryttia/: назва → головна, телефон завжди під рукою (аудит 18.12: сторінка області була без
    шапки, підвалу й закріпленого дзвінка)."""
    phone = business['contacts']['phone']
    return (f'<header class="rp-bar"><a class="rp-bar__home" href="/">{escape(business["brand"]["name"])}</a>'
            f'<a class="rp-bar__call" href="tel:{phone}">{escape(cb.shown_phone(phone))}</a></header>\n')


def _dock(business, request):
    """Нижня панель дзвінка на телефоні — та сама, що на головній (site.css .dock), без кнопки паузи руху."""
    return (f'<nav class="dock dock--plain" aria-label="Швидкий зв’язок"><a class="dock__call" href="tel:'
            f'{business["contacts"]["phone"]}">Подзвонити</a><a class="dock__go" href="{request}">Залишити заявку</a></nav>\n')


def _head(title, description, url, loc, extra='', index=True, bar=''):
    seo = (cb.page_seo({'url': url}, loc) if url else '') + ('' if index else '<meta name="robots" content="noindex, follow">\n')
    return ('<!doctype html>\n<html lang="uk" data-theme="sky">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{escape(title)}</title>\n<meta name="description" content="{escape(description)}">\n'
            f'{seo}<meta name="theme-color" content="#040A16">\n'
            '<link rel="icon" href="/media/logo/favicon.png" type="image/png">\n'
            '<link rel="stylesheet" href="/css/fonts.css">\n<link rel="stylesheet" href="/css/site.css">\n'
            '<link rel="stylesheet" href="/css/pages.css">\n'
            f'{extra}</head>\n<body>\n{bar}<main class="sec on-light legal">\n  <div class="wrap">\n')


TAIL = '  </div>\n</main>\n</body>\n</html>\n'


def _tail(dock=''):
    return f'  </div>\n</main>\n{dock}</body>\n</html>\n'


def page(region, data, business, catalog, regions):
    phone = business['contacts']['phone']
    shown = cb.shown_phone(phone)
    obl, loc_name = region['oblast'], locative(region['oblast'])
    url = cb.site_url(business)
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
    groups = list(dict.fromkeys(m['group'] for m in catalog['materials']))
    materials = ', '.join(groups[:1] + [g[0].lower() + g[1:] for g in groups[1:]])
    works = ''.join(f'      <li>{escape(w)}</li>\n' for w in region.get('works', []))
    works = f'    <h2>Роботи в області</h2>\n    <ul>\n{works}    </ul>\n' if works else ''
    first = {}
    for f in catalog['fleet']:
        first.setdefault(f['cat'], f['img'])
    request = f'/?obl={urllib.parse.quote(region["oblast"])}#zapyt'           # головна підставить область і поставить курсор у номер
    cats = ''.join('      <li class="rp-cat">'
                   + (f'<img src="/{escape(first[c["id"]])}" width="800" height="600" loading="lazy" decoding="async" alt="">'
                      if c['id'] in first else '')
                   + f'<h3>{escape(c["name"])}</h3><p>{escape(c["lead"])}</p></li>\n' for c in catalog['cats'])
    others = ' · '.join(f'<a href="/oblast/{r["slug"]}/">{escape(r["oblast"])}</a>' for r in regions if r is not region)
    body = (f'    <p class="eyebrow">ПЛЕЙНБУД · {escape(obl)} область</p>\n'
            f'    <h1>Оренда спецтехніки з оператором у {escape(loc_name)} області</h1>\n'
            f'    <p>Працюємо в {escape(loc_name)} області: подамо техніку з оператором на ваш об’єкт. '
            'Вартість — з ПДВ, погоджується під об’єкт.</p>\n'
            f'    <p class="row"><a class="btn" href="tel:{phone}">Подзвонити</a>'
            f'<a class="btn btn--ghost" href="{request}">Залишити заявку</a></p>\n'
            f'{works}    <h2>Техніка</h2>\n    <ul class="rp-cats">\n{cats}    </ul>\n'
            f'    <h2>Матеріали</h2>\n    <p>{escape(materials)}. Доставку у ваш район '
            'уточнить менеджер.</p>\n'
            '    <h2>Укриття ПМУ-10</h2>\n    <p>Первинне укриття на 10 осіб: виготовляємо, доставляємо й монтуємо. '
            '<a href="/ukryttia/">Комплектація і ціна</a>.</p>\n'
            f'    <h2>Інші області</h2>\n    <p>{others}</p>\n'
            f'    <p><small>{escape(business["legalName"])}, ЄДРПОУ {escape(business["edrpou"])}.</small></p>\n')
    title = f'Оренда спецтехніки — {obl} область | ПЛЕЙНБУД'
    return (_head(title, description, url, f'/oblast/{region["slug"]}/', extra, indexable(region), _bar(business)) + body
            + _tail(_dock(business, request)))


def hub(data, business, regions):
    url = cb.site_url(business)
    items = ''.join(f'      <li><a href="/oblast/{r["slug"]}/">{escape(r["oblast"])} область</a></li>\n' for r in regions)
    body = ('    <p class="eyebrow">ПЛЕЙНБУД</p>\n    <h1>Області роботи</h1>\n'
            '    <p>Оренда спецтехніки з оператором, матеріали з доставкою й укриття ПМУ-10.</p>\n'
            f'    <ul>\n{items}    </ul>\n'
            '    <p class="row"><a class="btn" href="/">На головну</a><a class="btn btn--ghost" href="/#zapyt">'
            'Залишити заявку</a></p>\n')
    return _head('Області роботи — ПЛЕЙНБУД', 'Оренда спецтехніки з оператором, матеріали й укриття ПМУ-10: області '
                 'України, де працює ПЛЕЙНБУД.', url, '/oblast/', bar=_bar(business)) + body + TAIL


def build(root=ROOT):
    """{відносний шлях: вміст} — усі файли web/oblast/ (з версіями ?v= ресурсів, як у решти сторінок)."""
    data, business, catalog = load(root)
    regions = data['regions']
    files = {OUT / 'index.html': hub(data, business, regions)}
    for r in regions:
        files[OUT / r['slug'] / 'index.html'] = page(r, data, business, catalog, regions)
    return {rel: av.stamp_page(text, root / 'web') for rel, text in files.items()}


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    try:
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
        try:
            (root / rel).parent.rmdir()                      # прибрана область — без порожньої теки (інакше лістинг теки)
        except OSError:
            pass
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding='utf-8')
    print(f'regions_build: {len(files)} сторінок у {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
