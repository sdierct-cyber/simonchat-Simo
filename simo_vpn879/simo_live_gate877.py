"""Atomic admission for the observed dedicated simo0 firewall. No global flush.
Existing input/forward policy and NAT are preserved. Unknown rules cause hold.
The two gates independently charge the same packet budget and expire in kernel.
"""
import json, ipaddress, time
from .simo_vpn_budget869 import check, number
from .simo_vpn_enforce874 import rules, nft, identity, consume
from .simo_vpn_bridge874 import verify_grant

GUARD='inet simo_vpn_guard'
CHAIN='simo_paid877'
SET='simo_paid4_877'


def base_drop(rule, direction):
    expr=[x for x in rule['expr'] if 'counter' not in x]
    return expr==[{'match':{'op':'==','left':{'meta':{'key':direction}},'right':'simo0'}},{'drop':None}]


def guard_batch(doc, groups, ttl):
    # Only our own chain, set, and quota objects may coexist with the observed guard.
    tables=doc['nftables']; chains={}; rr={}; objects=[]
    for item in tables:
        if 'metainfo' in item or 'table' in item:continue
        check(len(item)==1)
        kind,obj=next(iter(item.items()))
        check(obj['family']=='inet' and obj['table']=='simo_vpn_guard')
        if kind=='chain':chains[obj['name']]=obj
        elif kind=='rule':rr.setdefault(obj['chain'],[]).append(obj)
        else:objects.append((kind,obj))
    check(set(chains) in ({'input','forward'},{'input','forward',CHAIN}))
    for name,policy in [('input','accept'),('forward','drop')]:
        c=chains[name];check(c['type']=='filter' and c['hook']==name and c['prio']==-10 and c['policy']==policy)
    check(len(rr.get('input',[]))==1 and base_drop(rr['input'][0],'iifname'))
    fr=rr.get('forward',[]);managed=CHAIN in chains
    check(set(rr)<=set(chains))
    check(len(fr)==(3 if managed else 2))
    check(base_drop(fr[-2],'iifname') and base_drop(fr[-1],'oifname'))
    lines=[]
    if managed:
        check(fr[0]['expr']==[{'jump':{'target':CHAIN}}] and 'hook' not in chains[CHAIN])
        lines += [f'delete rule {GUARD} forward handle {number(fr[0]["handle"])}',f'flush chain {GUARD} {CHAIN}',f'delete chain {GUARD} {CHAIN}']
        names=set()
        for kind,obj in objects:
            name=obj['name'];check(name not in names);names.add(name)
            check((kind=='set' and name==SET) or (kind=='quota' and name.startswith('simo877_u') and name[9:].isdigit()))
            lines.append(f'delete {kind} {GUARD} {name}')
    else:check(not objects)
    if groups and ttl:
        lines += [f'add chain {GUARD} {CHAIN}', f'add set {GUARD} {SET} {{ type ipv4_addr; flags timeout; }}']
        seen=set()
        for uid,n,addresses in groups:
            check(number(uid)>0 and number(n)>0)
            q=f'simo877_u{uid}';lines.append(f'add quota {GUARD} {q} {{ over {n} bytes; }}')
            for a in addresses:
                ip=ipaddress.IPv4Address(a);check(str(ip)==a and ip in ipaddress.IPv4Network('10.77.84.0/24') and a not in seen);seen.add(a)
                lines.append(f'add element {GUARD} {SET} {{ {a} timeout {ttl}s }}')
                for direction,field in [('iifname "simo0" oifname "eth0"','saddr'),('iifname "eth0" oifname "simo0"','daddr')]:
                    m=f'add rule {GUARD} {CHAIN} {direction} ip {field} {a} ip {field} @{SET}'
                    lines += [f'{m} quota name {q} drop',f'{m} accept']
        lines.append(f'insert rule {GUARD} forward jump {CHAIN}')
    return '\n'.join(lines)+'\n'



def _wg_port894():
    import subprocess
    return int(subprocess.check_output(
        ["/usr/bin/wg", "show", "simo0", "listen-port"],
        text=True, timeout=5
    ).strip())

def aggregate_egress894(groups, ttl, port, table="simo_quota874"):
    check(type(ttl) is int and 0 <= ttl <= 115)
    check(type(port) is int and 1 <= port <= 65535)
    check(table in ("simo_quota874", "simo_probe894"))
    t = "inet " + table
    lines = [
        f"add chain {t} egress894 {{ type filter hook postrouting priority 99; policy accept; }}",
        f"add chain {t} exhausted894",
        f'add rule {t} exhausted894 iifname "simo0" drop',
        f"add rule {t} exhausted894 udp sport {port} drop"
    ]
    if groups and ttl:
        limit = sum(n for _, n, _ in groups)
        check(0 < limit <= 10**15)
        lines += [
            f"add quota {t} wire894 {{ over {limit} bytes; }}",
            f"add set {t} active894 {{ type inet_service; flags timeout; }}",
            f"add element {t} active894 {{ {port} timeout {ttl}s }}",
            f'add rule {t} egress894 oifname "eth0" quota name wire894 jump exhausted894',
            f'add rule {t} egress894 oifname "eth0" udp sport {port} udp sport @active894 return',
            f'add rule {t} egress894 oifname "eth0" udp sport {port} drop'
        ]
    else:
        lines += [
            f'add rule {t} egress894 oifname "eth0" jump exhausted894'
        ]
    return "\\n".join(lines).replace("\\n", "\n") + "\n"


def replace(groups,ttl,runner=nft):
    check(type(ttl) is int and 0<=ttl<=115)
    # Close the Step 875 gate first on *every* replacement. A changed or absent
    # original guard cannot open traffic even if parsing/installation then fails.
    tables=json.loads(runner(['-j','list','tables']))['nftables']
    exists=any(x.get('table',{}).get('family')=='inet' and x['table'].get('name')=='simo_quota874' for x in tables)
    try:
        port=_wg_port894()
    except Exception:
        port=None
    closed=rules([],0,exists)
    if port is not None: closed+=aggregate_egress894([],0,port)
    runner(['--check','--file','-'],data=closed);runner(['--file','-'],data=closed)
    doc=json.loads(runner(['-j','list','table','inet','simo_vpn_guard']))
    check(port is not None or not (groups and ttl))
    batch=guard_batch(doc,groups,ttl)+rules(groups,ttl,True)
    if port is not None: batch+=aggregate_egress894(groups,ttl,port)
    runner(['--check','--file','-'],data=batch);runner(['--file','-'],data=batch)


def apply(path,raw,lease,key,binding,*,clock=time.time,runner=nft,verify_interface=identity):
    verify_interface(binding);replace([],0,runner)
    stamp,expires,groups=verify_grant(raw,lease,key,binding,int(clock()))
    consume(path,stamp)
    # Extra reserve for both nft transactions, checks and execution.
    ttl=expires-int(clock())-40;check(0<ttl<=80)
    try:
        replace(groups,ttl,runner)
        check(int(clock())<expires)
    except Exception:
        replace([],0,runner);raise
    return dict(state='quota_applied',stamp=stamp,expires_at=expires,accounts=len(groups),reserved_bytes=sum(g[1] for g in groups),invoice_cap_guaranteed=False)
