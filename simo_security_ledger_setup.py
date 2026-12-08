"""RC18G-J: explicit offline ledger-only provisioning; no startup side effects."""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from simo_security_bootstrap import paths, verify, MARKER, INTEL_TABLES
from simo_security_intel import connect, TYPES
from simo_security_alerts import schema


def create_ledger(root):
    ledger, intel = paths(root)
    marker = Path(root) / MARKER
    if any(p.exists() or p.is_symlink() for p in (ledger, marker)):
        raise ValueError('Existing ledger or setup marker; operator review required')
    if not intel.is_file():
        raise ValueError('Existing intelligence database required')
    with closing(sqlite3.connect(intel.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Intelligence integrity failure')
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not INTEL_TABLES <= tables:
            raise ValueError('Missing intelligence tables')
        if set(TYPES) != {r[0] for r in db.execute('SELECT kind FROM lists')}:
            raise ValueError('Incomplete intelligence lists')
        if set(TYPES) != {r[0] for r in db.execute('SELECT DISTINCT kind FROM prefixes')}:
            raise ValueError('Incomplete intelligence prefixes')
    # Persistent latch: a partial failure requires operator review, never auto-retry.
    with os.fdopen(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
        f.write(b'Explicit ledger-only setup started\n')
        f.flush()
        os.fsync(f.fileno())
    os.close(os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with connect(ledger) as db:
        db.execute('CREATE TABLE security_attempts (day TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK(count>=0))')
        db.execute('CREATE TABLE security_notices_rc9 (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL)')
        schema(db)
    return verify(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--create-ledger-only', action='store_true', required=True)
    args = parser.parse_args()
    try:
        print(create_ledger(args.root))
    except (ValueError, OSError, sqlite3.Error):
        print('Ledger setup refused; operator review required.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
