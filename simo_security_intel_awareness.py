"""RC17E: truthful, owner-scoped intelligence help; no network or activation."""
import os
from simo_security_intel_monitor import report
from simo_security_intel import TYPES

LIMIT = (' Threat-list updates alone do not establish automatic browser or device protection. '
         'A prefix match is not a confirmed threat, and a no-match is not proof of safety.')


def describe(owner, preview_enabled, *, reader=report):
    if not owner or not preview_enabled:
        return ('Automated threat intelligence is in private development. '
                'I cannot verify protection on your device.' + LIMIT)
    if not all(os.getenv(k) == 'true' for k in (
            'SIMO_SECURITY_INTEL_SCHEDULER_ENABLED', 'SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED')):
        return 'Automated threat intelligence updates are disabled.' + LIMIT
    if not os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY'):
        return 'Threat intelligence updates are not ready: provider configuration is incomplete.' + LIMIT
    path = os.getenv('SIMO_SECURITY_INTEL_DB_PATH', '')
    if not path:
        return 'Threat intelligence database is not configured.' + LIMIT
    try:
        state = reader(path)
        if state['configuration'] != 'configured' or state['database'] != 'available':
            return 'Threat intelligence status is unavailable or not configured.' + LIMIT
        lists = state['lists']
        if any(lists.get(k, {}).get('review_required') for k in TYPES):
            detail = 'An update requires owner review.'
        elif state['daily'] >= state['daily_limit'] or state['monthly'] >= state['monthly_limit']:
            detail = 'The scheduled update allowance is exhausted.'
        elif all(lists.get(k, {}).get('state') == 'not_due' for k in TYPES):
            detail = ('All configured lists report that their next update is not yet due. '
                      'This is stored scheduling evidence, not proof of live provider availability or list provenance.')
        else:
            detail = 'One or more required threat lists are missing, due, or have unverified freshness.'
        health = state.get('worker_health', {}).get('state')
        evidence = ('Recent worker heartbeat recorded; current operation is not proven. '
                    if health == 'recent' else '')
        return ('Threat intelligence updates are configured, but scheduler operation is not verified. '
                + evidence + detail + LIMIT)
    except Exception:
        return 'I cannot verify threat intelligence status right now.' + LIMIT
