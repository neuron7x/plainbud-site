#!/usr/bin/env python3
"""SBOM інструментів розробки й перевірки (CycloneDX 1.5, JSON) — NIST SP 800-218 PS.3, мінімальні елементи NTIA.

Рантайм сервера — лише стандартна бібліотека Python (requirements.in): кожен компонент тут — інструмент збірки,
тестів чи аналізу (scope=excluded), не постачається клієнту. Джерела — закріплені файли: requirements.txt і
requirements-sast.txt (sha256 дистрибутивів, pip --require-hashes) та tools/js/package-lock.json (integrity sha512).
Вихід детермінований: без дати й випадкового serialNumber (UUID виводиться з sha256 вхідних файлів) — --check
порівнює побайтно. Запуск: python3 tools/sbom.py [--write|--check]
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'docs' / 'sbom.cdx.json'
PY = ('requirements.txt', 'requirements-sast.txt')
NPM = 'tools/js/package-lock.json'


def python_components(path):
    text = (ROOT / path).read_text(encoding='utf-8')
    out = []
    for m in re.finditer(r'^([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?==([^\s\;]+)(.*?)(?=^\S|\Z)', text, flags=re.M | re.S):
        name, ver = m.group(1).lower(), m.group(2)
        hashes = sorted(set(re.findall(r'sha256:([0-9a-f]{64})', m.group(3))))
        out.append({'type': 'library', 'name': name, 'version': ver, 'scope': 'excluded', 'purl': f'pkg:pypi/{name}@{ver}',
                    'hashes': [{'alg': 'SHA-256', 'content': h} for h in hashes],
                    'properties': [{'name': 'source', 'value': path}]})
    return out


def npm_components():
    lock = json.loads((ROOT / NPM).read_text(encoding='utf-8'))
    out = []
    for key, v in sorted(lock.get('packages', {}).items()):
        if not key:
            continue
        name, ver = key.split('node_modules/')[-1], v.get('version', '')
        integ = v.get('integrity', '')
        hashes = [{'alg': 'SHA-512', 'content': base64.b64decode(integ[7:]).hex()}] if integ.startswith('sha512-') else []
        out.append({'type': 'library', 'name': name, 'version': ver, 'scope': 'excluded',
                    'purl': f"pkg:npm/{name.replace('@', '%40')}@{ver}", 'hashes': hashes,
                    'properties': [{'name': 'source', 'value': NPM}]})
    return out


def bom():
    inputs = b''.join((ROOT / p).read_bytes() for p in (*PY, NPM))
    comps = [c for p in PY for c in python_components(p)] + npm_components()
    return {'bomFormat': 'CycloneDX', 'specVersion': '1.5',
            'serialNumber': f'urn:uuid:{uuid.UUID(hashlib.sha256(inputs).hexdigest()[:32])}', 'version': 1,
            'metadata': {'component': {'type': 'application', 'name': 'plainbud-site',
                                       'description': 'Публічний сайт ТОВ «ПЛЕЙНБУД»; рантайм — лише стандартна бібліотека Python 3'},
                         'properties': [{'name': 'runtime-dependencies', 'value': 'none (Python stdlib only; requirements.in)'},
                                        {'name': 'inputs-sha256', 'value': hashlib.sha256(inputs).hexdigest()}]},
            'components': comps}


def render():
    return json.dumps(bom(), ensure_ascii=False, indent=1, sort_keys=False) + '\n'


def main():
    text = render()
    if '--write' in sys.argv:
        OUT.write_text(text, encoding='utf-8')
        print(f'sbom: {OUT.relative_to(ROOT)} — {len(bom()["components"])} компонентів')
    elif '--check' in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding='utf-8') != text:
            sys.exit('docs/sbom.cdx.json не відповідає закріпленим залежностям — запустіть tools/sbom.py --write')
        print('sbom: OK')
    else:
        sys.stdout.write(text)


if __name__ == '__main__':
    main()
