"""Retain authenticated month-boundary reports for later reconciliation.

Observation only: the meter wire format has no explicit gateway continuity
attestation or authoritative team usage upper bound. Never issue an anchor,
change a policy, refresh financial evidence or authorize customer traffic.
"""
import datetime as dt
import json
import os
import time
from pathlib import Path

from .simo_meter_common878 import meter_payload, month_start

MAX_CROSSING_SECONDS = 180
FILE = 'meter-boundary886.json'


def boundary(previous, current, now):
    """Called only inside the existing authenticated receiver lock."""
    meter_payload(current, now)
    meter_payload(previous, previous['last_seen'])
    start = month_start(now)
    prior_month = dt.datetime.fromtimestamp(start-1, dt.timezone.utc).strftime('%Y-%m')
    if (previous['month'] != prior_month or
            not 0 < start-previous['last_seen'] <= MAX_CROSSING_SECONDS or
            not 0 <= current['first_seen']-start <= MAX_CROSSING_SECONDS or
            not 0 < current['first_seen']-previous['last_seen'] <= MAX_CROSSING_SECONDS):
        raise ValueError('Incomplete month boundary')
    return {'month': current['month'], 'prior_month': prior_month,
            'previous_last_seen': previous['last_seen'],
            'first_seen': current['first_seen'], 'received_at': now,
            'previous_eth_out': previous['eth_out'],
            'first_report_eth_out': current['eth_out'],
            'boundary_reports_consistent': True}


def record(state, previous, current, now, *, write):
    """Write before replacing meter878.json, under the same lock.

    A failed or missing receipt is never interpreted as financial evidence.
    No changes to existing meter acceptance for unavailable boundary evidence.
    """
    if previous['month'] == current['month']:
        return False
    try:
        value = boundary(previous, current, now)
    except (ValueError, KeyError, TypeError, OverflowError, OSError):
        return False
    write(state / FILE, json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii'))
    return True


def status(state, now, *, load):
    result = {'boundary_reports_consistent': False,
              'financial_authorization_complete': False,
              'verified_team_usage_upper_bound': False,
              'gateway_continuity_independently_verified': False,
              'paid_policy_requested': os.getenv('SIMO_VPN_PAID880') == 'true'}
    try:
        meter = meter_payload(load(state / 'meter878.json'), now)
        result.update(meter_current=True, month=meter['month'])
    except Exception:
        result['meter_current'] = False
        return result
    try:
        a = load(state / FILE)
        start = month_start(now)
        prior = dt.datetime.fromtimestamp(start-1, dt.timezone.utc).strftime('%Y-%m')
        if (set(a) != {'month','prior_month','previous_last_seen','first_seen','received_at',
                        'previous_eth_out','first_report_eth_out','boundary_reports_consistent'} or
            a['month'] != meter['month'] or a['prior_month'] != prior or
            a['boundary_reports_consistent'] is not True or
            any(type(a[k]) is not int or a[k] < 0 for k in ('previous_last_seen','first_seen','received_at','previous_eth_out','first_report_eth_out')) or
            a['first_seen'] != meter['first_seen'] or
            not 0 < start-a['previous_last_seen'] <= MAX_CROSSING_SECONDS or
            not 0 <= a['first_seen']-start <= MAX_CROSSING_SECONDS or
            not 0 < a['first_seen']-a['previous_last_seen'] <= MAX_CROSSING_SECONDS or
            not a['first_seen'] <= a['received_at'] <= now or
            a['first_report_eth_out'] > meter['eth_out']):
            raise ValueError('Unusable receipt')
        result.update(boundary_reports_consistent=True,
                      previous_last_seen=a['previous_last_seen'], first_seen=a['first_seen'])
    except Exception:
        pass
    return result


def main():
    from .simo_reconcile878 import load
    root = Path(os.environ['SIMO_VPN_STATE879'])
    print(json.dumps(status(root, int(time.time()), load=load), sort_keys=True))


if __name__ == '__main__':
    main()
