"""M2G-G persistent local request-budget laboratory. No HTTP/provider calls.
Global and per verified principal limits in one SQLite transaction. Callers
must use a trusted clock and stable authenticated principal, not request data.
Rejected requests are not counted; upstream unauthenticated abuse controls
and production shared storage are still required.
"""
from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3
import time

WINDOW = 60
GLOBAL_LIMIT = 120
PRINCIPAL_LIMIT = 20
DAILY_LIMIT = 10000


def _path(path):
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir() or p.is_symlink() or p.name != 'simo-family-budget-lab.db':
        raise ValueError('Dedicated absolute laboratory database required.')
    return p


@contextmanager
def _db(path, initialize=False):
    p = _path(path)
    conn = sqlite3.connect(p if initialize else p.as_uri()+'?mode=rw', uri=not initialize, timeout=3)
    with closing(conn) as db, db:
        db.execute('BEGIN IMMEDIATE')
        yield db


def initialize_budget(path):
    with _db(path, True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS budget_state (id INTEGER PRIMARY KEY CHECK(id=1), last_time INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS budget_counts (scope TEXT NOT NULL, bucket INTEGER NOT NULL, count INTEGER NOT NULL CHECK(count>=0), PRIMARY KEY(scope,bucket))')
        db.execute('INSERT OR IGNORE INTO budget_state VALUES (1,0)')


def reserve(path, principal, clock=time.time):
    """Return True only after atomic accounting; storage errors fail closed.
    A fixed-window request budget, not a guarantee of dollar spending.
    """
    if not isinstance(principal,str) or not 1 <= len(principal) <= 512:
        raise ValueError('Invalid principal.')
    key = 'p:'+hashlib.sha256(principal.encode('utf-8')).hexdigest()
    try:
        with _db(path) as db:
            now = int(clock())
            last = db.execute('SELECT last_time FROM budget_state WHERE id=1').fetchone()
            if not last or now < last[0] or now < 0:
                return False
            minute, day = now//WINDOW, now//86400
            db.execute('UPDATE budget_state SET last_time=? WHERE id=1',(now,))
            db.execute("DELETE FROM budget_counts WHERE (scope='day' AND bucket<>?) OR (scope<>'day' AND bucket<>?)",(day,minute))
            limits = [('global',minute,GLOBAL_LIMIT),(key,minute,PRINCIPAL_LIMIT),('day',day,DAILY_LIMIT)]
            for scope,bucket,limit in limits:
                row = db.execute('SELECT count FROM budget_counts WHERE scope=? AND bucket=?',(scope,bucket)).fetchone()
                if row and row[0] >= limit:
                    return False
            for scope,bucket,_ in limits:
                db.execute('INSERT INTO budget_counts VALUES (?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET count=count+1',(scope,bucket))
            return True
    except (sqlite3.Error,OSError,OverflowError):
        return False
