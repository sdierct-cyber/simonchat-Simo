"""Synthetic nft and authenticated envelope tests; never change a live interface."""
import copy,json, tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from . import egress_envelope903 as e, counter_evidence903 as c
from .test_counter_evidence903 import meter,proof,T


def kernel():
    t={'family':'netdev','name':e.TABLE,'handle':1}
    base={'family':'netdev','table':e.TABLE}
    chain=dict(base,name=e.CHAIN,handle=2,type='filter',hook='egress',prio=100,policy='accept',dev='eth0')
    rule=dict(base,chain=e.CHAIN,handle=3,expr=[{'limit':{'rate':64,'rate_unit':'kbytes','per':'second','burst':64,'burst_unit':'kbytes','inv':True}},{'drop':None}])
    return {'nftables':[{'table':t},{'chain':chain},{'rule':rule}]}


def read(doc):return lambda _:json.dumps(doc)

class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.doc=kernel();self.guard=e.inspect(read(self.doc));self.m=meter();self.raw=proof()
        self.p=dict(initial_month=self.m['month'],initial_meter_first_seen=self.m['first_seen'],team_used_upper_bytes=50,unmetered_upper_bytes=self.guard['window_upper_bytes']+5)
    def v2(self,**kw):return dict(self.raw,version=2,egress_envelope=self.guard,**kw)
    def test_kernel_check_only(self):
        runner=Mock();out=e.check_candidate(65536,65536,runner)
        runner.assert_called_once_with(['--check','--file','-'],data=e.rules(65536,65536))
        self.assertFalse(out['rule_installed']);self.assertFalse(out['invoice_cap_guaranteed'])
        self.assertEqual(out['window_upper_bytes'],self.guard['window_upper_bytes'])
        self.assertIn('hook egress device "eth0"',e.rules(65536,65536))
        self.assertNotIn('delete',e.rules(65536,65536))
    def test_nonapproved_bounds_denied(self):
        for rate,burst in [(0,65536),(65535,65536),(65536,0),(100000001,65536),(True,65536)]:
            with self.subTest(rate=rate,burst=burst),self.assertRaises(ValueError):e.rules(rate,burst)
        with self.assertRaises(ValueError):e.approved(self.guard,self.guard['window_upper_bytes']-1)
    def test_kernel_drift_denied(self):
        for edit in (lambda d:d['nftables'][1]['chain'].update(dev='eth1'),
                     lambda d:d['nftables'][1]['chain'].update(hook='ingress'),
                     lambda d:d['nftables'][2]['rule']['expr'][0]['limit'].update(inv=False),
                     lambda d:d['nftables'][2]['rule']['expr'][0]['limit'].update(rate_unit='packets'),
                     lambda d:d['nftables'].append(copy.deepcopy(d['nftables'][2]))):
            doc=copy.deepcopy(self.doc);edit(doc)
            with self.assertRaises(ValueError):e.inspect(read(doc))
    def legacy_snapshot(self):
        doc=copy.deepcopy(self.doc);del doc['nftables'][1]['chain']['dev']
        doc['nftables'][1]['chain']['handle']=1
        doc['nftables'][2]['rule']['handle']=2
        doc['nftables'].insert(0,{'metainfo':{'version':'1.0.9','release_name':'Old Doc Yak #3','json_schema_version':1}})
        raw='table netdev simo_egress903 { # handle 1\n chain public_out { # handle 1\n type filter hook egress device "eth0" priority 100; policy accept;\n limit rate over 64 kbytes/second burst 64 kbytes drop # handle 2\n }\n}'
        return doc,raw
    def test_actual_gateway_json_and_text(self):
        doc,raw=self.legacy_snapshot();runner=Mock(side_effect=[json.dumps(doc),raw,json.dumps(doc)])
        got=e.inspect(runner)
        doc['nftables'][2]['chain']['dev']='eth0'
        self.assertEqual(got,e.inspect(read(doc)))
        self.assertEqual(runner.call_count,3)
    def test_missing_device_with_wrong_text_denied(self):
        doc,raw=self.legacy_snapshot()
        for bad in (raw.replace('eth0','eth1'),raw.replace('64 kbytes/second','65 kbytes/second'),raw.replace('drop # handle 2','drop # handle 3'),raw.replace('policy accept;','policy accept; counter')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):e.inspect(Mock(side_effect=[json.dumps(doc),bad]))
    def test_changed_json_after_text_denied(self):
        doc,raw=self.legacy_snapshot();new=copy.deepcopy(doc);new['nftables'][3]['rule']['handle']=9
        with self.assertRaises(ValueError):e.inspect(Mock(side_effect=[json.dumps(doc),raw,json.dumps(new)]))
    def test_missing_device_and_missing_text_denied(self):
        doc,_=self.legacy_snapshot()
        with self.assertRaises(ValueError):e.inspect(Mock(side_effect=[json.dumps(doc),'']))
    def test_recreated_rule_changes_fingerprint(self):
        doc=copy.deepcopy(self.doc);doc['nftables'][2]['rule']['handle']=8
        self.assertNotEqual(self.guard,e.inspect(read(doc)))
    def test_legacy_receipt_cannot_authorize(self):
        rec=c.advance(self.m,self.raw,T)
        self.assertTrue(c.bound(self.m,self.p,T,rec))
        with self.assertRaises(ValueError):c.bound(self.m,self.p,T,rec,require_envelope=True)
    def test_measured_and_future_window_reserved_together(self):
        rec=c.advance(self.m,self.v2(),T)
        self.assertTrue(c.bound(self.m,self.p,T,rec,require_envelope=True))
        with self.assertRaises(ValueError):c.bound(self.m,dict(self.p,unmetered_upper_bytes=self.guard['window_upper_bytes']+4),T,rec,require_envelope=True)
    def test_downgrade_or_replacement_denied(self):
        rec=c.advance(self.m,self.v2(),T);m=meter(T+10,used=110)
        p=proof(T+10,sample=160,current=165)
        with self.assertRaises(ValueError):c.advance(m,p,T+10,rec)
        p.update(version=2,egress_envelope=dict(self.guard,fingerprint='b'*64))
        with self.assertRaises(ValueError):c.advance(m,p,T+10,rec)
    def test_capture_detects_rule_replacement(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/'m.sqlite'
            from contextlib import closing
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute('CREATE TABLE samples(t INTEGER,epoch TEXT,a INTEGER,b INTEGER,c INTEGER)')
                conn.execute('INSERT INTO samples VALUES(?,?,?,?,?)',(T,self.raw['epoch'],150,1,2))
                conn.execute('CREATE TABLE totals(month TEXT,first_seen INTEGER,last_seen INTEGER,eth_out INTEGER,tun_tx INTEGER,tun_rx INTEGER,gaps INTEGER)')
                conn.execute('INSERT INTO totals VALUES(?,?,?,?,?,?,?)',tuple(self.m.values()))
            kw=dict(clock=lambda:T,observe=lambda:(self.raw['epoch'],155))
            self.assertEqual(c.capture(db,**kw,envelope_reader=lambda:self.guard)[1],self.v2())
            with self.assertRaises(ValueError):c.capture(db,**kw,envelope_reader=Mock(side_effect=[self.guard,dict(self.guard,fingerprint='b'*64)]))
    def test_egress_switch_without_counter_switch_fails(self):
        from . import meter_agent879 as agent
        with self.assertRaises(ValueError):agent.push('not-read','not-read',egress_envelope=True)

    def test_gateway_drift_closes_before_fetch(self):
        from . import simo_quota_worker877 as worker
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);root.chmod(0o700)
            cfg=dict(enabled=True,dedicated=True,quota876=True,interface='simo0',network='10.77.84.0/24',state_dir=str(root),server_key='fixture',capacity=20,egress_envelope903=self.guard)
            fetch=Mock();runner=Mock(side_effect=OSError('missing rule'))
            with patch.object(worker,'replace') as close:
                out=worker.cycle(cfg,clock=lambda:T,fetcher=fetch,runner=runner,verify_interface=lambda _:None)
            self.assertEqual(out['state'],'hold');fetch.assert_not_called();close.assert_called_once_with([],0,runner)

if __name__=='__main__':unittest.main()
