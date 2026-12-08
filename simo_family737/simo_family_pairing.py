"""M2G-B local pairing lab. No HTTP routes, real authentication or enforcement."""
import hashlib
import re
import secrets
import time
from .simo_family_guardians import GuardianLab, GuardianDenied, _transaction, _family
from .simo_family_shield import normalize_domains

PAIR_TTL = 300
DEVICE_TTL = 86400
MAX_DEVICES = 8
MAX_PENDING = 4


def digest(token):
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise GuardianDenied('Credential rejected.')
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def initialize_pairing(path):
    # Requires the existing guardian lab schema; no production migration.
    with _transaction(path, write=True) as db:
        db.execute('SELECT family_id FROM lab_families LIMIT 0')
        db.execute('CREATE TABLE IF NOT EXISTS lab_pairings (token_hash TEXT PRIMARY KEY, family_id TEXT NOT NULL REFERENCES lab_families(family_id) ON DELETE CASCADE, expires INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS lab_devices (device_id TEXT PRIMARY KEY, family_id TEXT NOT NULL REFERENCES lab_families(family_id) ON DELETE CASCADE, token_hash TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL)')


class PairingLab(GuardianLab):
    """Trusted identity resolver inherited from GuardianLab. Never expose directly to HTTP."""
    def issue_pairing(self, family_id):
        key = self._key(fresh=True)
        now = int(self._clock())
        token = secrets.token_urlsafe(32)
        with _transaction(self.path, write=True) as db:
            revision, _ = _family(db, key, family_id)
            if revision < 1:
                raise GuardianDenied('Save a policy before pairing.')
            db.execute('DELETE FROM lab_pairings WHERE expires<=?', (now,))
            db.execute('DELETE FROM lab_devices WHERE expires<=?', (now,))
            if db.execute('SELECT COUNT(*) FROM lab_devices WHERE family_id=?', (family_id,)).fetchone()[0] >= MAX_DEVICES:
                raise ValueError('Laboratory device limit reached.')
            if db.execute('SELECT COUNT(*) FROM lab_pairings WHERE family_id=?', (family_id,)).fetchone()[0] >= MAX_PENDING:
                raise ValueError('Laboratory pairing limit reached.')
            db.execute('INSERT INTO lab_pairings VALUES (?,?,?)', (digest(token), family_id, now+PAIR_TTL))
        return {'pairing_token': token, 'expires': now+PAIR_TTL}

    def cancel_pairings(self, family_id):
        key = self._key(fresh=True)
        with _transaction(self.path, write=True) as db:
            _family(db, key, family_id)
            return db.execute('DELETE FROM lab_pairings WHERE family_id=?', (family_id,)).rowcount

    def list_devices(self, family_id):
        key = self._key()
        now = int(self._clock())
        with _transaction(self.path) as db:
            _family(db, key, family_id)
            rows = db.execute('SELECT device_id,expires FROM lab_devices WHERE family_id=? AND expires>? ORDER BY device_id', (family_id, now)).fetchall()
        return [{'device_id': r[0], 'expires': r[1], 'enforcement_verified': False} for r in rows]

    def revoke_device(self, family_id, device_id):
        key = self._key(fresh=True)
        with _transaction(self.path, write=True) as db:
            _family(db, key, family_id)
            if not isinstance(device_id, str) or not re.fullmatch(r'[0-9a-f]{32}', device_id):
                raise GuardianDenied('Device access denied.')
            return db.execute('DELETE FROM lab_devices WHERE family_id=? AND device_id=?', (family_id, device_id)).rowcount == 1


def redeem(path, pairing_token, clock=time.time):
    """Possession of a guardian-issued token authorizes one lab enrollment."""
    hashed = digest(pairing_token)
    now = int(clock())
    token, device_id = secrets.token_urlsafe(32), secrets.token_hex(16)
    with _transaction(path, write=True) as db:
        row = db.execute('SELECT family_id FROM lab_pairings WHERE token_hash=? AND expires>?', (hashed, now)).fetchone()
        if not row:
            raise GuardianDenied('Credential rejected.')
        family = row[0]
        db.execute('DELETE FROM lab_devices WHERE expires<=?', (now,))
        if db.execute('SELECT COUNT(*) FROM lab_devices WHERE family_id=?', (family,)).fetchone()[0] >= MAX_DEVICES:
            raise ValueError('Laboratory device limit reached.')
        db.execute('DELETE FROM lab_pairings WHERE token_hash=?', (hashed,))
        db.execute('INSERT INTO lab_devices VALUES (?,?,?,?)', (device_id, family, digest(token), now+DEVICE_TTL))
    return {'device_id': device_id, 'device_token': token, 'expires': now+DEVICE_TTL, 'enforcement_verified': False}


def retrieve_policy(path, device_token, clock=time.time):
    hashed = digest(device_token)
    with _transaction(path) as db:
        row = db.execute('SELECT f.revision,f.domains FROM lab_devices d JOIN lab_families f ON f.family_id=d.family_id WHERE d.token_hash=? AND d.expires>?', (hashed, int(clock()))).fetchone()
        if not row or row[0]<1:
            raise GuardianDenied('Credential or policy unavailable.')
        return {'revision': row[0], 'domains': normalize_domains(row[1]), 'enforcement_verified': False, 'scope': 'guardian_pairing_lab'}
