"""Persistent Security Plus checkout admission limits, not a monetary or VPN cap.
Reserve inside the billing BEGIN IMMEDIATE transaction before any Stripe call.
No work on import. Existing subscriptions, webhooks and portal unaffected.
"""
import os
import time
from datetime import datetime, timezone


class CheckoutLimited(Exception):
    pass


def limits():
    names = (
        ('SIMO_SECURITY_CHECKOUT_ACCOUNT_DAY_LIMIT', 10),
        ('SIMO_SECURITY_CHECKOUT_GLOBAL_DAY_LIMIT', 100),
        ('SIMO_SECURITY_CHECKOUT_GLOBAL_MONTH_LIMIT', 1000),
    )
    result = []
    for name, default in names:
        raw = os.getenv(name, str(default))
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 7:
            raise ValueError('Invalid checkout admission configuration')
        n = int(raw)
        if not 0 <= n <= 1000000:
            raise ValueError('Invalid checkout admission configuration')
        result.append(n)
    return tuple(result)


def reserve_checkout(db, uid, *, now=None):
    if not db.in_transaction or type(uid) is not int or uid < 1:
        raise ValueError('Billing transaction and account required')
    caps = limits()
    stamp = int(time.time()) if now is None else now
    if type(stamp) is not int or stamp < 0:
        raise ValueError('Invalid checkout clock')
    db.execute('CREATE TABLE IF NOT EXISTS checkout858_clock (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL CHECK(stamp>=0))')
    db.execute('CREATE TABLE IF NOT EXISTS checkout858_counts (scope TEXT NOT NULL, bucket INTEGER NOT NULL, count INTEGER NOT NULL CHECK(count>=0), PRIMARY KEY(scope,bucket))')
    row = db.execute('SELECT stamp FROM checkout858_clock WHERE id=1').fetchone()
    # A backward clock adjustment cannot restore an exhausted budget.
    stamp = max(stamp, row[0]) if row else stamp
    dt = datetime.fromtimestamp(stamp, timezone.utc)
    day, month = stamp // 86400, dt.year * 12 + dt.month
    checks = ((f'a:{uid}', day, caps[0]), ('day', day, caps[1]), ('month', month, caps[2]))
    for scope, bucket, cap in checks:
        row = db.execute('SELECT count FROM checkout858_counts WHERE scope=? AND bucket=?', (scope,bucket)).fetchone()
        if (row[0] if row else 0) >= cap:
            raise CheckoutLimited()
    db.execute('INSERT INTO checkout858_clock VALUES (1,?) ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp', (stamp,))
    db.execute("DELETE FROM checkout858_counts WHERE (scope='month' AND bucket<?) OR (scope!='month' AND bucket<?)", (month,day))
    for scope,bucket,_ in checks:
        db.execute('INSERT INTO checkout858_counts VALUES (?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET count=count+1', (scope,bucket))
