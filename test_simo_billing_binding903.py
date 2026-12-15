"""Synthetic billing session binding tests; no Flask or provider required."""
import os
import unittest
from unittest.mock import patch
from simo_security_billing816 import verify_account_binding, Unavailable

class BillingBinding(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'SIMO_OWNER_EMAIL':'owner@example.com'},clear=True))
        self.email='buyer@example.com'
        self.user={'id':7,'email':self.email,'google_sub':'subject-7'}
        self.session={'google_sub':'subject-7','verified_google_sub':'subject-7'}
    def test_same_account(self):
        self.assertEqual(verify_account_binding(self.email,self.user,self.session),7)
    def test_mismatched_session(self):
        with self.assertRaises(Unavailable):
            verify_account_binding(self.email,self.user,dict(self.session,google_sub='other'))
    def test_mismatched_database(self):
        with self.assertRaises(Unavailable):
            verify_account_binding(self.email,dict(self.user,google_sub='other'),self.session)
    def test_missing_verified_identity(self):
        with self.assertRaises(Unavailable):
            verify_account_binding(self.email,self.user,{'google_sub':'subject-7'})
    def test_missing_or_other_email(self):
        for user in (None,{'id':7},dict(self.user,email='other@example.com')):
            with self.assertRaises(Unavailable):verify_account_binding(self.email,user,self.session)
    def test_owner_not_buyer(self):
        with self.assertRaises(Unavailable):
            verify_account_binding('owner@example.com',dict(self.user,email='owner@example.com'),self.session)
