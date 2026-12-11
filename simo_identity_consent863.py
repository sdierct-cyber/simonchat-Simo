"""Step 863: explicit account consent on the existing private monitor database.
No provider calls, automatic enrollment, or billing changes. Linux pilot only.
"""
import json, os, re, secrets, sqlite3, stat, time
from contextlib import closing, contextmanager
from pathlib import Path
from simo_security_entitlements828 import authorize, Denied

TABLE='identity_consent863'
MAX_ACCOUNTS=20

class Unavailable(Exception): pass


def private_file(raw, maximum=None):
    p=Path(raw)
    if not p.is_absolute() or p.resolve()!=p or not hasattr(os,'geteuid'):
        raise Unavailable()
    s=p.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or s.st_mode & 0o077 or s.st_nlink!=1 or (maximum is not None and s.st_size>maximum):
        raise Unavailable()
    return p


def configuration(raw, *, active=True):
    c=json.loads(private_file(raw,65536).read_text(encoding='utf-8'))
    if not isinstance(c,dict) or c.get('customer_consent863') is not True:
        raise Unavailable()
    if active and (c.get('enabled') is not True or c.get('provider_terms_approved') is not True):
        raise Unavailable()
    p=private_file(c['db'])
    return c,p


def roster(c):
    rows=json.loads(private_file(c['roster'],131072).read_text(encoding='utf-8'))
    if not isinstance(rows,list) or len(rows)>MAX_ACCOUNTS or any(not isinstance(r,dict) for r in rows):raise Unavailable()
    ids=[r.get('uid') for r in rows]
    if any(type(i) is not int or i<1 for i in ids) or len(set(ids))!=len(ids):raise Unavailable()
    return rows


@contextmanager
def connect(p, *, write=False, initialize=False):
    p=private_file(p)
    with closing(sqlite3.connect(p.as_uri()+('?mode=rw' if write else '?mode=ro'),uri=True,timeout=5)) as db,db:
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        if db.execute('SELECT version FROM monitor824_meta').fetchall()!=[(1,)]:raise Unavailable()
        if {x[1] for x in db.execute('PRAGMA table_info(status)')}!={'account','checked','state','count','token'}:raise Unavailable()
        if initialize:
            if not write:raise Unavailable()
            db.execute('CREATE TABLE IF NOT EXISTS identity_consent863 (account TEXT PRIMARY KEY, subject TEXT NOT NULL, since INTEGER NOT NULL, generation TEXT NOT NULL)')
        if {x[1] for x in db.execute('PRAGMA table_info(identity_consent863)')}!={'account','subject','since','generation'}:raise Unavailable()
        yield db


def initialize(p):
    # Explicit operator action only. Existing provider ledger and status are not reset.
    with connect(p,write=True,initialize=True):pass


def binding(email, subject, lookup):
    if not isinstance(email,str) or not email or not isinstance(subject,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,255}',subject):raise Denied()
    u=lookup(email)
    if u is None or type(u['id']) is not int or u['id']<1 or u['google_sub']!=subject:raise Denied()
    return str(u['id'])


def eligible(c,email,subject,lookup,now):
    a=binding(email,subject,lookup)
    rows=[r for r in roster(c) if str(r['uid'])==a and r.get('email')==email and r.get('subject')==subject]
    if len(rows)!=1:raise Denied()
    # Existing operator approval/adult verification AND paid entitlement remain mandatory.
    grant=authorize('identity',rows[0],lookup,('identity',),now=now)
    if str(grant.uid)!=a or grant.email!=email:raise Denied()
    return a


def current(db,a,subject,generation=None):
    row=db.execute('SELECT since,generation FROM identity_consent863 WHERE account=? AND subject=?',(a,subject)).fetchone()
    if not row or (generation is not None and row[1]!=generation):return None
    return row


def change(raw,email,subject,lookup,action,*,now=None):
    now=int(time.time()) if now is None else now
    if type(now) is not int or now<0 or action not in ('enroll','withdraw'):raise Unavailable()
    a=binding(email,subject,lookup)
    c,p=configuration(raw,active=action=='enroll')
    if action=='enroll' and eligible(c,email,subject,lookup,now)!=a:raise Denied()
    with connect(p,write=True) as db:
        existing=current(db,a,subject)
        if action=='withdraw':
            db.execute('DELETE FROM identity_consent863 WHERE account=? AND subject=?',(a,subject))
            # Account IDs cannot be supplied by the request. Do not erase a different bound account.
            if existing:db.execute('DELETE FROM status WHERE account=?',(a,))
            return 'withdrawn'
        if existing:return 'enrolled'
        if db.execute('SELECT COUNT(*) FROM identity_consent863').fetchone()[0]>=MAX_ACCOUNTS:raise Unavailable()
        # A changed subject requires operator review; never replace someone else's consent.
        if db.execute('SELECT 1 FROM identity_consent863 WHERE account=?',(a,)).fetchone():raise Denied()
        db.execute('DELETE FROM status WHERE account=?',(a,))
        db.execute('INSERT INTO identity_consent863 VALUES (?,?,?,?)',(a,subject,now,secrets.token_hex(16)))
        return 'enrolled'


def view(raw,email,subject,lookup,*,now=None):
    now=int(time.time()) if now is None else now
    out={'state':'unavailable','enrolled':False,'can_enroll':False,'can_withdraw':False}
    try:
        a=binding(email,subject,lookup);c,p=configuration(raw,active=False)
        with connect(p) as db:
            row=current(db,a,subject)
            out.update(enrolled=bool(row),can_withdraw=bool(row))
            if c.get('enabled') is not True or c.get('provider_terms_approved') is not True:return out
            try:eligible(c,email,subject,lookup,now)
            except Denied:return out
            out['can_enroll']=not row
            if not row:out['state']='not_enrolled';return out
            result=db.execute('SELECT checked,state,count FROM status WHERE account=?',(a,)).fetchone()
            if not result:out['state']='not_checked';return out
            checked,state,count=result
            if type(checked) is not int or not row[0]<=checked<=now:out['state']='not_checked';return out
            if now-checked>=172800:out['state']='stale';return out
            if state not in ('exposed','no_public_match') or type(count) is not int or not 0<=count<=10000 or (state=='exposed')!=(count>0):return out
            from datetime import datetime,timezone
            out.update(state=state,count=count,last_attempt=checked,last_checked_utc=datetime.fromtimestamp(checked,timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),source='Have I Been Pwned',coverage='Known public email breach records only; not comprehensive dark-web monitoring.')
            return out
    except Exception:return out
