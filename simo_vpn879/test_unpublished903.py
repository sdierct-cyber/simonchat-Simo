"""Local SQLite and synthetic publication failures; no providers or gateway."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from . import simo_growth873 as growth, simo_quota_delivery876 as delivery
from .simo_vpn_budget869 import Policy, GIB

class Unpublished(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name);self.db=self.root/'ledger';growth.init(self.db)
        self.target=self.root/'grant';self.t=1797320000
        self.policy=Policy(4000,0,5000,200*GIB)
    def reserve(self,t,callback=None):
        accounts={i:999 for i in range(1,21)}
        return growth.propose(self.db,self.policy,now=t,stamp=t,
            accounts=accounts,devices={f'10.77.84.{i+1}':i for i in accounts},
            included=1000*GIB,used=0,account_cap=40000000000,block=67108864,
            meter=dict(month=growth.month(t),last_seen=t,gaps=0,eth_out=0),
            complete=True,included_start=True,on_reserved=callback)
    def rows(self,t):
        with growth.connection(self.db) as db:
            return db.execute('SELECT uid,reserved,final FROM charges WHERE stamp=?',(t,)).fetchall()
    def publish(self,make,atomic=None):
        with patch.object(delivery,'make_grant',side_effect=make),patch.object(delivery,'pack',return_value=b'raw'),patch.object(delivery,'unpack',return_value=(b'l',b'g',self.t,self.t+120,[(1,1,['10.77.84.2'])])),patch.object(delivery,'atomic',side_effect=atomic):
            return delivery.publish(self.target,self.db,self.policy,lambda:{},Mock(),b'lease',{},clock=lambda:self.t)
    def test_signing_failure_cancels_only_new_unpublished_reservation(self):
        def make(*a,on_reserved,**kw):
            self.reserve(self.t,on_reserved);raise ValueError('signing failed')
        self.assertEqual(self.publish(make)['state'],'hold')
        self.assertTrue(self.rows(self.t));self.assertTrue(all(r[2]==0 for r in self.rows(self.t)))
        with self.assertRaises(ValueError):self.reserve(self.t)
    def test_publication_attempt_failure_never_refunds(self):
        def make(*a,on_reserved,**kw):
            self.reserve(self.t,on_reserved);return b'grant'
        def atomic(path,raw):
            path.write_bytes(raw);raise OSError('after replace')
        self.assertEqual(self.publish(make,atomic)['state'],'hold')
        self.assertFalse(self.target.exists());self.assertTrue(all(r[2] is None for r in self.rows(self.t)))
    def test_success_never_refunds(self):
        def make(*a,on_reserved,**kw):
            self.reserve(self.t,on_reserved);return b'grant'
        self.assertEqual(self.publish(make)['state'],'published')
        self.assertTrue(all(r[2] is None for r in self.rows(self.t)))
    def test_duplicate_attempt_does_not_refund_previous_grant(self):
        self.reserve(self.t)
        def make(*a,on_reserved,**kw):self.reserve(self.t,on_reserved)
        self.assertEqual(self.publish(make)['state'],'hold')
        self.assertTrue(all(r[2] is None for r in self.rows(self.t)))
    def test_cancel_requires_exact_reservation_and_latest_epoch(self):
        grant=self.reserve(self.t)['bytes']
        with self.assertRaises(ValueError):growth._cancel_unpublished(self.db,self.t,{1:1})
        self.reserve(self.t+120)
        with self.assertRaises(ValueError):growth._cancel_unpublished(self.db,self.t,grant)
        self.assertTrue(all(r[2] is None for r in self.rows(self.t)))
    def test_cancel_releases_capacity_without_reusing_stamp(self):
        grant=self.reserve(self.t)['bytes'];growth._cancel_unpublished(self.db,self.t,grant)
        with self.assertRaises(ValueError):growth._cancel_unpublished(self.db,self.t,grant)
        self.assertTrue(all(r[2]==0 for r in self.rows(self.t)))
        self.assertTrue(self.reserve(self.t+120)['bytes'])
