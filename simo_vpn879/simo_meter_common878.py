import datetime as dt
from .simo_vpn_budget869 import check, number
from .simo_growth873 import month
PATH="/api/simo-security/vpn/gateway-meter"
URL="https://simonchat.ai"+PATH
MAX=8192
MAX_METER_AGE=150

def month_start(now):
    d=dt.datetime.fromtimestamp(now,dt.timezone.utc)
    return int(d.replace(day=1,hour=0,minute=0,second=0,microsecond=0).timestamp())

def meter_payload(m,now):
    required={'month','first_seen','last_seen','eth_out','tun_tx','tun_rx','gaps'}
    check(type(m) is dict and set(m)==required and m['month']==month(now))
    check(month_start(now)<=number(m['first_seen'])<=number(m['last_seen'])<=now and now-m['last_seen']<=MAX_METER_AGE)
    check(number(m['gaps'])==0)
    for k in ('eth_out','tun_tx','tun_rx'):number(m[k])
    return m

