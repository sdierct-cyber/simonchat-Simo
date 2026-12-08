"""M2G-N atomic pairing laboratory; fresh lab DB only, no public API.
All operations use the co-located atomic budget. No real authentication.
"""
import secrets
import re
import time
from .simo_family_guardians import _transaction, _family, GuardianDenied
from .simo_family_pairing import digest, PAIR_TTL, DEVICE_TTL, MAX_DEVICES, MAX_PENDING
from .simo_family_atomic import _reserve
from .simo_family_atomic_guardian import AtomicGuardianLab


class AtomicPairingLab(AtomicGuardianLab):
    def issue_pairing(self, family_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now, fresh=True)
            revision, _ = _family(db, key, family_id)
            if revision < 1:
                raise GuardianDenied('Save a policy before pairing.')
            self._account(db, key, now)
            db.execute('DELETE FROM lab_pairings WHERE expires<=?', (now,))
            db.execute('DELETE FROM lab_devices WHERE expires<=?', (now,))
            if db.execute('SELECT COUNT(*) FROM lab_devices WHERE family_id=?', (family_id,)).fetchone()[0] >= MAX_DEVICES:
                raise ValueError('Laboratory device limit reached.')
            if db.execute('SELECT COUNT(*) FROM lab_pairings WHERE family_id=?', (family_id,)).fetchone()[0] >= MAX_PENDING:
                raise ValueError('Laboratory pairing limit reached.')
            token = secrets.token_urlsafe(32)
            db.execute('INSERT INTO lab_pairings VALUES (?,?,?)', (digest(token), family_id, now+PAIR_TTL))
            result = {'pairing_token': token, 'expires': now+PAIR_TTL}
        return result

    def cancel_pairings(self, family_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now, fresh=True)
            _family(db, key, family_id)
            self._account(db, key, now)
            result = db.execute('DELETE FROM lab_pairings WHERE family_id=?', (family_id,)).rowcount
        return result

    def list_devices(self, family_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now)
            _family(db, key, family_id)
            self._account(db, key, now)
            rows = db.execute('SELECT device_id,expires FROM lab_devices WHERE family_id=? AND expires>? ORDER BY device_id', (family_id, now)).fetchall()
            result = [{'device_id': r[0], 'expires': r[1], 'enforcement_verified': False} for r in rows]
        return result

    def revoke_device(self, family_id, device_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now, fresh=True)
            _family(db, key, family_id)
            if not isinstance(device_id, str) or not re.fullmatch(r'[0-9a-f]{32}', device_id):
                raise GuardianDenied('Device access denied.')
            self._account(db, key, now)
            result = db.execute('DELETE FROM lab_devices WHERE family_id=? AND device_id=?', (family_id, device_id)).rowcount == 1
        return result


def atomic_redeem(path, pairing_token, clock=time.time):
    hashed = digest(pairing_token)
    with _transaction(path, write=True) as db:
        now = int(clock())
        row = db.execute('SELECT p.family_id FROM lab_pairings p JOIN lab_families f ON f.family_id=p.family_id WHERE p.token_hash=? AND p.expires>? AND f.revision>=1', (hashed, now)).fetchone()
        if not row:
            raise GuardianDenied('Credential rejected.')
        family = row[0]
        _reserve(db, 'pair-family:'+family, now)
        db.execute('DELETE FROM lab_devices WHERE expires<=?', (now,))
        if db.execute('SELECT COUNT(*) FROM lab_devices WHERE family_id=?', (family,)).fetchone()[0] >= MAX_DEVICES:
            raise ValueError('Laboratory device limit reached.')
        token, device_id = secrets.token_urlsafe(32), secrets.token_hex(16)
        db.execute('DELETE FROM lab_pairings WHERE token_hash=?', (hashed,))
        db.execute('INSERT INTO lab_devices VALUES (?,?,?,?)', (device_id, family, digest(token), now+DEVICE_TTL))
        result = {'device_id': device_id, 'device_token': token, 'expires': now+DEVICE_TTL, 'enforcement_verified': False}
    return result
