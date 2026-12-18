"""Offline, disposable state. No provider calls or customer data."""
import base64,json,os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
from . import gateway_publish877 as pub, suite_margin as suite, simo_growth873 as growth
from .simo_vpn_budget869 import Policy,GIB
import simo_security_entitlements828 as auth

class OwnerQuota(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=r=Path(tmp.name).resolve()
        self.now=1797229373
        key=lambda:base64.b64encode(os.urandom(32)).decode()
        self.row=dict(enrollment={'uid':1},public_key=key(),address='10.77.84.2')
        self.c=dict(enabled=True,publisher837=True,capacity=20,server_key=key(),
                    network='10.77.84.0/24',state_dir=str(r),fixed_cents=4000,invoice_reserve_cents=100)
        for name,data in [('roster',b'[]'),('signing_key',os.urandom(32)),('delivery_credential',os.urandom(32).hex().encode()),('users_db',b'x')]:
            self.c[name]=str(r/name)
            pub.atomic(r/name,data)
        for name in [pub.LEASE,'gateway-quota.json']:pub.atomic(r/name,b'old')
        self.quota=Mock(return_value={'state':'hold'})
        self.reader=Mock()
    def cycle(self,rows):
        pub.atomic(self.root/'roster',json.dumps(rows).encode())
        with patch.dict(os.environ,SIMO_VPN_PAID880='true'),patch.object(pub.billing,'config',return_value=('live',)):
            return pub.publisher(self.c,wall=lambda:self.now,quota_publish=self.quota,retrieve=self.reader,account_lookup=lambda _:None)
    def withdrawn(self):
        for f in (pub.LEASE,'gateway-quota.json'):self.assertFalse((self.root/f).exists())
    def test_empty(self):
        self.assertEqual(self.cycle([])['hold_reason'],'empty_roster')
        self.withdrawn()
        self.reader.assert_not_called()
        self.quota.assert_not_called()
        self.assertIn('No devices',suite.quota_summary(self.root,self.now))
        self.assertIn('No recent',suite.quota_summary(self.root,self.now+121))
    def test_budget(self):
        for fixed,reserve in [(4001,100),(3999,100),(4000,99),(4000,True)]:
            self.now+=61
            self.c.update(fixed_cents=fixed,invoice_reserve_cents=reserve)
            self.assertEqual(self.cycle([self.row])['hold_reason'],'budget_configuration')
            self.withdrawn()
        self.quota.assert_not_called()
    def test_denied(self):
        with patch.object(auth,'authorize',side_effect=auth.Denied()):
            self.assertEqual(self.cycle([self.row])['hold_reason'],'no_approved_peers')
        self.withdrawn()
        self.quota.assert_not_called()
    def test_signed(self):
        with patch.object(auth,'authorize',return_value=SimpleNamespace(subscription='sub_test',paid_until=self.now+600)),patch.object(auth,'verified_subscription',return_value={'items':{'data':[{'current_period_end':self.now+600}]}}):
            self.assertEqual(self.cycle([self.row])['hold_reason'],'quota_unavailable')
            self.withdrawn()
            self.now+=61
            self.quota.return_value={'state':'published'}
            self.assertEqual(self.cycle([self.row])['approved_peers'],1)
            self.assertIn('connection is still unverified',suite.quota_summary(self.root,self.now))
    def test_suite_limits(self):
        for count,room in [(20,-1186),(29,80),(30,221),(31,361)]:
            report=suite.totals([(i,str(i),str(i),999,840,1) for i in range(1,count+1)],4000,0)
            self.assertEqual(report['room_cents'],room)
            path=self.root/str(count)
            growth.init(path)
            result=growth.propose(path,Policy(4000,0,5000,200*GIB),now=self.now,stamp=self.now,
                accounts={i:840 for i in range(1,21)},devices={f'10.77.84.{i+1}':i for i in range(1,21)},
                included=0,used=0,account_cap=40000000000,block=67108864,
                meter=dict(month=growth.month(self.now),last_seen=self.now,gaps=0,eth_out=0),
                complete=True,included_start=True,all_transfer_billed=True,suite_room=room)
            self.assertEqual(len(result['bytes']),20 if count>=30 else 0)
            self.assertLessEqual(result['budget_cents'],max(0,room))
    def test_progression(self):
        path=self.root/'progress'
        growth.init(path)
        def step(count,net=840,legacy=False):
            self.now+=180
            m=suite.totals([(i,str(i),str(i),999,net if i>20 else 840,1) for i in range(1,count+1)],4000,0)
            return growth.propose(path,Policy(4000,0,5000,200*GIB),now=self.now,stamp=self.now,
                accounts={i:840 for i in range(1,21)},devices={f'10.77.84.{i+1}':i for i in range(1,21)},
                included=0,used=0,account_cap=40000000000,block=67108864,
                meter=dict(month=growth.month(self.now),last_seen=self.now,gaps=0,eth_out=0),
                complete=True,included_start=True,all_transfer_billed=True,suite_room=m['room_cents'],
                suite_totals=None if legacy else m)
        self.assertFalse(step(20,legacy=True)['bytes'])
        self.assertFalse(step(20)['bytes'])
        for n in range(21,30):self.assertFalse(step(n)['bytes'])
        self.assertEqual(step(30)['budget_cents'],206)
        result=step(31)
        self.assertEqual(set(result['bytes']),set(range(1,21)))
        self.assertEqual(result['budget_cents'],332)
        self.assertEqual(step(31,900)['budget_cents'],332)
        self.assertFalse(step(28)['bytes'])
        self.assertFalse(step(29,900)['bytes'])
        self.assertLessEqual(step(30,900)['budget_cents'],206)
        self.assertLessEqual(step(31,900)['budget_cents'],332)
    def test_signed_delivery(self):
        from . import simo_quota_delivery876 as delivery
        t=self.now
        _,binding=pub.config(self.c)
        signer=pub.Ed25519PrivateKey.generate()
        roster=[dict(enrollment={'uid':i},public_key=base64.b64encode(os.urandom(32)).decode(),
                     address=f'10.77.84.{i+1}') for i in range(1,21)]
        def authorize(_,row,*args,**kwargs):
            return SimpleNamespace(subscription='sub_'+str(row['uid']),paid_until=t+600)
        with patch.object(auth,'authorize',side_effect=authorize),patch.object(auth,'verified_subscription',return_value={'items':{'data':[{'current_period_end':t+600}]}}):
            lease=pub.issue(signer,roster,None,('vpn',),None,server_key=binding['server_key'],subnet=binding['subnet'],now=t)
        snapshot=dict(stamp=t,cost_stamp=t,provider_observed_at=t,costs_reconciled=True,refunds_reconciled=True,
            provider_reconciled=True,complete=True,fixed_cents=4000,other_direct_cents=0,unrecovered_losses_cents=0,
            included=0,used=0,all_transfer_billed888=True,roster=roster,rows=[x['enrollment'] for x in roster],
            devices={x['address']:x['enrollment']['uid'] for x in roster},account_cap=40000000000,block=67108864,
            meter=dict(month=growth.month(t),last_seen=t,gaps=0,eth_out=0),lookup=None,settled=None)
        ledger=self.root/'ledger'
        growth.init(ledger)
        path=self.root/'gateway-quota.json'
        totals=suite.totals([(i,str(i),str(i),999,840,1) for i in range(1,32)],4000,0)
        with patch.dict(os.environ,SIMO_VPN_PAID880='true'),patch('simo_vpn879.simo_vpn_budget869.paid_accounts',return_value={i:840 for i in range(1,21)}),patch.object(suite,'reconcile',return_value=totals):
            def publish():
                return delivery.publish(path,ledger,Policy(4000,0,5000,200*GIB),lambda:snapshot,signer,lease,binding,clock=lambda:t)
            self.assertEqual(publish()['accounts'],20)
            raw=path.read_bytes()
            self.assertEqual(len(delivery.unpack(raw,signer.public_key(),binding,t)[-1]),20)
            with self.assertRaises(ValueError):delivery.unpack(raw,signer.public_key(),binding,t+120)
            snapshot['provider_observed_at']=t-86400
            self.assertEqual(publish()['state'],'hold')
            self.assertFalse(path.exists())
