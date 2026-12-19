"""Budget reservation for the signed publisher. No gateway changes here."""
import datetime as dt
import ipaddress
import os
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
from .simo_vpn_budget869 import number, check, GIB

def month(t):
    return dt.datetime.fromtimestamp(number(t),dt.timezone.utc).strftime('%Y-%m')

def init(path):
    os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE growth(stamp INTEGER PRIMARY KEY, paid INTEGER NOT NULL,
          net INTEGER NOT NULL, budget INTEGER NOT NULL);
        CREATE TABLE epochs(stamp INTEGER PRIMARY KEY, period TEXT, end_at INTEGER,
          included INTEGER, used INTEGER, decision TEXT);
        CREATE TABLE charges(stamp INTEGER, period TEXT, uid INTEGER,
          reserved INTEGER, final INTEGER, PRIMARY KEY(stamp,uid));
        CREATE INDEX ledger ON charges(period,uid);
        """)

def connection(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=5)

def settle(path, stamp, totals, now):
    """Trusted FINAL retired batch counters only. Never use a partial sample.
    Until explicitly settled, a reservation costs its full size, even on restart.
    """
    check(type(totals) is dict and number(stamp)<number(now))
    with closing(connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        expiry=db.execute('SELECT end_at FROM epochs WHERE stamp=?',(stamp,)).fetchone()
        check(expiry and now>=expiry[0])
        rows=db.execute('SELECT uid,reserved,final FROM charges WHERE stamp=?',(stamp,)).fetchall()
        check(rows and set(totals)=={x[0] for x in rows})
        for uid in totals: check(number(uid)>0)
        for uid,amount,final in rows:
            check(final is None)
            actual=number(totals[uid],amount)
            db.execute('UPDATE charges SET final=? WHERE stamp=? AND uid=?',(actual,stamp,uid))

def _cancel_unpublished(path, stamp, reserved):
    """Private issuer-only rollback of a grant never offered for delivery.

    Caller must hold the publisher lock and know publication was never even
    attempted. This is NOT a refund for an expired, delivered or applied grant.
    Keep the epoch/high-water and growth history; no old stamp can be reused.
    """
    check(number(stamp)>0 and type(reserved) is dict and bool(reserved))
    with closing(connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        check(db.execute('SELECT stamp FROM epochs ORDER BY stamp DESC LIMIT 1').fetchone()==(stamp,))
        rows=db.execute('SELECT uid,reserved,final FROM charges WHERE stamp=?',(stamp,)).fetchall()
        check(rows and all(final is None for _,_,final in rows))
        check({uid:amount for uid,amount,_ in rows}==reserved)
        db.execute('UPDATE charges SET final=0 WHERE stamp=?',(stamp,))


def propose(path, policy, *, now, stamp, accounts, devices, included, used,
            account_cap, block, meter, complete, subnet="10.77.84.0/24", included_start=False, all_transfer_billed=False, startup_included=False, suite_room=None, suite_totals=None, on_reserved=None):
    """Trusted complete inputs only. Standalone shadow DB, one gateway per pool.
    included/used are provider bytes. account_cap/block are inner bytes.
    Reserve the whole current month's inner usage PLUS provider usage to
    avoid relying on unverified overlap. This can under-allocate.
    """
    period=month(now)
    check(complete is True and month(stamp)==period and 0<=now-stamp<=60)
    check(meter['month']==period and 0<=now-number(meter['last_seen'])<=150
          and number(meter['gaps'])==0)
    check(type(devices) is dict and type(accounts) is dict and len(devices)<=20)
    check(number(account_cap)>0 and 0<number(block)<=account_cap)
    check(number(included)>=0 and number(used)>=0)
    for uid,value in accounts.items(): check(number(uid)>0 and number(value,999)>0)
    network=ipaddress.IPv4Network(subnet,strict=True)
    check(network.is_private and network.prefixlen==24)
    for addr,uid in devices.items():
        check(type(addr) is str and ipaddress.IPv4Address(addr) in network
              and 2<=int(addr.split('.')[-1])<=254 and number(uid)>0)
    # Only the reconciled publisher opts in. Never count unsigned devices.
    check(type(all_transfer_billed) is bool and type(startup_included) is bool)
    if startup_included:
        check(included_start is True and not all_transfer_billed and included > 0)
    if all_transfer_billed:
        check(included_start is True and included == 0)
    if included_start:
        check(included_start is True and (included > 0 or all_transfer_billed))
        check(set(accounts) <= set(devices.values()))
        check(policy.fixed_cents >= 4000 and account_cap <= 40_000_000_000)
        check(used >= number(meter['eth_out']))
    budget,room=policy.allowance(sum(accounts.values()))
    if suite_room is not None:
        check(type(suite_room) is int and not startup_included)
        room=min(room,suite_room)
        budget=min(budget,max(0,room))
    check(number(policy.reserve_bytes)>0)
    check(policy.margin_bps>=7000 and policy.share_bps<=1500 and policy.ceiling_cents<=5000)
    check(number(policy.reserve_bytes)>=200*GIB)
    net=sum(accounts.values())
    paid=len(accounts)
    # Additional 25% modeled overhead. Not an invoice guarantee.

    expiry=stamp+120
    check(month(expiry)==period)
    with closing(connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        previous=db.execute('SELECT stamp,period,end_at,included,used FROM epochs ORDER BY stamp DESC LIMIT 1').fetchone()
        if previous:
            check(stamp>previous[0])
            # Outstanding overlapping reservations remain fully debited.
            # No unused allocation credit is granted before verified retirement.
            if previous[1]==period: check(included>=previous[3] and used>=previous[4])
        old=db.execute('SELECT stamp,paid,net,budget FROM growth ORDER BY stamp DESC LIMIT 1').fetchone()
        check((not old and not previous) or (old and previous and old[0]==previous[0]))
        if suite_totals is not None:
            # Only the trusted reconciliation supplies these aggregate values.
            # No suite-only account enters the device or grant maps.
            check(type(suite_room) is int and bool(accounts))
            count=number(suite_totals['paid'],100)
            receipts=number(suite_totals['available_receipts_cents'])
            check(count>=paid and receipts>=net and suite_totals['room_cents']==suite_room)
            db.execute('CREATE TABLE IF NOT EXISTS suite_growth (stamp INTEGER PRIMARY KEY, paid INTEGER NOT NULL, net INTEGER NOT NULL)')
            prior=db.execute('SELECT stamp,paid,net FROM suite_growth ORDER BY stamp DESC LIMIT 1').fetchone()
            # Keep the verified suite ceiling separate from the usable device budget.
            # A ceiling is neither a reservation nor permission to forward traffic.
            db.execute('CREATE TABLE IF NOT EXISTS suite_ceiling (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL, cents INTEGER NOT NULL)')
            saved=db.execute('SELECT stamp,cents FROM suite_ceiling WHERE id=1').fetchone()
            ceiling=min(max(0,suite_room),policy.ceiling_cents,receipts*policy.share_bps//10000)
            if old:
                # No retroactive credit on upgrade or after a missing sample.
                limit=number(old[3],5000)
                usable=limit
                if prior and prior[0]==old[0] and paid>=old[1] and net>=old[2]:
                    _,prev_count,prev_net=prior
                    stable=count==prev_count and receipts==prev_net
                    growing=count>prev_count and receipts>prev_net
                    peak=db.execute('SELECT MAX(paid) FROM suite_growth').fetchone()[0]
                    # Discard unused headroom across billing resets, churn or a new month.
                    if (saved and saved[0]==old[0] and previous[1]==period and
                            ((stable and count==peak) or (growing and count>peak))):
                        limit=max(limit,number(saved[1],5000))
                    if growing:
                        increase=min(receipts-prev_net,(count-prev_count)*999)
                        delta=((prev_net+increase)*policy.share_bps//10000
                               -prev_net*policy.share_bps//10000)
                        limit+=delta
                        usable+=delta
                        if count<=peak:
                            past=db.execute('SELECT MAX(g.budget) FROM growth g JOIN suite_growth s USING(stamp) WHERE s.paid<=?',(count,)).fetchone()[0]
                            limit=min(limit,max(old[3],past or 0))
                    # Late enrollment can use already verified room only when both
                    # the enrolled count and its settled receipts actually rise.
                    if paid>old[1] and net>old[2] and (stable or growing):
                        usable=limit
                ceiling=min(ceiling,limit)
                budget=min(budget,ceiling,usable)
                if paid<old[1] or net<old[2]:
                    ceiling=budget
            db.execute('INSERT OR REPLACE INTO suite_ceiling VALUES(1,?,?)',(stamp,ceiling))
            db.execute('INSERT INTO suite_growth VALUES(?,?,?)',(stamp,count,receipts))
        elif old:
            _,prior_paid,prior_net,prior_budget=old
            if paid<=prior_paid or net<=prior_net:
                budget=min(budget,prior_budget)
            else:
                # No catch-up for prior price changes or ordinary churn.
                increment=min(net-prior_net, (paid-prior_paid)*999)
                growth=((prior_net+increment)*policy.share_bps//10000
                        -prior_net*policy.share_bps//10000)
                budget=min(budget, prior_budget+growth)
            # At a previously reached subscriber count, never unlock a larger
            # cap by cycling cancellations and reactivations after repricing.
            prior_peak=db.execute('SELECT MAX(paid) FROM growth').fetchone()[0]
            if paid<=prior_peak and budget>prior_budget:
                historical=db.execute('SELECT MAX(budget) FROM growth WHERE paid<=?',(paid,)).fetchone()[0]
                budget=min(budget,max(prior_budget,historical or 0))
        db.execute('INSERT INTO growth VALUES(?,?,?,?)',(stamp,paid,net,budget))
        available=included+budget*GIB-used-policy.reserve_bytes
        # Startup exception: reviewed included capacity only, with no overage
        # budget and no prior paid-transfer budget in this UTC month.
        # The ordinary expansion path still requires the full modeled margin.
        incurred=(max(0,used-included)+GIB-1)//GIB
        funded=bool(accounts) and room>=incurred and budget>=incurred
        prior_paid_budget=db.execute(
            'SELECT 1 FROM growth JOIN epochs USING(stamp) WHERE period=? AND budget>0 LIMIT 1',
            (period,)).fetchone()
        startup=bool(startup_included and accounts and room<0 and budget==0
                     and incurred==0 and not prior_paid_budget)
        pool=max(0,available)*4//5 if (funded or startup) else 0
        debits=dict(db.execute('SELECT uid,SUM(COALESCE(final,reserved)) FROM charges WHERE period=? GROUP BY uid',(period,)))
        left=max(0,pool-sum(debits.values()))
        eligible=sorted(set(devices.values()) & set(accounts))
        eligible=[u for u in eligible if debits.get(u,0)<account_cap]
        grants={}
        for i,u in enumerate(eligible):
            n=min(block,account_cap-debits.get(u,0),left//(len(eligible)-i))
            if n:
                grants[u]=n
                left-=n
        db.execute('INSERT INTO epochs VALUES(?,?,?,?,?,?)',(stamp,period,expiry,included,used,('startup_included' if startup else 'candidate') if grants else 'hold'))
        db.executemany('INSERT INTO charges VALUES(?,?,?,?,NULL)',[(stamp,period,u,n) for u,n in grants.items()])
    # Notify only after this invocation successfully commits its own rows.
    if grants and on_reserved is not None:
        on_reserved(stamp,dict(grants))
    direct=policy.fixed_cents+policy.other_cost_cents
    remaining=max(0,budget-incurred)
    worst=net-direct-max(incurred,budget)
    check(not grants or (net>0 and (worst*10000>=net*policy.margin_bps or startup)))
    reason=('no_paid_accounts' if not paid
            else 'startup_included_only' if startup and grants
            else 'margin_hold' if room<incurred and not startup
            else 'over_budget' if incurred>budget else 'reserve_hold' if not left and not grants
            else 'no_eligible_capacity' if not grants else 'simulation_only')
    return {'expires':expiry,'reason':reason,'remaining_overage_cents':remaining,
            'modeled_surplus_cents':worst,
            'startup_margin_exception':bool(startup and grants),
            'modeled_margin_bps':worst*10000//net if net else None,'bytes':grants,'budget_cents':budget,'traffic_enforced':False,
            'forecast_overage_cents':(max(0,used-included)+GIB-1)//GIB,
            'paid':paid,'net_cents':net,'candidate':rules(devices,grants,expiry-now)}

def rules(devices,grants,ttl):
    # Isolated table for syntax checks only. No NAT, permission grants or global flush.
    check(0<number(ttl,120))
    table='inet simo_check871'
    lines=['create table '+table]
    for uid,amount in grants.items():
        check(number(uid)>0 and number(amount)>0)
        lines.append(f'add quota {table} user_{uid} {{ over {amount} bytes; }}')
    lines.append(f'add set {table} active4 {{ type ipv4_addr; flags timeout; }}')
    lines.append(f'add chain {table} forward {{ type filter hook forward priority -6; policy accept; }}')
    prefix=f'add rule {table} forward'
    for addr,uid in devices.items():
        addr=str(ipaddress.IPv4Address(addr))
        if uid not in grants: continue
        lines.append(f'add element {table} active4 {{ {addr} timeout {ttl}s }}')
        for direction,field in [('iifname "simo0" oifname "eth0"','saddr'),
                                ('iifname "eth0" oifname "simo0"','daddr')]:
            match=f'{prefix} {direction} ip {field} {addr} ip {field} @active4'
            lines.append(f'{match} quota name user_{uid} drop')
            lines.append(f'{match} return')
    lines.extend([prefix+' iifname "simo0" drop',prefix+' oifname "simo0" drop'])
    return '\n'.join(lines)+'\n'

def provider_window(snapshot, now):
    # Reject grants that could extend past the reviewed 24-hour window.
    observed=number(snapshot['provider_observed_at'])
    stamp=number(snapshot['stamp'])
    check(month(observed)==month(now) and observed<=stamp<=now)
    check(stamp+120<=observed+86400)

def from_source(path,policy,source,clock,*,on_reserved=None):
    """Trusted server adapter only. Never accept a customer-provided snapshot."""
    from .simo_vpn_budget869 import paid_accounts
    try:
        s=source()
        check(s['complete'] is True and s['provider_reconciled'] is True)
        now=int(clock())
        check(0<=now-number(s['stamp'])<=60)
        provider_window(s,now)
        from dataclasses import replace
        # Reconciled costs exclude VPN transfer (handled separately). Do not
        # double count refunds/fees already deducted from invoice settlement.
        check(s['costs_reconciled'] is True and s['refunds_reconciled'] is True)
        check(0<=now-number(s['cost_stamp'])<=60)
        extras=number(s['other_direct_cents'])+number(s['unrecovered_losses_cents'])
        policy=replace(policy,other_cost_cents=max(number(policy.other_cost_cents),extras),
            fixed_cents=max(number(policy.fixed_cents),number(s['fixed_cents'])))
        # The signed lease bridge narrows devices to currently approved
        # peers. A revoked account cannot fund anyone else's quota.
        approved = set(s['devices'].values())
        rows = [r for r in s['rows'] if r['uid'] in approved]
        check(len(rows)==len(approved) and {r['uid'] for r in rows}==approved)
        from functools import lru_cache
        verified_subs={}
        def retrieve(sub):
            if sub not in verified_subs:
                verified_subs[sub]=s['retrieve'](sub)
            return verified_subs[sub]
        settled=lru_cache(maxsize=100)(s['settled']) if callable(s['settled']) else s['settled']
        accounts=paid_accounts(rows,s['lookup'],retrieve,settled,now)
        suite_room=suite_totals=None
        if os.getenv('SIMO_VPN_PAID880')=='true' or 'SIMO_SUITE_COSTS' in os.environ:
            from .suite_margin import reconcile
            def suite_subscription(sub):
                # Preserve the existing signed gateway's per-device lookup limit.
                if sub in verified_subs:
                    return verified_subs[sub]
                return s['suite_retrieve'](sub)
            suite_totals=reconcile(policy,now,accounts,suite_subscription,settled,s['lookup'])
            suite_room=suite_totals['room_cents']
        end=int(clock())
        check(0<=end-s['cost_stamp']<=60)
        all_billed=s.get('all_transfer_billed888',False)
        check(type(all_billed) is bool)
        check(s['included']==0 if all_billed else s['included']>0)
        startup=s.get('startup_included889',False)
        check(type(startup) is bool)
        if suite_room is not None:
            startup=False
        if startup:
            check(os.environ.get('SIMO_VPN_STARTUP_INCLUDED889')=='true' and not all_billed)
        return propose(path,policy,now=end,accounts=accounts,included_start=True,
                       all_transfer_billed=all_billed,startup_included=startup,suite_room=suite_room,suite_totals=suite_totals,on_reserved=on_reserved,**{
            k:s[k] for k in ('stamp','devices','included','used','account_cap','block','meter','complete')}, subnet=s['subnet'])
    except Exception:
        return dict(traffic_enforced=False,bytes={},candidate=None,decision='hold')

if __name__=='__main__':
    import argparse,tempfile
    from .simo_vpn_budget869 import Policy
    parser=argparse.ArgumentParser()
    parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'sim.db'
        init(p)
        for i in range(3):
            t=1800000000+180*i
            result=propose(p,Policy(1829,0,5000,200*GIB),now=t,stamp=t,
                accounts={k:933 for k in range(1,26)},devices={'10.42.0.2':1,'10.42.0.3':1},
                included=1000*GIB,used=750*GIB,account_cap=1000000000,block=600000000,
                meter={'month':month(t),'last_seen':t,'gaps':0},complete=True)
            print('Simulation, two devices sharing one account, new bytes:',sum(result['bytes'].values()))
            if i==0 and args.check_only:
                subprocess.run(['/usr/sbin/nft','--check','--file','-'],input=result['candidate'],text=True,check=True)
        print('No rules installed. No customer activation.')
