#!/usr/bin/env python3
"""Реквізити у web/index.html — з одного джерела, config/business.json (наказ А4, крок 2).

До цього телефон, пошта, адреса, ЄДРПОУ, директор, банк і JSON-LD були вписані в розмітку руками й мусили збігатися
з config/business.json «на око». Тепер кожне таке місце — названий слот: інструмент вписує в нього значення з джерела.

Правила (fail-closed):
  • кожен слот має знайтись у розмітці щонайменше раз — зник слот, значить розмітку змінили повз інструмент;
  • телефон і пошта поза слотами — помилка: жорстко прописану копію не пропустить `--check`;
  • обов'язкове значення в джерелі порожнє — помилка; необов'язкове (директор, банк) порожнє — слот лишається порожнім:
    `null` означає «не вигадувати», рядок ховає web/js/site.js.

  python3 tools/contacts_build.py            — показати слоти й кількість місць
  python3 tools/contacts_build.py --write    — вписати значення у web/index.html
  python3 tools/contacts_build.py --check    — вихід 1, якщо розмітка не дорівнює виходу інструмента

Аудит 2 (D3, D4): canonical, og:url і абсолютний og:image, web/robots.txt і web/sitemap.xml — теж звідси. Домену поки
немає (url = null): тоді жодного canonical/og:url/sitemap — домен не вигадується; robots.txt без рядка Sitemap.
JSON-LD доповнюється лише полями, що є в конфігу (legalName, addressRegion, url/logo/image за наявності домену,
sameAs — лише заповнені соцмережі); openingHours з null-годин не формується.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = Path('web/index.html')
PHONE_E164 = re.compile(r'\+380\d{9}')
PHONE_SHOWN = re.compile(r'\b0\d{2} \d{3} \d{2} \d{2}\b')
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
PLACEHOLDER = re.compile(r'\splaceholder="[^"]*"')       # приклад формату в полі форми — не реквізит
JSON_LD = re.compile(r'(<script type="application/ld\+json">\n)(.*?)(\n</script>)', re.S)
SEO = re.compile(r'(<!-- seo:begin[^\n]*-->\n)(.*?)(<!-- seo:end -->)', re.S)
OG_IMAGE = '/media/logo/og-plainbud.jpg'
# Інші сторінки — без коментарів-міток (сторінка укриття їх не допускає, tests/test_ukryttia.py): canonical і og:url
# стоять одразу після meta description і переписуються лише тут.
SUBSEO = re.compile(r'(<meta name="description"[^\n]*\n)((?:<link rel="canonical"[^\n]*\n<meta property="og:url"[^\n]*\n)?)')
SOCIAL = ('telegram', 'viber', 'whatsapp', 'instagram', 'tiktok', 'facebook', 'youtube')
# Інші сторінки для пошуку (сторінка 404 — noindex, її тут немає): canonical і og:url — на себе, і всі вони в sitemap.xml.
# До 18.12 sitemap мав лише головну, а /ukryttia/ (товарна сторінка) — без canonical.
PAGES = (('web/ukryttia/index.html', '/ukryttia/'), ('web/karta/index.html', '/karta/'), ('web/privacy/index.html', '/privacy/'))


class ContactsError(ValueError):
    pass


def shown_phone(e164):
    """+380675550317 → 067 555 03 17."""
    if not re.fullmatch(r'\+380\d{9}', e164 or ''):
        raise ContactsError(f'телефон {e164!r}: очікується +380 і 9 цифр')
    n = '0' + e164[4:]
    return f'{n[:3]} {n[3:6]} {n[6:8]} {n[8:]}'


def _text_slot(attribute):
    """Текст елемента з точним атрибутом data-…: <tag … data-x …>ТЕКСТ<"""
    return re.compile(r'(<[a-z0-9]+(?:\s[^<>]*)?\s' + re.escape(attribute) + r'(?=[\s>])[^<>]*>)([^<]*)(?=<)')


def facts(business):
    """Значення слотів із джерела; порожнє обов'язкове — помилка."""
    contacts, bank = business.get('contacts') or {}, business.get('bank') or {}
    required = {'contacts.phone': contacts.get('phone'), 'contacts.email': contacts.get('email'), 'address': business.get('address'),
                'edrpou': business.get('edrpou'), 'legalName': business.get('legalName'), 'city': business.get('city')}
    empty = sorted(k for k, v in required.items() if not v)
    if empty:
        raise ContactsError(f'config/business.json: порожні обов\'язкові поля {empty}')
    optional = {'director': business.get('director'), 'bank.name': bank.get('name'), 'bank.iban': bank.get('iban')}
    return {**required, **{k: v or '' for k, v in optional.items()}}       # null → порожній слот, нічого не вигадується


def slots(f):
    """(назва, шаблон із групою значення №2, значення)."""
    phone, email = f['contacts.phone'], f['contacts.email']
    return [
        ('tel-href', re.compile(r'(href="tel:)([^"]*)(?=")'), phone),
        ('phone-text', _text_slot('data-phone'), shown_phone(phone)),
        ('phone-channel', re.compile(r'(<span>Телефон</span><b>)([^<]*)(?=</b>)'), shown_phone(phone)),
        ('mailto-href', re.compile(r'(href="mailto:)([^"]*)(?=")'), email),
        ('email-text', _text_slot('data-email'), email),
        ('email-channel', re.compile(r'(<span>Електронна пошта</span><b>)([^<]*)(?=</b>)'), email),
        ('address-text', _text_slot('data-address'), f['address']),
        ('legal-text', _text_slot('data-legal'), f['legalName']),
        ('edrpou-text', _text_slot('data-edrpou'), 'ЄДРПОУ ' + f['edrpou']),
        ('director-text', _text_slot('data-director'), f['director']),
        ('bank-name-text', _text_slot('data-bank-name'), f['bank.name']),
        ('bank-iban-text', _text_slot('data-bank-iban'), f['bank.iban']),
    ]


def site_url(business):
    """Канонічна адреса сайту без кінцевої «/» або None. Лише https:// — інакше помилка (fail-closed)."""
    url = business.get('url')
    if url is None:
        return None
    if not isinstance(url, str) or not re.fullmatch(r'https://[a-z0-9.-]+\.[a-z]{2,}(?::\d+)?/?', url):
        raise ContactsError(f'url {url!r}: очікується https://домен без шляху або null')
    return url.rstrip('/')


def seo_head(business):
    url = site_url(business)
    if url is None:
        return f'<meta property="og:image" content="{OG_IMAGE[1:]}">\n'
    return (f'<link rel="canonical" href="{url}/">\n<meta property="og:url" content="{url}/">\n'
            f'<meta property="og:image" content="{url}{OG_IMAGE}">\n')


def page_seo(business, loc):
    """Вміст слота SEO іншої сторінки: canonical і og:url на неї саму; без домену — порожньо (домен не вигадується)."""
    url = site_url(business)
    return '' if url is None else f'<link rel="canonical" href="{url}{loc}">\n<meta property="og:url" content="{url}{loc}">\n'


def region_locs(root=ROOT):
    """Сторінки областей (tools/regions_build.py, data/regions.json): перелік і по сторінці на область."""
    path = root / 'data' / 'regions.json'
    if not path.is_file():
        return []
    # лише сторінки з власним змістом (works) — решта noindex (tools/regions_build.py indexable)
    return ['/oblast/'] + [f'/oblast/{r["slug"]}/' for r in json.loads(path.read_text(encoding='utf-8'))['regions']
                           if r.get('works')]


def robots_and_sitemap(business, root=ROOT):
    """Вміст web/robots.txt і web/sitemap.xml (None — файла бути не повинно)."""
    url = site_url(business)
    robots = 'User-agent: *\nDisallow: /api/\n' + (f'\nSitemap: {url}/sitemap.xml\n' if url else '')
    sitemap = None if url is None else (
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + ''.join(f'  <url><loc>{url}{loc}</loc></url>\n' for loc in ['/'] + [loc for _, loc in PAGES] + region_locs(root))
        + '</urlset>\n')
    return {'web/robots.txt': robots, 'web/sitemap.xml': sitemap}


def json_ld(current, business, f):
    """Похідні поля JSON-LD — із джерела; решта (перелік послуг) лишається як є. Порядок ключів і формат зберігаються."""
    data = json.loads(current)
    parts = [p.strip() for p in f['address'].split(',')]
    if len(parts) < 3 or not re.fullmatch(r'\d{5}', parts[0]):
        raise ContactsError(f'адреса {f["address"]!r}: очікується «індекс, місто, вулиця…»')
    phones = [f['contacts.phone']] + ([business['contacts']['phone2']] if business['contacts'].get('phone2') else [])
    # name — назва, яку бачить клієнт (бренд), legalName — юридична (Google LocalBusiness: name «as it appears in the
    # real world», юридична — legalName; аудит вебплатформи 17.12). Обидва — лише з config/business.json.
    data.update({'name': business['brand']['name'], 'alternateName': business['brand']['alternateName'], 'telephone': phones, 'email': f['contacts.email'],
                 'areaServed': [f'{region} область' for region in business['regions']]})
    data['identifier']['value'] = f['edrpou']
    data['address'].update({'streetAddress': ', '.join(parts[2:]), 'addressLocality': f['city'], 'postalCode': parts[0]})
    data['legalName'] = f['legalName']
    if business.get('region'):
        data['address']['addressRegion'] = business['region']
    url = site_url(business)
    for key in ('url', 'logo', 'image'):
        data.pop(key, None)
    if url:
        data['url'] = url + '/'
        if business.get('logo'):
            data['logo'] = url + business['logo']
        data['image'] = url + OG_IMAGE
    same = [business['contacts'][k] for k in SOCIAL if (business['contacts'].get(k) or '').startswith('https://')]
    data.pop('sameAs', None)
    if same:
        data['sameAs'] = same
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


def build(html, business):
    """Розмітка з уписаними значеннями та звіт {слот: кількість місць}."""
    f = facts(business)
    report = {}
    for name, pattern, value in slots(f):
        html, count = pattern.subn(lambda m, v=value: m.group(1) + v, html)
        if count == 0:
            raise ContactsError(f'слот «{name}» не знайдено в {HTML} — розмітку змінено повз інструмент')
        report[name] = count
    block = JSON_LD.search(html)
    if not block:
        raise ContactsError(f'блок JSON-LD не знайдено в {HTML}')
    html = html[:block.start(2)] + json_ld(block.group(2), business, f) + html[block.end(2):]
    report['json-ld'] = 1
    seo = SEO.search(html)
    if not seo:
        raise ContactsError(f'слот SEO (<!-- seo:begin … seo:end -->) не знайдено в {HTML}')
    html = html[:seo.start(2)] + seo_head(business) + html[seo.end(2):]
    report['seo'] = 1
    # після вписування кожне входження телефону й пошти мусить дорівнювати джерелу: чуже число = копія поза слотами
    phone, email = f['contacts.phone'], f['contacts.email']
    allowed_phones = {phone, business['contacts'].get('phone2')} - {None}
    scanned = PLACEHOLDER.sub('', html)
    stray = sorted({m for m in PHONE_E164.findall(scanned) if m not in allowed_phones}
                   | {m for m in PHONE_SHOWN.findall(scanned) if m not in {shown_phone(p) for p in allowed_phones}}
                   | {m for m in EMAIL.findall(scanned) if m != email})
    if stray:
        raise ContactsError(f'{HTML}: реквізити поза слотами {stray} — жорстко прописана копія')
    # і навіть правильне значення мусить стояти лише в слотах: зайве входження сьогодні збігається, а завтра відстане
    expected = {phone: report['tel-href'] + 1, shown_phone(phone): report['phone-text'] + report['phone-channel'],
                email: report['mailto-href'] + report['email-text'] + report['email-channel'] + 1}
    extra = {value: scanned.count(value) - count for value, count in expected.items() if scanned.count(value) != count}
    if extra:
        raise ContactsError(f'{HTML}: входження поза слотами (значення: різниця) {extra} — жорстко прописана копія')
    return html, report


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    sys.stdout.reconfigure(encoding='utf-8')
    path = root / HTML
    current = path.read_text(encoding='utf-8')
    try:
        business = json.loads((root / 'config/business.json').read_text(encoding='utf-8'))
        text, report = build(current, business)
    except (ContactsError, OSError, ValueError, KeyError) as exc:
        print(f'contacts_build: {exc}', file=sys.stderr)
        return 1
    files = robots_and_sitemap(business, root)
    for rel, loc in PAGES:                                    # інші сторінки: слот SEO — як і на головній, лише звідси
        try:
            page = (root / rel).read_text(encoding='utf-8')
        except OSError as exc:
            print(f'contacts_build: {exc}', file=sys.stderr)
            return 1
        seo = SUBSEO.search(page)
        if not seo:
            print(f'contacts_build: <meta name="description"> не знайдено в {rel}', file=sys.stderr)
            return 1
        files[rel] = page[:seo.start(2)] + page_seo(business, loc) + page[seo.end(2):]
    if '--check' in args:
        if current != text:
            print('contacts_build: web/index.html не відповідає config/business.json — запустіть python3 tools/contacts_build.py --write', file=sys.stderr)
            return 1
        for rel, want in files.items():
            have = (root / rel).read_text(encoding='utf-8') if (root / rel).exists() else None
            if have != want:
                print(f'contacts_build: {rel} не відповідає config/business.json — запустіть --write', file=sys.stderr)
                return 1
        return 0
    if '--write' in args:
        path.write_text(text, encoding='utf-8')
        for rel, want in files.items():
            if want is None:
                (root / rel).unlink(missing_ok=True)
            else:
                (root / rel).write_text(want, encoding='utf-8')
    print(f'{HTML}: ' + ', '.join(f'{k}×{v}' for k, v in report.items()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
