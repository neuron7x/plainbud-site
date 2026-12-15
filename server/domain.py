"""Домен заявки: очищення, перевірка й нормалізація полів.

Часовий пояс залежить від tzdata. Перевірка дати бере поточний час, якщо момент не передано явно.

Винесено з server/app.py без зміни коду (наказ А1, крок 1). Словники й межі довжин — частина контракту з CRM
(AGENTS.md §1): вид rent|material|transport|other, спосіб зв'язку phone|telegram|viber|whatsapp,
тема 160, місце 160, ім'я 60, контакт 40, коментар 1000.
"""
import re
import unicodedata
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

TYPES = {'rent', 'material', 'transport', 'other'}
METHODS = {'phone', 'telegram', 'viber', 'whatsapp'}


# ─── валідація ───────────────────────────────────────────
CTRL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]')  # Escapes: bidi controls must not sit literally in source.


def clean(v, maxlen, multiline=False):
    if v is None:
        return ''
    if not isinstance(v, (str, int, float)):
        raise ValueError('type')
    s = unicodedata.normalize('NFC', str(v))
    s.encode('utf-8')  # Reject lone JSON \uXXXX surrogates before hashing/storage.
    s = CTRL.sub('', s)
    if not multiline:
        s = re.sub(r'\s+', ' ', s)
    s = s.strip()
    if len(s) > maxlen:
        raise ValueError('length')
    return s


def validate(d, v1=False):
    """Повертає (дані, помилки{поле: повідомлення}). v1=True — ще поля leads/v1 (docs/geo/CRM_LEADS_API.md, перемикач LEADS_V1)."""
    if not isinstance(d, dict):
        return None, {'_': 'Невірний формат запиту.'}
    err, out = {}, {}

    def put(field, fn):
        try:
            out[field] = fn()
        except ValueError:
            err[field] = MSG.get(field, 'Перевірте поле.')

    def safe(v, n):   # S12: скінченні поля й пастка — невалідний тип/довжина = порожнє значення, а не виняток (фаззинг: обрив з'єднання)
        try:
            return clean(v, n)
        except ValueError:
            return None

    hp = safe(d.get('website'), 200)
    if hp is None or hp:                      # honeypot: будь-яке непорожнє чи невалідне значення = бот
        return None, {'_': 'spam'}
    t = safe(d.get('type'), 10) or ''
    if t not in TYPES:
        err['type'] = 'Оберіть тип запиту.'
    out['type'] = t
    put('subject', lambda: clean(d.get('subject'), 160))        # техніка / матеріал / маршрут
    put('hours', lambda: _int(d.get('hours'), 1, 5000))          # годин оренди (або м³/т для матеріалів)
    put('km', lambda: _int(d.get('km'), 0, 3000))                # км подачі / перевезення
    put('place', lambda: clean(d.get('place'), 160))              # об'єкт: місто, адреса
    put('date', lambda: _date(d.get('date')))                    # бажана дата початку
    put('name', lambda: clean(d.get('name'), 60))
    m = safe(d.get('method'), 12) or ''
    if m not in METHODS:
        err['method'] = 'Оберіть спосіб зв\'язку.'
    out['method'] = m
    put('contact', lambda: _contact(m, clean(d.get('contact'), 40)))
    put('comment', lambda: clean(d.get('comment'), 1000, multiline=True))
    if v1:
        _leads_v1(d, out, err, t)

    # семантика за типом запиту
    if t in ('rent', 'material', 'transport') and len(out.get('subject', '')) < 2:
        err['subject'] = MSG_SUBJECT[t]
    if t == 'other' and len(out.get('comment', '')) < 5 and len(out.get('subject', '')) < 2:
        err['comment'] = 'Опишіть завдання кількома словами.'
    return out, err


MSG = {'subject': 'До 160 символів.', 'hours': 'Ціле число від 1 до 5000.', 'km': 'Ціле число від 0 до 3000.',
       'place': 'Місто й адреса — до 160 символів.', 'date': 'Дата у форматі РРРР-ММ-ДД — від сьогодні до 31.12.2099.',
       'name': 'Ім\'я — до 60 символів.', 'contact': 'Перевірте контакт: 0XX XXX XX XX або @нік у Telegram.', 'comment': 'Коментар — до 1000 символів.'}
MSG_SUBJECT = {'rent': 'Вкажіть, яка техніка потрібна.', 'material': 'Вкажіть матеріал і фракцію.', 'transport': 'Вкажіть, що й куди перевезти.'}


def _int(v, lo, hi):
    if v in (None, ''):
        return None
    s = re.sub(r'[\s]', '', clean(v, 8))
    if not s.isdigit() or not lo <= int(s) <= hi:
        raise ValueError
    return int(s)


KYIV = ZoneInfo('Europe/Kyiv')


def kyiv_date(now=None):
    """The business operates on the Kyiv civil date, whatever TZ the host runs in."""
    return (now or datetime.now(timezone.utc)).astimezone(KYIV).date()


# Технічна верхня межа (аудит 2: приймалось 9999-12-31). Не «рік наперед»: золотий вектор контракту з CRM
# (tests/contracts/crm_lead_vector.json, той самий файл у репозиторії CRM) має дату 2099-01-15 — бізнес-горизонт
# потребує погодження з власником і CRM. Той самий поріг — у web/js/site.js (DATE_MAX).
DATE_MAX = date(2099, 12, 31)


def date_allowed(value, now=None):
    if value == '':
        return True
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        return False
    try:
        day, today = datetime.strptime(value, '%Y-%m-%d').date(), kyiv_date(now)
        return today <= day <= DATE_MAX
    except ValueError:
        return False


def _date(v):
    if v in (None, ''):
        return ''
    s = clean(v, 10)
    if not s or not date_allowed(s):  # Whitespace is not an absent date.
        raise ValueError
    return s


def _contact(method, s):
    if not s:
        raise ValueError
    if method == 'telegram' and s.startswith('@'):
        if not re.fullmatch(r'@[A-Za-z0-9_]{5,32}', s):
            raise ValueError
        return s
    digits = re.sub(r'[\s()\-]', '', s)
    # Аудит 13.12 (M3): \d у Python — будь-яка десяткова цифра Unicode, тож «+٣٨٠…» чи «+４４…» проходили дослівно, і CRM
    # отримувала номер не ASCII-цифрами. Десяткові цифри будь-якого письма → ASCII; далі правила лише для [0-9].
    digits = ''.join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in digits)
    if not digits.isascii():
        raise ValueError
    if re.fullmatch(r'0\d{9}', digits):
        digits = '+38' + digits
    if re.fullmatch(r'380\d{9}', digits):
        digits = '+' + digits
    if re.fullmatch(r'\+3800\d{9}', digits):   # FC-3: «+380 0XX…» (зайвий 0 за placeholder) → +380 + 9 цифр
        digits = '+380' + digits[5:]
    if digits.startswith('+380') and not re.fullmatch(r'\+380\d{9}', digits):   # FC-3: +380 — рівно 9 цифр; інші +38x не чіпаються
        raise ValueError
    if not re.fullmatch(r'\+\d{10,15}', digits):
        raise ValueError
    return digits


# ─── leads/v1 (docs/geo/CRM_LEADS_API.md): лише додавання, після comment, порядок фіксований (байти вебхука) ───
V1_SERVICE = {'equipment': 'rent', 'bulk': 'material', 'earthworks': 'other', 'haul': 'transport', 'other': 'other'}
V1_UNITS = {'t', 'm3', 'trip', 'hour', 'shift'}
V1_SOURCES = {'map', 'form'}
V1_BBOX = (44.0, 52.4, 22.0, 40.3)          # lat min/max, lon min/max — материкова Україна, одне число з CRM (15.12)


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError
    f = float(v)
    if f != f or f in (float('inf'), float('-inf')):
        raise ValueError
    return f


def _leads_v1(d, out, err, t):
    """Структурні поля v1 невалідні → 422 (заявку не приймаємо з брехливою точкою); порожні необов'язкові — пропускаємо."""
    svc = d.get('service')
    if svc is None:
        return                                                          # заявка старої форми — v1-полів немає
    if svc not in V1_SERVICE:
        err['service'] = 'Оберіть послугу.'
        return
    if V1_SERVICE[svc] != t:
        err['service'] = 'Послуга не відповідає виду заявки.'
        return
    out['service'] = svc
    q, unit = d.get('quantity'), d.get('unit')
    if q is not None:
        try:
            qf = _num(q)
            if not 0 < qf <= 100000:
                raise ValueError
            out['quantity'] = int(qf) if qf == int(qf) else qf
        except ValueError:
            err['quantity'] = 'Обсяг — число від 0 до 100 000.'
        if unit not in V1_UNITS:
            err['unit'] = 'Оберіть одиницю обсягу.'
        else:
            out['unit'] = unit
    elif unit is not None:
        err['quantity'] = 'Вкажіть обсяг для одиниці.'
    pts = d.get('points')
    if pts is not None:
        clean_pts = []
        if not isinstance(pts, list) or not 1 <= len(pts) <= 2:
            err['points'] = 'Точок на карті — одна або дві.'
        else:
            lat0, lat1, lon0, lon1 = V1_BBOX
            for p in pts:
                try:
                    if not isinstance(p, dict) or p.get('role') not in ('to', 'pickup'):
                        raise ValueError
                    lat, lon = _num(p.get('lat')), _num(p.get('lon'))
                    if not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
                        raise ValueError
                    cp = {'role': p['role'], 'lat': round(lat, 6), 'lon': round(lon, 6)}
                    for k in ('place', 'region', 'katottg'):
                        v = clean(p.get(k), 160)
                        if v:
                            cp[k] = v                                   # порожнє не шлемо (katottg з places.py буває '')
                    clean_pts.append(cp)
                except ValueError:
                    err['points'] = 'Точка поза межами України або невалідна.'
                    break
            roles = [p['role'] for p in clean_pts]
            if 'points' not in err:
                if roles.count('to') != 1 or len(set(roles)) != len(roles):
                    err['points'] = 'Потрібна одна точка «куди».'
                elif 'pickup' in roles and svc != 'haul':
                    err['points'] = 'Точка «звідки забрати» — лише для перевезення техніки.'
                else:
                    out['points'] = clean_pts
    src = d.get('source')
    if src is not None:
        if src in V1_SOURCES:
            out['source'] = src
        else:
            err['source'] = 'Невідоме джерело заявки.'
