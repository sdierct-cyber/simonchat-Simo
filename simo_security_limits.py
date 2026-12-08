"""Persistent, atomic attempt quotas for the private RC2 provider preview."""
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path


@contextmanager
def existing_ledger(path):
    """Open only an existing ledger with its original accounting table."""
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError('Existing ledger required')
    with closing(sqlite3.connect(p.as_uri() + '?mode=rw', uri=True, timeout=5)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='security_attempts'").fetchone():
            raise ValueError('Ledger accounting unavailable; operator review required')
        yield db


def reserve(path, now=None):
    # Single shared persistent database required; never silently reset a broken ledger.
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir():
        raise ValueError('Invalid ledger location')
    day = (now or datetime.now(timezone.utc)).strftime('%Y-%m-%d')
    month = day[:7]
    with existing_ledger(p) as db:
        daily = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE day=?',(day,)).fetchone()[0]
        monthly = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE substr(day,1,7)=?',(month,)).fetchone()[0]
        if daily >= 20 or monthly >= 200:
            return False
        db.execute('INSERT INTO security_attempts VALUES (?,1) ON CONFLICT(day) DO UPDATE SET count=count+1',(day,))
        return True
