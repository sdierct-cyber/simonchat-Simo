"""Trusted owner-side Stripe entitlement adapter. Never accept client-supplied mappings.
Read-only Stripe calls. No automatic billing or live provisioning at import.
"""
import time
from contextlib import closing
from .provisioning import Provisioner


def verify(subscription, customer_id, approved_prices, now):
    if not isinstance(subscription, dict) or subscription.get('customer') != customer_id:
        raise ValueError('Subscription customer mismatch')
    if subscription.get('status') != 'active':
        return False
    items = subscription.get('items', {})
    if items.get('has_more') is not False:
        raise ValueError('Incomplete subscription items')
    for item in items.get('data', []):
        price = item.get('price', {})
        end = item.get('current_period_end', subscription.get('current_period_end'))
        if price.get('id') in approved_prices and type(end) is int and end > now and type(item.get('quantity')) is int and item['quantity'] > 0:
            return True
    return False


class EntitlementService:
    def __init__(self, provisioner, retrieve, approved_prices, *, max_checks=20):
        self.p = provisioner
        self.retrieve = retrieve
        self.prices = frozenset(approved_prices)
        if not self.prices or any(not isinstance(p,str) or not p.startswith('price_') for p in self.prices):
            raise ValueError('Explicit approved VPN Stripe prices required')
        if type(max_checks) is not int or not 1 <= max_checks <= 100:
            raise ValueError('Invalid per-run limit')
        self.max_checks = max_checks

    def check(self, mapping, now):
        # mapping comes from a trusted owner-side account/customer association.
        if not isinstance(mapping, (tuple,list)) or len(mapping)!=2:
            raise ValueError('Missing trusted billing mapping')
        customer, subscription = mapping
        if not isinstance(customer,str) or not customer.startswith('cus_') or not isinstance(subscription,str) or not subscription.startswith('sub_'):
            raise ValueError('Invalid billing identifiers')
        result = self.retrieve(subscription)
        if result.get('id') != subscription:
            raise ValueError('Subscription ID mismatch')
        return verify(result,customer,self.prices,now)

    def enroll(self, account, device, key, mapping, *, device_limit=1):
        if not self.check(mapping, int(time.time())):
            raise PermissionError('Active approved VPN subscription required')
        return self.p.enroll(account,device,key,entitlement_verified=True,device_limit=device_limit)

    def review(self, mappings, *, now=None, apply=False):
        """Review all active accounts or refuse before any requests. No partial reviews.
        Explicit denial revokes devices; provider/mapping errors leave records untouched
        and must be surfaced as degraded. Gateway reconciliation is separate.
        """
        now=int(time.time()) if now is None else now
        with closing(self.p.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            accounts=[r[0] for r in db.execute('SELECT DISTINCT account FROM peers WHERE revoked=0 ORDER BY account')]
            if len(accounts)>self.max_checks:
                raise OverflowError('Review exceeds request limit; no requests made')
            if any(a not in mappings for a in accounts):
                raise ValueError('Missing trusted billing mapping')
            denied=[a for a in accounts if not self.check(mappings[a],now)]
            count=0
            if apply:
                for account in denied:
                    count+=db.execute('UPDATE peers SET revoked=1 WHERE account=? AND revoked=0',(account,)).rowcount
            return {'state':'reviewed' if apply else 'preview','checked':len(accounts),'denied':len(denied),'revoked':count,'gateway_verified':False}
