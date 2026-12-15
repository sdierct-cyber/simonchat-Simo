"""Opt-in standing reviewed bounds, all transfer charged in the model.
No free allowance, no assumed provider upper bound, no writes or purchases.
The owner must explicitly approve bounds covering *all* unmetered and other
team traffic for each month, and invalidate them before changing workloads.
Meter gaps, plan changes, missing boundary evidence and stale billing hold.
"""
import json, os, re, threading, time
from pathlib import Path
from .simo_vpn_budget869 import check, number
from .simo_meter_common878 import meter_payload, month_start
from .simo_growth873 import month

MODE = 'standing-all-billed'
KEY = 'SIMO_VPN_STANDING901'
FIELDS = frozenset(('version','approved','no_other_workloads','no_new_paid_services',
    'gateway_id','initial_month','initial_meter_first_seen','team_used_upper_bytes',
    'unmetered_upper_bytes','non_do_fixed_upper_cents','other_cost_upper_cents',
    'historical_loss_reserve_cents'))


def configured():
    return os.getenv('SIMO_VPN_MONTH882') == MODE


def terms(raw, now):
    from .gateway_publish877 import unique_object
    from .activation880 import policy
    from .suite_margin import reviewed_costs, KEY as SUITE
    check(type(raw) is str and 0<len(raw)<=4096)
    p=json.loads(raw,object_pairs_hook=unique_object)
    check(type(p) is dict and set(p)==FIELDS and type(p['version']) is int and p['version']==1)
    check(all(p[k] is True for k in ('approved','no_other_workloads','no_new_paid_services')))
    for k in FIELDS-{'version','approved','no_other_workloads','no_new_paid_services','initial_month'}:
        number(p[k])
    check(p['gateway_id']>0 and p['team_used_upper_bytes']>0 and p['unmetered_upper_bytes']>0)
    check(type(p['initial_month']) is str and re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',p['initial_month']))
    check(month(p['initial_meter_first_seen'])==p['initial_month']<=month(now))
    fixed=policy(os.environ['SIMO_VPN_POLICY880'])['fixed_cents']
    check(fixed>=4000 and 0<p['non_do_fixed_upper_cents']<=fixed-600)
    check(str(p['non_do_fixed_upper_cents'])==os.environ['SIMO_NON_DO_FIXED_UPPER_CENTS881'])
    check(reviewed_costs(os.environ[SUITE],now)==0 and json.loads(os.environ[SUITE])['month']=='standing')
    return p,fixed


def limits(meter, now, *, observer=None, boundary_reader=None, evidence_reader=None):
    from .provider883 import observe, PLAN_CENTS
    from .rollover886 import status
    from .simo_reconcile878 import load
    from .vpn_worker import private_path
    meter_payload(meter,now)
    p,fixed=terms(os.environ[KEY],now)
    if meter['month']==p['initial_month']:
        check(meter['first_seen']==p['initial_meter_first_seen'])
    else:
        if boundary_reader is None:
            state=private_path(os.environ['SIMO_VPN_STATE879'],True)
            check(state.resolve()==state)
            # Ensure the boundary is for the exact meter passed into this call.
            check(load(state/'meter878.json')==meter)
            b=status(state,now,load=load)
        else:
            b=boundary_reader()
        check(b.get('meter_current') is True and b.get('boundary_reports_consistent') is True)
        check(b.get('month')==meter['month'] and b.get('first_seen')==meter['first_seen'])
        check(0<=meter['first_seen']-month_start(now)<=180)
    plan=(observer or observe)(now)
    check(plan['id']==p['gateway_id'] and plan['plan_cents']==PLAN_CENTS)
    check(-120<=number(plan['observed_at'])-now<=15)
    check(plan['created_at']<=p['initial_meter_first_seen'])
    from .counter_evidence903 import FILE, bound
    if evidence_reader is None:
        state=private_path(os.environ['SIMO_VPN_STATE879'],True)
        check(state.resolve()==state)
        evidence=load(state/FILE)
    else:
        evidence=evidence_reader()
    bound(meter,p,now,evidence,require_envelope=True)
    number(p['team_used_upper_bytes']+p['unmetered_upper_bytes']+meter['eth_out'])
    # This is an explicit standing policy, not an invented provider observation.
    # Use the authenticated meter baseline, never the current clock as review time.
    return dict(month=meter['month'],observed_at=meter['first_seen'],reviewed=True,
        included_lower_bytes=0,team_used_upper_bytes=p['team_used_upper_bytes'],
        unmetered_upper_bytes=p['unmetered_upper_bytes'],fixed_cents=fixed,
        other_cost_upper_cents=p['other_cost_upper_cents'],
        historical_loss_reserve_cents=p['historical_loss_reserve_cents'],
        meter_first_seen=meter['first_seen'])


_lock=threading.Lock()
_cache=None


def expense_guard(now, *, reader=None, clock=time.time):
    """Require an itemized current-month preview, reject unexpected products.
    Preview is a delayed observation; it cannot prove an invoice cap.
    On any refresh failure do not reuse the old result.
    """
    from .billing_watch import _invoice899
    global _cache
    with _lock:
        if _cache is not None and _cache['month']==month(now) and 0<=now-_cache['observed_at']<900:
            data=dict(_cache)
        else:
            _cache=None
            data=(reader or _invoice899)(now)
            end=int(clock())
            check(0<=end-now<=15 and now<=number(data['observed_at'])<=end)
        check(data['state']=='observed_preview' and data['month']==month(now))
        check(data['unexpected_products901'] is False and number(data['non_transfer_cents'])<=600)
        number(data['bandwidth_cents']);number(data['credits_ignored_cents'])
        _cache=dict(data)
        return data


def expense_adjustment(config, anchor, observed_floor, preview):
    """Keep the fixed ceiling intact; charge observed excess separately.
    Count bandwidth again in the byte-based budget deliberately, never use
    credits or an unobserved free allowance to lower the cost reserve.
    """
    fixed=number(config['fixed_cents'])
    check(fixed==number(anchor['fixed_cents']) and fixed>=4000)
    check(preview['unexpected_products901'] is False and number(preview['non_transfer_cents'])<=600)
    excess=max(0,number(observed_floor)-fixed,number(preview['bandwidth_cents']))
    other=number(max(number(anchor['other_cost_upper_cents']),number(config.get('other_cost_cents',0)))+excess)
    return fixed,other
