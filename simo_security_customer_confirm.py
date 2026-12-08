"""Explicitly enabled customer confirmation: shared existing request caps and persistent provider cache."""
import base64, http.client, json, os, sqlite3, time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
KINDS=('MALWARE','SOCIAL_ENGINEERING','UNWANTED_SOFTWARE')
DAILY=5; MONTHLY=100; SPACING=61

def enabled():
    return os.getenv('SIMO_SECURITY_CUSTOMER_CONFIRM_ENABLED')=='true' and bool(os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY'))

def reserve(path, now):
    if type(now) is not int or now<0: return False
    day=datetime.fromtimestamp(now,timezone.utc).date().isoformat()
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS simo_confirm_budget (day TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK(count>=0))')
        db.execute('CREATE TABLE IF NOT EXISTS simo_confirm_spacing (id INTEGER PRIMARY KEY CHECK(id=1), next_allowed INTEGER NOT NULL)')
        if db.execute('SELECT 1 FROM simo_confirm_budget WHERE day>? LIMIT 1',(day,)).fetchone(): return False
        if db.execute('SELECT COALESCE(SUM(count),0) FROM simo_confirm_budget WHERE day=?',(day,)).fetchone()[0]>=DAILY: return False
        if db.execute('SELECT COALESCE(SUM(count),0) FROM simo_confirm_budget WHERE substr(day,1,7)=?',(day[:7],)).fetchone()[0]>=MONTHLY: return False
        row=db.execute('SELECT next_allowed FROM simo_confirm_spacing WHERE id=1').fetchone()
        if row and now<row[0]: return False
        db.execute('INSERT INTO simo_confirm_budget VALUES (?,1) ON CONFLICT(day) DO UPDATE SET count=count+1',(day,))
        db.execute('INSERT INTO simo_confirm_spacing VALUES (1,?) ON CONFLICT(id) DO UPDATE SET next_allowed=excluded.next_allowed',(now+SPACING,))
        return True

def fetch(prefix,key):
    q=urlencode([('hashPrefix',base64.urlsafe_b64encode(prefix).decode())]+[('threatTypes',k) for k in KINDS])
    conn=http.client.HTTPSConnection('webrisk.googleapis.com',timeout=2)
    try:
        conn.request('GET','/v1/hashes:search?'+q,headers={'X-Goog-Api-Key':key,'Accept':'application/json','Accept-Encoding':'identity'})
        with conn.getresponse() as r:
            if r.status!=200: raise ValueError('Provider unavailable')
            raw=r.read(1048577)
            if len(raw)>1048576: raise ValueError('Response too large')
            return json.loads(raw)
    finally: conn.close()

def expires(s):
    if not isinstance(s,str) or not s.endswith('Z'): raise ValueError('Invalid expiry')
    return int(datetime.fromisoformat(s[:-1]+'+00:00').timestamp())

def parse(data,prefix,now):
    if not isinstance(data,dict): raise ValueError('Invalid response')
    neg=expires(data['negativeExpireTime'])
    threats=data.get('threats',[])
    if not isinstance(threats,list): raise ValueError('Invalid threats')
    rows={}
    for t in threats:
        raw=base64.b64decode(t['hash'],altchars=b'-_',validate=True)
        kinds=t['threatTypes']; end=expires(t['expireTime'])
        if len(raw)!=32 or not raw.startswith(prefix) or not isinstance(kinds,list) or not kinds or not set(kinds)<=set(KINDS): raise ValueError('Invalid threat')
        rows[raw]=max(rows.get(raw,0),end)
    return neg,rows

def _cached(path,prefix,now):
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS simo_customer_confirm_cache (prefix BLOB PRIMARY KEY, neg INTEGER NOT NULL, expiry INTEGER NOT NULL, payload TEXT NOT NULL)')
        db.execute('DELETE FROM simo_customer_confirm_cache WHERE expiry<=?',(now,))
        row=db.execute('SELECT neg,payload FROM simo_customer_confirm_cache WHERE prefix=?',(prefix,)).fetchone()
        if row is None:return None
        return row[0],{bytes.fromhex(k):v for k,v in json.loads(row[1]).items()}

def confirm(path, digest, lists_until, *, clock=time.time, transport=fetch):
    if not enabled():return {'confirmation':'disabled'}
    try:
        raw=bytes.fromhex(digest); now=int(clock())
        if len(raw)!=32 or type(lists_until) is not int or lists_until<=now:return {'confirmation':'lists_due'}
        prefix=raw[:4]
        def decide(cached,now):
            if cached is None:return None
            neg,rows=cached; expiry=min(rows.get(raw,0),lists_until,now+300)
            if expiry>now:return {'confirmation':'confirmed','confirmed_hash':digest,'expires_at':expiry}
            if neg>now:return {'confirmation':'not_confirmed' if raw not in rows else 'unavailable'}
            return None
        existing=decide(_cached(path,prefix,now),now)
        if existing is not None:return existing
        if not reserve(path,now):return {'confirmation':'budget_or_cooldown'}
        neg,rows=parse(transport(prefix,os.environ['SIMO_SECURITY_INTEL_WEBRISK_KEY']),prefix,now)
        # Cache only provider-returned hashes, never browsing URLs or submitted full hashes.
        if len(rows)>2048:raise ValueError('Provider response exceeds cache limit')
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO simo_customer_confirm_cache VALUES (?,?,?,?) ON CONFLICT(prefix) DO UPDATE SET neg=excluded.neg,expiry=excluded.expiry,payload=excluded.payload',(prefix,neg,max([neg,*rows.values()]),json.dumps({k.hex():v for k,v in rows.items()},separators=(',',':'))))
        return decide((neg,rows),int(clock())) or {'confirmation':'unavailable'}
    except Exception:return {'confirmation':'unavailable'}
