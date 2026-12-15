"""Offline integrated guardian lifecycle with synthetic identities and no provider calls."""
import sqlite3, tempfile, unittest
from pathlib import Path
from simo_family_cloud820 import FamilyCloud, provision, GuardianDenied
from simo_family_guardian_auth821 import GuardianAuth
from simo_family737.simo_family_guardians import VerifiedIdentity

class GuardianRelease(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        root=Path(td.name).resolve()/'family820-sandbox';root.mkdir()
        path=root/'simo-family-guardians-lab.db'; provision(path)
        self.now=1800000000; self.paid=True
        self.email='guardian@example.invalid'; self.subject='guardian1'
        self.identity=VerifiedIdentity('https://accounts.google.com',self.subject,self.now)
        # Match app.get_user_by_email: production returns sqlite3.Row.
        users=sqlite3.connect(':memory:'); self.addCleanup(users.close)
        users.row_factory=sqlite3.Row
        self.user=users.execute('SELECT 1 AS id, ? AS google_sub', (self.subject,)).fetchone()
        self.s=FamilyCloud(path,lambda e:self.user if e==self.email else None,lambda e,u:self.paid,clock=lambda:self.now)
        self.auth=GuardianAuth(lambda:self.s,'fixture',clock=lambda:self.now)
        self.session={'user_email':self.email,'verified_google_sub':self.subject}
    def action(self,action,**data):return self.s.guardian_action(self.email,self.identity,action,data)
    def enrolled(self):
        self.action('create',adult_attestation=True)
        self.action('save',revision=0,domains='example.com')
        code=self.action('issue')['pairing_token']
        return self.s.device_action('enroll',code,{})
    def test_paid_lifecycle_and_loss(self):
        device=self.enrolled(); token=device['device_token']
        policy=self.s.device_action('policy',token,{})
        self.assertEqual(policy['revision'],1)
        self.assertFalse(self.action('view')['enforcement_verified'])
        self.paid=False
        self.assertEqual(self.auth.access(self.session)[1],self.email)
        result=self.action('view');self.assertTrue(result['revocation_only']);self.assertNotIn('policy',result)
        self.assertEqual(result['devices'][0]['device_id'],device['device_id'])
        for act,data in [('create',{'adult_attestation':True}),('save',{'revision':1,'domains':'example.net'}),('issue',{})]:
            with self.assertRaises(GuardianDenied):self.action(act,**data)
        with self.assertRaises(GuardianDenied):self.s.device_action('policy',token,{})
        self.assertTrue(self.action('revoke',device_id=device['device_id'])['revoked'])
        self.paid=True
        with self.assertRaises(GuardianDenied):self.s.device_action('policy',token,{})
    def test_expired_guardian_can_reauthenticate_and_revoke(self):
        device=self.enrolled(); self.paid=False
        request=self.auth.start(self.session)
        # Synthetic stand-in for Authlib's verified callback, not raw client data.
        info=dict(email=self.email,iss='https://accounts.google.com',aud='fixture',
                  sub=self.subject,email_verified=True,exp=self.now+600,iat=self.now,auth_time=self.now)
        self.auth.accept(self.session,request['state'],lambda:dict(id_token='fixture',userinfo=info))
        email,identity=self.auth.resolve(self.session)
        self.assertTrue(self.s.guardian_action(email,identity,'revoke',{'device_id':device['device_id']})['revoked'])
        self.auth.clear(self.session)
        with self.assertRaises(GuardianDenied):self.auth.resolve(self.session)
    def test_no_unpaid_new_family(self):
        self.paid=False
        with self.assertRaises(GuardianDenied):self.auth.access(self.session)
        with self.assertRaises(GuardianDenied):self.action('view')
    def test_unpaid_cannot_use_different_subject(self):
        self.enrolled(); self.paid=False
        with self.assertRaises(GuardianDenied):self.auth.access(dict(self.session,verified_google_sub='other'))
    def test_unpaid_can_cancel_unused_pairing(self):
        self.action('create',adult_attestation=True);self.action('save',revision=0,domains='example.com')
        code=self.action('issue')['pairing_token'];self.paid=False
        self.assertEqual(self.action('cancel')['canceled'],1)
        self.paid=True
        with self.assertRaises(GuardianDenied):self.s.device_action('enroll',code,{})

if __name__=='__main__':unittest.main()
