"""Customer-controlled enrollment page; never starts a provider request."""
import os, json, secrets, hmac
from simo_identity_consent863 import private_file, view, change


def mode():
    if os.getenv('SIMO_IDENTITY_STATUS838_ENABLED')!='true':return False
    try:
        c=json.loads(private_file(os.getenv('SIMO_IDENTITY_CONFIG838',''),65536).read_text(encoding='utf-8'))
        return c.get('customer_consent863') is True
    except Exception:return False


def register(app,allowed,current_email,get_user):
    from flask import abort,make_response,render_template,request,session,redirect
    def account():
        if not allowed() or not mode():abort(404)
        subject=session.get('verified_google_sub')
        if not isinstance(subject,str) or not subject or subject!=session.get('google_sub'):abort(403)
        email=current_email()
        if not email:abort(403)
        return email,subject
    def context():
        if not mode():return None
        if not allowed():return {'state':'disabled'}
        subject=session.get('verified_google_sub')
        if not isinstance(subject,str) or not subject or subject!=session.get('google_sub'):return {'state':'unavailable'}
        return dict(view(os.getenv('SIMO_IDENTITY_CONFIG838',''),current_email(),subject,get_user),setup_available=True)
    def response(body,status=None):
        r=make_response(body) if status is None else make_response(body,status);r.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});return r
    @app.route('/simo-security/identity',methods=['GET','POST'])
    def simo_identity_enrollment863():
        email,subject=account();raw=os.getenv('SIMO_IDENTITY_CONFIG838','')
        if request.method=='POST':
            if request.content_length is None or not 0<request.content_length<=1024:abort(400)
            if request.headers.get('Origin')!='https://simonchat.ai':abort(403)
            token=session.get('identity863_csrf','');supplied=request.form.get('csrf','')
            if not isinstance(token,str) or not token or not supplied.isascii() or not hmac.compare_digest(token,supplied):abort(403)
            if any(len(request.form.getlist(k))!=1 for k in request.form):abort(400)
            action=request.form.get('action')
            if action=='enroll':
                if set(request.form)!={'csrf','action','consent'} or request.form.get('consent')!='yes':abort(400)
            elif action=='withdraw':
                if set(request.form)!={'csrf','action'}:abort(400)
            else:abort(400)
            try:change(raw,email,subject,get_user,action,adult_attested=action=='enroll' and request.form.get('consent')=='yes')
            except Exception:
                return response(render_template('simo_identity863.html',identity=context(),csrf=token,error='The requested change could not be confirmed. Check your current status before trying again.'),409)
            return response(redirect('/simo-security/identity',code=303))
        if 'identity863_csrf' not in session:session['identity863_csrf']=secrets.token_urlsafe(32)
        return response(render_template('simo_identity863.html',identity=context(),csrf=session['identity863_csrf'],error=''))
    return context
