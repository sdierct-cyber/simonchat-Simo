"""Single-cycle Linux gateway command, not a scheduler or full internet VPN.
Only a trusted administrator provisions keys, private paths and dedicated interface.
Do not run with legacy gateway workers. No Stripe credentials or billing DB here.
"""
import argparse, hashlib, json, os, sys, time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .gateway_lease834 import apply_lease, verify, MAX_BYTES
from .provisioning import Provisioner
from .vpn_worker import private_path, write_status


def guarded_lease(raw,public_key,provisioner,server_key,state,now,*,apply):
    """Reject older signed leases once a newer one has been accepted locally.
    Equal-time conflicting leases are rejected; issuer should issue once per second.
    Private state is retained across restarts and must never be reset while live.
    """
    try:
        _,_=verify(public_key,raw,server_key=server_key,subnet=str(provisioner.network),capacity=provisioner.capacity,now=now)
        issued=json.loads(raw)['payload']['issued_at'];digest=hashlib.sha256(raw).hexdigest()
        mark=state/'lease-high-water.json'
        if mark.exists():
            old=json.loads(private_path(mark).read_text())
            if type(old['issued_at']) is not int or issued<old['issued_at'] or (issued==old['issued_at'] and old['sha256']!=digest):return None
        if apply:write_status(mark,{'issued_at':issued,'sha256':digest})
        return raw
    except Exception:return None


_FROM_FILE = object()

def execute(config,*,apply=False,runner=None,now=None,raw_lease=_FROM_FILE):
    import fcntl, subprocess
    if type(apply) is not bool:raise ValueError('Explicit apply flag required')
    if config.get('enabled') is not True or config.get('dedicated') is not True:return {'state':'disabled','gateway_verified':False}
    state=private_path(config['state_dir'],True);db=private_path(config['db']);pub=private_path(config['verification_key'])
    lease=Path(config['lease']);
    if not lease.is_absolute() or lease.parent.resolve()!=lease.parent:raise ValueError('Private lease directory required')
    private_path(lease.parent,True)
    paths=[db,pub,lease]
    if len(set(p.resolve() for p in paths))!=len(paths) or any(p.exists() and p.stat().st_nlink!=1 for p in paths):raise ValueError('Separate single-link files required')
    if type(config['capacity']) is not int or not 1<=config['capacity']<=20:raise ValueError('Pilot capacity invalid')
    # Verify an existing allocation DB; never initialize in gateway apply command.
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as conn:
        if conn.execute('PRAGMA quick_check').fetchone()!=('ok',) or conn.execute('SELECT network,capacity FROM settings WHERE id=1').fetchone()!=(config['network'],config['capacity']):raise ValueError('Allocation DB mismatch')
        conn.execute('SELECT account,public_key,address,revoked FROM peers LIMIT 1').fetchall()
    key=Ed25519PublicKey.from_public_bytes(pub.read_bytes())
    t=int(time.time()) if now is None else now
    with (state/'worker.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'state':'busy','gateway_verified':False}
        p=Provisioner(db,config['network'],config['capacity'])
        if raw_lease is _FROM_FILE:
            try:
                with private_path(lease).open('rb') as f:raw=f.read(MAX_BYTES+1)
            except (OSError,ValueError):raw=None
        else:
            raw=raw_lease if type(raw_lease) is bytes and len(raw_lease)<=MAX_BYTES else None
        raw=guarded_lease(raw,key,p,config['server_key'],state,t,apply=apply)
        try:
            if apply and raw is not None and config.get('customer_allocations884') is True and config.get('quota876') is True:
                # Import only peers from the current verified, replay-guarded lease.
                from .signed_allocations884 import remember
                peers,_=verify(key,raw,server_key=config['server_key'],subnet=str(p.network),capacity=p.capacity,now=t)
                remember(p,peers)
            result=apply_lease(p,key,raw,interface=config['interface'],endpoint=config['endpoint'],server_key=config['server_key'],runner=runner or subprocess.run,apply=apply,now=now)
        except Exception:result={'state':'degraded','gateway_verified':False,'traffic_protection_verified':False}
        result['checked_at']=t
        if apply:write_status(state/'lease-status.json',result)
        return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);p.add_argument('--apply',action='store_true');a=p.parse_args()
    if sys.platform!='linux':p.error('Linux gateway only')
    try:
        c=json.loads(private_path(a.config).read_text());r=execute(c,apply=a.apply);print(json.dumps(r));return int(r['state'] in ('degraded','lease_unavailable'))
    except Exception as e:print('Gateway unavailable: '+type(e).__name__);return 1
if __name__=='__main__':raise SystemExit(main())
