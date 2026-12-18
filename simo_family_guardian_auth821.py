"""Restricted guardian grant adapter; existing Google login remains separate.
Authlib must verify OIDC signature, nonce, state, issuer and audience. No raw
JWT decoding, passwords, synthetic auth_time or provider tokens are retained.
"""
import logging
import json
import hmac
import secrets
import os
import time
from simo_family737 import reauth
from simo_family737.grants754 import Ledger
from simo_family737.simo_family_identity import identity_from_verified_claims
from simo_family737.simo_family_guardians import GuardianDenied
from simo_family_cloud820 import cloud_factory, register_guardian_api, register_device_api, cloud_mode

PENDING=reauth.PENDING
GRANT='family821_grant'
CLAIMS='family821_claims'
CSRF='family820_csrf'
REAUTH_CSRF='family823_reauth_csrf'
CALLBACK='https://simonchat.ai/auth/google/callback'
CLAIM_REQUEST=json.dumps({'id_token':{'auth_time':{'essential':True}}},separators=(',',':'))

class StartDenied(GuardianDenied):
    def __init__(self, stage):
        self.stage = stage
        super().__init__('Guardian sign-in could not start.')


class SupersededResponse(GuardianDenied):
    pass


class StaleAuthentication(GuardianDenied):
    pass


def begin_redirect(auth, session, google):
    try:
        options = auth.start(session)
        return google.authorize_redirect(CALLBACK, **options)
    except Exception as exc:
        stage = exc.stage if isinstance(exc, StartDenied) else 'google_redirect'
        if stage == 'google_redirect':
            session.pop(PENDING, None)
        logging.getLogger(__name__).warning('Family Shield guardian denied stage=%s', stage)
        raise StartDenied(stage) from None


class GuardianAuth:
    def __init__(self, factory, audience, clock=time.time):
        self.factory=factory; self.audience=audience; self.clock=clock
    def now(self): return int(self.clock())
    def account(self, session, paid=False):
        email,subject=session.get('user_email'),session.get('verified_google_sub')
        service=self.factory()
        service.account(email,subject,paid=paid)
        return service,email,subject
    def access(self, session):
        service,email,subject=self.account(session)
        service.guardian_access(email,subject)
        return service,email,subject
    def ledger(self, service): return Ledger(service.path,clock=self.clock)
    def clear(self, session):
        # Revoke even if the account no longer has a paid entitlement.
        # Fail closed on ledger error: the caller must not grant new authority.
        subject=session.get('verified_google_sub')
        had=any(k in session for k in (PENDING,GRANT,CLAIMS,CSRF))
        for k in (PENDING,GRANT,CLAIMS,CSRF,'family_owner_stepup_csrf'): session.pop(k,None)
        if had and subject:
            service=self.factory()
            self.ledger(service).revoke(subject)
    def start(self, session):
        stage = 'start_session'
        try:
            email = session.get('user_email')
            subject = session.get('verified_google_sub')
            if not email or not subject:
                raise GuardianDenied('Sign in required.')
            stage = 'start_config'
            service = self.factory()
            stage = 'start_account'
            service.account(email, subject, paid=False)
            stage = 'start_permission'
            service.guardian_access(email, subject)
            stage = 'start_admission'
            service.admit()
            stage = 'start_clear'
            self.clear(session)
            stage = 'start_state'
            state = reauth.begin(session, now=self.now())
            stage = 'start_ledger'
            self.ledger(service).start(state, subject)
        except Exception:
            if stage == 'start_ledger':
                session.pop(PENDING, None)
            raise StartDenied(stage) from None
        return {'state':state,'claims':CLAIM_REQUEST,'prompt':'select_account','login_hint':email}
    def accept(self, session, state, authorize_access_token):
        # Reject unrelated responses before consuming the current one-time state.
        record = session.get(PENDING)
        if isinstance(record, dict) and isinstance(record.get('state'), str):
            if (not isinstance(state, str) or not state.isascii()
                    or not record['state'].isascii()
                    or not hmac.compare_digest(record['state'], state)):
                logging.getLogger(__name__).warning('Family Shield guardian denied stage=session')
                raise SupersededResponse('Unrelated guardian response.')
        stage='access'
        try:
            service,email,subject=self.access(session)
            stage='session'
            pending=reauth.consume(session,state,now=self.now())
            stage='ledger_consume'
            ledger=self.ledger(service)
            ledger.consume(state,subject)
            # Trusted server-side callback from Authlib, NOT a client payload.
            stage='google_callback'
            token=authorize_access_token()
            stage='token'
            if not token.get('id_token') or not token.get('userinfo'): raise GuardianDenied('Verified ID token required.')
            stage='account'
            info=token['userinfo']
            if not hasattr(info,'get') or not isinstance(info.get('email'),str) or info['email'].strip().lower()!=pending['email']:
                raise GuardianDenied('Use the same Google account.')
            claims={k:info.get(k) for k in ('iss','aud','sub','email_verified','exp','iat','auth_time')}
            if info.get('sub') != pending['subject']:
                raise GuardianDenied('Use the same Google account.')
            stage='identity'
            if claims['auth_time'] is None:
                stage='missing_auth_time'
            elif type(claims['auth_time']) is not int:
                stage='invalid_auth_time'
            elif self.now()-claims['auth_time'] >= 300:
                stage='stale_auth_time'
                # Reject at the stricter boundary before the general identity
                # validator can report its separate 24-hour expiry as generic.
                raise StaleAuthentication('Recent Google authentication required.')
            ident=identity_from_verified_claims(claims,expected_subject=pending['subject'],audience=self.audience,clock=self.clock)
            # Google cannot force account reauthentication. Use its genuine last
            # authentication time, not the time of this authorization request.
            if not 0 <= self.now()-ident.authenticated_at < 300:
                raise StaleAuthentication('Recent Google authentication required.')
            stage='grant'
            session[GRANT]=ledger.issue(state,subject,claims['auth_time'],claims['exp'])
            session[CLAIMS]=claims
        except Exception:
            session.pop(GRANT,None);session.pop(CLAIMS,None);session.pop(PENDING,None);session.pop(CSRF,None)
            # Only fixed labels. Never log credentials, claims or exception text.
            logging.getLogger(__name__).warning('Family Shield guardian denied stage=%s', stage)
            # Do not invalidate a newer concurrent sign-in attempt here. The
            # consumed inflight request cannot be replayed and expires in 5 min.
            raise
    def resolve(self, session):
        service,email,subject=self.account(session)
        if session.get(CLAIMS) == {'method':'owner_shell'}:
            from simo_family_owner_stepup import resolve_owner
            return email,resolve_owner(self,session,service,email,subject)
        self.ledger(service).require(session.get(GRANT),subject)
        ident=identity_from_verified_claims(session.get(CLAIMS),expected_subject=subject,audience=self.audience,clock=self.clock)
        if self.now()-ident.authenticated_at>=300:raise GuardianDenied('Guardian authorization expired.')
        return email,ident

def register(app,oauth,account_lookup,audience):
    """Explicit restricted pilot feature gate. Register before Flask starts serving.
    The original callback handles every ordinary login unchanged. The family
    branch reuses the existing registered redirect URI without logging in a
    different user or changing the existing AI/Stripe session.
    """
    from flask import request,session,redirect,abort,make_response
    from functools import wraps
    def enabled():return os.getenv('SIMO_FAMILY_CLOUD_PILOT')=='true'
    def factory():return cloud_factory(os.getenv('SIMO_FAMILY_CLOUD_DB',''),account_lookup)
    auth=GuardianAuth(factory,audience)
    def safe_response(text,status):
        if 'href="/simo-family-guardian821"' not in text:
            text += '<p><a href="/simo-family-guardian821">Return to Family Shield</a></p>'
        if 'href="/simo-security"' not in text:
            text += '<p><a href="/simo-security">Return to Security Center</a></p>'
        r=make_response(text,status);r.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"});return r
    @app.post('/simo-family/reauth821')
    def guardian_reauth821():
        if not enabled():abort(404)
        if request.host!='simonchat.ai' or request.headers.get('Origin')!='https://simonchat.ai':abort(403)
        if request.mimetype!='application/x-www-form-urlencoded' or not 0<(request.content_length or 0)<=1024:abort(403)
        expected=session.pop(REAUTH_CSRF,None)
        supplied=request.form.get('csrf','')
        if set(request.form)!={'csrf'} or len(request.form.getlist('csrf'))!=1 or not isinstance(expected,str) or not expected or not supplied.isascii() or not hmac.compare_digest(expected,supplied):abort(403)
        try:
            return begin_redirect(auth, session, oauth.google)
        except StartDenied as exc:
            if exc.stage == 'start_session':
                return safe_response('This window has no verified Simo Google session. '
                                     '<a href="/login/google">Sign in to Simo with Google</a> '
                                     'in this window, then open Family Shield from Security Center.', 403)
            return safe_response('Family Shield remains locked. Support code: ' + exc.stage +
                                 '. No further sign-in attempts are needed for this report.', 403)
        except Exception:
            logging.getLogger(__name__).warning('Family Shield guardian denied stage=google_client')
            return safe_response('Family Shield remains locked. Support code: google_client.',403)
    original=app.view_functions['auth_google_callback']
    @wraps(original)
    def callback(*args,**kwargs):
        state=request.args.get('state','')
        if not reauth.is_family_state(state):return original(*args,**kwargs)
        if not enabled():abort(404)
        if request.host!='simonchat.ai':abort(403)
        if PENDING not in session:
            return safe_response('This guardian request expired or was already used. '
                                 '<a href="/simo-family-guardian821">Reopen Family Shield</a>.',403)
        try:
            auth.accept(session,state,oauth.google.authorize_access_token)
            r=redirect('/simo-family-guardian821',code=303);r.headers['Cache-Control']='no-store';r.headers['Referrer-Policy']='no-referrer';return r
        except SupersededResponse:
            return safe_response('This response does not match the current guardian request. '
                                 'Continue in the window where you started the latest request.', 403)
        except StaleAuthentication:
            return safe_response('Family Shield remains locked. Google last verified your sign-in '
                                 'at least five minutes ago. Choosing the same account again may reuse '
                                 'that session. A fresh Google authentication is required. '
                                 '<a href="/simo-security">Return to Security Center</a>.', 403)
        except Exception:return safe_response('Fresh same-account guardian authentication was not verified. Family Shield remains locked. Return to the Security Center.',403)
    app.view_functions['auth_google_callback']=callback
    # Invalidation runs before regular auth entrypoints, including logout.
    # Do not make an unrelated account/login fail because a pilot DB is down.
    @app.before_request
    def invalidate_family821():
        if request.path in ('/logout','/login/google','/api/login','/api/signup') or (request.endpoint=='auth_google_callback' and not reauth.is_family_state(request.args.get('state',''))):
            try:auth.clear(session)
            except Exception:
                # Clear cookie keys; server-side grant expires within 5 min.
                # Public launch requires stronger revocation on storage failure.
                app.logger.warning('Family Shield pilot grant revocation unavailable; local grant cleared.')
    @app.context_processor
    def family823_navigation():
        visible=False
        if enabled() and request.endpoint=='simo_security_customer' and request.host=='simonchat.ai':
            try:auth.access(session);visible=True
            except Exception:pass
        return {'family823_visible':visible,'family904_mode':cloud_mode() if visible else 'unavailable'}
    register_guardian_api(app,factory,lambda:auth.resolve(session))
    register_device_api(app,factory,os.getenv('SIMO_FAMILY_CLOUD_EXTENSION_ID',''))
    from simo_family_guardian_page821 import register_page
    register_page(app,enabled,factory,auth)
    from simo_family_owner_stepup import register_owner_stepup
    register_owner_stepup(app,auth)
    return auth


