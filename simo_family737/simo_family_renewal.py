"""M2G-C local credential rotation lab; no HTTP, real login or browser integration.
Client must generate a fresh random 32-byte token, persist it securely before
rotation, and retain the old token until the response is confirmed. Never log
or expose either token. A lost response may be retried with the same pair.
"""
import time
import sqlite3
from .simo_family_guardians import GuardianDenied, _transaction
from .simo_family_pairing import digest, DEVICE_TTL

RENEW_WINDOW = 21600  # last six hours of the current credential
RETRY_TTL = 300


def initialize_renewal(path):
    with _transaction(path, write=True) as db:
        db.execute('SELECT device_id FROM lab_devices LIMIT 0')
        db.execute('CREATE TABLE IF NOT EXISTS lab_renewals (device_id TEXT PRIMARY KEY REFERENCES lab_devices(device_id) ON DELETE CASCADE, old_hash TEXT NOT NULL UNIQUE, new_hash TEXT NOT NULL, retry_until INTEGER NOT NULL)')


def renew(path, current_token, replacement_token, clock=time.time, reserve=None):
    """Rotate once; exact retry returns the same expiration, never extends it.
    Requires possession of both tokens for a retry; old token cannot read policy.
    Client must use cryptographic randomness; format alone does not prove entropy.
    """
    old, new = digest(current_token), digest(replacement_token)
    if old == new:
        raise GuardianDenied('Credential rejected.')
    try:
        with _transaction(path, write=True) as db:
            now = int(clock())
            retry = db.execute('SELECT d.device_id,d.expires FROM lab_renewals r JOIN lab_devices d ON d.device_id=r.device_id WHERE r.old_hash=? AND r.new_hash=? AND r.retry_until>? AND d.token_hash=? AND d.expires>?', (old,new,now,new,now)).fetchone()
            if retry:
                if reserve: reserve(db, "device:"+retry[0], now)
                return _result(*retry)
            row = db.execute('SELECT device_id,expires FROM lab_devices WHERE token_hash=? AND expires>?', (old,now)).fetchone()
            if not row:
                raise GuardianDenied('Credential rejected.')
            device_id, expires = row
            if expires-now > RENEW_WINDOW:
                raise GuardianDenied('Renewal not yet due.')
            if db.execute('SELECT 1 FROM lab_devices WHERE token_hash=? UNION ALL SELECT 1 FROM lab_pairings WHERE token_hash=? UNION ALL SELECT 1 FROM lab_renewals WHERE old_hash=? OR new_hash=?', (new,new,new,new)).fetchone():
                raise GuardianDenied('Credential rejected.')
            if reserve: reserve(db, "device:"+device_id, now)
            next_expiry = now+DEVICE_TTL
            db.execute('UPDATE lab_devices SET token_hash=?,expires=? WHERE device_id=?', (new,next_expiry,device_id))
            db.execute('INSERT INTO lab_renewals VALUES (?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET old_hash=excluded.old_hash,new_hash=excluded.new_hash,retry_until=excluded.retry_until', (device_id,old,new,min(expires,now+RETRY_TTL)))
            return _result(device_id,next_expiry)
    except sqlite3.IntegrityError as exc:
        raise GuardianDenied('Credential rejected.') from exc


def _result(device_id, expires):
    return {'device_id':device_id,'expires':expires,'enforcement_verified':False}
