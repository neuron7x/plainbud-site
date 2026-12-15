"""leads/v1 (docs/geo/CRM_LEADS_API.md, чернетка #233): поля service/quantity/unit/points/source лише додаванням, за
перемикачем LEADS_V1 (типово вимкнено). Золотий вектор tests/contracts/crm_lead_vector_v1.json — байт-у-байт копія
в репо CRM (sha256 файлу 52559d42…); сайт мусить відправити рівно ці байти з рівно цим підписом."""
import hashlib
import hmac
import json
from pathlib import Path

import pytest

from test_leads import Stub, srv, wait_for  # noqa: F401

ROOT = Path(__file__).resolve().parent
VECTOR = json.loads((ROOT / 'contracts' / 'crm_lead_vector_v1.json').read_text(encoding='utf-8'))
WIRE, SECRET, PATH = VECTOR['body'].encode('utf-8'), VECTOR['secret'], VECTOR['path']
FORM = {k: v for k, v in json.loads(WIRE).items() if k not in ('id', 'site', 'hours', 'km', 'date', 'name')}


def _deliver(srv, lead, **env):
    stub = Stub(())
    server = srv(LEAD_WEBHOOK_URL=stub.url + PATH, LEAD_WEBHOOK_SECRET=SECRET, **env)
    answer = server.post(lead, 'k-v1-000000001')
    if answer[0] == 201:
        wait_for(lambda: len(stub.hits) >= 1 and server.rows("SELECT 1 FROM outbox WHERE status != 'pending'"))
    stub.close()
    return answer, stub.hits


def test_the_v1_vector_file_is_the_pinned_crm_copy():
    raw = (ROOT / 'contracts' / 'crm_lead_vector_v1.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest().startswith('52559d42df85a82b')      # той самий файл, що в CRM T12
    assert hmac.new(SECRET.encode(), WIRE, hashlib.sha256).hexdigest() == VECTOR['signature']
    assert (len(WIRE), VECTOR['signature'][:16]) == (712, '969c8bd49f73fa60')


def test_with_leads_v1_on_the_crm_gets_exactly_the_vector_bytes(srv):
    answer, hits = _deliver(srv, FORM, LEADS_V1='1')
    assert answer[0] == 201, answer
    (path, body, headers), = hits
    assert path == PATH and body == WIRE, body.decode()[-200:]
    assert {k.lower(): v for k, v in headers.items()}['x-pbt-signature'] == VECTOR['signature']


def test_with_leads_v1_off_v1_fields_are_dropped_and_the_old_contract_holds(srv):
    answer, hits = _deliver(srv, FORM)
    assert answer[0] == 201, answer
    sent = json.loads(hits[0][1])
    assert not {'service', 'quantity', 'unit', 'points', 'source'} & set(sent), sent
    assert tuple(sent)[-1] == 'site'


@pytest.mark.parametrize('patch,field', [
    ({'points': [{'role': 'to', 'lat': 55.75, 'lon': 37.6}]}, 'points'),                         # поза межами України
    ({'points': [{'role': 'to', 'lat': 'NaN', 'lon': 33.4}]}, 'points'),                         # не число
    ({'points': [{'role': 'to', 'lat': 49.0, 'lon': 33.4}] * 3}, 'points'),                      # більше двох
    ({'points': [{'role': 'pickup', 'lat': 49.0, 'lon': 33.4}]}, 'points'),                      # немає «куди»
    ({'service': 'bulk', 'type': 'material', 'subject': 'Пісок'}, 'points'),                     # pickup не для haul
    ({'service': 'bulk'}, 'service'),                                                            # послуга ≠ type
    ({'quantity': 0}, 'quantity'),
    ({'unit': 'km'}, 'unit'),
], ids=['outside-ukraine', 'nan', 'three-points', 'no-to', 'pickup-not-haul', 'service-type-mismatch', 'zero-qty', 'bad-unit'])
def test_invalid_v1_structure_is_422_and_nothing_is_stored(srv, patch, field):
    stub = Stub(())
    server = srv(LEAD_WEBHOOK_URL=stub.url + PATH, LEAD_WEBHOOK_SECRET=SECRET, LEADS_V1='1')
    code, body, _ = server.post({**FORM, **patch}, 'k-v1-bad-0000001')
    stub.close()
    assert code == 422 and field in body.get('fields', {}), (code, body)
    assert server.rows('SELECT count(*) FROM leads') == [(0,)]


def test_empty_optional_point_names_are_omitted_not_sent_empty(srv):
    pts = [{'role': 'to', 'lat': 49.068, 'lon': 33.42, 'place': '', 'region': 'Полтавська область', 'katottg': ''}]
    answer, hits = _deliver(srv, {**FORM, 'service': 'equipment', 'type': 'rent', 'subject': 'Екскаватор', 'unit': 'shift',
                                  'points': pts}, LEADS_V1='1')
    assert answer[0] == 201, answer
    assert json.loads(hits[0][1]).get('points') == [{'role': 'to', 'lat': 49.068, 'lon': 33.42, 'region': 'Полтавська область'}]


def test_telegram_notice_never_carries_point_coordinates():
    from server import outbox
    assert {'points', 'attribution'} <= getattr(outbox, 'TG_PRIVATE', frozenset())
    src = (ROOT.parent / 'server' / 'outbox.py').read_text(encoding='utf-8')
    assert 'k not in TG_PRIVATE' in src                                      # фільтр стоїть саме у складанні тексту Telegram
