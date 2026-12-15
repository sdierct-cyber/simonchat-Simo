"""Synthetic local tests only: no network, real credentials, or live traffic."""
import datetime as dt
import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from . import standing901 as s, monthly882, cost881, simo_reconcile878 as reconcile
from .billing_watch import _invoice_split899
from .simo_meter_common878 import month_start
from .simo_growth873 import month
from .simo_vpn_budget869 import GIB
from simo_security_registry827 import snapshot

class Standing(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.now=int(dt.datetime(2026,12,15,12,tzinfo=dt.timezone.utc).timestamp())
        self.first=self.now-10000
        self.p=dict(version=1,approved=True,no_other_workloads=True,no_new_paid_services=True,
                    gateway_id=123,initial_month=month(self.now),initial_meter_first_seen=self.first,
                    team_used_upper_bytes=100,unmetered_upper_bytes=100000000,non_do_fixed_upper_cents=3400,
                    other_cost_upper_cents=30,historical_loss_reserve_cents=5)
        self.cfg=dict(fixed_cents=4000,other_cost_cents=50,invoice_reserve_cents=100,account_cap=40000000000,block=67108864)
        env=patch.dict(os.environ,SIMO_VPN_MONTH882=s.MODE,SIMO_VPN_STANDING901=json.dumps(self.p),
            SIMO_NON_DO_FIXED_UPPER_CENTS881='3400',SIMO_VPN_POLICY880=json.dumps(self.cfg),
            SIMO_SUITE_COSTS=json.dumps(dict(month='standing',reviewed=True,no_new_paid_services=True,
                browser_cents=0,family_cents=0,antivirus_cents=0,other_cents=0)))
        env.start();self.addCleanup(env.stop)
        network=patch('urllib.request.build_opener',side_effect=AssertionError('network forbidden'))
        network.start();self.addCleanup(network.stop)
        self.addCleanup(setattr,s,'_cache',None);s._cache=None

    def meter(self,now=None,first=None,**kw):
        now=self.now if now is None else now
        first=self.first if first is None else first
        return dict(month=month(now),first_seen=first,last_seen=now,eth_out=234,tun_tx=1,tun_rx=2,gaps=0,**kw)

    def plan(self,now):return dict(id=123,created_at=self.first-1,plan_cents=600,observed_at=now)
    def proof(self,m):
        from .counter_evidence903 import advance
        from .egress_envelope903 import envelope
        guard=dict(version=1,fingerprint='a'*64,rate_bytes_per_second=65536,burst_bytes=65536,window_upper_bytes=envelope(65536,65536))
        first=m['month']==self.p['initial_month'];prior=None
        epoch='12345678-1234-1234-1234-123456789abc:2:7'
        if not first:
            t=month_start(m['last_seen'])-30
            pm=self.meter(t,first=self.first)
            pe=dict(version=2,egress_envelope=guard,epoch=epoch,sample_at=t,observed_at=t,sample_tx=284,current_tx=285)
            prior=advance(pm,pe,t)
        sample=m['eth_out']+(50 if first else 300)
        return advance(m,dict(version=2,egress_envelope=guard,epoch=epoch,sample_at=m['last_seen'],observed_at=m['last_seen'],sample_tx=sample,current_tx=sample+2),m['last_seen'],prior)
    def limits(self):return s.limits(self.meter(),self.now,observer=self.plan,evidence_reader=lambda:self.proof(self.meter()))
    def preview(self,now=None,**kw):
        now=self.now if now is None else now
        return dict(dict(state='observed_preview',month=month(now),observed_at=now,
            non_transfer_cents=81,bandwidth_cents=4,credits_ignored_cents=81,unexpected_products901=False),**kw)

    def test_initial_zero_credit(self):
        a=self.limits()
        self.assertEqual(a['included_lower_bytes'],0)
        self.assertEqual(a['observed_at'],self.first)
        self.assertEqual(a['team_used_upper_bytes']+a['unmetered_upper_bytes'],100000100)

    def test_standing_cannot_authorize_without_counter_proof(self):
        with patch.dict(os.environ,SIMO_VPN_STATE879=str(self.root)),self.assertRaises((ValueError,FileNotFoundError)):
            self.root.chmod(0o700)
            s.limits(self.meter(),self.now,observer=self.plan)

    def test_explicit_policy_missing(self):
        del os.environ[s.KEY]
        with self.assertRaises(KeyError):self.limits()

    def test_invalid_bounds(self):
        for key,value in [('approved',False),('gateway_id',True),('no_other_workloads',False),('unmetered_upper_bytes',0),('initial_meter_first_seen',self.first+1),('non_do_fixed_upper_cents',3401)]:
            with self.subTest(key=key),patch.dict(os.environ,{s.KEY:json.dumps(dict(self.p,**{key:value}))}):
                with self.assertRaises(ValueError):self.limits()

    def test_wrong_plan(self):
        with self.assertRaises(ValueError):s.limits(self.meter(),self.now,observer=lambda n:dict(self.plan(n),id=124))

    def test_gap(self):
        m=self.meter();m['gaps']=1
        with self.assertRaises(ValueError):s.limits(m,self.now,observer=self.plan)

    def test_stale_meter(self):
        m=self.meter();m['last_seen']-=151
        with self.assertRaises(ValueError):s.limits(m,self.now,observer=self.plan)

    def test_rollover_with_boundary(self):
        t=int(dt.datetime(2027,1,1,0,2,tzinfo=dt.timezone.utc).timestamp());first=month_start(t)+30
        b=dict(meter_current=True,boundary_reports_consistent=True,month=month(t),first_seen=first)
        a=s.limits(self.meter(t,first),t,observer=self.plan,boundary_reader=lambda:b,evidence_reader=lambda:self.proof(self.meter(t,first)))
        self.assertEqual((a['month'],a['included_lower_bytes'],a['observed_at']),('2027-01',0,first))

    def test_rollover_missing_boundary(self):
        t=int(dt.datetime(2027,1,1,0,2,tzinfo=dt.timezone.utc).timestamp());first=month_start(t)+30
        with self.assertRaises(ValueError):s.limits(self.meter(t,first),t,observer=self.plan,boundary_reader=lambda:{})

    def test_no_new_paid_services(self):
        with patch.dict(os.environ,SIMO_SUITE_COSTS=json.dumps(dict(month=month(self.now),reviewed=True,browser_cents=1,family_cents=0,antivirus_cents=0,other_cents=0))):
            with self.assertRaises(ValueError):self.limits()

    def test_preview_cache(self):
        p=self.preview()
        self.assertEqual(s.expense_guard(self.now,reader=lambda _:p,clock=lambda:self.now),p)
        self.assertEqual(s.expense_guard(self.now+899,reader=lambda _:self.fail('must use cache')),p)
        with self.assertRaises(OSError):s.expense_guard(self.now+900,reader=lambda _:(_ for _ in ()).throw(OSError()))
        self.assertIsNone(s._cache)

    def test_unexpected_product(self):
        with self.assertRaises(ValueError):s.expense_guard(self.now,reader=lambda _:self.preview(unexpected_products901=True),clock=lambda:self.now)

    def test_fixed_overrun(self):
        with self.assertRaises(ValueError):s.expense_guard(self.now,reader=lambda _:self.preview(non_transfer_cents=601),clock=lambda:self.now)

    def test_expenses_never_reduce(self):
        a=self.limits();p=self.preview(bandwidth_cents=90)
        self.assertEqual(s.expense_adjustment(self.cfg,a,4200,p),(4000,250))
        self.assertEqual(s.expense_adjustment(self.cfg,a,4000,p),(4000,140))

    def test_integration_snapshot(self):
        m=self.meter();path=self.root/'meter878.json';path.write_text(json.dumps(m));path.chmod(0o600)
        proof=self.root/'counter-evidence903.json';proof.write_text(json.dumps(self.proof(m)));proof.chmod(0o600)
        os.environ['SIMO_VPN_STATE879']=str(self.root)
        with patch('simo_vpn879.provider883.observe',self.plan),patch.object(cost881,'cost_observation',return_value=(4200,self.now-1)),patch.object(s,'expense_guard',return_value=self.preview()):
            out=reconcile.snapshot(self.cfg,self.root,clock=lambda:self.now,loss_reader=lambda *_:7)
        self.assertEqual((out['included'],out['used'],out['fixed_cents'],out['other_direct_cents'],out['unrecovered_losses_cents']),(0,100000334,4000,250,12))
        self.assertTrue(out['all_transfer_billed888']);self.assertNotIn('startup_included889',out)

    def test_report_standing_costs_match_authorization(self):
        from .billing_watch import _report_costs
        # Owner approved a $10 accounting reserve, not a provider charge.
        with patch.dict(os.environ,{s.KEY:json.dumps(dict(self.p,historical_loss_reserve_cents=1000))}):
            fixed,extra=_report_costs(self.cfg,self.now,14,self.preview(bandwidth_cents=90))
        self.assertEqual((fixed,extra),(4000,1154))

    def test_report_rejects_missing_or_unexpected_invoice(self):
        from .billing_watch import _report_costs
        for invoice in (None,self.preview(unexpected_products901=True),self.preview(non_transfer_cents=601),self.preview(now=self.now-1051)):
            with self.subTest(invoice=invoice),self.assertRaises((ValueError,TypeError,KeyError)):
                _report_costs(self.cfg,self.now,14,invoice)

    def test_report_rejects_unapproved_standing_terms(self):
        from .billing_watch import _report_costs
        with patch.dict(os.environ,{s.KEY:json.dumps(dict(self.p,approved=False))}):
            with self.assertRaises(ValueError):_report_costs(self.cfg,self.now,14,self.preview())

    def test_invoice_parser(self):
        def row(product,amount):return dict(product=product,amount=amount,start_time='2026-12-01T00:00:00Z',end_time='2026-12-15T00:00:00Z')
        data=dict(invoice_items=[row('Droplets','0.81'),row('Credits','-0.81'),row('Bandwidth','0.031')],meta={'total':3})
        v=_invoice_split899(data,self.now)
        self.assertEqual((v['non_transfer_cents'],v['bandwidth_cents'],v['credits_ignored_cents'],v['unexpected_products901']),(81,4,81,False))
        data['invoice_items'][2]['product']='Unknown'
        self.assertTrue(_invoice_split899(data,self.now)['unexpected_products901'])
        data['meta']['total']=4
        with self.assertRaises(ValueError):_invoice_split899(data,self.now)

class Awareness(unittest.TestCase):
    def test_contact_is_not_protection(self):
        d=snapshot(dict(auto781_enabled=True,auto781_contact_state='recent_contact'),{})
        self.assertIn('Recent authenticated browser contact',next(r['state'] for r in d['features'] if r['key']=='browser'))
        self.assertIn('No device protection verified',d['device'])
    def test_disabled_browser_ignores_contact(self):
        d=snapshot(dict(auto781_enabled=False,auto781_contact_state='recent_contact'),{})
        self.assertIn('not configured',next(r['state'] for r in d['features'] if r['key']=='browser'))
    def test_family_antivirus_still_unverified(self):
        d=snapshot({},{});r={r['key']:r['state'] for r in d['features']}
        self.assertEqual(r['family'],'Public protection not activated')
        self.assertEqual(r['antivirus'],'Public antivirus not activated')
