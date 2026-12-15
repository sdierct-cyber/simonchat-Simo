"""Browser credential withdrawal independent of purchase and threat-list availability."""
import os, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from jinja2 import Environment, FileSystemLoader
import simo_security_customer_auto as a
from simo_security_browser_contact import record, status
from simo_security_registry827 import snapshot

class BrowserLifecycle(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.ledger=Path(d.name)/'simo-security-customer-auto.db'
        self.intel=Path(d.name)/'missing-intel.db'
        self.env=patch.dict(os.environ,{'SIMO_SECURITY_CUSTOMER_AUTO_DB_PATH':str(self.ledger),'SIMO_SECURITY_INTEL_DB_PATH':str(self.intel)},clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        db=sqlite3.connect(':memory:'); self.addCleanup(db.close);db.row_factory=sqlite3.Row
        self.user=db.execute("SELECT 1 AS id,'subject1' AS google_sub").fetchone()
        self.email='a@example.invalid'; self.session={'google_sub':'subject1','verified_google_sub':'subject1'}
        self.token=a.issue(self.ledger,self.email,1,1000)
    def test_verified_sqlite_account(self):
        self.assertEqual(a.verified_account(self.email,self.session,lambda e:self.user)[:2],(self.email,1))
    def test_reject_wrong_subject(self):
        for session in ({},{'google_sub':'other','verified_google_sub':'other'},{'google_sub':'subject1','verified_google_sub':'other'}):
            with self.assertRaises(a.Denied):a.verified_account(self.email,session,lambda e:self.user)
    def test_withdraw_without_intelligence(self):
        self.assertEqual(a.ledger_path(),self.ledger)
        with self.assertRaises(ValueError):a.paths()
        record(self.ledger,self.token,1001,True)
        a.revoke(a.ledger_path(),self.email,1)
        self.assertEqual(status(self.ledger,self.email,1,1002)['state'],'unpaired')
        with self.assertRaises(a.Denied):a.authorize(self.ledger,self.token,lambda e:self.user,1002)
        with sqlite3.connect(self.ledger) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM simo_browser_contact').fetchone()[0],0)
    def test_other_account_unchanged(self):
        other=a.issue(self.ledger,'other@example.invalid',2,1000)
        a.revoke(self.ledger,self.email,1)
        self.assertEqual(status(self.ledger,'other@example.invalid',2,1001)['state'],'paired_unverified')
    def test_wrong_ledger_rejected(self):
        with patch.dict(os.environ,{'SIMO_SECURITY_CUSTOMER_AUTO_DB_PATH':str(self.intel)}):
            with self.assertRaises(ValueError):a.ledger_path()
    def test_disconnect_only_page(self):
        env=Environment(loader=FileSystemLoader(Path(__file__).parent/'templates'))
        html=env.get_template('simo_security_customer.html').render(suite827=snapshot({},{}),identity838={'state':'disabled'},auto781_enabled=False,auto781_manage=True,auto781_csrf='fixture')
        self.assertIn('data-can-pair="no"',html)
        self.assertIn('id="auto781-pair" disabled',html)
        self.assertIn('id="auto781-revoke"',html)
    def test_eligible_page(self):
        env=Environment(loader=FileSystemLoader(Path(__file__).parent/'templates'))
        html=env.get_template('simo_security_customer.html').render(suite827=snapshot({},{}),identity838={'state':'disabled'},auto781_enabled=True,auto781_manage=True,auto781_csrf='fixture')
        self.assertIn('data-can-pair="yes"',html)
        self.assertNotIn('id="auto781-pair" disabled',html)
