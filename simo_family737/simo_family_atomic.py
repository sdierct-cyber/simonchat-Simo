"""M2G-L atomic device-policy laboratory slice. No HTTP or production use.
Use a fresh dedicated guardian lab database. Do not mix with older adapters:
this slice uses a new co-located budget, not the older separate ledger.
"""
import hashlib
import time
from .simo_family_guardians import GuardianDenied, _transaction
from .simo_family_pairing import digest
from .simo_family_shield import normalize_domains
from .simo_family_budget import WINDOW, GLOBAL_LIMIT, PRINCIPAL_LIMIT, DAILY_LIMIT


def initialize_atomic(path):
    with _transaction(path, write=True) as db:
        db.execute('SELECT device_id FROM lab_devices LIMIT 0')
        db.execute('CREATE TABLE IF NOT EXISTS atomic_state (id INTEGER PRIMARY KEY CHECK(id=1), last_time INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS atomic_counts (scope TEXT NOT NULL, bucket INTEGER NOT NULL, count INTEGER NOT NULL CHECK(count>=0), PRIMARY KEY(scope,bucket))')
        db.execute('INSERT OR IGNORE INTO atomic_state VALUES (1,0)')


class AtomicBudgetDenied(Exception):
    pass


def _reserve(db, principal, now):
    last = db.execute('SELECT last_time FROM atomic_state WHERE id=1').fetchone()
    if not last or now < 0 or now < last[0]:
        raise AtomicBudgetDenied('Request rejected.')
    minute, day = now//WINDOW, now//86400
    key = 'p:'+hashlib.sha256(principal.encode('ascii')).hexdigest()
    db.execute('UPDATE atomic_state SET last_time=? WHERE id=1',(now,))
    db.execute("DELETE FROM atomic_counts WHERE (scope='day' AND bucket<>?) OR (scope<>'day' AND bucket<>?)",(day,minute))
    limits = [('global',minute,GLOBAL_LIMIT),(key,minute,PRINCIPAL_LIMIT),('day',day,DAILY_LIMIT)]
    for scope,bucket,limit in limits:
        row = db.execute('SELECT count FROM atomic_counts WHERE scope=? AND bucket=?',(scope,bucket)).fetchone()
        if row and row[0]>=limit:
            raise AtomicBudgetDenied('Request rejected.')
    for scope,bucket,_ in limits:
        db.execute('INSERT INTO atomic_counts VALUES (?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET count=count+1',(scope,bucket))


def atomic_policy(path, token, clock=time.time):
    """Authorize, account and obtain policy in one SQLite write transaction.
    Exceptions propagate: caller must fail closed. No response before commit.
    A revocation committed after this transaction cannot retract its result.
    """
    hashed = digest(token)
    with _transaction(path, write=True) as db:
        now = int(clock())
        row = db.execute('SELECT d.device_id,f.revision,f.domains FROM lab_devices d JOIN lab_families f ON f.family_id=d.family_id WHERE d.token_hash=? AND d.expires>?',(hashed,now)).fetchone()
        if not row or row[1]<1:
            raise GuardianDenied('Credential or policy unavailable.')
        _reserve(db,'device:'+row[0],now)
        result = {'revision':row[1],'domains':normalize_domains(row[2]),'enforcement_verified':False,'scope':'atomic_policy_lab'}
    return result
