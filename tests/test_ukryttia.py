"""Укриття ПМУ-10 (web/ukryttia/, блок #ukryttia на головній; docs/UKRYTTIA.md). Інваріант: сторінка не каже нічого, чого
немає в паспорті виробу, наданому власником 17.12.2026 (PDF «ПМУ-10 · ПЛЕЙНБУД», 9 с., sha256 у docs/UKRYTTIA.md). Кожне
число на сторінці — з таблиці SOURCE зі сторінкою паспорта; нове число без джерела — червоний тест, не тихий вигадок."""
import html
import json
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
NB = ' '

# Факт → сторінка паспорта. Текст звірено з pdftotext паспорта; змінювати лише з новим паспортом власника.
SOURCE = {
    'Первинне (мобільне) укриття': 1, 'ПМУ-10': 1, 'на 10 осіб': 1, '1 575 000 грн': 1,
    'Виготовляємо, доставляємо й монтуємо на вашому майданчику.': 1,
    'реальний об’єкт': 2, 'у партнерстві з виробником': 2,
    '100 кПа': 3, '350 мм': 3, 'С25/30': 3, 'одночасно в основному приміщенні': 3,
    'вторинної фрагментації': 3,
    'п. 5.14 ДСТУ 9329:2025': 4, '2 шт. із залізобетонними екранами': 4, 'Металевий пандус': 4,
    'Лави на 10 осіб': 5, 'Місце 900 × 1300 мм': 5, 'природна вентиляція': 5,
    '5,24 × 2,48 м': 6, '1,5 м': 6, '450 × 450 мм кожне': 6, 'Блок-модулі можна поєднувати між собою': 6,
    'Паспорт виробу (споруди)': 7, 'Технічні умови на ПМУ': 7, 'Сертифікати ISO 9001, ISO 14001': 7,
    'Протоколи натурних випробувань на надлишковий тиск 100 кПа': 7,
    '1 312 500 грн без ПДВ + ПДВ 20 % (262 500 грн)': 8, '36 місяців від дати поставки за належної експлуатації': 8,
    'за домовленістю': 8, 'Приблизно за годину після доставки': 9,
}
# Усі числа, які сторінка має право показати (з SOURCE + реквізити config/business.json).
ALLOWED_NUMBERS = {'10', '1 575 000', '100', '350', '25/30', '5.14', '9329:2025', '2', '900', '1300', '5,24', '2,48', '1,5',
                   '450', '1 312 500', '20', '262 500', '36', '9001', '14001', '1', '3', '4',
                   '067 555 03 17', '45318076', '36022', '69'}


def text(path):
    assert path.is_file(), f'{path.relative_to(ROOT)} немає'
    raw = path.read_text(encoding='utf-8')
    return raw, html.unescape(re.sub(r'<[^>]+>', ' ', re.sub(r'<(script|style)\b.*?</\1>', ' ', raw, flags=re.S))).replace(NB, ' ')


def test_every_fact_on_the_page_is_from_the_owner_passport():
    raw, visible = text(ROOT / 'web' / 'ukryttia' / 'index.html')
    flat = re.sub(r'\s+', ' ', visible)
    missing = [f for f in SOURCE if f not in flat]
    assert not missing, missing
    numbers = set(re.findall(r'\d+(?:[ ,.:/]\d+)*', flat))
    invented = sorted(n for n in numbers if n not in ALLOWED_NUMBERS)
    assert not invented, f'число без джерела в паспорті: {invented}'


def test_price_adds_up_and_json_ld_states_the_same_price_with_vat():
    raw, visible = text(ROOT / 'web' / 'ukryttia' / 'index.html')
    assert 1_312_500 + 262_500 == 1_575_000 and round(1_312_500 * 1.2) == 1_575_000
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', raw, re.S).group(1))
    offer = ld['offers']
    assert ld['@type'] == 'Product' and offer['price'] == '1575000' and offer['priceCurrency'] == 'UAH'
    assert offer['priceSpecification']['valueAddedTaxIncluded'] is True
    assert visible.count('з ПДВ') >= 2                                     # ПДВ названо явно (AGENTS §4)


def test_requisites_come_from_business_json():
    biz = json.loads((ROOT / 'config' / 'business.json').read_text(encoding='utf-8'))
    raw, visible = text(ROOT / 'web' / 'ukryttia' / 'index.html')
    phone = biz['contacts']['phone']
    assert f'href="tel:{phone}"' in raw and biz['edrpou'] in visible and biz['address'] in visible


def test_home_block_links_the_page_and_requests_within_the_crm_vocabulary():
    raw, visible = text(ROOT / 'web' / 'index.html')
    block = re.search(r'<section class="sec on-light alt s-shelter" id="ukryttia".*?</section>', raw, re.S)
    assert block, 'блоку «Укриття» на головній немає'
    b = block.group(0)
    assert 'href="ukryttia/"' in b
    req = re.search(r'data-req="([a-z]+)" data-subject="([^"]+)"', b)
    assert req and req.group(1) in {'rent', 'material', 'transport', 'other'} and len(req.group(2)) <= 160   # контракт CRM не змінюється


def test_images_exist_with_true_dimensions_and_alt():
    raw, _ = text(ROOT / 'web' / 'ukryttia' / 'index.html')
    imgs = re.findall(r'<img [^>]*>', raw)
    assert len(imgs) == 4
    for tag in imgs:
        src = re.search(r'srcset="[^"]*?(/media/ukryttia/[\w-]+-2x\.webp)', tag).group(1)
        w, h = Image.open(ROOT / 'web' / src.lstrip('/')).size
        assert f'width="{w}" height="{h}"' in tag, (src, w, h)
        assert len(re.search(r'alt="([^"]*)"', tag).group(1)) > 20


def test_page_is_wcag22aa_clean_and_does_not_overflow_on_a_phone(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, path='/ukryttia/', bypass_csp=True)
    assert pg.title().startswith('Укриття ПМУ-10')
    assert pg.evaluate('document.documentElement.scrollWidth') <= 390
    pg.add_script_tag(path=str(ROOT / 'tests' / 'vendor' / 'axe.min.js'))
    res = pg.evaluate('axe.run(document, {runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})')
    bad = [(v['id'], v['impact'], [n['target'] for n in v['nodes']][:3]) for v in res['violations']]
    assert not bad, bad
    assert not pg.errors, pg.errors


def test_order_link_from_the_page_opens_the_form_with_the_shelter_subject(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, path='/?tema=ukryttia#zapyt')
    pg.wait_for_function("!document.querySelector('#send').disabled")
    assert pg.eval_on_selector('#subject', 'e => e.value') == 'Укриття ПМУ-10 на 10 осіб'
    assert pg.eval_on_selector('input[name="type"]:checked', 'e => e.value') == 'other'
    assert not pg.errors, pg.errors
