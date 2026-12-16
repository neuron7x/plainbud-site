"""Telegram delivery must preserve full accepted Unicode input without URL-encoding expansion."""
import json
from pathlib import Path
import urllib.request

from test_leads import LEAD, Stub, srv, wait_for  # noqa: F401


def test_valid_maximum_emoji_fields_reach_telegram_once(srv):
    # A 16384-byte form-urlencoded child cap used to reject this valid lead.
    # Send UTF-8 JSON as a browser would, not Python json.dumps ASCII escapes.
    emoji = '🧠'
    valid = {**LEAD, 'subject': emoji * 160, 'place': emoji * 160,
             'name': emoji * 60, 'comment': emoji * 1000}
    receiver = Stub()
    try:
        server = srv(TELEGRAM_BOT_TOKEN='123:abc', TELEGRAM_CHAT_ID='42', TELEGRAM_DETAIL='full',
                     TELEGRAM_API_BASE=receiver.url, DELIVERY_MAX_ATTEMPTS='2',
                     DELIVERY_TIMEOUT='2')
        # Independently reproduce the original 16-KiB failure from the same
        # accepted Unicode fields before testing the fixed real transport.
        from urllib.parse import urlencode
        old_text = "Заявка LA-000001\n" + "\n".join(
            f"{key}: {value}" for key, value in valid.items() if value not in (None, ""))
        legacy = urlencode({'chat_id': '42', 'text': old_text[:4000]}).encode()
        assert len(legacy) > 16384
        raw = json.dumps(valid, ensure_ascii=False).encode('utf-8')
        assert len(raw) < 8192
        request = urllib.request.Request(
            server.base + '/api/lead', raw,
            {'Origin': server.base, 'Content-Type': 'application/json',
             'Idempotency-Key': 'k-telegram-emoji-0001'}, method='POST')
        with urllib.request.urlopen(request, timeout=8) as result:
            assert result.status == 201
            accepted = json.loads(result.read())
            assert accepted['ok'] is True
        assert wait_for(
            lambda: server.rows(
                "SELECT status, attempts FROM outbox WHERE channel='telegram'"
            ) == [('delivered', 1)] or None, timeout=8
        ), server.rows("SELECT status, attempts, last_error FROM outbox")
        assert server.rows("SELECT count(*) FROM leads") == [(1,)]
        lead_id = server.rows("SELECT id FROM leads")[0][0]
        assert accepted['ref'] == f'PBT-{lead_id:06d}'
        assert len(receiver.hits) == 1
        path, body, headers = receiver.hits[0]
        assert path == '/bot123:abc/sendMessage'
        assert headers['Content-Type'] == 'application/json'
        assert len(body) < 16384  # Original child cap remains enforced.
        message = json.loads(body)
        assert message['chat_id'] == '42'
        canonical = json.loads((Path(__file__).resolve().parent.parent / 'config/business.json').read_text(encoding='utf-8'))
        assert message['text'].splitlines()[0] == f"{canonical['brand']['name']} · заявка №{lead_id:06d}"
        assert emoji * 160 in message['text']
        assert emoji * 1000 in message['text']
        assert len(message['text']) <= 4000
        assert '%F0%9F' not in body.decode('utf-8')
    finally:
        receiver.close()


def test_a_multiline_comment_cannot_forge_a_field_line_in_the_operator_message(srv):  # noqa: F811
    """Аудит 12.12 (CWE-117): коментар зберігає переноси рядків, а повідомлення оператору — рядки «поле: значення». Рядок
    коментаря «contact: …» виглядав як другий контакт заявки. Тепер продовження коментаря має відступ."""
    forged = {**LEAD, 'comment': 'ок\ncontact: +380991112233\r\nname: Бухгалтерія\u2028method: viber'}
    receiver = Stub()
    try:
        server = srv(TELEGRAM_BOT_TOKEN='123:abc', TELEGRAM_CHAT_ID='42', TELEGRAM_DETAIL='full', TELEGRAM_API_BASE=receiver.url, DELIVERY_TIMEOUT='2')
        assert server.post(forged, 'k-telegram-forge-01')[0] == 201
        assert wait_for(lambda: len(receiver.hits) == 1 or None, timeout=8), server.rows('SELECT status, last_error FROM outbox')
    finally:
        receiver.close()
    text = json.loads(receiver.hits[0][1])['text']
    starts = [line.split(':', 1)[0] for line in text.splitlines()[1:] if not line.startswith(' ')]
    assert starts.count('contact') == 1 and starts.count('name') <= 1 and starts.count('method') == 1, text   # кожне поле — один раз
    assert '\n  contact: +380991112233\n  name: Бухгалтерія\n  method: viber' in text, text
    assert 'comment: ок\n' in text and [line for line in text.splitlines() if line.startswith('contact: ')] == ['contact: +380671234567'], text
