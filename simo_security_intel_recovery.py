"""RC18B offline owner-operated recovery. Never contacts a provider."""
import argparse
import os
import time
from pathlib import Path
from simo_security_intel import TYPES, connect
from simo_security_intel_budget import reserve
from simo_security_intel_provider import extend_global_wait

FLAGS = ('SIMO_SECURITY_INTEL_WORKER_ENABLED', 'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')

def review(path, kind, *, confirmed=False, clock=time.time):
    if not confirmed or any(os.getenv(k) != 'false' for k in FLAGS):
        return 'disabled_or_unconfirmed'
    if kind not in TYPES:
        raise ValueError('Invalid list')
    now = int(clock())
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            return 'integrity_error'
        prior = db.execute('SELECT next_update FROM lists WHERE kind=?',(kind,)).fetchone()
        row = db.execute('SELECT next_attempt,outcome FROM intel_attempts WHERE kind=?',(kind,)).fetchone()
        if not row or row[1] not in ('pending','failed'):
            return 'nothing_to_review'
        if now < row[0] or (prior and now < prior[0]):
            return 'not_due'
        db.execute('CREATE TABLE IF NOT EXISTS intel_rc18b_accounted (kind TEXT PRIMARY KEY)')
        # Legacy attempts may have bypassed accounting. Charge conservatively
        # to today's UTC allowance (even if an old scheduler counted it).
        legacy = not db.execute('SELECT 1 FROM intel_rc18b_accounted WHERE kind=?',(kind,)).fetchone()
        if legacy and not reserve(db, now):
            return 'budget_exhausted'
        db.execute('INSERT OR IGNORE INTO intel_rc18b_accounted VALUES (?)',(kind,))
        db.execute('CREATE TABLE IF NOT EXISTS intel_recovery_audit (kind TEXT NOT NULL, reviewed_at INTEGER NOT NULL, previous_outcome TEXT NOT NULL, next_attempt INTEGER NOT NULL, legacy_charge INTEGER NOT NULL, reason TEXT NOT NULL)')
        db.execute('INSERT INTO intel_recovery_audit VALUES (?,?,?,?,?,?)',(kind,now,row[1],row[0],int(legacy),'Owner confirmed stopped processes and reviewed interrupted or failed update'))
        extend_global_wait(db, now)
        db.execute("UPDATE intel_attempts SET outcome='reviewed' WHERE kind=?",(kind,))
    return 'reviewed'

def main():
    from dotenv import dotenv_values
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=TYPES)
    parser.add_argument('--confirm-all-processes-stopped', action='store_true')
    args = parser.parse_args()
    c = dotenv_values('.env')
    for k in FLAGS:
        if c.get(k) != 'false' or os.getenv(k, 'false') != 'false':
            print('Recovery refused: all switches must be false'); return 1
        os.environ[k] = 'false'
    p = Path(c['SIMO_SECURITY_INTEL_DB_PATH'])
    result = review(p,args.kind,confirmed=args.confirm_all_processes_stopped)
    print('Recovery:',result)
    return 0 if result == 'reviewed' else 1

if __name__ == '__main__':
    raise SystemExit(main())
