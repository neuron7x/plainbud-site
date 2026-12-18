#!/usr/bin/env python3
"""Копія заявок поза ноутбуком: найновіший знімок ops/backup.py → зашифроване сховище через rclone (аудит 18.12:
усі копії лежали на тому самому диску — помре диск, зникнуть і заявки, і копії).

Fail-closed, бо в знімку — персональні дані клієнтів (ЗУ 2297-VI):
- місце призначення — лише rclone-remote типу `crypt` (шифрування на ноутбуці до відправки); інший тип → відмова;
- знімок перед відправкою проходить PRAGMA integrity_check (лише читання);
- після відправки розмір у сховищі звіряється з локальним; розбіжність → код 1 (тривога OnFailure);
- у сховищі лишаються KEEP найновіших знімків з іменем, яке дає ops/backup.py; чужі файли не чіпаються.
Без ~/.config/plainbud-site/offsite.env (OFFSITE_REMOTE=назва-crypt-remote:шлях) юніт пропускається.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from statepath import state_dir  # noqa: E402

SNAPSHOT = re.compile(r'leads-\d{8}-\d{6}-\d{9}\.db')            # ті самі імена, що дає ops/backup.py
REMOTE = re.compile(r'([A-Za-z0-9_-]{1,64}):([A-Za-z0-9_./-]{0,200})')


class OffsiteError(RuntimeError):
    pass


def rclone(*args, timeout=600):
    done = subprocess.run([os.environ.get('RCLONE', 'rclone'), *args], capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise OffsiteError(f'rclone {args[0]}: {done.stderr.strip()[:200]}')
    return done.stdout


def newest_snapshot(directory):
    snaps = sorted(p for p in Path(directory).glob('leads-*.db') if SNAPSHOT.fullmatch(p.name))
    if not snaps:
        raise OffsiteError(f'немає знімків у {directory}')
    snap = snaps[-1]
    with closing(sqlite3.connect(f'file:{snap}?mode=ro', uri=True)) as c:
        if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise OffsiteError(f'знімок {snap.name} пошкоджений')
    return snap


def run(target, directory, keep):
    m = REMOTE.fullmatch(target or '')
    if not m:
        raise OffsiteError('OFFSITE_REMOTE: очікується «назва:шлях»')
    name, path = m.groups()
    # listremotes --long — назва й тип без секретів (config dump віддав би паролі всіх remote; рецензія PR 298)
    types = dict(line.split(None, 1) for line in rclone('listremotes', '--long').splitlines() if line.strip())
    remote_type = types.get(name + ':', '').strip() or None
    if remote_type != 'crypt':
        raise OffsiteError(f'remote {name!r} має тип {remote_type!r}, а не crypt — дані клієнтів лише зашифровано')
    base = f'{name}:{path}'.rstrip('/') + '/'
    snap = newest_snapshot(directory)
    rclone('copyto', str(snap), base + snap.name)
    listed = {e['Name']: e for e in json.loads(rclone('lsjson', base))}
    got = listed.get(snap.name, {}).get('Size')
    if got != snap.stat().st_size:
        raise OffsiteError(f'{snap.name}: у сховищі {got} Б, локально {snap.stat().st_size} Б')
    ours = sorted(n for n in listed if SNAPSHOT.fullmatch(n))
    for old in ours[:-keep] if len(ours) > keep else []:
        rclone('deletefile', base + old)
    return snap.name, len(ours[-keep:])


def main():
    try:
        keep = int(os.environ.get('OFFSITE_KEEP') or 14)
    except ValueError:
        keep = 0
    if keep < 1:
        print('offsite FAIL: OFFSITE_KEEP must be positive', file=sys.stderr)
        return 1
    directory = Path(os.environ.get('BACKUP_DIR') or state_dir() / 'backups')
    try:
        name, kept = run(os.environ.get('OFFSITE_REMOTE'), directory, keep)
    except (OffsiteError, OSError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
        print(f'offsite FAIL: {exc}', file=sys.stderr)
        return 1
    print(f'offsite OK: {name}; у сховищі {kept} знімків')
    return 0


if __name__ == '__main__':
    sys.exit(main())
