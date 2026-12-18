"""Opt-in owner-side lease publisher. Linux, authoritative app host only.
No imports start services. No provider writes. Operator roster is private.
"""
import argparse, hashlib, hmac, json, os, re, sqlite3, ssl, stat, sys, tempfile, time
import urllib.parse, urllib.request
from contextlib import closing
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .gateway_lease834 import issue, verify, network, unique_object
from .gateway_transport835 import HEADERS, PATH, read_credential
from .provisioning import Provisioner
from .vpn_worker import private_path, NoRedirect
import simo_security_billing816 as billing

INTERVAL=60
MAX_RUNTIME=60
MAX_ROSTER=131072
LEASE='gateway-lease.json'
STATUS='publisher-status.json'

def read(path, limit):
    p=private_path(path)
    if p.stat().st_nlink!=1: raise ValueError('Private regular file required')
    with p.open('rb') as f: data=f.read(limit+1)
    if not data or len(data)>limit: raise ValueError('Invalid file size')
    return data

def atomic(path, data):
    fd, name=tempfile.mkstemp(dir=path.parent,prefix='.publish-')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

def save(path,value): atomic(path,json.dumps(value,separators=(',',':')).encode('ascii'))

def config(c):
    if not isinstance(c,dict):raise ValueError('Invalid configuration')
    state=private_path(c['state_dir'],True)
    if state.resolve()!=state:raise ValueError('Canonical private state directory required')
    capacity=c['capacity']
    if type(capacity) is not int or not 1<=capacity<=20:raise ValueError('Pilot capacity exceeded')
    binding=dict(server_key=Provisioner.key(c['server_key']),subnet=str(network(c['network'])),capacity=capacity)
    paths=[Path(c[k]) for k in ('roster','signing_key','delivery_credential','users_db')]
    if any(not p.is_absolute() or p.resolve()!=p for p in paths) or len(set(paths+[state/LEASE,state/STATUS,state/'publisher.lock']))!=7:raise ValueError('Separate canonical input files required')
    return state,binding

def roster(c,binding):
    raw=read(c['roster'],MAX_ROSTER)
    rows=json.loads(raw,object_pairs_hook=unique_object)
    if not isinstance(rows,list) or len(rows)>binding['capacity']:raise ValueError('Pilot roster capacity exceeded')
    return raw,rows

def lookup(dbpath):
    p=Path(dbpath)
    if not p.is_absolute() or p.resolve()!=p or not p.is_file():raise ValueError('Existing canonical users database required')
    def get(email):
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.row_factory=sqlite3.Row
            return db.execute('SELECT id,email,google_sub FROM users WHERE email=?',(email,)).fetchone()
    return get

def stripe_read(secret,subscription,*,opener=None):
    if not isinstance(secret,str) or not secret.startswith('rk_live_') or not re.fullmatch(r'sub_[A-Za-z0-9]+',subscription):raise ValueError('Restricted live read credential required')
    url='https://api.stripe.com/v1/subscriptions/'+subscription+'?'+urllib.parse.urlencode({'expand[]':'latest_invoice'})
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+secret,'Accept':'application/json'},method='GET')
    if opener is None:opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(req,timeout=5) as r:
        if r.status!=200 or r.geturl()!=url or r.headers.get_content_type()!='application/json':raise ValueError('Unexpected Stripe response')
        data=r.read(1048577)
        if len(data)>1048576:raise ValueError('Oversized response')
        return json.loads(data,object_pairs_hook=unique_object)

def publisher(c,*,retrieve=None,account_lookup=None,wall=time.time,mono=time.monotonic,quota_publish=None):
    import fcntl
    state,binding=config(c); lease=state/LEASE; status=state/STATUS
    # Protected directory and O_NOFOLLOW prevent lock-file symlink traversal.
    fd=os.open(state/'publisher.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        st=os.fstat(lock.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid() or st.st_mode&0o077:raise ValueError('Invalid publisher lock')
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'state':'busy'}
        def stop(result,attempt=None,*,reason=None):
            lease.unlink(missing_ok=True)
            if quota_publish is not None:(state/'gateway-quota.json').unlink(missing_ok=True)
            value={'state':result,'attempted_at':attempt,'traffic_protection_verified':False}
            if result=='disabled':
                # Keep attempted_at unset so a new enrollment can run immediately.
                value['checked_at']=int(wall())
                hold=c.get('scheduler_hold')
                if hold in ('financial_evidence_hold','no_enrolled_accounts'):
                    value['hold_reason']=hold
            if reason is not None:
                value['hold_reason']=reason
            save(status,value);return value
        if c.get('enabled') is not True or c.get('publisher837') is not True:return stop('disabled')
        start=int(wall()); started=mono()
        try:
            prior=json.loads(read(status,4096)) if status.exists() else {}
            prev=prior.get('attempted_at')
            if prev is not None:
                if type(prev) is not int or start<prev:return stop('clock_unverified',prev)
                if start-prev<INTERVAL:return {'state':'cooldown'}
            # Reserve the cycle before any external requests. An interrupted run
            # cannot immediately start another batch. Existing lease still expires.
            save(status,{**{k:prior[k] for k in ('roster_digest','lease_digest','published_at','expires_at') if k in prior},'state':'running','attempted_at':start,'traffic_protection_verified':False})
            mode,*_=billing.config(allow_closed_live=True) if quota_publish is not None else billing.config()
            if mode!='live':return stop('billing_unavailable',start)
            raw,rows=roster(c,binding)
            if quota_publish is not None:
                if not rows:
                    return stop('quota_hold',start,reason='empty_roster')
                if os.getenv('SIMO_VPN_PAID880')=='true':
                    fixed=c.get('fixed_cents')
                    reserve=c.get('invoice_reserve_cents')
                    if type(fixed) is not int or fixed!=4000 or type(reserve) is not int or reserve<100:
                        return stop('quota_hold',start,reason='budget_configuration')
            signer=Ed25519PrivateKey.from_private_bytes(read(c['signing_key'],32))
            read_credential(c['delivery_credential'])
            get=account_lookup or lookup(c['users_db'])
            if retrieve is None:
                secret=os.environ.get('SIMO_VPN_STRIPE_READ_KEY','')
                if not secret.startswith('rk_live_'):return stop('billing_unavailable',start)
                retrieve=lambda sub:stripe_read(secret,sub)
            calls=0
            cache={}
            def limited(sub):
                nonlocal calls
                if sub in cache:return cache[sub]
                if calls>=binding['capacity'] or not 0<=mono()-started<MAX_RUNTIME:raise ValueError('Cycle budget exhausted')
                calls+=1
                cache[sub]=retrieve(sub)
                return cache[sub]
            # issue uses its own current clock for production. Test clocks are
            # fixed explicitly only when supplied to this function.
            lease_raw=issue(signer,rows,get,('vpn',),limited,server_key=binding['server_key'],subnet=binding['subnet'],now=None if wall is time.time else start)
            end=int(wall())
            if end<start or not 0<=mono()-started<MAX_RUNTIME or read(c['roster'],MAX_ROSTER)!=raw:raise ValueError('Review stale or roster changed')
            peers,expires=verify(signer.public_key(),lease_raw,**binding,now=end)
            if quota_publish is not None:
                if not peers:
                    return stop('quota_hold',start,reason='no_approved_peers')
                quota=quota_publish(state, binding, rows, signer, lease_raw, get, limited, wall)
                if quota.get('state')!='published':return stop('quota_hold',start,reason='quota_unavailable')
                if read(c['roster'],MAX_ROSTER)!=raw:return stop('roster_changed',start)
            atomic(lease,lease_raw)
            result={'state':'published','attempted_at':start,'published_at':end,'expires_at':expires,'approved_peers':len(peers),'stripe_reads':calls,'roster_digest':hashlib.sha256(raw).hexdigest(),'lease_digest':hashlib.sha256(lease_raw).hexdigest(),'traffic_protection_verified':False}
            save(status,result);return result
        except Exception:return stop('degraded',start)

def endpoint(app, config_path):
    """Wrap the existing WSGI application explicitly on the authoritative host.
    Other routes are unchanged. Reverse proxy must enforce TLS/rate limits.
    """
    def wrapped(env,start_response):
        if env.get('PATH_INFO')!=PATH:return app(env,start_response)
        code='404 Not Found';body=b'{}'
        try:
            c=json.loads(read(config_path,32768),object_pairs_hook=unique_object)
            if c.get('enabled') is not True or c.get('publisher837') is not True or env.get('REQUEST_METHOD')!='GET' or env.get('QUERY_STRING'):raise ValueError('Disabled')
            supplied=env.get('HTTP_AUTHORIZATION','');expected='Bearer '+read_credential(c['delivery_credential'])
            if not isinstance(supplied,str) or not supplied.isascii() or not hmac.compare_digest(supplied,expected):raise ValueError('Denied')
            code='503 Service Unavailable'
            state,binding=config(c)
            # A normal review may serve the last still-valid lease, but a changed
            # roster or failed review immediately withdraws it. No expired fallback.
            status=json.loads(read(state/STATUS,4096));raw,_=roster(c,binding)
            if status.get('state') not in ('published','running') or status.get('roster_digest')!=hashlib.sha256(raw).hexdigest():raise ValueError('No current publication')
            lease_raw=read(state/LEASE,8192)
            if hashlib.sha256(lease_raw).hexdigest()!=status.get('lease_digest'):raise ValueError('Publication mismatch')
            signer=Ed25519PrivateKey.from_private_bytes(read(c['signing_key'],32))
            verify(signer.public_key(),lease_raw,**binding)
            body=lease_raw;code='200 OK'
        except Exception:pass
        start_response(code,HEADERS+[('Content-Length',str(len(body)))]);return [body]
    return wrapped

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);p.add_argument('--publish',action='store_true');a=p.parse_args()
    if sys.platform!='linux' or not a.publish:p.error('Linux and explicit --publish required')
    try:
        c=json.loads(read(a.config,32768),object_pairs_hook=unique_object);r=publisher(c)
        print(json.dumps({k:v for k,v in r.items() if k in ('state','attempted_at','expires_at','approved_peers','stripe_reads','traffic_protection_verified')}));return int(r['state'] not in ('published','busy','cooldown','disabled'))
    except Exception:print('Publisher unavailable');return 1
if __name__=='__main__':raise SystemExit(main())
