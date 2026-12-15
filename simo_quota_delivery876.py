"""Atomic signed lease/quota delivery. No automatic live configuration or provider calls.
Use only with the existing private issuer and complete reconciled Step 873 source.
The gateway's existing deny guard is NOT removed by this module.
"""
import base64, hmac, json, os, ssl, tempfile, time, urllib.request
from pathlib import Path
from .simo_vpn_bridge874 import canonical, make_grant, verify_grant, unique
from .simo_vpn_budget869 import check
from .gateway_lease834 import MAX_BYTES as LEASE_MAX, verify
from .gateway_transport835 import HEADERS, read_credential
from .vpn_worker import NoRedirect, private_path
PATH='/api/simo-security/vpn/gateway-quota'
URL='https://simonchat.ai'+PATH
MAX_BUNDLE=40000

def pack(lease, grant):
    check(type(lease) is bytes and 0<len(lease)<=LEASE_MAX and type(grant) is bytes and 0<len(grant)<=16384)
    return canonical({'lease':base64.b64encode(lease).decode('ascii'),'grant':base64.b64encode(grant).decode('ascii')})

def unpack(raw, key, binding, now):
    check(type(raw) is bytes and 0<len(raw)<=MAX_BUNDLE)
    doc=json.loads(raw.decode('ascii'),object_pairs_hook=unique)
    check(type(doc) is dict and set(doc)=={'lease','grant'})
    lease=base64.b64decode(doc['lease'],validate=True); grant=base64.b64decode(doc['grant'],validate=True)
    verify(key,lease,now=now,**binding)
    stamp,expires,groups=verify_grant(grant,lease,key,binding,now)
    return lease,grant,stamp,expires,groups

def atomic(path,raw):
    path=Path(path); private_path(path.parent,True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.quota876-')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def publish(path, ledger, policy, source, signer, lease, binding, *, clock=time.time):
    """Run under the existing publisher's exclusive lock, not a second publisher.
    On any error withdraw the bundle; the existing kernel grant expires on its own.
    """
    path=Path(path)
    reservation=None
    publication_attempted=False
    def remember(stamp, reserved):
        nonlocal reservation
        check(reservation is None)
        reservation=(stamp,dict(reserved))
    try:
        grant=make_grant(ledger,policy,source,signer,lease,binding,clock=clock,on_reserved=remember)
        raw=pack(lease,grant)
        _,_,stamp,expiry,groups=unpack(raw,signer.public_key(),binding,int(clock()))
        check(bool(groups))
        # Even an atomic() error can occur AFTER os.replace exposed the file.
        # Once publication is attempted, never cancel this reservation here.
        publication_attempted=True
        atomic(path,raw)
        return {'state':'published','stamp':stamp,'expires_at':expiry,'accounts':len(groups)}
    except Exception:
        path.unlink(missing_ok=True)
        if reservation is not None and not publication_attempted:
            try:
                from .simo_growth873 import _cancel_unpublished
                _cancel_unpublished(ledger,*reservation)
            except Exception:
                # Uncertain cancellation leaves the entire reservation spent.
                pass
        return {'state':'hold','accounts':0}

def endpoint(app, *, token_path, bundle_path, public_key, binding, enabled=False, clock=time.time):
    """Explicit WSGI mount; other application paths are passed through unchanged."""
    def wrapped(env,start):
        if env.get('PATH_INFO')!=PATH:return app(env,start)
        status='404 Not Found';body=b'{}'
        try:
            check(enabled is True and env.get('REQUEST_METHOD')=='GET' and not env.get('QUERY_STRING'))
            supplied=env.get('HTTP_AUTHORIZATION',''); expected='Bearer '+read_credential(token_path)
            check(type(supplied) is str and supplied.isascii() and hmac.compare_digest(supplied,expected))
            status='503 Service Unavailable'
            p=private_path(bundle_path);check(p.stat().st_nlink==1)
            with p.open('rb') as f:raw=f.read(MAX_BUNDLE+1)
            unpack(raw,public_key,binding,int(clock()));body=raw;status='200 OK'
        except Exception:pass
        start(status,HEADERS+[('Content-Length',str(len(body)))]);return [body]
    return wrapped

def fetch(token_path,*,opener=None):
    """Fixed HTTPS origin; no redirects, proxies or stale fallback."""
    token=read_credential(token_path)
    if opener is None:opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(URL,headers={'Authorization':'Bearer '+token,'Accept':'application/json','Cache-Control':'no-store'})
    with opener.open(req,timeout=8) as r:
        check(r.status==200 and r.geturl()==URL and r.headers.get_content_type()=='application/json')
        raw=r.read(MAX_BUNDLE+1);check(0<len(raw)<=MAX_BUNDLE);return raw
