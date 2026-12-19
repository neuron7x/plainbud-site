"""Витяг і простежуваність тверджень розділу «Укриття» (docs/UKRYTTIA.md §2) — спільне для tests/test_ukryttia.py.

Модель — замкнений світ: усе, що сторінка /ukryttia/ і блок #ukryttia головної кажуть людині чи пошуковику
(текстові вузли, не структурні атрибути, meta, JSON-LD), побайтно дорівнює затвердженому еталону
tests/ukryttia_golden.json; кожен рядок еталона простежується до тексту паспорта власника
(docs/UKRYTTIA_PASSPORT.txt), реквізитів config/business.json або явного редакційного переліку без чисел."""
import hashlib
import html
import json
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASSPORT = ROOT / 'docs' / 'UKRYTTIA_PASSPORT.txt'
PASSPORT_SHA256 = 'a09e926db538e53f7b074a8ea7677c01d140a1d43486345089003a7e7e164165'   # pdftotext -raw паспорта
GOLDEN = ROOT / 'tests' / 'ukryttia_golden.json'
_SITE = json.loads((ROOT / 'config' / 'business.json').read_text(encoding='utf-8')).get('url')
SELF_URL = f"{_SITE.rstrip('/')}/ukryttia/" if _SITE else None   # власна адреса сторінки укриття
SPACES = (' ', ' ', ' ', ' ')
KERNING = {'п ервинне': 'первинне', 'ц іна п ід к люч': 'ціна під ключ', 'п ід к люч': 'під ключ'}   # розрядка pdftotext
# Структурні атрибути (шляхи, класи, розміри, службові ролі) не є твердженнями; решта (alt, title, aria-*, data-*,
# content, value, …) — є і входить в еталон.
STRUCTURAL = {'src', 'srcset', 'href', 'class', 'id', 'width', 'height', 'sizes', 'loading', 'decoding', 'type', 'rel',
              'charset', 'viewbox', 'd', 'fill', 'preserveaspectratio', 'name', 'property', 'lang', 'data-theme',
              'aria-hidden', 'aria-labelledby', 'tabindex', 'role', 'aria-live', 'data-req', 'xmlns', 'for', 'method',
              'action', 'novalidate', 'autocomplete', 'http-equiv'}
TOKEN = re.compile(r'пму-10|\d{1,3}(?: \d{3})+(?![\d,.:/-])|\d+(?:[,.:/-]\d+)*|[a-zа-яіїєґ’]+|\S', re.I)
PUNCT = set('.,;:!?()«»"—–-·')
NUMERAL = re.compile(r'(?:нул|один|одна|одне|одн|два|дві|двоє|двох|двіч|три|троє|трьох|тричі|утричі|вдвіч|чотир|п.?ят|шіст|сім'
                     r'|вісім|дев.?ят|десят|надцят|двадцят|тридцят|сорок|дев.?яност|сто\b|ста\b|сотн|двісті|двести|триста'
                     r'|чотириста|сот\b|тисяч|мільйон|пів|півтор|чверт|дюжин|кільк|декільк|годин|хвилин|секунд|доб|день|дні'
                     r'|тижн|тиждень|рік|роки|років|року|місяц|століт|десяток|друг|трет|hundred|thousand|ten\b)', re.I)


def norm(s):
    s = html.unescape(s)
    for ch in SPACES:
        s = s.replace(ch, ' ')
    return re.sub(r'\s+', ' ', s).strip()


class Extract(HTMLParser):
    """Текстові вузли (як DOM), не структурні атрибути, meta, JSON-LD; заборонене — у bad (fail-closed: коментар,
    CDATA, інструкція, будь-який скрипт крім одного типу JSON-LD, style, object/embed/iframe/canvas/svg)."""
    BANNED = {'style', 'object', 'embed', 'iframe', 'canvas', 'text', 'tspan', 'textpath', 'foreignobject', 'image', 'use',
              'math', 'template', 'noscript', 'input', 'textarea', 'select', 'option', 'picture', 'source', 'video', 'audio'}
    SVG_OK = {'svg', 'path'}                                                # лише декоративна хвиля головної: aria-hidden, без тексту

    def __init__(self, scope_id=None):
        super().__init__(convert_charrefs=True)
        self.scope_id, self.depth, self.done = scope_id, 0 if scope_id else 1, 0
        self.text, self.attrs, self.ld, self.bad, self.ld_buf, self.skip = [], [], [], [], None, 0
        self.links, self.images, self.in_svg = [], [], 0

    def _in(self):
        return self.depth > 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.scope_id and not self._in():
            if tag == 'section' and a.get('id') == self.scope_id:
                self.depth, self.done = 1, self.done + 1
            else:
                return
        elif self.scope_id and tag == 'section':
            self.depth += 1
        if tag == 'script':
            if (a.get('type') or '').strip().lower() == 'application/ld+json':
                self.ld_buf = ''
            else:
                self.bad.append('script'); self.skip += 1
            return
        if tag in self.BANNED:
            self.bad.append(tag)
        if tag == 'svg':
            self.in_svg += 1
            if not self.scope_id or a.get('aria-hidden') != 'true':
                self.bad.append('svg: лише декоративна хвиля головної з aria-hidden="true"')
        elif self.in_svg and tag not in self.SVG_OK:
            self.bad.append(f'svg/{tag}')
        # 19.12: домен власника — canonical і og:url сторінки дозволені лише на саму себе (адреса з config/business.json);
        # будь-яка інша адреса, інший rel чи те саме всередині блоку головної — як і раніше, заборонене.
        if not self.scope_id and ((tag == 'link' and a.get('rel') == 'canonical' and a.get('href') == SELF_URL)
                                  or (tag == 'meta' and a.get('property') == 'og:url' and a.get('content') == SELF_URL)) and SELF_URL:
            return
        if tag == 'link' and (self.scope_id or a.get('rel') not in ('stylesheet', 'icon')):
            self.bad.append(f'link rel={a.get("rel")}')
        if 'hidden' in a or 'inert' in a:
            self.bad.append(f'{tag}[hidden|inert]: прихований текст рахується як твердження, тож заборонений')
        if a.get('href'):
            self.links.append(re.sub(r'\?v=[0-9a-f]+', '', a['href']))
        if tag == 'img':
            urls = [a.get('src', '')] + [c.strip().split(' ')[0] for c in (a.get('srcset') or '').split(',') if c.strip()]
            self.images.append([re.sub(r'\?v=[0-9a-f]+', '', u) for u in urls])
        tech = tag == 'meta' and (a.get('name') in ('viewport', 'theme-color') or 'charset' in a)
        for k, v in attrs:
            if v and k not in STRUCTURAL and not tech:
                self.attrs.append(norm(v))

    def handle_endtag(self, tag):
        if not self._in():
            return
        if tag == 'script' and self.ld_buf is not None:
            self.ld.append(json.loads(self.ld_buf)); self.ld_buf = None
        elif tag == 'script':
            self.skip -= 1
        elif tag == 'svg':
            self.in_svg -= 1
        elif self.scope_id and tag == 'section':
            self.depth -= 1

    def handle_data(self, d):
        if not self._in():
            return
        if self.ld_buf is not None:
            self.ld_buf += d
        elif not self.skip and norm(d):
            self.text.append(norm(d))

    def handle_comment(self, d):
        if self._in():
            self.bad.append('comment')

    def unknown_decl(self, d):
        self.bad.append('decl')

    def handle_pi(self, d):
        self.bad.append('pi')


def extract(raw, scope_id=None):
    x = Extract(scope_id)
    x.feed(raw); x.close()
    if scope_id:
        assert x.done == 1, f'секція #{scope_id} має бути рівно одна: {x.done}'
    return {'text': x.text, 'attrs': x.attrs, 'ld': x.ld, 'bad': x.bad, 'links': x.links, 'images': x.images}


# Згадки виробу поза дозволеними місцями: NFKC + латинські двійники кирилиці (гомогліфи) + словник теми.
HOMOGLYPHS = str.maketrans('ABCEHIKMOPTXYaceiopxyі', 'АВСЕНІКМОРТХУасеіорхуі')
TOPIC = re.compile(r'(?<![а-яіїєґa-z’])(?:[пр]му|pmu)(?:-?\d+)?(?![а-яіїєґa-z’])|укритт|сховищ|захисн\w* споруд|бомбосхов'
                   r'|shelter|bunker', re.I)   # межі слова: «форму», «платформу», «укритого», «армування» — не тема


def topic_mentions(strings):
    return [s for s in strings if TOPIC.search(unicodedata.normalize('NFKC', s)) or
            TOPIC.search(unicodedata.normalize('NFKC', s).translate(HOMOGLYPHS))]


# CSS, що діє на розділ: content — лише порожній, лічильник кроків або декоративна стрілка; без даних-URL, рядкових
# маркерів, bidi-перестановок, ::first-letter/::first-line і чисел у лічильниках (текст, якого немає в HTML).
CSS_BAD = [(re.compile(r'(?<![\w-])content\s*:\s*(?!""|none|normal|counter\(\w+\)|"→"\s*/\s*""|[^;}]*\bcounter\(s\))[^;}]+'), 'content'),
           (re.compile(r'url\(\s*["\']?data:'), 'url(data:)'), (re.compile(r'list-style[^:]*:\s*["\']'), 'list-style рядком'),
           (re.compile(r'bidi-override|unicode-bidi\s*:\s*(?!normal|isolate)'), 'bidi'),
           (re.compile(r'::?first-(?:letter|line)'), 'first-letter/line'), (re.compile(r'counter-(?:reset|set|increment)\s*:\s*\w+\s+-?\d'), 'лічильник із числом')]


def css_violations(css):
    return [(name, m.group(0)[:60]) for rx, name in CSS_BAD for m in rx.finditer(css)]


def shelter_rules(site_css):
    """Правила site.css, що прямо стосуються розділу (селектори з shelter / ukryttia)."""
    return '\n'.join(m.group(0) for m in re.finditer(r'[^{}]*(?:shelter|ukryttia)[^{}]*\{[^}]*\}', site_css))


def passport_tokens():
    assert PASSPORT.is_file(), 'тексту паспорта власника немає (docs/UKRYTTIA_PASSPORT.txt)'
    raw = PASSPORT.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PASSPORT_SHA256, 'текст паспорта змінено без нового паспорта власника'
    lines = [l for l in raw.decode('utf-8').splitlines() if not re.search(r'ПМУ-10 · \d / 9$', l)]   # колонтитул
    t = norm('\n'.join(lines)).lower().replace('ʼ', '’')
    for split, whole in KERNING.items():
        t = t.replace(split, whole)
    return words(t)


def words(t):
    return [w for w in TOKEN.findall(norm(t).lower().replace('ʼ', '’')) if w not in PUNCT]


def contiguous(needle, hay):
    n = len(needle)
    return n > 0 and any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def business():
    biz = json.loads((ROOT / 'config' / 'business.json').read_text(encoding='utf-8'))
    phone = biz['contacts']['phone']
    assert re.fullmatch(r'\+380\d{9}', phone)
    local = '0' + phone[4:]
    return {phone, f'{local[:3]} {local[3:6]} {local[6:8]} {local[8:]}', biz['address'], f'ЄДРПОУ {biz["edrpou"]}'}


def clauses(s):
    """Рядок → фрази між « · », « — », «: », «. » — кожна мусить мати власне джерело."""
    return [c for c in re.split(r' · | — |: |\. |\.$|:$', s) if c.strip(' .,:;—')]


def untraced(segment, ptoks, editorial):
    """Чому рядок не простежується (порожньо — простежується)."""
    if any(unicodedata.category(ch) in ('Cf', 'No', 'Nl', 'Co', 'Cs') or (ch.isdigit() and not ch.isascii()) for ch in segment):
        return 'неоднозначний символ'
    if segment in editorial:
        w = words(re.sub(r'\b3D-', 'об’ємна-', segment))                  # «3D-візуалізація» — назва жанру, не число
        nums = [x for x in w if x[0].isdigit() and x not in ('3d',)] + [x for x in w if NUMERAL.match(x)]
        return f'редакційний рядок із числом: {nums}' if nums else ''
    for b in sorted(business(), key=len, reverse=True):                # реквізит — цілим рядком із config/business.json
        segment = segment.replace(b, ' · ')
    for c in clauses(segment):
        c = c.strip(' .,:;—·')
        if not words(c):
            continue
        if not contiguous(words(c), ptoks):
            return f'фраза не з паспорта: «{c}»'
    return ''
