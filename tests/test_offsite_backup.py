"""Копія заявок поза ноутбуком (ops/offsite_backup.py): лише в зашифроване сховище, лише цілий знімок, звірка після
відправки, у сховищі — KEEP найновіших; підставний rclone моделює сховище як теку."""
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'ops' / 'offsite_backup.py'

FAKE = r'''#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
store, cfg = Path(os.environ['FAKE_STORE']), json.loads(os.environ['FAKE_CONFIG'])
a = sys.argv[1:]
open(os.environ['FAKE_LOG'], 'a').write(' '.join(a) + '\n')
def local(remote):
    name, path = remote.split(':', 1)
    return store / name / path
if a[:2] == ['listremotes', '--long']:
    print('\n'.join(f'{n}: {v["type"]}' for n, v in cfg.items()))
elif a[0] == 'copyto':
    dst = local(a[2]); dst.parent.mkdir(parents=True, exist_ok=True)
    data = Path(a[1]).read_bytes()
    dst.write_bytes(data[:-1] if os.environ.get('FAKE_TRUNCATE') else data)
elif a[0] == 'lsjson':
    d = local(a[1])
    print(json.dumps([{'Name': p.name, 'Size': p.stat().st_size} for p in sorted(d.iterdir())] if d.exists() else []))
elif a[0] == 'deletefile':
    local(a[1]).unlink()
else:
    sys.exit(3)
'''


def _snapshot(directory, stamp):
    path = directory / f'leads-{stamp}-000000001.db'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE leads(id INTEGER PRIMARY KEY)')
        c.execute('INSERT INTO leads VALUES (1)')
    return path


def _env(tmp_path, remote='safe:plainbud/leads', rtype='crypt', **extra):
    assert TOOL.is_file(), 'немає ops/offsite_backup.py'
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / 'rclone'
    fake.write_text(FAKE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    backups = tmp_path / 'backups'
    backups.mkdir(exist_ok=True)
    return {**os.environ, 'RCLONE': str(fake), 'FAKE_STORE': str(tmp_path / 'store'),
            'FAKE_CONFIG': json.dumps({'safe': {'type': rtype}, 'plain': {'type': 'drive'}}),
            'FAKE_LOG': str(tmp_path / 'log'), 'OFFSITE_REMOTE': remote, 'BACKUP_DIR': str(backups),
            'PBT_DATA_DIR': str(tmp_path / 'data'), **extra}


def _run(env):
    return subprocess.run([sys.executable, str(TOOL)], env=env, capture_output=True, text=True)


def test_the_newest_whole_snapshot_goes_to_the_encrypted_store_and_only_ours_are_rotated(tmp_path):
    env = _env(tmp_path, OFFSITE_KEEP='2')
    backups = Path(env['BACKUP_DIR'])
    stamps = ['20261218-030000', '20261218-150000', '20261219-030000']
    remote = tmp_path / 'store' / 'safe' / 'plainbud' / 'leads'
    remote.mkdir(parents=True)
    (remote / 'notes.txt').write_text('чужий файл')                       # не наш — не чіпати
    for stamp in stamps:
        _snapshot(backups, stamp)
        run = _run(env)
        assert run.returncode == 0, run.stderr
    names = sorted(p.name for p in remote.iterdir())
    assert names == ['leads-20261218-150000-000000001.db', 'leads-20261219-030000-000000001.db', 'notes.txt']
    assert (remote / names[1]).read_bytes() == (backups / names[1]).read_bytes()


def test_only_an_encrypted_remote_is_accepted(tmp_path):
    for i, (remote, rtype) in enumerate((('plain:leads', 'crypt'), ('safe:leads', 'drive'), ('not a remote', 'crypt'))):
        env = _env(tmp_path / f'case{i}', remote=remote, rtype=rtype)
        _snapshot(Path(env['BACKUP_DIR']), '20261218-030000')
        run = _run(env)
        assert run.returncode == 1 and 'offsite FAIL' in run.stderr, (remote, rtype)
        assert 'copyto' not in (Path(env['FAKE_LOG']).read_text() if Path(env['FAKE_LOG']).exists() else ''), remote


def test_a_truncated_upload_or_a_corrupt_snapshot_fails_loudly(tmp_path):
    env = _env(tmp_path, FAKE_TRUNCATE='1')
    _snapshot(Path(env['BACKUP_DIR']), '20261218-030000')
    run = _run(env)
    assert run.returncode == 1 and 'у сховищі' in run.stderr
    env2 = _env(tmp_path / 'b')
    (Path(env2['BACKUP_DIR']) / 'leads-20261218-030000-000000001.db').write_bytes(b'not a database' * 100)
    run = _run(env2)
    assert run.returncode == 1 and 'offsite FAIL' in run.stderr
    assert 'copyto' not in (Path(env2['FAKE_LOG']).read_text() if Path(env2['FAKE_LOG']).exists() else '')
