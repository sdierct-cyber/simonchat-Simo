"""RC18G-E: explicit Linux service supervisor; no activation on import."""
import os
import sqlite3
from pathlib import Path
from simo_security_bootstrap import verify, LEDGER, INTEL
import signal
import subprocess
import sys
import time

INTERVAL = 300
SHUTDOWN_SECONDS = 20
WATCHDOG_TIMEOUT = 120
WATCHDOG_STOP_GRACE = 10


def enabled(env, name):
    return env.get(name) == 'true'


def commands(env):
    port = int(env.get('PORT', '10000'))
    if not 1 <= port <= 65535:
        raise ValueError('Invalid port')
    target = 'simo_vpn_wsgi879:app' if enabled(env, 'SIMO_VPN_CONNECT879') else 'app:app'
    web = [sys.executable, '-m', 'gunicorn', target, '--bind', f'0.0.0.0:{port}', '--timeout', '180', '--workers', '1', '--threads', '2']
    worker = [sys.executable, '-m', 'simo_security_intel_worker'] if all(enabled(env, k) for k in ('SIMO_SECURITY_INTEL_WORKER_ENABLED', 'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')) else None
    watchdog = [sys.executable, '-m', 'simo_security_intel_watchdog'] if enabled(env, 'SIMO_SECURITY_INTEL_WATCHDOG_ENABLED') else None
    if worker and not watchdog:
        raise ValueError('Worker requires independent watchdog')
    return web, worker, watchdog


PRODUCTION_ROOT = Path('/var/data')
SECURITY_SWITCHES = (
    'SIMO_SECURITY_PREVIEW', 'SIMO_SECURITY_WEBRISK_ENABLED',
    'SIMO_SECURITY_CUSTOMER_ENABLED', 'SIMO_SECURITY_CUSTOMER_AUTO_ENABLED',
    'SIMO_SECURITY_CUSTOMER_CONFIRM_ENABLED',
    'SIMO_SECURITY_INTEL_WORKER_ENABLED', 'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED',
    'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED', 'SIMO_SECURITY_INTEL_WATCHDOG_ENABLED',
    'SIMO_SECURITY_INTEL_WATCHDOG_EMAIL_ENABLED',
    'SIMO_SECURITY_INTEL_NOTICE_ENABLED',
)


def verified_environment(env):
    """Check exact persistent paths before allowing any security startup.

    Never initialize here. Explicit false values also prevent dotenv defaults
    from re-enabling preview in the web child after a failed preflight.
    """
    result = dict(env)
    # This entry point is production-only. Never expose the guardian lab or
    # disable HTTPS session cookies using the local pilot's configuration.
    result['SIMO_FAMILY737_LOCAL'] = 'false'
    result['SESSION_COOKIE_SECURE'] = 'true'
    for key in SECURITY_SWITCHES:
        result[key] = 'true' if str(result.get(key, '')).strip().lower() == 'true' else 'false'
    requested = any(str(result.get(k, '')).strip().lower() in
                    ('1', 'true', 'yes', 'on') for k in SECURITY_SWITCHES)
    if requested:
        try:
            expected = {'DB_PATH': PRODUCTION_ROOT / 'simo.db',
                        'SIMO_SECURITY_LEDGER_PATH': PRODUCTION_ROOT / LEDGER,
                        'SIMO_SECURITY_INTEL_DB_PATH': PRODUCTION_ROOT / INTEL}
            if any(result.get(k) != str(p) for k, p in expected.items()):
                raise ValueError('Unexpected production database path')
            if verify(PRODUCTION_ROOT) != 'verified':
                raise ValueError('Security database verification failed')
            customer = enabled(result, 'SIMO_SECURITY_CUSTOMER_ENABLED')
            automatic = enabled(result, 'SIMO_SECURITY_CUSTOMER_AUTO_ENABLED')
            confirmation = enabled(result, 'SIMO_SECURITY_CUSTOMER_CONFIRM_ENABLED')
            if automatic:
                ledger = PRODUCTION_ROOT / 'simo-security-customer-auto.db'
                if (not customer or result.get('SIMO_SECURITY_CUSTOMER_AUTO_DB_PATH') != str(ledger)
                        or ledger.is_symlink() or (ledger.exists() and (not ledger.is_file() or ledger.stat().st_nlink != 1))):
                    raise ValueError('Invalid customer protection configuration')
                if ledger.exists():
                    from contextlib import closing
                    with closing(sqlite3.connect(ledger.as_uri() + '?mode=ro', uri=True)) as db:
                        if db.execute('PRAGMA application_id').fetchone()[0] != 781031:
                            raise ValueError('Wrong customer ledger identity')
            if confirmation and (not automatic or not result.get('SIMO_SECURITY_INTEL_WEBRISK_KEY')):
                raise ValueError('Confirmation requires customer automatic protection and provider key')
            if any(enabled(result, k) for k in ('SIMO_SECURITY_INTEL_WORKER_ENABLED', 'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')):
                if not all(enabled(result, k) for k in ('SIMO_SECURITY_INTEL_WORKER_ENABLED', 'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED', 'SIMO_SECURITY_INTEL_WATCHDOG_ENABLED')) or not result.get('SIMO_SECURITY_INTEL_WEBRISK_KEY'):
                    raise ValueError('Incomplete threat worker configuration')
            return result
        except (ValueError, OSError, sqlite3.Error):
            print('Security startup blocked; database verification requires operator review.', flush=True)
    for key in SECURITY_SWITCHES:
        result[key] = 'false'
    return result


def supervise(env, *, spawn=subprocess.Popen, clock=time.monotonic, sleep=time.sleep, stopping=lambda: False, cleanup=None):
    env = dict(verified_environment(env), SIMO_SECURITY_RESOURCE_GUARD='true')
    web_cmd, worker_cmd, watch_cmd = commands(env)
    children = []

    def start(cmd):
        child = spawn(cmd, env=dict(env), start_new_session=True)
        children.append(child)
        return child

    try:
        web = start(web_cmd)
        worker = None
        if worker_cmd:
            try:
                worker = start(worker_cmd)
            except OSError:
                print('Security worker could not start; automatic restart inhibited.', flush=True)
        watch = None
        watch_started = None
        watch_terminated = None
        watch_killed = False
        due = clock()
        while not stopping():
            rc = web.poll()
            if rc is not None:
                return rc or 1
            if worker is not None and worker.poll() is not None:
                print('Security worker exited; automatic restart inhibited.', flush=True)
                worker = None
            if watch is not None and watch.poll() is not None:
                if watch.returncode:
                    print('Security watchdog reported degraded state.', flush=True)
                children.remove(watch)
                watch = None
                due = clock() + INTERVAL
            if watch is not None:
                now = clock()
                if watch_terminated is None and now - watch_started >= WATCHDOG_TIMEOUT:
                    print('Security watchdog timed out; requesting termination.', flush=True)
                    try:
                        watch.terminate()
                    except ProcessLookupError:
                        pass
                    watch_terminated = now
                elif watch_terminated is not None and not watch_killed and now - watch_terminated >= WATCHDOG_STOP_GRACE:
                    try:
                        watch.kill()
                    except ProcessLookupError:
                        pass
                    watch_killed = True
            if watch_cmd and watch is None and clock() >= due:
                try:
                    watch = start(watch_cmd)
                    watch_started = clock()
                    watch_terminated = None
                    watch_killed = False
                except OSError:
                    print('Security watchdog could not start.', flush=True)
                    due = clock() + INTERVAL
            sleep(1)
        return 0
    finally:
        (cleanup or stop_children)(children)


def stop_children(children):
    # Group signals also reach Gunicorn's worker. Bound total shutdown time.
    for child in reversed(children):
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + SHUTDOWN_SECONDS
    for child in reversed(children):
        try:
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for child in reversed(children):
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()


# Production activation gate: never enable a switch implicitly or expose credentials.
def operational_environment(env):
    result = dict(env)
    # This entry point is production-only. Never expose the guardian lab or
    # disable HTTPS session cookies using the local pilot's configuration.
    result['SIMO_FAMILY737_LOCAL'] = 'false'
    result['SESSION_COOKIE_SECURE'] = 'true'
    flags = ('SIMO_SECURITY_INTEL_WORKER_ENABLED',
             'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED',
             'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')
    requested = any(enabled(env, k) for k in flags)
    watchdog = enabled(env, 'SIMO_SECURITY_INTEL_WATCHDOG_ENABLED')
    notice = enabled(env, 'SIMO_SECURITY_INTEL_NOTICE_ENABLED')
    issues = []
    if requested and not (all(enabled(env, k) for k in flags) and watchdog and notice
                          and str(env.get('SIMO_SECURITY_INTEL_WEBRISK_KEY', '')).strip()):
        issues.append('Threat update activation incomplete; downloads disabled.')
        for k in flags:
            result[k] = 'false'
    if enabled(env, 'SIMO_SECURITY_INTEL_WATCHDOG_EMAIL_ENABLED'):
        required = ('HOST', 'USERNAME', 'PASSWORD', 'FROM', 'TO')
        if not (watchdog and notice and enabled(env, 'SIMO_SECURITY_ALERT_ENABLED')
                and all(str(env.get('SIMO_SECURITY_ALERT_'+k, '')).strip() for k in required)):
            issues.append('Owner email activation incomplete; watchdog email disabled.')
            result['SIMO_SECURITY_INTEL_WATCHDOG_EMAIL_ENABLED'] = 'false'
    return result, issues


def readiness(env):
    # Read-only production database verification, no credentials or paths in output.
    checked = verified_environment(env)
    effective, issues = operational_environment(checked)
    if any(enabled(env, k) and not enabled(checked, k) for k in SECURITY_SWITCHES):
        issues.append('Production security database preflight blocked activation.')
    return {'worker_configured': all(enabled(effective, k) for k in (
                'SIMO_SECURITY_INTEL_WORKER_ENABLED','SIMO_SECURITY_INTEL_SCHEDULER_ENABLED',
                'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')),
            'watchdog_configured': enabled(effective, 'SIMO_SECURITY_INTEL_WATCHDOG_ENABLED'),
            'notice_configured': enabled(effective, 'SIMO_SECURITY_INTEL_NOTICE_ENABLED'),
            'watchdog_email_configured': enabled(effective, 'SIMO_SECURITY_INTEL_WATCHDOG_EMAIL_ENABLED'),
            'issues': issues, 'runtime_protection_verified': False}


def main():
    if sys.argv[1:] == ['--readiness']:
        import json
        print(json.dumps(readiness(os.environ), indent=2))
        return 0
    if sys.argv[1:]:
        print('Unknown supervisor option.', flush=True)
        return 2
    if os.name != 'posix':
        print('Production supervisor requires Linux/POSIX; use offline tests on Windows.', flush=True)
        return 2
    stop = False

    def request_stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        effective, issues = operational_environment(os.environ)
        for issue in issues:
            print(issue, flush=True)
        return supervise(effective, stopping=lambda: stop)
    except (ValueError, OSError):
        print('Supervisor startup failed.', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
