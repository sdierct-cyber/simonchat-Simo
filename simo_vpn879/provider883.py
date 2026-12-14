"""Read-only, fail-closed plan guard for the existing reviewed monthly policy.

The calculated accrual is a planning estimate, never an authoritative provider
usage record. It can only REDUCE an already reviewed allowance. No automatic
activation, provider writes, new spend, or invented usage upper bounds.
"""
import datetime as dt
import json
import os
import ssl
import threading
import time
import urllib.request
from decimal import Decimal

URL = 'https://api.digitalocean.com/v2/droplets?per_page=200'
TOKEN = 'SIMO_DO_MONITOR_TOKEN883'
PLAN = 's-1vcpu-1gb'
PLAN_CENTS = 600
# Treat the API's 1 TB as decimal bytes; deliberately below 1 TiB.
TRANSFER_BYTES = 10**12
ACCRUAL_SECONDS = 28 * 86400
CACHE_SECONDS = 120
MAX_RESPONSE = 262144
_lock = threading.Lock()
_cache = None


def require(condition):
    if not condition:
        raise ValueError('Incomplete provider plan evidence')


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Provider redirect rejected')


def fetch():
    key = os.environ[TOKEN]
    require(bool(key) and key.isascii() and key.isprintable() and key.strip() == key)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    request = urllib.request.Request(URL, headers={'Authorization': 'Bearer ' + key,
        'Accept': 'application/json'})
    with client.open(request, timeout=5) as response:
        require(response.status == 200 and response.geturl() == URL and
                response.headers.get_content_type() == 'application/json')
        body = response.read(MAX_RESPONSE + 1)
        require(0 < len(body) <= MAX_RESPONSE)
        return json.loads(body, object_pairs_hook=unique, parse_float=Decimal)


def validated_plan(data, now):
    """Require exactly the currently reviewed single $6 plan. Reject drift."""
    require(type(now) is int and now > 0 and type(data) is dict)
    rows = data['droplets']
    total = data['meta']['total']
    require(type(total) is int and total == 1 and type(rows) is list and len(rows) == 1)
    links = data.get('links', {})
    require(type(links) is dict and not links.get('pages', {}).get('next'))
    row = rows[0]
    require(type(row['id']) is int and row['id'] > 0 and row['status'] == 'active')
    size = row['size']
    require(row['size_slug'] == size['slug'] == PLAN)
    require(type(size['price_monthly']) in (int, Decimal) and size['price_monthly'] == 6)
    require(type(size['transfer']) in (int, Decimal) and size['transfer'] == 1)
    created = dt.datetime.fromisoformat(row['created_at'].replace('Z', '+00:00'))
    require(created.utcoffset() == dt.timedelta(0))
    created_at = int(created.timestamp())
    require(0 < created_at <= now)
    return {'id': row['id'], 'created_at': created_at, 'plan_cents': PLAN_CENTS}


def month_start(now):
    value = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    return int(value.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())


def estimate(plan, observed_at):
    """Planning ceiling only; assumes current plan throughout its lifetime.
    Round elapsed time DOWN and do not project future allowance or carry it over.
    """
    elapsed = max(0, observed_at - max(month_start(observed_at), plan['created_at']))
    elapsed = min(ACCRUAL_SECONDS, elapsed // 60 * 60)
    return TRANSFER_BYTES * elapsed // ACCRUAL_SECONDS


def observe(now, *, reader=fetch, clock=time.time):
    """Short-lived observation; failed refresh cannot reuse stale evidence."""
    global _cache
    with _lock:
        if _cache is not None:
            stamp, plan = _cache
            if 0 <= now - stamp <= CACHE_SECONDS and month_start(stamp) == month_start(now):
                return dict(plan, observed_at=stamp, estimated_accrued_bytes=estimate(plan, stamp))
        _cache = None
        data = reader()
        stamp = int(clock())
        require(0 <= stamp - now <= 15 and month_start(stamp) == month_start(now))
        plan = validated_plan(data, stamp)
        _cache = (stamp, plan)
        return dict(plan, observed_at=stamp, estimated_accrued_bytes=estimate(plan, stamp))


def restrict(reviewed, now, *, observer=observe):
    """Only narrow Step 882 evidence. Never create, refresh or roll it forward."""
    observation = observer(now)
    stamp = observation['observed_at']
    require(type(stamp) is int and -CACHE_SECONDS <= stamp - now <= 15 and
            month_start(stamp) == month_start(now))
    require(reviewed['month'] == dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime('%Y-%m'))
    require(reviewed['reviewed'] is True and type(reviewed['included_lower_bytes']) is int and
            reviewed['included_lower_bytes'] > 0)
    require(type(observation['estimated_accrued_bytes']) is int and
            observation['estimated_accrued_bytes'] > 0)
    require(observation['plan_cents'] == PLAN_CENTS)
    result = dict(reviewed)
    result['included_lower_bytes'] = min(result['included_lower_bytes'], observation['estimated_accrued_bytes'])
    # Existing reviewed usage bounds, timestamps, costs and reserves remain intact.
    return result


def main():
    try:
        now = int(time.time())
        data = observe(now)
        print(json.dumps({'plan_guard': 'pass', 'plan': PLAN,
            'plan_monthly_cents': data['plan_cents'], 'observed_at': data['observed_at'],
            'estimated_accrued_bytes': data['estimated_accrued_bytes'],
            'verified_team_usage_upper_bound': False, 'automatic_rollover_verified': False,
            'customer_traffic_authorized_by_this_command': False}, sort_keys=True))
        return 0
    except Exception:
        print(json.dumps({'plan_guard': 'hold', 'customer_traffic_authorized_by_this_command': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
