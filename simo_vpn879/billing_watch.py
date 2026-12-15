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


def _invoice_split899(data, now):
    """Observed daily preview, not a complete or real-time provider cost bound.
    Ignore discounts; unknown positive charges are conservatively non-transfer.
    No authorization path uses this reporting estimate.
    """
    import re
    from decimal import Decimal, ROUND_CEILING
    from datetime import datetime, timezone
    if type(data) is not dict:
        raise ValueError('Invalid invoice preview')
    rows = data['invoice_items']
    pages = data.get('links', {}).get('pages', {})
    total = data['meta']['total']
    if (type(rows) is not list or type(total) is not int or
            not 0 < len(rows) == total <= 200 or pages.get('next')):
        raise ValueError('Incomplete invoice preview')
    month = datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m')
    fixed = bandwidth = credits = Decimal(0)
    unexpected = False
    for row in rows:
        amount = row['amount']
        product = row['product']
        if (type(amount) is not str or not re.fullmatch(r'-?[0-9]{1,10}(?:\.[0-9]{1,12})?', amount)
                or type(product) is not str or not product):
            raise ValueError('Invalid invoice line')
        value = Decimal(amount)
        if value < 0:
            credits -= value
            continue
        start = datetime.fromisoformat(row['start_time'].replace('Z', '+00:00'))
        end = datetime.fromisoformat(row['end_time'].replace('Z', '+00:00'))
        if (start.utcoffset() is None or end.utcoffset() is None or
                start.astimezone(timezone.utc).strftime('%Y-%m') != month or
                not start.timestamp() <= end.timestamp() <= now):
            raise ValueError('Unverified invoice period')
        if product == 'Bandwidth':
            bandwidth += value
        else:
            fixed += value
            if value > 0 and product != 'Droplets':
                unexpected = True
    cents = lambda v: int((v*100).to_integral_value(rounding=ROUND_CEILING))
    return dict(state='observed_preview', month=month, observed_at=now,
                non_transfer_cents=cents(fixed), bandwidth_cents=cents(bandwidth),
                credits_ignored_cents=cents(credits),unexpected_products901=unexpected)


def _invoice899(now):
    import urllib.request
    from .gateway_publish877 import unique_object
    url = 'https://api.digitalocean.com/v2/customers/my/invoices/preview?per_page=200'
    key = os.environ['SIMO_DO_BALANCE_TOKEN881']
    if not key or not key.isprintable() or key.strip() != key:
        raise ValueError('Missing read credential')
    req = urllib.request.Request(url, headers={'Authorization':'Bearer '+key,'Accept':'application/json'})
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), cost881.NoRedirect())
    with client.open(req, timeout=5) as r:
        if r.status != 200 or r.geturl() != url or r.headers.get_content_type() != 'application/json':
            raise ValueError('Invalid invoice response')
        raw = r.read(1048577)
        if not 0 < len(raw) <= 1048576:
            raise ValueError('Invalid invoice size')
        return _invoice_split899(json.loads(raw,object_pairs_hook=unique_object), int(time.time()))


def _report_costs(terms, now, loss, invoice):
    """Use the same standing expense and loss reserves as signed authorization.

    The report remains non-authorizing; missing standing evidence must not
    produce a positive room estimate. Legacy reporting remains unchanged.
    """
    from .simo_vpn_budget869 import check, number
    from .simo_growth873 import month
    from .standing901 import configured, terms as standing_terms, KEY, expense_adjustment
    fixed = number(terms['fixed_cents'])
    extra = number(terms['other_cost_cents'] + number(loss))
    if configured():
        standing, approved_fixed = standing_terms(os.environ[KEY], now)
        check(approved_fixed == fixed)
        check(type(invoice) is dict and invoice['state'] == 'observed_preview')
        check(invoice['month'] == month(now))
        check(0 <= now - number(invoice['observed_at']) <= 1050)
        floor = max(fixed, number(standing['non_do_fixed_upper_cents'] +
                                  number(invoice['non_transfer_cents'])))
        fixed, extra = expense_adjustment(terms, dict(standing, fixed_cents=approved_fixed), floor, invoice)
        return fixed, number(extra + loss + standing['historical_loss_reserve_cents'])
    if invoice is not None and invoice.get('state') == 'observed_preview':
        check(invoice['month'] == month(now))
        bound = int(os.environ['SIMO_NON_DO_FIXED_UPPER_CENTS881'])
        check(bound > 0)
        fixed = max(fixed, number(bound + invoice['non_transfer_cents']))
        extra = number(extra + number(invoice['bandwidth_cents']))
    return fixed, extra


def _suite893(root, now, provider_stamp, *, clock=time.time, invoice=None):
    """Independent owner reporting only; never used to issue a signed lease."""
    from .simo_vpn_budget869 import Policy, GIB, check, number
    from .simo_growth873 import month
    from .gateway_publish877 import lookup, stripe_read, unique_object
    from .simo_stripe_settlement876 import settlement
    from .simo_reconcile878 import losses
    from .suite_margin import report893, reviewed_costs, KEY
    try:
        check(0<=now-number(provider_stamp)<=86400)
        check(os.getenv('SIMO_VPN_PAID880')!='true')
        terms=policy(os.environ['SIMO_VPN_POLICY880'])
        check(terms['fixed_cents']>=4000)
        # Fail before Stripe I/O for an unreviewed month or missing credential.
        reviewed_costs(os.environ[KEY],now)
        secret=os.environ['SIMO_VPN_STRIPE_READ_KEY']
        check(secret.startswith('rk_live_'))
        import simo_security_billing816 as billing
        check(billing.config(allow_closed_live=True)[0]=='live')
        base=json.loads(read(root/'issuer.json',32768),object_pairs_hook=unique_object)
        get=lookup(base['users_db'])
        # Account-wide negative movements are conservative (can double count).
        loss=number(losses(secret,now))
        cost_now = int(clock())
        check(0 <= cost_now - now <= 90 and month(cost_now) == month(now))
        fixed, extra = _report_costs(terms, cost_now, loss, invoice)
        terms_policy=Policy(fixed,extra,5000,200*GIB)
        settled=settlement(secret,reserve_cents=terms['invoice_reserve_cents'])
        totals=report893(terms_policy,now,lambda sub:stripe_read(secret,sub),settled,get)
        end=int(clock())
        check(0<=end-now<=90 and month(end)==month(now) and 0<=end-provider_stamp<=86400)
        return dict(state='reviewed_estimate',month=month(now),observed_at=end,totals=totals)
    except Exception:
        return dict(state='hold')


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
        # Preserve the original billing result even if suite reporting fails.
        # Commit the existing result before the optional second read-only stage.
        atomic(target, json.dumps(record).encode())
        # Existing report and original budget hold are retained if the preview
        # is unavailable. The preview is never an authorization or usage limit.
        try:
            record['invoice899'] = _invoice899(now)
        except Exception:
            record['invoice899'] = {'state':'hold'}
        if result == 'within_provisional_limit':
            try:
                record['suite893'] = _suite893(root, now, stamp, clock=clock, invoice=record['invoice899'])
            except Exception:
                record['suite893'] = {'state':'hold'}
        else:
            record['suite893'] = {'state':'hold'}
        atomic(target, json.dumps(record).encode())
        keys = ('cost_check','monthly_policy_present','enrollment_switch','endpoint_present')
        if any(record[k] != old.get(k) for k in keys):
            print('SIMO VPN billing watch', json.dumps({k:record[k] for k in keys}),
                  'traffic authorization unchanged', flush=True)
        prev_invoice=old.get('invoice899',{})
        keys899=('state','month','non_transfer_cents','bandwidth_cents','credits_ignored_cents','unexpected_products901')
        if any(record['invoice899'].get(k)!=prev_invoice.get(k) for k in keys899):
            print('SIMO invoice 899:',json.dumps({k:record['invoice899'].get(k) for k in keys899}),
                  'preview only; traffic authorization unchanged',flush=True)
        if record['suite893']['state'] != old.get('suite893',{}).get('state'):
            print('SIMO suite 893: '+record['suite893']['state']+'; traffic authorization unchanged',flush=True)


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
