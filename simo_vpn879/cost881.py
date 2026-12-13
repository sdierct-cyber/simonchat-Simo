"""Read-only DigitalOcean cost floor. Never grants bandwidth or refreshes evidence."""
import datetime as dt
import json, os, re, threading, time, urllib.request
from decimal import Decimal, ROUND_CEILING

URL = 'https://api.digitalocean.com/v2/customers/my/balance'
_lock = threading.Lock()
_cache = None

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Redirect blocked')

def fetch():
    key = os.environ['SIMO_DO_BALANCE_TOKEN881']
    if not key or not key.isprintable() or key.strip() != key:
        raise ValueError('Missing token')
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(URL, headers={'Authorization':'Bearer '+key})
    with client.open(req, timeout=5) as r:
        if r.status != 200 or r.geturl()!=URL or r.headers.get_content_type()!='application/json':
            raise ValueError('Invalid provider response')
        data = r.read(32769)
        if len(data)>32768:
            raise ValueError('Oversized response')
        from .gateway_publish877 import unique_object
        return json.loads(data, object_pairs_hook=unique_object)

def usage(data, now):
    stamp = dt.datetime.fromisoformat(data['generated_at'])
    current = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    if (stamp.utcoffset()!=dt.timedelta(0) or
        (stamp.year,stamp.month)!=(current.year,current.month) or
        not 0 <= now-stamp.timestamp() <= 86400):
        raise ValueError('Stale or invalid provider date')
    raw = data['month_to_date_usage']
    if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,12})?',raw):
        raise ValueError('Invalid usage')
    return int((Decimal(raw)*100).to_integral_value(rounding=ROUND_CEILING))

def cost_observation(config, anchor, now, reader=fetch):
    global _cache
    fixed = config['fixed_cents']
    if type(fixed) is not int or fixed < 4000:
        raise ValueError('Policy below provisional floor')
    # Explicit monthly upper bound for everything except DigitalOcean in fixed costs.
    bound = os.environ['SIMO_NON_DO_FIXED_UPPER_CENTS881']
    if not re.fullmatch('[1-9][0-9]{0,11}',bound):
        raise ValueError('Missing non-DO bound')
    with _lock:
        if _cache and 0 <= now-_cache[0] < 900:
            try:
                cents = usage(_cache[1], now)
            except ValueError:
                _cache = None
        else:
            _cache = None
        if _cache is None:
            data = reader()
            cents = usage(data,now)
            _cache = now,data
        stamp = int(dt.datetime.fromisoformat(_cache[1]['generated_at']).timestamp())
    return max(fixed,anchor['fixed_cents'],int(bound)+cents), stamp

def reconcile(config, anchor, now, reader=fetch):
    return cost_observation(config, anchor, now, reader)[0]

def main():
    from .activation880 import policy, owner_status
    status = owner_status()
    try:
        c = policy(os.environ['SIMO_VPN_POLICY880'])
        status['fixed_cents'] = c['fixed_cents']
        status['exact_40'] = c['fixed_cents']==4000
        floor, billed = cost_observation(c, {'fixed_cents':status.get('monthly_fixed_cents',0)}, int(time.time()))
        status.update(policy_and_usage_floor_cents=floor, billing_observed_at=billed)
        if 'SIMO_VPN_MONTH882' in os.environ:
            status['monthly_cost_evidence_current'] = bool(
                status.get('monthly_limits_valid') and billed >= status['limits_observed_at']
                and floor <= c['fixed_cents'])
        status['cost_check'] = 'over_budget' if status['policy_and_usage_floor_cents'] > c['fixed_cents'] else 'within_provisional_limit'
    except Exception:
        status['cost_check']='hold'
    print(json.dumps(status,sort_keys=True))

if __name__ == '__main__':
    main()
