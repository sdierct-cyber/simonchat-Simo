"""Minimal account-scoped evidence; no URLs, paths, provider calls or device claims."""
import hashlib, sqlite3
from contextlib import closing
from pathlib import Path
MAX_AGE=300

def record(path,token,now,lists_current):
    digest=hashlib.sha256(token.encode('ascii')).hexdigest()
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('PRAGMA application_id').fetchone()[0]!=781031:return
        if not db.execute('SELECT 1 FROM devices WHERE digest=? AND expiry>?',(digest,now)).fetchone():return
        db.execute('CREATE TABLE IF NOT EXISTS simo_browser_contact (digest TEXT PRIMARY KEY, stamp INTEGER NOT NULL, lists_current INTEGER NOT NULL)')
        db.execute('DELETE FROM simo_browser_contact WHERE digest NOT IN (SELECT digest FROM devices WHERE expiry>?)',(now,))
        db.execute('INSERT INTO simo_browser_contact VALUES (?,?,?) ON CONFLICT(digest) DO UPDATE SET stamp=excluded.stamp,lists_current=excluded.lists_current WHERE excluded.stamp>=simo_browser_contact.stamp',(digest,now,int(lists_current is True)))

def status(path,email,uid,now):
    result={'state':'unpaired','device_protection_verified':False}
    if not Path(path).is_file():return result
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        if db.execute('PRAGMA application_id').fetchone()[0]!=781031:raise ValueError('Wrong ledger')
        row=db.execute('SELECT digest,expiry FROM devices WHERE email=? AND uid=? AND expiry>?',(email,uid,now)).fetchone()
        if not row:return result
        result['state']='paired_unverified'
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='simo_browser_contact'").fetchone():return result
        contact=db.execute('SELECT stamp,lists_current FROM simo_browser_contact WHERE digest=?',(row[0],)).fetchone()
        if not contact or type(contact[0]) is not int or not 0<=now-contact[0]<=MAX_AGE:return result
        result.update(state='recent_contact' if contact[1]==1 else 'contact_lists_unverified',last_contact=contact[0])
        return result
