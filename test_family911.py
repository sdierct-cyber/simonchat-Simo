import os,tempfile,time,unittest
from unittest.mock import patch
from pathlib import Path
import simo_family_cloud820 as f
import simo_security_billing816 as billing

class OwnerTest(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/'family911-owner'/'simo-family-guardians-lab.db'
        self.path.parent.mkdir(mode=0o700)
        self.email='owner@example.org'
        env=patch.dict(os.environ,dict(SIMO_OWNER_EMAIL=self.email,SIMO_FAMILY_CLOUD_MODE='owner-test',
            SIMO_FAMILY_CLOUD_PILOT='true',SIMO_FAMILY_OWNER_TEST911='true',SIMO_FAMILY_CLOUD_EXTENSION_ID='a'*32),clear=True)
        env.start()
        self.addCleanup(env.stop)
        f.provision(self.path,live=True,owner_test=True)
        self.service=self.build()
        self.identity=f.VerifiedIdentity('https://accounts.google.com','owner1',int(time.time()))
    def build(self):
        return f.cloud_factory(self.path,lambda e:dict(id=1,google_sub='owner1'))
    def test_gates(self):
        for key in list(os.environ):
            with self.subTest(key=key),patch.dict(os.environ,{key:''}),self.assertRaises(f.GuardianDenied):
                self.build()
    def test_binding(self):
        for email,sub in [('other@example.org','owner1'),(self.email,'wrong')]:
            with self.assertRaises(f.GuardianDenied):self.service.guardian_access(email,sub)
    def test_isolation(self):
        with self.assertRaises(f.GuardianDenied):f.provision(self.path,live=True)
        with self.assertRaises(f.GuardianDenied):f.provision(self.path,live=True,owner_test=True)
    def test_live(self):
        path=self.path.parent.parent/'family904-live-pilot'/self.path.name
        path.parent.mkdir(mode=0o700)
        f.provision(path,live=True)
        with patch.dict(os.environ,dict(SIMO_FAMILY_CLOUD_MODE='live-pilot',SIMO_FAMILY_LIVE_PILOT_APPROVED='true',
            SIMO_FAMILY_LIVE_PILOT_EMAILS=self.email)),patch.object(billing,'config',return_value=('live',)),patch.object(billing,'entitled',return_value=True) as paid:
            factory=lambda:f.cloud_factory(path,lambda e:dict(id=1,google_sub='owner1'))
            with self.assertRaises(f.GuardianDenied):factory().account(self.email,'owner1')
            os.environ['SIMO_FAMILY_LIVE_PILOT_EMAILS']='test@example.org'
            self.assertEqual(factory().account('test@example.org','owner1'),1)
            paid.return_value=False
            with self.assertRaises(f.GuardianDenied):factory().account('test@example.org','owner1')
    def test_flow(self):
        act=lambda name,**data:self.service.guardian_action(self.email,self.identity,name,data)
        with self.assertRaises(f.GuardianDenied):act('create',adult_attestation=False)
        act('create',adult_attestation=True)
        act('save',revision=0,domains='example.org')
        code=act('issue')['pairing_token']
        call=self.service.device_action
        device=call('enroll',code,{})
        token=device['device_token']
        with self.assertRaises(f.GuardianDenied):call('enroll',code,{})
        self.assertIn('example.org',call('policy',token,{})['domains'])
        call('report',token,{'revision':1})
        act('revoke',device_id=device['device_id'])
        with self.assertRaises(f.GuardianDenied):call('policy',token,{})
