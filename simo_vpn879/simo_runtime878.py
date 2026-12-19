"""Connect canonical paid subscriptions to signed quota publication and WSGI.
Builds a fresh snapshot from a reviewed provider anchor, gateway meter and live Stripe loss reader.
This module does NOT invent provider usage or attest to financial completeness.
"""
import argparse, json, os, time, hashlib, hmac
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from . import gateway_publish877 as issuer

from . import simo_reconcile878 as reconcile878

from . import simo_quota_delivery876 as delivery

from .simo_vpn_budget869 import Policy, GIB, check, number
from .simo_stripe_settlement876 import settlement
from .vpn_worker import private_path


def cfg(path):return json.loads(issuer.read(path,32768),object_pairs_hook=issuer.unique_object)


def run(c, *, clock=time.time, subscription_reader=None, settlement_reader=None, account_lookup=None):
    def publish(state,binding,roster,signer,lease,lookup,retrieve,wall):
        check(c.get('quota877') is True and binding['subnet']=='10.77.84.0/24')
        ledger=private_path(c['quota_ledger']); check(ledger.stat().st_nlink==1)
        # Collect from private reviewed anchor, live Stripe and authenticated meter.
        # Missing/stale evidence denies publication.
        check(c.get('reconcile878') is True)
        s=reconcile878.snapshot(c,state,clock=wall)
        check(s['complete'] is True and s['provider_reconciled'] is True and s['costs_reconciled'] is True and s['refunds_reconciled'] is True)
        now=int(wall());check(0<=now-number(s['stamp'])<=30 and 0<=now-number(s['cost_stamp'])<=30)
        # Step 888 keeps zero-inclusion opt-in separate from legacy policy.
        all_billed=s.get('all_transfer_billed888',False)
        check(type(all_billed) is bool and number(s['fixed_cents'])>0)
        check(number(s['included'])==0 if all_billed else number(s['included'])>0)
        policy=Policy(fixed_cents=number(c['fixed_cents']),other_cost_cents=number(c['other_cost_cents']),ceiling_cents=5000,reserve_bytes=200*GIB)
        reserve=number(c['invoice_reserve_cents'])
        reader=settlement_reader or settlement(os.environ.get('SIMO_VPN_STRIPE_READ_KEY',''),reserve_cents=reserve)
        devices={x['address']:x['enrollment']['uid'] for x in roster}
        snapshot={**s,'roster':roster,'rows':[x['enrollment'] for x in roster],'devices':devices,'lookup':lookup,'retrieve':retrieve,'settled':reader,'subnet':binding['subnet'],'account_cap':number(c['account_cap']),'block':number(c['block'])}
        if os.getenv('SIMO_VPN_PAID880')=='true' or 'SIMO_SUITE_COSTS' in os.environ:
            def suite_read(sub):
                return issuer.stripe_read(os.environ['SIMO_VPN_STRIPE_READ_KEY'],sub)
            snapshot['suite_retrieve']=subscription_reader or suite_read
        return delivery.publish(state/'gateway-quota.json',ledger,policy,lambda:snapshot,signer,lease,binding,clock=wall)
    return issuer.publisher(c,retrieve=subscription_reader,account_lookup=account_lookup,wall=clock,quota_publish=publish)


def current_grant(c,state,binding,raw,clock):
    """Validate both signed documents and recheck mutable inputs before handoff."""
    status_path=state/issuer.STATUS
    status=json.loads(issuer.read(status_path,4096),object_pairs_hook=issuer.unique_object)
    check(status.get('state') in ('published','running'))
    check(status.get('roster_digest')==hashlib.sha256(raw).hexdigest())
    bundle=state/'gateway-quota.json'
    key=issuer.read(c['signing_key'],32)
    public=Ed25519PrivateKey.from_private_bytes(key).public_key()
    data=issuer.read(bundle,delivery.MAX_BUNDLE)
    started=int(clock())
    lease,_,_,expiry,groups=delivery.unpack(data,public,binding,started)
    check(bool(groups) and hashlib.sha256(lease).hexdigest()==status.get('lease_digest'))
    # The publisher may start its next cycle while the previous grant remains valid.
    # Permit that transition only for the same lease, bundle, roster and signer.
    current=json.loads(issuer.read(status_path,4096),object_pairs_hook=issuer.unique_object)
    check(current.get('state') in ('published','running'))
    check(all(current.get(k)==status[k] for k in ('roster_digest','lease_digest')))
    check(hmac.compare_digest(issuer.read(c['signing_key'],32),key))
    check(issuer.read(bundle,delivery.MAX_BUNDLE)==data)
    check(issuer.read(c['roster'],issuer.MAX_ROSTER)==raw)
    # Kernel installation reserves five seconds. Do not offer unusable grants.
    check(started<=int(clock())<expiry-5)
    return data,lease,public,expiry,groups


def mount(app,config_path,*,clock=time.time):
    """Explicit WSGI mount, fails closed for gateway path only; unrelated routes untouched."""
    def handle(env,start):
        if env.get('PATH_INFO')!=delivery.PATH:return app(env,start)
        try:
            c=cfg(config_path);check(c.get('enabled') is True and c.get('quota877') is True)
            supplied=env.get('HTTP_AUTHORIZATION','');expected='Bearer '+delivery.read_credential(c['delivery_credential'])
            if env.get('REQUEST_METHOD')!='GET' or env.get('QUERY_STRING') or not isinstance(supplied,str) or not supplied.isascii() or not hmac.compare_digest(supplied,expected):
                start('404 Not Found',delivery.HEADERS+[('Content-Length','2')]);return [b'{}']
            state,binding=issuer.config(c)
            raw,_=issuer.roster(c,binding)
            data,_,_,expiry,_=current_grant(c,state,binding,raw,clock)
            check(cfg(config_path)==c)
            check(hmac.compare_digest(expected,'Bearer '+delivery.read_credential(c['delivery_credential'])))
            check(int(clock())<expiry-5)
            start('200 OK',delivery.HEADERS+[('Content-Length',str(len(data)))]);return [data]
        except Exception:
            start('503 Service Unavailable',delivery.HEADERS+[('Content-Length','2')]);return [b'{}']
    return reconcile878.mount(handle,config_path,clock=clock)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--publish',action='store_true');a=p.parse_args()
    if not a.publish:p.error('Explicit --publish required')
    try:
        r=run(cfg(a.config));print(json.dumps({k:r[k] for k in ('state','approved_peers','expires_at','stripe_reads') if k in r}));raise SystemExit(0 if r['state'] in ('published','quota_hold','disabled','busy','cooldown') else 1)
    except Exception:print('VPN publication unavailable');raise SystemExit(1)

