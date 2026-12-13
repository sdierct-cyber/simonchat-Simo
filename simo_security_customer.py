"""Opt-in authenticated customer advisory center. Owner preview stays separate."""
import os
import re
from functools import wraps
from flask import abort, jsonify, make_response, render_template, request
from simo_security_capabilities import classify
from simo_security_customer_auto import register_auto
from simo_security_billing816 import register_billing

ANSWERS = {
    'overview': 'Simo Security offers manual, browser-local link and scam-message warning checks and QR image decoding. Optional browser threat-list warnings can be paired from the Security Center when the customer service is enabled. Provider confirmation is optional and budget-limited. Only confirmed exact-root repeat navigation rules may be installed; first-visit blocking is not supplied.',
    'status': 'Manual advisory tools are available in your Security Center. If the optional browser service is available, pair the Simo extension and check the device panel for current evidence. I cannot verify protection from server chat. Warnings alone do not block threats. When provider confirmation is enabled, confirmed exact roots may receive repeat-navigation rules. Family Shield public activation, VPN, identity monitoring and antivirus customer activation are not established here.',
    'link': 'Open Security Center, paste the link without opening it, and click Check link. The check identifies local warning signs, not a confirmed threat or proof of safety.',
    'scam': 'Open Security Center, paste suspicious text without private details, and click Check message. Patterns can miss scams or produce false positives.',
    'qr': 'Open Security Center and choose a QR image up to 5 MB. Decoding stays on your device. Review the decoded text without opening any link.',
    'privacy': 'Manual tools run locally. If you opt into automatic browser warnings, the extension sends supported domain and path hashes to the configured Simo service; hashes can reveal guessed destinations. Raw URLs, page text and QR images are not sent by these checks. Manual page-session counts reset on reload.',
    'activity': 'The Security Center displays local checks and warning results for this page session. These are not unique threats or automatic blocks. I cannot read those local counts from chat.',
    'browser': 'Open the Security Center and look for automatic browser warnings. When enabled, pair the Simo extension and grant navigation permission. It checks supported domain and path hashes after navigation; prefix matches are warnings, not confirmed threats or blocks. Optional budgeted confirmation can install exact-root repeat-visit rules only for provider-confirmed full hashes. I cannot verify your browser from chat.',
    'email': 'Automatic inbox scanning is not active here. You can manually check suspicious message text.',
    'family': 'Family Shield customer enforcement is not activated here. I cannot verify child-device protection.',
    'vpn': 'Simo VPN customer service is not activated here. I cannot verify an encrypted tunnel.',
    'identity': 'Identity monitoring customer service is not activated here. No enrollment or live breach checks are provided here.',
    'antivirus': 'Simo antivirus customer service is not activated here. No file scanning or malware removal is provided here.',
    'vpn_antivirus': 'Simo VPN and antivirus customer services are not activated here.',
    'intel': 'The optional customer browser service uses installed threat lists. If the owner explicitly enables provider confirmation, possible root matches may trigger a capped hash-prefix lookup. The device panel reports list freshness if paired. I cannot verify your device from chat.',
    'intel_auto': 'I cannot confirm automatic threat-list updates from this customer center.',
    'intel_fresh': 'I cannot verify threat-list freshness from this customer center.',
    'alerts': 'Owner service alerts are separate and private. The optional browser service can show a warning badge after a possible threat-list match. It does not guarantee prevention.',
    'health': 'Owner provider health is private; optional provider confirmation uses the existing shared request caps and is off by default.',
}

# Customer capability questions use the shared registry, including for the owner.
# Keep provider/owner diagnostics in the existing preview handler.
PRODUCT_TOPICS = frozenset(('overview','status','limits','browser','family','identity','vpn','antivirus','vpn_antivirus'))


def security_topics(message):
    """Recognize explicit product questions, including coordinated questions.

    Do not route creative requests or arbitrary security-related text here.
    A device-count follow-up is accepted only with an explicit product anchor.
    """
    from simo_security_registry827 import classify_limits
    if not isinstance(message, str) or len(message)>360:
        return ()
    text=' '.join(message.lower().strip().split()).rstrip('?.!').strip()
    text=re.sub(r'^(?:simo[, ]+)?(?:please\s+)?', '', text)
    topic=classify(text) or classify_limits(text)
    if topic:
        return (topic,)
    # First clause must be a recognized Simo product/security question.
    # Split only at a question boundary, not at arbitrary uses of 'and'.
    clauses=re.split(r'\s*(?:[?;]\s*|,?\s+and\s+)(?=(?:what|which|how|can|does|do|is|are)\b)',text)
    topics=[]
    for i,clause in enumerate(clauses):
        clause=clause.strip(' ?.!,')
        t=classify(clause) or classify_limits(clause)
        if not t and re.fullmatch(r'(?:what|which) (?:security|protection) (?:features|services|tools|capabilities) (?:does simo(?: security(?: suite| plus)?)? (?:currently )?(?:offer|have|provide|support)|are (?:currently )?available (?:in|with|on) simo(?: security(?: suite| plus)?)?)(?: right now| today)?',clause):
            t='overview'
        if not t and (i>0 and topics and topics[0] in PRODUCT_TOPICS) and re.fullmatch(r'how many (?:devices|computers|browsers) (?:can (?:i|we) (?:protect|connect|use|enroll)|are (?:covered|included|supported))',clause):
            t='limits'
        if not t:
            return ()
        if t not in topics:
            topics.append(t)
    return tuple(topics)


def register_customer_security(app, enabled, current_email, get_user, owner_preview):
    def allowed():
        if not enabled(): return False
        try:
            email=current_email()
            return bool(email and get_user(email) is not None)
        except Exception:
            return False

    auto_page_context=register_auto(app,allowed,current_email,get_user)
    billing_context=register_billing(app,current_email,get_user)
    from simo_identity_status838 import register_identity_status
    identity_context=register_identity_status(app,allowed,current_email,get_user)
    from simo_vpn879.customer_enrollment884 import register as register_vpn884
    vpn_setup_available=register_vpn884(app,allowed,current_email,get_user)

    @app.context_processor
    def customer_security_navigation():
        return {'simo_security_customer_visible': allowed()}

    @app.get('/simo-security')
    def simo_security_customer():
        if not allowed(): abort(404)
        from simo_security_registry827 import snapshot
        auto=auto_page_context(); billing=billing_context(); identity=identity_context()
        response=make_response(render_template('simo_security_customer.html', local_family=(request.host=='127.0.0.1:5000' and request.remote_addr=='127.0.0.1' and os.environ.get('SIMO_FAMILY737_LOCAL')=='true' and not any(k in request.headers for k in ('Forwarded','X-Forwarded-For','X-Forwarded-Host','X-Forwarded-Proto'))), **auto, **billing, suite827=snapshot(auto,billing,identity), identity838=identity, vpn884_setup_available=vpn_setup_available()))
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-src chrome-extension:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
        return response

    original=app.view_functions['api_chat']
    @wraps(original)
    def chat(*args, **kwargs):
        if not enabled() or request.method!='POST' or not request.is_json or request.content_length is None or request.content_length>8192:
            return original(*args, **kwargs)
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or any(data.get(k) for k in ('image_url','has_image','image_filename','attachment','attachments','file','files','image','image_data','active_visual_project','explicit_object_lock','exact_object_lock','visual_core_phase')):
            return original(*args, **kwargs)
        if any(str(data.get(k) or '').strip().lower() not in ('','chat') for k in ('simo_mode','lane','mode')):
            return original(*args, **kwargs)
        topics=security_topics(data.get('message'))
        if not topics or any(t not in ANSWERS and t!='limits' for t in topics) or not allowed():
            return original(*args, **kwargs)
        if owner_preview() and any(t not in PRODUCT_TOPICS for t in topics):
            return original(*args, **kwargs)
        from simo_security_registry827 import answer
        try:
            auto=auto_page_context(); billing=billing_context()
            identity=identity_context() if any(t in ('identity','status','overview') for t in topics) else None
        except Exception:
            auto={}; billing={}; identity=None
        parts=[answer(t,auto,billing,identity) or ANSWERS.get(t, 'Device allowances are not verified.') for t in topics]
        response=jsonify({'ok':True,'reply':'\n\n'.join(parts)+'\n\nOpen Security Center: /simo-security'})
        response.headers['Cache-Control']='no-store'
        return response
    app.view_functions['api_chat']=chat
