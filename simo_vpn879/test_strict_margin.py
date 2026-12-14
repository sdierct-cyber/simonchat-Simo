"""Offline tests. Run python -B -m unittest simo_vpn879.test_strict_margin"""
from pathlib import Path
import tempfile
import unittest
from . import simo_growth873 as growth
from .simo_vpn_budget869 import Policy, GIB

class Margin(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'test.db'
        growth.init(self.path)
        self.t=1797229373

    def run_case(self,n=15,price=899,extra=0,capacity=300,used=0,gaps=0,age=0,margin=7000):
        self.t+=180
        t=self.t
        accounts={k:price for k in range(1,n+1)}
        return growth.propose(self.path,Policy(4000,extra,5000,200*GIB,margin_bps=margin),
            now=t,stamp=t,accounts=accounts,devices={f'10.77.84.{i+1}':i for i in accounts},
            included=capacity*GIB,used=used,account_cap=40000000000,block=67108864,
            meter=dict(month=growth.month(t),last_seen=t-age,gaps=gaps,eth_out=used),
            complete=True,included_start=True)

    def test_bundled_below_target(self):
        for n in (1,14):
            r=self.run_case(n)
            self.assertEqual((r['reason'],r['bytes'],r['budget_cents']),('margin_hold',{},0))
    def test_funded(self):
        r=self.run_case()
        self.assertEqual(len(r['bytes']),15)
        self.assertEqual(r['budget_cents'],45)
        self.assertGreaterEqual(r['modeled_margin_bps'],7000)
    def test_boundary(self):
        self.assertFalse(self.run_case(extra=46)['bytes'])
        self.assertTrue(self.run_case(extra=45)['bytes'])
    def test_reserve(self):
        for g in (98,200):
            self.assertEqual(self.run_case(extra=45,capacity=g)['reason'],'reserve_hold')
    def test_drop(self):
        self.assertTrue(self.run_case(20)['bytes'])
        self.assertFalse(self.run_case(14)['bytes'])
    def test_no_accounts(self):
        self.assertFalse(self.run_case(0)['bytes'])
    def test_gap(self):
        with self.assertRaises(ValueError): self.run_case(gaps=1)
    def test_stale(self):
        with self.assertRaises(ValueError): self.run_case(age=151)
    def test_stricter(self):
        self.assertFalse(self.run_case(margin=8000)['bytes'])
    def test_overage(self):
        self.assertFalse(self.run_case(used=346*GIB)['bytes'])
    def test_missing_snapshot(self):
        r=growth.from_source(self.path,Policy(4000,0,5000,200*GIB),lambda:{},lambda:self.t)
        self.assertEqual(r['bytes'],{})
    def test_no_increase_same_count(self):
        a=self.run_case()
        b=self.run_case(price=999)
        self.assertLessEqual(b['budget_cents'],a['budget_cents'])
    def test_provider_boundary(self):
        growth.provider_window(dict(stamp=self.t,provider_observed_at=self.t-86280),self.t)
    def test_expiring_evidence(self):
        with self.assertRaises(ValueError):
            growth.provider_window(dict(stamp=self.t,provider_observed_at=self.t-86281),self.t)
    def test_future_evidence(self):
        with self.assertRaises(ValueError):
            growth.provider_window(dict(stamp=self.t,provider_observed_at=self.t+1),self.t)
    def test_missing_provider_time(self):
        with self.assertRaises(KeyError):
            growth.provider_window(dict(stamp=self.t),self.t)
