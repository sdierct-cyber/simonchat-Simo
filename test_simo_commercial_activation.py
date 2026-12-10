"""Offline regression tests for new-sales and existing-service separation."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import simo_security_billing816 as b

class CommercialActivation(unittest.TestCase):
    def test_sales_closed_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(b.checkout_permitted('buyer@example.com','live'))
            self.assertFalse(b.checkout_permitted('buyer@example.com','sandbox'))

    def test_pilot_requires_switch_and_exact_email(self):
        with patch.dict(os.environ, {'SIMO_SECURITY_BILLING_LIVE_PILOT_EMAILS':'buyer@example.com'}, clear=True):
            self.assertFalse(b.checkout_permitted('buyer@example.com','live'))
            os.environ['SIMO_SECURITY_BILLING_LIVE_PILOT_ENABLED']='true'
            self.assertTrue(b.checkout_permitted('buyer@example.com','live'))
            self.assertFalse(b.checkout_permitted('other@example.com','live'))

    def test_public_and_sandbox_are_separate(self):
        with patch.dict(os.environ, {'SIMO_SECURITY_BILLING_PUBLIC_ENABLED':'true','SIMO_SECURITY_BILLING_SANDBOX_EMAILS':'test@example.com'}, clear=True):
            self.assertTrue(b.checkout_permitted('buyer@example.com','live'))
            self.assertFalse(b.checkout_permitted('buyer@example.com','sandbox'))
            self.assertTrue(b.checkout_permitted('test@example.com','sandbox'))

    def test_closed_sales_preserve_existing_entitlement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'simo-security-billing-live.db'
            env={'SIMO_SECURITY_BILLING_ENABLED':'true','SIMO_SECURITY_BILLING_MODE':'live','SIMO_SECURITY_BILLING_STRIPE_KEY':'sk_live_fixture','SIMO_SECURITY_BILLING_WEBHOOK_SECRET':'whsec_fixture','SIMO_SECURITY_BILLING_MONTHLY_PRICE_ID':'price_fixture_m','SIMO_SECURITY_BILLING_ANNUAL_PRICE_ID':'price_fixture_a','SIMO_SECURITY_BILLING_DB_PATH':str(path)}
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaises(b.Unavailable): b.config()
                self.assertEqual(b.config(allow_closed_live=True)[0],'live')
                with b.dbopen(path,create=True) as db:
                    db.execute("INSERT INTO accounts(uid,email,binding,customer,subscription,status,paid_until) VALUES (1,'buyer@example.com','fixture_binding','cus_fixture','sub_fixture','active',200)")
                self.assertTrue(b.entitled('buyer@example.com',{'id':1},now=100))
                self.assertFalse(b.entitled('buyer@example.com',{'id':1},now=201))
                self.assertFalse(b.checkout_permitted('buyer@example.com','live'))
                os.environ['SIMO_SECURITY_BILLING_ENABLED']='false'
                self.assertFalse(b.entitled('buyer@example.com',{'id':1},now=100))

if __name__=='__main__': unittest.main()
