"""Offline tests. No Stripe credentials, network or production database."""
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from simo_checkout_guard858 import reserve_checkout, CheckoutLimited
import simo_security_billing816 as billing

class CheckoutGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'simo-security-billing-live.db'
        self.env = patch.dict(os.environ, {
            'SIMO_SECURITY_CHECKOUT_ACCOUNT_DAY_LIMIT':'2',
            'SIMO_SECURITY_CHECKOUT_GLOBAL_DAY_LIMIT':'3',
            'SIMO_SECURITY_CHECKOUT_GLOBAL_MONTH_LIMIT':'4',
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.now = 1797033600

    def admit(self, uid, stamp=None):
        with billing.dbopen(self.path, create=True) as db:
            reserve_checkout(db, uid, now=self.now if stamp is None else stamp)

    def test_persistent_account_limit(self):
        self.admit(1)
        self.admit(1)
        with self.assertRaises(CheckoutLimited):
            self.admit(1)
        self.admit(2)

    def test_global_day_and_month(self):
        for uid in (1,2,3):
            self.admit(uid)
        with self.assertRaises(CheckoutLimited):
            self.admit(4)
        self.admit(4, self.now+86400)
        with self.assertRaises(CheckoutLimited):
            self.admit(5, self.now+86400)
        self.admit(5, self.now+40*86400)

    def test_rollback_clock_does_not_reset(self):
        self.admit(1, self.now+86400)
        self.admit(1, self.now+86400)
        with self.assertRaises(CheckoutLimited):
            self.admit(1, self.now)

    def test_concurrent_limit(self):
        with billing.dbopen(self.path, create=True):
            pass
        def attempt(uid):
            try:
                self.admit(uid)
                return True
            except CheckoutLimited:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(1,9))),3)

    def test_invalid_config_fails_closed(self):
        os.environ['SIMO_SECURITY_CHECKOUT_ACCOUNT_DAY_LIMIT']='bad'
        with self.assertRaises(ValueError):
            self.admit(1)

    def test_zero_pauses_new_checkout(self):
        os.environ['SIMO_SECURITY_CHECKOUT_GLOBAL_DAY_LIMIT']='0'
        with self.assertRaises(CheckoutLimited):
            self.admit(1)

    def test_no_reservation_without_transaction(self):
        with sqlite3.connect(':memory:') as db:
            with self.assertRaises(ValueError):
                reserve_checkout(db,1,now=self.now)

    def test_failed_transaction_not_counted(self):
        with self.assertRaises(RuntimeError):
            with billing.dbopen(self.path,create=True) as db:
                reserve_checkout(db,1,now=self.now)
                raise RuntimeError()
        self.admit(1)
        self.admit(1)
        with self.assertRaises(CheckoutLimited):
            self.admit(1)

if __name__=='__main__':
    unittest.main()
