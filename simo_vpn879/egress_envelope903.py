"""Candidate independent byte-rate envelope for the dedicated public interface.
No install or provider action on import. A live rule must be independently
verified; the bound is for kernel-accounted bytes, NOT a provider invoice cap.
No automatic rule recreation, resets, or bandwidth-price/upgrade decisions.
"""
import argparse, hashlib, json, re
from .simo_vpn_budget869 import check, number
from .simo_vpn_bridge874 import canonical, unique

TABLE='simo_egress903'
CHAIN='public_out'
# 150 s maximum meter age, up to 120 s signed lease, plus 90 s margin
# for collection/processing/clock uncertainty. Do not relax without review.
WINDOW=360
UNITS={'bytes':1,'kbytes':1024,'mbytes':1024**2}


def envelope(rate, burst):
    # Restrict values to a deliberately conservative range. The extra factor
    # covers token integer rounding; not a claim about NIC/offload/provider bytes.
    check(65536<=number(rate,100_000_000) and 65536<=number(burst,2**31-1))
    return number(2*(rate*(WINDOW+1)+burst))


def rules(rate, burst):
    envelope(rate,burst)
    # Separate table: the regular VPN quota worker must never reset this bucket.
    # An unconditional byte limit covers host and forwarded eth0 packets at the
    # netdev egress hook. It can throttle SSH; use out-of-band console for review.
    t='netdev '+TABLE
    return '\n'.join([f'create table {t}',
        f'add chain {t} {CHAIN} {{ type filter hook egress device "eth0" priority 100; policy accept; }}',
        f'add rule {t} {CHAIN} limit rate over {rate} bytes/second burst {burst} bytes drop'])+'\n'


def _bytes(value, unit):
    check(unit in UNITS)
    return number(number(value)*UNITS[unit])


def inspect(runner):
    """Read the actual kernel rule, reject any extra rule or unknown shape."""
    doc=json.loads(runner(['-j','-a','list','table','netdev',TABLE]),object_pairs_hook=unique)
    rows=[row for row in doc['nftables'] if 'metainfo' not in row]
    check(len(rows)==3 and [set(row) for row in rows]==[{'table'},{'chain'},{'rule'}])
    t,c,r=(row[k] for row,k in zip(rows,('table','chain','rule')))
    check(t.get('family')=='netdev' and t.get('name')==TABLE and set(t)<= {'family','name','handle'})
    for item in (c,r):
        check(item.get('family')=='netdev' and item.get('table')==TABLE)
    for item in (t,c,r):check(number(item.get('handle'))>0)
    check(c.get('name')==CHAIN and c.get('type')=='filter' and c.get('hook')=='egress'
          and c.get('prio')==100 and c.get('policy')=='accept')
    check('dev' not in c or c['dev']=='eth0')
    check(set(c)<= {'family','table','name','handle','type','hook','prio','policy','dev'})
    check(r.get('chain')==CHAIN and set(r)<= {'family','table','chain','handle','expr'})
    expr=r['expr'];check(type(expr) is list and len(expr)==2 and set(expr[0])=={'limit'} and expr[1]=={'drop':None})
    lim=expr[0]['limit']
    check(type(lim) is dict and set(lim)=={'rate','rate_unit','per','burst','burst_unit','inv'}
          and lim['per']=='second' and lim['inv'] is True)
    rate=_bytes(lim['rate'],lim['rate_unit']);burst=_bytes(lim['burst'],lim['burst_unit'])
    if 'dev' not in c:
        # nft 1.0.9 omits the device in JSON. Require the entire text table
        # to agree with JSON, including the device and all three handles.
        # Read JSON again to reject a changed snapshot. Unknown syntax fails closed.
        raw=runner(['-a','list','table','netdev',TABLE])
        pattern=(rf'table netdev {TABLE} \{{ # handle {t["handle"]} '
                 rf'chain {CHAIN} \{{ # handle {c["handle"]} '
                 r'type filter hook egress device "eth0" priority 100; policy accept; '
                 r'limit rate over ([0-9]+) (bytes|kbytes|mbytes)/second burst '
                 rf'([0-9]+) (bytes|kbytes|mbytes) drop # handle {r["handle"]} \}} \}}')
        match=re.fullmatch(pattern,' '.join(raw.split()))
        check(match is not None)
        check(_bytes(int(match[1]),match[2])==rate and _bytes(int(match[3]),match[4])==burst)
        after=json.loads(runner(['-j','-a','list','table','netdev',TABLE]),object_pairs_hook=unique)
        check(after==doc)
        c['dev']='eth0'
    return {'version':1,'fingerprint':hashlib.sha256(canonical(rows)).hexdigest(),
            'rate_bytes_per_second':rate,'burst_bytes':burst,'window_upper_bytes':envelope(rate,burst)}


def validate(proof):
    check(type(proof) is dict and set(proof)=={'version','fingerprint','rate_bytes_per_second','burst_bytes','window_upper_bytes'})
    check(type(proof['version']) is int and proof['version']==1)
    check(isinstance(proof['fingerprint'],str) and re.fullmatch('[0-9a-f]{64}',proof['fingerprint']))
    check(number(proof['window_upper_bytes'])==envelope(proof['rate_bytes_per_second'],proof['burst_bytes']))
    return proof


def approved(proof, upper):
    validate(proof)
    check(proof['window_upper_bytes']<=number(upper))
    return True


def check_candidate(rate,burst,runner):
    """Non-mutating syntax/compatibility check; no install or table deletion."""
    runner(['--check','--file','-'],data=rules(rate,burst))
    return {'kernel_syntax_check_passed':True,'window_upper_bytes':envelope(rate,burst),
            'rule_installed':False,'invoice_cap_guaranteed':False}


def main():
    from .simo_vpn_enforce874 import nft
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--check',action='store_true');g.add_argument('--inspect',action='store_true')
    p.add_argument('--rate',type=int);p.add_argument('--burst',type=int)
    a=p.parse_args()
    try:
        result=check_candidate(a.rate,a.burst,nft) if a.check else inspect(nft)
        print(json.dumps(result,sort_keys=True));return 0
    except Exception:
        print(json.dumps({'state':'egress_envelope_unverified','invoice_cap_guaranteed':False}));return 1

if __name__=='__main__':raise SystemExit(main())
