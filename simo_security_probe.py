"""RC11 opt-in scheduled provider probes; shared atomic quota, no user content."""
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

INTERVAL = 86400
PROBE_URL = 'https://www.google.com/'

def connect(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise ValueError('Existing ledger required')
    return sqlite3.connect(p.as_uri()+'?mode=rw', uri=True, timeout=5)

def tick(path, lookup, key, record, now=None):
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    day = now.strftime('%Y-%m-%d')
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS security_probe_rc11 (id INTEGER PRIMARY KEY CHECK(id=1), stamp TEXT NOT NULL, outcome TEXT NOT NULL)')
        prior = db.execute('SELECT stamp FROM security_probe_rc11 WHERE id=1').fetchone()
        if prior and (now-datetime.fromisoformat(prior[0])).total_seconds() < INTERVAL:
            return 'not_due'
        daily = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE day=?',(day,)).fetchone()[0]
        monthly = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE substr(day,1,7)=?',(day[:7],)).fetchone()[0]
        # Leave at least 20% of the shared allowance for manual checks.
        if daily >= 16 or monthly >= 160:
            return 'budget_hold'
        db.execute('INSERT INTO security_attempts VALUES (?,1) ON CONFLICT(day) DO UPDATE SET count=count+1',(day,))
        db.execute("INSERT INTO security_probe_rc11 VALUES (1,?,'reserved') ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp,outcome=excluded.outcome",(stamp,))
    try:
        result = lookup(PROBE_URL,key)
        outcome = 'success' if result.get('status') in ('match','no_match') else 'failure'
    except Exception:
        outcome = 'failure'
    record(path,outcome)
    with connect(path) as db:
        db.execute('UPDATE security_probe_rc11 SET outcome=? WHERE id=1 AND stamp=?',(outcome,stamp))
    return outcome

def snapshot(path):
    with connect(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='security_probe_rc11' AND type='table'").fetchone():
            return {}
        row = db.execute('SELECT stamp,outcome FROM security_probe_rc11 WHERE id=1').fetchone()
    return {'stamp':row[0],'outcome':row[1]} if row else {}
