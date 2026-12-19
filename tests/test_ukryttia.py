"""Укриття ПМУ-10 (web/ukryttia/, блок #ukryttia на головній; docs/UKRYTTIA.md). Модель — замкнений світ
(tests/ukryttia_claims.py): усе, що сторінка й блок кажуть людині чи пошуковику, побайтно дорівнює еталону
tests/ukryttia_golden.json, а кожен рядок еталона простежується до тексту паспорта власника, реквізитів
config/business.json або явного редакційного переліку без чисел. Статичний витяг і DOM Chromium після JS
перевіряються окремо; корпус атак чотирьох незалежних аудитів (tests/ukryttia_evasions.json) мусить бути червоним."""
import hashlib
import json
import re
from collections import Counter

import pytest
from pathlib import Path

from PIL import Image

from ukryttia_claims import (GOLDEN, ROOT, SELF_URL, STRUCTURAL, business, css_violations, extract, norm, passport_tokens, shelter_rules,
                             topic_mentions, untraced, words)

PAGE = ROOT / 'web' / 'ukryttia' / 'index.html'
HOME = ROOT / 'web' / 'index.html'
EVASIONS = ROOT / 'tests' / 'ukryttia_evasions.json'


def golden():
    assert GOLDEN.is_file(), 'еталону тверджень немає'
    return json.loads(GOLDEN.read_text(encoding='utf-8'))


def read(path):
    assert path.is_file(), f'{path.relative_to(ROOT)} немає'
    return path.read_text(encoding='utf-8')


KEYS = ('text', 'attrs', 'ld', 'links', 'images')


def claims_of(raw, scope=None):
    got = extract(raw, scope)
    return got['bad'], {k: got[k] for k in KEYS}


def violations(target, raw):
    """Усе, чим сторінка чи головна відходить від еталона: заборонене, розбіжність тверджень, згадки поза блоком."""
    want = golden()[target]
    bad, got = claims_of(raw, 'ukryttia' if target == 'home' else None)
    out = [f'заборонене: {b}' for b in bad]
    for k in KEYS:
        if got[k] != want[k]:
            out.append((k, [x for x in got[k] if x not in want[k]], [x for x in want[k] if x not in got[k]]))
    if target == 'home':                                                   # уся головна: поза блоком укриття — лише посилання
        whole = extract(raw)
        rest = (Counter(whole['text']) - Counter(got['text'])) + (Counter(whole['attrs']) - Counter(got['attrs']))
        mentions = sorted(topic_mentions(list(rest.elements())))           # NFKC + гомогліфи + словник теми
        if mentions != ['Укриття', 'Укриття']:                              # шкала прокрутки і «Розділи» в підвалі
            out.append(('поза блоком', mentions))
        if topic_mentions([json.dumps(whole['ld'], ensure_ascii=False)]):
            out.append('укриття в JSON-LD головної')
    return out


def test_page_states_exactly_the_approved_claims():
    assert not violations('page', read(PAGE)), violations('page', read(PAGE))


def test_home_block_states_exactly_the_approved_claims_and_nothing_outside_it():
    assert not violations('home', read(HOME)), violations('home', read(HOME))


def test_every_approved_claim_traces_to_the_passport_requisites_or_editorial_list():
    g, ptoks = golden(), passport_tokens()
    editorial = g['editorial']
    used = set()
    for part in ('page', 'home'):
        for s in g[part]['text'] + g[part]['attrs']:
            why = untraced(s, ptoks, editorial)
            assert not why, (part, s, why)
            used |= {s} & set(editorial)
    assert used == set(editorial), f'мертві редакційні рядки: {set(editorial) - used}'
    assert all(len(reason) > 10 for reason in editorial.values())
    ld = g['page']['ld']
    assert len(ld) == 1 and not g['home']['ld']
    p = ld[0]
    assert set(p) == {'@context', '@type', 'name', 'description', 'image', 'offers'} and p['@type'] == 'Product'
    o = p['offers']
    assert set(o) == {'@type', 'price', 'priceCurrency', 'priceSpecification', 'availability', 'seller'}
    assert (o['price'], o['priceCurrency']) == ('1575000', 'UAH')
    spec = o['priceSpecification']
    assert spec == {'@type': 'UnitPriceSpecification', 'price': '1575000', 'priceCurrency': 'UAH', 'valueAddedTaxIncluded': True}
    assert o['seller']['telephone'] in business() and o['seller']['name'] == 'ТОВ «ПЛЕЙНБУД»'
    for s in (p['name'], p['description'], o['seller']['name']):
        assert not untraced(s, ptoks, {}), s
    assert 1_312_500 + 262_500 == 1_575_000 and round(1_312_500 * 1.2) == 1_575_000


def test_passport_text_is_the_pinned_owner_passport():
    toks = passport_tokens()                                               # sha256 перевіряється всередині
    for fact in ('1 575 000 грн з пдв', '100 кпа', '350 мм', '36 місяців від дати поставки', '10 осіб'):
        assert ' '.join(words(fact)) in ' '.join(toks), fact


def test_evasion_corpus_from_independent_audits_is_caught():
    corpus = json.loads(EVASIONS.read_text(encoding='utf-8'))['cases']
    assert len(corpus) >= 98                                                 # корпус не зменшується мовчки
    files = {'page': read(PAGE), 'home': read(HOME)}
    missed = []
    for case in corpus:
        raw = files[case['target']]
        assert raw.count(case['find']) == 1, ('корпус застарів', case['id'])
        if not violations(case['target'], raw.replace(case['find'], case['replace'])):
            missed.append(case['id'])
    assert not missed, f'атаки пройшли: {missed}'


def test_contact_links_are_exactly_the_business_contacts():
    """Видимий номер може лишитися правильним, а tel: — ні: людина подзвонить не туди. Кожен tel:/mailto: — з business.json."""
    biz = json.loads((ROOT / 'config' / 'business.json').read_text(encoding='utf-8'))
    for part, links in (('page', extract(read(PAGE))['links']), ('home', extract(read(HOME), 'ukryttia')['links'])):
        for href in links:
            scheme = href.split(':', 1)[0]
            if scheme in ('tel', 'mailto', 'viber', 'sms', 'whatsapp', 'tg'):
                assert href in (f'tel:{biz["contacts"]["phone"]}', f'mailto:{biz["contacts"]["email"]}'), (part, href)
            else:
                assert href.startswith('/') or href in ('ukryttia/',), (part, href)          # лише внутрішні адреси


def test_css_applying_to_the_section_generates_no_text():
    for name, css in (('ukryttia.css', read(ROOT / 'web' / 'css' / 'ukryttia.css')),
                      ('site.css (правила розділу)', shelter_rules(read(ROOT / 'web' / 'css' / 'site.css')))):
        assert not css_violations(css), (name, css_violations(css))


def test_the_topic_lives_only_in_the_section_and_its_page():
    assert sorted(p.name for p in (ROOT / 'web' / 'ukryttia').iterdir()) == ['index.html'], 'інші файли в web/ukryttia/'
    for rel in ('web/404.html', 'web/karta/index.html', 'web/privacy/index.html', 'web/js/data.js', 'content/site.json'):
        assert not topic_mentions([read(ROOT / rel)]), rel


def test_media_files_are_the_pinned_ones():
    pinned = golden()['media']
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / 'web' / 'media' / 'ukryttia').glob('*')}
    assert files == pinned, 'кадр укриття змінено або додано без еталона (картинка з текстом — теж твердження)'
    used = set(re.findall(r'/?media/ukryttia/([\w-]+\.webp)', read(PAGE) + read(HOME)))
    assert used <= set(pinned) and len(used) == 8


def test_price_shown_next_to_vat_is_the_price_with_vat():
    raw = read(PAGE)
    hero = re.search(r'<p class="pmu-price"[^>]*>(.*?)</p>', raw, re.S).group(1)
    assert norm(re.sub(r'<[^>]+>', ' ', hero)) == 'Ціна під ключ 1 575 000 грн з ПДВ', hero
    total = re.search(r'<p class="pmu-total"[^>]*>(.*?)</p>', raw, re.S).group(1)
    assert norm(re.sub(r'<[^>]+>', ' ', total)) == '1 575 000 грн з ПДВ', total
    assert norm(re.search(r'<p class="pmu-vat"[^>]*>(.*?)</p>', raw, re.S).group(1)) == '1 312 500 грн без ПДВ + ПДВ 20 % (262 500 грн)'


def test_requisites_come_from_business_json():
    biz = json.loads((ROOT / 'config' / 'business.json').read_text(encoding='utf-8'))
    raw = read(PAGE)
    text = ' '.join(golden()['page']['text'])
    assert f'href="tel:{biz["contacts"]["phone"]}"' in raw and biz['edrpou'] in text and biz['address'] in text


def test_home_block_links_the_page_and_requests_within_the_crm_vocabulary():
    raw = read(HOME)
    b = raw[raw.index('id="ukryttia"'):]
    b = b[:b.index('</section>')]
    assert 'href="ukryttia/"' in b
    req = re.search(r'data-req="([a-z]+)" data-subject="([^"]+)"', b)
    assert req and req.group(1) in {'rent', 'material', 'transport', 'other'}                    # контракт CRM не змінюється
    assert req.group(2) == 'Укриття ПМУ-10 на 10 осіб' and len(req.group(2)) <= 160


def test_images_exist_with_true_dimensions_and_alt():
    raw = read(PAGE)
    imgs = re.findall(r'<img [^>]*>', raw)
    assert len(imgs) == 4
    for tag in imgs:
        src = re.search(r'srcset="[^"]*?(/media/ukryttia/[\w-]+-2x\.webp)', tag).group(1)
        w, h = Image.open(ROOT / 'web' / src.lstrip('/')).size
        assert f'width="{w}" height="{h}"' in tag, (src, w, h)
        assert len(re.search(r'alt="([^"]*)"', tag).group(1)) > 20


DOM = """([scope, structural, self]) => {
  const root = scope ? document.getElementById(scope) : document;
  const norm = s => s.replace(/[\\u00a0\\u202f\\u2009\\u2007]/g, ' ').replace(/\\s+/g, ' ').trim();
  const text = [], attrs = [], pseudo = [], hidden = [];
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const p = n.parentElement && n.parentElement.closest('script,style');
    if (!p && norm(n.data)) {
      text.push(norm(n.data));
      const host = n.parentElement;                                   // текст твердження, якого людина не бачить на цій ширині
      if (host && !host.closest('head') && !host.checkVisibility({visibilityProperty: true})) hidden.push(norm(n.data));
    }
  }
  const els = scope ? [root, ...root.querySelectorAll('*')] : [...document.querySelectorAll('*')];
  for (const el of els) {
    const tech = el.tagName === 'META' && (['viewport', 'theme-color'].includes(el.getAttribute('name')) || el.hasAttribute('charset')
      || (!!self && el.getAttribute('property') === 'og:url' && el.getAttribute('content') === self));   // og:url лише на саму себе
    for (const a of el.attributes) if (a.value && !structural.includes(a.name.toLowerCase()) && !tech) attrs.push(norm(a.value));
    for (const where of ['::before', '::after', '::marker']) {
      const c = getComputedStyle(el, where).content;
      // дозволено: порожнє, лічильник кроків і декоративна стрілка кнопки з порожнім alt («→» / "") — не твердження
      if (!['none', 'normal', '""', '"→" / ""'].includes(c) && !/^counter\\(\\w+\\)$/.test(c)) pseudo.push([el.tagName, where, c]);
    }
  }
  return {text, attrs, pseudo, hidden};
}"""


def _dom(pg, scope):
    return pg.evaluate(DOM, [scope, sorted(STRUCTURAL), SELF_URL if scope is None else None])


HOME_DOM_MENTIONS = ['Укриття', 'Укриття', 'Укриття']   # шкала прокрутки, «Розділи» в підвалі, станція гусениці (site.js)


def _scrolled(pg):
    """Прокрутити до низу кроками (появи .rv, ліниві кадри, обробники scroll) і дати 1,5 с таймерам."""
    pg.evaluate("""async () => { for (let y = 0; y <= document.documentElement.scrollHeight; y += 400) {
      scrollTo(0, y); await new Promise(r => setTimeout(r, 30)); } }""")
    pg.wait_for_timeout(1500)


def _same(got, want):
    assert got['text'] == want['text'], ([x for x in got['text'] if x not in want['text']], [x for x in want['text'] if x not in got['text']])
    assert got['attrs'] == want['attrs'], got['attrs']
    assert not got['pseudo'], f'текст із CSS content: {got["pseudo"]}'
    assert not got['hidden'], f'частину твердження сховано на цій ширині: {got["hidden"]}'


@pytest.mark.parametrize('w,h,mobile', [(390, 844, True), (1440, 900, False)])
def test_rendered_page_states_exactly_the_approved_claims(page_factory, w, h, mobile):
    """Те, що бачить людина: DOM Chromium після CSS і JS на телефоні й ПК, одразу і після прокрутки та таймерів."""
    pg = page_factory(w=w, h=h, mobile=mobile, path='/ukryttia/')
    want = golden()['page']
    _same(_dom(pg, None), want)
    _scrolled(pg)
    _same(_dom(pg, None), want)
    assert pg.evaluate("[...document.scripts].filter(s => s.type.trim().toLowerCase() === 'application/ld+json').length") == 1


@pytest.mark.parametrize('w,h,mobile', [(390, 844, True), (1440, 900, False)])
def test_rendered_home_block_states_exactly_the_approved_claims(page_factory, w, h, mobile):
    pg = page_factory(w=w, h=h, mobile=mobile, path='/')
    pg.wait_for_function("!document.querySelector('#send').disabled")    # site.js виконано
    want = golden()['home']
    _same(_dom(pg, 'ukryttia'), want)
    _scrolled(pg)
    _same(_dom(pg, 'ukryttia'), want)
    whole = _dom(pg, None)                                                 # поза розділом (з JS: станції шкали, мітки) — лише посилання
    block = _dom(pg, 'ukryttia')
    rest = (Counter(whole['text']) - Counter(block['text'])) + (Counter(whole['attrs']) - Counter(block['attrs']))
    assert sorted(topic_mentions(list(rest.elements()))) == HOME_DOM_MENTIONS, sorted(topic_mentions(list(rest.elements())))


def test_page_is_wcag22aa_clean_and_does_not_overflow_on_a_phone(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, path='/ukryttia/', bypass_csp=True)
    assert pg.title().startswith('Укриття ПМУ-10')
    assert pg.evaluate('document.documentElement.scrollWidth') <= 390
    pg.add_script_tag(path=str(ROOT / 'tests' / 'vendor' / 'axe.min.js'))
    res = pg.evaluate('axe.run(document, {runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})')
    bad = [(v['id'], v['impact'], [n['target'] for n in v['nodes']][:3]) for v in res['violations']]
    assert not bad, bad
    assert not pg.errors, pg.errors


def test_page_loads_under_the_real_csp_without_errors(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, path='/ukryttia/')                 # без bypass_csp: порушення CSP — помилка консолі
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_load_state('networkidle')
    assert not pg.errors, pg.errors


def test_order_link_from_the_page_opens_the_form_with_the_shelter_subject(page_factory):
    pg = page_factory(w=390, h=844, mobile=True, path='/?utm_source=olx&tema=ukryttia#zapyt')
    pg.wait_for_function("!document.querySelector('#send').disabled")
    assert pg.eval_on_selector('#subject', 'e => e.value') == 'Укриття ПМУ-10 на 10 осіб'
    assert pg.eval_on_selector('input[name="type"]:checked', 'e => e.value') == 'other'
    assert pg.evaluate('location.search') == '?utm_source=olx'                     # прибрано лише tema: перезавантаження не перетирає форму
    for field in ('hours', 'km', 'place', 'date', 'name', 'comment', 'contact'):      # посилання підставляє лише тему й вид
        assert pg.eval_on_selector(f'#{field}', 'e => e.value') == '', field
    assert not pg.errors, pg.errors


def test_only_the_pages_own_canonical_and_og_url_are_allowed():
    """19.12 домен: canonical/og:url дозволено лише на власну адресу сторінки; чужа адреса, підробка з іншим доменом
    чи те саме всередині блоку головної — заборонене (fail-closed)."""
    assert SELF_URL == 'https://plainbud.com.ua/ukryttia/'
    own = f'<link rel="canonical" href="{SELF_URL}"><meta property="og:url" content="{SELF_URL}">'
    assert extract(own)['bad'] == [] and extract(own)['attrs'] == [] and extract(own)['links'] == []
    for evil in ('<link rel="canonical" href="https://plainbud.com.ua.evil.example/ukryttia/">',
                 '<link rel="canonical" href="https://plainbud.com.ua/">',
                 '<link rel="alternate" href="https://plainbud.com.ua/ukryttia/">'):
        assert extract(evil)['bad'], evil
    assert extract('<meta property="og:url" content="https://evil.example/">')['attrs'] == ['https://evil.example/']
    assert extract(f'<section id="ukryttia"><link rel="canonical" href="{SELF_URL}"></section>', 'ukryttia')['bad']
