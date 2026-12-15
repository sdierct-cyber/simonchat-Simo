"""Opt-in account-bound customer browser warnings; local list lookups only."""
import hashlib, hmac, os, re, secrets, sqlite3, time
from contextlib import closing, contextmanager
from pathlib import Path
from simo_security_customer_confirm import confirm, enabled as confirmation_enabled
from simo_security_billing816 import entitled

TOKEN=re.compile(r'simo781_[A-Za-z0-9_-]{43}\Z')
HEX=re.compile(r'[0-9a-f]{64}\Z')
TTL=7*86400
KINDS=('MALWARE','SOCIAL_ENGINEERING','UNWANTED_SOFTWARE')
ORIGINS={'http://127.0.0.1:5000','https://simonchat.ai'}
APP_ID=781031

class Denied(Exception): pass
class Limited(Exception): pass

def ledger_path():
    ledger=Path(os.environ.get('SIMO_SECURITY_CUSTOMER_AUTO_DB_PATH',''))
    intel=Path(os.environ.get('SIMO_SECURITY_INTEL_DB_PATH',''))
    if (not ledger.is_absolute() or ledger.name!='simo-security-customer-auto.db'
        or not ledger.parent.is_dir() or ledger.resolve()!=ledger or ledger.is_symlink()
        or ledger.resolve()==intel.resolve()
        or (ledger.exists() and (not ledger.is_file() or ledger.stat().st_nlink!=1))):
        raise ValueError('Ledger unavailable')
    return ledger


def paths():
    intel=Path(os.environ.get('SIMO_SECURITY_INTEL_DB_PATH',''))
    if not intel.is_absolute() or not intel.is_file() or intel.is_symlink(): raise ValueError('Intelligence unavailable')
    return intel,ledger_path()


def verified_account(email,session,lookup):
    # SQLite Row, as returned by the production account lookup, is supported.
    subject=session.get('verified_google_sub')
    if not isinstance(email,str) or not email or not isinstance(subject,str) or not subject or subject!=session.get('google_sub'):
        raise Denied()
    user=lookup(email)
    if user is None or user['google_sub']!=subject or type(user['id']) is not int or user['id']<1:
        raise Denied()
    return email,user['id'],user

@contextmanager
def ledger_db(path,create=False):
    if not create and not path.is_file(): raise Denied()
    destination=path if create else path.as_uri()+'?mode=rw'
    with closing(sqlite3.connect(destination,timeout=3,uri=not create)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            ident=db.execute('PRAGMA application_id').fetchone()[0]
            if ident!=APP_ID:
                if not create or ident or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone(): raise ValueError('Not a customer ledger')
                db.execute(f'PRAGMA application_id={APP_ID}')
                db.execute('CREATE TABLE devices (digest TEXT PRIMARY KEY, email TEXT NOT NULL, uid INTEGER NOT NULL, expiry INTEGER NOT NULL)')
                db.execute('CREATE UNIQUE INDEX one_device ON devices(email,uid)')
                db.execute('CREATE TABLE quota (scope TEXT NOT NULL, bucket INTEGER NOT NULL, total INTEGER NOT NULL, PRIMARY KEY(scope,bucket))')
            yield db

def token_hash(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()

def reserve(db,uid,now,issue=False):
    # Separate quotas for pairing/status/checks, shared atomically across processes.
    minute=now//60; day=now//86400
    db.execute('DELETE FROM quota WHERE (scope LIKE "m:%" AND bucket<?) OR (scope LIKE "d:%" AND bucket<?)',(minute-2,day-1))
    key='issue' if issue else 'request'
    limits=[(f'm:{key}:global',minute,60 if issue else 600),(f'm:{key}:{uid}',minute,3 if issue else 60),(f'd:{key}:global',day,1000 if issue else 20000),(f'd:{key}:{uid}',day,10 if issue else 2000)]
    for scope,bucket,limit in limits:
        row=db.execute('SELECT total FROM quota WHERE scope=? AND bucket=?',(scope,bucket)).fetchone()
        if row and row[0]>=limit: raise Limited()
    for scope,bucket,_ in limits:
        db.execute('INSERT INTO quota VALUES (?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET total=total+1',(scope,bucket))

def issue(path,email,uid,now):
    token='simo781_'+secrets.token_urlsafe(32)
    with ledger_db(path,create=True) as db:
        reserve(db,uid,now,True)
        db.execute('DELETE FROM devices WHERE expiry<=? OR (email=? AND uid=?)',(now,email,uid))
        db.execute('INSERT INTO devices VALUES (?,?,?,?)',(token_hash(token),email,uid,now+TTL))
    return token

def revoke(path,email,uid):
    with ledger_db(path) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='simo_browser_contact'").fetchone():
            db.execute('DELETE FROM simo_browser_contact WHERE digest IN (SELECT digest FROM devices WHERE email=? AND uid=?)',(email,uid))
        db.execute('DELETE FROM devices WHERE email=? AND uid=?',(email,uid))

def authorize(path,token,get_user,now):
    if not isinstance(token,str) or not TOKEN.fullmatch(token): raise Denied()
    with ledger_db(path) as db:
        row=db.execute('SELECT email,uid,expiry FROM devices WHERE digest=?',(token_hash(token),)).fetchone()
        if not row or row[2]<=now: raise Denied()
        user=get_user(row[0])
        if user is None or user['id']!=row[1]: raise Denied()
        reserve(db,row[1],now)

def reputation(path,digest=None,path_hashes=(),now=None):
    if digest is not None and (not isinstance(digest,str) or not HEX.fullmatch(digest)): raise ValueError('Invalid digest')
    if not isinstance(path_hashes,(list,tuple)) or len(path_hashes)>5 or any(not isinstance(h,str) or not HEX.fullmatch(h) for h in path_hashes): raise ValueError('Invalid path digests')
    now=int(time.time()) if now is None else now
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('BEGIN')
        rows=db.execute('SELECT kind,next_update FROM lists').fetchall()
        if len(rows)!=3 or {r[0] for r in rows}!=set(KINDS) or any(type(r[1]) is not int for r in rows): raise ValueError('Lists unavailable')
        current=all(now<r[1] for r in rows)
        result={'state':'available','lists_current':current,'next_update':min(r[1] for r in rows),'confirmation_enabled':confirmation_enabled()}
        if digest is None:return result
        def match(h):
            raw=bytes.fromhex(h)
            return any(db.execute('SELECT 1 FROM prefixes WHERE kind=? AND prefix IN ('+','.join('?' for _ in range(29))+') LIMIT 1',(kind,*(raw[:i] for i in range(4,33)))).fetchone() for kind in KINDS)
        result['state']='possible_match' if match(digest) else 'no_match'
        if path_hashes:result['path_state']='possible_match' if any(match(h) for h in set(path_hashes)) else 'no_match'
        result['confirmation']='disabled' if not confirmation_enabled() else 'not_requested'
    # Release the read transaction before an optional, budgeted provider request.
    if result['state']=='possible_match' and confirmation_enabled():
        result.update(confirm(path,digest,result['next_update'],clock=lambda: int(time.time())) if current else {'confirmation':'lists_due'})
    return result

def register_auto(app,allowed,current_email,get_user):
    from flask import jsonify,request,session

    def enabled():
        return os.environ.get('SIMO_SECURITY_CUSTOMER_AUTO_ENABLED','').lower()=='true'

    def reply(data,status=200):
        r=jsonify(data)
        r.status_code=status
        r.headers['Cache-Control']='no-store'
        r.headers['X-Content-Type-Options']='nosniff'
        return r

    def pilot_user(email):
        owner=os.getenv('SIMO_OWNER_EMAIL','').strip().lower()
        if owner and email==owner: return get_user(email)
        user=get_user(email)
        return user if entitled(email,user) else None

    def account(*, disconnect_only=False):
        if not allowed(): raise Denied()
        email,uid,user=verified_account(current_email(),session,get_user)
        # Withdrawal remains available when a subscription expires, or the
        # browser service is paused. Neither route grants new device rights.
        if not disconnect_only and (not enabled() or not entitled(email,user)):
            raise Denied()
        return email,uid

    def csrf():
        origin=request.headers.get('Origin','')
        expected=session.get('simo_auto781_csrf')
        supplied=request.headers.get('X-Simo-Auto-CSRF','')
        if origin not in ORIGINS or origin.split('://',1)[1]!=request.host or not isinstance(expected,str) or not expected or not supplied.isascii() or not hmac.compare_digest(expected,supplied):raise Denied()

    # Render a per-session CSRF token only on the signed-in security page.
    def page_context():
        result={'auto781_enabled':False,'auto781_manage':False}
        try:
            email,uid=account(disconnect_only=True)
            ledger=ledger_path()
            from simo_security_browser_contact import status
            state=status(ledger,email,uid,int(time.time()))['state']
            result['auto781_contact_state']=state
            result['auto781_manage']=state in ('recent_contact','contact_lists_unverified','paired_unverified')
            try:
                account()
                paths()
                result['auto781_enabled']=True
            except Exception:pass
            if result['auto781_enabled'] or result['auto781_manage']:
                if 'simo_auto781_csrf' not in session:
                    session['simo_auto781_csrf']=secrets.token_urlsafe(32)
                result['auto781_csrf']=session['simo_auto781_csrf']
        except Exception:
            pass
        return result

    @app.post('/api/simo-security/customer-auto/pair')
    def simo_auto_pair():
        try:
            email,uid=account()
            csrf()
            intel,ledger=paths()
            reputation(intel)
            return reply({'token':issue(ledger,email,uid,int(time.time())),'expires_in':TTL})
        except Denied:return reply({'state':'unavailable'},403)
        except Limited:return reply({'state':'rate_limited'},429)
        except Exception:return reply({'state':'unavailable'},503)

    @app.post('/api/simo-security/customer-auto/revoke')
    def simo_auto_revoke():
        try:
            email,uid=account(disconnect_only=True)
            csrf()
            ledger=ledger_path()
            revoke(ledger,email,uid)
            return reply({'state':'revoked'})
        except Denied:return reply({'state':'unavailable'},403)
        except Exception:return reply({'state':'unavailable'},503)

    def device():
        if not enabled():raise Denied()
        # The customer flag is separate from the session-dependent allowed() callback.
        if os.environ.get('SIMO_SECURITY_CUSTOMER_ENABLED','').lower()!='true':raise Denied()
        intel,ledger=paths()
        auth=request.headers.get('Authorization','')
        token=auth[7:] if auth.startswith('Bearer ') else ''
        authorize(ledger,token,pilot_user,int(time.time()))
        return intel

    def record_contact(result):
        # Optional evidence: never suppress an actual protection response.
        try:
            from simo_security_browser_contact import record
            _,ledger=paths()
            token=request.headers.get('Authorization','')[7:]
            record(ledger,token,int(time.time()),result.get('lists_current') is True)
        except Exception:
            pass
        return result

    @app.get('/api/simo-security/customer-auto/account-status')
    def simo_auto_account_status():
        try:
            email,uid=account()
            from simo_security_browser_contact import status
            _,ledger=paths()
            return reply(status(ledger,email,uid,int(time.time())))
        except Denied:return reply({'state':'unavailable','device_protection_verified':False},403)
        except Exception:return reply({'state':'unavailable','device_protection_verified':False},503)

    @app.get('/api/simo-security/customer-auto/status')
    def simo_auto_status():
        try:return reply(record_contact(reputation(device())))
        except Denied:return reply({'state':'unavailable'},403)
        except Limited:return reply({'state':'rate_limited'},429)
        except Exception:return reply({'state':'unavailable'},503)

    @app.post('/api/simo-security/customer-auto/check')
    def simo_auto_check():
        try:
            if not request.is_json or request.content_length is None or not 0<request.content_length<=512:return reply({'state':'invalid'},400)
            d=request.get_json(silent=True)
            if type(d) is not dict or set(d) not in ({'hash'},{'hash','path_hashes'}) or not isinstance(d.get('hash'),str) or not HEX.fullmatch(d['hash']) or type(d.get('path_hashes',[])) is not list or len(d.get('path_hashes',[]))>5 or any(not isinstance(x,str) or not HEX.fullmatch(x) for x in d.get('path_hashes',[])):return reply({'state':'invalid'},400)
            return reply(record_contact(reputation(device(),d['hash'],d.get('path_hashes',[]))))
        except Denied:return reply({'state':'unavailable'},403)
        except Limited:return reply({'state':'rate_limited'},429)
        except Exception:return reply({'state':'unavailable'},503)

    return page_context
