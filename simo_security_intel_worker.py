"""Explicit standalone RC17F worker. Never starts from Flask or on import."""
import os
import time
from pathlib import Path
from simo_security_intel_scheduler import tick, POLL_SECONDS
from simo_security_intel_monitor import publish_notices
from simo_security_intel_health import record


def cycle(*, scheduler=tick, notices=publish_notices):
    if os.getenv('SIMO_SECURITY_INTEL_WORKER_ENABLED') != 'true':
        return {'worker':'disabled'}
    if any(os.getenv(k) != 'true' for k in ('SIMO_SECURITY_INTEL_SCHEDULER_ENABLED','SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')):
        return {'worker':'disabled'}
    if not os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY'):
        return {'worker':'missing_key'}
    raw = [os.getenv(k,'') for k in ('SIMO_SECURITY_INTEL_DB_PATH','SIMO_SECURITY_LEDGER_PATH')]
    paths = [Path(x) for x in raw]
    if any(not p.is_absolute() or not p.is_file() for p in paths) or paths[0].samefile(paths[1]):
        return {'worker':'invalid_database'}
    try:
        result = scheduler(paths[0])
    except Exception:
        result = {'worker':'scheduler_error'}
    try:
        notice = notices(*paths)
    except Exception:
        notice = 'unavailable'
    return {'updates':result,'notices':notice}


def must_stop(result):
    """A category requiring review is quarantined by the scheduler/provider.
    Unknown execution errors and unavailable notices remain fail-closed.
    Pending attempts still block every provider request until explicit recovery.
    """
    updates = result.get('updates', {})
    return ('worker' in result or result.get('notices') == 'unavailable'
            or 'worker' in updates or 'scheduler' in updates
            or 'scheduler_error' in updates.values())


def main():
    # Only the explicit standalone entry point records health; no Flask hooks.
    keys = ('SIMO_SECURITY_INTEL_WORKER_ENABLED','SIMO_SECURITY_INTEL_SCHEDULER_ENABLED','SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')
    if not all(os.getenv(k) == 'true' for k in keys):
        print({'worker':'disabled'}, flush=True)
        return 1
    path = os.getenv('SIMO_SECURITY_INTEL_DB_PATH','')
    try:
        while True:
            record(path, 'cycling')
            result = cycle()
            print(result, flush=True)
            if must_stop(result):
                return 1
            record(path, 'idle')
            time.sleep(POLL_SECONDS)
    except (Exception, KeyboardInterrupt):
        print('Worker stopped; health or execution unavailable.', flush=True)
        return 1
    finally:
        try:
            record(path, 'stopped')
        except Exception:
            pass  # Independent watchdog detects missing/stale evidence.


if __name__ == '__main__':
    raise SystemExit(main())
