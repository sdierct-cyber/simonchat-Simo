"""Owner-only HTTPS delivery of signed VPN peer leases. No enrollment or provider calls.
The issuer must independently publish fresh leases via atomic private-file replacement.
Mount LeaseEndpoint only at the exact path behind trusted TLS termination. The
reader uses a dedicated credential, not a Stripe key or a customer credential.
"""
import argparse, hmac, json, re, ssl, sys, urllib.request
from pathlib import Path
from .gateway_apply834 import execute
from .gateway_lease834 import verify, MAX_BYTES
from .vpn_worker import private_path, NoRedirect

PATH='/api/simo-security/vpn/gateway-lease'
URL='https://simonchat.ai'+PATH
MIME='application/json'
HEADERS=[('Cache-Control','no-store, private'),('Pragma','no-cache'),('X-Content-Type-Options','nosniff'),('Content-Type',MIME)]

def credential(value):
    if type(value) is not str or not re.fullmatch('[0-9a-f]{64}',value):raise ValueError('Dedicated 256-bit gateway credential required')
    return value

def read_credential(path):
    p=private_path(path)
    if p.stat().st_nlink!=1:raise ValueError('Separate credential file required')
    with p.open('rb') as f: raw=f.read(66)
    return credential(raw.decode('ascii').removesuffix('\n'))

def read_lease(path):
    p=private_path(path)
    if p.stat().st_nlink!=1:raise ValueError('Separate lease file required')
    with p.open('rb') as f: raw=f.read(MAX_BYTES+1)
    if not 0<len(raw)<=MAX_BYTES:raise ValueError('Invalid lease size')
    return raw

class LeaseEndpoint:
    """Standalone WSGI handler. No public route registered automatically."""
    def __init__(self,*,enabled,token_path,lease_path,verification_key,server_key,subnet,capacity):
        self.enabled=enabled is True; self.token_path=token_path; self.lease_path=lease_path
        if Path(token_path).resolve()==Path(lease_path).resolve():raise ValueError('Separate files required')
        self.key=verification_key;self.binding=dict(server_key=server_key,subnet=subnet,capacity=capacity)
    def __call__(self,env,start_response):
        status='404 Not Found';body=b'{}'
        if self.enabled and env.get('PATH_INFO')==PATH and not env.get('QUERY_STRING') and env.get('REQUEST_METHOD')=='GET':
            try:
                supplied=env.get('HTTP_AUTHORIZATION','')
                expected='Bearer '+read_credential(self.token_path)
                if type(supplied) is str and supplied.isascii() and len(supplied)==len(expected) and hmac.compare_digest(supplied,expected):
                    try:
                        raw=read_lease(self.lease_path);verify(self.key,raw,**self.binding)
                        status='200 OK';body=raw
                    except Exception:status='503 Service Unavailable'
            except Exception:pass
        start_response(status,HEADERS+[('Content-Length',str(len(body)))]);return [body]

def fetch(token,*,opener=None):
    """Only the fixed HTTPS origin; OS CA verification, no proxy or redirects.
    Returns bytes or None; no retries or fallback to last known approval.
    """
    try:
        token=credential(token)
        req=urllib.request.Request(URL,headers={'Authorization':'Bearer '+token,'Accept':MIME,'Cache-Control':'no-store'},method='GET')
        if opener is None:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        with opener.open(req,timeout=8) as response:
            if response.status!=200 or response.geturl()!=URL or response.headers.get_content_type()!=MIME:return None
            raw=response.read(MAX_BYTES+1)
            return raw if 0<len(raw)<=MAX_BYTES else None
    except Exception:return None

def refresh(config,*,apply=False,runner=None,opener=None,now=None):
    """Fetch one lease and reconcile immediately. No cached approval on failure.
    Explicit apply is required. Missing credential is treated as unavailable lease.
    Does not install a timer or guarantee disconnection on process failure.
    """
    if type(apply) is not bool:raise ValueError('Explicit apply flag required')
    if config.get('enabled') is not True or config.get('dedicated') is not True:return {'state':'disabled','gateway_verified':False}
    try:raw=fetch(read_credential(config['delivery_credential']),opener=opener)
    except Exception:raw=None
    result=execute(config,apply=apply,runner=runner,now=now,raw_lease=raw)
    result['delivery_received']=raw is not None
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);p.add_argument('--apply',action='store_true');a=p.parse_args()
    if sys.platform!='linux':p.error('Linux gateway only')
    try:
        config=json.loads(private_path(a.config).read_text());result=refresh(config,apply=a.apply);print(json.dumps(result));return int(result['state'] not in ('reviewed','preview','disabled'))
    except Exception as e:print('Gateway refresh unavailable: '+type(e).__name__);return 1
if __name__=='__main__':raise SystemExit(main())
