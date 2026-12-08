"""Local guardian authorization ledger. No provider calls or stored OAuth tokens."""
import hashlib, os, sqlite3, time, secrets
from contextlib import contextmanager
from pathlib import Path
from .simo_family_guardians import GuardianDenied

GRANT='family754_grant'

def digest(value):
    if not isinstance(value,str) or not 1 <= len(value) <= 256: raise GuardianDenied('Invalid authorization.')
    return hashlib.sha256(value.encode()).hexdigest()

class Ledger:
    def __init__(self,path,clock=time.time):
        self.path=Path(path); self.clock=clock
        if not self.path.is_absolute() or not self.path.is_file(): raise GuardianDenied('Guardian ledger unavailable.')
    @contextmanager
    def tx(self):
        db=None
        try:
            db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=3)
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS guardian754 (key TEXT PRIMARY KEY, subject TEXT NOT NULL, kind TEXT NOT NULL, expires INTEGER NOT NULL)')
            db.execute('DELETE FROM guardian754 WHERE expires<=?',(int(self.clock()),))
            yield db
            db.commit()
        except (sqlite3.Error,OSError) as e:
            raise GuardianDenied('Guardian ledger unavailable.') from e
        finally:
            if db is not None: db.close()
    def start(self,state,subject):
        with self.tx() as db:
            db.execute('DELETE FROM guardian754 WHERE subject=?',(subject,))
            db.execute('INSERT INTO guardian754 VALUES (?,?,?,?)',(digest(state),subject,'pending',int(self.clock())+300))
    def consume(self,state,subject):
        with self.tx() as db:
            if db.execute('UPDATE guardian754 SET kind=? WHERE key=? AND subject=? AND kind=?',('inflight',digest(state),subject,'pending')).rowcount!=1: raise GuardianDenied('Guardian request expired or already used.')
    def issue(self,state,subject,auth_time,exp):
        end=min(auth_time+300,exp)
        if end<=int(self.clock()): raise GuardianDenied('Guardian authorization expired.')
        token=secrets.token_urlsafe(32)
        with self.tx() as db:
            if db.execute('DELETE FROM guardian754 WHERE key=? AND subject=? AND kind=?',(digest(state),subject,'inflight')).rowcount!=1: raise GuardianDenied('Guardian request revoked or expired.')
            db.execute('DELETE FROM guardian754 WHERE subject=? AND kind=?',(subject,'grant'))
            db.execute('INSERT INTO guardian754 VALUES (?,?,?,?)',(digest(token),subject,'grant',end))
        return token
    def require(self,token,subject):
        with self.tx() as db:
            if not db.execute('SELECT 1 FROM guardian754 WHERE key=? AND subject=? AND kind=?',(digest(token),subject,'grant')).fetchone(): raise GuardianDenied('Guardian authorization revoked or expired.')
    def revoke(self,subject):
        with self.tx() as db: db.execute('DELETE FROM guardian754 WHERE subject=?',(subject,))

def configured(): return Ledger(os.getenv('SIMO_FAMILY737_DB',''))
