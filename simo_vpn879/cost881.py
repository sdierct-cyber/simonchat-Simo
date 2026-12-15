"""Read-only DigitalOcean cost floor. Never grants bandwidth or refreshes evidence."""
import datetime as dt
import logging, urllib.error
import json, os, re, threading, time, urllib.request
from decimal import Decimal, ROUND_CEILING

URL = 'https://api.digitalocean.com/v2/customers/my/balance'
_lock = threading.Lock()
_cache = None

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise CostHold('redirect_blocked')

def fetch():
    key = os.getenv('SIMO_DO_BALANCE_TOKEN881','')
    if not key or not key.isprintable() or key.strip() != key:
        raise CostHold('missing_token')
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(URL, headers={'Authorization':'Bearer '+key})
    with client.open(req, timeout=5) as r:
        if r.status != 200 or r.geturl()!=URL or r.headers.get_content_type()!='application/json':
            raise CostHold('invalid_provider_response')
        data = r.read(32769)
        if len(data)>32768:
            raise CostHold('oversized_response')
        from .gateway_publish877 import unique_object
        try:
            parsed = json.loads(data, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError):
            raise CostHold('invalid_provider_json') from None
        if not isinstance(parsed, dict):
            raise CostHold('unexpected_provider_payload')
        return parsed

class CostHold(ValueError):
    pass

def _date(data):
    try:
        return dt.datetime.fromisoformat(data['generated_at'])
    except (ValueError, TypeError, KeyError):
        raise CostHold('invalid_timestamp') from None

def usage(data, now):
    stamp = _date(data)
    current = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    if stamp.utcoffset()!=dt.timedelta(0):
        raise CostHold('non_utc_timestamp')
    if stamp > current:
        raise CostHold('future_timestamp')
    if (stamp.year,stamp.month)!=(current.year,current.month):
        raise CostHold('prior_billing_month')
    if current-stamp > dt.timedelta(hours=24):
        raise CostHold('billing_data_over_24h_old')
    raw = data.get('month_to_date_usage')
    if not isinstance(raw,str) or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,12})?',raw):
        raise CostHold('invalid_usage_format')
    return int((Decimal(raw)*100).to_integral_value(rounding=ROUND_CEILING))

def _reason(exc):
    if isinstance(exc, CostHold):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return 'provider_http_%d' % exc.code
    if isinstance(exc, (OSError, urllib.error.URLError)):
        return 'provider_connection'
    return 'invalid_configuration_or_response'

_last = None
_state_lock = threading.Lock()

def _transition(state):
    global _last
    with _state_lock:
        if state != _last:
            logger = logging.getLogger(__name__)
            if state == 'current':
                logger.info("VPN billing validation current")
            else:
                logger.warning("VPN billing hold %s", state)
            _last = state

def cost_observation(config, anchor, now, reader=fetch):
    try:
        result = _observe(config, anchor, now, reader)
    except Exception as exc:
        _transition(_reason(exc))
        raise
    _transition('current')
    return result

def _observe(config, anchor, now, reader):
    global _cache
    fixed = config['fixed_cents']
    if type(fixed) is not int or fixed < 4000:
        raise CostHold('policy_below_provisional_floor')
    # Explicit monthly upper bound for everything except DigitalOcean in fixed costs.
    bound = os.getenv('SIMO_NON_DO_FIXED_UPPER_CENTS881','')
    if not re.fullmatch('[1-9][0-9]{0,11}',bound):
        raise CostHold('missing_non-do_bound')
    minimum = anchor.get('observed_at', 0) if 'SIMO_VPN_MONTH882' in os.environ else 0
    if type(minimum) is not int or not 0 <= minimum <= now:
        raise CostHold('invalid_review_time')
    with _lock:
        if _cache and 0 <= now-_cache[0] < 900:
            try:
                cents = usage(_cache[1], now)
                # Renew before an otherwise valid cache entry would expire
                # during a 120-second quota or predate a new monthly review.
                if _date(_cache[1]).timestamp() < max(minimum, now - 86400 + 120):
                    _cache = None
            except ValueError:
                _cache = None
        else:
            _cache = None
        if _cache is None:
            data = reader()
            cents = usage(data,now)
            generated = _date(data).timestamp()
            if generated < minimum:
                raise CostHold('billing_before_monthly_review')
            if generated < now - 86400 + 120:
                raise CostHold('billing_expires_during_quota')
            _cache = now,data
        stamp = int(dt.datetime.fromisoformat(_cache[1]['generated_at']).timestamp())
    return max(fixed,anchor['fixed_cents'],int(bound)+cents), stamp

def reconcile(config, anchor, now, reader=fetch):
    return cost_observation(config, anchor, now, reader)[0]

def main():
    from .activation880 import policy, owner_status
    try:
        status = owner_status()
    except Exception:
        status = dict(local_status_unavailable=True, customer_traffic_verified=False)
    status['monthly_policy_present'] = 'SIMO_VPN_MONTH882' in os.environ
    status['startup_requested'] = os.getenv('SIMO_VPN_STARTUP_INCLUDED889') == 'true'
    status['plan_credential_present'] = bool(os.getenv('SIMO_DO_MONITOR_TOKEN883'))
    if status.get('monthly_limits_valid'):
        status['included_after_usage_and_reserve_bytes'] = max(
            0, status['included_lower_bytes'] - status['used_upper_bytes'] - 200 * (1 << 30))
    try:
        c = policy(os.environ['SIMO_VPN_POLICY880'])
        status['fixed_cents'] = c['fixed_cents']
        status['exact_40'] = c['fixed_cents']==4000
        anchor = dict(fixed_cents=status.get('monthly_fixed_cents',0),
                      observed_at=status.get('limits_observed_at',0))
        floor, billed = cost_observation(c, anchor, int(time.time()))
        status.update(policy_and_usage_floor_cents=floor, billing_observed_at=billed)
        if 'SIMO_VPN_MONTH882' in os.environ:
            status['monthly_cost_evidence_current'] = bool(
                status.get('monthly_limits_valid') and billed >= status['limits_observed_at']
                and floor <= c['fixed_cents'])
        status['cost_check'] = 'over_budget' if status['policy_and_usage_floor_cents'] > c['fixed_cents'] else 'within_provisional_limit'
    except Exception as exc:
        status['cost_check']='hold'
        status['cost_hold_reason']=_reason(exc)
    reasons = []
    for key, label in [('meter_current','meter'), ('restricted_stripe_key_present','stripe_read_key'),
                       ('roster_entries','enrollment'), ('policy_requested','paid_policy')]:
        if not status.get(key):
            reasons.append(label)
    if status['monthly_policy_present']:
        if not status.get('monthly_limits_valid'):
            reasons.append('monthly_limits')
        if status['startup_requested'] and not status['plan_credential_present']:
            reasons.append('startup_plan_credential')
    elif not status.get('provider_anchor_current'):
        reasons.append('monthly_limits_or_recent_anchor')
    if status['cost_check'] != 'within_provisional_limit':
        reasons.append(status.get('cost_hold_reason',status['cost_check']))
    status['observed_blockers'] = reasons
    print(json.dumps(status,sort_keys=True))

if __name__ == '__main__':
    main()

