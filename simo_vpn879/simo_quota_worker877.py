"""Single scheduled gateway consumer. Requires private config and signed quota bundle.
Does not modify the existing simo_vpn_guard table: the live forwarding policy
must be integrated before real customer traffic can pass. No automatic installation.
"""
import argparse, fcntl, hashlib, json, os, stat, sys, time
from pathlib import Path
from contextlib import closing
import sqlite3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .simo_quota_delivery876 import fetch, unpack
from .simo_live_gate877 import apply, replace
from .simo_vpn_enforce874 import identity, nft
from .simo_vpn_budget869 import check
from .vpn_worker import private_path, write_status
from .gateway_apply834 import execute


def cycle(c, *, clock=time.time, fetcher=fetch, runner=nft, verify_interface=identity, reconcile=execute, enforcer=apply):
    check(c.get('enabled') is True and c.get('dedicated') is True and c.get('quota876') is True)
    check(c['interface']=='simo0' and c['network']=='10.77.84.0/24')
    state=private_path(c['state_dir'],True)
    binding=dict(server_key=c['server_key'],subnet=c['network'],capacity=c['capacity'])
    # Same dedicated worker must be the sole reconciler. Do not start legacy timers.
    fd=os.open(state/'quota876.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        st=os.fstat(lock.fileno());check(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.geteuid() and not st.st_mode&0o077)
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'state':'busy'}
        status=state/'quota876-status.json'
        mark=state/'quota-high-water.sqlite'
        def report(r):write_status(status,r);return r
        try:
            verify_interface(binding)
        except Exception:return report({'state':'gateway_identity_unverified','traffic_protection_verified':False})
        try:
            pub=Ed25519PublicKey.from_public_bytes(private_path(c['verification_key']).read_bytes())
            private_path(mark)
            raw=fetcher(c['delivery_credential']);now=int(clock())
            lease,grant,stamp,expiry,groups=unpack(raw,pub,binding,now)
            check(bool(groups))
            digest=hashlib.sha256(raw).hexdigest()
            with closing(sqlite3.connect(mark.as_uri()+'?mode=ro',uri=True)) as db:
                last=db.execute('SELECT stamp FROM mark WHERE id=1').fetchone()[0]
            if stamp==last:
                # Identical current bundle never refills quota. After restart or
                # uncertain application, wait for a new stamp with the gate closed.
                prev=json.loads(private_path(status).read_text())
                boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                check(prev.get('digest')==digest and prev.get('boot')==boot and prev.get('state')=='quota_applied' and now<prev['expires_at'])
                return prev
            check(stamp>last)
            replace([],0,runner)
            peers=reconcile(c,apply=True,raw_lease=lease)
            check(peers.get('gateway_verified') is True and peers.get('lease_valid') is True and peers.get('state')=='reviewed')
            result=enforcer(mark,grant,lease,pub,binding,clock=clock,runner=runner,verify_interface=verify_interface)
            result.update(digest=digest,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),traffic_protection_verified=False,existing_guard_policy_preserved=True)
            return report(result)
        except Exception:
            try:replace([],0,runner);state_name='hold'
            except Exception:state_name='isolation_unverified'
            return report({'state':state_name,'traffic_protection_verified':False})


def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--apply',action='store_true');a=p.parse_args()
    if sys.platform!='linux' or not a.apply:p.error('Linux and explicit --apply required')
    try:
        c=json.loads(private_path(a.config).read_text());r=cycle(c);print(json.dumps({'state':r['state'],'traffic_protection_verified':False}));return int(r['state'] not in ('quota_applied','hold','busy'))
    except Exception:print('Quota worker unavailable');return 1
if __name__=='__main__':raise SystemExit(main())
