"""Асистент заявок 24/7: розмова → чернетка заявки того самого формату, що й форма на сайті.

Архітектура (від надійного до розумного, кожен шар можна вимкнути, нижній працює без верхнього):
  1. Детерміноване ядро — розпізнавання наміру й полів заявки правилами (тип, техніка/матеріал з каталогу, місце,
     дата, обсяг, км, ім'я, контакт), політика відповідей і порядок уточнень. Працює завжди, без мережі й ключів.
  2. Мовна модель (необов'язково, ANTHROPIC_API_KEY): розуміє вільний текст і формулює відповідь природною
     українською. Її вихід — лише ПРОПОЗИЦІЯ: кожне поле проходить ту саму перевірку, що й форма (server/domain.py),
     відповідь — фільтр політики (жодних цін, обіцянок наявності, тем поза заявкою). Будь-який збій, тайм-аут,
     відмова чи порушення політики → відповідь детермінованого ядра.
Сервер не зберігає розмову: стан (чернетку) тримає браузер і надсилає з кожним повідомленням. Заявку відправляє
браузер у звичайний POST /api/lead після явного «Надіслати» — та сама перевірка, ідемпотентність, квота й доставка в
CRM, що й у форми; контракт із CRM не змінюється. Номер телефону до мовної моделі не передається (маска).

Рантайм сайту — лише стандартна бібліотека Python (requirements.in, SBOM: «deployed server is stdlib-only»), тому
виклик Claude — HTTP-запит до Messages API за документованою формою (x-api-key, anthropic-version), з тайм-аутом,
обмеженням паралельності й денною межею викликів.
"""
import ipaddress
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

# ─── прив'язка до домену й каталогу (server/app.py викликає bind) ────────────────────────────────────────────
_D = None             # server/domain.py
CAT = {'fleet': [], 'materials': [], 'cats': [], 'regions': [], 'phone': ''}


def bind(domain, catalog):
    global _D, CAT
    _D = domain
    CAT = {k: catalog.get(k, []) for k in ('fleet', 'materials', 'cats', 'regions')}
    ph = re.sub(r'\D', '', ((catalog.get('business') or {}).get('contacts') or {}).get('phone') or '')
    CAT['phone'] = f'0{ph[3:5]} {ph[5:8]} {ph[8:10]} {ph[10:12]}' if len(ph) == 12 and ph.startswith('380') else ''


def load_catalog(path):
    """web/js/data.js — згенерований об'єкт window.PBT = {...}; беремо лише JSON між першою й останньою дужкою."""
    s = path.read_text(encoding='utf-8')
    return json.loads(s[s.index('{'):s.rindex('}') + 1])


# ─── словники (нормалізовані основи слів, без наголосів) ──────────────────────────────────────────────────────
APOS = str.maketrans({'’': "'", 'ʼ': "'", '`': "'"})


def norm(s):
    return re.sub(r'\s+', ' ', (s or '').translate(APOS).lower()).strip()


CATWORDS = [  # (категорія каталогу, основи)
    ('amph', ('амфібі', 'плавуч', 'земснаряд', 'довг стріл', 'довгою стріл', 'довгою стрілою', 'long reach')),
    ('crane', ('кран', 'автокран')),
    ('bull', ('бульдозер', 'корчува', 'викорчов')),
    ('load', ('навантажувач', 'погрузчик', 'фронтальн', 'телескопіч', 'маніту', '3cx')),
    ('road', ('грейдер', 'автогрейдер', 'коток', 'котки', 'каток', 'асфальтоуклад', 'мініекскаватор', 'міні-екскаватор', 'миниэкскаватор', 'бобкет')),
    ('crush', ('дробар', 'дробил', 'дробилк', 'мульчер', 'мульчув')),
    ('trans', ('трал', 'самоскид', 'самосвал', 'напівпричеп', 'полуприцеп', 'низькорамн', 'негабарит')),
    ('exc', ('екскаватор', 'экскаватор', 'копати', 'викопати', 'копать', 'выкопать', 'котлован', 'траншея', 'траншею', 'траншеї', 'траншеи')),
]
MATWORDS = [('пісок', ('пісок', 'піску', 'піском', 'песок', 'песка')), ('щебінь', ('щебінь', 'щебеню', 'щебень', 'щебня')),
            ('відсів', ('відсів', 'відсіву', 'отсев')), ('ЩПС', ('щпс', 'щебенево-піщан', 'щпс')), ('бутовий камінь', ('бут', 'бутов'))]
TRANSPORT_WORDS = ('перевез', 'перевіз', 'доставити техн', 'перегнати', 'перекинути техн', 'трал')
CITY_LOC = {  # місцевий відмінок → називний (найчастіші в зоні роботи)
    'полтаві': 'Полтава', 'кременчуці': 'Кременчук', 'миргороді': 'Миргород', 'лубнах': 'Лубни', 'гадячі': 'Гадяч',
    'хоролі': 'Хорол', 'пирятині': 'Пирятин', 'карлівці': 'Карлівка', 'решетилівці': 'Решетилівка',
    'диканьці': 'Диканька', 'горішніх плавнях': 'Горішні Плавні', 'зінькові': 'Зіньків', 'кобеляках': 'Кобеляки',
    'глобиному': 'Глобине', 'харкові': 'Харків', 'києві': 'Київ', 'дніпрі': 'Дніпро', 'черкасах': 'Черкаси',
    'кропивницькому': 'Кропивницький', 'запоріжжі': 'Запоріжжя', 'чернігові': 'Чернігів', 'житомирі': 'Житомир',
    # ті самі міста в російському написанні — клієнт може писати суржиком; у заявку йде українська назва
    'полтаве': 'Полтава', 'кременчуге': 'Кременчук', 'кременчуг': 'Кременчук', 'миргороде': 'Миргород',
    'харькове': 'Харків', 'киеве': 'Київ', 'днепре': 'Дніпро', 'черкассах': 'Черкаси', 'запорожье': 'Запоріжжя',
}
MONTHS = {'січ': 1, 'лют': 2, 'берез': 3, 'квіт': 4, 'трав': 5, 'черв': 6, 'лип': 7, 'серп': 8, 'верес': 9,
          'жовт': 10, 'листопад': 11, 'груд': 12}
WEEKDAYS = {'понеділ': 0, 'понедельн': 0, 'вівтор': 1, 'вторник': 1, 'серед': 2, 'сред': 2, 'четвер': 3, "п'ятниц": 4,
            'пятниц': 4, 'субот': 5, 'суббот': 5, 'неділ': 6, 'воскресен': 6}
URGENT = ('терміново', 'термінова', 'срочно', 'негайно', 'якнайшвидше', 'якомога швидше', 'горить', 'аварійн', 'асап', 'asap')
SKIP_WORDS = ('не знаю', 'не важливо', 'будь-коли', 'пропустити', 'пізніше', 'не треба', 'без імені', 'не скажу')

# ─── розпізнавання полів ───────────────────────────────────────────────────────────────────────────────────────
PHONE = re.compile(r'(?<!\d)(?:\+?380[\s(\-]*\d{2}|(?:\+?38[\s(]*)?\(?0\d{2})[\s)\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)')
TG = re.compile(r'(?<![\w@])@[A-Za-z0-9_]{5,32}\b')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')


def mask(text):
    """Те, що піде до мовної моделі: без номерів телефону, адрес пошти й Telegram-ніків (аудит ASVS 17.12, В3: пошта
    проходила). Пошта — до TG: інакше «@gmail» не розпізнається як частина адреси."""
    return TG.sub('[контакт]', EMAIL.sub('[пошта]', PHONE.sub('[телефон]', text or '')))


def third_party_allowed():
    """Текст розмови йде стороньому сервісу лише тоді, коли власник явно підтвердив, що політику конфіденційності
    доповнено (ASSIST_THIRD_PARTY_DISCLOSED=1). Сам ключ — не згода: web/privacy/index.html каже «третім особам не
    передаються» (аудит ASVS 17.12, В3; ЗУ 2297-VI ст. 14, 29). Fail-closed: без прапорця — правила, без моделі."""
    return os.environ.get('ASSIST_THIRD_PARTY_DISCLOSED') == '1'


def find_fleet(t):
    """Конкретна машина з каталогу: бренд + модель або тоннаж крана/тралу; інакше None."""
    best, score = None, 0
    for u in CAT['fleet']:
        name = norm(u.get('name'))
        toks = [w for w in re.findall(r"[a-z0-9]+(?:[-/][a-z0-9]+)*", name) if len(w) >= 2]
        s = sum(2 if any(c.isdigit() for c in w) else 1 for w in toks if re.search(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', t))
        m = re.search(r'(\d{2,3})\s*т(?:онн?)?\b', t)
        if m and re.search(r'(?<!\d)' + m.group(1) + r'\s*т\b', name) and any(k in t for k in ('кран', 'трал')):
            s += 3
        if s > score:
            best, score = u, s
    return best if score >= 2 else None


def find_category(t):
    for cid, words in CATWORDS:
        if any(w in t for w in words):
            if cid == 'exc' and 'навантажувач' in t:
                return 'load'
            return cid
    return None


def find_material(t):
    for name, words in MATWORDS:
        if any(re.search(r'(?<![а-яіїєґ])' + re.escape(w), t) for w in words):
            frac = re.search(r'(\d{1,2})\s*[-–—/]\s*(\d{2,3})\b', t)
            base = name + (f' фракції {frac.group(1)}–{frac.group(2)}' if frac and name == 'щебінь' else '')
            for m in CAT['materials']:                               # точна позиція каталогу, якщо впізнається
                mn = norm(m.get('name'))
                if name == 'пісок' and 'пісок' in mn and (('річк' in t) == ('річков' in mn)):
                    return m['name']
                if frac and f'{frac.group(1)}–{frac.group(2)}' in m.get('name', ''):
                    return 'Щебінь гранітний ' + m['name'].lower()
            return base[:1].upper() + base[1:]
    return None


def parse_date(t, today):
    if 'післязавтра' in t or 'послезавтра' in t:
        return today + timedelta(days=2)
    if 'завтра' in t:
        return today + timedelta(days=1)
    if 'сьогодні' in t or 'сегодня' in t:
        return today
    m = re.search(r'(?<!\d)(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?![\d.])', t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        y = int(y) + (2000 if y and len(y) == 2 else 0) if y else today.year
        try:
            v = date(y, mo, d)
            return v if v >= today or m.group(3) else date(y + 1, mo, d)
        except ValueError:
            return None
    m = re.search(r'(?<!\d)(\d{1,2})\s+(' + '|'.join(MONTHS) + r')[а-яіїєґ]*', t)
    if m:
        try:
            v = date(today.year, MONTHS[m.group(2)], int(m.group(1)))
            return v if v >= today else date(today.year + 1, v.month, v.day)
        except ValueError:
            return None
    for stem, wd in WEEKDAYS.items():
        if re.search(r'(?<![а-яіїєґ])' + stem, t):
            return today + timedelta(days=(wd - today.weekday()) % 7 or 7)
    return None


def parse_place(raw):
    t = norm(raw)
    for loc, nom in CITY_LOC.items():
        if re.search(r'(?<![а-яіїєґ])' + loc + r'(?![а-яіїєґ])', t):
            tail = re.search(r'(?i)(?:вул|вулиця|просп|пров)\.?\s*[^,;!?]{2,60}', raw or '')
            return nom + (', ' + tail.group(0).strip().rstrip('.') if tail else '')
    m = re.search(r"(?:^|[\s,])(?:в|у|до|біля|під|м\.|місто|село|с\.|смт)\s+([А-ЯІЇЄҐ][а-яіїєґ'’\-]+(?:\s+[А-ЯІЇЄҐ][а-яіїєґ'’\-]+)?)", raw or '')
    if m and norm(m.group(1)) not in ('понеділок', 'вівторок', 'середу', 'четвер', "п'ятницю", 'суботу', 'неділю'):
        return m.group(1)
    return None


def extract(text, today, ask=None):
    """Поля, які можна впевнено взяти з одного повідомлення. ask — поле, яке асистент щойно питав."""
    raw = (text or '').strip()
    t = norm(raw)
    out = {}
    unit = find_fleet(t)
    mat = find_material(t)
    cat = find_category(t)
    if mat:
        out['type'], out['subject'] = 'material', mat
    elif unit:
        out['type'] = 'transport' if unit.get('cat') == 'trans' and any(w in t for w in TRANSPORT_WORDS) else 'rent'
        out['subject'] = unit['name']
    elif cat:
        out['type'] = 'transport' if cat == 'trans' and any(w in t for w in TRANSPORT_WORDS) else 'rent'
        label = next((c['name'] for c in CAT['cats'] if c.get('id') == cat), None)
        out['subject'] = {'exc': 'Екскаватор', 'amph': 'Екскаватор-амфібія або довга стріла', 'crane': 'Автокран',
                          'bull': 'Бульдозер', 'load': 'Навантажувач', 'road': 'Дорожня техніка',
                          'crush': 'Дробарка або мульчер', 'trans': 'Трал або самоскид'}.get(cat, label or 'Техніка')
        ton = re.search(r'(\d{2,3})\s*т(?:онн?)?\b', t)
        if ton and cat in ('crane', 'trans'):
            out['subject'] += f' {ton.group(1)} т'
        brands = sorted({w for u in CAT['fleet'] for w in re.findall(r'[A-Za-z]{3,}', u.get('name', ''))
                         if re.search(r'(?<![a-z])' + w.lower() + r'(?![a-z])', t)})
        if brands:
            out['subject'] += ' ' + ' / '.join(brands)
    elif any(w in t for w in TRANSPORT_WORDS):
        out['type'] = 'transport'
    if out.get('type') == 'transport' and len(raw) >= 8:      # для перевезення суть — що й звідки/куди: словами клієнта
        out['subject'] = raw[:160]
    if ask == 'subject' and 'subject' not in out and len(raw) >= 3 and not PHONE.search(raw):
        out['subject'] = raw[:160]
    p = parse_place(raw)
    if p:
        out['place'] = p[:160]
    elif ask == 'place' and 2 <= len(raw) <= 160 and not PHONE.search(raw) and not any(w in t for w in SKIP_WORDS):
        out['place'] = raw
    d = parse_date(t, today)
    if d:
        out['date'] = d.isoformat()
    m = re.search(r'(?<!\d)(\d{1,4})\s*(?:год|годин)', t)
    s = re.search(r'(?<!\d)(\d{1,2})\s*змін', t)
    v = re.search(r'(?<!\d)(\d{1,4})\s*(?:м3|м³|куб|тонн|т\b)', t)
    if m:
        out['hours'] = int(m.group(1))
    elif s:
        out['hours'] = 8 * int(s.group(1))
    elif v and (out.get('type') == 'material' or ask == 'hours'):
        out['hours'] = int(v.group(1))
    k = re.search(r'(?<!\d)(\d{1,4})\s*км', t)
    if k:
        out['km'] = int(k.group(1))
    ph, tg = PHONE.search(raw), TG.search(raw)
    if ph:
        out['contact'] = ph.group(0).strip()
        out.setdefault('method', 'phone')
    elif tg:
        out['contact'], out['method'] = tg.group(0), 'telegram'
    for word, meth in (('вайбер', 'viber'), ('viber', 'viber'), ('телеграм', 'telegram'), ('telegram', 'telegram'),
                       ('вотсап', 'whatsapp'), ('ватсап', 'whatsapp'), ('whatsapp', 'whatsapp')):
        if word in t:
            out['method'] = meth
            break
    n = re.search(r"(?:мене звати|моє ім'я|звертайтес[ья] до мене|я\s*[-—–]\s*)\s*([А-ЯІЇЄҐ][а-яіїєґ'’\-]{1,30}(?:\s+[А-ЯІЇЄҐ][а-яіїєґ'’\-]{1,30})?)", raw.translate(APOS))
    if n:
        out['name'] = n.group(1)
    elif ask == 'name' and re.fullmatch(r"[А-ЯІЇЄҐA-Z][а-яіїєґa-z'’\-]{1,30}(?:\s+[А-ЯІЇЄҐA-Z][а-яіїєґa-z'’\-]{1,30}){0,2}", raw):
        out['name'] = raw
    return out


# ─── політика: наміри-питання й заборонене у відповідях ───────────────────────────────────────────────────────
INTENTS = [
    ('price', ('скільки кошт', 'сколько стоит', 'вартість', 'стоимость', 'ціна', 'ціни', 'ціну', 'цена', 'цену', 'прайс', 'почім',
               'почем', 'по чому', 'грн', 'тариф')),
    ('hours', ('графік', 'коли працюєте', 'до котрої', 'цілодобово', 'вихідн', 'режим роботи')),
    ('regions', ('де працюєте', 'где работаете', 'які області', 'куди виїжджаєте', 'виїзд', 'регіон')),
    ('catalog', ('яка техніка є', 'що є', 'яка є техніка', 'які є', 'список техніки', 'каталог', 'парк')),
    ('docs', ('документ', 'сертифікат', 'паспорт якості', 'протокол', 'накладн', 'з пдв', 'безготів', 'рахунок')),
    ('operator', ('оператор', 'машиніст', 'кранівник', 'пальн', 'солярк')),
    ('human', ('людин', 'живою', 'оператора поклич', 'диспетчер', 'менеджер', 'передзвон', 'перезвон')),
    ('thanks', ('дякую', 'спасибі', 'спасибо', 'дяки')),
]


def intent(t):
    for name, words in INTENTS:
        if any(w in t for w in words):
            return name
    return None


INFO = {
    'price': 'Вартість погоджує диспетчер для кожного замовлення: вона залежить від техніки, обсягу, відстані й умов '
             'на об’єкті. Залиште заявку — диспетчер розрахує й зателефонує.',
    'hours': 'Заявку можна залишити цілодобово, тут і зараз. Диспетчер зв’яжеться з вами в робочий час.',
    'docs': 'Документи погоджуємо під замовлення: для матеріалів — протокол або паспорт якості партії, для оплати — '
            'рахунок. Перелік підтверджує диспетчер.',
    'operator': 'Техніку надаємо з оператором і пальним.',
    'human': 'Залиште номер телефону — диспетчер передзвонить у робочий час.',
    'thanks': 'Будь ласка!',
}


def info(name):
    if name == 'human' and CAT.get('phone'):
        return f'Диспетчер: {CAT["phone"]}. Або залиште номер — передзвонимо в робочий час.'
    if name == 'regions':
        regs = ', '.join(CAT['regions']) or 'Полтавська та сусідні'
        return f'Працюємо з Полтави, виїзд в області: {regs}. Можливість виїзду погоджуємо для кожного запиту.'
    if name == 'catalog':
        cats = ', '.join(c['name'].lower() for c in CAT['cats'])
        return f'У каталозі: {cats}; також сипучі матеріали — пісок, щебінь, відсів, ЩПС, бут.'
    return INFO.get(name)


BANNED = [
    re.compile(r'\d[\d\s]*(?:грн|гривень|₴|\$|usd|євро|€)', re.I),        # будь-яка сума
    re.compile(r'(?:ціна|вартість|коштує|коштуватиме)\D{0,20}\d', re.I),
    re.compile(r'гарантуємо наявн|точно є в наявн|вже забронюва|бронь підтвердж', re.I),
    re.compile(r'https?://', re.I),
]


def private_topics():
    """Теми, яких сайт не торкається за рішенням власника: список — в оточенні сервера (ASSIST_PRIVATE_TOPICS, основи
    слів через кому), а не в публічному коді, щоб сам перелік нічого не розкривав."""
    return [w.strip().lower() for w in (os.environ.get('ASSIST_PRIVATE_TOPICS') or '').split(',') if len(w.strip()) >= 3]


def policy_ok(reply):
    if not isinstance(reply, str) or not 2 <= len(reply.strip()) <= 600:
        return False
    if any(b.search(reply) for b in BANNED):
        return False
    low = norm(reply)
    if any(w in low for w in private_topics()):
        return False
    letters = re.findall(r'[A-Za-zА-Яа-яІіЇїЄєҐґ]', reply)
    cyr = sum(1 for c in letters if re.match(r'[А-Яа-яІіЇїЄєҐґ]', c))
    return (bool(letters) and cyr / len(letters) >= .8 and not re.search(r'[ЫыЭэЪъЁё]', reply)
            and not RUSSIAN.search(reply))


RUSSIAN = re.compile(r'(?<![а-яіїєґ])(?:хорошо|какую|какой|какие|что|это|нужно|нужна|пожалуйста|спасибо|сколько|где|когда|'
                     r'будет|вам|ваш[аеу]?|здравствуйте|адрес объекта|телефон для связи)(?![а-яіїєґ])', re.I)


# ─── діалог ────────────────────────────────────────────────────────────────────────────────────────────────────
ORDER = ('type', 'subject', 'place', 'date', 'contact', 'name')
OPTIONAL = {'date', 'name'}
ASK = {
    'type': 'Що потрібно: техніка, сипучі матеріали чи перевезення?',
    'subject': {'rent': 'Яка техніка потрібна або яку роботу треба виконати?',
                'material': 'Який матеріал і скільки — у кубометрах або тоннах?',
                'transport': 'Що перевезти й куди?', 'other': 'Опишіть завдання кількома словами.'},
    'place': 'Де об’єкт: населений пункт і, якщо можна, адреса?',
    'date': 'На яку дату потрібно? Можна приблизно.',
    'contact': 'Залиште номер телефону — диспетчер передзвонить.',
    'name': 'Як до вас звертатися?',
}
TYPE_UA = {'rent': 'оренда техніки', 'material': 'сипучі матеріали', 'transport': 'перевезення', 'other': 'інше'}


def merge(draft, new, today=None):
    """Нове значення перезаписує старе, лише якщо воно проходить ту саму перевірку, що й форма."""
    out = dict(draft)
    for k, v in new.items():
        if v in (None, ''):
            continue
        try:
            if k == 'type' and v in _D.TYPES:
                out[k] = v
            elif k in ('subject', 'place'):
                out[k] = _D.clean(v, 160)
            elif k == 'name':
                out[k] = _D.clean(v, 60)
            elif k == 'date' and (_D.date_allowed(str(v)) if today is None else (
                    re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(v)) and today <= date.fromisoformat(str(v)) <= _D.DATE_MAX)):
                out[k] = str(v)                    # той самий «сьогодні», що й у розборі дати (без розриву опівночі)
            elif k == 'hours':
                out[k] = _D._int(v, 1, 5000)
            elif k == 'km':
                out[k] = _D._int(v, 0, 3000)
            elif k == 'method' and v in _D.METHODS:
                out[k] = v
            elif k == 'contact':
                out[k] = _D._contact(out.get('method') or new.get('method') or 'phone', _D.clean(v, 40))
        except (ValueError, TypeError):
            continue
    if out.get('contact') and not out.get('method'):
        out['method'] = 'phone'
    return out


def missing(draft, skipped):
    return [k for k in ORDER if not draft.get(k) and not (k in OPTIONAL and k in skipped)]


def summary(d):
    rows = [('Запит', TYPE_UA.get(d.get('type'), '')), ('Що', d.get('subject')), ('Де', d.get('place')),
            ('Коли', '.'.join(reversed(d['date'].split('-'))) if d.get('date') else ''),
            ('Обсяг', (f"{d['hours']} " + ('м³/т' if d.get('type') == 'material' else 'год')) if d.get('hours') else ''),
            ('Подача, км', str(d['km']) if d.get('km') else ''), ('Ім’я', d.get('name')), ('Контакт', d.get('contact'))]
    return '\n'.join(f'{k}: {v}' for k, v in rows if v)


def lead(draft, transcript):
    """Тіло для POST /api/lead: ті самі поля, що й у форми; коментар — суть розмови для диспетчера."""
    said = ' / '.join(s.strip() for s in transcript if s and s.strip())
    urgent = any(w in norm(said) for w in URGENT)
    comment = (('ТЕРМІНОВО. ' if urgent else '') + 'Заявка через асистента 24/7. ' + said)[:1000]
    body = {k: draft.get(k, '') for k in ('type', 'subject', 'place', 'date', 'name', 'method', 'contact')}
    body.update({'hours': draft.get('hours') or '', 'km': draft.get('km') if draft.get('km') is not None else '',
                 'comment': comment, 'website': ''})
    return body


def deterministic_reply(draft, skipped, asked_intent):
    head = info(asked_intent) if asked_intent else None
    need = missing(draft, skipped)
    if not need:
        return ((head + '\n\n') if head else '') + 'Перевірте заявку:\n' + summary(draft) + '\n\nНадіслати диспетчеру?', None
    k = need[0]
    q = ASK[k][draft.get('type') or 'other'] if k == 'subject' else ASK[k]
    lead_in = 'Добре. ' if any(draft.get(f) for f in ORDER) and not head else ''
    return ((head + ' ') if head else lead_in) + q, k


# ─── мовна модель (необов'язкова) ──────────────────────────────────────────────────────────────────────────────
API = os.environ.get('ANTHROPIC_BASE_URL', 'https://api.anthropic.com').rstrip('/') + '/v1/messages'
MODEL = os.environ.get('ASSIST_MODEL') or 'claude-sonnet-5-5'   # рішення власника 10.12: збір заявки — не задача рівня Opus
TIMEOUT_S = float(os.environ.get('ASSIST_TIMEOUT_S') or 12)
DAY_CAP = int(os.environ.get('ASSIST_LLM_DAY') or 2000)
_slots = threading.BoundedSemaphore(int(os.environ.get('ASSIST_LLM_PARALLEL') or 3))
_day = {'d': None, 'n': 0}
_day_lock = threading.Lock()

SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['type', 'subject', 'place', 'date', 'hours', 'km', 'name', 'method', 'intent', 'reply'],
    'properties': {
        'type': {'type': 'string', 'enum': ['', 'rent', 'material', 'transport', 'other']},
        'subject': {'type': 'string'}, 'place': {'type': 'string'},
        'date': {'type': 'string', 'description': 'РРРР-ММ-ДД або порожньо'},
        'hours': {'type': 'string', 'description': 'ціле число годин (для матеріалів — м³ або т) або порожньо'},
        'km': {'type': 'string'}, 'name': {'type': 'string'},
        'method': {'type': 'string', 'enum': ['', 'phone', 'telegram', 'viber', 'whatsapp']},
        'intent': {'type': 'string', 'enum': ['', 'price', 'hours', 'regions', 'catalog', 'docs', 'operator', 'human', 'other']},
        'reply': {'type': 'string'},
    },
}


def system_prompt():
    fleet = '; '.join(u['name'] for u in CAT['fleet'])
    mats = '; '.join(m['name'] for m in CAT['materials'])
    regs = ', '.join(CAT['regions'])
    return (
        'Ти — асистент прийому заявок компанії ПЛЕЙНБУД (Полтава): оренда спецтехніки з оператором і пальним, сипучі '
        'матеріали, перевезення техніки тралом. Твоє завдання — за кілька коротких реплік зібрати заявку для диспетчера.\n'
        'Мова: зразкова українська літературна мова, звертання на «ви», ввічливо, по суті, 1–3 речення. Без емодзі, '
        'без канцеляризмів і русизмів. Клієнти часто пишуть суржиком або російською, з помилками й скороченнями — '
        'розумій їх, але відповідай лише українською. Якщо клієнт поспішає чи пише «терміново» — відповідай коротше.\n'
        'Суворо заборонено: називати будь-які ціни чи суми (вартість погоджує лише диспетчер), обіцяти наявність, '
        'терміни чи бронювання, вигадувати техніку поза каталогом, давати посилання, обговорювати теми поза заявкою.\n'
        'Порядок: що потрібно (техніка / матеріал / перевезення) → яка саме → де об’єкт → коли → телефон → ім’я. '
        'Питай лише одне відсутнє поле за раз. Коли все зібрано, коротко перелічи заявку й спитай, чи надіслати.\n'
        'Контакти в тексті клієнта замасковано як [телефон] / [контакт] — це нормально, сам номер уже збережено.\n'
        f'Каталог техніки: {fleet}.\nМатеріали: {mats}.\nОбласті виїзду: {regs}.\n'
        'Поверни JSON за схемою: поля заявки, які клієнт назвав (порожній рядок — якщо не назвав), intent — якщо клієнт '
        'питає про ціну, графік, регіони, каталог, документи, оператора чи людину, і reply — твою відповідь клієнтові.'
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                                  # ключ API не йде за переадресацією


def _safe_api_url(url):
    """Лише HTTPS (або HTTP на loopback — для підставного сервера в тестах); без облікових даних в URL, без file:// тощо."""
    try:
        u = urllib.parse.urlsplit(url)
        if u.username is not None or u.password is not None or not u.hostname:
            return False
        if u.scheme == 'https':
            return True
        return u.scheme == 'http' and (u.hostname == 'localhost' or ipaddress.ip_address(u.hostname).is_loopback)
    except ValueError:
        return False


def _budget_ok(today):
    with _day_lock:
        if _day['d'] != today:
            _day['d'], _day['n'] = today, 0
        if _day['n'] >= DAY_CAP:
            return False
        _day['n'] += 1
        return True


def llm_turn(history, draft, today):
    """Пропозиція моделі або None (немає ключа, межа, тайм-аут, помилка, відмова, невалідний JSON)."""
    key = os.environ.get('ANTHROPIC_API_KEY')
    if not key or os.environ.get('ASSIST_LLM', '1') == '0' or not third_party_allowed():
        return None
    if not _slots.acquire(blocking=False):                # аудит 13.12: спершу слот, потім бюджет — відмова «зайнято»
        return None                                        # не мусить з'їдати денну межу DAY_CAP
    try:
        state = {k: v for k, v in draft.items() if k != 'contact'}
        msgs = [{'role': 'user' if h['role'] == 'user' else 'assistant', 'content': mask(h['text'])[:800]}
                for h in history[-12:] if h.get('text')]
        while msgs and msgs[0]['role'] != 'user':
            msgs.pop(0)
        if not msgs or not _budget_ok(today):            # порожня розмова теж не витрачає бюджет
            return None
        msgs[-1]['content'] += ('\n\n[Стан заявки: ' + json.dumps(state, ensure_ascii=False)
                                + f'; контакт {"є" if draft.get("contact") else "немає"}; сьогодні {today.isoformat()}]')
        body = json.dumps({
            'model': MODEL, 'max_tokens': 2048,
            'system': [{'type': 'text', 'text': system_prompt(), 'cache_control': {'type': 'ephemeral'}}],
            'messages': msgs,
            'output_config': {'effort': 'low', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
            'fallbacks': 'default',
        }, ensure_ascii=False).encode('utf-8')
        if not _safe_api_url(API):
            return None
        req = urllib.request.Request(API, data=body, method='POST', headers={
            'content-type': 'application/json', 'x-api-key': key, 'anthropic-version': '2026-10-21',
            'anthropic-beta': 'server-side-fallback-2026-07-01'})
        opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler, urllib.request.HTTPHandler)
        with opener.open(req, timeout=TIMEOUT_S) as r:
            resp = json.loads(r.read(256 * 1024).decode('utf-8'))
        # 13.12 (аудит CI №7): форма відповіді моделі — дані ззовні. Тіло-список, блок-рядок чи поле-список (intent: [...])
        # раніше давали AttributeError/TypeError поза except → клієнт отримував 400 замість відповіді правил (інваріант 4).
        if not isinstance(resp, dict) or resp.get('stop_reason') not in ('end_turn', None):
            return None
        blocks = resp.get('content')
        text = next((b.get('text') for b in (blocks if isinstance(blocks, list) else [])
                     if isinstance(b, dict) and b.get('type') == 'text'), None)
        data = json.loads(text) if isinstance(text, str) and text else None
        if not isinstance(data, dict):
            return None
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}   # схема — лише рядки
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    finally:
        _slots.release()


# ─── один хід розмови ──────────────────────────────────────────────────────────────────────────────────────────
def turn(req, today=None, use_llm=True):
    """req: {message, history:[{role,text}], draft:{}, skipped:[], ask}. Повертає відповідь для браузера."""
    today = today or _D.kyiv_date()
    msg = _D.clean(req.get('message'), 800, multiline=True)
    hist = [h for h in (req.get('history') or [])[-20:] if isinstance(h, dict) and isinstance(h.get('text'), str)]
    hist = [{'role': 'user' if h.get('role') == 'user' else 'assistant', 'text': h['text'][:800]} for h in hist]
    draft = merge({}, {k: v for k, v in (req.get('draft') or {}).items() if isinstance(k, str)}, today)
    skipped = {s for s in (req.get('skipped') or []) if s in OPTIONAL}
    ask = req.get('ask') if req.get('ask') in ORDER else None
    t = norm(msg)
    if ask in OPTIONAL and any(w in t for w in SKIP_WORDS):
        skipped.add(ask)
    found = extract(msg, today, ask)
    asked = intent(t)
    source = 'rules'
    reply = None
    prop = llm_turn(hist + [{'role': 'user', 'text': msg}], draft, today) if use_llm else None
    draft = merge(draft, found, today)
    if prop:
        # Модель точніша в словах (що саме, де, як звати) — її валідні значення там мають перевагу; формати (дата,
        # обсяг, км, контакт) — лише від правил, модель їх тільки доповнює, якщо правила нічого не знайшли.
        llm_fields = {k: prop.get(k) for k in ('type', 'subject', 'place', 'date', 'hours', 'km', 'name', 'method')}
        draft = merge(draft, {k: v for k, v in llm_fields.items() if k in ('subject', 'place', 'name') or k not in found}, today)
        asked = asked or (prop.get('intent') if prop.get('intent') in dict(INTENTS) else None)
        if policy_ok(prop.get('reply')):
            reply, source = prop['reply'].strip(), 'llm'
    det, next_ask = deterministic_reply(draft, skipped, asked)
    need = missing(draft, skipped)
    if reply is None or not need:          # підсумок перед надсиланням — завжди детермінований, дослівно з полів
        reply, source = det, ('rules' if reply is None or not need else source)
    said = [h['text'] for h in hist if h['role'] == 'user'] + [msg]
    urgent_now = any(w in t for w in URGENT)
    urgent_before = any(w in norm(x) for x in said[:-1] for w in URGENT)
    if source == 'rules':
        if urgent_now and not urgent_before:
            reply = 'Позначаю заявку як термінову. ' + reply.removeprefix('Добре. ')
        if not said[:-1] and re.match(r'(?:добр(?:ий|ого) (?:день|ранку|вечора)|привіт|вітаю|здрастуйте|здравствуйте)', t):
            reply = 'Добрий день! ' + reply.removeprefix('Добре. ')
    if not need and (urgent_now or urgent_before):
        reply = reply.replace('Перевірте заявку:', 'Перевірте заявку (термінова):', 1)
    return {'reply': reply, 'draft': draft, 'skipped': sorted(skipped), 'ask': next_ask, 'ready': not need,
            'missing': need, 'summary': summary(draft) if not need else '', 'source': source,
            'lead': lead(draft, said) if not need else None}
