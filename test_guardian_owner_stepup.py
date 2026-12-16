import os
import sys
from contextlib import closing
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import simo_family_guardian_auth821 as auth
import simo_family_owner_stepup as step
from simo_family737.simo_family_guardians import GuardianDenied, _identity
from simo_family_cloud820 import OWNER_APP_ID

class OwnerStepUp(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'ledger.db'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(f'PRAGMA application_id={OWNER_APP_ID}')
        self.email='owner@example.org'
        self.subject='owner-sub'
        self.now=50000
        self.clock=lambda:self.now
        p=patch.object(step,'settings',return_value=(self.email,self.path))
        p.start()
        self.addCleanup(p.stop)
        self.service=Mock(path=self.path,live=True)
        self.guard=auth.GuardianAuth(lambda:self.service,'client',clock=self.clock)
        self.session={'user_email':self.email,'verified_google_sub':self.subject}

    def issue(self):
        return step.issue_code(self.clock)

    def redeem(self,code):
        step.redeem(self.guard,self.session,self.service,self.email,self.subject,code)

    def test_one_time_and_fresh(self):
        code=self.issue()
        self.redeem(code)
        email,identity=self.guard.resolve(self.session)
        self.assertEqual((email,identity.method,identity.authenticated_at),(self.email,'owner_shell',50000))
        with self.assertRaises(GuardianDenied):
            self.redeem(code)
        self.now+=299
        self.guard.resolve(self.session)
        self.now+=1
        with self.assertRaises(GuardianDenied):
            self.guard.resolve(self.session)

    def test_expired_code(self):
        code=self.issue()
        self.now+=300
        with self.assertRaises(GuardianDenied):
            self.redeem(code)
        self.assertNotIn(auth.GRANT,self.session)

    def test_wrong_code(self):
        self.issue()
        with self.assertRaises(GuardianDenied):
            self.redeem('z'*43)
        self.assertNotIn(auth.GRANT,self.session)

    def test_wrong_account(self):
        code=self.issue()
        with self.assertRaises(GuardianDenied):
            step.redeem(self.guard,self.session,self.service,'other@example.org',self.subject,code)
        self.redeem(code)
        self.session['verified_google_sub']='other-sub'
        with self.assertRaises(GuardianDenied):
            self.guard.resolve(self.session)

    def test_not_live_owner_database(self):
        code=self.issue()
        self.service.live=False
        with self.assertRaises(GuardianDenied):
            self.redeem(code)

    def test_reissue_revokes(self):
        self.redeem(self.issue())
        self.issue()
        with self.assertRaises(GuardianDenied):
            self.guard.resolve(self.session)

    def test_logout_revokes(self):
        self.redeem(self.issue())
        copy=dict(self.session)
        self.guard.clear(self.session)
        with self.assertRaises(GuardianDenied):
            self.guard.resolve(copy)

    def test_ledger_contains_only_hashes(self):
        code=self.issue()
        with closing(sqlite3.connect(self.path)) as db, db:
            rows=db.execute('SELECT key FROM guardian754').fetchall()
        self.assertNotIn((code,),rows)
        self.assertEqual(len(rows[0][0]),64)

    def test_identity_gate(self):
        self.redeem(self.issue())
        _,identity=self.guard.resolve(self.session)
        with patch.dict(os.environ,{'SIMO_FAMILY_CLOUD_MODE':'sandbox'},clear=True):
            with self.assertRaises(GuardianDenied):
                _identity(identity,self.now,True)
        with patch.dict(os.environ,{'SIMO_FAMILY_CLOUD_MODE':'owner-test','SIMO_FAMILY_OWNER_TEST911':'true','SIMO_FAMILY_CLOUD_PILOT':'true'},clear=True):
            self.assertEqual(_identity(identity,self.now,True)[1],self.subject)

    def test_wrong_database_application_id(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('PRAGMA application_id=820031')
        with self.assertRaises(GuardianDenied):
            self.issue()

    def test_clock_rollback_rejects_code(self):
        code=self.issue()
        self.now-=1
        with self.assertRaises(GuardianDenied):
            self.redeem(code)

    def test_existing_account_permission_denial(self):
        code=self.issue()
        self.service.account.side_effect=GuardianDenied('denied')
        with self.assertRaises(GuardianDenied):
            self.redeem(code)


class OwnerSettings(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'private.db'
        self.path.touch()
        self.env={'SIMO_FAMILY_CLOUD_MODE':'owner-test','SIMO_FAMILY_OWNER_TEST911':'true',
                  'SIMO_FAMILY_CLOUD_PILOT':'true','SIMO_FAMILY_CLOUD_EXTENSION_ID':'a'*32,
                  'SIMO_OWNER_EMAIL':'owner@example.org','SIMO_FAMILY_CLOUD_DB':str(self.path)}
        self.owner=Mock(return_value=True)
        self.mode=Mock(side_effect=lambda:os.getenv('SIMO_FAMILY_CLOUD_MODE'))
        self.path_check=Mock(return_value=self.path)
        for p in (patch.dict(sys.modules,{'simo_security_billing816':SimpleNamespace(owner=self.owner)}),
                  patch.object(step,'cloud_mode',self.mode),patch.object(step,'pilot_path',self.path_check)):
            p.start()
            self.addCleanup(p.stop)

    def test_existing_private_configuration(self):
        with patch.dict(os.environ,self.env,clear=True):
            self.assertEqual(step.settings(),('owner@example.org',self.path))
            self.path_check.assert_called_once_with(str(self.path),live=True,owner_test=True)

    def test_reject_public_sandbox_and_disabled(self):
        for key,value in [('SIMO_FAMILY_CLOUD_MODE','live-pilot'),('SIMO_FAMILY_CLOUD_MODE','sandbox'),
                          ('SIMO_FAMILY_OWNER_TEST911','false'),('SIMO_FAMILY_CLOUD_PILOT','false'),
                          ('SIMO_FAMILY_CLOUD_EXTENSION_ID',''),('SIMO_OWNER_EMAIL','')]:
            with self.subTest(key=key,value=value),patch.dict(os.environ,{**self.env,key:value},clear=True):
                with self.assertRaises(GuardianDenied):
                    step.settings()
        self.path_check.assert_not_called()

    def test_reject_non_owner(self):
        self.owner.return_value=False
        with patch.dict(os.environ,self.env,clear=True):
            with self.assertRaises(GuardianDenied):
                step.settings()


try:
    from flask import Flask
except ImportError:
    Flask=None


@unittest.skipIf(Flask is None,'Flask is required for the HTTP acceptance tests')
class OwnerRoute(unittest.TestCase):
    setUp = OwnerStepUp.setUp
    base = 'https://simonchat.ai'

    def make_client(self):
        for p in (patch.dict(os.environ,{'SIMO_FAMILY_CLOUD_PILOT':'true'}),
                  patch.object(step,'cloud_mode',return_value=step.OWNER_MODE)):
            p.start()
            self.addCleanup(p.stop)
        app=Flask(__name__)
        app.secret_key='test-only-not-a-production-secret'
        app.config['TESTING']=True
        step.register_owner_stepup(app,self.guard)
        client=app.test_client()
        with client.session_transaction(base_url=self.base) as session:
            session.update(self.session)
        return client

    def form(self,client):
        response=client.get('/simo-family-owner-verify',base_url=self.base)
        self.assertEqual(response.status_code,200)
        self.assertIn('no-store',response.headers['Cache-Control'])
        with client.session_transaction(base_url=self.base) as session:
            return session[step.FORM_KEY]

    def test_redeem_http(self):
        client=self.make_client()
        csrf=self.form(client)
        code=step.issue_code(self.clock)
        r=client.post('/simo-family-owner-verify',base_url=self.base,
                      headers={'Origin':self.base},data={'csrf':csrf,'code':code})
        self.assertEqual(r.status_code,303)
        self.assertEqual(r.headers['Location'],'/simo-family-guardian821')
        self.assertNotIn(code,r.get_data(as_text=True))
        with client.session_transaction(base_url=self.base) as session:
            self.assertEqual(self.guard.resolve(session)[1].method,'owner_shell')

    def test_cross_origin_and_invalid_csrf(self):
        client=self.make_client()
        csrf=self.form(client)
        code=step.issue_code(self.clock)
        for origin,token in [('https://wrong.example',csrf),(self.base,'wrong')]:
            r=client.post('/simo-family-owner-verify',base_url=self.base,
                          headers={'Origin':origin},data={'csrf':token,'code':code})
            self.assertEqual(r.status_code,403)
        with client.session_transaction(base_url=self.base) as session:
            self.assertNotIn(auth.GRANT,session)

    def test_public_mode_hidden(self):
        client=self.make_client()
        with patch.object(step,'cloud_mode',return_value='live-pilot'):
            r=client.get('/simo-family-owner-verify',base_url=self.base)
            self.assertEqual(r.status_code,404)
