"""Explicit, same-account guardian reauthentication for the local candidate.
OAuth signature, nonce and state verification still belong to Authlib.
"""
import hmac
import secrets
import time
from .simo_family_guardians import GuardianDenied
from .simo_family_identity import identity_from_verified_claims

PENDING = 'family747_pending'
PREFIX = 'family747-'
TTL = 300

def begin(session, *, now=None):
    now = int(time.time()) if now is None else now
    email, subject = session.get('user_email'), session.get('verified_google_sub')
    if not isinstance(email, str) or not email or not isinstance(subject, str) or not subject:
        raise GuardianDenied('Sign in with Google first.')
    state = PREFIX + secrets.token_urlsafe(32)
    session.pop('family737_verified_claims', None)
    session.pop('family737_csrf', None)
    session[PENDING] = {'state': state, 'email': email, 'subject': subject, 'started': now}
    return state

def is_family_state(state):
    return isinstance(state, str) and state.startswith(PREFIX)

def consume(session, state, *, now=None):
    now = int(time.time()) if now is None else now
    record = session.pop(PENDING, None)
    if (not is_family_state(state) or type(record) is not dict
            or not isinstance(record.get('state'), str)
            or not hmac.compare_digest(record['state'], state)
            or type(record.get('started')) is not int
            or not 0 <= now - record['started'] <= TTL
            or record.get('email') != session.get('user_email')
            or record.get('subject') != session.get('verified_google_sub')):
        raise GuardianDenied('Guardian sign-in expired or account changed.')
    return record

def validate(record, info, audience, *, now=None):
    now = int(time.time()) if now is None else now
    email = info.get('email')
    if not isinstance(email, str) or email.strip().lower() != record['email']:
        raise GuardianDenied('Use the same Google account.')
    claims = {k: info.get(k) for k in ('iss','aud','sub','email_verified','exp','iat','auth_time')}
    identity_from_verified_claims(claims, expected_subject=record['subject'], audience=audience, clock=lambda: now)
    if claims['auth_time'] < record['started']:
        raise GuardianDenied('Google did not supply a fresh authentication timestamp.')
    return claims
