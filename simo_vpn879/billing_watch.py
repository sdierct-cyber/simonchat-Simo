"""Read-only billing checks on authenticated meter receipts while sales of VPN traffic are on hold.

The local watch file only coordinates workers. No authorization path reads it.
Never create a provider anchor, monthly limits, customer record or quota here.
"""
import fcntl
import json
import os
import stat
import threading
import time

from . import cost881
from .activation880 import policy
from .gateway_publish877 import atomic, read
from .vpn_worker import private_path

INTERVAL = 900
_busy = threading.Lock()


def _probe(now):
    try:
        terms = policy(os.environ['SIMO_VPN_POLICY880'])
        floor, stamp = cost881.cost_observation(terms, {'fixed_cents': 0}, now)
        return ('within_provisional_limit' if floor <= terms['fixed_cents']
                else 'over_budget'), stamp
    except Exception as exc:
        return cost881._reason(exc), None


def _check(root, clock=time.time):
    root = private_path(root, True)
    if root.resolve() != root:
        raise ValueError('Invalid watch directory')
    target = root / 'billing-watch.json'
    fd = os.open(root / 'billing-watch.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        s = os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid()
                or s.st_nlink != 1 or s.st_mode & 0o077):
            raise ValueError('Unsafe watch lock')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        now = int(clock())
        old = {}
        if target.exists() or target.is_symlink():
            old = json.loads(read(target, 2048))
            if now - old['attempted_at'] < INTERVAL:
                return
        # Reserve before I/O, including on worker termination or provider errors.
        record = dict(attempted_at=now, cost_check='pending')
        atomic(target, json.dumps(record).encode())
        result, stamp = _probe(now)
        record.update(cost_check=result, provider_generated_at=stamp,
                      monthly_policy_present=bool(os.getenv('SIMO_VPN_MONTH882')),
                      enrollment_switch=os.getenv('SIMO_VPN_CUSTOMER_ENROLL884') == 'true',
                      endpoint_present=bool(os.getenv('SIMO_VPN_ENDPOINT884')))
        atomic(target, json.dumps(record).encode())
        keys = ('cost_check','monthly_policy_present','enrollment_switch','endpoint_present')
        if any(record[k] != old.get(k) for k in keys):
            print('SIMO VPN billing watch', json.dumps({k:record[k] for k in keys}),
                  'traffic authorization unchanged', flush=True)


def _worker(root):
    try:
        _check(root)
    except Exception:
        print('SIMO VPN billing watch unavailable', flush=True)
    finally:
        _busy.release()


def schedule(root):
    """Never wait for provider I/O or allow one slow request to queue tasks."""
    if (os.getenv('SIMO_VPN_PAID880') == 'true'
            or os.getenv('SIMO_VPN_CONNECT879') != 'true'
            or not os.getenv('SIMO_DO_BALANCE_TOKEN881')
            or os.getenv('SIMO_VPN_BILLING_WATCH', 'true') != 'true'):
        return
    if not _busy.acquire(blocking=False):
        return
    try:
        threading.Thread(target=_worker, args=(root,), name='vpn-billing-watch', daemon=True).start()
    except Exception:
        _busy.release()
        raise
