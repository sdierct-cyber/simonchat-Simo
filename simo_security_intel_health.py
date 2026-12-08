"""RC18C heartbeat evidence in existing notice ledger; no network."""
import os
import time
from pathlib import Path
from simo_security_intel import connect

MAX_AGE = 900
PHASES = ('cycling', 'idle', 'stopped')


def ledger_path(intel_path):
    p = Path(os.getenv('SIMO_SECURITY_LEDGER_PATH', ''))
    i = Path(intel_path)
    if not p.is_absolute() or not p.is_file() or not i.is_absolute() or not i.is_file() or p.samefile(i):
        raise ValueError('Separate existing ledger required')
    return p


def record(intel_path, phase, now=None):
    if phase not in PHASES:
        raise ValueError('Invalid phase')
    stamp = int(time.time() if now is None else now)
    with connect(ledger_path(intel_path)) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('SELECT id FROM security_notices_rc9 LIMIT 1')
        db.execute('CREATE TABLE IF NOT EXISTS intel_worker_health_rc18c (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL, phase TEXT NOT NULL)')
        db.execute('INSERT INTO intel_worker_health_rc18c VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp,phase=excluded.phase', (stamp,phase))


def status(intel_path, now=None):
    now = int(time.time() if now is None else now)
    if os.getenv('SIMO_SECURITY_INTEL_WORKER_ENABLED') != 'true':
        return {'state':'disabled','last_heartbeat':None}
    try:
        with connect(ledger_path(intel_path)) as db:
            db.execute('SELECT id FROM security_notices_rc9 LIMIT 1')
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='intel_worker_health_rc18c'").fetchone()
            row = db.execute('SELECT stamp,phase FROM intel_worker_health_rc18c WHERE id=1').fetchone() if exists else None
    except Exception:
        return {'state':'unavailable','last_heartbeat':None}
    if not row:
        return {'state':'missing','last_heartbeat':None}
    stamp, phase = row
    state = ('clock_error' if stamp > now else 'stopped' if phase == 'stopped' else 'stale' if now-stamp >= MAX_AGE else 'recent' if phase in PHASES else 'unavailable')
    return {'state':state,'last_heartbeat':stamp,'phase':phase}
