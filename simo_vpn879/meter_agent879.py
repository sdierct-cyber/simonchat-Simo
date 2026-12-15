"""Production aggregate meter push. Never accesses provider/Stripe credentials."""
import json, os, re, sqlite3, ssl, stat, sys, time, urllib.request
from pathlib import Path
from contextlib import closing
from .simo_meter_common878 import URL, MAX, meter_payload

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):raise ValueError('Unexpected redirect')

def read_token(path):
    p=Path(path);s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or s.st_nlink!=1 or s.st_mode&0o077:raise ValueError('Unsafe credential file')
    raw=p.read_text('ascii')
    if not re.fullmatch('[0-9a-f]{64}',raw):raise ValueError('Invalid credential')
    return raw

def push(db,token,*,clock=time.time,opener=None,counter_evidence=False,egress_envelope=False):
    if egress_envelope and not counter_evidence:
        raise ValueError("Egress proof requires counter evidence")
    if counter_evidence:
        from .counter_evidence903 import capture
        if egress_envelope:
            from .egress_envelope903 import inspect
            from .simo_vpn_enforce874 import nft
            m,e=capture(db,clock=clock,envelope_reader=lambda:inspect(nft))
        else:m,e=capture(db,clock=clock)
        payload={'meter':m,'counter_evidence903':e}
    else:
        p=Path(db).resolve(strict=True)
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
            conn.row_factory=sqlite3.Row;m=dict(conn.execute('SELECT * FROM totals ORDER BY month DESC LIMIT 1').fetchone())
        meter_payload(m,int(clock()));payload=m
    op=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(URL,data=json.dumps(payload,separators=(',',':')).encode('ascii'),headers={'Authorization':'Bearer '+read_token(token),'Content-Type':'application/json','Accept':'application/json'},method='POST')
    with op.open(req,timeout=8) as r:
        if r.status!=200 or r.geturl()!=URL or r.read(MAX+1)!=b'{}':raise ValueError('Report unavailable')
    return {'state':'reported','sample_at':m['last_seen']}

def main():
    try:
        print(json.dumps(push('/var/lib/simo-meter870/meter.sqlite','/etc/simo-vpn/879/meter.key',counter_evidence=os.getenv('SIMO_VPN_COUNTER_PROOF903')=='true',egress_envelope=os.getenv('SIMO_VPN_EGRESS_PROOF903')=='true')));return 0
    except Exception:
        print('Simo meter delivery not accepted; paid traffic remains closed');return 1
if __name__=='__main__':raise SystemExit(main())
