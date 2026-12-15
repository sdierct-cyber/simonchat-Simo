"""Dependency-complete route regression: synthetic accounts, no provider calls."""
import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from flask import Flask,session
import simo_security_customer_auto as a

class BrowserRoutes(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.ledger=Path(d.name)/'simo-security-customer-auto.db'
        self.email='a@example.invalid';self.paid=False;self.user={'id':1,'google_sub':'subject1'}
        self.token=a.issue(self.ledger,self.email,1,int(time.time()))
        p=patch.dict(os.environ,{'SIMO_SECURITY_CUSTOMER_AUTO_ENABLED':'false','SIMO_SECURITY_CUSTOMER_ENABLED':'true','SIMO_SECURITY_CUSTOMER_AUTO_DB_PATH':str(self.ledger),'SIMO_SECURITY_INTEL_DB_PATH':str(Path(d.name)/'missing')});p.start();self.addCleanup(p.stop)
        p=patch.object(a,'entitled',side_effect=lambda e,u:self.paid);p.start();self.addCleanup(p.stop)
        app=Flask(__name__);app.secret_key='fixture';context=a.register_auto(app,lambda:True,lambda:self.email,lambda e:self.user if e==self.email else None)
        app.add_url_rule('/context','context',context)
        self.client=app.test_client();self.url='https://simonchat.ai'
        with self.client.session_transaction(base_url=self.url) as s:s.update(google_sub='subject1',verified_google_sub='subject1')
    def post(self,action,csrf):return self.client.post('/api/simo-security/customer-auto/'+action,base_url=self.url,headers={'Origin':self.url,'X-Simo-Auto-CSRF':csrf})
    def test_cancelled_or_paused_withdrawal(self):
        ctx=self.client.get('/context',base_url=self.url).get_json();self.assertFalse(ctx['auto781_enabled']);self.assertTrue(ctx['auto781_manage']);csrf=ctx['auto781_csrf']
        self.assertEqual(self.post('pair',csrf).status_code,403)
        self.assertEqual(self.post('revoke','wrong').status_code,403)
        self.assertEqual(self.post('revoke',csrf).status_code,200)
        self.assertFalse(self.client.get('/context',base_url=self.url).get_json()['auto781_manage'])
    def test_wrong_subject_denied(self):
        ctx=self.client.get('/context',base_url=self.url).get_json()
        with self.client.session_transaction(base_url=self.url) as s:s.update(google_sub='other',verified_google_sub='other')
        self.assertEqual(self.post('revoke',ctx['auto781_csrf']).status_code,403)
