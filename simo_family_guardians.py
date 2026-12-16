"""M2G-A isolated authorization lab. No routes, real login, or enforcement.
Identity must eventually come from a trusted server-side authentication adapter,
never from request JSON, headers, or client-supplied timestamps.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import os
import re
import secrets
import sqlite3
import time

from .simo_family_shield import normalize_domains

MAX_FAMILIES = 32  # bounded laboratory storage, not customer entitlement
REAUTH_SECONDS = 300
MAX_REVISION = 2147483647

class GuardianDenied(Exception):
    pass

@dataclass(frozen=True)
class VerifiedIdentity:
    issuer: str
    subject: str
    authenticated_at: int
    # Issuer identifies the account namespace; method identifies the actual
    # recent verification. No fabricated Google authentication timestamp.
    method: str = 'google'
    # A lab fixture/adapter contract, NOT proof of identity by itself.


def _identity(identity, now, fresh=False):
    if (type(identity) is not VerifiedIdentity or identity.issuer != 'https://accounts.google.com'
            or identity.method not in ('google', 'owner_shell')
            or (identity.method == 'owner_shell' and (
                os.getenv('SIMO_FAMILY_CLOUD_MODE') != 'owner-test'
                or os.getenv('SIMO_FAMILY_OWNER_TEST911') != 'true'
                or os.getenv('SIMO_FAMILY_CLOUD_PILOT') != 'true'))
            or not isinstance(identity.subject, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,255}', identity.subject)
            or type(identity.authenticated_at) is not int
            or not 0 <= identity.authenticated_at <= now
            or (fresh and now - identity.authenticated_at > REAUTH_SECONDS)):
        raise GuardianDenied('Authorization required.')
    return identity.issuer, identity.subject


def _path(path):
    p = Path(path)
    if (not p.is_absolute() or not p.parent.is_dir() or p.is_symlink()
            or p.name != 'simo-family-guardians-lab.db'):
        raise ValueError('Dedicated absolute laboratory database required.')
    return p


@contextmanager
def _transaction(path, write=False, initialize=False):
    p = _path(path)
    if initialize:
        connection = sqlite3.connect(p, timeout=3)
    else:
        connection = sqlite3.connect(p.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True, timeout=3)
    with closing(connection) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield db


def initialize(path):
    with _transaction(path, write=True, initialize=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS lab_families (family_id TEXT PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision BETWEEN 0 AND 2147483647), domains TEXT NOT NULL, UNIQUE(issuer,subject))')


def _family(db, identity_key, family_id):
    if not isinstance(family_id, str) or not re.fullmatch(r'[0-9a-f]{32}', family_id):
        raise GuardianDenied('Family access denied.')
    row = db.execute('SELECT revision,domains FROM lab_families WHERE family_id=? AND issuer=? AND subject=?', (family_id, *identity_key)).fetchone()
    if row is None:
        raise GuardianDenied('Family access denied.')
    return row


class GuardianLab:
    """Internal service only; identity_resolver must be trusted, not user input.
    One guardian per family and one family per guardian in this first lab.
    No membership invitations, session validation, device pairing or real login.
    """
    def __init__(self, path, identity_resolver, clock=time.time):
        self.path = _path(path)
        self._resolve = identity_resolver
        self._clock = clock

    def _key(self, fresh=False):
        return _identity(self._resolve(), int(self._clock()), fresh)

    def create_family(self):
        key = self._key(fresh=True)
        with _transaction(self.path, write=True) as db:
            row = db.execute('SELECT family_id FROM lab_families WHERE issuer=? AND subject=?', key).fetchone()
            if row:
                return row[0]
            if db.execute('SELECT COUNT(*) FROM lab_families').fetchone()[0] >= MAX_FAMILIES:
                raise ValueError('Laboratory family limit reached.')
            family_id = secrets.token_hex(16)
            db.execute('INSERT INTO lab_families VALUES (?,?,?,0,?)', (family_id, *key, ''))
            return family_id

    def read_policy(self, family_id):
        key = self._key()
        with _transaction(self.path) as db:
            revision, text = _family(db, key, family_id)
            return {'revision': revision, 'domains': normalize_domains(text), 'enforcement_verified': False, 'scope': 'guardian_isolation_lab'}

    def save_policy(self, family_id, expected_revision, text):
        key = self._key(fresh=True)
        if type(expected_revision) is not int or not 0 <= expected_revision < MAX_REVISION:
            raise ValueError('Invalid revision.')
        domains = normalize_domains(text)
        with _transaction(self.path, write=True) as db:
            revision, _ = _family(db, key, family_id)
            if revision != expected_revision:
                raise ValueError('Policy revision conflict.')
            db.execute('UPDATE lab_families SET revision=?, domains=? WHERE family_id=? AND issuer=? AND subject=?', (revision+1, '\n'.join(domains), family_id, *key))
        return {'revision': revision+1, 'domains': domains, 'enforcement_verified': False, 'scope': 'guardian_isolation_lab'}
