"""Isolated Security Plus billing candidate. No network or database writes on import."""
import os, secrets, sqlite3, time, hmac
from simo_checkout_guard858 import reserve_checkout, CheckoutLimited
from contextlib import contextmanager, closing
from pathlib import Path

SANDBOX = {'monthly':'price_1UkevjK88uUOMlRyQeBspAFm','annual':'price_1Ukf0KK88uUOMlRyRdEeMKB3'}
AMOUNTS = {'monthly':(999,'month'), 'annual':(9999,'year')}
APP_ID=816001

class Unavailable(Exception): pass
class Conflict(Exception): pass

def flag(name): return os.getenv(name,'').lower()=='true'
def value(o,k,default=None):
    return o.get(k,default) if hasattr(o,'get') else getattr(o,k,default)

def config(*, allow_closed_live=False):
    if not flag('SIMO_SECURITY_BILLING_ENABLED'): raise Unavailable()
    mode=os.getenv('SIMO_SECURITY_BILLING_MODE','sandbox')
    if mode not in ('sandbox','live'): raise Unavailable()
    live=mode=='live'
    if live and not allow_closed_live and not flag('SIMO_SECURITY_BILLING_PUBLIC_ENABLED'): raise Unavailable()
    key=os.getenv('SIMO_SECURITY_BILLING_STRIPE_KEY','').strip()
    secret=os.getenv('SIMO_SECURITY_BILLING_WEBHOOK_SECRET','').strip()
    if not key.startswith(('sk_live_','rk_live_') if live else ('sk_test_','rk_test_')) or not secret.startswith('whsec_'): raise Unavailable()
    prices={p:os.getenv('SIMO_SECURITY_BILLING_'+p.upper()+'_PRICE_ID', '' if live else SANDBOX[p]).strip() for p in AMOUNTS}
    if len(set(prices.values()))!=2 or any(not p.startswith('price_') for p in prices.values()) or (live and set(prices.values()) & set(SANDBOX.values())): raise Unavailable()
    ai={os.getenv(n,'').strip() for n in ('STRIPE_PRICE_ID','STRIPE_PRICE_PRO_MONTHLY_ID','STRIPE_PRICE_PRO_ANNUAL_ID','STRIPE_PRICE_TEAM_MONTHLY_ID','STRIPE_PRICE_TEAM_ANNUAL_ID')}
    if set(prices.values()) & ai: raise Unavailable()
    path=Path(os.getenv('SIMO_SECURITY_BILLING_DB_PATH',''))
    if not path.is_absolute() or path.name!=f'simo-security-billing-{mode}.db' or not path.parent.is_dir() or path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink!=1)): raise Unavailable()
    base=os.getenv('SIMO_SECURITY_BILLING_BASE_URL','https://simonchat.ai').rstrip('/')
    if base not in (('https://simonchat.ai',) if live else ('https://simonchat.ai','http://127.0.0.1:5000')): raise Unavailable()
    return mode,key,secret,prices,path,base

def owner(email):
    configured=os.getenv('SIMO_OWNER_EMAIL','').strip().lower()
    return bool(configured and email==configured)

def permitted(email,mode):
    return mode=='live' or email in {v.strip().lower() for v in os.getenv('SIMO_SECURITY_BILLING_SANDBOX_EMAILS','').split(',') if v.strip()}

def checkout_permitted(email,mode):
    """Sales pause must not interrupt existing paid access or webhook processing."""
    if mode=='sandbox': return permitted(email,mode)
    if mode!='live': return False
    if flag('SIMO_SECURITY_BILLING_PUBLIC_ENABLED'): return True
    return flag('SIMO_SECURITY_BILLING_LIVE_PILOT_ENABLED') and email in {v.strip().lower() for v in os.getenv('SIMO_SECURITY_BILLING_LIVE_PILOT_EMAILS','').split(',') if v.strip()}

@contextmanager
def dbopen(path,create=False):
    if not create and not path.is_file(): raise Unavailable()
    with closing(sqlite3.connect(path if create else path.as_uri()+'?mode=rw',uri=not create,timeout=15)) as db:
        db.row_factory=sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            ident=db.execute('PRAGMA application_id').fetchone()[0]
            if ident!=APP_ID:
                if not create or ident or db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone(): raise Unavailable()
                db.execute(f'PRAGMA application_id={APP_ID}')
                db.execute('''CREATE TABLE accounts(uid INTEGER PRIMARY KEY,email TEXT NOT NULL, binding TEXT NOT NULL UNIQUE, customer TEXT UNIQUE, subscription TEXT UNIQUE, status TEXT NOT NULL DEFAULT 'none', paid_until INTEGER NOT NULL DEFAULT 0, checkout TEXT, checkout_url TEXT, checkout_expiry INTEGER NOT NULL DEFAULT 0)''')
            yield db

def entitled(email,user,now=None):
    try:
        if user is None: return False
        if owner(email): return True
        mode,_,_,_,path,_=config(allow_closed_live=True)
        if not permitted(email,mode): return False
        if not path.is_file(): return False
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.row_factory=sqlite3.Row
            if db.execute('PRAGMA application_id').fetchone()[0]!=APP_ID: return False
            row=db.execute('SELECT * FROM accounts WHERE uid=? AND email=?',(user['id'],email)).fetchone()
            return bool(row and row['status']=='active' and row['paid_until']>int(time.time() if now is None else now))
    except Exception: return False

def validate_price(price,plan,price_id,live):
    cents,interval=AMOUNTS[plan]; recurring=value(price,'recurring',{}) or {}
    return (value(price,'id')==price_id and value(price,'active') is True and value(price,'livemode') is live and value(price,'currency')=='usd' and value(price,'unit_amount')==cents and value(recurring,'interval')==interval and value(recurring,'interval_count')==1 and value(recurring,'usage_type')=='licensed')

def subscription_state(sub,row,prices,live,now):
    meta=value(sub,'metadata',{}) or {}; items=value(value(sub,'items',{}),'data',[]) or []
    if (value(sub,'livemode') is not live or value(sub,'customer')!=row['customer'] or value(meta,'simo_security_binding')!=row['binding'] or value(meta,'simo_product')!='security_plus' or not value(sub,'id')): raise Unavailable()
    if row['subscription'] and value(sub,'id')!=row['subscription'] and row['status'] not in ('canceled','incomplete_expired'): raise Conflict()
    status=str(value(sub,'status','unknown')); paid=0
    price=value(items[0],'price',{}) if len(items)==1 else {}
    plan=next((p for p,pid in prices.items() if pid==value(price,'id')),None)
    # An archived price can still renew an existing subscription. All other attributes must match.
    if plan and len(items)==1 and value(items[0],'quantity')==1 and validate_price({**dict(price),'active':True},plan,prices[plan],live):
        end=value(items[0],'current_period_end',None) or value(sub,'current_period_end',0)
        invoice=value(sub,'latest_invoice',{}) or {}
        if status=='active' and type(end) is int and end>now and value(invoice,'status')=='paid': paid=end
    return status if status!='active' or paid else 'unverified',paid

def apply_subscription(db,row,sub,prices,live,now):
    status,paid=subscription_state(sub,row,prices,live,now)
    db.execute('UPDATE accounts SET subscription=?,status=?,paid_until=?,checkout=NULL,checkout_url=NULL,checkout_expiry=0 WHERE uid=?',(value(sub,'id'),status,paid,row['uid']))

def verify_account_binding(email,user,session):
    """Checkout and portal require the verified subject of this exact account."""
    try:
        subject=session.get('verified_google_sub')
        if (not isinstance(email,str) or not email or owner(email) or user is None
            or type(user['id']) is not int or user['id']<1
            or user['email']!=email or not isinstance(subject,str) or not subject
            or subject!=session.get('google_sub') or subject!=user['google_sub']):
            raise Unavailable()
        return user['id']
    except (KeyError,IndexError,TypeError,AttributeError):
        raise Unavailable() from None


class RefreshLimited(Exception): pass


def reserve_refresh(db, uid, now):
    """Separate persistent read budget: pausing sales never disables recovery.
    At most one refresh/account/minute and 1000 across accounts/UTC day.
    Commit before the provider call, including calls which later fail.
    """
    if not db.in_transaction or type(uid) is not int or uid<1 or type(now) is not int or now<0:
        raise Unavailable()
    db.execute('CREATE TABLE IF NOT EXISTS billing904_refresh (scope TEXT PRIMARY KEY, stamp INTEGER NOT NULL, count INTEGER NOT NULL)')
    last=db.execute("SELECT stamp,count FROM billing904_refresh WHERE scope='global'").fetchone()
    if last and now<last[0]:raise RefreshLimited()
    count=last[1] if last and now//86400==last[0]//86400 else 0
    row=db.execute('SELECT stamp FROM billing904_refresh WHERE scope=?',(f'a:{uid}',)).fetchone()
    if count>=1000 or (row and now-row[0]<60):raise RefreshLimited()
    db.execute("DELETE FROM billing904_refresh WHERE scope!='global' AND stamp<?",(now-86400,))
    for scope,n in (('global',count+1),(f'a:{uid}',1)):
        db.execute('INSERT INTO billing904_refresh VALUES (?,?,?) ON CONFLICT(scope) DO UPDATE SET stamp=excluded.stamp,count=excluded.count',(scope,now,n))


def refresh_subscription(db,row,prices,live,now,retrieve_checkout,retrieve_subscription):
    """Reconcile a locally bound subscription or recorded checkout only.
    Read current provider state under the same transaction as webhook handling.
    No creation, charge, client-provided Stripe IDs, or return-URL proof.
    """
    if not db.in_transaction or not row['customer']:raise Unavailable()
    sid=row['subscription']
    if row['checkout']:
        co=retrieve_checkout(row['checkout'])
        meta=value(co,'metadata',{}) or {}
        if (value(co,'id')!=row['checkout'] or value(co,'livemode') is not live
            or value(co,'mode')!='subscription' or value(co,'customer')!=row['customer']
            or value(co,'client_reference_id')!=row['binding']
            or value(meta,'simo_product')!='security_plus'
            or value(meta,'simo_security_binding')!=row['binding']):raise Unavailable()
        status=value(co,'status')
        if status=='open':return 'pending'
        if status=='expired':
            db.execute('UPDATE accounts SET checkout=NULL,checkout_url=NULL,checkout_expiry=0 WHERE uid=?',(row['uid'],))
            return 'expired'
        if status!='complete':raise Unavailable()
        sid=value(co,'subscription')
    if not isinstance(sid,str) or not sid.startswith('sub_'):raise Unavailable()
    sub=retrieve_subscription(sid)
    if value(sub,'id')!=sid or value(value(sub,'items',{}),'has_more') is not False:raise Unavailable()
    apply_subscription(db,row,sub,prices,live,now)
    updated=db.execute('SELECT status,paid_until FROM accounts WHERE uid=?',(row['uid'],)).fetchone()
    return 'verified' if updated['status']=='active' and updated['paid_until']>now else 'not_paid'


def register_billing(app,current_email,get_user):
    import stripe
    from flask import jsonify, request, session
    def reply(data,status=200):
        r=jsonify(data);r.status_code=status;r.headers['Cache-Control']='no-store';return r
    def account():
        email=current_email()
        user=get_user(email) if email else None
        verify_account_binding(email,user,session)
        cfg=config(allow_closed_live=True)
        if not permitted(email,cfg[0]): raise Unavailable()
        return email,user['id'],cfg
    def csrf(base):
        token=session.get('simo_billing816_csrf',''); supplied=request.headers.get('X-Simo-Billing-CSRF','')
        if request.headers.get('Origin')!=base or not isinstance(token,str) or not token or not supplied.isascii() or not hmac.compare_digest(token,supplied): raise Unavailable()
    def context():
        try:
            email=current_email()
            if owner(email): return {'billing816_owner':True}
            email,uid,cfg=account()
            if 'simo_billing816_csrf' not in session:session['simo_billing816_csrf']=secrets.token_urlsafe(32)
            row=None
            if cfg[4].is_file():
                with dbopen(cfg[4]) as db:row=db.execute('SELECT * FROM accounts WHERE uid=? AND email=?',(uid,email)).fetchone()
            can_checkout=checkout_permitted(email,cfg[0])
            can_refresh=bool(row and row['customer'] and (row['subscription'] or row['checkout']))
            if not can_checkout and not can_refresh:return {'billing816_enabled':False}
            return {'billing816_enabled':True,'billing816_checkout':can_checkout,'billing904_refresh':can_refresh,'billing816_sandbox':cfg[0]=='sandbox','billing816_csrf':session['simo_billing816_csrf'],'billing816_active':bool(row and row['status']=='active' and row['paid_until']>int(time.time())),'billing816_manage':bool(row and row['customer'] and row['subscription'])}
        except Exception:return {'billing816_enabled':False}
    @app.post('/api/simo-security/billing/checkout')
    def checkout816():
        try:
            email,uid,(mode,key,_,prices,path,base)=account();csrf(base)
            if not checkout_permitted(email,mode):return reply({'error':'New Security Plus subscriptions are not available.'},403)
            if not request.is_json or not request.content_length or request.content_length>128: return reply({'error':'Invalid request'},400)
            data=request.get_json(silent=True)
            if not isinstance(data,dict) or set(data)!={'plan'} or data['plan'] not in ('monthly','annual'):return reply({'error':'Invalid plan'},400)
            plan=data['plan']; live=mode=='live'; now=int(time.time())
            with dbopen(path,create=True) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=?',(uid,)).fetchone()
                if row is None:
                    db.execute('INSERT INTO accounts(uid,email,binding) VALUES (?,?,?)',(uid,email,secrets.token_urlsafe(24)))
                    row=db.execute('SELECT * FROM accounts WHERE uid=?',(uid,)).fetchone()
                if row['email']!=email:raise Conflict()
                reserve_checkout(db,uid)
            # Commit binding before any provider call; retry uses stable customer key.
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=?',(uid,)).fetchone()
                if not row['customer']:
                    cust=stripe.Customer.create(email=email,metadata={'simo_product':'security_plus','simo_security_binding':row['binding']},api_key=key,idempotency_key='simo816-customer-'+row['binding'])
                    db.execute('UPDATE accounts SET customer=? WHERE uid=?',(value(cust,'id'),uid))
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=?',(uid,)).fetchone()
                if row['subscription'] and row['status'] not in ('canceled','incomplete_expired'):raise Conflict()
                # Never create a second subscription while an earlier checkout can complete.
                if row['checkout']:
                    previous=stripe.checkout.Session.retrieve(row['checkout'],api_key=key)
                    if value(previous,'status')=='open' and row['checkout_expiry']>now:return reply({'url':row['checkout_url']})
                    if value(previous,'status')!='expired':raise Conflict()
                price=stripe.Price.retrieve(prices[plan],api_key=key)
                if not validate_price(price,plan,prices[plan],live):raise Unavailable()
                meta={'simo_product':'security_plus','simo_security_binding':row['binding']}
                # A previous provider success with a failed local write is detected before creating another session.
                # Provider list guard also rejects any open checkout from an interrupted local write.
                sessions=stripe.checkout.Session.list(customer=row['customer'],status='open',limit=1,api_key=key)
                if value(sessions,'data',[]):raise Conflict()
                subs=stripe.Subscription.list(customer=row['customer'],status='all',limit=100,api_key=key)
                if value(subs,'has_more',False) or any(value(s,'status') not in ('canceled','incomplete_expired') for s in value(subs,'data',[]) or []):raise Conflict()
                attempt=secrets.token_urlsafe(18)
                co=stripe.checkout.Session.create(mode='subscription',customer=row['customer'],line_items=[{'price':prices[plan],'quantity':1}],payment_method_types=['card'],client_reference_id=row['binding'],metadata=meta,subscription_data={'metadata':meta},success_url=base+'/simo-security?billing=returned',cancel_url=base+'/simo-security?billing=canceled',api_key=key,idempotency_key='simo816-checkout-'+attempt)
                db.execute('UPDATE accounts SET checkout=?,checkout_url=?,checkout_expiry=? WHERE uid=?',(value(co,'id'),value(co,'url'),value(co,'expires_at'),uid))
                return reply({'url':value(co,'url')})
        except CheckoutLimited:return reply({'error':'Checkout attempt limit reached. Please try again later.'},429)
        except Conflict:return reply({'error':'Existing subscription or checkout. Manage it before purchasing again.'},409)
        except Exception:return reply({'error':'Security billing unavailable.'},503)
    @app.post('/api/simo-security/billing/refresh')
    def refresh904():
        try:
            email,uid,(mode,key,_,prices,path,base)=account();csrf(base)
            if not request.is_json or not 0<(request.content_length or 0)<=16 or request.get_json(silent=True)!={}:return reply({'error':'Invalid request'},400)
            now=int(time.time())
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=? AND email=?',(uid,email)).fetchone()
                if not row or not row['customer'] or not (row['subscription'] or row['checkout']):raise Unavailable()
                reserve_refresh(db,uid,now)
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=? AND email=?',(uid,email)).fetchone()
                if not row:raise Unavailable()
                state=refresh_subscription(db,row,prices,mode=='live',int(time.time()),
                    lambda sid:stripe.checkout.Session.retrieve(sid,api_key=key),
                    lambda sid:stripe.Subscription.retrieve(sid,expand=['latest_invoice'],api_key=key))
            return reply({'state':state})
        except RefreshLimited:return reply({'error':'Payment refresh limit reached. Try again later.'},429)
        except Exception:return reply({'error':'Payment status could not be verified. No new checkout was created.'},503)
    @app.post('/api/simo-security/billing/portal')
    def portal816():
        try:
            email,uid,(_,key,_,_,path,base)=account();csrf(base)
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE uid=? AND email=?',(uid,email)).fetchone()
                if not row or not row['customer'] or not row['subscription']:raise Unavailable()
                customer=row['customer']
            portal=stripe.billing_portal.Session.create(customer=customer,return_url=base+'/simo-security',api_key=key)
            return reply({'url':value(portal,'url')})
        except Exception:return reply({'error':'Subscription management unavailable.'},503)
    @app.post('/api/simo-security/billing/webhook')
    def webhook816():
        try:mode,key,secret,prices,path,_=config(allow_closed_live=True)
        except Exception:return reply({'error':'Unavailable'},503)
        if request.content_length is None or not 0<request.content_length<=262144:return reply({'error':'Invalid event'},400)
        try:event=stripe.Webhook.construct_event(request.get_data(cache=False),request.headers.get('Stripe-Signature',''),secret)
        except Exception:return reply({'error':'Invalid signature'},400)
        if value(event,'livemode') is not (mode=='live'):return reply({'error':'Mode mismatch'},400)
        kind=value(event,'type',''); obj=value(value(event,'data',{}),'object',{}) or {}; customer=value(obj,'customer')
        if kind not in ('checkout.session.completed','checkout.session.async_payment_succeeded','customer.subscription.created','customer.subscription.updated','customer.subscription.deleted','invoice.paid','invoice.payment_failed'):return reply({'ok':True})
        if not isinstance(customer,str) or not path.is_file():return reply({'ok':True})
        try:
            with dbopen(path) as db:
                row=db.execute('SELECT * FROM accounts WHERE customer=?',(customer,)).fetchone()
                if not row:return reply({'ok':True})
                sid=value(obj,'id') if kind.startswith('customer.subscription.') else value(obj,'subscription')
                if not sid and kind.startswith('invoice.'):
                    sid=value(value(value(obj,'parent',{}),'subscription_details',{}),'subscription')
                if not isinstance(sid,str) or not sid.startswith('sub_'):return reply({'ok':True})
                # Read current provider state under the transaction to avoid stale event ordering.
                sub=stripe.Subscription.retrieve(sid,expand=['latest_invoice'],api_key=key)
                apply_subscription(db,row,sub,prices,mode=='live',int(time.time()))
            return reply({'ok':True})
        except Conflict:return reply({'error':'Subscription conflict requires review'},409)
        except Exception:return reply({'error':'Retry required'},503)
    return context
