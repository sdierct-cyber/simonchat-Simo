"""Owner-only Linux gateway reconciler for a dedicated Simo WireGuard interface.
Never run on a shared interface. No private keys, billing or network setup here.
"""
import argparse, ipaddress, json, re, subprocess, sys
from contextlib import closing
from pathlib import Path
from .provisioning import Provisioner


def reconcile(provisioner, interface, *, dedicated=False, apply=False, runner=subprocess.run, approved_peers=None):
    if dedicated is not True or not re.fullmatch(r'simo[a-zA-Z0-9_-]{1,11}', interface):
        raise ValueError('Explicit dedicated Simo interface required')
    def wg(*args):
        return runner(['/usr/bin/wg', *args], check=True, capture_output=True, text=True, timeout=15).stdout
    def read():
        result = {}
        for line in wg('show', interface, 'allowed-ips').splitlines():
            parts = line.split()
            if not parts: continue
            key = Provisioner.key(parts[0])
            if key in result: raise ValueError('Duplicate gateway key')
            result[key] = tuple(sorted(x.rstrip(',') for x in parts[1:] if x != '(none)'))
        return result
    # Serialize against enrollment and revocation for the entire reconciliation.
    with closing(provisioner.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute('SELECT public_key,address,revoked FROM peers').fetchall()
        known = set(); desired = {}
        for key, address, revoked in rows:
            key = Provisioner.key(key); ip = ipaddress.IPv4Address(address)
            if ip not in provisioner.network or ip in (provisioner.network.network_address, provisioner.network.broadcast_address, provisioner.network.network_address+1) or revoked not in (0,1):
                raise ValueError('Invalid allocation')
            known.add(key)
            if not revoked: desired[key] = (str(ip)+'/32',)
        if approved_peers is not None:
            if not isinstance(approved_peers, frozenset): raise ValueError("Explicit reviewed peer set required")
            desired = {k:v for k,v in desired.items() if (k,v[0]) in approved_peers}
        if len(desired)>provisioner.capacity or len(set(desired.values()))!=len(desired): raise ValueError('Invalid capacity or duplicate allocation')
        current = read()
        if set(current)-known: raise RuntimeError('Unknown gateway peers; refusing to modify interface')
        remove = sorted(set(current)-set(desired))
        update = sorted(k for k in desired if current.get(k)!=desired[k])
        if apply:
            # Revoke first; any partial failure must be treated as degraded by caller.
            for key in remove: wg('set', interface, 'peer', key, 'remove')
            for key in update: wg('set', interface, 'peer', key, 'allowed-ips', desired[key][0])
            if read()!=desired: raise RuntimeError('Gateway verification failed; protection state unverified')
        return {'state':'peers_verified' if apply else 'preview', 'remove':len(remove),'update':len(update),'desired':len(desired)}


def main():
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,required=True);p.add_argument('--network',required=True);p.add_argument('--capacity',type=int,required=True);p.add_argument('--interface',required=True);p.add_argument('--dedicated',action='store_true');p.add_argument('--apply',action='store_true');a=p.parse_args()
    if sys.platform!='linux':p.error('Gateway operation requires Linux')
    if not a.db.is_file():p.error('Existing provisioning database required')
    try: print(json.dumps(reconcile(Provisioner(a.db,a.network,a.capacity),a.interface,dedicated=a.dedicated,apply=a.apply)))
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as e:
        print('Gateway state unverified: '+type(e).__name__,file=sys.stderr);return 1
    return 0
if __name__=='__main__':sys.exit(main())
