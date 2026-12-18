"""Suite gross-margin ceiling. No owner entitlement, subscription writes or purchases."""
import json
import os
import sqlite3
import time
from contextlib import closing
from .simo_vpn_budget869 import check, number

KEY = 'SIMO_SUITE_COSTS'
CATEGORIES = {'browser_cents','family_cents','antivirus_cents','other_cents'}


def model(gross, net, fixed, extras):
    """Monthly USD cents. Count withheld reserves as unavailable, not actual fees."""
    check(number(net) <= number(gross))
    costs = number(fixed) + number(extras)
    target = (gross * 70 + 99) // 100
    room = net - target - costs
    return dict(gross_cents=gross, available_receipts_cents=net,
                deductions_cents=gross-net, expenses_cents=costs,
                protected_cents=target, room_cents=room,
                meets_target=bool(gross and room >= 0))


def reviewed_costs(raw, now):
    from .gateway_publish877 import unique_object
    from .simo_growth873 import month
    check(isinstance(raw,str) and len(raw)<=2048)
    data = json.loads(raw,object_pairs_hook=unique_object)
    check(type(data) is dict)
    # Standing policy is an explicit owner-approved expense ceiling, not
    # automatically rolled historical actuals. Until separate paid services
    # are approved, only a zero incremental-cost standing policy is supported.
    if data.get('month') == 'standing':
        check(set(data)==CATEGORIES | {'month','reviewed','no_new_paid_services'})
        check(data['reviewed'] is True and data['no_new_paid_services'] is True)
        check(all(number(data[k]) == 0 for k in CATEGORIES))
    else:
        check(set(data)==CATEGORIES | {'month','reviewed'})
        check(data['reviewed'] is True and data['month']==month(now))
    return number(sum(number(data[k]) for k in CATEGORIES))


def totals(records, fixed, extras):
    """Each record is a unique settled security invoice for a current subscription."""
    gross = net = 0
    ids, subs, invoices = set(), set(), set()
    for uid, sub, invoice, amount, available, months in records:
        check(number(uid)>0 and uid not in ids and sub not in subs and invoice not in invoices)
        check(type(months) is int and months in (1,12))
        check(0 < number(available) <= number(amount))
        ids.add(uid)
        subs.add(sub)
        invoices.add(invoice)
        gross += (amount+months-1)//months
        net += available//months
    return dict(model(gross,net,fixed,extras),paid=len(ids))


def ledger(path, now):
    import simo_security_billing816 as billing
    from .vpn_worker import private_path
    p = private_path(path)
    check(p.resolve()==p and p.stat().st_nlink==1)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        check(db.execute('PRAGMA application_id').fetchone()[0]==billing.APP_ID)
        rows=db.execute("""SELECT uid,email,customer,subscription,binding,paid_until
                           FROM accounts WHERE status='active' AND paid_until>?
                           ORDER BY uid LIMIT 101""",(now,)).fetchall()
    check(len(rows)<=100)
    return rows


def reconcile(policy, now, enrolled, read_subscription, read_net, lookup, clock=time.monotonic):
    """Only reduce the existing VPN budget. Never confer device rights from suite receipts."""
    check(bool(enrolled))
    return _reconcile(policy, now, enrolled, read_subscription, read_net, lookup, clock)


def _reconcile(policy, now, enrolled, read_subscription, read_net, lookup, clock=time.monotonic):
    """Shared accounting reader; None is reserved for non-authorizing reports."""
    import simo_security_billing816 as billing
    import re
    start=clock()
    extras=reviewed_costs(os.environ[KEY],now)
    owner=os.environ['SIMO_OWNER_EMAIL'].strip().lower()
    check(bool(owner) and '@' in owner)
    mode,_,_,prices,path,_=billing.config(allow_closed_live=True)
    check(mode=='live')
    rows=ledger(path,now)
    records=[]
    known={}
    for uid,email,customer,sub,binding,until in rows:
        check(0 <= clock()-start < 35)
        if email.strip().lower()==owner:
            continue
        check(email.strip().lower()==email and number(uid)>0 and number(until)>now+120)
        check(re.fullmatch(r'cus_[A-Za-z0-9]+',customer) and re.fullmatch(r'sub_[A-Za-z0-9]+',sub))
        check(re.fullmatch(r'[A-Za-z0-9_-]{16,128}',binding))
        user=lookup(email)
        check(user is not None and user['id']==uid)
        subscription=read_subscription(sub)
        check(subscription['id']==sub and subscription['items']['has_more'] is False)
        status,end=billing.subscription_state(subscription,dict(customer=customer,
            subscription=sub,binding=binding,status='active'),prices,True,now)
        check(status=='active' and end>now+120)
        inv=subscription['latest_invoice']
        check(inv['livemode'] is True and inv['customer']==customer and inv['currency']=='usd'
              and inv['amount_remaining']==0 and re.fullmatch(r'in_[A-Za-z0-9]+',inv['id']))
        plan=next(k for k,v in prices.items() if v==subscription['items']['data'][0]['price']['id'])
        amount=number(inv['amount_paid'])
        check(amount==billing.AMOUNTS[plan][0])
        months=12 if plan=='annual' else 1
        available=number(read_net(inv['id']))
        records.append((uid,sub,inv['id'],amount,available,months))
        known[uid]=available//months
    check(0<=clock()-start<35 and ledger(path,now)==rows)
    if enrolled is not None:
        check(enrolled and all(known.get(k)==v for k,v in enrolled.items()))
    return totals(records,policy.fixed_cents,policy.other_cost_cents+extras)


def report893(policy, now, read_subscription, read_net, lookup, clock=time.monotonic):
    """Read-only accounting estimate, even with zero enrolled VPN customers.

    Not a calendar-month cash ledger, a bandwidth allowance or an authorization.
    Caller supplies reviewed costs and a separate current Stripe loss reserve.
    """
    return _reconcile(policy, now, None, read_subscription, read_net, lookup, clock)


def report_summary893(report, now):
    """Reject stale, cross-month, partial or internally inconsistent reports."""
    from .simo_growth873 import month
    check(type(report) is dict and report.get('state')=='reviewed_estimate')
    check(report.get('month')==month(now) and 0<=now-number(report['observed_at'])<=1050)
    m=report['totals']
    fields={'gross_cents','available_receipts_cents','deductions_cents','expenses_cents','protected_cents','room_cents','meets_target','paid'}
    check(type(m) is dict and set(m)==fields and number(m['paid'],100)>=0)
    expected=model(m['gross_cents'],m['available_receipts_cents'],m['expenses_cents'],0)
    check(all(type(m[k]) is type(v) and m[k]==v for k,v in expected.items()))
    check(bool(m['paid'])==bool(m['gross_cents']))
    dollars=lambda c: ('-' if c<0 else '')+'$'+format(abs(c)/100,'.2f')
    return ('%d verified paying accounts; monthly equivalent receipts %s; reviewed expenses/reserves %s; '
            'room after 70%% target %s. Excludes unverified transfer costs; not authorization.' %
            (m['paid'],dollars(m['available_receipts_cents']),dollars(m['expenses_cents']),dollars(m['room_cents'])))


def quota_summary(root, now):
    """Private last-cycle result. Never infer a connection or change a grant."""
    from .gateway_publish877 import STATUS, read, unique_object
    try:
        status=json.loads(read(root/STATUS,4096),object_pairs_hook=unique_object)
        if status['state']=='disabled':
            check(0<=now-number(status['checked_at'])<=120)
            return {
                'financial_evidence_hold':'Authorization paused. Local meter, financial limits or enrollment records could not be validated.',
                'no_enrolled_accounts':'No VPN devices enrolled. No bandwidth issued.',
            }.get(status.get('hold_reason'),'VPN publishing is disabled.')
        check(0<=now-number(status['attempted_at'])<=120)
        if status['state']=='quota_hold':
            return {
                'empty_roster':'No devices enrolled. No bandwidth issued.',
                'no_approved_peers':'No enrolled device passed subscription checks. No bandwidth issued.',
                'budget_configuration':'Check the $40 fixed budget and minimum $1 invoice reserve. No bandwidth issued.',
            }.get(status.get('hold_reason'),'Quota withheld. Financial or gateway requirements remain unverified.')
        if status['state']=='published' and now<number(status['expires_at']):
            return 'Quota published. A device connection is still unverified.'
        if status['state']=='running':
            return 'Authorization check in progress.'
        return 'No current authorization confirmed. Check publisher and billing status.'
    except Exception:
        return 'No recent publisher result.'


def readiness():
    """Only read sanitized local signals. No billing request, local state write or grant."""
    from .gateway_publish877 import read, unique_object
    from .simo_meter_common878 import meter_payload
    from .vpn_worker import private_path
    result={'quota':'No recent publisher result.','meter':'Unverified','billing':'Unverified','costs':'Missing or out of date',
            'limits':'Configured, pending verification' if os.getenv('SIMO_VPN_MONTH882') else 'Missing',
            'report893':'Pending or unavailable; no financial authorization',
            'invoice901':'No current itemized preview',
            'standing901':'Not selected; existing authorization rules unchanged'}
    now=int(time.time())
    from .standing901 import configured, terms, KEY as STANDING
    if configured():
        try:
            terms(os.environ[STANDING],now)
            result['standing901']='Standing bounds configured; live validation and authorization required'
        except Exception:
            result['standing901']='HOLD — standing bounds missing or invalid'
    try:
        reviewed_costs(os.environ[KEY],now)
        if json.loads(os.environ[KEY])['month']=='standing':
            result['costs']='Standing zero-additional-expense ceiling; new paid services require review'
        else:
            result['costs']='Current month configured'
    except Exception:
        pass
    try:
        root=private_path(os.environ['SIMO_VPN_STATE879'],True)
        check(root.resolve()==root)
        result['quota']=quota_summary(root,now)
        meter_payload(json.loads(read(root/'meter878.json',8192),object_pairs_hook=unique_object),now)
        result['meter']='Current'
        watch=json.loads(read(root/'billing-watch.json',2048),object_pairs_hook=unique_object)
        check(0<=now-number(watch['attempted_at'])<=1050)
        state=watch['cost_check']
        try:
            from .simo_growth873 import month
            invoice=watch['invoice899']
            check(invoice['state']=='observed_preview' and invoice['month']==month(now))
            check(0<=now-number(invoice['observed_at'])<=1050)
            fmt=lambda n: '$'+format(number(n)/100,'.2f')
            result['invoice901']='Hosting/other '+fmt(invoice['non_transfer_cents'])+'; bandwidth '+fmt(invoice['bandwidth_cents'])+'; credits excluded '+fmt(invoice['credits_ignored_cents'])+'. Preview only.'
            if invoice.get('unexpected_products901') is True:
                result['invoice901']+=' Unexpected expense category; review required.'
        except Exception:
            pass
        if state=='within_provisional_limit':
            check(0<=now-number(watch['provider_generated_at'])<=86400)
            result['billing']='Last check within limit'
            try:
                result['report893']=report_summary893(watch['suite893'],now)
            except Exception:
                pass
        elif state=='billing_data_over_24h_old':
            result['billing']='Waiting for fresh provider data'
        elif state=='over_budget':
            result['billing']='Over budget'
        else:
            result['billing']='Pending or unavailable'
    except Exception:
        pass
    return result


def owner_preview(email,subject,lookup):
    """No payment simulation is written to the subscription or VPN databases."""
    import simo_security_billing816 as billing
    if not billing.owner(email):
        return None
    try:
        user=lookup(email)
    except Exception:
        return None
    if not subject or user is None or user['google_sub']!=subject:
        return None
    from .activation880 import policy
    try:
        fixed=policy(os.environ['SIMO_VPN_POLICY880'])['fixed_cents']
        check(fixed>=4000)
        price=billing.AMOUNTS['monthly'][0]
        # Explicit illustration, independent of the enrolled device count.
        result=[]
        for n in (0, 1, 20, 29, 30, 100):
            m=model(n*price,n*(price-159),fixed,0)
            result.append((n,format(m['gross_cents']/100,'.2f'),format(m['room_cents']/100,'.2f')))
        return dict(fixed=format(fixed/100,'.2f'),scenarios=result,signals=readiness())
    except Exception:
        return dict(scenarios=[],signals=readiness())
