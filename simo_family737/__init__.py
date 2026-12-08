"""Opt-in loopback-only guardian integration; not a public security service."""
import hmac, os, secrets, time, sqlite3
from pathlib import Path
from .simo_family_identity import identity_from_verified_claims
from .simo_family_guardians import GuardianDenied, initialize, _transaction
from .simo_family_pairing import initialize_pairing
from .simo_family_renewal import initialize_renewal
from .simo_family_health import initialize_health
from .simo_family_atomic import initialize_atomic, AtomicBudgetDenied
from .simo_family_atomic_health import AtomicHealthLab

KEY='family737_verified_claims'
CSRF='family737_csrf'

def clear():
    from flask import session
    from .grants754 import configured, GRANT
    subject=session.get('verified_google_sub')
    if subject and (session.get(GRANT) or session.get('family747_pending')):
        try: configured().revoke(subject)
        except GuardianDenied:
            from flask import current_app
            current_app.logger.warning("Guardian ledger unavailable during session clearing; grant expiry remains enforced.")
    session.pop(GRANT,None)
    session.pop(KEY,None); session.pop(CSRF,None); session.pop("family747_pending",None)

def capture(info, subject, audience):
    """Call exclusively after the existing verified OAuth callback commits account binding."""
    from flask import session
    clear()
    claims={k:info.get(k) for k in ('iss','aud','sub','email_verified','exp','iat','auth_time')}
    try: identity_from_verified_claims(claims,expected_subject=subject,audience=audience)
    except GuardianDenied: return False
    session[KEY]=claims
    return True

PAGE='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Simo Family Shield</title><style>body{font:16px system-ui;background:#101827;color:#eef4ff;margin:0}main{max-width:850px;margin:auto;padding:28px}section{background:#1c293b;border:1px solid #40516a;border-radius:14px;padding:20px;margin:16px 0}h1{font-size:30px}button,textarea{font:inherit}button{background:#cce7ff;color:#10233a;padding:10px;border:0;border-radius:6px;margin:8px 0}textarea{width:95%;min-height:100px}strong{color:#ffd38a}a{color:#cce7ff}code{overflow-wrap:anywhere}</style><main><a href="/simo-security-preview">Return to Security</a><h1>Simo Family Shield</h1><section><strong>Development preview · Enforcement not verified</strong><p>Local guardian management only. A device report is not proof of protection. Do not rely on this preview to protect a child.</p></section>{% if message %}<section role="status">{{message}}</section>{% endif %}{% if token %}<section><h2>One-time pairing code</h2><code>{{token}}</code><p>Expires in five minutes. Use only the Step 738 local development browser.</p></section>{% endif %}{% if not family %}<section><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="create">Create family</button></form></section>{% else %}<section><h2>Website policy · revision {{policy.revision}}</h2><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="revision" value="{{policy.revision}}"><label>Domains to restrict (one per line)</label><textarea name="domains">{{policy.domains|join('\\n')}}</textarea><button name="action" value="save">Save policy</button></form></section><section><h2>Registered devices ({{devices|length}})</h2>{% for d in devices %}<form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="device" value="{{d.device_id}}"><p>{{d.device_id}} · {{d.connectivity}} · {{d.policy}} · {{d.credential}}</p><button name="action" value="revoke">Revoke device</button></form>{% else %}<p>No device records available.</p>{% endfor %}<form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="issue">Create pairing code (preview)</button><button name="action" value="cancel">Cancel pending codes</button></form></section>{% endif %}<p>Policy changes and enrollment actions require genuine Google authentication within five minutes.</p></main></html>'''

def register(app, audience, account_lookup, *, clock=time.time):
    from flask import abort, request, session, render_template_string, make_response, redirect
    @app.after_request
    def family737_headers(response):
        if request.path == '/simo-family-guardian-development':
            response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return response

    @app.route('/simo-family-guardian-development',methods=['GET','POST'])
    def family737_guardian():
        if os.getenv('SIMO_FAMILY737_LOCAL')!='true' or request.host!='127.0.0.1:5000' or request.remote_addr!='127.0.0.1' or any(k in request.headers for k in ('Forwarded','X-Forwarded-For','X-Forwarded-Host','X-Forwarded-Proto')): abort(404)
        email=session.get('user_email'); subject=session.get('verified_google_sub')
        def identity():
            if not email or not subject: raise GuardianDenied()
            row=account_lookup(email)
            if not row or row['google_sub']!=subject: raise GuardianDenied()
            from .grants754 import configured, GRANT
            configured().require(session.get(GRANT),subject)
            return identity_from_verified_claims(session.get(KEY),expected_subject=subject,audience=audience,clock=clock)
        try:
            ident=identity()
        except GuardianDenied: return '<h1>Family Shield is locked</h1><p>Verified Google authentication with a genuine auth_time is required. If unavailable, this preview remains locked.</p><p><a href="/login/google?family_reauth=1">Request fresh Google sign-in</a></p>',403,{'Cache-Control':'no-store'}
        path=Path(os.getenv('SIMO_FAMILY737_DB',''))
        if not path.is_absolute() or not path.is_file(): return 'Dedicated development database not initialized.',503,{'Cache-Control':'no-store'}
        csrf=session.setdefault(CSRF,secrets.token_urlsafe(32))
        service=AtomicHealthLab(path,identity,clock)
        message=''; token=None; status=200
        def find_family():
            with _transaction(path) as db:
                row=db.execute('SELECT family_id FROM lab_families WHERE issuer=? AND subject=?',(ident.issuer,ident.subject)).fetchone()
                return row[0] if row else None
        try:
            family=find_family()
            if request.method=='POST':
                if request.headers.get('Origin')!='http://127.0.0.1:5000' or request.mimetype!='application/x-www-form-urlencoded' or not 0<(request.content_length or 0)<=32768: abort(403)
                form=request.form
                if any(len(form.getlist(k))!=1 for k in form) or not hmac.compare_digest(csrf.encode(),form.get('csrf','').encode()): abort(403)
                action=form.get('action'); fields={'create':set(),'save':{'revision','domains'},'issue':set(),'cancel':set(),'revoke':{'device'}}
                if action not in fields or set(form)!=fields[action]|{'csrf','action'}: abort(400)
                if action=='create': family=service.create_family()
                elif not family: raise GuardianDenied()
                elif action=='save': service.save_policy(family,int(form['revision']),form['domains'])
                elif action=='issue':
                    token=service.issue_pairing(family)['pairing_token']
                    return render_template_string('<!doctype html><html lang="en"><meta charset="utf-8"><title>Pairing code</title><h1>One-time pairing code</h1><code>{{token}}</code><p>Expires in five minutes. Use only the Step 738 local development browser with its companion running.</p><a href="/simo-family-guardian-development">Return to Family Shield</a></html>',token=token)
                elif action=='cancel': service.cancel_pairings(family)
                elif action=='revoke':
                    if not service.revoke_device(family,form['device']): raise GuardianDenied()
                return redirect('/simo-family-guardian-development', code=303)
            policy=service.read_policy(family) if family else None
            devices=service.health(family) if family else []
        except GuardianDenied: return 'Authorization or recent authentication required.',403,{'Cache-Control':'no-store'}
        except AtomicBudgetDenied: return 'Family request budget reached. Try later.',429,{'Cache-Control':'no-store'}
        except ValueError: return 'Invalid request or policy revision conflict. Reload before trying again.',400,{'Cache-Control':'no-store'}
        except (OSError,sqlite3.Error): return 'Family Shield database unavailable.',503,{'Cache-Control':'no-store'}
        response=make_response(render_template_string(PAGE,family=family,policy=policy,devices=devices,csrf=csrf,message=message,token=token),status)
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return response

def initialize_new(path):
    path=Path(path)
    if path.exists(): raise ValueError('Refusing existing database')
    for init in (initialize,initialize_pairing,initialize_renewal,initialize_health,initialize_atomic): init(path)
