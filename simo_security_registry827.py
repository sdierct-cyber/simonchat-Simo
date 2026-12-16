"""Shared customer capability registry; no device or provider calls, no secrets.
Only server-created context dictionaries are accepted by the integration.
Never infer device protection from payment or enrollment eligibility.
"""
from types import MappingProxyType

FEATURES = MappingProxyType({
 'manual': ('Manual scam and link checks', 'Available', 'Browser-local warning signs and QR decoding; not proof of safety or automatic blocking.'),
 'browser': ('Automatic browser warnings', 'Unavailable or not configured', 'Pairing availability is not evidence that a browser is connected. Check the device panel for actual warnings and blocks.'),
 'family': ('Family Shield', 'Public protection not activated', 'Guardian and policy development exists; child-device enforcement has not been verified for customers.'),
 'identity': ('Identity protection', 'Public monitoring not activated', 'The Security Center links to the free external Have I Been Pwned password exposure checker. SIMO does not collect passwords or receive check results. Never share passwords in chat. No live customer monitoring or comprehensive dark web coverage is established.'),
 'vpn': ('VPN', 'Public VPN not activated', 'WireGuard enrollment development exists. No verified customer tunnel or leak protection is established.'),
 'antivirus': ('Antivirus', 'Public antivirus not activated', 'Windows Defender integration is a development candidate, not an independent antivirus engine. No verified customer scanning or quarantine service.'),
})

# These are existing implementation ceilings, not purchased plan allowances.
PILOT_LIMITS = MappingProxyType({
 'browser': 'One paired browser credential per account; valid for seven days. A new credential replaces the old one.',
 'family': 'Sandbox only: up to eight enrolled device records per family; not proof of eight protected devices.',
 'identity': 'Operator-approved pilot only: one verified account email; no comprehensive dark-web coverage.',
 'vpn': 'Operator-approved pilot: one device per account, 20-device gateway ceiling. No public internet exit verified.',
 'antivirus': 'Windows local companion pilot; no approved commercial device allowance.',
})


def identity_summary(evidence):
    # Only accept the authenticated server-side status adapter, never a client payload.
    # Return fixed strings, not raw provider data, identifiers, or arbitrary text.
    if not isinstance(evidence,dict):return None
    state=evidence.get('state')
    if evidence.get('setup_available') is True:
        if state=='not_enrolled':return ('Private pilot — not enrolled','Customer consent has not been recorded. Open the Security Center to manage eligible pilot access.')
        if state=='unavailable':return ('Private pilot — unavailable','Current monitoring or eligibility could not be verified. Open the Security Center to manage consent.')
    if state in ('exposed','no_public_match'):
        count=evidence.get('count')
        if type(count) is not int or not 0<=count<=10000 or (state=='exposed')!=(count>0):return None
        if state=='exposed':return ('Private pilot — breach records found', f'Last authorized check found {count} known public email breach records. This is not comprehensive dark-web monitoring.')
        return ('Private pilot — no known public match', 'Last authorized check found no known public email breach match. This does not prove safety.')
    if state=='stale':return ('Private pilot — result stale','No current monitoring result; do not assume protection is active.')
    if state=='not_checked':return ('Private pilot — no completed check','No current monitoring result; do not assume protection is active.')
    return None


def snapshot(auto, billing, identity=None):
    rows=[]
    for key,(title,state,detail) in FEATURES.items():
        if key=='browser' and auto.get('auto781_enabled') is True:
            state='Pairing available — device unverified'
            contact=auto.get('auto781_contact_state')
            if contact=='recent_contact':
                state='Recent authenticated browser contact — protection unverified'
                detail='The paired credential recently contacted Simo and the threat lists were current at that check. This does not verify that navigation was blocked.'
            elif contact=='contact_lists_unverified':
                state='Recent browser contact — list freshness unverified'
            elif contact=='paired_unverified':
                state='Paired credential — no recent contact verified'
            elif contact=='unpaired':
                state='No active paired browser credential'
        if key=='identity':
            verified=identity_summary(identity)
            if verified is not None:state,detail=verified
        rows.append(dict(key=key,title=title,state=state,detail=detail,limit=PILOT_LIMITS.get(key,'')))
    if billing.get('billing816_owner') is True:
        access='Owner pilot — no subscription charge'
    elif billing.get('billing816_enabled') is True:
        mode='Sandbox test (no real charges)' if billing.get('billing816_sandbox') is True else 'Live billing mode' if billing.get('billing816_sandbox') is False else 'Billing mode unverified'
        access=mode + (' — paid access verified' if billing.get('billing816_active') is True else ' — paid access not verified')
    else:access='Subscription access unavailable or not verified'
    return dict(access=access,features=rows,limits_note='Pilot ceilings are not commercial subscription allowances. Device enrollment is not proof of enforcement.',device='No device protection verified by this server summary. See the actual device panel for evidence.')

def answer(topic,auto,billing,identity=None):
    data=snapshot(auto,billing,identity)
    keys={'overview':tuple(FEATURES),'status':tuple(FEATURES),'browser':('browser',),'family':('family',),'identity':('identity',),'vpn':('vpn',),'antivirus':('antivirus',),'vpn_antivirus':('vpn','antivirus'),'limits':tuple(PILOT_LIMITS)}.get(topic)
    if keys is None:return None
    lines=[f"{r['title']}: {r['state']}. {r['detail']}" for r in data['features'] if r['key'] in keys]
    if topic=='limits':lines=[f"{r['title']}: {r['limit']}" for r in data['features'] if r['limit']]+[data['limits_note']]
    if topic in ('overview','status'):lines.insert(0,data['access']+'.')
    return '\n'.join(lines+[data['device']])

def model_guidance():
    return ('\n\nFor factual questions about Simo Security (not fictional or creative tasks): never infer active protection from payment, account status, configuration, or a development feature. '
      'Public Family Shield, identity monitoring, VPN, and antivirus activation are not established. Windows Defender integration is not an independent antivirus. '
      'Manual browser-local warning checks are advisory, not proof of safety. Optional paired browser warnings and confirmed repeat-navigation rules require actual device evidence. '
      'The Security Center provides a free external Have I Been Pwned password exposure checker at https://haveibeenpwned.com/Passwords. This is a manual check, not automatic monitoring. SIMO does not collect passwords or receive results from this checker; never ask users to share passwords in chat. A missing match is not proof of safety. '
      'The authenticated Security Center may show private pilot breach-check results; do not infer those results or send private status to the general model. '
      'Pilot ceilings are one paired browser credential, eight sandbox family device records, one VPN device per account and a 20-device gateway ceiling; these are not public plan allowances. '
      'No live threat counts, scan results, device counts, dark web coverage or subscription benefits may be invented. For account-specific status direct the user to /simo-security if signed in; '
      'do not claim access to device status, private owner alerts or account information. Distinguish warnings from observed blocks. This is product guidance, not a change of user request.')


def classify_limits(message):
    if not isinstance(message,str) or len(message)>240:return None
    normalized=' '.join(message.lower().strip().split()).rstrip('?.!').strip()
    return 'limits' if normalized in (
        'how many devices does simo security support',
        'how many devices can i protect with simo security',
        'what are the simo security device limits',
        'how many devices are included in simo security',
        'how many devices can i use with simo security',
        'what are my simo security device limits',
        'how many devices does simo security plus support',
    ) else None
