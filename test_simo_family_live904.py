"""Restricted live billing integration with synthetic accounts and real SQLite rows.
No provider calls, actual charges, real child data or public activation.
"""
import os, sqlite3, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
import simo_security_billing816 as billing
from simo_family_cloud820 import (cloud_factory, provision, FamilyCloud, LIVE_APP_ID,
                                  GuardianDenied, sandbox_factory)
from simo_family_setup832 import initialize, readiness
from simo_family_guardian_auth821 import GuardianAuth
from simo_family737.simo_family_guardians import VerifiedIdentity

class LiveFamily(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve();self.now=int(time.time());self.email='guardian@example.invalid'
        self.subject='guardiansub';self.path=self.root/'family904-live-pilot'/'simo-family-guardians-lab.db'
        self.bill=self.root/'simo-security-billing-live.db'
        env=dict(SIMO_FAMILY_CLOUD_PILOT='false', SIMO_FAMILY_CLOUD_MODE='live-pilot',
                 SIMO_FAMILY_LIVE_PILOT_APPROVED='true',SIMO_FAMILY_LIVE_PILOT_EMAILS=self.email,
                 SIMO_FAMILY_CLOUD_EXTENSION_ID='a'*32,SIMO_FAMILY_CLOUD_DB=str(self.path),
                 SIMO_SECURITY_CUSTOMER_ENABLED='true',GOOGLE_CLIENT_ID='fixture',GOOGLE_CLIENT_SECRET='fixture',
                 SIMO_SECURITY_BILLING_ENABLED='true',SIMO_SECURITY_BILLING_MODE='live',
                 SIMO_SECURITY_BILLING_PUBLIC_ENABLED='false',SIMO_SECURITY_BILLING_LIVE_PILOT_ENABLED='false',
                 SIMO_SECURITY_BILLING_STRIPE_KEY='rk_live_fixture',SIMO_SECURITY_BILLING_WEBHOOK_SECRET='whsec_fixture',
                 SIMO_SECURITY_BILLING_MONTHLY_PRICE_ID='price_fixturemonth',SIMO_SECURITY_BILLING_ANNUAL_PRICE_ID='price_fixtureyear',
                 SIMO_SECURITY_BILLING_DB_PATH=str(self.bill), SIMO_OWNER_EMAIL='owner@example.invalid')
        ctx=patch.dict(os.environ,env,clear=True);ctx.start();self.addCleanup(ctx.stop)
        initialize(str(self.path),live=True)
        os.environ['SIMO_FAMILY_CLOUD_PILOT']='true'
        with billing.dbopen(self.bill,create=True) as db:
            db.execute('INSERT INTO accounts(uid,email,binding,customer,subscription,status,paid_until) VALUES(?,?,?,?,?,?,?)',
                       (1,self.email,'fixturebinding1234','cus_fixture','sub_fixture','active',self.now+3600))
            db.execute('INSERT INTO accounts(uid,email,binding,customer,subscription,status,paid_until) VALUES(?,?,?,?,?,?,?)',
                       (2,'other@example.invalid','otherbinding1234','cus_other','sub_other','active',self.now+3600))
        users=sqlite3.connect(':memory:');self.addCleanup(users.close);users.row_factory=sqlite3.Row
        users.execute('CREATE TABLE users(id INTEGER,email TEXT,google_sub TEXT)')
        users.executemany('INSERT INTO users VALUES(?,?,?)',[(1,self.email,self.subject),(2,'other@example.invalid','other'),(3,'owner@example.invalid','owner')]);self.users=users
        self.lookup=lambda email:users.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
        self.identity=VerifiedIdentity('https://accounts.google.com',self.subject,self.now)
    def factory(self):return cloud_factory(str(self.path),self.lookup)
    def action(self,action,**data):return self.factory().guardian_action(self.email,self.identity,action,data)
    def enroll(self):
        self.action('create',adult_attestation=True);self.action('save',revision=0,domains='example.com')
        return self.factory().device_action('enroll',self.action('issue')['pairing_token'],{})
    def test_live_pilot_without_public_sales(self):
        d=self.enroll();s=self.factory()
        self.assertEqual(s.device_action('policy',d['device_token'],{})['domains'],['example.com'])
        self.assertFalse(self.action('view')['enforcement_verified'])
        self.assertFalse(billing.checkout_permitted(self.email,'live'))
        self.assertTrue(readiness()['configuration_ready_for_live_pilot'])
        self.assertFalse(readiness()['public_release_ready'])
    def test_cancel_revocation(self):
        d=self.enroll()
        with billing.dbopen(self.bill) as db:db.execute("UPDATE accounts SET status='canceled' WHERE uid=1")
        self.assertTrue(self.action('view')['revocation_only'])
        with self.assertRaises(GuardianDenied):self.factory().device_action('policy',d['device_token'],{})
        with self.assertRaises(GuardianDenied):self.action('issue')
        auth=GuardianAuth(self.factory,'fixture');auth.access(dict(user_email=self.email,verified_google_sub=self.subject))
        self.assertTrue(self.action('revoke',device_id=d['device_id'])['revoked'])
    def test_allowlist_removed_can_revoke(self):
        d=self.enroll();os.environ['SIMO_FAMILY_LIVE_PILOT_EMAILS']=''
        self.assertTrue(self.action('view')['revocation_only'])
        self.assertFalse(readiness()['configuration_ready_for_live_pilot'])
        self.assertTrue(self.action('revoke',device_id=d['device_id'])['revoked'])
    def test_other_paid_account_and_owner_denied(self):
        for email,sub in [('other@example.invalid','other'),('owner@example.invalid','owner')]:
            with self.assertRaises(GuardianDenied):self.factory().guardian_access(email,sub)
        os.environ['SIMO_FAMILY_LIVE_PILOT_EMAILS']='owner@example.invalid'
        with self.assertRaises(GuardianDenied):self.factory().guardian_access('owner@example.invalid','owner')
    def test_invalid_mode_approval_extension(self):
        for k,v in [('SIMO_FAMILY_CLOUD_MODE','live'),('SIMO_FAMILY_LIVE_PILOT_APPROVED','false'),('SIMO_FAMILY_CLOUD_EXTENSION_ID',''),('SIMO_FAMILY_CLOUD_PILOT','false'),('SIMO_FAMILY_LIVE_PILOT_EMAILS',self.email+',other@example.invalid')]:
            with patch.dict(os.environ,{k:v}):
                with self.assertRaises(GuardianDenied):self.factory()
    def test_live_sandbox_isolation_and_no_overwrite(self):
        p=self.root/'family820-sandbox'/self.path.name;p.parent.mkdir();provision(p)
        with self.assertRaises(GuardianDenied):cloud_factory(str(p),self.lookup)
        with self.assertRaises(GuardianDenied):FamilyCloud(self.path,self.lookup,lambda e,u:True)
        with patch.dict(os.environ,{'SIMO_FAMILY_CLOUD_MODE':'sandbox'}):
            with self.assertRaises(GuardianDenied):cloud_factory(str(self.path),self.lookup)
        with patch.dict(os.environ,{'SIMO_FAMILY_CLOUD_PILOT':'false'}):
            with self.assertRaises(ValueError):initialize(str(self.path),live=True)
        with sqlite3.connect(self.path) as db:self.assertEqual(db.execute('PRAGMA application_id').fetchone()[0],LIVE_APP_ID)
    def test_private_live_database_required(self):
        os.chmod(self.path,0o644)
        with self.assertRaises(GuardianDenied):self.factory()
    def test_paid_record_subject_bound(self):
        with self.assertRaises(GuardianDenied):self.factory().guardian_access(self.email,'incorrect')
        with billing.dbopen(self.bill) as db:db.execute('UPDATE accounts SET paid_until=? WHERE uid=1',(self.now-1,))
        with self.assertRaises(GuardianDenied):self.factory().guardian_access(self.email,self.subject)

if __name__=='__main__':unittest.main()
