"""Offline contract tests: fake provider, no real credentials, no traffic."""
import json
import tempfile
import unittest
from pathlib import Path
from . import activation880 as a


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / 'issuer.json'
        self.config = dict(enabled=True, publisher837=False, quota877=False,
                           reconcile878=True, state_dir=str(self.root))
        self.base.write_bytes(a.encode(self.config))
        self.values = dict(fixed_cents=600, other_cost_cents=1200,
                           invoice_reserve_cents=50, account_cap=1000000, block=10000)
        self.env = dict(SIMO_VPN_PAID880='true', SIMO_VPN_CONNECT879='true',
                        SIMO_VPN_STRIPE_READ_KEY='rk_live_fixture',
                        SIMO_VPN_POLICY880=json.dumps(self.values))

    def prep(self, env, mode='live'):
        return a.prepare(self.base, env, read=lambda p,n: Path(p).read_bytes(),
                         atomic=lambda p,b: p.write_bytes(b),
                         billing_config=lambda **kw: (mode,))

    def test_default_no_overlay(self):
        self.assertEqual(self.prep({}), (self.base, False))
        self.assertFalse((self.root / 'runtime880.json').exists())

    def test_opt_in_overlay_preserves_baseline(self):
        path, approved = self.prep(self.env)
        self.assertTrue(approved)
        self.assertEqual(json.loads(self.base.read_bytes()), self.config)
        c = json.loads(path.read_bytes())
        self.assertTrue(c['publisher837'] and c['quota877'])
        self.assertEqual(c['block'], self.values['block'])

    def test_switch_off_resets_overlay(self):
        path, _ = self.prep(self.env)
        self.assertEqual(self.prep({}), (self.base, False))
        self.assertEqual(json.loads(path.read_bytes()), self.config)

    def test_invalid_policy_resets_overlay(self):
        path, _ = self.prep(self.env)
        bad = dict(self.env, SIMO_VPN_POLICY880=json.dumps(dict(self.values, block=True)))
        self.assertEqual(self.prep(bad), (self.base, False))
        self.assertFalse(json.loads(path.read_bytes())['quota877'])

    def test_sandbox_and_missing_key_denied(self):
        self.assertFalse(self.prep(self.env, 'sandbox')[1])
        self.assertFalse(self.prep(dict(self.env, SIMO_VPN_STRIPE_READ_KEY='sk_live_fixture'))[1])

    def test_duplicate_and_incomplete_policy_denied(self):
        raw = json.dumps(self.values)[:-1] + ',"fixed_cents":100}'
        self.assertFalse(self.prep(dict(self.env, SIMO_VPN_POLICY880=raw))[1])
        self.assertFalse(self.prep(dict(self.env, SIMO_VPN_POLICY880='{}'))[1])

    def test_hold_disables_authoritative_publisher(self):
        calls = []
        def evidence(*_):
            raise ValueError('stale')
        active = dict(self.config, publisher837=True, quota877=True)
        outcome = a.cycle(self.base, cfg=lambda _: active, evidence=evidence,
                          run=lambda c: calls.append(c))
        self.assertEqual(outcome, 'financial_evidence_hold')
        self.assertFalse(calls[0]['publisher837'])
        self.assertFalse(calls[0]['quota877'])

    def test_empty_roster_does_not_call_enabled_publisher(self):
        calls = []
        active = dict(self.config, publisher837=True, quota877=True)
        self.assertEqual(a.cycle(self.base, cfg=lambda _: active,
                         evidence=lambda *_: ({}, 0), run=lambda c: calls.append(c)),
                         'no_enrolled_accounts')
        self.assertFalse(calls[0]['publisher837'])

    def test_evidence_delegates_to_existing_publisher(self):
        calls = []
        active = dict(self.config, publisher837=True, quota877=True)
        def run(c):
            calls.append(c)
            return {'state':'quota_hold'}
        self.assertEqual(a.cycle(self.base, cfg=lambda _: active,
                         evidence=lambda *_: ({}, 1), run=run), 'quota_hold')
        self.assertEqual(calls, [active])

    def test_anchor_validation(self):
        from .simo_meter_common878 import month_start
        from .simo_growth873 import month
        now = 1797071000
        first = month_start(now) + 1
        m = dict(month=month(now), first_seen=first, last_seen=now-1,
                 eth_out=3, tun_tx=2, tun_rx=1, gaps=0)
        anchor = dict(month=month(now), observed_at=now-20,
                      included_lower_bytes=1000, team_used_upper_bytes=20,
                      unmetered_upper_bytes=50, fixed_cents=600, other_cost_upper_cents=1200,
                      historical_loss_reserve_cents=50, meter_first_seen=first, reviewed=True)
        self.assertEqual(a.reviewed_anchor(anchor, m, now), anchor)
        for bad in (dict(anchor, reviewed=False), dict(anchor, observed_at=now-86401),
                    dict(anchor, meter_first_seen=first+1), dict(anchor, fixed_cents=0)):
            with self.assertRaises(ValueError):
                a.reviewed_anchor(bad, m, now)
        with self.assertRaises(ValueError):
            a.reviewed_anchor(anchor, dict(m, gaps=1), now)


if __name__ == '__main__':
    unittest.main()
