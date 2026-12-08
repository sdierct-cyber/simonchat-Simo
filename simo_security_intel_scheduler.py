"""RC18B opt-in standalone scheduler. No Flask hooks or confirmation calls."""
import argparse
import os
import time
from pathlib import Path
from simo_security_intel import TYPES, connect
from simo_security_intel_provider import update_once
from simo_security_intel_budget import DAILY_CAP, MONTHLY_CAP, reserve
POLL_SECONDS = 300


def tick(path, *, clock=time.time, updater=update_once):
    if (os.getenv('SIMO_SECURITY_INTEL_SCHEDULER_ENABLED') != 'true' or
            os.getenv('SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED') != 'true'):
        return {'scheduler': 'disabled'}
    if not os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY'):
        return {'scheduler': 'missing_key'}
    results = {}
    for kind in TYPES:
        now = int(clock())
        with connect(path) as db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT next_update FROM lists WHERE kind=?', (kind,)).fetchone()
            db.execute('CREATE TABLE IF NOT EXISTS intel_attempts (kind TEXT PRIMARY KEY, next_attempt INTEGER NOT NULL, outcome TEXT NOT NULL)')
            last = db.execute('SELECT next_attempt,outcome FROM intel_attempts WHERE kind=?', (kind,)).fetchone()
            if last and last[1] not in ('success','reviewed'):
                results[kind] = 'review_required'
                continue
            if (prior and now < prior[0]) or (last and now < last[0]):
                results[kind] = 'not_due'
                continue
            # Injected test adapters retain scheduler accounting. Real adapter
            # reserves atomically with its own pending attempt; never count twice.
            if updater is not update_once and not reserve(db, now):
                results[kind] = 'budget_exhausted'
                continue
        try:
            results[kind] = updater(path,kind,clock=clock)
        except Exception:
            results[kind] = 'scheduler_error'
            break
        if results[kind] == 'review_required':
            break
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--loop', action='store_true')
    args = parser.parse_args()
    while True:
        try:
            result = tick(args.db)
        except Exception:
            print('Scheduler stopped: database or configuration error', flush=True)
            return 1
        print(result, flush=True)
        if not args.loop or 'scheduler' in result or 'scheduler_error' in result.values():
            return 1 if any(v in ('review_required','scheduler_error') for v in result.values()) else 0
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    raise SystemExit(main())
