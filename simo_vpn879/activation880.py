"""Opt-in commercial VPN scheduling on the existing Render service.
No billing writes, provider cost estimates, new accounts, or public sales.
The immutable Step 879 issuer remains the meter-only fallback. Existing
short-lived, signed quota and gateway checks remain the authority for traffic.
"""
import argparse
import json
import os
import threading
import time
from pathlib import Path

POLICY_FIELDS = frozenset(('fixed_cents', 'other_cost_cents', 'invoice_reserve_cents',
                           'account_cap', 'block'))
ANCHOR_FIELDS = frozenset(('month', 'observed_at', 'included_lower_bytes',
                           'team_used_upper_bytes', 'unmetered_upper_bytes',
                           'fixed_cents', 'other_cost_upper_cents',
                           'historical_loss_reserve_cents', 'meter_first_seen', 'reviewed'))


def integer(value):
    if type(value) is not int or not 0 <= value <= 10**15:
        raise ValueError('Invalid reviewed integer')
    return value


def policy(raw):
    from .gateway_publish877 import unique_object
    values = json.loads(raw, object_pairs_hook=unique_object)
    if type(values) is not dict or set(values) != POLICY_FIELDS:
        raise ValueError('Explicit complete policy required')
    for value in values.values():
        integer(value)
    if not values['fixed_cents'] or not 0 < values['block'] <= values['account_cap']:
        raise ValueError('Invalid policy limits')
    return values


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode('ascii')


def prepare(base_path, env=None, *, read=None, atomic=None, billing_config=None):
    """Never edit issuer.json, keys, roster or quota ledger. Default stays closed.
    The runtime overlay is reset to meter-only on every attach before approval.
    Dependency parameters are exclusively for offline tests.
    """
    from .gateway_publish877 import read as real_read, atomic as real_atomic, unique_object
    from simo_security_billing816 import config as real_billing
    env = os.environ if env is None else env
    read = read or real_read
    atomic = atomic or real_atomic
    billing_config = billing_config or real_billing
    base_path = Path(base_path)
    base = json.loads(read(base_path, 32768), object_pairs_hook=unique_object)
    if (base.get('publisher837') is not False or base.get('quota877') is not False
            or base.get('enabled') is not True or base.get('reconcile878') is not True
            or Path(base['state_dir']) != base_path.parent):
        raise ValueError('Unexpected Step 879 configuration')
    overlay = base_path.parent / 'runtime880.json'
    if overlay.exists() or overlay.is_symlink():
        read(overlay, 32768)  # reject non-private or linked files
        atomic(overlay, encode(base))
    if env.get('SIMO_VPN_PAID880') != 'true':
        return base_path, False
    try:
        if env.get('SIMO_VPN_CONNECT879') != 'true':
            raise ValueError('Meter connection is required')
        if not env.get('SIMO_VPN_STRIPE_READ_KEY', '').startswith('rk_live_'):
            raise ValueError('Restricted live read credential required')
        if billing_config(allow_closed_live=True)[0] != 'live':
            raise ValueError('Live billing configuration required')
        values = policy(env.get('SIMO_VPN_POLICY880', ''))
        active = dict(base, **values, publisher837=True, quota877=True)
        atomic(overlay, encode(active))
        return overlay, True
    except Exception:
        return base_path, False


def reviewed_anchor(anchor, meter, now):
    """Validate actual reviewed evidence, not model estimates or customer data."""
    from .simo_meter_common878 import meter_payload, month_start
    from .simo_growth873 import month
    from .simo_reconcile878 import MAX_ANCHOR_AGE
    meter_payload(meter, now)
    if type(anchor) is not dict or set(anchor) != ANCHOR_FIELDS:
        raise ValueError('Complete provider evidence required')
    if anchor['reviewed'] is not True or anchor['month'] != month(now):
        raise ValueError('Current reviewed provider evidence required')
    for name in ANCHOR_FIELDS - {'month', 'reviewed'}:
        integer(anchor[name])
    observed = anchor['observed_at']
    if not month_start(now) <= observed <= now or now - observed > MAX_ANCHOR_AGE:
        raise ValueError('Provider evidence stale')
    if anchor['meter_first_seen'] != meter['first_seen'] or meter['first_seen'] > observed:
        raise ValueError('Meter baseline mismatch')
    if not anchor['fixed_cents'] or not anchor['included_lower_bytes']:
        raise ValueError('Verified costs and allowance required')
    return anchor


def local_evidence(c, now, *, load=None):
    from .simo_reconcile878 import load as real_load
    from .gateway_publish877 import config, roster
    load = load or real_load
    state, binding = config(c)
    meter = load(state / 'meter878.json')
    from .monthly882 import KEY, limits
    if KEY in os.environ:
        anchor = limits(meter, now)
    else:
        anchor = reviewed_anchor(load(c['provider_anchor']), meter, now)
    _, rows = roster(c, binding)
    return anchor, len(rows)


def cycle(path, *, clock=time.time, cfg=None, evidence=None, run=None):
    from .simo_runtime878 import cfg as real_cfg, run as real_run
    cfg = cfg or real_cfg
    evidence = evidence or local_evidence
    run = run or real_run
    c = cfg(str(path))
    # Withhold signing and remove existing publication under the existing issuer
    # lock whenever current local prerequisites are missing. No provider reads.
    if c.get('publisher837') is not True or c.get('quota877') is not True:
        run(dict(c, publisher837=False, quota877=False))
        return 'disabled'
    try:
        _, count = evidence(c, int(clock()))
    except Exception:
        run(dict(c, publisher837=False, quota877=False, scheduler_hold='financial_evidence_hold'))
        return 'financial_evidence_hold'
    if not count:
        run(dict(c, publisher837=False, quota877=False, scheduler_hold='no_enrolled_accounts'))
        return 'no_enrolled_accounts'
    # Existing publisher performs authoritative live Stripe, net receipts,
    # reconciled costs, signed short leases and gateway quota reservation checks.
    return run(c).get('state', 'unverified')


def start(path):
    """Gunicorn worker lifetime. Existing publisher lock prevents overlap.
    At most one scheduled attempt per minute; never retry in a tight loop.
    """
    def loop():
        previous = None
        while True:
            due = time.monotonic() + 60
            try:
                result = cycle(path)
            except Exception:
                result = 'unavailable'
            # A status transition only; no customer data, secrets or raw errors.
            allowed = {'disabled', 'financial_evidence_hold', 'no_enrolled_accounts',
                       'published', 'quota_hold', 'busy', 'cooldown', 'degraded',
                       'billing_unavailable', 'clock_unverified', 'roster_changed'}
            result = result if result in allowed else 'unavailable'
            if result != previous:
                print('SIMO VPN 880: ' + result + '; customer traffic unverified', flush=True)
                previous = result
            time.sleep(max(1, due - time.monotonic()))
    worker = threading.Thread(target=loop, name='simo-vpn-publisher880', daemon=True)
    worker.start()
    return worker


def owner_status():
    """Read-only local evidence summary. No provider requests or raw secrets."""
    from .simo_runtime878 import cfg
    from .simo_reconcile878 import load
    from .simo_meter_common878 import meter_payload
    root = Path(os.environ['SIMO_VPN_STATE879'])
    base = cfg(str(root / 'issuer.json'))
    result = dict(meter_current=False, provider_anchor_current=False,
                  policy_requested=os.environ.get('SIMO_VPN_PAID880') == 'true',
                  restricted_stripe_key_present=os.environ.get('SIMO_VPN_STRIPE_READ_KEY', '').startswith('rk_live_'),
                  roster_entries=None, customer_traffic_verified=False)
    try:
        now = int(time.time())
        meter = meter_payload(load(root / 'meter878.json'), now)
        result['meter_current'] = True
        result['meter_first_seen'] = meter['first_seen']
        result['meter_month'] = meter['month']
        result['meter_observed_at'] = meter['last_seen']
        from .monthly882 import KEY, limits
        if KEY in os.environ:
            result['monthly_limits_valid'] = False
            a = limits(meter, now)
            result.update(monthly_limits_valid=True, monthly_fixed_cents=a['fixed_cents'], limits_observed_at=a['observed_at'],
                          included_lower_bytes=a['included_lower_bytes'],
                          used_upper_bytes=a['team_used_upper_bytes'] + a['unmetered_upper_bytes'] + meter['eth_out'])
        else:
            reviewed_anchor(load(base['provider_anchor']), meter, now)
            result['provider_anchor_current'] = True
    except Exception:
        pass
    try:
        from .gateway_publish877 import config, roster
        _, binding = config(base)
        _, rows = roster(base, binding)
        result['roster_entries'] = len(rows)
    except Exception:
        pass
    return result


def record_anchor(raw):
    """Explicit operator write of reviewed evidence via stdin. No auto-estimates.
    Reuse the authenticated meter's baseline; do not manufacture a timestamp.
    """
    from .simo_runtime878 import cfg
    from .simo_reconcile878 import load
    from .gateway_publish877 import atomic, unique_object, config, read
    import fcntl
    import stat
    root = Path(os.environ['SIMO_VPN_STATE879'])
    base = cfg(str(root / 'issuer.json'))
    state, _ = config(base)
    target = Path(base['provider_anchor'])
    if target != state / 'provider-anchor.json':
        raise ValueError('Unexpected anchor location')
    anchor = json.loads(raw, object_pairs_hook=unique_object)
    fd = os.open(state / 'anchor880.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+') as lock:
        st = os.fstat(lock.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_nlink != 1 or st.st_mode & 0o077:
            raise ValueError('Unsafe anchor lock')
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = int(time.time())
        meter = load(state / 'meter878.json')
        reviewed_anchor(anchor, meter, now)
        if target.exists() or target.is_symlink():
            old = json.loads(read(target, 8192), object_pairs_hook=unique_object)
            if old['month'] == anchor['month'] and anchor['observed_at'] <= old['observed_at']:
                raise ValueError('New observed evidence required')
        atomic(target, encode(anchor))


def main():
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--status', action='store_true')
    group.add_argument('--record-reviewed-anchor', action='store_true')
    args = parser.parse_args()
    try:
        if args.status:
            print(json.dumps(owner_status(), sort_keys=True))
        else:
            raw = sys.stdin.read(8193)
            if len(raw) > 8192:
                raise ValueError('Oversized evidence')
            record_anchor(raw)
            print('Reviewed provider anchor recorded. Paid traffic remains unverified.')
        return 0
    except Exception:
        print('VPN 880: operation unavailable; no financial evidence fabricated.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
