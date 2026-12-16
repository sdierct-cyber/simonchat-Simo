"""Private owner-only pilot step-up using a one-time Render administrator code.
Not a public customer authentication method or a Google authentication claim.
"""
import hmac
import os
import re
import secrets
import time

from simo_family737.grants754 import Ledger, digest
from simo_family737.simo_family_guardians import GuardianDenied, VerifiedIdentity
from simo_family_cloud820 import pilot_path, cloud_mode, OWNER_MODE, OWNER_APP_ID

TTL = 300
CODE_KIND = 'owner-code'
GRANT_KIND = 'owner-grant'
FORM_KEY = 'family_owner_stepup_csrf'


def settings():
    from simo_security_billing816 import owner
    email = os.getenv('SIMO_OWNER_EMAIL','').strip().lower()
    if (cloud_mode() != OWNER_MODE or
            os.getenv('SIMO_FAMILY_OWNER_TEST911') != 'true' or
            os.getenv('SIMO_FAMILY_CLOUD_PILOT') != 'true' or
            not re.fullmatch(r'[a-p]{32}',os.getenv('SIMO_FAMILY_CLOUD_EXTENSION_ID','')) or
            not re.fullmatch(r'[^@,\s]+@[^@,\s]+',email) or not owner(email)):
        raise GuardianDenied('Private owner test unavailable.')
    path = pilot_path(os.getenv('SIMO_FAMILY_CLOUD_DB',''),live=True,owner_test=True)
    if not path.is_file():
        raise GuardianDenied('Private owner database unavailable.')
    return email,path


def check_db(db):
    if db.execute('PRAGMA application_id').fetchone()[0] != OWNER_APP_ID:
        raise GuardianDenied('Private owner database required.')


def issue_code(clock=time.time):
    email,path = settings()
    ledger = Ledger(path,clock=clock)
    now = int(clock())
    code = secrets.token_urlsafe(32)
    with ledger.tx() as db:
        check_db(db)
        db.execute('DELETE FROM guardian754 WHERE kind IN (?,?)',(CODE_KIND,GRANT_KIND))
        db.execute('INSERT INTO guardian754 VALUES (?,?,?,?)',
                   (digest(code),email,CODE_KIND,now+TTL))
    return code


def scope(service,email,subject):
    address,path = settings()
    if email != address or service.path != path or service.live is not True:
        raise GuardianDenied('Private owner verification only.')
    service.account(email,subject,paid=True)


def redeem(auth,session,service,email,subject,code):
    from simo_family_guardian_auth821 import PENDING,GRANT,CLAIMS,CSRF
    scope(service,email,subject)
    service.admit()
    if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',code):
        raise GuardianDenied('Invalid owner code.')
    ledger=auth.ledger(service)
    now=auth.now()
    grant=secrets.token_urlsafe(32)
    with ledger.tx() as db:
        check_db(db)
        if db.execute('DELETE FROM guardian754 WHERE key=? AND subject=? AND kind=? AND expires>? AND expires<=?',
                      (digest(code),email,CODE_KIND,now,now+TTL)).rowcount != 1:
            raise GuardianDenied('Invalid or expired owner code.')
        db.execute('DELETE FROM guardian754 WHERE subject=?',(subject,))
        db.execute('INSERT INTO guardian754 VALUES (?,?,?,?)',
                   (digest(grant),subject,GRANT_KIND,now+TTL))
    for key in (PENDING,GRANT,CLAIMS,CSRF):
        session.pop(key,None)
    session[GRANT]=grant
    session[CLAIMS]={'method':'owner_shell'}


def resolve_owner(auth,session,service,email,subject):
    from simo_family_guardian_auth821 import GRANT
    scope(service,email,subject)
    now=auth.now()
    with auth.ledger(service).tx() as db:
        check_db(db)
        row=db.execute('SELECT expires FROM guardian754 WHERE key=? AND subject=? AND kind=? AND expires>? AND expires<=?',
                       (digest(session.get(GRANT)),subject,GRANT_KIND,now,now+TTL)).fetchone()
        if row is None:
            raise GuardianDenied('Owner authorization expired or revoked.')
        # Google identifies the existing account. The timestamp is the actual
        # code redemption time, not a Google auth_time claim.
        return VerifiedIdentity('https://accounts.google.com',subject,row[0]-TTL,method='owner_shell')


def register_owner_stepup(app,auth):
    from flask import abort,make_response,redirect,render_template_string,request,session
    def response(body,status):
        r=make_response(body,status)
        r.headers.update({'Cache-Control':'no-store','Referrer-Policy':'same-origin',
                          'X-Content-Type-Options':'nosniff',
                          'Content-Security-Policy':"default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return r

    @app.route('/simo-family-owner-verify',methods=['GET','POST'])
    def owner_stepup():
        if os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true' or cloud_mode()!=OWNER_MODE:
            abort(404)
        if request.host!='simonchat.ai':
            abort(403)
        try:
            service,email,subject=auth.access(session)
            scope(service,email,subject)
        except Exception:
            return response('Private owner verification unavailable. Family Shield remains locked.',403)
        if request.method=='GET':
            csrf=session.setdefault(FORM_KEY,secrets.token_urlsafe(32))
            return response(render_template_string('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Private Family Shield verification</title><link rel="stylesheet" href="/static/simo-security-customer.css"></head><body><main><h1>Private owner verification</h1><p>Enter the one-time code generated in your authenticated Render shell. The code expires after five minutes and is not for customers.</p><form method="post"><input type="hidden" name="csrf" value="{{ csrf }}"><label for="code">Owner verification code</label><input id="code" name="code" type="password" maxlength="43" autocomplete="off" required><button type="submit">Verify owner</button></form><p><a href="/simo-family-guardian821">Return to Family Shield</a></p></main></body></html>''',csrf=csrf),200)
        if (request.headers.get('Origin')!='https://simonchat.ai' or
                request.mimetype!='application/x-www-form-urlencoded' or
                not 0<(request.content_length or 0)<=1024):
            abort(403)
        expected=session.pop(FORM_KEY,None)
        supplied=request.form.get('csrf','')
        if (set(request.form)!={'csrf','code'} or any(len(request.form.getlist(k))!=1 for k in request.form)
                or not isinstance(expected,str) or not expected or not supplied.isascii()
                or not hmac.compare_digest(expected,supplied)):
            abort(403)
        try:
            redeem(auth,session,service,email,subject,request.form['code'])
        except Exception:
            return response('Owner verification failed. Family Shield remains locked. Return to Family Shield before requesting a new code.',403)
        return response(redirect('/simo-family-guardian821',code=303),303)


if __name__=='__main__':
    # Only the trusted administrator shell prints the short-lived secret.
    print(issue_code())
