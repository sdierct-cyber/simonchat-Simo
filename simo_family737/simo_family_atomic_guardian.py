"""M2G-M guardian creation/read/write slice. Fresh lab DB only, no public API.
Trusted identity resolver required; no OAuth verification. Do not mix adapters.
Failed operations roll back their budget; upstream abuse control still required.
"""
import secrets
import time
from .simo_family_guardians import (_transaction, _identity, _family, GuardianDenied,
                                   MAX_FAMILIES, MAX_REVISION)
from .simo_family_atomic import _reserve
from .simo_family_identity import MAX_SESSION_AGE
from .simo_family_shield import normalize_domains


class AtomicGuardianLab:
    def __init__(self, path, identity_resolver, clock=time.time):
        self.path = path
        self.resolve = identity_resolver
        self.clock = clock

    def _authorize(self, now, fresh=False):
        identity = self.resolve()
        key = _identity(identity, now, fresh)
        if now - identity.authenticated_at > MAX_SESSION_AGE:
            raise GuardianDenied('Authorization required.')
        return key

    @staticmethod
    def _account(db, key, now):
        _reserve(db, key[0] + ':' + key[1], now)

    def create_family(self):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now, fresh=True)
            self._account(db, key, now)
            row = db.execute('SELECT family_id FROM lab_families WHERE issuer=? AND subject=?', key).fetchone()
            if row:
                result = row[0]
            else:
                if db.execute('SELECT COUNT(*) FROM lab_families').fetchone()[0] >= MAX_FAMILIES:
                    raise ValueError('Laboratory family limit reached.')
                result = secrets.token_hex(16)
                db.execute('INSERT INTO lab_families VALUES (?,?,?,0,?)', (result, *key, ''))
        return result

    def read_policy(self, family_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now)
            revision, text = _family(db, key, family_id)
            self._account(db, key, now)
            result = self._result(revision, normalize_domains(text))
        return result

    def save_policy(self, family_id, expected_revision, text):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now, fresh=True)
            if type(expected_revision) is not int or not 0 <= expected_revision < MAX_REVISION:
                raise ValueError('Invalid revision.')
            revision, _ = _family(db, key, family_id)
            if revision != expected_revision:
                raise ValueError('Policy revision conflict.')
            self._account(db, key, now)
            domains = normalize_domains(text)
            db.execute('UPDATE lab_families SET revision=?,domains=? WHERE family_id=? AND issuer=? AND subject=?',
                       (revision+1, '\n'.join(domains), family_id, *key))
            result = self._result(revision+1, domains)
        return result

    @staticmethod
    def _result(revision, domains):
        return {'revision':revision, 'domains':domains, 'enforcement_verified':False,
                'scope':'atomic_guardian_lab'}
