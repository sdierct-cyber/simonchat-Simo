"""Synthetic nft/ledger/HTTP tests. No firewall, network, or production state."""
import copy, io, json, os, tempfile, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import Mock, patch
from . import retirement903 as r, simo_growth873 as growth, simo_reconcile878 as recon
from .simo_vpn_budget869 import Policy,GIB

class Retirement(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.db=self.root/'quota.sqlite';growth.init(self.db);self.db.chmod(0o600)
        self.t=1797320000;self.now=self.t+120
        a={i:999 for i in range(1,21)}
        g=growth.propose(self.db,Policy(4000,0,5000,200*GIB),now=self.t,stamp=self.t,
            accounts=a,devices={f'10.77.84.{i+1}':i for i in a},included=1000*GIB,used=0,
            account_cap=40000000000,block=67108864,meter=dict(month=growth.month(self.t),last_seen=self.t,gaps=0,eth_out=0),complete=True,included_start=True)
        self.grants=g['bytes'];self.assertTrue(self.grants)
        self.data={'version':1,'stamp':self.t,'totals':[[uid,20] for uid in self.grants]}
    def finals(self):
        with closing(growth.connection(self.db)) as db:return db.execute('SELECT final FROM charges WHERE stamp=? ORDER BY uid',(self.t,)).fetchall()
    def test_exact_receipt_and_replay(self):
        r.settle_receipt(self.db,self.data,self.now);r.settle_receipt(self.db,self.data,self.now+1)
        self.assertEqual(self.finals(),[(20,)]*len(self.grants))
    def test_early_partial_overcap_and_conflicting_replay(self):
        cases=[(self.data,self.now-1),({**self.data,'totals':self.data['totals'][:-1]},self.now),
               ({**self.data,'totals':[[uid,self.grants[uid]+1] for uid in self.grants]},self.now)]
        for data,now in cases:
            with self.assertRaises(ValueError):r.settle_receipt(self.db,data,now)
            self.assertEqual(self.finals(),[(None,)]*len(self.grants))
        r.settle_receipt(self.db,self.data,self.now)
        with self.assertRaises(ValueError):r.settle_receipt(self.db,{**self.data,'totals':[[uid,0] for uid in self.grants]},self.now)
        self.assertEqual(self.finals(),[(20,)]*len(self.grants))
    def test_endpoint_auth_and_opt_in(self):
        c={'enabled':True,'quota877':True,'reconcile878':True,'meter_credential':'private','quota_ledger':str(self.db)}
        raw=r.canonical(self.data)
        def req(token='secret',enabled=True):
            status=[]
            env={'REQUEST_METHOD':'POST','HTTP_AUTHORIZATION':'Bearer '+token,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw)}
            with patch.object(recon,'read',return_value=json.dumps(c).encode()),patch.object(recon,'config',return_value=(self.root,{})),patch.object(recon,'read_credential',return_value='secret'),patch.dict(os.environ,SIMO_VPN_RETIRE903='true' if enabled else 'false'):
                recon.receive_retirement(env,lambda s,h:status.append(s),'fixture',lambda:self.now)
            return status[0]
        self.assertEqual(req('bad'),'404 Not Found');self.assertEqual(req(enabled=False),'404 Not Found')
        self.assertEqual(self.finals(),[(None,)]*len(self.grants))
        self.assertEqual(req(),'200 OK');self.assertEqual(req(),'200 OK')
        self.assertEqual(self.finals(),[(20,)]*len(self.grants))
    def test_queue_idempotent_and_network_failure_retains(self):
        r.queue(self.root,self.data);r.queue(self.root,self.data)
        p=self.root/f'retired903-{self.t}.json';self.assertTrue(p.exists())
        op=Mock();op.open.side_effect=OSError('offline')
        with patch('simo_vpn879.meter_agent879.read_token',return_value='fixture'):
            self.assertFalse(r.deliver_pending(self.root,'fixture',self.now,opener=op))
        self.assertTrue(p.exists());self.assertEqual(self.finals(),[(None,)]*len(self.grants))

class Kernel(unittest.TestCase):
    def setUp(self):
        self.groups=[(1,100,['10.77.84.2']),(2,100,['10.77.84.3'])];self.port=51820
        self.quota=[{'table':{'family':'inet','name':r.TABLE,'handle':1}}]
        for i,(name,cap,used) in enumerate([('u1',100,3),('u2',100,0),('wire894',200,5)],2):
            self.quota.append({'quota':{'family':'inet','table':r.TABLE,'name':name,'handle':i,'bytes':cap,'used':used,'inv':False}})
        self.quota += [{'chain':{'family':'inet','table':r.TABLE,'name':n,'handle':i+10}} for i,n in enumerate(('forward','egress894'))]
        self.quota += [{'rule':{'family':'inet','table':r.TABLE,'chain':n,'handle':i+20,'expr':[{'accept':None}]}} for i,n in enumerate(('forward','egress894'))]
        self.guard=[{'table':{'family':'inet','name':r.GUARD,'handle':30}}]
        self.applied=False;self.damage=None
    def run_nft(self,args,*,data=None):
        if args[0]=='-j':return json.dumps({'nftables':self.quota if args[-1]==r.TABLE else self.guard})
        if args[0]=='--check':return ''
        self.applied=True
        freeze=[{'rule':{'family':'inet','table':r.TABLE,'chain':chain,'handle':i+100,'comment':r.TAG,'expr':expr}} for i,(chain,expr) in enumerate(r._expected_freeze(self.port))]
        self.quota[6:6]=freeze
        if self.damage=='late':self.quota.append(self.quota.pop(6))
        if self.damage=='wrong':self.quota[6]['rule']['expr']=[{'accept':None}]
        if self.damage=='counter':self.quota[1]['quota']['used']=0
        return ''
    def test_counters_only_after_freeze(self):
        p=r.capture(self.run_nft,self.groups,self.port)
        self.quota[1]['quota']['used']=7;self.quota[3]['quota']['used']=10
        out=r.retire(self.run_nft,p,100)
        self.assertTrue(self.applied);self.assertEqual(out['totals'],[[1,17],[2,10]])
    def test_changed_handle_no_credit(self):
        p=r.capture(self.run_nft,self.groups,self.port);self.quota[1]['quota']['handle']=99
        with self.assertRaises(ValueError):r.retire(self.run_nft,p,100)
        self.assertFalse(self.applied)
    def test_bad_freeze_or_counter_regression_no_credit(self):
        initial=copy.deepcopy(self.quota)
        for mode in ('late','wrong','counter'):
            self.quota=copy.deepcopy(initial);self.damage=mode
            p=r.capture(self.run_nft,self.groups,self.port)
            with self.assertRaises(ValueError):r.retire(self.run_nft,p,100)
    def test_missing_counter_no_credit(self):
        del self.quota[1]['quota']['used']
        with self.assertRaises(ValueError):r.capture(self.run_nft,self.groups,self.port)
