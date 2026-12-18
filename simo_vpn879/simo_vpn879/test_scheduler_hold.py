"""Offline scheduler to dashboard regression tests with disposable publisher files."""
import json,time,unittest
from unittest.mock import patch
from . import activation880 as scheduler, test_owner_quota as fixture
from . import gateway_publish877 as pub, suite_margin as suite

class SchedulerHold(unittest.TestCase):
    setUp=fixture.OwnerQuota.setUp
    def check_hold(self,evidence,expected,message,enabled=True):
        self.c['quota877']=enabled
        with patch.object(pub.billing,'config') as billing:
            state=scheduler.cycle('unused',cfg=lambda _:self.c,evidence=evidence)
            billing.assert_not_called()
        self.assertEqual(state,expected)
        fixture.OwnerQuota.withdrawn(self)
        status=json.loads((self.root/pub.STATUS).read_bytes())
        self.assertIsNone(status['attempted_at'])
        now=int(time.time())
        self.assertIn(message,suite.quota_summary(self.root,now))
        for t in [now+121,status['checked_at']-1]:
            self.assertIn('No recent',suite.quota_summary(self.root,t))
    def test_empty(self):
        self.check_hold(lambda *_:({},0),'no_enrolled_accounts','No VPN devices')
    def test_evidence(self):
        def fail(*_): raise ValueError('private')
        self.check_hold(fail,'financial_evidence_hold','could not be validated')
        self.assertNotIn('private',(self.root/pub.STATUS).read_text())
    def test_disabled(self):
        self.check_hold(None,'disabled','publishing is disabled',False)
    def test_old_file(self):
        pub.save(self.root/pub.STATUS,{'state':'disabled','attempted_at':None})
        self.assertIn('No recent',suite.quota_summary(self.root,int(time.time())))
