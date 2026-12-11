"""Candidate implementation for the recovered Step774 worker interface.
New isolated pilot DB only. No provider call without explicit consent and budget.
No email, raw breach response, API key or account identifier in usage ledger.
Step 863 requires transactional consent before budget reservation.
"""
import datetime as dt
import json, re, sqlite3, time, uuid
from contextlib import closing
from pathlib import Path
from urllib import request, parse, error
DAY = 86400
MAX_BODY = 1024 * 1024
EMAIL = re.compile(r'[^\s@/\\?#\x00-\x1f\x7f]+@[^\s@/\\?#\x00-\x1f\x7f]+\.[^\s@/\\?#\x00-\x1f\x7f]+')
ACCOUNT = re.compile(r'[A-Za-z0-9_-]{1,128}')
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('Redirect refused')

def retrieve(email, key, *, opener=None):
    """Only the enrolled address is sent, with consent. Never log URL or body."""
    if not isinstance(email,str) or len(email)>254 or not EMAIL.fullmatch(email):
        raise ValueError('Invalid address')
    if not isinstance(key,str) or not key or any(ord(c)<33 or ord(c)>126 for c in key):
        raise ValueError('Invalid key')
    req=request.Request('https://haveibeenpwned.com/api/v3/breachedaccount/'+parse.quote(email,safe='')+'?truncateResponse=true',headers={'hibp-api-key':key,'User-Agent':'SimoSecurity/824','Accept':'application/json'})
    try:
        with (opener or request.build_opener(NoRedirect())).open(req,timeout=10) as response:
            if response.status!=200: return 'unavailable',0
            body=response.read(MAX_BODY+1)
        if not 0<len(body)<=MAX_BODY: return 'unavailable',0
        rows=json.loads(body)
        if not isinstance(rows,list) or not rows or len(rows)>10000: return 'unavailable',0
        names=set()
        for row in rows:
            name=row.get('Name') if isinstance(row,dict) else None
            if not isinstance(name,str) or not 1<=len(name)<=256: return 'unavailable',0
            names.add(name)
        return 'exposed',len(names)
    except error.HTTPError as e:
        code=e.code
        e.close()
        if code==404: return 'no_public_match',0
        if code==429: return 'rate_limited',0
        return 'unavailable',0
    except Exception:
        return 'unavailable',0

class Monitor:
    def __init__(self,path,*,enabled=False,daily=0,monthly=0,min_spacing=60,interval=DAY):
        if any(type(x) is not int or x<0 or x>100000 for x in (daily,monthly)) or daily>monthly: raise ValueError('Invalid quota')
        if type(min_spacing) is not int or min_spacing<1 or type(interval) is not int or interval<DAY: raise ValueError('Invalid timing')
        self.path=Path(path); self.enabled=enabled is True; self.daily=daily; self.monthly=monthly; self.min_spacing=min_spacing; self.interval=interval
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS monitor824_meta (version INTEGER NOT NULL CHECK(version=1))')
            if not db.execute('SELECT 1 FROM monitor824_meta').fetchone():
                # Never silently reuse an older DB with an unverified schema.
                names={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if names-{'monitor824_meta'}: raise ValueError('New isolated identity DB required')
                db.execute('INSERT INTO monitor824_meta VALUES (1)')
            db.execute('CREATE TABLE IF NOT EXISTS status (account TEXT PRIMARY KEY, checked INTEGER NOT NULL, state TEXT NOT NULL, count INTEGER NOT NULL, token TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, day TEXT NOT NULL, month TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS monitor824_cooldown (until INTEGER NOT NULL)')
            if not db.execute('SELECT 1 FROM monitor824_cooldown').fetchone(): db.execute('INSERT INTO monitor824_cooldown VALUES (0)')
    def connect(self):
        return sqlite3.connect(self.path,timeout=10)
    def forget(self,account):
        with closing(self.connect()) as db,db: db.execute('DELETE FROM status WHERE account=?',(account,))
    def tick(self,row,key,*,now=None,retrieve=retrieve):
        now=int(time.time()) if now is None else now
        if type(now) is not int or now<0: raise ValueError('Invalid clock')
        a=row.get('account'); email=row.get('email'); expiry=row.get('expires')
        if not isinstance(a,str) or not ACCOUNT.fullmatch(a): raise ValueError('Invalid account')
        if not self.enabled or not all(row.get(k) is True for k in ('verified','adult','consent','entitled')) or type(expiry) is not int or expiry<=now:
            self.forget(a);return {'state':'disabled'}
        if not isinstance(email,str) or len(email)>254 or not EMAIL.fullmatch(email):
            self.forget(a);return {'state':'invalid'}
        from simo_identity_consent863 import current
        subject=row.get('subject'); generation=row.get('generation')
        if not isinstance(subject,str) or not isinstance(generation,str) or not generation:
            return {'state':'withdrawn'}
        day=dt.datetime.fromtimestamp(now,dt.timezone.utc).date().isoformat(); month=day[:7]; token=uuid.uuid4().hex
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            consent=current(db,a,subject,generation)
            if not consent or consent[0]>now:return {'state':'withdrawn'}
            prior=db.execute('SELECT checked FROM status WHERE account=?',(a,)).fetchone()
            last=db.execute('SELECT MAX(at) FROM attempts').fetchone()[0]
            cooldown=db.execute('SELECT until FROM monitor824_cooldown').fetchone()[0]
            if prior and now-prior[0]<self.interval: return {'state':'deferred'}
            if now<cooldown or (last is not None and now-last<self.min_spacing): return {'state':'deferred'}
            d,m=db.execute('SELECT SUM(day=?),SUM(month=?) FROM attempts',(day,month)).fetchone()
            if (d or 0)>=self.daily or (m or 0)>=self.monthly: return {'state':'deferred'}
            # Reserve before I/O: failed/uncertain attempts also consume budget.
            db.execute('INSERT INTO attempts(at,day,month) VALUES (?,?,?)',(now,day,month))
            db.execute('INSERT OR REPLACE INTO status VALUES (?,?,?,?,?)',(a,now,'checking',0,token))
        # Recheck immediately before I/O. A request already in flight cannot be recalled.
        with closing(self.connect()) as db:
            if not current(db,a,subject,generation):return {'state':'withdrawn'}
        try:
            state,count=retrieve(email,key)
            if state not in ('exposed','no_public_match','unavailable','rate_limited') or type(count) is not int or not 0<=count<=10000 or (state=='exposed')!=(count>0): raise ValueError()
        except Exception:
            state,count='unavailable',0
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if state=='rate_limited': db.execute('UPDATE monitor824_cooldown SET until=MAX(until,?)',(now+DAY,))
            # Deletion/withdrawal while a request is underway cannot restore its result.
            changed=db.execute('UPDATE status SET state=?,count=? WHERE account=? AND token=?',(state,count,a,token)).rowcount if current(db,a,subject,generation) else 0
        return {'state':state,'count':count} if changed else {'state':'withdrawn'}
    def read_status(self,account,*,now=None):
        now=int(time.time()) if now is None else now
        with closing(self.connect()) as db:
            row=db.execute('SELECT checked,state,count FROM status WHERE account=?',(account,)).fetchone()
        if not row: return {'state':'not_checked'}
        checked,state,count=row
        if now<checked or now-checked>=2*self.interval: return {'state':'stale','last_attempt':checked}
        return {'state':state,'count':count,'last_attempt':checked,'source':'Have I Been Pwned'}
