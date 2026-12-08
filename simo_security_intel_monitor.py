"""RC17D owner-only reporting and opt-in notice bridge; no network or Flask hooks."""
import argparse
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from simo_security_intel import TYPES, connect
from simo_security_intel_scheduler import DAILY_CAP, MONTHLY_CAP
from simo_security_intel_health import status as worker_status
from simo_security_resource_guard import required, memory_state


def report(path, now=None):
    now = int(time.time() if now is None else now)
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    enabled = all(os.getenv(k) == 'true' for k in ('SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED'))
    configured = enabled and bool(os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY'))
    result = {'configuration': 'configured' if configured else ('missing_key' if enabled else 'disabled'), 'continuous_protection_verified': False, 'lists': {}, 'daily': None, 'monthly': None, 'daily_limit': DAILY_CAP, 'monthly_limit': MONTHLY_CAP, 'warnings': []}
    try:
        with connect(path) as db:
            db.execute('BEGIN')
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            rows = {r[0]: r[1:] for r in db.execute('SELECT kind,updated,next_update FROM lists')}
            attempts = {r[0]: r[1:] for r in db.execute('SELECT kind,next_attempt,outcome FROM intel_attempts')} if 'intel_attempts' in tables else {}
            counts = (0, 0)
            if 'intel_scheduler_budget' in tables:
                counts = tuple(db.execute('SELECT COALESCE(SUM(CASE WHEN day=? THEN count ELSE 0 END),0),COALESCE(SUM(count),0) FROM intel_scheduler_budget WHERE substr(day,1,7)=?', (day, day[:7])).fetchone())
            result['daily'], result['monthly'] = counts
            for kind in TYPES:
                row = rows.get(kind)
                attempt = attempts.get(kind)
                state = 'missing' if not row else ('clock_error' if row[0] > now else ('due' if now >= row[1] else 'not_due'))
                review = bool(attempt and attempt[1] not in ('success','reviewed'))
                result['lists'][kind] = {'state': state, 'last_update_utc_epoch': row[0] if row else None, 'next_eligible_utc_epoch': max(row[1] if row else 0, attempt[0] if attempt else 0) or None, 'review_required': review}
                if review:
                    result['warnings'].append(kind + ': update requires owner review.')
                if configured and state != 'not_due':
                    result['warnings'].append(kind + ': list freshness not verified.')
            if configured and (counts[0] >= DAILY_CAP or counts[1] >= MONTHLY_CAP):
                result['warnings'].append('Threat intelligence reservation allowance exhausted.')
    except (OSError, ValueError, sqlite3.Error):
        result.update(database='unavailable', lists={}, daily=None, monthly=None, warnings=['Threat intelligence database unavailable.'])
    else:
        result['database'] = 'available'
    if configured and required():
        resource = memory_state()
        if resource != 'ready':
            result['warnings'].append('Threat intelligence download deferred: service memory ' + resource + '.')
    if enabled and not configured:
        result['warnings'].append('Threat intelligence credential missing.')
    result['worker_health'] = worker_status(path, now)
    if configured and os.getenv('SIMO_SECURITY_INTEL_WORKER_ENABLED') == 'true' and result['worker_health']['state'] != 'recent':
        result['warnings'].append('Threat intelligence worker heartbeat not verified.')
    return result


def publish_notices(intel_path, ledger_path, now=None):
    """Opt-in bridge into existing RC9/RC10 notice queue. Does not send email."""
    if os.getenv('SIMO_SECURITY_INTEL_NOTICE_ENABLED') != 'true':
        return 'disabled'
    if Path(intel_path).samefile(Path(ledger_path)):
        raise ValueError('Dedicated databases must be separate')
    now = int(time.time() if now is None else now)
    current = set(report(intel_path, now)['warnings'])
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    with connect(ledger_path) as db:
        db.execute('BEGIN IMMEDIATE')
        # Require existing RC9 queue, never initialize an arbitrary ledger.
        db.execute('SELECT id FROM security_notices_rc9 LIMIT 1')
        db.execute('CREATE TABLE IF NOT EXISTS intel_notice_state_rc17 (id INTEGER PRIMARY KEY CHECK(id=1), warnings TEXT NOT NULL)')
        row = db.execute('SELECT warnings FROM intel_notice_state_rc17 WHERE id=1').fetchone()
        previous = set(json.loads(row[0])) if row else set()
        for kind, messages in [('warning', current-previous), ('cleared', previous-current)]:
            for message in sorted(messages):
                db.execute('INSERT INTO security_notices_rc9(stamp,kind,message) VALUES (?,?,?)', (stamp, kind, 'Threat intelligence: '+message))
        db.execute('INSERT INTO intel_notice_state_rc17 VALUES (1,?) ON CONFLICT(id) DO UPDATE SET warnings=excluded.warnings', (json.dumps(sorted(current)),))
    return 'published' if current != previous else 'unchanged'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db', required=True, type=Path)
    args = p.parse_args()
    print(json.dumps(report(args.db), indent=2))

if __name__ == '__main__':
    main()
