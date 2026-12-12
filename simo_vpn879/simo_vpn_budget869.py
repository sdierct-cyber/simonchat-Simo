"""Private shadow accounting only. No credentials, billing writes or gateway changes."""
from dataclasses import dataclass
from datetime import datetime, timezone
from contextlib import closing
import os
from pathlib import Path
import sqlite3

GIB = 1 << 30


def check(ok):
    if not ok:
        raise ValueError("Invalid or incomplete accounting snapshot")


def number(x, maximum=10**15):
    check(type(x) is int and 0 <= x <= maximum)
    return x


@dataclass(frozen=True)
class Policy:
    fixed_cents: int
    other_cost_cents: int
    ceiling_cents: int
    reserve_bytes: int
    share_bps: int = 1500
    margin_bps: int = 7000

    def allowance(self, net):
        number(net)
        costs = number(self.fixed_cents) + number(self.other_cost_cents)
        check(self.fixed_cents > 0)
        room = net * (10000-number(self.margin_bps, 10000)) // 10000 - costs
        cap = min(number(self.ceiling_cents), net*number(self.share_bps, 10000)//10000)
        return max(0, min(room, cap)), room


def paid_accounts(rows, lookup, retrieve, settled, now):
    """Server-side adapter. Call only within an approved reconciliation job.
    settled(invoice_id) returns reconciled USD cents after taxes, fees, refunds,
    chargebacks and reserves. Missing evidence must raise. Never trust clients.
    """
    from simo_security_entitlements828 import authorize, verified_subscription
    import simo_security_billing816 as billing
    accounts, subscriptions, invoices = {}, set(), set()
    for row in rows:
        grant = authorize('vpn', row, lookup, ('vpn',), now=now)
        check(grant.uid not in accounts and grant.subscription not in subscriptions)
        subscriptions.add(grant.subscription)
        sub = verified_subscription(grant, retrieve, now=now)
        inv = sub['latest_invoice']
        key = inv['id']
        check(isinstance(key, str) and key.startswith('in_') and key not in invoices)
        invoices.add(key)
        check(inv['customer'] == grant.customer and inv['currency'] == 'usd'
              and inv['livemode'] is True and inv['amount_remaining'] == 0)
        item = sub['items']['data'][0]
        plan = next(k for k,v in grant.prices if v == item['price']['id'])
        net = number(settled(key))
        check(net <= number(inv['amount_paid']))
        # Never allocate a full year's fees to one month or count extra invoice items.
        net = min(net, billing.AMOUNTS[plan][0])
        accounts[grant.uid] = net // (12 if plan == 'annual' else 1)
    return {uid: cents for uid,cents in accounts.items() if cents}


def initialize(path):
    """Explicit new, private shadow ledger. Refuse replacement or automatic reset."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE history(
          stamp INTEGER PRIMARY KEY, month TEXT, paid INTEGER, net INTEGER,
          included INTEGER, used INTEGER, budget INTEGER, incurred INTEGER,
          remaining INTEGER, decision TEXT)""")


def reconcile(path, policy, accounts, *, observed, now, included, used):
    """One complete, trusted snapshot per update. Byte inputs are cumulative
    team transfer for the UTC month, including non-VPN traffic. Shadow only.
    Missing, stale or regressing input must suspend proposals at the caller.
    """
    def month(ts):
        return datetime.fromtimestamp(number(ts), timezone.utc).strftime('%Y-%m')
    period = month(now)
    check(period == month(observed) and 0 <= now-observed <= 300)
    check(type(accounts) is dict)
    for uid, amount in accounts.items():
        check(number(uid) and number(amount, 999))
    net = sum(accounts.values())
    cap, room = policy.allowance(net)
    # One cent per excess GiB. Round estimated overage up to the next cent.
    excess = max(0, number(used)-number(included))
    incurred = (excess + GIB - 1)//GIB
    reserve = number(policy.reserve_bytes)
    headroom = max(0, included + cap*GIB - used - reserve)
    decision = 'within_budget'
    if not net or room < incurred or cap < incurred or not headroom:
        headroom, decision = 0, 'hold'
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',
                                 uri=True, timeout=5)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        last = db.execute('SELECT stamp,month,included,used FROM history ORDER BY stamp DESC LIMIT 1').fetchone()
        if last:
            check(observed > last[0])
            if last[1] == period:
                check(included >= last[2] and used >= last[3])
        db.execute('INSERT INTO history VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (observed, period, len(accounts), net, included, used, cap,
                    incurred, headroom, decision))
    return dict(shadow_only=True, customer_activation_allowed=False,
                paid=len(accounts), net_cents=net, overage_budget_cents=cap,
                estimated_overage_cents=incurred, remaining_bytes=headroom,
                decision=decision, above_step843_limit=len(accounts)>20)


if __name__ == '__main__':
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'demo.db'
        initialize(path)
        p = Policy(1829, 0, 5000, 200*GIB)
        print('SIMULATION ONLY | USD | no server changes')
        print('Paid   Used GiB   Overage budget   Est. overage   Decision')
        for i,(n,gb) in enumerate([(0,0),(20,600),(25,750),(25,900),(35,1050),
                                  (35,1400),(25,1400),(0,1400)]):
            t = 1800000000+i
            r = reconcile(path,p,{k+1:933 for k in range(n)},observed=t,now=t,
                          included=1000*GIB,used=gb*GIB)
            print(f"{n:4} {gb:10} {r['overage_budget_cents']/100:16.2f} {r['estimated_overage_cents']/100:14.2f}   {r['decision']}")


def monitor(path, policy, source, emit, stop, clock):
    """Recurring shadow job for trusted server callbacks. No network defaults.
    Each source call must return a fresh complete settlement and usage snapshot.
    Caller supplies a threading.Event, UTC clock and private reporting sink.
    """
    while not stop.is_set():
        try:
            snap = source()
            check(snap['complete'] is True)
            now = int(clock())
            check(0 <= now-number(snap['observed']) <= 300)
            accounts = paid_accounts(snap['rows'], snap['lookup'], snap['retrieve'],
                                     snap['settled'], now)
            report = reconcile(path, policy, accounts, observed=snap['observed'],
                               now=int(clock()), included=snap['included'], used=snap['used'])
        except Exception:
            report = dict(shadow_only=True, customer_activation_allowed=False,
                          decision='hold', remaining_bytes=0, reason='unverified_snapshot')
        emit(report)
        stop.wait(300)
