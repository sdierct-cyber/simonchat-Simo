import json, os, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import simo_security_billing816 as b
from simo_identity_consent863 import initialize,change,view,connect,current,Denied
from simo_identity_monitor863 import Monitor
from simo_identity_worker863 import cycle,limits

@unittest.skipUnless(hasattr(os,'geteuid'),'Linux private-file pilot tests')
class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.p=Path(tmp.name)
        self.email='pilot@example.invalid';self.subject='subj1';self.user={'id':1,'google_sub':self.subject};self.now=1000
        self.e=dict(uid=1,email=self.email,subject=self.subject,feature='identity',approved=True,verified=True,adult=True,consent=True,expires=200000)
        self.prices={'monthly':'price_liveM','annual':'price_liveY'}
        self.billing=self.p/'simo-security-billing-live.db'
        cfg=('live','unused','unused',self.prices,self.billing,'https://simonchat.ai')
        with b.dbopen(self.billing,create=True) as db:db.execute('INSERT INTO accounts(uid,email,binding,customer,subscription,status,paid_until) VALUES(?,?,?,?,?,?,?)',(1,self.email,'binding_123456789012345','cus_1','sub_1','active',300000))
        for name,value in [('config',cfg),('owner',False)]:
            p=patch.object(b,name,return_value=value);p.start();self.addCleanup(p.stop)
        self.sub=dict(id='sub_1',customer='cus_1',livemode=True,status='active',metadata={'simo_security_binding':'binding_123456789012345','simo_product':'security_plus'},items={'has_more':False,'data':[dict(quantity=1,current_period_end=300000,price=dict(id='price_liveM',active=True,livemode=True,currency='usd',unit_amount=999,recurring=dict(interval='month',interval_count=1,usage_type='licensed')))]},latest_invoice={'status':'paid'})
        self.monitor=Monitor(self.p/'monitor.db',enabled=True,daily=2,monthly=3);self.monitor.path.chmod(0o600);initialize(self.monitor.path)
        self.roster=self.p/'roster.json';self.config=self.p/'config.json'
        self.c=dict(customer_consent863=True,enabled=True,provider_terms_approved=True,db=str(self.monitor.path),roster=str(self.roster))
        self.write(self.roster,[self.e]);self.write(self.config,self.c);self.calls=[]
    def write(self,p,v):p.write_text(json.dumps(v));p.chmod(0o600)
    def lookup(self,email):return self.user if email==self.email else None
    def enroll(self):return change(self.config,self.email,self.subject,self.lookup,'enroll',now=self.now)
    def withdraw(self):return change(self.config,self.email,self.subject,self.lookup,'withdraw',now=self.now)
    def status(self):return view(self.config,self.email,self.subject,self.lookup,now=self.now)
    def run_cycle(self,breach=None,rows=None):
        def stripe(s):self.calls.append('stripe');return self.sub
        def default_breach(*args):self.calls.append('breach');return 'exposed',2
        return cycle(self.monitor,[self.e] if rows is None else rows,self.lookup,stripe,'mock',now=self.now,breach=breach or default_breach)
    def attempts(self):
        with closing(self.monitor.connect()) as db:return db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]
    def test_no_implicit_consent(self):self.assertEqual(self.status()['state'],'not_enrolled');self.assertEqual(self.run_cycle()['denied'],1);self.assertEqual(self.calls,[]);self.assertEqual(self.attempts(),0)
    def test_enroll_result(self):
        self.assertEqual(self.enroll(),'enrolled');self.assertEqual(self.status()['state'],'not_checked');self.assertEqual(self.run_cycle()['checked'],1);self.assertEqual(self.status()['count'],2);self.assertEqual(self.attempts(),1)
    def test_withdraw_preserves_budget(self):
        self.enroll();self.run_cycle();self.withdraw();self.assertEqual(self.status()['state'],'not_enrolled');self.assertEqual(self.monitor.read_status('1',now=self.now)['state'],'not_checked');self.run_cycle();self.assertEqual(self.calls,['stripe','breach']);self.assertEqual(self.attempts(),1)
    def test_withdraw_inflight(self):
        self.enroll()
        def breach(*args):self.withdraw();return 'exposed',2
        self.assertEqual(self.run_cycle(breach)['checked'],0);self.assertEqual(self.status()['state'],'not_enrolled');self.assertEqual(self.monitor.read_status('1',now=self.now)['state'],'not_checked');self.assertEqual(self.attempts(),1)
    def test_withdraw_during_stripe(self):
        self.enroll()
        def stripe(s):self.withdraw();return self.sub
        result=cycle(self.monitor,[self.e],self.lookup,stripe,'mock',now=self.now,breach=lambda *a:self.fail('No breach call after withdrawal'))
        self.assertEqual(result['checked'],0);self.assertEqual(self.attempts(),0)
    def test_reenrollment_generation(self):
        self.enroll()
        with connect(self.monitor.path) as db:gen=current(db,'1',self.subject)[1]
        self.withdraw();self.enroll()
        with connect(self.monitor.path) as db:self.assertNotEqual(current(db,'1',self.subject)[1],gen)
        row=dict(account='1',email=self.email,subject=self.subject,generation=gen,verified=True,adult=True,consent=True,entitled=True,expires=200000)
        self.assertEqual(self.monitor.tick(row,'key',now=self.now,retrieve=lambda *a:self.fail('Old consent must fail'))['state'],'withdrawn')
    def test_idempotent_enrollment(self):
        self.enroll();self.run_cycle();self.enroll();self.assertEqual(self.status()['count'],2);self.assertEqual(self.attempts(),1)
    def test_wrong_subject(self):
        self.enroll();self.assertRaises(Denied,change,self.config,self.email,'other',self.lookup,'withdraw',now=self.now);self.assertTrue(self.status()['enrolled'])
    def test_not_approved(self):
        self.write(self.roster,[dict(self.e,approved=False)]);self.assertRaises(Denied,self.enroll);self.assertFalse(self.status()['can_enroll'])
    def test_minor(self):self.write(self.roster,[dict(self.e,adult=False)]);self.assertRaises(Denied,self.enroll)
    def test_cancelled_withdraw_available(self):
        self.enroll();self.run_cycle()
        with b.dbopen(self.billing) as db:db.execute("UPDATE accounts SET status='canceled'")
        self.assertTrue(self.status()['can_withdraw']);self.assertEqual(self.status()['state'],'unavailable');self.withdraw();self.assertFalse(self.status()['enrolled'])
    def test_stripe_unpaid(self):
        self.enroll();self.sub['latest_invoice']['status']='open';self.assertEqual(self.run_cycle()['unavailable'],1);self.assertEqual(self.calls,['stripe']);self.assertEqual(self.attempts(),0)
    def test_budget(self):
        self.enroll();self.monitor.daily=0;self.assertEqual(self.run_cycle()['deferred'],1);self.assertEqual(self.calls,['stripe']);self.assertEqual(self.attempts(),0)
    def test_zero_consent_when_disabled(self):
        self.c['enabled']=False;self.write(self.config,self.c);self.assertRaises(Exception,self.enroll)
    def test_withdraw_when_disabled(self):
        self.enroll();self.c['enabled']=False;self.write(self.config,self.c);self.assertTrue(self.status()['can_withdraw']);self.withdraw();self.assertFalse(self.status()['enrolled'])
    def test_privacy(self):
        self.enroll();self.run_cycle();raw=self.monitor.path.read_bytes();self.assertNotIn(self.email.encode(),raw);self.assertNotIn(b'mock',raw)
        with closing(self.monitor.connect()) as db:self.assertEqual([r[1] for r in db.execute('PRAGMA table_info(attempts)')],['id','at','day','month'])
    def test_cost_limits(self):self.assertEqual(limits(dict(daily_requests=30,monthly_requests=100,monthly_ceiling=1000,fixed_monthly=500,per_request=100)),(5,5))
    def test_permission_refused(self):self.config.chmod(0o644);self.assertFalse(self.status()['can_enroll']);self.assertRaises(Exception,self.enroll)
    def test_initialize_preserves_history(self):self.enroll();self.run_cycle();initialize(self.monitor.path);self.assertEqual(self.attempts(),1);self.assertEqual(self.status()['count'],2)
    def test_invalid_roster(self):self.write(self.roster,[self.e,self.e]);self.assertFalse(self.status()['can_enroll']);self.assertRaises(Exception,self.enroll)
class SelfEnrollment(unittest.TestCase):
    def setUp(self):
        f=self.f=Tests();f.setUp();self.addCleanup(f.doCleanups)
        self.users=f.p/'users.db'
        with closing(sqlite3.connect(self.users)) as db,db:
            db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT,google_sub TEXT)')
            db.execute('INSERT INTO users VALUES(1,?,?)',(f.email,f.subject))
        self.users.chmod(0o600)
        f.c.update(self_enrollment863=True,users_db=str(self.users));f.write(f.config,f.c)
        f.write(f.roster,[])
    def enroll(self,adult=True):
        f=self.f
        return change(f.config,f.email,f.subject,f.lookup,'enroll',now=f.now,adult_attested=adult)
    def rows(self):
        from simo_identity_consent863 import roster
        return roster(self.f.c,now=self.f.now)
    def test_no_operator_roster_needed(self):
        f=self.f;self.assertEqual(f.status()['state'],'not_enrolled');self.assertEqual(self.rows(),[])
        self.assertEqual(self.enroll(),'enrolled');self.assertEqual(len(self.rows()),1)
        self.assertEqual(f.run_cycle(rows=self.rows())['checked'],1);self.assertEqual(f.status()['count'],2)
        self.assertEqual(json.loads(f.roster.read_text()),[])
        self.assertNotIn(f.email.encode(),f.monitor.path.read_bytes())
    def test_explicit_adult_consent(self):
        with self.assertRaises(Denied):self.enroll(False)
        self.assertEqual(self.rows(),[]);self.assertEqual(self.f.attempts(),0)
    def test_unpaid_cannot_enroll(self):
        with b.dbopen(self.f.billing) as db:db.execute("UPDATE accounts SET status='canceled'")
        with self.assertRaises(Denied):self.enroll()
        self.assertEqual(self.rows(),[])
    def test_withdraw_prevents_cached_work(self):
        f=self.f;self.enroll();old=self.rows();f.withdraw();self.enroll()
        self.assertEqual(f.run_cycle(rows=old)['checked'],0);self.assertEqual(f.calls,[])
        self.assertEqual(f.attempts(),0)
    def test_address_change_requires_new_consent(self):
        f=self.f;self.enroll();f.run_cycle(rows=self.rows());self.assertEqual(f.status()['count'],2)
        with closing(sqlite3.connect(self.users)) as db,db:db.execute('UPDATE users SET email=?',('changed@example.invalid',))
        self.assertEqual(self.rows(),[])
        self.assertEqual(f.status()['state'],'unavailable')
        f.withdraw();self.assertEqual(self.rows(),[]);self.assertEqual(f.attempts(),1)
    def test_legacy_consent_not_silently_promoted(self):
        f=self.f;f.c['self_enrollment863']=False;f.write(f.config,f.c);f.write(f.roster,[f.e]);f.enroll()
        f.c['self_enrollment863']=True;f.write(f.config,f.c)
        self.assertEqual(self.rows(),[])
        with self.assertRaises(Denied):self.enroll()
        f.withdraw();self.assertEqual(self.enroll(),'enrolled')
    def test_subscription_canceled_after_enroll(self):
        f=self.f;self.enroll();old=self.rows()
        with b.dbopen(f.billing) as db:db.execute("UPDATE accounts SET status='canceled'")
        self.assertEqual(f.run_cycle(rows=old)['checked'],0);self.assertEqual(f.calls,[])
        self.assertTrue(f.status()['can_withdraw']);f.withdraw();self.assertEqual(self.rows(),[])
    def test_provider_budget_still_enforced(self):
        f=self.f;self.enroll();f.monitor.daily=0
        self.assertEqual(f.run_cycle(rows=self.rows())['deferred'],1)
        self.assertEqual(f.calls,['stripe']);self.assertEqual(f.attempts(),0)

if __name__=='__main__':unittest.main()
