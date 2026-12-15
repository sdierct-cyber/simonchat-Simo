"""Offline integration with real snapshot code, temporary files and fake provider data."""
import datetime as dt
import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from . import cost881, monthly882, simo_reconcile878 as r

class Monthly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 1797140734
        self.meter = dict(month='2026-12', first_seen=self.now-200000,
                          last_seen=self.now, gaps=0, eth_out=234, tun_tx=2, tun_rx=1)
        self.a = dict(month='2026-12', observed_at=self.now-120000, reviewed=True,
            included_lower_bytes=100000, team_used_upper_bytes=77, unmetered_upper_bytes=9,
            fixed_cents=4000, other_cost_upper_cents=200, historical_loss_reserve_cents=3,
            meter_first_seen=self.meter['first_seen'], single_gateway=True,
            month_bounds_approved=True, non_do_fixed_upper_cents=3400)
        self.c = dict(fixed_cents=4000,provider_anchor=self.root/'anchor')
        self.data = dict(month_to_date_usage='5.99')
        self.stamp(self.now-400)
        env = patch.dict(os.environ, SIMO_DO_BALANCE_TOKEN881='fixture', SIMO_NON_DO_FIXED_UPPER_CENTS881='3400',
                         SIMO_VPN_MONTH882=json.dumps(self.a))
        env.start()
        self.addCleanup(env.stop)
        cache = patch.object(cost881,'_cache',(self.now,self.data))
        cache.start()
        self.addCleanup(cache.stop)
        # A cache miss must never reach the network in these tests.
        network = patch('urllib.request.build_opener',side_effect=cost881.CostHold('fixture_provider_unavailable'))
        network.start()
        self.addCleanup(network.stop)

    def stamp(self, when):
        self.data['generated_at']=dt.datetime.fromtimestamp(when,dt.timezone.utc).isoformat()

    def snap(self):
        f=self.root/'meter878.json'
        f.write_text(json.dumps(self.meter))
        f.chmod(0o600)
        return r.snapshot(self.c,self.root,clock=lambda:self.now,loss_reader=lambda *_:5)

    def test_snapshot(self):
        s=self.snap()
        self.assertEqual((s['used'],s['included'],s['unrecovered_losses_cents']),(320,100000,8))
        self.assertEqual(s['provider_observed_at'],self.now-400)
        self.assertFalse(self.c['provider_anchor'].exists())
        self.meter['eth_out']+=100
        self.assertEqual(self.snap()['used'],420)

    def test_disabled_default_daily_expiry(self):
        del os.environ[monthly882.KEY]
        a = {k:v for k,v in self.a.items() if k not in ('single_gateway','month_bounds_approved','non_do_fixed_upper_cents')}
        p=self.c['provider_anchor']
        p.write_text(json.dumps(a))
        p.chmod(0o600)
        self.assertRaises(ValueError,self.snap)
        a['observed_at']=self.now-500
        p.write_text(json.dumps(a))
        self.assertEqual(self.snap()['provider_observed_at'],self.now-500)

    def test_invalid_bounds(self):
        for k,v in [('month','2026-11'),('reviewed',False),('single_gateway',False),
                    ('month_bounds_approved',False),('meter_first_seen',1),
                    ('included_lower_bytes',0),('non_do_fixed_upper_cents',3000),
                    ('fixed_cents',4001),('team_used_upper_bytes',False),
                    ('observed_at',self.now+1),('observed_at',self.now-1)]:
            with self.subTest(field=k,value=v):
                cost881._cache=(self.now,dict(self.data))
                os.environ[monthly882.KEY]=json.dumps(dict(self.a,**{k:v}))
                self.assertRaises(ValueError,self.snap)

    def test_cost_overrun(self):
        self.data['month_to_date_usage']='6.001'
        self.assertRaises(ValueError,self.snap)

    def test_meter(self):
        self.meter['gaps']=1
        self.assertRaises(ValueError,self.snap)
        self.meter.update(gaps=0,last_seen=self.now-151)
        self.assertRaises(ValueError,self.snap)

    def test_bad_json(self):
        os.environ[monthly882.KEY]=''
        self.assertRaises(ValueError,self.snap)

    def test_expired_billing(self):
        self.stamp(self.now-86401)
        with patch('urllib.request.build_opener',side_effect=OSError):
            self.assertRaises(OSError,self.snap)
