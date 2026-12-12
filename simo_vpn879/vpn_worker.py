"""Owner-side scheduled enforcement. Linux only for live execution; no traffic claims."""
import argparse, json, os, re, stat, time, tempfile, urllib.request, urllib.parse
from pathlib import Path
from .provisioning import Provisioner
from .vpn_entitlements import EntitlementService
from .enforcement import cycle

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Unexpected redirect')

def retrieve_stripe(subscription, secret):
    if not re.fullmatch(r'sub_[A-Za-z0-9]+', subscription): raise ValueError('Invalid subscription')
    req=urllib.request.Request('https://api.stripe.com/v1/subscriptions/'+urllib.parse.quote(subscription,safe=''), headers={'Authorization':'Bearer '+secret})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as response:
        data=response.read(1048577)
        if len(data)>1048576: raise ValueError('Oversized response')
        return json.loads(data)

def write_status(path, value):
    fd, name=tempfile.mkstemp(dir=path.parent, prefix='.status-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(value,f); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

def run_once(state_dir, execute, *, now=None, interval=900):
    import fcntl
    now=int(time.time()) if now is None else now
    if type(interval) is not int or interval<900: raise ValueError('Minimum interval 900 seconds')
    state_dir=Path(state_dir)
    if not state_dir.is_dir(): raise ValueError('Existing private state directory required')
    with (state_dir/'worker.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return {'state':'busy'}
        path=state_dir/'status.json'
        if path.exists():
            prior=json.loads(path.read_text())
            if now-prior['attempted_at']<interval: return {'state':'cooldown'}
        write_status(path,{'state':'running','attempted_at':now,'gateway_verified':False})
        try:
            result=execute()
            if result.get('state') not in ('cycle_completed','degraded','preview'): raise ValueError('Invalid cycle result')
            # Keep only non-sensitive, explicitly enumerated fields.
            result={k:v for k,v in result.items() if k in ('state','stage','gateway_verified','checked','denied','revoked','removed','updated')}
        except Exception:
            result={'state':'degraded','stage':'worker','gateway_verified':False}
        result['attempted_at']=now; result['finished_at']=int(time.time())
        write_status(path,result); return result

def private_path(path, directory=False):
    path=Path(path)
    if not path.is_absolute() or path.is_symlink(): raise ValueError('Absolute private path required')
    s=path.stat()
    if s.st_uid!=os.geteuid() or s.st_mode & 0o077 or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise ValueError('Owner-only file/directory required')
    return path

def main():
    import sys
    a=argparse.ArgumentParser();a.add_argument('--config',required=True);a.add_argument('--apply',action='store_true');args=a.parse_args()
    if sys.platform!='linux': a.error('Linux gateway only')
    try:
        c=json.loads(private_path(args.config).read_text()); state=private_path(c['state_dir'],True); db=private_path(c['db'])
        if c.get('enabled') is not True: print('Worker disabled'); return 0
        if c.get('dedicated') is not True: raise ValueError('Dedicated gateway required')
        secret=os.environ['SIMO_VPN_STRIPE_READ_KEY']
        if not secret.startswith('rk_live_') and not secret.startswith('rk_test_'): raise ValueError('Restricted Stripe key required')
        if args.apply and not secret.startswith('rk_live_'): raise ValueError('Live restricted key required for enforcement')
        capacity=c['capacity']
        if type(capacity) is not int or not 1<=capacity<=20: raise ValueError('Pilot capacity limited to 20 devices')
        service=EntitlementService(Provisioner(db,c['network'],capacity),lambda sub:retrieve_stripe(sub,secret),c['approved_prices'],max_checks=20)
        result=run_once(state,lambda:cycle(service,c['mappings'],c['interface'],dedicated=True,apply=args.apply))
        print(json.dumps(result));return int(result['state']=='degraded')
    except Exception as e:
        print('Worker unavailable: '+type(e).__name__);return 1
if __name__=='__main__': raise SystemExit(main())
