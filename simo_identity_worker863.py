"""Consent-aware replacement for identity_pilot833. Explicit Linux service only.
Keep the old worker stopped; share its existing ledger, lock, and status files.
"""
import argparse, json, os, re, sqlite3, stat, sys, tempfile, time
from contextlib import closing
from pathlib import Path
from urllib import request,parse
from simo_identity_consent863 import configuration, roster, private_file, connect, current, initialize
from simo_identity_monitor863 import Monitor, NoRedirect
from simo_security_entitlements828 import authorize, verified_subscription, identity_roster, Denied


def limits(c):
    names=('daily_requests','monthly_requests','monthly_ceiling','fixed_monthly','per_request')
    if any(type(c.get(k)) is not int or not 0<=c[k]<=10**12 for k in names):raise ValueError('Explicit cost bounds required')
    if c['fixed_monthly']>c['monthly_ceiling'] or not c['per_request']:raise ValueError('Invalid cost ceiling')
    monthly=min(c['monthly_requests'],(c['monthly_ceiling']-c['fixed_monthly'])//c['per_request'],100000)
    return min(c['daily_requests'],monthly),monthly


def cycle(m,rows,lookup,stripe,key,*,now,breach=None):
    if type(now) is not int or now<0 or not isinstance(rows,list) or len(rows)>20:raise ValueError('Invalid roster')
    ids=[r.get('uid') for r in rows if isinstance(r,dict)]
    if len(ids)!=len(rows) or any(type(i) is not int or i<1 for i in ids) or len(set(ids))!=len(ids):raise ValueError('Invalid roster')
    result=dict(checked=0,exposed=0,denied=0,unavailable=0,deferred=0)
    with connect(m.path,write=True) as db:
        previous=dict(db.execute('SELECT account,checked FROM status'))
        # Legacy results and withdrawn/operator-removed records must not remain visible.
        for a in previous.keys()-{str(i) for i in ids}:db.execute('DELETE FROM status WHERE account=?',(a,))
    seen=set()
    for row in sorted(rows,key=lambda r:previous.get(str(r['uid']),-1)):
        a=str(row['uid']); subject=row.get('subject')
        with connect(m.path) as db: consent=current(db,a,subject)
        if not consent or not m.enabled or ('self_generation' in row and row['self_generation']!=consent[1]):
            m.forget(a);result['denied']+=1;continue
        try: grant=authorize('identity',row,lookup,('identity',),now=now)
        except Denied:
            m.forget(a);result['denied']+=1;continue
        if grant.subscription in seen:
            m.forget(a);result['denied']+=1;continue
        seen.add(grant.subscription)
        # Preserve canonical paid-state verification. No provider call for unconsented accounts.
        try:verified_subscription(grant,stripe,now=now)
        except Denied:
            m.forget(a);result['unavailable']+=1;continue
        kwargs={} if breach is None else {'retrieve':breach}
        state=m.tick(dict(identity_roster(grant,row),entitled=True,subject=subject,generation=consent[1]),key,now=now,**kwargs)['state']
        if state in ('exposed','no_public_match'):result['checked']+=1;result['exposed']+=int(state=='exposed')
        elif state in ('unavailable','rate_limited'):result['unavailable']+=1
        else:result['deferred']+=1
    return result


def stripe_retrieve(subscription,secret):
    if not re.fullmatch(r'sub_[A-Za-z0-9]+',subscription) or not secret.startswith('rk_live_'):raise ValueError('Restricted live read credential required')
    req=request.Request('https://api.stripe.com/v1/subscriptions/'+parse.quote(subscription,safe='')+'?'+parse.urlencode({'expand[]':'latest_invoice'}),headers={'Authorization':'Bearer '+secret,'Accept':'application/json'})
    with request.build_opener(NoRedirect()).open(req,timeout=10) as response:
        if response.status!=200:raise ValueError('Stripe unavailable')
        data=response.read(1048577)
    if len(data)>1048576:raise ValueError('Oversized response')
    return json.loads(data)


def user_lookup(path,email):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('SELECT id,google_sub FROM users WHERE email=? LIMIT 2',(email,)).fetchall()
        return dict(rows[0]) if len(rows)==1 else None


def state_dir(raw):
    p=Path(raw);s=p.stat()
    if not p.is_absolute() or p.resolve()!=p or not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or s.st_mode & 0o077:raise ValueError('Private state directory required')
    return p


def write_status(path,value):
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.status-')
    try:
        with os.fdopen(fd,'w') as f:json.dump(value,f);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--initialize',action='store_true');g.add_argument('--apply',action='store_true');a=p.parse_args()
    if sys.platform!='linux':p.error('Linux operator service only')
    try:
        import fcntl
        c,db=configuration(a.config,active=not a.initialize);state=state_dir(c['state_dir'])
        # Same lock as existing workers; operator must disable old schedules before migration.
        lockfd=os.open(state/'identity.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        with os.fdopen(lockfd,'a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if a.initialize:
                if c.get('enabled') is True:raise ValueError('Disable monitoring before initialization')
                initialize(db);print('Consent ledger initialized; existing cost ledger preserved');return 0
            daily,monthly=limits(c)
            if not daily or not monthly:print('Identity pilot budget disabled');return 0
            users=private_file(c['users_db']);rp=private_file(c['roster'])
            import simo_security_billing816 as billing
            cfg=billing.config(allow_closed_live=True)
            if cfg[0]!='live':raise ValueError('Live billing required')
            paths=[db,rp,users,private_file(cfg[4])]
            if len(set(paths))!=len(paths):raise ValueError('Separate private files required')
            secret=os.environ['SIMO_IDENTITY_STRIPE_READ_KEY'];key=os.environ['SIMO_IDENTITY_HIBP_KEY']
            if not secret.startswith('rk_live_') or not key:raise ValueError('Approved credentials required')
            now=int(time.time());status=state/'identity-status.json'
            if status.exists():
                previous=json.loads(private_file(status,65536).read_text())['attempted_at']
                if type(previous) is not int or previous>now:raise ValueError('Invalid clock')
                if now-previous<3600:return 0
            with connect(db):pass
            write_status(status,{'state':'running','attempted_at':now})
            try:
                m=Monitor(db,enabled=True,daily=daily,monthly=monthly,min_spacing=60)
                result=cycle(m,roster(c,now=now),lambda e:user_lookup(users,e),lambda s:stripe_retrieve(s,secret),key,now=now)
                write_status(status,dict(result,state='degraded' if result['unavailable'] else 'cycle_completed',attempted_at=now))
                return int(bool(result['unavailable']))
            except Exception:
                write_status(status,{'state':'degraded','attempted_at':now});return 1
    except BlockingIOError:return 0
    except Exception as e:print('Identity pilot unavailable: '+type(e).__name__);return 1
if __name__=='__main__':raise SystemExit(main())
