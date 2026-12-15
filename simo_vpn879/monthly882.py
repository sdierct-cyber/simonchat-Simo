"""Single-gateway monthly limits. No uploads, credential output or provider writes.

SIMO_VPN_MONTH882 is private JSON reviewed for this UTC month. Use actual
accrued allowance rounded down, never the projected end-of-month pool.
The usage bounds must cover all pre-meter egress, other workloads and
unmetered traffic for the entire period. Invalidate before changing team,
plan, gateway or expenses. A private monthly file can be selected automatically. Never reuse prior bounds.
"""
import os
import json
from .simo_meter_common878 import meter_payload, month_start
from .simo_vpn_budget869 import check, number

KEY = 'SIMO_VPN_MONTH882'

def _policy_text(meter):
    """Preserve inline JSON. File mode requires separate review for each UTC month."""
    raw = os.environ[KEY]
    if raw != 'reviewed-file':
        return raw
    # meter_payload has already bound month to the current UTC clock.
    from .provider883 import TOKEN
    check(bool(os.environ.get(TOKEN)))
    from .gateway_publish877 import read
    from .vpn_worker import private_path
    state = private_path(os.environ['SIMO_VPN_STATE879'], True)
    check(state.resolve() == state)
    path = state / ('reviewed-' + meter['month'] + '.json')
    return read(path, 4096).decode('utf-8')

def limits(meter, now):
    from .activation880 import ANCHOR_FIELDS
    from .gateway_publish877 import unique_object
    meter_payload(meter, now)
    from .standing901 import configured, limits as standing_limits
    if configured():
        return standing_limits(meter, now)
    raw = _policy_text(meter)
    check(len(raw) <= 4096)
    a = json.loads(raw, object_pairs_hook=unique_object)
    check(type(a) is dict)
    all_billed = a.pop('all_transfer_billed888', False)
    check(type(all_billed) is bool)
    check(set(a) == ANCHOR_FIELDS | {
        'single_gateway', 'month_bounds_approved', 'non_do_fixed_upper_cents'})
    for key in ('single_gateway', 'month_bounds_approved', 'reviewed'):
        check(a.pop(key) is True)
    a['reviewed'] = True
    bound = number(a.pop('non_do_fixed_upper_cents'))
    check(bound > 0 and str(bound) == os.environ['SIMO_NON_DO_FIXED_UPPER_CENTS881'])
    check(a['month'] == meter['month'])
    for field in ANCHOR_FIELDS - {'month', 'reviewed'}:
        number(a[field])
    check(month_start(now) <= a['meter_first_seen'] == meter['first_seen']
          <= a['observed_at'] <= now)
    # Explicit zero allowance only. Retain every reviewed usage and cost bound.
    check((a['included_lower_bytes'] == 0 if all_billed else
           a['included_lower_bytes'] > 0) and a['fixed_cents'] >= 4000)
    check(a['fixed_cents'] >= bound + 600)
    check(a['team_used_upper_bytes'] > 0 and a['unmetered_upper_bytes'] > 0)
    number(a['team_used_upper_bytes'] + a['unmetered_upper_bytes'] + meter['eth_out'])
    # Step 883: the new credential can only narrow the reviewed envelope.
    # No new month, new financial evidence or usage bound is created here.
    from .provider883 import TOKEN, restrict, observe, PLAN_CENTS
    if all_billed:
        # Still require live plan verification; never credit estimated allowance.
        check(TOKEN in os.environ)
        plan = observe(now)
        check(plan['plan_cents'] == PLAN_CENTS)
    elif TOKEN in os.environ:
        a = restrict(a, now)
    return a
