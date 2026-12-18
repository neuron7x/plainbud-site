#!/usr/bin/env python3
"""Fail-closed, collision-safe SQLite online backup of accepted leads and outbox.

A snapshot is only successful after SQLite integrity_check, an atomic
create-only publish, and retention. No existing snapshot is ever overwritten.
One backup at a time per directory: a kernel lock, released even by SIGKILL, makes
removing interrupted residue and pruning old snapshots safe. A second run exits 2.
"""
import fcntl
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from statepath import lead_db, state_dir  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = state_dir()
DB = lead_db()
OUT = Path(os.environ.get('BACKUP_DIR') or STATE / 'backups')
KEEP = int(os.environ.get('BACKUP_KEEP') or 14)
SNAPSHOT = re.compile(r'leads-\d{8}-\d{6}-\d{9}\.db')   # ім'я, яке дає цей скрипт (час + наносекунди)


def _sync_backup_file(path):
    with path.open('rb') as handle:
        os.fsync(handle.fileno())


def _sync_backup_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    if KEEP < 1:
        print('backup FAIL: BACKUP_KEEP must be positive', file=sys.stderr)
        return 1
    if not DB.is_file():
        print('backup FAIL: source database does not exist', file=sys.stderr)
        return 1

    tmp = None
    guard = None
    try:
        # Retention and interrupted-run cleanup own this directory. Neither the
        # configured source name nor its symlink target may be one of its entries.
        backup_directory = OUT.resolve()
        if DB.parent.resolve() == backup_directory or DB.resolve().parent == backup_directory:
            print('backup FAIL: source database must be outside the backup directory', file=sys.stderr)
            return 1
        OUT.mkdir(parents=True, exist_ok=True)
        os.chmod(OUT, 0o700)
        guard = os.open(OUT / '.backup-lock', os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('backup REFUSED: another backup is running in this directory', file=sys.stderr)
            return 2
        for stale in OUT.glob('leads-*.tmp'):  # An interrupted run must not retain customer data forever.
            stale.unlink()
        stamp = time.strftime('%Y%m%d-%H%M%S')
        # A create-only publication also protects against clock/ID collisions.
        dst = OUT / f'leads-{stamp}-{time.time_ns() % 1_000_000_000:09d}.db'
        tmp = dst.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)

        with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True)) as source:
            with closing(sqlite3.connect(tmp)) as copy:
                source.backup(copy)
        with closing(sqlite3.connect(tmp)) as copy:
            result = copy.execute('PRAGMA integrity_check').fetchone()[0]
            if result != 'ok':
                raise RuntimeError('backup integrity check failed')
            count = copy.execute('SELECT count(*) FROM leads').fetchone()[0]

        os.chmod(tmp, 0o600)
        _sync_backup_file(tmp)   # Durable content must precede the namespace publication.
        os.link(tmp, dst)  # Atomic no-replace; FileExistsError is a hard failure.
        _sync_backup_directory(OUT)  # Persist the new name before returning success.
        tmp.unlink()
        tmp = None

        previous = sorted(entry for entry in OUT.glob('leads-*.db') if entry != dst)
        stamped = [entry for entry in previous if SNAPSHOT.fullmatch(entry.name)]   # рецензія PR 290, Д1: лише свої імена
        if stamped and stamped[-1].name > dst.name:
            # Ops-аудит 18.12 (п.7): ім'я — час; годинник відстав (RTC після втрати живлення, NTP недоступний) → новий
            # знімок сортується найстаршим, і ротація щоразу стирала б попередній свіжий, тримаючи старі. Знімок
            # збережено, ротацію пропущено, код 3 → тривога (OnFailure); людина виправляє годинник.
            print(f'backup OK, але годинник позаду останнього знімка (або знімок з майбутнього): {dst.name} '
                  f'заявок={count}; ротацію пропущено',
                  file=sys.stderr)
            return 3
        expired = stamped[:max(0, len(stamped) - (KEEP - 1))]           # чужі файли (ручні копії) ротація не чіпає
        for entry in expired:
            entry.unlink()
        if expired:
            _sync_backup_directory(OUT)
        print(f'backup OK: {dst.name} заявок={count} видалено старих={len(expired)}')
        return 0
    except (OSError, sqlite3.DatabaseError, RuntimeError) as exc:
        # Never print customer data, raw database contents or private paths.
        print(f'backup FAIL: {type(exc).__name__}', file=sys.stderr)
        return 1
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        if guard is not None:
            os.close(guard)


if __name__ == '__main__':
    sys.exit(main())
