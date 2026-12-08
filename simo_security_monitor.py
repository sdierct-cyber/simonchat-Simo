"""RC9 passive owner monitoring and durable in-app notice history."""
import sqlite3
import json
from contextlib import closing
from simo_operations_evidence import snapshot as operations_snapshot, warnings as operations_warnings
from datetime import datetime, timezone, timedelta
from pathlib import Path


def _connect(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise ValueError('Existing ledger required')
    return sqlite3.connect(p.as_uri() + '?mode=rw', uri=True, timeout=5)


def evaluate(daily, monthly, success, failure, live, now):
    notices = []
    if daily >= 20 or monthly >= 200:
        notices.append('Allowance exhausted — new provider attempts blocked.')
    elif daily >= 16 or monthly >= 160:
        notices.append('Usage at or above 80% of an allowance.')
    if not live:
        notices.append('Live reputation not configured.')
    elif failure and (not success or failure > success):
        notices.append('Last recorded provider lookup failed.')
    elif not success:
        notices.append('No successful provider lookup recorded yet.')
    elif now - datetime.fromisoformat(success) >= timedelta(hours=24):
        notices.append('No successful provider lookup in 24 hours; availability unverified.')
    return notices


def monitor_tick(path, live, now=None):
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    day = now.strftime('%Y-%m-%d')
    with closing(_connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'security_attempts' not in tables:
            raise ValueError('Usage table unavailable')
        daily = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE day=?',(day,)).fetchone()[0]
        monthly = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE substr(day,1,7)=?',(day[:7],)).fetchone()[0]
        health = dict(db.execute('SELECT kind,stamp FROM security_provider_rc7')) if 'security_provider_rc7' in tables else {}
        notices = evaluate(daily, monthly, health.get('success'), health.get('failure'), live, now)
        notices.extend(operations_warnings(operations_snapshot(now=int(now.timestamp()))))
        payload = json.dumps(notices, separators=(',',':'))
        db.execute('CREATE TABLE IF NOT EXISTS security_monitor_rc8 (id INTEGER PRIMARY KEY CHECK(id=1), heartbeat TEXT NOT NULL, changed TEXT NOT NULL, notices TEXT NOT NULL)')
        old = db.execute('SELECT changed,notices FROM security_monitor_rc8 WHERE id=1').fetchone()
        db.execute('CREATE TABLE IF NOT EXISTS security_notices_rc9 (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL)')
        previous = set(json.loads(old[1])) if old else set()
        current = set(notices)
        # Bootstrap active warnings once on upgrade, even if RC8 already saw them.
        initialized = db.execute('SELECT 1 FROM security_notices_rc9 LIMIT 1').fetchone()
        if not initialized:
            db.execute('INSERT INTO security_notices_rc9(stamp,kind,message) VALUES (?,?,?)',(stamp,'info','Owner notice history initialized.'))
            previous = set()
        for kind, messages in [('warning', current-previous), ('cleared', previous-current)]:
            for message in sorted(messages):
                db.execute('INSERT INTO security_notices_rc9(stamp,kind,message) VALUES (?,?,?)',(stamp,kind,message))
        db.execute('DELETE FROM security_notices_rc9 WHERE id NOT IN (SELECT id FROM security_notices_rc9 ORDER BY id DESC LIMIT 100)')
        changed = old[0] if old and old[1] == payload else stamp
        db.execute('INSERT INTO security_monitor_rc8 VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat,changed=excluded.changed,notices=excluded.notices',(stamp,changed,payload))
    return notices


def monitor_snapshot(path, now=None):
    now = now or datetime.now(timezone.utc)
    with closing(_connect(path)) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='security_monitor_rc8'").fetchone():
            return {'state':'waiting'}
        row = db.execute('SELECT heartbeat,changed,notices FROM security_monitor_rc8 WHERE id=1').fetchone()
        history = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='security_notices_rc9'").fetchone():
            history = [{'stamp':r[0],'kind':r[1],'message':r[2]} for r in db.execute('SELECT stamp,kind,message FROM security_notices_rc9 ORDER BY id DESC LIMIT 20')] 
    if not row:
        return {'state':'waiting'}
    age = (now - datetime.fromisoformat(row[0])).total_seconds()
    return {'state':'recent' if 0 <= age <= 90 else 'stale', 'heartbeat':row[0], 'changed':row[1], 'notices':json.loads(row[2]), 'history':history}
