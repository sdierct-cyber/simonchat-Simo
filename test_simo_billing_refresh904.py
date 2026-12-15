"""Synthetic checkout recovery and read-budget tests. No provider calls."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import Mock
import simo_security_billing816 as b

class RefreshTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'billing.db';self.now=1800000000
        self.prices={'monthly':'price_m','annual':'price_a'}
        with b.dbopen(self.path,create=True) as db:
            db.execute("INSERT INTO accounts(uid,email,binding,customer,checkout) VALUES (1,'test@example.invalid','binding_fixture','cus_1','cs_1')")
        meta={'simo_product':'security_plus','simo_security_binding':'binding_fixture'}
        self.co=dict(id='cs_1',livemode=True,mode='subscription',customer='cus_1',client_reference_id='binding_fixture',metadata=meta,status='complete',subscription='sub_1')
        self.sub=dict(id='sub_1',livemode=True,customer='cus_1',metadata=meta,status='active',items={'has_more':False,'data':[{'quantity':1,'current_period_end':self.now+1000,'price':dict(id='price_m',active=True,livemode=True,currency='usd',unit_amount=999,recurring={'interval':'month','interval_count':1,'usage_type':'licensed'})}]},latest_invoice={'status':'paid'})
        self.checkout=Mock(side_effect=lambda sid:self.co);self.subscription=Mock(side_effect=lambda sid:self.sub)
    def run_refresh(self):
        with b.dbopen(self.path) as db:
            row=db.execute('SELECT * FROM accounts WHERE uid=1').fetchone()
            return b.refresh_subscription(db,row,self.prices,True,self.now,self.checkout,self.subscription)
    def row(self):
        with b.dbopen(self.path) as db:return dict(db.execute('SELECT * FROM accounts WHERE uid=1').fetchone())
    def test_completed_checkout_recovers_without_webhook(self):
        self.assertEqual(self.run_refresh(),'verified');self.assertEqual(self.row()['subscription'],'sub_1');self.assertIsNone(self.row()['checkout']);self.assertGreater(self.row()['paid_until'],self.now)
    def test_unpaid_invoice_never_activates(self):
        self.sub['latest_invoice']['status']='open';self.assertEqual(self.run_refresh(),'not_paid');self.assertEqual(self.row()['paid_until'],0)
    def test_mismatched_checkout_no_subscription_read(self):
        self.co['customer']='cus_other'
        with self.assertRaises(b.Unavailable):self.run_refresh()
        self.subscription.assert_not_called();self.assertEqual(self.row()['checkout'],'cs_1')
    def test_open_checkout_not_replaced(self):
        self.co['status']='open';self.assertEqual(self.run_refresh(),'pending');self.subscription.assert_not_called();self.assertEqual(self.row()['checkout'],'cs_1')
    def test_expired_checkout_cleared(self):
        self.co['status']='expired';self.assertEqual(self.run_refresh(),'expired');self.subscription.assert_not_called();self.assertIsNone(self.row()['checkout'])
    def test_wrong_subscription_id(self):
        self.sub['id']='sub_other'
        with self.assertRaises(b.Unavailable):self.run_refresh()
        self.assertIsNone(self.row()['subscription'])
    def test_existing_subscription_cancellation(self):
        self.assertEqual(self.run_refresh(),'verified');self.sub['status']='canceled';self.checkout.reset_mock();self.assertEqual(self.run_refresh(),'not_paid');self.checkout.assert_not_called();self.assertEqual(self.row()['paid_until'],0)
    def test_read_budget_survives_failed_call_and_rollback_clock(self):
        with b.dbopen(self.path) as db:b.reserve_refresh(db,1,self.now)
        for stamp in (self.now,self.now-1,self.now+59):
            with self.assertRaises(b.RefreshLimited):
                with b.dbopen(self.path) as db:b.reserve_refresh(db,1,stamp)
        with b.dbopen(self.path) as db:b.reserve_refresh(db,1,self.now+60)
    def test_global_limit(self):
        with b.dbopen(self.path) as db:
            b.reserve_refresh(db,1,self.now);db.execute("UPDATE billing904_refresh SET count=1000 WHERE scope='global'")
        with self.assertRaises(b.RefreshLimited):
            with b.dbopen(self.path) as db:b.reserve_refresh(db,2,self.now)
        with b.dbopen(self.path) as db:b.reserve_refresh(db,2,self.now+86400)
    def test_incomplete_provider_result_fails_closed(self):
        self.sub['items']['has_more']=True
        with self.assertRaises(b.Unavailable):self.run_refresh()
        self.assertEqual(self.row()['paid_until'],0)
