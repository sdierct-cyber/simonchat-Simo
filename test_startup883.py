"""Offline only. Temporary databases and synthetic Stripe responses."""
import base64
import os
import json
from copy import deepcopy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import simo_security_billing816 as billing
from . import simo_growth873 as growth, gateway_lease834 as lease
from . import simo_quota_delivery876 as delivery
from .simo_vpn_budget869 import Policy, GIB
from .simo_stripe_settlement876 import net_receipts

class Startup(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/'ledger'
        growth.init(self.db)
        self.t=1797142034
        self.p=Policy(4000,0,5000,200*GIB)

    def args(self,n=1,net=840):
        return dict(now=self.t,stamp=self.t,accounts={i:net for i in range(1,n+1)},
            devices={'10.77.84.'+str(i+1):i for i in range(1,n+1)},
            included=300*GIB,used=GIB,account_cap=40000000000,block=GIB,
            meter=dict(month=growth.month(self.t),last_seen=self.t,gaps=0,eth_out=GIB),
            complete=True,included_start=True)

    def run_case(self,n=1,net=840,**kwargs):
        a=self.args(n,net)
        a.update(kwargs)
        self.t+=180
        return growth.propose(self.db,self.p,**a)

    def test_first(self):
        r=self.run_case()
        self.assertEqual((r['bytes'],r['reason'],r['budget_cents']),({},'margin_hold',0))
        self.assertFalse(r['startup_margin_exception'])

    def test_unpaid(self):
        self.assertFalse(self.run_case(0)['bytes'])
        self.assertFalse(self.run_case(accounts={})['bytes'])

    def test_boundary(self):
        self.assertFalse(self.run_case(included=201*GIB)['bytes'])
        self.assertFalse(self.run_case(included=201*GIB+100)['bytes'])
        # Exactly 80 bytes available after the overhead reserve, funded at zero overage budget.
        self.db=self.root/'funded-boundary'; growth.init(self.db)
        r=self.run_case(20,net=700,included=201*GIB+100, suite_room=0)
        self.assertEqual(sum(r['bytes'].values()),80)
        self.assertFalse(self.run_case(20,net=700,included=201*GIB+100,suite_room=0)['bytes'])

    def test_hold(self):
        for k in [dict(complete=False),dict(used=0),dict(included=0),
                  dict(account_cap=40000000001),dict(devices={})]:
            with self.assertRaises(ValueError): self.run_case(**k)
        for field,value in [('gaps',1),('last_seen',1)]:
            m=self.args()['meter']
            m[field]=value
            with self.assertRaises(ValueError): self.run_case(meter=m)

    def test_no_fallback_from_untrusted_input(self):
        self.assertFalse(self.run_case(included_start=False)['bytes'])

    def test_growth_and_churn(self):
        self.assertEqual(self.run_case(15)['budget_cents'],0)
        a=self.run_case(16)
        self.assertEqual(a['budget_cents'],32)
        b=self.run_case(20)
        self.assertGreater(b['budget_cents'],32)
        self.assertGreaterEqual(b['modeled_margin_bps'],7000)
        self.assertEqual(self.run_case(20,899)['budget_cents'],b['budget_cents'])
        c=self.run_case(1)
        self.assertEqual(c['budget_cents'],0)
        self.assertFalse(c['bytes'])
        self.assertFalse(self.run_case(0)['bytes'])

    def test_account_max(self):
        r=self.run_case(20,net=999,block=40000000000,included=2000*GIB)
        self.assertEqual(r['bytes'][1],40000000000)
        self.assertNotIn(1,self.run_case(20,net=999,included=2000*GIB)['bytes'])

    def test_costs(self):
        self.p=Policy(4000,2000,5000,200*GIB)
        self.assertEqual(self.run_case(20)['budget_cents'],0)

    def test_signed_publication(self):
        t=self.t
        signer=Ed25519PrivateKey.generate()
        key=lambda i:base64.b64encode(bytes([i])*32).decode()
        binding=dict(server_key=key(1),subnet='10.77.84.0/24',capacity=20)
        email='paid@example.invalid'
        path=self.root/'billing.db'
        token='x'*22
        with billing.dbopen(path,create=True) as db:
            db.execute('INSERT INTO accounts(uid,email,customer,subscription,binding,status,paid_until) VALUES(?,?,?,?,?,?,?)',
                       (1,email,'cus_A','sub_A',token,'active',t+5000))
        e=dict(uid=1,email=email,subject='abc',adult=True,verified=True,approved=True,
               consent=True,feature='vpn',expires=t+5000)
        roster=[dict(enrollment=e,public_key=key(2),address='10.77.84.2'),
                dict(enrollment=dict(e,uid=2,consent=False),public_key=key(3),address='10.77.84.3')]
        price=dict(id='price_A',currency='usd',unit_amount=999,livemode=True,
                   recurring=dict(interval='month',interval_count=1,usage_type='licensed'))
        invoice=dict(id='in_A',customer='cus_A',amount_paid=999,status='paid',amount_remaining=0,
                     livemode=True,currency='usd',tax=0,total=999,paid_out_of_band=False,
                     starting_balance=0,ending_balance=0,post_payment_credit_notes_amount=0,
                     pre_payment_credit_notes_amount=0)
        bt=dict(status='available',source='ch_A',currency='usd',type='charge',amount=999,fee=59,net=940)
        ch=dict(id='ch_A',invoice='in_A',customer='cus_A',status='succeeded',paid=True,captured=True,
                livemode=True,currency='usd',amount=999,amount_captured=999,refunded=False,
                amount_refunded=0,disputed=False,balance_transaction=bt)
        invoice['charge']=ch
        sub=dict(id='sub_A',customer='cus_A',livemode=True,status='active',current_period_end=t+5000,
                 latest_invoice=invoice,metadata=dict(simo_product='security_plus',simo_security_binding=token),
                 items=dict(has_more=False,data=[dict(price=price,quantity=1)]))
        # 40 paid suite accounts, only 20 enrolled VPN devices. This exercises
        # the actual suite gross margin with a $1 invoice reserve; no mocked margin.
        roster=[]; subscriptions={}; invoices={}; users={}
        with billing.dbopen(path) as db:
            db.execute('DELETE FROM accounts')
            for uid in range(1,41):
                email=f'paid{uid}@example.invalid'; customer=f'cus_{uid}'; subid=f'sub_{uid}'; invid=f'in_{uid}'; chargeid=f'ch_{uid}'; bind=token+str(uid)
                db.execute('INSERT INTO accounts(uid,email,customer,subscription,binding,status,paid_until) VALUES(?,?,?,?,?,?,?)',(uid,email,customer,subid,bind,'active',t+5000))
                su=deepcopy(sub); iv=su['latest_invoice']; charge=iv['charge']
                su.update(id=subid,customer=customer); su['metadata']['simo_security_binding']=bind; iv.update(id=invid,customer=customer); charge.update(id=chargeid,invoice=invid,customer=customer); charge['balance_transaction']['source']=chargeid
                subscriptions[subid]=su; invoices[invid]=iv; users[email]=dict(id=uid,google_sub='abc')
                if uid<=20:
                    roster.append(dict(enrollment=dict(e,uid=uid,email=email),public_key=key(uid+1),address='10.77.84.'+str(uid+1)))
        path.chmod(0o600)
        lookup=users.get; retrieve=subscriptions.__getitem__
        snap=self.args(20)
        # Exercise the proposed standing all-billed path: never credit free transfer.
        snap.update(included=0,all_transfer_billed888=True)
        snap.update(roster=roster,rows=[x['enrollment'] for x in roster],lookup=lookup,retrieve=retrieve,suite_retrieve=retrieve,
                    settled=lambda i:net_receipts(i,invoices[i],reserve_cents=100),
                    provider_reconciled=True,costs_reconciled=True,refunds_reconciled=True,
                    provider_observed_at=t,cost_stamp=t,fixed_cents=4000,other_direct_cents=0,unrecovered_losses_cents=0)
        target=self.root/'grant'
        costs=json.dumps(dict(month='standing',reviewed=True,no_new_paid_services=True,browser_cents=0,family_cents=0,antivirus_cents=0,other_cents=0))
        with patch.object(billing,'config',return_value=('live',None,None,{'monthly':'price_A'},path,'')), patch.dict(os.environ,SIMO_OWNER_EMAIL='owner@example.invalid',SIMO_SUITE_COSTS=costs,SIMO_VPN_PAID880='true'):
            def publish():
                raw=lease.issue(signer,roster,lookup,('vpn',),retrieve,server_key=key(1),subnet=binding['subnet'],now=t)
                return delivery.publish(target,self.db,self.p,lambda:snap,signer,raw,binding,clock=lambda:t)
            # Real signed grant + live-account fixture path: fail serialization
            # before publication, then prove only that reservation was released.
            with patch.object(delivery,'pack',side_effect=ValueError('synthetic packing failure')):
                self.assertEqual(publish()['state'],'hold')
            with growth.connection(self.db) as db:
                rows=db.execute('SELECT reserved,final FROM charges WHERE stamp=?',(t,)).fetchall()
                self.assertEqual(len(rows),20)
                self.assertTrue(all(reserved==GIB and final==0 for reserved,final in rows))
            self.assertFalse(target.exists())
            t+=1
            snap.update(stamp=t,cost_stamp=t,provider_observed_at=t)
            self.assertEqual(publish()['state'],'published')
            groups=delivery.unpack(target.read_bytes(),signer.public_key(),binding,t)[-1]
            self.assertEqual(len(groups),20); self.assertEqual(groups[0],(1,GIB,['10.77.84.2']))
            first=subscriptions['sub_1']; first_charge=first['latest_invoice']['charge']
            for obj,k,v in [(first_charge,'refunded',True),(first_charge['balance_transaction'],'status','pending'),(first,'status','canceled'),
                            (snap,'provider_reconciled',False),(snap,'cost_stamp',1)]:
                t+=1
                snap.update(stamp=t,cost_stamp=t,provider_observed_at=t)
                with patch.dict(obj,{k:v}):
                    self.assertEqual(publish()['state'],'hold')
                    self.assertFalse(target.exists())

    def test_growth_sweep(self):
        for net in (1,500,800,840,899,999):
            for allowance in (150,201,301):
                self.db=self.root/f'{net}-{allowance}.db'
                growth.init(self.db)
                previous=last=0
                for n in list(range(21))+list(range(19,-1,-1)):
                    r=self.run_case(n,net,included=allowance*GIB)
                    budget=r['budget_cents']
                    self.assertLessEqual(budget,max(0,n*net*30//100-4000))
                    self.assertLessEqual(budget,min(5000,n*net*15//100))
                    if n<=previous:
                        self.assertLessEqual(budget,last)
                    if not budget and allowance<=201:
                        self.assertFalse(r['bytes'])
                    if not n:
                        self.assertFalse(r['bytes'])
                    if budget:
                        self.assertGreaterEqual(r['modeled_margin_bps'],7000)
                    last=budget
                    previous=n
