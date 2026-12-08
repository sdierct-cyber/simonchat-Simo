"""M2G-G isolated identity contract. No OAuth verification or routes here.
Only a trusted server adapter may construct claims AFTER verifying signature,
issuer, audience, expiry, nonce, state and session binding. Never pass raw
request data or decoded-but-unverified JWTs. No fabricated auth_time.
"""
import time
from .simo_family_guardians import VerifiedIdentity, GuardianDenied, _identity

ISSUER = 'https://accounts.google.com'
MAX_SESSION_AGE = 86400


def identity_from_verified_claims(claims, *, expected_subject, audience, clock=time.time):
    """Validate additional Family Shield requirements on already verified claims.
    Fail closed when auth_time is absent; caller must obtain genuine reauth.
    expected_subject and audience must come from trusted server state/config.
    """
    now = int(clock())
    if (type(claims) is not dict or not isinstance(audience, str) or not audience
            or not isinstance(expected_subject, str) or not expected_subject
            or claims.get('iss') != ISSUER or claims.get('aud') != audience
            or claims.get('sub') != expected_subject or claims.get('email_verified') is not True
            or type(claims.get('exp')) is not int or claims['exp'] <= now
            or type(claims.get('iat')) is not int or not 0 <= claims['iat'] <= now
            or type(claims.get('auth_time')) is not int
            or not 0 <= claims['auth_time'] <= claims['iat']
            or now - claims['auth_time'] > MAX_SESSION_AGE):
        raise GuardianDenied('Authorization required.')
    identity = VerifiedIdentity(ISSUER, expected_subject, claims['auth_time'])
    _identity(identity, now)
    return identity
