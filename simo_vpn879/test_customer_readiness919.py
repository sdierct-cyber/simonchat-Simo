"""Focused regression tests for the customer/readiness boundary; no live services."""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from . import customer_enrollment884 as enrollment


class Readiness(unittest.TestCase):
    def setUp(self):
        self.c = dict(enabled=True, quota877=True, publisher837=True, roster='roster')
        self.state = Path('/test')
        self.binding = dict(server_key='server')
        self.endpoint = 'vpn.example:51820'
        self.user = dict(id=7, google_sub='test-sub')
        self.row = dict(enrollment=dict(uid=7, email='test@example.com', subject='test-sub', expires=1200),
                        public_key='client', address='10.77.84.32')
        self.raw = b'roster'
        self.grant = Mock(return_value=(b'bundle', b'lease', object(), 1100, [(7, 1, ['10.77.84.32'])]))
        self.read = Mock(return_value=self.raw)
        self.verify = Mock(return_value=([('client', '10.77.84.32/32')], None))
        self.cfg = Mock(side_effect=self.config_value)
        modules = {
            'simo_vpn879.gateway_publish877': types.SimpleNamespace(roster=Mock(return_value=(self.raw, [self.row])), read=self.read, MAX_ROSTER=131072),
            'simo_vpn879.simo_runtime878': types.SimpleNamespace(current_grant=self.grant),
            'simo_vpn879.gateway_lease834': types.SimpleNamespace(verify=self.verify),
        }
        for p in [
            patch.dict(sys.modules, modules),
            patch.dict(os.environ, {'SIMO_VPN_PAID880':'true', 'SIMO_VPN_CUSTOMER_ENROLL884':'true','SIMO_VPN_CONNECT879':'true'}),
            patch.object(enrollment,'config',self.cfg),
            patch.object(enrollment,'account_record',Mock()),
            patch.object(enrollment.time,'time',return_value=1000),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def config_value(self):
        return self.c.copy(), self.state, self.binding.copy(), self.endpoint

    def view(self):
        return enrollment.view('test@example.com','test-sub',lambda email:self.user)

    def check_hold(self, reason=None):
        result=self.view()
        self.assertEqual(result['state'],'enrolled_pending')
        self.assertNotIn('fragment',result)
        if reason:
            self.assertEqual(result['hold_reason'],reason)
        self.assertEqual(result['public_key'],'client')

    def test_enabled_grant(self):
        result=self.view()
        self.assertEqual(result['state'],'signed_quota_available')
        self.assertIn('AllowedIPs = 0.0.0.0/0',result['fragment'])
        self.assertNotIn('PrivateKey',result['fragment'])

    def test_expired_consent(self):
        self.row['enrollment']['expires']=1000
        self.check_hold('consent_expired')
        self.grant.assert_not_called()

    def test_subscription_unverified(self):
        enrollment.account_record.side_effect=PermissionError()
        self.check_hold('subscription_unverified')
        self.grant.assert_not_called()

    def test_disabled_flags(self):
        for flag in self.c.keys() - {'roster'}:
            with self.subTest(flag=flag):
                self.c[flag]=False
                self.check_hold('authorization_paused')
                self.c[flag]=True
        self.grant.assert_not_called()

    def test_paid_disabled(self):
        os.environ['SIMO_VPN_PAID880']='false'
        self.check_hold('authorization_paused')
        self.grant.assert_not_called()

    def test_config_change_after_grant(self):
        original=self.config_value()
        self.c['publisher837']=False
        self.cfg.side_effect=[original,self.config_value()]
        self.check_hold()

    def test_paid_disabled_after_grant(self):
        value=self.grant.return_value
        def pause(*args):
            os.environ['SIMO_VPN_PAID880']='false'
            return value
        self.grant.side_effect=pause
        self.check_hold()

    def test_roster_changed(self):
        self.read.return_value=b'new'
        self.check_hold()

    def test_gateway_grant_unavailable(self):
        self.grant.side_effect=ValueError()
        self.check_hold()

    def test_wrong_peer(self):
        self.verify.return_value=([],None)
        self.check_hold()


if __name__=='__main__':
    unittest.main()
