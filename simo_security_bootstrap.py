"""RC18G-G: explicit offline database setup; never invoked on import/startup."""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from simo_security_intel import initialize, connect
from simo_security_alerts import schema

LEDGER = 'simo-security-usage.db'
INTEL = 'simo-security-intel.db'
MARKER = '.simo-security-initialization-started'
LEDGER_TABLES = {'security_attempts', 'security_notices_rc9', 'security_alert_attempts_rc10', 'security_alert_cursor_rc10', 'security_alert_outbox_rc18d', 'security_alert_review_rc18d'}
INTEL_TABLES = {'lists', 'prefixes', 'intel_scheduler_budget', 'intel_attempts'}


def paths(root):
    root = Path(root)
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        raise ValueError('Existing canonical absolute storage directory required')
    customer, ledger, intel = [root / n for n in ('simo.db', LEDGER, INTEL)]
    for p in (customer, ledger, intel):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)):
            raise ValueError('Database alias or invalid file')
    if not customer.is_file():
        raise ValueError('Existing application database required')
    return ledger, intel


def verify(root):
    ledger, intel = paths(root)
    for p, required in ((ledger, LEDGER_TABLES), (intel, INTEL_TABLES)):
        if not p.is_file():
            raise ValueError('Missing security database; operator review required')
        with closing(sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('Database integrity failure')
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not required <= tables:
                raise ValueError('Required security tables missing')
    return 'verified'


def create_new(root):
    ledger, intel = paths(root)
    marker = Path(root) / MARKER
    if any(p.exists() or p.is_symlink() for p in (ledger, intel, marker)):
        raise ValueError('Existing setup or partial setup; operator review required')
    # Persistent latch BEFORE either database is created. Never remove automatically.
    with marker.open('xb') as f:
        f.write(b'Explicit new security setup started\n')
        f.flush()
        os.fsync(f.fileno())
    # Exclusive creation; partial failure is left for explicit review.
    with ledger.open('xb'):
        pass
    with connect(ledger) as db:
        db.execute('CREATE TABLE security_attempts (day TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK(count>=0))')
        db.execute('CREATE TABLE security_notices_rc9 (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL)')
        schema(db)
    initialize(intel)
    with connect(intel) as db:
        db.execute('CREATE TABLE intel_scheduler_budget (day TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK(count>=0))')
        db.execute('CREATE TABLE intel_attempts (kind TEXT PRIMARY KEY, next_attempt INTEGER NOT NULL, outcome TEXT NOT NULL)')
    return verify(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--create-new', action='store_true', help='Only for explicitly approved first-time setup, never recovery')
    args = parser.parse_args()
    try:
        print((create_new if args.create_new else verify)(args.root))
    except (ValueError, OSError, sqlite3.Error):
        print('Security database setup refused; operator review required.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
