"""Fail-closed financial source for the existing issuer. Read-only Stripe access.
Provider anchor is an operator-reviewed daily record, NOT invented by this code.
A trusted gateway reports its persistent aggregate meter over authenticated TLS.
No new provider charges, billing changes or traffic activation on import.
"""
import datetime as dt, hashlib, hmac, json, os, re, ssl, time, urllib.parse, urllib.request
from pathlib import Path
from .simo_vpn_budget869 import check, number
from .simo_growth873 import month
from .gateway_lease834 import unique_object
from .gateway_publish877 import read, atomic, config
from .gateway_transport835 import read_credential, HEADERS
from .vpn_worker import NoRedirect, private_path

from .simo_meter_common878 import PATH, URL, MAX, MAX_METER_AGE, month_start, meter_payload
MAX_ANCHOR_AGE=86400
MAX_LOSS_AGE=300

def load(path):return json.loads(read(path,MAX),object_pairs_hook=unique_object)

def stripe_page(key,query,*,opener=None):
    check(isinstance(key,str) and key.startswith('rk_live_'))
    url='https://api.stripe.com/v1/balance_transactions?'+urllib.parse.urlencode(query)
    op=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+key,'Stripe-Version':'2020-08-27','Accept':'application/json'})
    with op.open(req,timeout=5) as response:
        check(response.status==200 and response.geturl()==url and response.headers.get_content_type()=='application/json')
        data=response.read(1048577);check(0<len(data)<=1048576)
        return json.loads(data,object_pairs_hook=unique_object)

def losses(key,now,*,page=stripe_page,clock=time.monotonic):
    """Entire Stripe account negative non-payout net movements this UTC month.
    Deliberately conservative: may double count refunds/fees, including AI business.
    Unknown currencies, truncated pages, duplicate records or timeout => hold.
    Positive reversals are not credited. No claim of final future chargeback costs.
    """
    start=month_start(now);query={'limit':100,'created[gte]':start,'created[lte]':now}
    seen=set();total=0;started=clock()
    for _ in range(10):
        check(0<=clock()-started<40)
        r=page(key,dict(query));check(r['object']=='list' and type(r['has_more']) is bool and type(r['data']) is list and len(r['data'])<=100)
        for x in r['data']:
            ident=x['id'];check(isinstance(ident,str) and re.fullmatch(r'txn_[A-Za-z0-9]+',ident) and ident not in seen)
            seen.add(ident);check(start<=number(x['created'])<=now and x['currency']=='usd' and type(x['net']) is int and abs(x['net'])<=10**15 and isinstance(x['type'],str))
            if x['net']<0 and x['type'] not in ('payout',):total+=-x['net'];number(total)
        if not r['has_more']:return total
        check(bool(r['data']));query['starting_after']=r['data'][-1]['id']
    raise ValueError('Loss feed incomplete')


def receive(c,m,now,*,evidence=None):
    """Atomic, replay-resistant meter receipt under a separate lock."""
    import fcntl, stat
    state,_=config(c);target=state/'meter878.json'
    meter_payload(m,now)
    fd=os.open(state/'meter878.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        st=os.fstat(lock.fileno());check(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and st.st_nlink==1 and not st.st_mode&0o077)
        fcntl.flock(lock,fcntl.LOCK_EX)
        if target.exists():
            old=load(target);check(m['last_seen']>old['last_seen'])
            if m['month']==old['month']:
                check(m['first_seen']==old['first_seen'] and all(m[k]>=old[k] for k in ('eth_out','tun_tx','tun_rx')))
            else:
                # Step 886: retain boundary observations without authorizing any
                # new usage. Failure must not interrupt existing meter delivery.
                from .rollover886 import record
                try:
                    record(state,old,m,now,write=atomic)
                except Exception:
                    pass
        if evidence is not None:
            from .counter_evidence903 import FILE, advance
            proof=state/FILE
            prior=load(proof) if proof.exists() else None
            # A legacy-only receipt cannot refresh this separate proof. The
            # authorization reader requires the proof to match the exact meter.
            result=advance(m,evidence,now,prior)
            atomic(proof,json.dumps(result,separators=(',',':')).encode('ascii'))
        atomic(target,json.dumps(m,separators=(',',':')).encode('ascii'))

def mount(app,config_path,*,clock=time.time):
    def handle(env,start):
        from .retirement903 import PATH as RETIRE_PATH
        if env.get('PATH_INFO')==RETIRE_PATH:
            return receive_retirement(env,start,config_path,clock)
        if env.get('PATH_INFO')!=PATH:return app(env,start)
        status='404 Not Found'
        try:
            c=json.loads(read(config_path,32768),object_pairs_hook=unique_object);check(c.get('enabled') is True and c.get('reconcile878') is True)
            auth=env.get('HTTP_AUTHORIZATION','');expected='Bearer '+read_credential(c['meter_credential'])
            check(type(auth) is str and auth.isascii() and hmac.compare_digest(auth,expected) and env.get('REQUEST_METHOD')=='POST' and not env.get('QUERY_STRING'))
            status='400 Bad Request';n=int(env.get('CONTENT_LENGTH','0'));check(0<n<=MAX and env.get('CONTENT_TYPE','').split(';')[0]=='application/json')
            raw=env['wsgi.input'].read(n);check(len(raw)==n)
            payload=json.loads(raw,object_pairs_hook=unique_object)
            if type(payload) is dict and set(payload)=={'meter','counter_evidence903'}:
                receive(c,payload['meter'],int(clock()),evidence=payload['counter_evidence903'])
            else:
                receive(c,payload,int(clock()))
            status='200 OK'
        except Exception:pass
        if status == '200 OK':
            try:
                from .billing_watch import schedule
                schedule(c['state_dir'])
            except Exception:
                # A billing watch failure must never reject a recorded meter.
                pass
        start(status,HEADERS+[('Content-Length','2')]);return [b'{}']
    return handle

def receive_retirement(env,start,config_path,clock=time.time):
    """Existing private gateway meter credential; no customer-facing write path."""
    from .retirement903 import MAX as LIMIT, settle_receipt
    from .vpn_worker import private_path
    status='404 Not Found'
    try:
        c=json.loads(read(config_path,32768),object_pairs_hook=unique_object)
        check(os.getenv('SIMO_VPN_RETIRE903')=='true' and c.get('enabled') is True
              and c.get('reconcile878') is True and c.get('quota877') is True)
        supplied=env.get('HTTP_AUTHORIZATION',''); expected='Bearer '+read_credential(c['meter_credential'])
        check(type(supplied) is str and supplied.isascii() and hmac.compare_digest(supplied,expected)
              and env.get('REQUEST_METHOD')=='POST' and not env.get('QUERY_STRING'))
        status='400 Bad Request'
        n=int(env.get('CONTENT_LENGTH','0'))
        check(0<n<=LIMIT and env.get('CONTENT_TYPE','').split(';')[0]=='application/json')
        raw=env['wsgi.input'].read(n);check(len(raw)==n)
        state,_=config(c)
        ledger=private_path(c['quota_ledger']);check(ledger==state/'quota.sqlite' and ledger.stat().st_nlink==1)
        settle_receipt(ledger,json.loads(raw,object_pairs_hook=unique_object),int(clock()))
        status='200 OK'
    except Exception:pass
    start(status,HEADERS+[('Content-Length','2')]);return [b'{}']


def snapshot(c,state,*,clock=time.time,loss_reader=losses):
    """Never refresh the timestamp of stale provider or meter evidence.
    Anchor must bound entire team usage not covered by meter and future other
    workloads; it must also bound all non-transfer costs for the period.
    Count whole gateway month egress again, even when overlapping provider usage.
    No modeled savings or estimated provider inclusion credited automatically.
    """
    from .monthly882 import KEY, limits
    now=int(clock())
    m=meter_payload(load(state/'meter878.json'),now)
    monthly = KEY in os.environ
    a = limits(m, now) if monthly else load(c['provider_anchor'])
    required={'month','observed_at','included_lower_bytes','team_used_upper_bytes','unmetered_upper_bytes','fixed_cents','other_cost_upper_cents','historical_loss_reserve_cents','meter_first_seen','reviewed'}
    check(set(a)==required and a['reviewed'] is True and a['month']==month(now))
    observed=number(a['observed_at']);check(month_start(now)<=observed<=now and (monthly or now-observed<=MAX_ANCHOR_AGE))
    check(number(a['meter_first_seen'])==m['first_seen'] and m['first_seen']<=observed)
    for k in required-{'month','reviewed'}:number(a[k])
    # Only validated Step 882 monthly policy can opt into zero free transfer.
    all_billed = monthly and a['included_lower_bytes'] == 0
    # Explicit owner opt-in, only with reviewed positive included allowance
    # and the live Step 883 provider guard. Never turn a planning estimate
    # or a zero-inclusion policy into prepaid startup capacity.
    from .provider883 import TOKEN
    startup = (os.environ.get('SIMO_VPN_STARTUP_INCLUDED889') == 'true'
               and monthly and not all_billed and bool(os.environ.get(TOKEN)))
    check(a['fixed_cents']>0 and (a['included_lower_bytes']>0 or all_billed))
    from .cost881 import cost_observation
    fixed, billed_at = cost_observation(c, a, now)
    if monthly:
        check(billed_at >= observed)
    from .standing901 import configured, expense_guard, expense_adjustment
    other_direct=a['other_cost_upper_cents']
    if configured():
        # Separate observed provider excess from the fixed ceiling only for
        # explicitly approved all-billed standing bounds. Legacy path unchanged.
        check(monthly and all_billed and not startup)
        fixed,other_direct=expense_adjustment(c,a,fixed,expense_guard(now))
    else:
        check(fixed <= number(c["fixed_cents"]))
    # Cache only a genuinely observed full loss read, not a refreshed timestamp.
    p=state/'loss878.json';cached=load(p) if p.exists() else None
    if not cached or cached['month']!=month(now) or not 0<=now-number(cached['stamp'])<=MAX_LOSS_AGE:
        loss=number(loss_reader(os.environ.get('SIMO_VPN_STRIPE_READ_KEY',''),now));cached={'month':month(now),'stamp':now,'loss':loss};atomic(p,json.dumps(cached).encode('ascii'))
    end=int(clock());check(0<=end-now<=45 and (monthly or end-observed<=MAX_ANCHOR_AGE) and 0<=end-billed_at<=86400 and 0<=end-m['last_seen']<=MAX_METER_AGE and 0<=end-number(cached['stamp'])<=MAX_LOSS_AGE and month(end)==month(now))
    used=number(a['team_used_upper_bytes']+a['unmetered_upper_bytes']+m['eth_out'])
    return {**({'all_transfer_billed888':True} if all_billed else {}),**({'startup_included889':True} if startup else {}),'stamp':end,'cost_stamp':end,'provider_observed_at':billed_at if monthly else observed,'loss_observed_at':cached['stamp'],'complete':True,'provider_reconciled':True,'costs_reconciled':True,'refunds_reconciled':True,'fixed_cents':fixed,'other_direct_cents':other_direct,'unrecovered_losses_cents':number(cached['loss']+a['historical_loss_reserve_cents']),'included':a['included_lower_bytes'],'used':used,'meter':m}

