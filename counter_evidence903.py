"""Authenticated public counter continuity for the existing single gateway.
No provider usage estimate, traffic changes, or new credentials. Evidence is
necessary but not sufficient for an invoice cap. Existing reviewed bounds stay.
"""
import json, re, sqlite3, time
from pathlib import Path
from contextlib import closing
from .simo_vpn_budget869 import check, number
from .simo_meter_common878 import meter_payload, month_start
from .simo_growth873 import month

FILE='counter-evidence903.json'
EPOCH=re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[1-9][0-9]*:[1-9][0-9]*\Z')
FIELDS={'version','epoch','sample_at','observed_at','sample_tx','current_tx'}

def live_counters(net=Path('/sys/class/net'),boot=Path('/proc/sys/kernel/random/boot_id')):
    # Mirror the existing meter's boot + interface identity. Never reset it.
    b=boot.read_text().strip()
    def epoch():
        return ':'.join([b,*[(net/n/'ifindex').read_text().strip() for n in ('eth0','simo0')]])
    before=epoch();tx=int((net/'eth0'/'statistics'/'tx_bytes').read_text())
    check(before==epoch() and b==boot.read_text().strip() and EPOCH.fullmatch(before))
    return before,number(tx)

def validate(m,e,now):
    meter_payload(m,now)
    check(type(e) is dict and type(e.get('version')) is int)
    if e['version']==1:
        check(set(e)==FIELDS)
    elif e['version']==2:
        check(set(e)==FIELDS|{'egress_envelope'})
        from .egress_envelope903 import validate as validate_envelope
        validate_envelope(e['egress_envelope'])
    else:raise ValueError('Unknown counter evidence version')
    check(isinstance(e['epoch'],str) and EPOCH.fullmatch(e['epoch']))
    check(number(e['sample_at'])==m['last_seen']<=number(e['observed_at'])<=now)
    check(0<=now-e['observed_at']<=60 and 0<=e['observed_at']-e['sample_at']<=150)
    check(number(e['current_tx'])>=number(e['sample_tx'])>=m['eth_out'])
    return e

def capture(db,*,clock=time.time,observe=live_counters,envelope_reader=None):
    """Read the exact meter sample and totals in one SQLite snapshot."""
    p=Path(db).resolve(strict=True)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
        conn.execute('BEGIN');conn.row_factory=sqlite3.Row
        samples=conn.execute('SELECT * FROM samples').fetchall();check(len(samples)==1)
        s=samples[0];row=conn.execute('SELECT * FROM totals ORDER BY month DESC LIMIT 1').fetchone()
        m=dict(row);check(s['t']==m['last_seen'])
        guard=envelope_reader() if envelope_reader is not None else None
        epoch,tx=observe();now=int(clock())
        check(epoch==s['epoch'])
        e={'version':1,'epoch':epoch,'sample_at':s['t'],'observed_at':now,'sample_tx':s['a'],'current_tx':tx}
        if envelope_reader is not None:
            check(guard==envelope_reader())
            e.update(version=2,egress_envelope=guard)
        validate(m,e,int(clock()))
    return m,e

def advance(m,e,now,old=None):
    """Keep the first observed monthly offset, reject regressions and resets.
    A missing prior month is not a trustworthy continuation. Boundary overlap is
    charged conservatively; do not subtract it to create available capacity.
    """
    validate(m,e,now)
    offset=e['sample_tx']-m['eth_out']
    if old is None:
        initial=True;prior_sample=None
    else:
        prev=old['evidence'];pm=old['meter']
        validate(pm,prev,prev['observed_at'])
        check(e['epoch']==prev['epoch'] and e['sample_at']>prev['sample_at'])
        # An initial transition from legacy telemetry to the checked envelope
        # is permitted; after that, loss or replacement of the kernel rule
        # needs explicit recovery review. Never silently reset the bucket.
        if prev['version']==2:
            check(e['version']==2 and e['egress_envelope']==prev['egress_envelope'])
        check(e['sample_tx']>=prev['sample_tx'] and e['current_tx']>=prev['current_tx'])
        check(e['observed_at']>=prev['observed_at'])
        if m['month']==pm['month']:
            check(m['first_seen']==pm['first_seen'] and offset==old['offset'])
            initial=old['initial'];prior_sample=old['prior_sample']
        else:
            start=month_start(now)
            check(pm['month']==month(start-1) and 0<start-pm['last_seen']<=180)
            check(0<=m['first_seen']-start<=180 and 0<m['first_seen']-pm['last_seen']<=180)
            check(offset>=prev['sample_tx'])
            initial=False;prior_sample=prev['sample_tx']
    baseline=offset if initial else offset-number(prior_sample)
    return {'meter':m,'evidence':e,'offset':offset,'initial':initial,'prior_sample':prior_sample,
            'observed_unaccounted_bytes':number(baseline),'unsampled_bytes':e['current_tx']-e['sample_tx']}

def bound(m,p,now,record,*,require_envelope=False):
    """Validate the exact current meter and charge no less than reviewed bounds.
    The live counter is a lower observation of actual traffic; owner-approved
    headroom, provider scope, overhead and real enforcement remain required.
    """
    check(record['meter']==m)
    e=validate(m,record['evidence'],now)
    check(record['offset']==e['sample_tx']-m['eth_out'])
    initial=m['month']==p['initial_month'];check(record['initial'] is initial)
    if initial:
        check(record['prior_sample'] is None and m['first_seen']==p['initial_meter_first_seen'])
        baseline=record['offset']
    else:
        baseline=record['offset']-number(record['prior_sample'])
    check(number(baseline)==record['observed_unaccounted_bytes'])
    check(number(e['current_tx']-e['sample_tx'])==record['unsampled_bytes'])
    check(baseline<=number(p['team_used_upper_bytes']))
    check(record['unsampled_bytes']<=number(p['unmetered_upper_bytes']))
    if require_envelope:
        from .egress_envelope903 import approved
        check(e['version']==2)
        # Include measured bytes before capture, even on the first proof.
        approved(e['egress_envelope'],p['unmetered_upper_bytes']-record['unsampled_bytes'])
    return True
