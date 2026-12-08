"""RC13: narrow, deterministic security help for the existing Simo chat route.
No network calls, no submitted content storage, no owner data for other users.
"""
import os
import re
import sqlite3
from pathlib import Path

REGISTRY = {
    'link': 'Paste a public HTTP(S) link into Link warning signs without opening it. Click Check link for local patterns. For a provider reputation lookup, review the URL, tick consent and click Check reputation of link above. Remove credentials, query strings and fragments first. A no-match result does not prove safety.',
    'scam': 'Paste suspicious text into Scam message warning signs after removing personal details and passwords, then click Check message. Local patterns flag unusual payments, urgency, sensitive information and account threats. They can miss scams and produce false positives.',
    'qr': 'Choose a PNG, JPEG or WebP image up to 5 MB, cropped to one QR code, and click Read QR image. Decoding stays in the browser. Review the decoded web link; it is not opened or forwarded automatically.',
    'privacy': 'The preview saves daily activity totals, not submitted message text, QR contents or browsing history. Consented live reputation checks forward the submitted URL to Google Web Risk; do not submit private links. Local scam and QR event types are reported to the server for counts.',
    'browser': 'Automatic browser protection is not active in this preview. Manual checks are advisory and do not provide continuous protection.',
    'email': 'Automatic inbox or email scam protection is not active. Owner alert email is a separate feature; it does not scan inboxes. You can manually check suspicious message text.',
    'vpn': 'Simo VPN is not active. No VPN connection or infrastructure is provided by this preview.',
    'family': 'Family Shield is planned, not active. Parental controls, filtering, consent and enforcement have not been completed.',
    'antivirus': 'Antivirus and device protection are planned, not active. Simo is not currently scanning files or removing malware from your device.',
    'identity': 'Identity protection and breach monitoring are planned, not active.',
}
# Full-message matches only; never capture creative requests or general security questions.
PATTERNS = {
    'intel': r'(?:what is simo threat intelligence|what is simo security threat intelligence|is simo threat intelligence active|are simo threat lists up to date|does simo update threat lists automatically|what is my simo threat intelligence status|is simo threat intelligence working)',
    'overview': r'(?:what can simo security(?: suite)? do|what (?:are|is) simo(?: security(?: suite)?)?[’\']?s security (?:features|capabilities)|what security features do you have|what security features does simo have|tell me about simo security(?: suite)?|what is simo security(?: suite)?)',
    'status': r'(?:am i currently protected|am i protected by simo(?: security)?|is simo security(?: suite)? (?:active|working|on)|what is my simo security status|what is simo security(?: suite)? status)',
    'link': r'(?:how do i (?:check|scan) a suspicious link(?: with simo(?: security)?)?|how do i use simo security (?:link|website) checks?)',
    'scam': r'(?:can (?:you|simo(?: security)?) detect scams|how do i (?:check|scan) a suspicious (?:message|email)(?: with simo(?: security)?)?)',
    'qr': r'(?:how do i (?:check|scan|read) a qr code(?: with simo(?: security)?)?|can simo(?: security)? scan qr codes)',
    'privacy': r'(?:do you store my browsing history|does simo security store (?:my )?browsing history|how does simo security protect my privacy)',
    'browser': r'(?:is (?:my |simo )?automatic browser protection active|does simo(?: security)? automatically block malicious websites)',
    'email': r'(?:is (?:my |simo )?email protection active|does simo(?: security)? scan my (?:email|inbox))',
    'vpn': r'(?:is my vpn connected|is simo vpn (?:active|connected)|how do i activate my vpn|how do i (?:activate|use) simo vpn)',
    'family': r'(?:can (?:you|simo(?: security)?) protect my children|how do i (?:use|activate) (?:simo )?family shield|how do i protect my children with family shield)',
    'antivirus': r'(?:does simo(?: security)? have antivirus(?: protection)?|is simo antivirus active)',
    'identity': r'(?:does simo(?: security)? have identity protection|is simo identity protection active)',
    'alerts': r'(?:are (?:my |simo )?owner (?:email )?alerts (?:active|enabled)|how do i enable simo security owner alerts)',
    'health': r'(?:are (?:simo )?scheduled (?:provider )?health checks enabled|what is simo security provider health)',
    'activity': r'(?:what threats has simo detected|how do i see my simo security activity)',
}

# Explicit help aliases, still full-message matches. No broad keyword interception.
ALIASES = {
    'overview': r'(?:can (?:you|simo) keep me safe online|what (?:does|can) simo security(?: suite)? (?:offer|protect against)|what kind of protection does simo offer|how can simo security help me)',
    'status': r'(?:am i safe online with simo|is simo protecting me(?: right now)?|am i protected right now|is my protection active)',
    'link': r'(?:how do i know if (?:this|a) website is dangerous|how can i (?:check|scan) (?:a|this) (?:website|link)(?: for threats)?|how do i check if a link is safe)',
    'scam': r'(?:how can i (?:check|scan) a suspicious (?:email|message)|how do i check for scams|can simo check suspicious emails)',
    'qr': r'(?:how can i scan a qr code|can you check a qr code|how do i check a suspicious qr code)',
    'privacy': r'(?:does simo (?:save|store|track) my browsing history|does simo security track my browsing history)',
    'browser': r'(?:does simo block dangerous websites automatically|is automatic website protection enabled)',
    'email': r'(?:does simo automatically scan my emails|can simo protect my inbox)',
    'vpn': r'(?:does simo offer a vpn|is my vpn on|can i use simo vpn)',
    'family': r'(?:can (?:you|simo(?: security)?) protect my (?:kids|children) online|does simo offer parental controls)',
    'antivirus': r'(?:does simo(?: security)? offer antivirus(?: protection)?|can simo remove viruses|can simo scan my computer for viruses)',
    'identity': r'(?:does simo offer identity protection|can simo monitor data breaches)',
    'activity': r'(?:show me my security dashboard|open (?:my |the )?simo security dashboard|where is my security dashboard|show me my security activity)',
    'health': r'(?:is scheduled security monitoring enabled|when does simo check provider health)',
    'alerts': r'(?:will simo email me security alerts|are my security notification emails enabled)',
}


def classify(message):
    if not isinstance(message, str) or len(message)>240:
        return None
    text = ' '.join(message.lower().strip().split()).rstrip('?.!').strip()
    # RC17G: explicit natural-language variants, still full-message scoped.
    for topic, pattern in {
        'overview': r'what security features does simo(?: security(?: suite)?)? (?:currently )?(?:offer|provide|have)(?: right now)?',
        'intel_auto': r'does simo(?: security)? (?:automatically update (?:its )?threat intelligence|update (?:its )?threat intelligence automatically)(?: (?:24/7|around the clock))?',
        'intel_fresh': r'are simo(?: security)? threat lists (?:up to date|current|fresh)(?: right now)?',
        'browser': r'am i (?:currently )?protected (?:from|against) (?:malicious|dangerous|unsafe) websites while browsing(?: with simo)?',
        'vpn_antivirus': r'does simo(?: security)? (?:currently )?(?:offer|have|provide) (?:a )?vpn and antivirus(?: protection)?',
    }.items():
        if re.fullmatch(pattern, text):
            return topic
    for patterns in (PATTERNS, ALIASES):
        for topic, pattern in patterns.items():
            if re.fullmatch(pattern, text):
                return topic
    return None


def provider_evidence(path):
    try:
        p=Path(path)
        if not p.is_absolute() or not p.is_file():
            return 'No provider outcome available.'
        with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=1) as db:
            row=db.execute('SELECT kind, stamp FROM security_provider_rc7 ORDER BY stamp DESC LIMIT 1').fetchone()
        if row and row[0] in ('success','failure'):
            # Do not expose arbitrary DB text; only parsed timestamps.
            from datetime import datetime
            stamp=datetime.fromisoformat(row[1]).isoformat(timespec='seconds')
            return 'Last recorded provider outcome: '+row[0]+' at '+stamp+'. This is historical evidence, not a continuous availability check.'
    except Exception:
        pass
    return 'No provider outcome available.'


def answer(topic, owner, preview_enabled, live, probe, alert_state='disabled', evidence=''):
    if topic in ('intel', 'intel_auto', 'intel_fresh'):
        from simo_security_intel_awareness import describe
        detail = describe(owner, preview_enabled)
        if topic == 'intel_auto':
            return 'I cannot confirm that automatic updates are running 24/7. ' + detail
        if topic == 'intel_fresh':
            return 'I cannot establish current threat-list freshness from this chat alone. ' + detail
        return detail
    if not owner or not preview_enabled:
        return ('Simo Security Suite is in private development. Its owner-only preview is not available to this session. '
                'I cannot confirm protection on your device. Automatic browser and inbox protection, VPN, Family Shield and antivirus are not active public services.')
    prefix='In the private Simo Security preview, '
    reputation=('live reputation lookup is configured (individual checks require consent)' if live else 'reputation lookup is in demo mode; simulated results are not real protection')
    if topic=='overview':
        return (prefix+'manual link, scam message and QR checks are available; '+reputation+'. Saved activity totals and the owner control center are available. '
                'Scheduled health checks are '+('enabled' if probe else 'disabled')+'. '+REGISTRY['browser']+' '+REGISTRY['email']+' VPN, Family Shield, identity protection and antivirus are planned, not active. Open [Security preview](/simo-security-preview).')
    if topic=='status':
        return prefix+reputation+'. '+REGISTRY['browser']+' '+REGISTRY['email']+' VPN, Family Shield, identity protection and antivirus are not active. '+evidence
    if topic=='vpn_antivirus':
        return REGISTRY['vpn']+' '+REGISTRY['antivirus']
    if topic=='alerts':
        state={'disabled':'disabled','incomplete':'incomplete','configured':'configured; actual inbox delivery is not established'}.get(alert_state,'unavailable')
        return 'Owner email alert configuration is '+state+'. This does not scan inboxes. Configure sending credentials privately on the server and use the owner test email button. Never share passwords in chat.'
    if topic=='health':
        return 'Scheduled provider health checks are '+('enabled' if probe else 'disabled')+'. When enabled, at most one attempt per rolling 24 hours shares the existing allowance and pauses at 80% usage. '+evidence
    if topic=='activity':
        return 'Open [Security preview](/simo-security-preview) and choose Today, This month or Lifetime since RC6 under Security activity. Counts are completed manual checks, not unique threats or automatic blocks. I have not retrieved your individual activity totals in this chat.'
    if topic=='link':
        return REGISTRY[topic]+' Current mode: '+reputation+'. [Security preview](/simo-security-preview).'
    if topic in REGISTRY:
        return REGISTRY[topic]+' [Security preview](/simo-security-preview).'
    return None


def present(topic, reply, host):
    # Do not reflect arbitrary Host headers into links. Only known Simo origins.
    origins = {'127.0.0.1:5000':'http://127.0.0.1:5000',
               'localhost:5000':'http://localhost:5000',
               'simonchat.ai':'https://simonchat.ai',
               'www.simonchat.ai':'https://www.simonchat.ai'}
    origin = origins.get(host.lower()) if isinstance(host,str) else None
    reply = reply.replace('Open [Security preview](/simo-security-preview).','').replace('[Security preview](/simo-security-preview).','').strip()
    if topic == 'overview':
        reply = reply.replace(' Saved activity', '\n\nSaved activity').replace(' Automatic browser', '\n\nAutomatic browser').replace(' VPN, Family', '\n\nVPN, Family')
    elif topic == 'status':
        reply = reply.replace(' Automatic browser', '\n\nAutomatic browser').replace(' Automatic inbox', '\n\nAutomatic inbox').replace(' Last recorded', '\n\nLast recorded')
    elif topic == 'link':
        reply = ('Here is how to check a link in Simo Security:\n\n'
                 '1. Paste a public HTTP(S) link into Link warning signs without opening it. Remove credentials, query strings and fragments first.\n'
                 '2. Click Check link for local warning signs.\n'
                 '3. Review the link, tick consent and click Check reputation of link above for a provider lookup.\n\n'
                 'A no-match result does not prove safety. ' + reply.split('Current mode: ',1)[-1])
    elif topic == 'scam':
        reply = ('You can manually check suspicious email or message text. Automatic inbox protection is not active.\n\n'
                 '1. Remove personal details and passwords.\n'
                 '2. Paste the text into Scam message warning signs.\n'
                 '3. Click Check message.\n\n'
                 'Local patterns flag unusual payments, urgency, sensitive information and account threats. They can miss scams or produce false positives.')
    elif topic == 'activity':
        reply = ('In the Security preview, choose Today, This month or Lifetime since RC6 under Security activity.\n\n'
                 'Counts are completed manual checks, not unique threats or automatic blocks. I have not retrieved your individual activity totals in this chat.')
    if topic in ('overview','status','link','scam','qr','privacy','browser','email','vpn','family','antivirus','identity','activity','health','alerts'):
        reply += '\n\nOpen Security preview:\n' + (origin+'/simo-security-preview' if origin else '/simo-security-preview')
    return reply


def development_device_awareness(topic):
    # Fixed release capability descriptions, not remote device telemetry.
    descriptions = {
        'browser': ('The private browser candidate checks domain roots against local threat lists and can request bounded provider confirmation when explicitly enabled. '
                    'Confirmed root rules can protect subsequent navigations; limited path warnings are advisory. First-visit blocking and comprehensive full-URL protection are not provided. '
                    'The local extension panel and dashboard show companion status and rule evidence.'),
        'family': ('Family Shield has adult-managed domain policies, time-limited device credentials, renewal and policy synchronization in private development. '
                   'The extension compares expected and installed rules and reports stale sync or mismatches. Guardian review is required for invalid enrollment. Rule consistency does not prove navigation enforcement.'),
        'vpn': ('The private VPN candidate includes a WireGuard Linux gateway pilot, provisioning and subscription entitlement checks. '
                'Live gateway deployment, authorized connectivity and leak verification remain pending. A provisioned configuration is not proof of a VPN connection.'),
        'antivirus': ('The private Windows Security Center integrates Microsoft Defender status, signature updates and consent-based quick scans. '
                      'This is a Microsoft Defender integration, not an independent Simo antivirus engine. Device status and scan results must be checked locally on an authorized device.'),
        'identity': ('The private local password exposure checker can send a five-character password hash prefix to Have I Been Pwned only with explicit consent. '
                     'The provider receives the network IP address; no password or result is saved by the checker. Never submit a password in chat. '
                     'A no-match is not proof of safety. Continuous identity or breach monitoring is not active.'),
        'activity': ('The local device dashboard distinguishes domain checks, possible matches, installed confirmed root rules and observed rule matches. '
                     'These are not unique attacks prevented and are separate from server manual activity. No device counters are retrieved by this chat.'),
    }
    groups = ('browser', 'family', 'vpn', 'antivirus', 'identity') if topic in ('overview', 'status') else ('vpn', 'antivirus') if topic == 'vpn_antivirus' else (topic,)
    details = [descriptions[key] for key in groups if key in descriptions]
    if not details:
        return ''
    return '\n\n'.join(details + ['These are private development capabilities, not active public services. This chat cannot verify your device protection or read local device status.'])


def wrap_chat(original, request, jsonify, enabled, current_email, verified_owner, mode, probe_enabled, alert_configuration):
    """Preserve original handler for everything except explicit text-only help."""
    from functools import wraps
    @wraps(original)
    def handler(*args, **kwargs):
        if request.method != 'POST' or request.content_length is None or request.content_length>8192 or not request.is_json:
            return original(*args, **kwargs)
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or any(data.get(k) for k in ('image_url','has_image','image_filename','attachment','attachments','file','files','image','image_data')):
            return original(*args, **kwargs)
        if any(str(data.get(k) or '').strip().lower() not in ('','chat') for k in ('simo_mode','lane','mode')):
            return original(*args, **kwargs)
        topic=classify(data.get('message'))
        if not topic:
            return original(*args, **kwargs)
        try:
            owner=bool(verified_owner(current_email()))
            active=bool(enabled()) if owner else False
            live=active and mode()=='live'
            probe=active and probe_enabled()
            state=alert_configuration()[0] if active and topic=='alerts' else 'disabled'
            evidence=provider_evidence(os.getenv('SIMO_SECURITY_LEDGER_PATH','')) if active and topic in ('status','health') else ''
            reply=answer(topic,owner,active,live,probe,state,evidence)
            if owner and active and reply:
                reply=present(topic, reply, request.host)
                if topic in ('overview', 'status'):
                    from simo_security_intel_awareness import describe
                    reply += '\n\n' + describe(owner, active)
                if topic in ('overview', 'status', 'browser', 'family', 'activity', 'vpn', 'antivirus', 'identity', 'vpn_antivirus'):
                    reply += '\n\n' + development_device_awareness(topic)
        except Exception:
            reply='I cannot verify Simo Security status right now. Do not assume automatic protection is active.'
        response=jsonify({'ok':True,'reply':reply})
        response.headers['Cache-Control']='no-store'
        return response
    return handler
