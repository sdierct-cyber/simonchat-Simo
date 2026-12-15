"""Explicit operator-only Family Shield pilot setup. No web routes or provider calls.
Run in deployed application directory. Never changes flags or existing databases.
"""
import argparse
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from simo_family_cloud820 import APP_ID, LIVE_APP_ID, LIVE_MODE, cloud_mode, live_allowlist, pilot_path, provision
from simo_family737.simo_family_guardians import GuardianDenied
from simo_family737.simo_family_pairing import MAX_DEVICES

REQUIRED={
    'lab_families': {'family_id','issuer','subject','revision','domains'},
    'lab_pairings': {'token_hash','family_id','expires'},
    'lab_devices': {'device_id','family_id','token_hash','expires'},
    'lab_renewals': {'device_id','old_hash','new_hash','retry_until'},
    'lab_health': {'device_id','reported_at','revision'},
    'atomic_state': {'id','last_time'},
    'atomic_counts': {'scope','bucket','count'},
    'cloud_bindings': {'family_id','uid','email','subject'},
    'cloud_admission': {'scope','bucket','count'},
    'cloud_clock': {'id','stamp'},
}

def target(raw, *, live=False):
    p=Path(raw)
    if (not p.is_absolute() or p.name!='simo-family-guardians-lab.db'
        or p.parent.name!=('family904-live-pilot' if live else 'family820-sandbox') or not p.parent.parent.is_dir()
        or p.parent.parent.resolve()!=p.parent.parent or p.parent.is_symlink()
        or p.is_symlink() or p.resolve()!=p):
        raise ValueError('Dedicated absolute pilot database path required.')
    return p

def inspect_db(path, application_id, tables):
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink!=1:
        raise ValueError('Database missing or unsafe.')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        db.execute('BEGIN')
        if db.execute('PRAGMA application_id').fetchone()[0]!=application_id:
            raise ValueError('Database identifier mismatch.')
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
            raise ValueError('Database integrity check failed.')
        if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('Database foreign key check failed.')
        for table,columns in tables.items():
            found={r[1] for r in db.execute('PRAGMA table_info('+table+')')}
            if not columns<=found:raise ValueError('Database schema incomplete.')
        if application_id in (APP_ID,LIVE_APP_ID):
            for table,col in [('atomic_state','last_time'),('cloud_clock','stamp')]:
                rows=db.execute('SELECT id,'+col+' FROM '+table).fetchall()
                if len(rows)!=1 or rows[0][0]!=1 or type(rows[0][1]) is not int or rows[0][1]<0:
                    raise ValueError('Database clock state invalid.')

def initialize(raw, *, live=False):
    # Explicit initialization only, with no overwrite even if two operators race.
    if os.getenv('SIMO_FAMILY_CLOUD_PILOT','false').lower()!='false':
        raise ValueError('Disable Family Shield pilot before initialization.')
    p=target(raw,live=live)
    p.parent.mkdir(mode=0o700,exist_ok=True)
    pilot_path(p,live=live)
    if p.exists():raise ValueError('Existing database preserved; use readiness check.')
    with tempfile.TemporaryDirectory(prefix='.family832-',dir=p.parent) as td:
        scratch=Path(td)/p.parent.name;scratch.mkdir(mode=0o700)
        fresh=scratch/p.name
        provision(fresh,live=live)
        # Prepare restrictive permissions and validate before publishing.
        os.chmod(fresh,0o600)
        inspect_db(fresh,LIVE_APP_ID if live else APP_ID,REQUIRED)
        # Same-filesystem atomic no-clobber publication; no unsafe rename fallback.
        os.link(fresh,p)
        fresh.unlink()
    inspect_db(p,LIVE_APP_ID if live else APP_ID,REQUIRED)
    return {'database':'initialized','pilot_enabled':False,'protection_verified':False}

def readiness():
    from simo_security_billing816 import config, APP_ID as BILLING_ID, owner
    result={'pilot_enabled':os.getenv('SIMO_FAMILY_CLOUD_PILOT')=='true',
            'customer_center_enabled':os.getenv('SIMO_SECURITY_CUSTOMER_ENABLED','').lower()=='true',
            'family_database':False,'sandbox_billing':False,'eligible_sandbox_account':False,
            'extension_id_configured':bool(re.fullmatch('[a-p]{32}',os.getenv('SIMO_FAMILY_CLOUD_EXTENSION_ID',''))),
            'google_oauth_configured':bool(os.getenv('GOOGLE_CLIENT_ID','').strip() and os.getenv('GOOGLE_CLIENT_SECRET','').strip()),
            'pilot_device_ceiling_per_family':MAX_DEVICES,'protection_verified':False,'public_release_ready':False,
            'live_pilot_database':False,'live_billing':False,'eligible_live_pilot_account':False,
            'live_pilot_approved':os.getenv('SIMO_FAMILY_LIVE_PILOT_APPROVED')=='true','cloud_mode':'invalid'}
    try:result['cloud_mode']=cloud_mode()
    except GuardianDenied:pass
    try:
        p=target(os.getenv('SIMO_FAMILY_CLOUD_DB',''));pilot_path(p)
        inspect_db(p,APP_ID,REQUIRED);result['family_database']=True
    except (ValueError,GuardianDenied,OSError,sqlite3.Error):pass
    try:
        mode,_,_,_,path,base=config()
        if mode!='sandbox' or base!='https://simonchat.ai' or path.resolve()!=path:
            raise ValueError('Sandbox billing required.')
        inspect_db(path,BILLING_ID,{'accounts':{'uid','email','status','paid_until'}})
        result['sandbox_billing']=True
        from time import time
        allow={x.strip().lower() for x in os.getenv('SIMO_SECURITY_BILLING_SANDBOX_EMAILS','').split(',') if x.strip()}
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
            result['eligible_sandbox_account']=any(email in allow and not owner(email) for (email,) in db.execute("SELECT email FROM accounts WHERE status='active' AND paid_until>?",(int(time()),)))
    except Exception:pass # never print billing configuration or account data
    if result['cloud_mode']==LIVE_MODE:
        try:
            p=target(os.getenv('SIMO_FAMILY_CLOUD_DB',''),live=True);pilot_path(p,live=True)
            inspect_db(p,LIVE_APP_ID,REQUIRED);result['live_pilot_database']=True
            mode,_,_,_,path,base=config(allow_closed_live=True)
            if mode!='live' or base!='https://simonchat.ai' or path.resolve()!=path:raise ValueError()
            inspect_db(path,BILLING_ID,{'accounts':{'uid','email','status','paid_until'}})
            result['live_billing']=True
            from time import time
            allow=live_allowlist()
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
                result['eligible_live_pilot_account']=any(email in allow and not owner(email) for (email,) in db.execute("SELECT email FROM accounts WHERE status='active' AND paid_until>?",(int(time()),)))
        except Exception:pass
    result['configuration_ready_for_live_pilot']=result['cloud_mode']==LIVE_MODE and all(result[k] for k in ('pilot_enabled','customer_center_enabled','live_pilot_database','live_billing','eligible_live_pilot_account','live_pilot_approved','extension_id_configured','google_oauth_configured'))
    result['configuration_ready_for_sandbox_test']=result['cloud_mode']=='sandbox' and all(result[k] for k in ('pilot_enabled','customer_center_enabled','family_database','sandbox_billing','eligible_sandbox_account','extension_id_configured','google_oauth_configured'))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--initialize',action='store_true');a=p.parse_args()
    try:
        if a.initialize: print(json.dumps(initialize(os.getenv('SIMO_FAMILY_CLOUD_DB',''),live=cloud_mode()==LIVE_MODE),indent=2))
        else: print(json.dumps(readiness(),indent=2))
    except Exception:
        p.exit(1,'STOP: Pilot setup refused or failed. Existing database was not replaced. Check path, feature flag and filesystem permissions.\n')
