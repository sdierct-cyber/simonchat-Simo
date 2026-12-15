"""Run in dependency-complete CI; mock Stripe reads and verified sessions."""
import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from flask import Flask
import simo_security_billing816 as b

class RefreshRoute(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'simo-security-billing-live.db';self.url='https://simonchat.ai'
        self.email='buyer@example.invalid';self.subject='subject1'
        self.user={'id':1,'email':self.email,'google_sub':self.subject}
        self.enterContext(patch.dict(os.environ,{'SIMO_SECURITY_BILLING_ENABLED':'true','SIMO_SECURITY_BILLING_MODE':'live','SIMO_SECURITY_BILLING_STRIPE_KEY':'rk_live_fixture','SIMO_SECURITY_BILLING_WEBHOOK_SECRET':'whsec_fixture','SIMO_SECURITY_BILLING_MONTHLY_PRICE_ID':'price_fixture_m','SIMO_SECURITY_BILLING_ANNUAL_PRICE_ID':'price_fixture_a','SIMO_SECURITY_BILLING_DB_PATH':str(self.path),'SIMO_SECURITY_BILLING_PUBLIC_ENABLED':'false','SIMO_SECURITY_BILLING_LIVE_PILOT_ENABLED':'false','SIMO_SECURITY_CHECKOUT_GLOBAL_DAY_LIMIT':'0'},clear=True))
        with b.dbopen(self.path,create=True) as db:
            db.execute("INSERT INTO accounts(uid,email,binding,customer,checkout) VALUES(1,?,'binding_fixture','cus_1','cs_1')",(self.email,))
        app=Flask(__name__);app.secret_key='fixture';context=b.register_billing(app,lambda:self.email,lambda email:self.user if email==self.email else None)
        app.add_url_rule('/context','context',context);self.client=app.test_client()
        with self.client.session_transaction(base_url=self.url) as s:s.update(google_sub=self.subject,verified_google_sub=self.subject)
        self.ctx=self.client.get('/context',base_url=self.url).get_json()
        self.csrf=self.ctx['billing816_csrf']
        meta={'simo_product':'security_plus','simo_security_binding':'binding_fixture'}
        co=dict(id='cs_1',livemode=True,mode='subscription',customer='cus_1',client_reference_id='binding_fixture',metadata=meta,status='complete',subscription='sub_1')
        sub=dict(id='sub_1',livemode=True,customer='cus_1',metadata=meta,status='active',items={'has_more':False,'data':[{'quantity':1,'current_period_end':int(time.time())+1000,'price':dict(id='price_fixture_m',active=True,livemode=True,currency='usd',unit_amount=999,recurring={'interval':'month','interval_count':1,'usage_type':'licensed'})}]},latest_invoice={'status':'paid'})
        self.checkout=self.enterContext(patch('stripe.checkout.Session.retrieve',return_value=co));self.subscription=self.enterContext(patch('stripe.Subscription.retrieve',return_value=sub));self.create=self.enterContext(patch('stripe.checkout.Session.create',side_effect=AssertionError('Checkout creation forbidden')))
    def refresh(self,csrf=None,body=None):
        return self.client.post('/api/simo-security/billing/refresh',base_url=self.url,json={} if body is None else body,headers={'Origin':self.url,'X-Simo-Billing-CSRF':self.csrf if csrf is None else csrf})
    def test_paused_sales_allow_recovery(self):
        self.assertFalse(self.ctx['billing816_checkout']);self.assertTrue(self.ctx['billing904_refresh']);self.assertEqual(self.refresh().get_json(),{'state':'verified'});self.create.assert_not_called();self.assertTrue(b.entitled(self.email,self.user));self.assertEqual(self.refresh().status_code,429)
    def test_invalid_csrf_and_client_supplied_id_denied(self):
        self.assertEqual(self.refresh('wrong').status_code,503);self.assertEqual(self.refresh(body={'id':'cs_other'}).status_code,400);self.checkout.assert_not_called();self.subscription.assert_not_called();self.create.assert_not_called()
