"""Send only the existing meter870 aggregate counters, not packet/user data."""
import argparse,json,sqlite3,ssl,time,urllib.request
from contextlib import closing
from pathlib import Path
from .simo_meter_common878 import URL,MAX,meter_payload
from .gateway_transport835 import read_credential
from .vpn_worker import NoRedirect,private_path

def report(path,token,*,clock=time.time,opener=None):
    p=Path(path).resolve(strict=True)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        db.row_factory=sqlite3.Row
        m=dict(db.execute('SELECT * FROM totals ORDER BY month DESC LIMIT 1').fetchone())
    meter_payload(m,int(clock()))
    data=json.dumps(m,separators=(',',':')).encode('ascii')
    op=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(URL,data=data,headers={'Authorization':'Bearer '+read_credential(token),'Content-Type':'application/json','Accept':'application/json'},method='POST')
    with op.open(req,timeout=8) as r:
        if r.status!=200 or r.geturl()!=URL or r.read(MAX+1)!=b'{}':raise ValueError('Meter report not accepted')
    return {'state':'reported','sample_at':m['last_seen']}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
    try:
        c=json.loads(private_path(a.config).read_text());print(json.dumps(report('/var/lib/simo-meter870/meter.sqlite',c['meter_credential'])))
    except Exception:print('Meter report unavailable');raise SystemExit(1)
