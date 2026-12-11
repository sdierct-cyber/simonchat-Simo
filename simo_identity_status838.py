"""Authenticated read-only status for operator-approved identity monitoring pilot.
No provider requests, enrollment mutations or telemetry. Disabled by default.
"""
import json, os, stat, sqlite3, time
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from simo_security_entitlements828 import authorize


def private_file(value, maximum=None):
    p=Path(value)
    if not p.is_absolute() or p.resolve()!=p or not hasattr(os,'geteuid'):
        raise ValueError('Private Linux file required')
    s=p.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or s.st_mode & 0o077 or s.st_nlink!=1 or (maximum is not None and s.st_size>maximum):
        raise ValueError('Private file required')
    return p


def status(config_path,email,subject,lookup,*,now=None,grant_check=authorize):
    now=int(time.time()) if now is None else now
    unavailable={'state':'unavailable'}
    try:
        if type(now) is not int or now<0 or not isinstance(email,str) or not email or not isinstance(subject,str) or not subject:
            return unavailable
        c=json.loads(private_file(config_path,65536).read_text(encoding='utf-8'))
        if c.get('enabled') is not True or c.get('provider_terms_approved') is not True:
            return unavailable
        rows=json.loads(private_file(c['roster'],131072).read_text(encoding='utf-8'))
        if not isinstance(rows,list) or len(rows)>20 or any(not isinstance(r,dict) for r in rows):return unavailable
        ids=[r.get('uid') for r in rows]
        if any(type(i) is not int or i<1 for i in ids) or len(set(ids))!=len(ids):return unavailable
        matches=[r for r in rows if r.get('email')==email and r.get('subject')==subject]
        if len(matches)!=1:return unavailable
        r=matches[0]; consent=r.get('consent_since')
        if type(consent) is not int or not 0<=consent<now:return unavailable
        g=grant_check('identity',r,lookup,('identity',),now=now)
        if g.email!=email or g.uid!=r['uid'] or g.feature!='identity':return unavailable
        p=private_file(c['db'])
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            if db.execute('SELECT version FROM monitor824_meta').fetchall()!=[(1,)]:return unavailable
            row=db.execute('SELECT checked,state,count FROM status WHERE account=?',(str(g.uid),)).fetchone()
        # Refuse to present a result if roster was replaced/withdrawn during the read.
        latest=json.loads(private_file(c['roster'],131072).read_text(encoding='utf-8'))
        if rows!=latest:return unavailable
        if not row:return {'state':'not_checked'}
        checked,state,count=row
        if type(checked) is not int or not consent<checked<=now:return {'state':'not_checked'}
        if now-checked>=172800:return {'state':'stale'}
        if state not in ('exposed','no_public_match') or type(count) is not int or not 0<=count<=10000 or (state=='exposed')!=(count>0):return unavailable
        return dict(state=state,count=count,last_attempt=checked,last_checked_utc=datetime.fromtimestamp(checked,timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),source='Have I Been Pwned',coverage='Known public email breach records only; not comprehensive dark-web monitoring.')
    except Exception:return unavailable


def register_identity_status(app,allowed,current_email,get_user):
    from flask import abort, make_response, jsonify, session
    from simo_identity_web863 import register as register863
    consent_context=register863(app,allowed,current_email,get_user)
    @app.get('/api/simo-security/identity/status')
    def simo_identity_status838():
        if os.getenv('SIMO_IDENTITY_STATUS838_ENABLED')!='true' or not allowed():abort(404)
        email=current_email();subject=session.get('verified_google_sub')
        if not isinstance(subject,str) or not subject or subject!=session.get('google_sub'):abort(403)
        result=consent_context()
        if result is None:result=status(os.getenv('SIMO_IDENTITY_CONFIG838',''),email,subject,get_user)
        response=make_response(jsonify(result))
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'"})
        return response
    def context():
        result=consent_context()
        if result is not None:return result
        if os.getenv('SIMO_IDENTITY_STATUS838_ENABLED')!='true' or not allowed():return {'state':'disabled'}
        subject=session.get('verified_google_sub')
        if not isinstance(subject,str) or not subject or subject!=session.get('google_sub'):return {'state':'unavailable'}
        return status(os.getenv('SIMO_IDENTITY_CONFIG838',''),current_email(),subject,get_user)
    return context
