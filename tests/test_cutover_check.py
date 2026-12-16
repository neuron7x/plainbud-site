"""ops/deploy/cutover_check.py — Go/No-Go після перемикання DNS: кожна вада валить вердикт, повний набір — GO."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'ops/deploy/cutover_check.py'
D, IP = 'plainbud.com.ua', '203.0.113.7'


def _mod():
    assert TOOL.is_file(), 'ops/deploy/cutover_check.py відсутній'
    spec = importlib.util.spec_from_file_location('cutover_check', TOOL)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


GOOD = {'resolved': [IP], 'tls_ok': True, 'cert_days': 89, 'cert_names_ok': True,
        'http_redirect': (308, f'https://{D}/'), 'hsts': 'max-age=63072000; includeSubDomains',
        'health': (200, True), 'lead_get': 405, 'canonical': f'https://{D}/',
        'headers': {h: 'x' for h in ('Content-Security-Policy', 'X-Content-Type-Options', 'X-Frame-Options', 'Referrer-Policy')},
        'www_redirect': (308, f'https://{D}/x?y=1')}


def test_full_good_observation_is_go_including_www():
    m = _mod()
    res = m.evaluate(GOOD, D, [IP], www=True)
    assert all(ok for _, ok, _ in res), [r for r in res if not r[1]]
    assert len(res) == 9


def test_each_single_defect_turns_the_verdict_into_no_go():
    m = _mod()
    defects = {'resolved': ['198.51.100.1'], 'tls_ok': False, 'cert_days': 12, 'cert_names_ok': False,
               'http_redirect': (200, ''), 'hsts': 'max-age=300', 'health': (503, False), 'lead_get': 404,
               'canonical': None, 'headers': {'X-Frame-Options': 'DENY'}, 'www_redirect': (308, f'https://www.{D}/')}
    for key, bad in defects.items():
        res = m.evaluate({**GOOD, key: bad}, D, [IP], www=True)
        assert not all(ok for _, ok, _ in res), key
    assert not all(ok for _, ok, _ in m.evaluate({**GOOD, 'resolved': [IP, '198.51.100.9']}, D, [IP], www=False))  # зайва адреса


def test_unresolvable_domain_is_no_go_not_a_crash():
    """Негативний контроль на реальній мережевій частині: неіснуючий домен → NO-GO (код 1), без винятку."""
    m = _mod()
    assert m.main(['--domain', 'cutover-check.invalid', '--ip', IP, '--json']) == 1
