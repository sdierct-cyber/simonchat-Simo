"""Linux gateway enforcement for the signed Step 874 quota grant.
Requires explicit admin activation, dedicated simo0 and eth0, existing firewall.
No cloud API/Stripe credentials on the gateway. Never flush unrelated tables.
"""
import json, os, sqlite3, subprocess, time
from pathlib import Path
from contextlib import closing
from .simo_vpn_bridge874 import verify_grant
from .simo_vpn_budget869 import check
TABLE='simo_quota874'

def nft(args, *, data=None):
    return subprocess.run(['/usr/sbin/nft',*args],input=data,text=True,capture_output=True,check=True,timeout=8).stdout

def rules(groups,ttl,exists):
    check(type(ttl) is int and 0<=ttl<=120)
    t='inet '+TABLE
    lines=([f'delete table {t}'] if exists else [])+[f'add table {t}',f'add set {t} active4 {{ type ipv4_addr; flags timeout; }}',f'add chain {t} forward {{ type filter hook forward priority -6; policy accept; }}']
    if ttl:
        for uid,n,addresses in groups:
            lines.append(f'add quota {t} u{uid} {{ over {n} bytes; }}')
            for addr in addresses:
                lines.append(f'add element {t} active4 {{ {addr} timeout {ttl}s }}')
                for direction,field in [('iifname "simo0" oifname "eth0"','saddr'),('iifname "eth0" oifname "simo0"','daddr')]:
                    m=f'add rule {t} forward {direction} ip {field} {addr} ip {field} @active4'
                    lines.extend([f'{m} quota name u{uid} drop',f'{m} return'])
    lines.extend([f'add rule {t} forward iifname "simo0" drop',f'add rule {t} forward oifname "simo0" drop'])
    return '\n'.join(lines)+'\n'

def replace(groups,ttl,runner=nft):
    tables=json.loads(runner(['-j','list','tables']))['nftables']
    exists=any(x.get('table',{}).get('family')=='inet' and x['table'].get('name')==TABLE for x in tables)
    batch=rules(groups,ttl,exists)
    runner(['--check','--file','-'],data=batch)
    runner(['--file','-'],data=batch)

def initialize(path):
    # Never recreate a missing database automatically during an enforcement cycle.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('CREATE TABLE mark (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL)')
        db.execute('INSERT INTO mark VALUES (1,0)')

def consume(path,stamp):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=5)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        old=db.execute('SELECT stamp FROM mark WHERE id=1').fetchone();check(old and stamp>old[0])
        db.execute('UPDATE mark SET stamp=? WHERE id=1',(stamp,))

def identity(binding):
    result=subprocess.run(['/usr/bin/wg','show','simo0','public-key'],capture_output=True,text=True,check=True,timeout=5)
    check(result.stdout.strip()==binding['server_key'])
    import ipaddress
    expected=ipaddress.IPv4Network(binding['subnet'],strict=True)
    check(str(expected)=='10.77.84.0/24')
    rows=json.loads(subprocess.run(['/usr/sbin/ip','-j','-4','addr','show','dev','simo0'],capture_output=True,text=True,check=True,timeout=5).stdout)
    check(len(rows)==1 and any(a.get('local')==str(expected.network_address+1) and a.get('prefixlen')==24 for a in rows[0].get('addr_info',[])))
    check(Path('/sys/class/net/eth0').is_dir())

def apply(path,raw,lease,key,binding,*,clock=time.time,runner=nft,verify_interface=identity):
    """One shot. Retire the old batch before consuming a strictly newer stamp.
    Full reservations remain spent; no counter-based refund or replay renewal.
    A failed grant closes the gate. External watchdog/boot guard still required.
    Call under the same sole gateway supervisor lock as peer reconciliation.
    """
    verify_interface(binding)
    replace([],0,runner)
    now=int(clock());stamp,expires,groups=verify_grant(raw,lease,key,binding,now)
    consume(path,stamp)
    ttl=expires-int(clock())-5 # small command-time reserve; kernel timeout is relative
    check(0<ttl<=115)
    try:
        replace(groups,ttl,runner)
        if int(clock())>=expires:raise ValueError('Expired during installation')
    except Exception:
        replace([],0,runner);raise
    return {'state':'quota_applied','stamp':stamp,'expires_at':expires,'accounts':len(groups),'reserved_bytes':sum(g[1] for g in groups),'invoice_cap_guaranteed':False}
