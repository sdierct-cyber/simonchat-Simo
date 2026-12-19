"""Opt-in customer enrollment. No Stripe writes, private client keys or traffic claims."""
import contextlib
import json
import os
import sqlite3
import stat
import time
from pathlib import Path


def allocate(db, uid, key, network, occupied):
    """Persist unique key/address reservations before publishing. Never recycle an address."""
    import ipaddress
    db.execute('CREATE TABLE IF NOT EXISTS allocation884(uid INTEGER NOT NULL, public_key TEXT PRIMARY KEY, address TEXT UNIQUE NOT NULL)')
    row = db.execute('SELECT uid,address FROM allocation884 WHERE public_key=?',(key,)).fetchone()
    if row:
        if row[0] != uid or row[1] in occupied: raise PermissionError('Allocation conflict')
        return row[1]
    used = {x[0] for x in db.execute('SELECT address FROM allocation884')} | set(occupied)
    addr = next((str(x) for x in ipaddress.IPv4Network(network).hosts() if (int(x) & 255) >= 32 and str(x) not in used), None)
    if not addr: raise OverflowError('Allocation pool exhausted')
    db.execute('INSERT INTO allocation884 VALUES(?,?,?)',(uid,key,addr))
    return addr


def retain_current(db, rows, uid, now, network, server_key):
    """Reserve historical allocations before releasing expired enrollment slots."""
    import ipaddress
    from .provisioning import Provisioner
    net=ipaddress.IPv4Network(network)
    db.execute('CREATE TABLE IF NOT EXISTS allocation884(uid INTEGER NOT NULL, public_key TEXT PRIMARY KEY, address TEXT UNIQUE NOT NULL)')
    seen=set()
    current=[]
    for row in rows:
        e=row['enrollment']; owner=e['uid']; expiry=e['expires']
        key=Provisioner.key(row['public_key']); addr=ipaddress.IPv4Address(row['address'])
        if (type(owner) is not int or owner<1 or owner in seen or type(expiry) is not int or expiry<0
                or key==server_key or addr not in net or addr in (net.network_address,net.broadcast_address,net.network_address+1)):
            raise ValueError('Invalid historical allocation')
        seen.add(owner)
        db.execute('INSERT OR IGNORE INTO allocation884 VALUES(?,?,?)',(owner,key,str(addr)))
        if db.execute('SELECT uid,address FROM allocation884 WHERE public_key=?',(key,)).fetchone()!=(owner,str(addr)):
            raise ValueError('Historical allocation conflict')
        if owner!=uid and expiry>now:
            current.append(row)
    return current


def enabled():
    return os.environ.get('SIMO_VPN_CUSTOMER_ENROLL884') == 'true' and os.environ.get('SIMO_VPN_CONNECT879') == 'true'


def config():
    from .gateway_publish877 import config as validate
    from .simo_runtime878 import cfg
    from .enrollment825 import validate_gateway
    from .gateway_lease834 import network
    root=Path(os.environ['SIMO_VPN_STATE879'])
    c=cfg(str(root/'issuer.json'))
    state,binding=validate(c)
    if state != root or Path(c['roster']) != state/'roster.json' or binding['subnet'] != '10.77.84.0/24': raise ValueError('Invalid enrollment configuration')
    endpoint,_,_=validate_gateway(os.environ['SIMO_VPN_ENDPOINT884'], binding['server_key'],network(binding['subnet']))
    return c,state,binding,endpoint


@contextlib.contextmanager
def locked(state):
    import fcntl
    fd=os.open(state/'publisher.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        s=os.fstat(lock.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or s.st_mode&0o077: raise ValueError('Unsafe lock')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def account_record(email,subject,lookup,now):
    from simo_security_entitlements828 import authorize
    user=lookup(email)
    if user is None or user['google_sub']!=subject: raise PermissionError('Account mismatch')
    # Explicit adult self-attestation and consent are collected in the authenticated form.
    row=dict(uid=user['id'],email=email,subject=subject,feature='vpn',approved=True,verified=True,adult=True,consent=True,expires=now+30*86400)
    authorize('vpn',row,lookup,('vpn',),now=now)
    return row


def change(email,subject,lookup,action,key=None):
    from .gateway_publish877 import roster,atomic
    from .provisioning import Provisioner
    from .vpn_worker import private_path
    if not enabled(): raise PermissionError('Disabled')
    c,state,binding,endpoint=config()
    user=lookup(email)
    if user is None or user['google_sub']!=subject: raise PermissionError('Account mismatch')
    uid=user['id']
    with locked(state):
        _,rows=roster(c,binding)
        own=[r for r in rows if r['enrollment']['uid']==uid]
        if len(own)>1 or any(r['enrollment']['email']!=email or r['enrollment']['subject']!=subject for r in own): raise PermissionError('Enrollment mismatch')
        other=[r for r in rows if r['enrollment']['uid']!=uid]
        if action=='withdraw':
            if own: atomic(Path(c['roster']),json.dumps(other,separators=(',',':')).encode('ascii'))
            return
        if action!='enroll': raise ValueError('Unknown action')
        now=int(time.time()); record=account_record(email,subject,lookup,now)
        key=Provisioner.key(key)
        if key==binding['server_key'] or any(r['public_key']==key for r in other): raise PermissionError('Key conflict')
        if own and own[0]['public_key']!=key: raise PermissionError('Disconnect old device before replacing')
        path=state/'customer-allocation884.sqlite'
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600); os.close(fd)
        private_path(path)
        if path.stat().st_nlink!=1: raise ValueError('Invalid allocation database')
        with contextlib.closing(sqlite3.connect(path,timeout=2)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            other=retain_current(db,rows,uid,now,binding['subnet'],binding['server_key'])
            if len(other)>=binding['capacity']: raise OverflowError('Pilot capacity reached')
            addr=allocate(db,uid,key,binding['subnet'],{r['address'] for r in other}) if not own else own[0]['address']
            # An existing owner-approved allocation is also recorded, avoiding later reuse.
            db.execute('CREATE TABLE IF NOT EXISTS allocation884(uid INTEGER NOT NULL, public_key TEXT PRIMARY KEY, address TEXT UNIQUE NOT NULL)')
            db.execute('INSERT OR IGNORE INTO allocation884 VALUES(?,?,?)',(uid,key,addr))
            if db.execute('SELECT uid,address FROM allocation884 WHERE public_key=?',(key,)).fetchone()!=(uid,addr): raise ValueError('Allocation mismatch')
        atomic(Path(c['roster']),json.dumps(other+[dict(enrollment=record,public_key=key,address=addr)],separators=(',',':')).encode('ascii'))


def view(email,subject,lookup):
    from .gateway_publish877 import roster,read,MAX_ROSTER
    from .simo_runtime878 import current_grant
    from .gateway_lease834 import verify
    result=dict(state='unavailable',eligible=False)
    try:
        if not enabled():return result
        c,state,binding,endpoint=config()
        user=lookup(email)
        if user is None or user['google_sub']!=subject:return result
        now=int(time.time())
        raw,rows=roster(c,binding)
        own=[r for r in rows if r['enrollment']['uid']==user['id'] and r['enrollment']['email']==email and r['enrollment']['subject']==subject]
        try:account_record(email,subject,lookup,now);result['eligible']=True
        except Exception:pass
        result['state']='not_enrolled'
        if len(own)!=1:return result
        row=own[0];result.update(state='enrolled_pending',public_key=row['public_key'],expires=row['enrollment']['expires'])
        if row['enrollment']['expires']<=now:
            result['hold_reason']='consent_expired'
            return result
        if not result['eligible']:
            result['hold_reason']='subscription_unverified'
            return result
        if (os.environ.get('SIMO_VPN_PAID880')!='true'
                or any(c.get(flag) is not True for flag in ('enabled','quota877','publisher837'))):
            result['hold_reason']='authorization_paused'
            return result
        _,lease,signer,expiry,groups=current_grant(c,state,binding,raw,time.time)
        peers,_=verify(signer,lease,now=int(time.time()),**binding)
        if (row['public_key'],row['address']+'/32') not in peers or not any(uid==user['id'] and row['address'] in addresses for uid,_,addresses in groups):return result
        # Match gateway-side configuration gates; a valid cached grant alone
        # must not advertise readiness after the owner pauses authorization.
        if not enabled() or os.environ.get('SIMO_VPN_PAID880')!='true':return result
        if config()!=(c,state,binding,endpoint):return result
        if read(c['roster'],MAX_ROSTER)!=raw or not now<=int(time.time())<expiry-5:return result
        result['authorization_until']=time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime(expiry))
        result.update(state='signed_quota_available',fragment=f"Address = {row['address']}/32\n\n[Peer]\nPublicKey = {binding['server_key']}\nEndpoint = {endpoint}\nAllowedIPs = 0.0.0.0/0\nPersistentKeepalive = 25")
        return result
    except Exception:return result


def register(app,allowed,current_email,get_user):
    import hmac,secrets
    from flask import abort,make_response,render_template,request,session,redirect
    @app.route('/simo-security/vpn',methods=['GET','POST'])
    def simo_vpn_enrollment884():
        if not allowed() or not enabled():abort(404)
        subject=session.get('verified_google_sub');email=current_email()
        if not isinstance(subject,str) or not subject or subject!=session.get('google_sub') or not email:abort(403)
        token=session.get('vpn884_csrf')
        if not isinstance(token,str) or not token:token=session['vpn884_csrf']=secrets.token_urlsafe(32)
        error=''
        if request.method=='POST':
            if request.content_length is None or not 0<request.content_length<=1024:abort(400)
            if request.headers.get('Origin')!='https://simonchat.ai':abort(403)
            supplied=request.form.get('csrf','')
            if not supplied.isascii() or not hmac.compare_digest(token,supplied):abort(403)
            if any(len(request.form.getlist(k))!=1 for k in request.form):abort(400)
            action=request.form.get('action')
            if action=='enroll':
                if set(request.form)!={'csrf','action','consent','adult','public_key'} or request.form['consent']!='yes' or request.form['adult']!='yes':abort(400)
            elif action=='withdraw':
                if set(request.form)!={'csrf','action'}:abort(400)
            else:abort(400)
            try:change(email,subject,get_user,action,request.form.get('public_key'));return redirect('/simo-security/vpn',code=303)
            except Exception:error='Change not confirmed. Check your subscription, device key and available capacity, then try again.'
        from .suite_margin import owner_preview
        preview=owner_preview(email,subject,get_user)
        r=make_response(render_template('simo_vpn884.html',preview=preview,vpn=view(email,subject,get_user),csrf=token,error=error),409 if error else 200)
        r.headers.update({'Cache-Control':'no-store','Referrer-Policy':'same-origin','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return r
    return enabled

