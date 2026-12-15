"""Synthetic meter continuity and live quota drift tests. No live traffic."""
import datetime as dt, hashlib, io, json, os, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from . import counter_evidence903 as e, simo_reconcile878 as r
from .simo_growth873 import month
from .simo_meter_common878 import month_start
from . import test_retirement903 as retirement_tests
from .retirement903 import capture,verify_applied

EPOCH='12345678-1234-1234-1234-123456789abc:2:7'
T=int(dt.datetime(2026,12,15,12,tzinfo=dt.timezone.utc).timestamp())

def meter(t=T,first=T-100,used=100):
    return dict(month=month(t),first_seen=first,last_seen=t,eth_out=used,tun_tx=1,tun_rx=2,gaps=0)
def proof(t=T,sample=150,current=155,epoch=EPOCH):
    return dict(version=1,epoch=epoch,sample_at=t,observed_at=t,sample_tx=sample,current_tx=current)

class CounterEvidence(unittest.TestCase):
    def setUp(self):
        self.m=meter();self.e=proof();self.record=e.advance(self.m,self.e,T)
        self.p=dict(initial_month=month(T),initial_meter_first_seen=T-100,team_used_upper_bytes=50,unmetered_upper_bytes=5)
    def test_exact_baseline_and_lag(self):
        self.assertTrue(e.bound(self.m,self.p,T,self.record))
        self.assertEqual(self.record['observed_unaccounted_bytes'],50)
        self.assertEqual(self.record['unsampled_bytes'],5)
    def test_bounds_not_silently_increased(self):
        for k in ('team_used_upper_bytes','unmetered_upper_bytes'):
            with self.subTest(k=k),self.assertRaises(ValueError):e.bound(self.m,dict(self.p,**{k:self.p[k]-1}),T,self.record)
    def test_stale_or_mismatched_proof_denied(self):
        with self.assertRaises(ValueError):e.bound(self.m,self.p,T+61,self.record)
        with self.assertRaises(ValueError):e.bound(meter(T+1),self.p,T+1,self.record)
    def test_same_month_continuity(self):
        m=meter(T+10,used=110);p=proof(T+10,160,165)
        self.assertTrue(e.bound(m,self.p,T+10,e.advance(m,p,T+10,self.record)))
        for change in (dict(sample_tx=161),dict(epoch=EPOCH[:-1]+'8'),dict(current_tx=159)):
            with self.subTest(change=change),self.assertRaises(ValueError):e.advance(m,dict(p,**change),T+10,self.record)
    def test_rollover_conservative_and_no_bootstrap(self):
        t=int(dt.datetime(2027,1,1,tzinfo=dt.timezone.utc).timestamp());old=meter(t-20,used=100)
        prior=e.advance(old,proof(t-20,150,155),t-20)
        m=meter(t+30,first=t+10,used=20);p=proof(t+30,180,185)
        result=e.advance(m,p,t+30,prior)
        self.assertEqual(result['observed_unaccounted_bytes'],10)
        self.assertTrue(e.bound(m,self.p,t+30,result))
        with self.assertRaises(ValueError):e.bound(m,self.p,t+30,e.advance(m,p,t+30))
        with self.assertRaises(ValueError):e.advance(m,p,t+30,self.record)
    def test_sqlite_snapshot_and_epoch_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/'m.sqlite'
            with sqlite3.connect(db) as c:
                c.execute('CREATE TABLE samples(t INTEGER,epoch TEXT,a INTEGER,b INTEGER,c INTEGER)')
                c.execute('INSERT INTO samples VALUES(?,?,?,?,?)',(T,EPOCH,150,1,2))
                c.execute('CREATE TABLE totals(month TEXT,first_seen INTEGER,last_seen INTEGER,eth_out INTEGER,tun_tx INTEGER,tun_rx INTEGER,gaps INTEGER)')
                c.execute('INSERT INTO totals VALUES(?,?,?,?,?,?,?)',tuple(self.m.values()))
            self.assertEqual(e.capture(db,clock=lambda:T,observe=lambda:(EPOCH,155)),(self.m,self.e))
            with self.assertRaises(ValueError):e.capture(db,clock=lambda:T,observe=lambda:(EPOCH[:-1]+'9',155))
    def test_receiver_records_proof_and_legacy_does_not_refresh_it(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(r,'config',return_value=(root,{})):
                r.receive({},self.m,T,evidence=self.e)
                stored=r.load(root/e.FILE)
                self.assertTrue(e.bound(self.m,self.p,T,stored))
                later=meter(T+10,used=110);r.receive({},later,T+10)
                with self.assertRaises(ValueError):e.bound(later,self.p,T+10,r.load(root/e.FILE))
                r.receive({},meter(T+20,used=120),T+20,evidence=proof(T+20,170,175))
                self.assertTrue(e.bound(meter(T+20,used=120),self.p,T+20,r.load(root/e.FILE)))
    def test_receiver_rejects_counter_reset_without_advancing_meter(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(r,'config',return_value=(root,{})):
                r.receive({},self.m,T,evidence=self.e)
                with self.assertRaises(ValueError):r.receive({},meter(T+10,used=110),T+10,evidence=proof(T+10,161,165))
                self.assertEqual(r.load(root/'meter878.json'),self.m)

    def test_authenticated_transport_full_envelope(self):
        from . import meter_agent879 as agent
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);c={'enabled':True,'reconcile878':True,'meter_credential':'private','state_dir':str(root)}
            server=r.mount(lambda env,start:[], 'fixture',clock=lambda:T)
            def dispatch(req):
                raw=req.data;status=[]
                env={'PATH_INFO':r.PATH,'REQUEST_METHOD':'POST','HTTP_AUTHORIZATION':req.headers['Authorization'],'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw)}
                response=server(env,lambda a,b:status.append(a))
                res=Mock();res.status=int(status[0].split()[0]);res.geturl.return_value=r.URL;res.read.return_value=b''.join(response)
                cm=Mock();cm.__enter__=Mock(return_value=res);cm.__exit__=Mock(return_value=False);return cm
            opener=Mock();opener.open.side_effect=lambda req,timeout:dispatch(req)
            with patch.object(r,'read',side_effect=lambda p,n:json.dumps(c).encode() if p=='fixture' else Path(p).read_bytes()),patch.object(r,'config',return_value=(root,{})),patch.object(r,'read_credential',return_value='secret'),patch.object(agent,'read_token',return_value='wrong'),patch.object(e,'capture',return_value=(self.m,self.e)),patch('simo_vpn879.billing_watch.schedule'):
                with self.assertRaises(ValueError):agent.push('fixture','fixture',clock=lambda:T,opener=opener,counter_evidence=True)
                self.assertFalse((root/e.FILE).exists())
                with patch.object(agent,'read_token',return_value='secret'):
                    self.assertEqual(agent.push('fixture','fixture',clock=lambda:T,opener=opener,counter_evidence=True)['state'],'reported')
                    self.assertTrue(e.bound(self.m,self.p,T,r.load(root/e.FILE)))


class WorkerReuse(unittest.TestCase):
    def test_same_grant_kernel_drift_closes_without_refill(self):
        from . import simo_quota_worker877 as worker, simo_vpn_enforce874 as enforce
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);root.chmod(0o700)
            mark=root/'quota-high-water.sqlite';enforce.initialize(mark);enforce.consume(mark,T)
            key=root/'verification.key';key.write_bytes(b'x'*32);key.chmod(0o600)
            raw=b'synthetic signed grant';boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            prior={'state':'quota_applied','stamp':T,'expires_at':T+120,'boot':boot,'digest':hashlib.sha256(raw).hexdigest(),'gate_proof903':{'fixture':True}}
            status=root/'quota876-status.json';status.write_text(json.dumps(prior));status.chmod(0o600)
            cfg=dict(enabled=True,dedicated=True,quota876=True,interface='simo0',network='10.77.84.0/24',state_dir=str(root),server_key='fixture',capacity=20,verification_key=str(key),delivery_credential='fixture')
            groups=[(1,100,['10.77.84.2'])];nft=Mock();enforcer=Mock();reconciler=Mock()
            with patch.object(worker,'unpack',return_value=(b'lease',b'grant',T,T+120,groups)),patch.object(worker,'Ed25519PublicKey'),patch.object(worker,'replace') as close,patch('simo_vpn879.simo_live_gate877._wg_port894',return_value=51820),patch('simo_vpn879.retirement903.verify_applied',side_effect=ValueError('counter reset')) as verify:
                out=worker.cycle(cfg,clock=lambda:T+30,fetcher=lambda _:raw,runner=nft,verify_interface=lambda _:None,reconcile=reconciler,enforcer=enforcer)
                self.assertEqual(out['state'],'hold');close.assert_called_once_with([],0,nft);verify.assert_called_once();enforcer.assert_not_called();reconciler.assert_not_called()


class GateContinuity(unittest.TestCase):
    def setUp(self):
        self.fixture=retirement_tests.Kernel();self.fixture.setUp();self.f=self.fixture
        self.proof=capture(self.f.run_nft,self.f.groups,self.f.port)
    def test_recheck_records_progress_without_refill(self):
        self.f.quota[1]['quota']['used']=8
        p=verify_applied(self.f.run_nft,self.proof,self.f.groups,self.f.port)
        self.assertEqual(p['initial_used']['u1'],8)
        self.assertFalse(self.f.applied)
        self.f.quota[1]['quota']['used']=7
        with self.assertRaises(ValueError):verify_applied(self.f.run_nft,p,self.f.groups,self.f.port)
    def test_recreated_table_or_port_rejected(self):
        with self.assertRaises(ValueError):verify_applied(self.f.run_nft,self.proof,self.f.groups,51821)
        self.f.quota[0]['table']['handle']=99
        with self.assertRaises(ValueError):verify_applied(self.f.run_nft,self.proof,self.f.groups,self.f.port)
