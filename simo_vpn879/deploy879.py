"""Explicit, fail-closed Render integration. No billing mutations or public sales.
Start only on a verified persistent volume. Traffic activation is deliberately
not available from this staging installer.
"""
import json, os, re, stat, threading, time
from pathlib import Path
from contextlib import closing
from .gateway_publish877 import atomic, config, unique_object
from .gateway_transport835 import credential
from .provisioning import Provisioner
from .simo_growth873 import init
from .simo_runtime878 import mount
from .vpn_worker import private_path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization


def create_once(path, data):
    """No secret or existing state replacement. Caller holds initialization lock."""
    if path.exists() or path.is_symlink():
        private_path(path)
        if path.stat().st_nlink != 1 or path.read_bytes()!=data:
            raise ValueError('Existing private configuration differs')
        return
    atomic(path,data)


def bootstrap(root, users, tokens, binding):
    """Create only the missing private setup files, under a cross-process lock."""
    import fcntl
    root=Path(root); users=Path(users)
    if not root.is_absolute() or root.resolve()!=root or not root.parent.is_dir():
        raise ValueError('Canonical persistent disk path required')
    if not users.is_absolute() or users.resolve()!=users or not users.is_file():
        raise ValueError('Existing application user database required')
    if set(tokens)!={'meter','delivery'} or credential(tokens['meter'])==credential(tokens['delivery']):
        raise ValueError('Separate private credentials required')
    if set(binding)!={'server_key','network','capacity'} or binding['network']!='10.77.84.0/24' or binding['capacity']!=20:
        raise ValueError('Wrong gateway binding')
    Provisioner.key(binding['server_key'])
    root.mkdir(mode=0o700,exist_ok=True);private_path(root,True)
    fd=os.open(root/'setup.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        st=os.fstat(lock.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid() or st.st_mode&0o077:raise ValueError('Unsafe setup lock')
        fcntl.flock(lock,fcntl.LOCK_EX)
        for name,key in [('meter.key','meter'),('delivery.key','delivery')]:
            create_once(root/name,tokens[key].encode('ascii'))
        p=root/'signing.key'
        if not p.exists():
            signing=Ed25519PrivateKey.generate()
            create_once(p,signing.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption()))
        else:signing=Ed25519PrivateKey.from_private_bytes(private_path(p).read_bytes())
        create_once(root/'verification.key',signing.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))
        ledger=root/'quota.sqlite'
        if not ledger.exists():init(ledger)
        else:private_path(ledger)
        roster=root/'roster.json'
        if not roster.exists():create_once(roster,b'[]')
        else:private_path(roster)
        c=dict(enabled=True,publisher837=False,quota877=False,reconcile878=True,
            state_dir=str(root),roster=str(roster),signing_key=str(p),
            delivery_credential=str(root/'delivery.key'),meter_credential=str(root/'meter.key'),
            users_db=str(users),quota_ledger=str(ledger),provider_anchor=str(root/'provider-anchor.json'),
            **binding)
        config(c)
        create_once(root/'issuer.json',json.dumps(c,sort_keys=True,separators=(',',':')).encode('ascii'))
    return root/'issuer.json'


def attach(app):
    """Keep the authenticated meter available; opt-in paid scheduler only after review."""
    if os.environ.get('SIMO_VPN_CONNECT879','').lower()!='true':return 'disabled'
    try:
        root=Path(os.environ['SIMO_VPN_STATE879'])
        users=Path(os.environ['DB_PATH'])
        tokens=json.loads(os.environ['SIMO_VPN_PAIRING879'],object_pairs_hook=unique_object)
        binding=json.loads(os.environ['SIMO_VPN_GATEWAY879'],object_pairs_hook=unique_object)
        path=bootstrap(root,users,tokens,binding)
        # Keep Step 879 immutable; a separate opt-in runtime overlay is used only
        # for the existing quota publisher. Incomplete approval leaves the meter on.
        try:
            from .activation880 import prepare, start
            runtime, approved = prepare(path)
        except Exception:
            runtime, approved = path, False
        original = app.wsgi_app
        app.wsgi_app=mount(original,str(runtime))
        if approved:
            try:
                start(runtime)
                print('SIMO VPN 880: meter receiver and paid publisher configured; traffic unverified',flush=True)
                return 'publisher_configured'
            except Exception:
                app.wsgi_app=mount(original,str(path))
        print('SIMO VPN 879: authenticated meter receiver mounted; paid traffic HOLD',flush=True)
        return 'meter_receiver_ready'
    except Exception:
        print('SIMO VPN 879: configuration unavailable; existing application unchanged; paid traffic HOLD',flush=True)
        return 'hold'
