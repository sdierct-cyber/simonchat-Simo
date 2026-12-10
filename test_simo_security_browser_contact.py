
import unittest, tempfile, sqlite3, hashlib
from contextlib import closing
from pathlib import Path
import simo_security_browser_contact as e
class BrowserEvidence(unittest.TestCase):
 def test_lifecycle(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'ledger.db'; token='simo_fixture';digest=hashlib.sha256(token.encode()).hexdigest()
   with closing(sqlite3.connect(p)) as db, db:
    db.execute('PRAGMA application_id=781031');db.execute('CREATE TABLE devices(digest TEXT PRIMARY KEY,email TEXT,uid INTEGER,expiry INTEGER)');db.execute('INSERT INTO devices VALUES (?,?,?,?)',(digest,'a@example.com',1,2000))
   self.assertEqual(e.status(p,'a@example.com',1,1000)['state'],'paired_unverified')
   e.record(p,token,1000,True)
   self.assertEqual(e.status(p,'a@example.com',1,1001)['state'],'recent_contact')
   self.assertFalse(e.status(p,'a@example.com',1,1001)['device_protection_verified'])
   self.assertEqual(e.status(p,'b@example.com',1,1001)['state'],'unpaired')
   self.assertEqual(e.status(p,'a@example.com',2,1001)['state'],'unpaired')
   self.assertEqual(e.status(p,'a@example.com',1,1301)['state'],'paired_unverified')
   self.assertEqual(e.status(p,'a@example.com',1,999)['state'],'paired_unverified')
   e.record(p,token,1400,False)
   self.assertEqual(e.status(p,'a@example.com',1,1401)['state'],'contact_lists_unverified')
   with closing(sqlite3.connect(p)) as db, db:db.execute('DELETE FROM devices')
   self.assertEqual(e.status(p,'a@example.com',1,1401)['state'],'unpaired')
   e.record(p,token,1402,True)
   self.assertEqual(e.status(p,'a@example.com',1,1402)['state'],'unpaired')
 def test_missing(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'missing.db';self.assertEqual(e.status(p,'a@example.com',1,100)['state'],'unpaired');self.assertFalse(p.exists())
if __name__=='__main__':unittest.main()
