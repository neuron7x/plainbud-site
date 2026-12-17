"""Асистент заявок 24/7 (server/assistant.py, POST /api/assist, web/js/assistant.js).

Інваріанти й умови спростування:
(1) розмова звичайними словами доходить до заявки, яку приймає ТА САМА перевірка, що й форма (domain.validate без
    помилок), а коментар каже диспетчеру, що заявка з асистента;
(2) асистент ніколи не називає суми й не торкається тем, закритих власником (ASSIST_PRIVATE_TOPICS), — ні власним
    текстом, ні пропущеним текстом моделі;
(3) номер телефону й Telegram-нік не йдуть до мовної моделі;
(4) мовна модель — лише пропозиція: її невалідні поля відкидаються, її відповідь із ціною замінюється відповіддю
    правил, будь-який збій (5xx, тайм-аут, сміття) → відповідь правил, а не помилка клієнтові;
(5) /api/assist має ті самі бар'єри, що й /api/lead (походження, JSON, розмір, метод), і нічого не зберігає;
(6) у браузері розмова відкривається кнопкою, завершується кнопкою «Надіслати заявку» й дає номер заявки.
"""
import json
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import server.assistant as A
from server import domain

ROOT = Path(__file__).resolve().parent.parent
TODAY = domain.kyiv_date()          # справжній київський день: заявку приймає та сама перевірка форми, що й «сьогодні» сервера
D = lambda n: (TODAY + timedelta(days=n)).isoformat()
NEXT = lambda wd: (TODAY + timedelta(days=(wd - TODAY.weekday()) % 7 or 7)).isoformat()   # найближчий такий день тижня
A.bind(domain, A.load_catalog(ROOT / 'web' / 'js' / 'data.js'))


def talk(lines, use_llm=False):
    st, r = {'history': [], 'draft': {}, 'skipped': [], 'ask': None}, None
    for m in lines:
        r = A.turn({**st, 'message': m}, today=TODAY, use_llm=use_llm)
        st = {'history': st['history'] + [{'role': 'user', 'text': m}, {'role': 'assistant', 'text': r['reply']}],
              'draft': r['draft'], 'skipped': r['skipped'], 'ask': r['ask']}
    return r


@pytest.mark.parametrize('text,expect', [
    ('потрібен екскаватор JCB на 2 зміни у Полтаві, вул. Зіньківська 12',
     {'type': 'rent', 'subject': 'Екскаватор JCB', 'hours': 16, 'place': 'Полтава, вул. Зіньківська 12'}),
    ('Потрібно 20 кубів щебеню 20-40 в Кременчук', {'type': 'material', 'hours': 20, 'place': 'Кременчук'}),
    ('Автокран 25 тонн на п\'ятницю', {'type': 'rent', 'subject': 'Автокран 25 т КрАЗ / МАЗ / КамАЗ', 'date': NEXT(4)}),
    ('Треба перевезти екскаватор тралом з Лубен', {'type': 'transport'}),
    ('завтра, мій номер 067 555 11 22', {'date': D(1), 'contact': '+380675551122', 'method': 'phone'}),
    ('пишіть у телеграм @olegbud_pl', {'contact': '@olegbud_pl', 'method': 'telegram'}),
])
def test_fields_are_recognised_from_plain_words(text, expect):
    d = A.turn({'message': text}, today=TODAY, use_llm=False)['draft']
    for k, v in expect.items():
        assert d.get(k) == v, (k, d)


def test_dialogue_reaches_a_lead_that_the_form_validator_accepts():                              # (1)
    r = talk(['Добрий день, потрібен екскаватор на 2 зміни', 'у Полтаві, вул. Зіньківська 12', 'завтра',
              '067 555 11 22', 'Олег'])
    assert r['ready'] and r['lead'] and 'Надіслати' in r['reply'], r
    data, err = domain.validate(r['lead'])
    assert err == {}, err
    assert data['type'] == 'rent' and data['contact'] == '+380675551122' and data['date'] == D(1)
    assert data['comment'].startswith('Заявка через асистента 24/7.')


def test_optional_fields_can_be_skipped_and_required_cannot():
    r = talk(['потрібен бульдозер', 'Миргород', 'не знаю', '0671234567', 'не скажу'])
    assert r['ready'] and 'date' in r['skipped'] and 'name' in r['skipped'], r
    r = talk(['потрібен бульдозер', 'Миргород', 'не знаю', 'не скажу'])
    assert not r['ready'] and r['ask'] == 'contact', r


@pytest.mark.parametrize('q', ['скільки коштує оренда крана?', 'яка ціна за годину', 'почім пісок'])
def test_price_questions_get_policy_not_a_number(q):                                             # (2)
    r = A.turn({'message': q}, today=TODAY, use_llm=False)
    assert 'диспетчер' in r['reply'] and A.policy_ok(r['reply']), r['reply']


@pytest.mark.parametrize('bad', ['Оренда коштує 1500 грн за годину.', 'Ціна від 900 за зміну', 'Це закрита-тема, тому так.',
                                 'Деталі тут: https://example.com', 'Хорошо, на какую дату?', 'OK, which date do you need?'])
def test_policy_rejects_prices_private_topics_links_and_wrong_language(bad, monkeypatch):         # (2)
    monkeypatch.setenv('ASSIST_PRIVATE_TOPICS', 'закрита-тем, інша тема')
    assert not A.policy_ok(bad)
    monkeypatch.delenv('ASSIST_PRIVATE_TOPICS')
    assert A.policy_ok('Це закрита-тема, тому так.')                          # контроль: без налаштування тема не відсікається


def test_policy_accepts_plain_ukrainian():
    assert A.policy_ok('Добре. На яку дату потрібна техніка?')


def test_contacts_are_masked_before_the_model():                                                  # (3)
    m = A.mask('мій номер 067 555 11 22, ще +38 (050) 123-45-67 або @olegbud_pl')
    assert '555' not in m and '123' not in m and 'olegbud' not in m and m.count('[телефон]') == 2, m


# ─── мовна модель: локальний підставний сервер замість api.anthropic.com ─────────────────────────────────────────
class _Fake(BaseHTTPRequestHandler):
    reply, status, seen = None, 200, []

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        _Fake.seen.append((dict(self.headers), body.decode('utf-8')))
        out = json.dumps(_Fake.reply).encode() if isinstance(_Fake.reply, dict) else (_Fake.reply or b'not json')
        self.send_response(_Fake.status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_llm(monkeypatch):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(A, 'API', f'http://127.0.0.1:{srv.server_port}/v1/messages')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key')
    monkeypatch.setenv('ASSIST_THIRD_PARTY_DISCLOSED', '1')         # власник підтвердив доповнення політики (server/assistant.py)
    monkeypatch.setenv('ASSIST_LLM', '1')
    monkeypatch.setattr(A, '_day', {'d': None, 'n': 0})
    _Fake.seen, _Fake.status = [], 200

    def answer(fields=None, reply='Добре. Де об’єкт?', status=200, raw=None):
        prop = {k: '' for k in A.SCHEMA['required']}
        prop.update(fields or {}, reply=reply)
        _Fake.status = status
        _Fake.reply = raw if raw is not None else {'stop_reason': 'end_turn',
                                                    'content': [{'type': 'text', 'text': json.dumps(prop, ensure_ascii=False)}]}
    yield answer
    srv.shutdown()


def test_model_proposal_is_validated_and_its_reply_used(fake_llm):                                # (4)
    fake_llm({'type': 'rent', 'subject': 'Мініекскаватор для траншеї', 'date': '2020-01-01', 'hours': 'багато'},
             reply='Зрозумів, мініекскаватор для траншеї. Де об’єкт?')
    r = A.turn({'message': 'треба невеликий копач для траншеї під воду, мій номер 067 555 11 22'}, today=TODAY)
    assert r['source'] == 'llm' and r['reply'].startswith('Зрозумів'), r
    assert r['draft']['subject'] == 'Мініекскаватор для траншеї' and 'date' not in r['draft'] and 'hours' not in r['draft']
    assert r['draft']['contact'] == '+380675551122'                         # контакт — від правил, не від моделі
    headers, body = _Fake.seen[-1]
    hl = {k.lower(): v for k, v in headers.items()}
    assert '555' not in body and '11 22' not in body                         # (3) номер не пішов до моделі
    assert hl.get('x-api-key') == 'test-key' and hl.get('anthropic-version') == '2026-10-21', hl
    assert json.loads(body)['output_config']['format']['type'] == 'json_schema'


def test_model_reply_with_a_price_is_replaced_by_rules(fake_llm):                                 # (2)(4)
    fake_llm({'type': 'rent', 'subject': 'Автокран'}, reply='Автокран коштує 2000 грн за годину. Де об’єкт?')
    r = A.turn({'message': 'потрібен автокран'}, today=TODAY)
    assert r['source'] == 'rules' and 'грн' not in r['reply'] and A.policy_ok(r['reply']), r


@pytest.mark.parametrize('status,raw', [(500, b'{}'), (200, b'not json'), (200, json.dumps({'stop_reason': 'refusal', 'content': []}).encode())])
def test_model_failures_fall_back_to_rules(fake_llm, status, raw):                               # (4)
    fake_llm(status=status, raw=raw)
    r = A.turn({'message': 'потрібен бульдозер у Миргороді'}, today=TODAY)
    assert r['source'] == 'rules' and r['draft']['type'] == 'rent' and r['draft']['place'] == 'Миргород', r


MALFORMED = [
    json.dumps([]).encode(),                                                                   # тіло — список
    json.dumps({'stop_reason': 'end_turn', 'content': 'текст'}).encode(),                      # content — рядок
    json.dumps({'stop_reason': 'end_turn', 'content': ['текст']}).encode(),                    # блок — рядок
    json.dumps({'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 7}]}).encode(),
    json.dumps({'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': json.dumps(
        {'intent': ['price'], 'type': ['rent'], 'subject': {'x': 1}, 'reply': ['Де об’єкт?']}, ensure_ascii=False)}]}).encode(),
]


@pytest.mark.parametrize('raw', MALFORMED, ids=['list-body', 'content-str', 'block-str', 'text-int', 'fields-not-str'])
def test_a_malformed_model_answer_never_breaks_the_turn(fake_llm, raw):                          # (4)
    """Аудит CI №7 (13.12): форма відповіді моделі — дані ззовні. Будь-яка неочікувана форма — відповідь правил,
    а не виняток (раніше AttributeError/TypeError → 400 клієнтові)."""
    fake_llm(raw=raw)
    try:
        r = A.turn({'message': 'потрібен бульдозер у Миргороді'}, today=TODAY)
    except Exception as e:  # noqa: BLE001 — сам виняток і є вадою
        raise AssertionError(f'хід розмови впав: {type(e).__name__}: {e}') from None
    assert r['source'] == 'rules' and r['draft']['type'] == 'rent' and r['draft']['place'] == 'Миргород', r


def test_no_key_means_no_network(monkeypatch):
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    monkeypatch.setattr(A, 'API', 'http://127.0.0.1:9/never')
    assert A.llm_turn([{'role': 'user', 'text': 'привіт'}], {}, TODAY) is None


@pytest.mark.parametrize('url,ok', [('https://api.anthropic.com/v1/messages', True), ('http://127.0.0.1:8080/v1/messages', True),
                                    ('http://api.anthropic.com/v1/messages', False), ('file:///etc/passwd', False),
                                    ('https://user:pw@api.anthropic.com/v1/messages', False), ('ftp://x/y', False)])
def test_model_endpoint_must_be_https_or_loopback(url, ok):
    assert A._safe_api_url(url) is ok



def test_the_saved_contact_does_not_reach_the_model_in_the_state_line(fake_llm):                 # (3)
    fake_llm()
    A.llm_turn([{'role': 'user', 'text': 'потрібен екскаватор'}],
               {'type': 'rent', 'contact': '+380675551122', 'method': 'phone'}, TODAY)
    body = _Fake.seen[-1][1]
    assert '5551122' not in body and 'контакт є' in body, body             # модель знає лише, що контакт є


@pytest.mark.parametrize('stop', ['refusal', 'max_tokens'], ids=['refusal', 'max_tokens'])
def test_a_refused_or_cut_answer_is_not_a_proposal_even_if_it_parses(fake_llm, stop):            # (4)
    fake_llm({'type': 'material', 'subject': 'Пісок'}, reply='Зрозумів, пісок. Де об’єкт?')
    _Fake.reply['stop_reason'] = stop
    r = A.turn({'message': 'потрібен бульдозер у Миргороді'}, today=TODAY)
    assert r['source'] == 'rules' and r['draft']['subject'] != 'Пісок', r


def test_the_summary_before_sending_is_built_from_fields_not_from_the_model(fake_llm):            # (4)
    fake_llm(reply='Заявку прийнято, диспетчер уже знає.')
    draft = {'type': 'rent', 'subject': 'Екскаватор', 'place': 'Полтава', 'date': D(1), 'contact': '+380675551122',
             'method': 'phone', 'name': 'Олег'}
    r = A.turn({'message': 'все вірно', 'draft': draft}, today=TODAY)
    assert r['ready'] and r['source'] == 'rules' and r['reply'].startswith('Перевірте заявку:'), r
    assert 'Полтава' in r['reply'] and 'Олег' in r['reply']


def test_policy_rejects_an_overlong_reply():                                                      # (2)
    near = 'Добре. ' * 85                                                    # 594 знаки після strip — ще в межі
    assert A.policy_ok(near) and not A.policy_ok(near + 'Добре.'), len(near + 'Добре.')


class _Moved(BaseHTTPRequestHandler):
    target, hits = '', []

    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.send_response(302)
        self.send_header('Location', _Moved.target)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        _Moved.hits.append(dict(self.headers))
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *a):
        pass


def test_the_api_key_does_not_follow_a_redirect(fake_llm, monkeypatch):                          # (4)
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), _Moved) for _ in range(2)]
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Moved.target, _Moved.hits = f'http://127.0.0.1:{servers[1].server_port}/elsewhere', []
    monkeypatch.setattr(A, 'API', f'http://127.0.0.1:{servers[0].server_port}/v1/messages')
    try:
        r = A.turn({'message': 'потрібен бульдозер у Миргороді'}, today=TODAY)
    finally:
        for srv in servers:
            srv.shutdown()
    assert r['source'] == 'rules' and _Moved.hits == [], _Moved.hits       # переадресація — збій, а не новий адресат ключа

# ─── HTTP ────────────────────────────────────────────────────────────────────────────────────────────────────────
def assist(base, data, origin=True, ctype='application/json', raw=None, method='POST'):
    body = raw if raw is not None else json.dumps(data).encode()
    h = {'Content-Type': ctype}
    if origin:
        h['Origin'] = base if origin is True else origin
    req = urllib.request.Request(base + '/api/assist', body if method == 'POST' else None, h, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def test_endpoint_answers_and_keeps_the_lead_barriers(server):                                    # (5)
    code, j = assist(server['base'], {'message': 'потрібен екскаватор у Полтаві'})
    assert code == 200 and j['ok'] and j['draft']['type'] == 'rent' and j['source'] == 'rules', j
    assert assist(server['base'], {'message': 'x'}, origin=None)[0] == 403
    assert assist(server['base'], {'message': 'x'}, origin='https://evil.example')[0] == 403
    assert assist(server['base'], {'message': 'x'}, ctype='text/plain')[0] == 415
    assert assist(server['base'], None, raw=b'x' * 30000)[0] == 413
    assert assist(server['base'], None, raw=b'{bad')[0] == 400
    assert assist(server['base'], {'message': ''})[0] == 400
    assert assist(server['base'], None, method='GET')[0] == 405


def test_browser_conversation_ends_with_an_accepted_lead(page_factory):                           # (6)
    page = page_factory(1440, 900, reduced=True)
    page.locator('[data-assist]').first.click()
    dlg = page.locator('dialog.ai')
    dlg.wait_for(state='visible')
    box = dlg.locator('.ai__in')
    for line in ['Потрібен екскаватор на 2 зміни', 'Полтава, вул. Зіньківська 12', 'завтра', '067 555 11 22', 'Олег']:
        box.fill(line)
        box.press('Enter')
        page.wait_for_function('n => document.querySelectorAll("dialog.ai .ai__msg--bot:not(.ai__msg--wait)").length >= n',
                               arg=dlg.locator('.ai__msg--me').count() + 1)
    send = dlg.locator('[data-ai="send"]')
    send.wait_for(state='visible')
    send.click()
    ok = dlg.locator('.ai__ok')
    ok.wait_for(state='visible')
    assert 'прийнято' in ok.text_content() and 'PBT-' in ok.text_content()


# ─── ітерації 10.12 (вечір): аудиторія — українські замовники спецтехніки ────────────────────────────────────────
@pytest.mark.parametrize('text,expect', [
    ('мій номер +380 67 555 11 22', {'contact': '+380675551122'}),                     # міжнародний формат без нуля
    ('380675551122', {'contact': '+380675551122'}),
    ('нужен экскаватор в Полтаве на сегодня', {'type': 'rent', 'place': 'Полтава', 'date': D(0)}),   # суржик/рос.
    ('песок 10 кубов в Кременчуг послезавтра', {'type': 'material', 'hours': 10, 'place': 'Кременчук', 'date': D(2)}),
    ('погрузчик на пятницу', {'type': 'rent', 'subject': 'Навантажувач', 'date': NEXT(4)}),
])
def test_ukrainian_audience_inputs_are_understood(text, expect):
    d = A.turn({'message': text}, today=TODAY, use_llm=False)['draft']
    for k, v in expect.items():
        assert d.get(k) == v, (k, d)


def test_replies_stay_ukrainian_for_russian_input():
    r = A.turn({'message': 'сколько стоит кран?'}, today=TODAY, use_llm=False)
    assert A.policy_ok(r['reply']) and 'диспетчер' in r['reply'], r['reply']


def test_urgency_is_acknowledged_and_flagged_for_the_dispatcher():
    r = talk(['Терміново потрібен екскаватор', 'Полтава', 'сьогодні', '0675551122', 'Іван'])
    assert r['ready'] and '(термінова)' in r['reply'], r['reply']
    assert r['lead']['comment'].startswith('ТЕРМІНОВО. Заявка через асистента 24/7.'), r['lead']['comment']
    first = A.turn({'message': 'Терміново потрібен екскаватор'}, today=TODAY, use_llm=False)
    assert first['reply'].startswith('Позначаю заявку як термінову.'), first['reply']
    calm = talk(['потрібен екскаватор', 'Полтава', 'завтра', '0675551122', 'Іван'])
    assert not calm['lead']['comment'].startswith('ТЕРМІНОВО')                        # контроль


def test_human_request_gives_the_dispatcher_number_and_greeting_is_answered():
    r = A.turn({'message': 'можна з живою людиною?'}, today=TODAY, use_llm=False)
    assert '067 555 03 17' in r['reply'], r['reply']
    g = A.turn({'message': 'Добрий день'}, today=TODAY, use_llm=False)
    assert g['reply'].startswith('Добрий день!') and A.policy_ok(g['reply']), g['reply']


def test_default_model_is_the_owner_choice():
    assert A.MODEL == 'claude-sonnet-5-5' or A.os.environ.get('ASSIST_MODEL')
