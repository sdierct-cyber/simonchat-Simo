"""Owner-only, read-only operational evidence. No device protection claims.
Signed reports may be transferred by an operator between hosts; no network transport here.
"""
import hashlib, hmac, json, os, time
from pathlib import Path

SPECS = {'vpn': (2700, ('checked','denied','revoked','removed','updated')),
         'identity': (7500, ('checked','exposed','unavailable','denied','deferred'))}
STATES = {'cycle_completed','degraded','running','preview','enrollment_queued','revocation_queued','desired_state_changed'}

def bounded_json(path):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError('Existing absolute report file required')
    with p.open('rb') as f:
        raw = f.read(16385)
    if len(raw)>16384: raise ValueError('Report too large')
    return json.loads(raw)

def key_bytes(key):
    if not isinstance(key,str) or len(key)!=64: raise ValueError('64 hex character report key required')
    return bytes.fromhex(key)

def clean(kind, data):
    if kind not in SPECS or not isinstance(data,dict): raise ValueError('Invalid worker report')
    stamp=data.get('attempted_at'); state=data.get('state')
    if type(stamp) is not int or stamp<0 or state not in STATES: raise ValueError('Invalid report state')
    result={'state':state,'attempted_at':stamp}
    for k in SPECS[kind][1]:
        if k in data:
            if type(data[k]) is not int or not 0<=data[k]<=100000: raise ValueError('Invalid aggregate')
            result[k]=data[k]
    if kind=='vpn':
        verified=data.get('gateway_verified',False)
        if type(verified) is not bool: raise ValueError('Invalid gateway flag')
        result['gateway_verified']=verified and state=='cycle_completed'
    return result

def signature(body,key):
    return hmac.new(key_bytes(key),json.dumps(body,sort_keys=True,separators=(',',':')).encode(),hashlib.sha256).hexdigest()

def sign(kind,data,key):
    body={'version':1,'kind':kind,'report':clean(kind,data)}
    return {'body':body,'signature':signature(body,key)}

def read(kind,path,key,now):
    if not path: return {'state':'not_connected'}
    try:
        envelope=bounded_json(path); body=envelope['body']; sig=envelope['signature']
        if not isinstance(sig,str) or not hmac.compare_digest(signature(body,key),sig): raise ValueError('Signature mismatch')
        if body.get('version')!=1 or body.get('kind')!=kind: raise ValueError('Wrong report')
        report=clean(kind,body['report']); age=now-report['attempted_at']
        if age<0: raise ValueError('Future report')
        if age>SPECS[kind][0]: return {'state':'stale','attempted_at':report['attempted_at']}
        return report
    except (OSError,ValueError,TypeError,KeyError,AttributeError): return {'state':'unavailable'}

def snapshot(env=None,now=None):
    env=os.environ if env is None else env; now=int(time.time()) if now is None else now
    return {k:read(k,env.get('SIMO_'+k.upper()+'_REPORT_PATH'),env.get('SIMO_'+k.upper()+'_REPORT_KEY'),now) for k in SPECS}

def warnings(report):
    out=[]
    for kind,label in [('vpn','VPN'),('identity','Identity monitoring')]:
        state=report[kind]['state']
        if state in ('stale','unavailable','degraded'):
            out.append(label+' operations evidence '+state+'; owner review required.')
        elif state=='not_connected':
            # Not configured is normal before explicit activation.
            continue
        elif state!='cycle_completed':
            out.append(label+' operations cycle not verified.')
    return out
