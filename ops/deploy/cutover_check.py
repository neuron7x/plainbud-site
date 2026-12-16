#!/usr/bin/env python3
"""Go / No-Go після перемикання DNS (Production Readiness Review, Google SRE ch. 27): перевірка публічного сайту ЗЗОВНІ.

    cutover_check.py --domain plainbud.com.ua --ip <IPv4 VPS> [--ip <IPv6>] [--www] [--json]

Кожна перевірка — вимірювання з умовою провалу; вердикт GO лише коли провалів 0 (код 0), інакше NO-GO (код 1).
Заявок не створює (адресу заявки перевіряє GET → 405), даних клієнтів не читає. Лише stdlib.
"""
import argparse
import datetime
import http.client
import json
import re
import socket
import ssl
import sys

MIN_CERT_DAYS = 30            # Let's Encrypt оновлює за 30 днів до кінця; менше — автооновлення зламане
MIN_HSTS_S = 31536000         # ≥ 1 рік (ASVS V3.4.1); застосунок дає 2 роки
SECURITY_HEADERS = ('Content-Security-Policy', 'X-Content-Type-Options', 'X-Frame-Options', 'Referrer-Policy')


def evaluate(o, domain, ips, www):
    """Спостереження → список (перевірка, ok, деталь). Чиста функція — тестується без мережі."""
    out = []
    got = set(o.get('resolved') or [])
    out.append(('dns', bool(got) and got <= set(ips) and bool(got & set(ips)), f'{sorted(got)} ⊆ {sorted(ips)}'))
    days = o.get('cert_days')
    out.append(('tls', o.get('tls_ok') is True and days is not None and days >= MIN_CERT_DAYS and o.get('cert_names_ok') is True,
                f"ланцюг={o.get('tls_ok')} днів={days} SAN={o.get('cert_names_ok')}"))
    redirect = o.get('http_redirect') or (None, '')
    out.append(('http→https', redirect[0] in (301, 308) and redirect[1].startswith(f'https://{domain}/'), f'{redirect}'))
    m = re.search(r'max-age=(\d+)', o.get('hsts') or '')
    out.append(('hsts', bool(m) and int(m.group(1)) >= MIN_HSTS_S, o.get('hsts') or 'немає'))
    out.append(('health', o.get('health') == (200, True), f"{o.get('health')}"))
    missing = [h for h in SECURITY_HEADERS if h not in (o.get('headers') or {})]
    out.append(('заголовки безпеки', not missing, f'бракує: {missing}' if missing else 'усі'))
    out.append(('адреса заявки', o.get('lead_get') == 405, f"GET /api/lead → {o.get('lead_get')} (очікувано 405)"))
    out.append(('canonical', o.get('canonical') == f'https://{domain}/', f"{o.get('canonical')}"))
    if www:
        w = o.get('www_redirect') or (None, '')
        out.append(('www→домен', w[0] in (301, 308) and w[1] == f'https://{domain}/x?y=1', f'{w}'))
    return out


def _request(host, path, tls=True, method='GET'):
    conn = (http.client.HTTPSConnection(host, timeout=15, context=ssl.create_default_context()) if tls
            else http.client.HTTPConnection(host, timeout=15))
    try:
        conn.request(method, path, headers={'User-Agent': 'plainbud-cutover-check'})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read(200000)
    finally:
        conn.close()


def observe(domain, www):
    o = {}
    try:
        o['resolved'] = sorted({a[4][0] for a in socket.getaddrinfo(domain, 443, proto=socket.IPPROTO_TCP)})
    except OSError:
        o['resolved'] = []
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=15) as raw, ctx.wrap_socket(raw, server_hostname=domain) as s:
            cert = s.getpeercert()
        o['tls_ok'] = True
        end = datetime.datetime.fromtimestamp(ssl.cert_time_to_seconds(cert['notAfter']), datetime.timezone.utc)
        o['cert_days'] = (end - datetime.datetime.now(datetime.timezone.utc)).days
        names = {v for k, v in cert.get('subjectAltName', ()) if k == 'DNS'}
        o['cert_names_ok'] = domain in names and (not www or f'www.{domain}' in names)
    except (OSError, ssl.SSLError, ValueError):
        o['tls_ok'] = False
    try:
        st, h, _ = _request(domain, '/', tls=False)
        o['http_redirect'] = (st, h.get('Location', ''))
    except OSError:
        pass
    try:
        st, h, body = _request(domain, '/')
        o['hsts'], o['headers'] = h.get('Strict-Transport-Security'), h
        m = re.search(rb'<link rel="canonical" href="([^"]+)"', body)
        o['canonical'] = m.group(1).decode() if m else None
        st, _, body = _request(domain, '/api/health')
        o['health'] = (st, json.loads(body or b'{}').get('ok') is True)
        o['lead_get'] = _request(domain, '/api/lead')[0]
    except (OSError, ssl.SSLError, ValueError):
        pass
    if www:
        try:
            st, h, _ = _request(f'www.{domain}', '/x?y=1')
            o['www_redirect'] = (st, h.get('Location', ''))
        except (OSError, ssl.SSLError):
            pass
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--domain', required=True)
    ap.add_argument('--ip', action='append', required=True, help='очікувана адреса VPS (можна кілька: IPv4, IPv6)')
    ap.add_argument('--www', action='store_true', help='перевірити переадресацію www.<домен> (PBT_WWW_REDIRECT=1)')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--skip', action='append', default=[], choices=['canonical'],
                    help='пропустити перевірку (лише canonical — до PR з url у business.json); пропуск видно у висновку')
    a = ap.parse_args(argv)
    results = [(c, None if c in a.skip else ok, d) for c, ok, d in evaluate(observe(a.domain, a.www), a.domain, a.ip, a.www)]
    verdict = 'GO' if all(ok is not False for _, ok, _ in results) else 'NO-GO'
    if a.skip and verdict == 'GO':
        verdict = 'GO (крім: ' + ', '.join(a.skip) + ')'
    if a.json:
        print(json.dumps({'verdict': verdict, 'checks': [{'check': c, 'ok': ok, 'detail': d} for c, ok, d in results]},
                         ensure_ascii=False, indent=1))
    else:
        for c, ok, d in results:
            print(f"{'ПРОПУЩЕНО' if ok is None else 'OK ' if ok else 'ВАДА'} {c}: {d}")
        print(verdict)
    return 0 if verdict.startswith('GO') else 1


if __name__ == '__main__':
    sys.exit(main())
