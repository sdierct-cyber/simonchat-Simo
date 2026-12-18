"""Server-rendered restricted pilot guardian UI, no child data or browser history."""
import hmac
import secrets
from simo_family737.simo_family_guardians import GuardianDenied
from simo_family737.simo_family_atomic import AtomicBudgetDenied

PAGE='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Simo Family Shield</title><link rel="stylesheet" href="/static/simo-security-customer.css?v=feature-nav1"></head><body><main><header><a class="simo-family-return" href="/simo-security#security-features">← Back to Security Center</a><p class="eyebrow">SIMO FAMILY SHIELD</p><h1>Guardian controls</h1><div class="status"><strong>{% if owner_test %}Private owner test{% elif live_pilot %}Restricted live-billing pilot{% else %}Sandbox development pilot{% endif %} — protection not verified</strong><p>Use only an authorized test browser. These controls are not proof that a child is protected. No child identity or browsing history is collected.</p></div></header>
{% if message %}<section role="status"><p>{{ message }}</p></section>{% endif %}
{% if locked %}<section><h2>Guardian authorization required</h2>
{% if owner_ready %}<p>Use the five-minute code from your authenticated Render shell. Enter it only on the private verification page.</p><p><a class="simo-u-action" href="/simo-family-owner-verify">Verify with owner code</a></p><details><summary>Use Google instead</summary>
{% elif owner_test %}<p>Owner code verification is unavailable for this session. Check that you signed in with the configured owner account.</p>{% endif %}<p>{% if owner_test %}Only the configured owner can manage this test. No purchase is required.{% else %}An authorized paid pilot account can manage its family; a former subscriber with an existing family can sign in to revoke devices or unused enrollment codes.{% endif %} Google must supply a verified authentication timestamp less than five minutes old for the same account. If locked, sign out of Google and authenticate again on your own trusted device before requesting access. Sign-in alone does not establish adult status.</p><form method="post" action="/simo-family/reauth821"><input type="hidden" name="csrf" value="{{ reauth_csrf }}"><button type="submit">Verify guardian sign-in</button></form>{% if owner_ready %}</details>{% endif %}</section>
{% elif token %}<section><h2>Private one-time enrollment code</h2><p>Expires in five minutes. Copy privately into the approved Family Shield test browser. This does not prove device enforcement.</p><label for="code">Enrollment code</label><input id="code" readonly autocomplete="off" value="{{ token }}"><p><a href="/simo-family-guardian821">Return to guardian controls</a></p></section>
{% elif not data.family_created %}<section><h2>Create your family</h2><p>Only an adult guardian may enroll devices they are authorized to manage. The pilot uses domain restrictions and does not offer operating-system enforcement.</p><form method="post"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="action" value="create"><label><input type="checkbox" name="adult" value="yes" required> I am an adult guardian authorized to manage these test devices.</label><button type="submit">Create family</button></form></section>
{% elif data.revocation_only %}<section><h2>Subscription inactive — revocation controls only</h2><p>New enrollment and policy changes are unavailable. Revoking a credential stops future server access; cached device rules may remain.</p><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="cancel" type="submit">Cancel unused codes</button></form></section>
<section><h2>Registered devices ({{data.devices|length}})</h2>{% for d in data.devices %}<p>Device {{d.device_id}} — credential: {{d.credential}}. Enforcement not verified.</p><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="device_id" value="{{d.device_id}}"><button name="action" value="revoke" type="submit">Revoke device</button></form>{% else %}<p>No registered device.</p>{% endfor %}</section>
{% else %}<section><h2>Website restrictions</h2><p>Policy revision {{data.policy.revision}}. Policy delivery and browser enforcement are different.</p><form method="post"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="action" value="save"><input type="hidden" name="revision" value="{{data.policy.revision}}"><label for="domains">Enter one domain per line, such as example.com. Leave out https:// and paths. Delete a line and save to remove a site.</label><textarea id="domains" name="domains" rows="6" maxlength="16000">{{ data.policy.domains|join('\\n') }}</textarea><button type="submit">Save website changes</button></form></section>
<section><h2>Device enrollment</h2><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="issue" type="submit">Create private enrollment code</button><button name="action" value="cancel" type="submit" class="secondary">Cancel unused codes</button></form></section>
<section><h2>Registered devices ({{data.devices|length}})</h2>{% for d in data.devices %}<p>Device {{d.device_id}} — credential: {{d.credential}}; connectivity: {{d.connectivity}}; policy: {{d.policy}}. Enforcement not verified.</p><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><input type="hidden" name="device_id" value="{{d.device_id}}"><button name="action" value="revoke" type="submit" class="secondary">Revoke device</button></form>{% else %}<p>No registered device.</p>{% endfor %}</section>{% endif %}
<footer>Guardian authorization expires after five minutes. Revoking a credential stops future server access; existing cached browser rules may remain. {% if owner_test %}Owner test only. Use a separate browser profile and harmless test domains.{% elif live_pilot %}Live subscription billing applies to this restricted pilot. Do not rely on it as sole protection for a child.{% else %}No real charges in this sandbox pilot.{% endif %}</footer><a class="simo-family-return" href="/simo-security#security-features">← Back to Security Center</a></main></body></html>'''

FIELDS={'create':{'adult'},'save':{'revision','domains'},'issue':set(),'cancel':set(),'revoke':{'device_id'}}

def parse_action(form,expected):
    if not isinstance(expected,str) or not expected or any(len(form.getlist(k))!=1 for k in form): raise GuardianDenied('Invalid form.')
    supplied=form.get('csrf','')
    if not supplied.isascii() or not hmac.compare_digest(expected,supplied):raise GuardianDenied('Invalid form.')
    action=form.get('action')
    if action not in FIELDS or set(form)!=FIELDS[action]|{'csrf','action'}:raise ValueError('Invalid fields.')
    if action=='create':data={'adult_attestation':form['adult']=='yes'}
    elif action=='save':data={'revision':int(form['revision']),'domains':form['domains']}
    elif action=='revoke':data={'device_id':form['device_id']}
    else:data={}
    return action,data

def register_page(app,enabled,factory,auth):
    from flask import request,session,abort,make_response,render_template_string,redirect
    from simo_family_cloud820 import cloud_mode, LIVE_MODE, OWNER_MODE
    def page(status=200,**kwargs):
        try:
            mode=cloud_mode()
        except GuardianDenied:
            abort(403)
        kwargs.update(live_pilot=mode==LIVE_MODE, owner_test=mode==OWNER_MODE)
        if kwargs.get("locked"):
            kwargs["owner_ready"] = False
            if mode == OWNER_MODE and status == 403 and request.method == "GET":
                try:
                    from simo_family_owner_stepup import scope
                    scope(*auth.access(session))
                except Exception:
                    # The verification route independently checks eligibility.
                    pass
                else:
                    kwargs["owner_ready"] = True
            kwargs["reauth_csrf"]=session.setdefault("family823_reauth_csrf",secrets.token_urlsafe(32))
        r=make_response(render_template_string(PAGE,**kwargs),status)
        # Preserve Origin on same-site POSTs without sending a referrer to Google.
        # Only the locked sign-in form needs the Google redirect destination.
        targets = "'self' https://accounts.google.com" if kwargs.get("locked") else "'self'"
        r.headers.update({'Cache-Control':'no-store','Referrer-Policy':'same-origin','X-Content-Type-Options':'nosniff','Content-Security-Policy':f"default-src 'none'; style-src 'self'; form-action {targets}; frame-ancestors 'none'; base-uri 'none'"})
        return r
    @app.route('/simo-family-guardian821',methods=['GET','POST'])
    def guardian_page821():
        if not enabled():abort(404)
        if request.host!='simonchat.ai':abort(403)
        try:email,identity=auth.resolve(session)
        except Exception:return page(403,locked=True)
        csrf=session.setdefault('family820_csrf',secrets.token_urlsafe(32))
        try:
            service=factory()
            if request.method=='POST':
                if request.headers.get('Origin')!='https://simonchat.ai' or request.mimetype!='application/x-www-form-urlencoded' or not 0<(request.content_length or 0)<=32768:abort(403)
                action,data=parse_action(request.form,csrf)
                result=service.guardian_action(email,identity,action,data)
                if action=='issue':return page(token=result['pairing_token'])
                return redirect('/simo-family-guardian821',code=303)
            return page(data=service.guardian_action(email,identity,'view',{}),csrf=csrf)
        except GuardianDenied:return page(403,locked=True)
        except AtomicBudgetDenied:return page(429,locked=True,message='Request limit reached. Try later.')
        except ValueError:return page(400,locked=True,message='Invalid request or changed policy. Return and reload.')
        except Exception:return page(503,locked=True,message='Guardian service unavailable.')
    return guardian_page821


