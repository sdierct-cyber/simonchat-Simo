"""Remote Family Shield bridge. Sandbox or explicitly restricted live pilot; disabled by default.
Reuses Step 737–754 atomic policy, pairing, renewal and health primitives.
No provider calls, no child identity or browsing-history collection.
The web adapter must supply verified OAuth identity and fresh guardian grant.
"""
import os
import re
import sqlite3
import time
from pathlib import Path
from simo_family737 import initialize_new
from simo_family737.simo_family_guardians import (
    GuardianDenied, VerifiedIdentity, _identity, _transaction, _family,
)
from simo_family737.simo_family_atomic import atomic_policy, AtomicBudgetDenied, _reserve
from simo_family737.simo_family_atomic_health import AtomicHealthLab, atomic_report_health
from simo_family737.simo_family_atomic_pairing import atomic_redeem
from simo_family737.simo_family_pairing import digest
from simo_family737.simo_family_renewal import renew

APP_ID = 820031
LIVE_APP_ID = 904031
OWNER_MODE = "owner-test"
OWNER_APP_ID = 911031
LIVE_MODE = "live-pilot"
MAX_MINUTE = 120
MAX_DAY = 6000


def pilot_path(path, *, live=False, owner_test=False):
    if owner_test and not live: raise GuardianDenied("Private directory required.")
    p = Path(path)
    if not p.is_absolute() or p.name != 'simo-family-guardians-lab.db' or p.parent.name != ('family911-owner' if owner_test else 'family904-live-pilot' if live else 'family820-sandbox') or not p.parent.is_dir() or p.parent.is_symlink() or p.is_symlink() or p.parent.resolve() != p.parent:
        raise GuardianDenied('Dedicated cloud pilot database required.')
    if p.exists() and (not p.is_file() or p.stat().st_nlink != 1):
        raise GuardianDenied('Invalid database.')
    if live:
        if p.parent.stat().st_uid != os.geteuid() or p.parent.stat().st_mode & 0o077:
            raise GuardianDenied('Private live pilot directory required.')
        if p.exists() and (p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077):
            raise GuardianDenied('Private live pilot database required.')
    return p


def provision(path, *, live=False, owner_test=False):
    """Explicit offline initialization; no startup migration or live DB reuse."""
    p = pilot_path(path, live=live, owner_test=owner_test)
    if p.exists():
        raise GuardianDenied('Existing database; do not replace.')
    initialize_new(p)
    if live: os.chmod(p, 0o600)
    with _transaction(p, write=True) as db:
        db.execute(f'PRAGMA application_id={OWNER_APP_ID if owner_test else LIVE_APP_ID if live else APP_ID}')
        db.execute('CREATE TABLE cloud_bindings (family_id TEXT PRIMARY KEY REFERENCES lab_families(family_id) ON DELETE CASCADE, uid INTEGER NOT NULL UNIQUE, email TEXT NOT NULL UNIQUE, subject TEXT NOT NULL UNIQUE)')
        db.execute('CREATE TABLE cloud_admission (scope TEXT PRIMARY KEY, bucket INTEGER NOT NULL, count INTEGER NOT NULL CHECK(count>=0))')
        db.execute('CREATE TABLE cloud_clock (id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL)')
        db.execute('INSERT INTO cloud_clock VALUES(1,0)')


class FamilyCloud:
    def __init__(self, path, lookup, entitlement, clock=time.time, *, live=False, owner_test=False):
        self.path = pilot_path(path, live=live, owner_test=owner_test)
        self.live = live
        self.lookup = lookup
        self.entitlement = entitlement
        self.clock = clock
        with _transaction(self.path) as db:
            if db.execute('PRAGMA application_id').fetchone()[0] != (OWNER_APP_ID if owner_test else LIVE_APP_ID if live else APP_ID):
                raise GuardianDenied('Cloud database not initialized.')
            db.execute('SELECT family_id FROM cloud_bindings LIMIT 0')

    def admit(self):
        """Commit admission budget even when a subsequent credential is invalid."""
        now = int(self.clock())
        with _transaction(self.path, write=True) as db:
            stamp = db.execute('SELECT stamp FROM cloud_clock WHERE id=1').fetchone()[0]
            if now < stamp or now < 0:
                raise AtomicBudgetDenied('Clock unavailable.')
            for scope, bucket, limit in [('minute', now//60, MAX_MINUTE), ('day', now//86400, MAX_DAY)]:
                row = db.execute('SELECT bucket,count FROM cloud_admission WHERE scope=?',(scope,)).fetchone()
                if row and row[0] == bucket and row[1] >= limit:
                    raise AtomicBudgetDenied('Pilot request budget reached.')
            for scope, bucket in [('minute',now//60),('day',now//86400)]:
                db.execute('INSERT INTO cloud_admission VALUES(?,?,1) ON CONFLICT(scope) DO UPDATE SET count=CASE WHEN bucket=excluded.bucket THEN count+1 ELSE 1 END,bucket=excluded.bucket',(scope,bucket))
            db.execute('UPDATE cloud_clock SET stamp=? WHERE id=1',(now,))

    def account(self, email, subject, *, paid=True):
        if not isinstance(email,str) or not email or email != email.strip().lower() or len(email)>320 or not isinstance(subject,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,255}',subject):
            raise GuardianDenied('Account unavailable.')
        user = self.lookup(email)
        if user is None or type(user['id']) is not int or user['id'] < 1 or user['google_sub'] != subject:
            raise GuardianDenied('Account binding unavailable.')
        if paid and not self.entitlement(email,user):
            raise GuardianDenied('Subscription access unavailable.')
        return user['id']

    def guardian_access(self, email, subject):
        """An expired subscriber can reauthenticate only to manage an existing family."""
        uid = self.account(email, subject, paid=False)
        user = self.lookup(email)
        if not user or user['id'] != uid or user['google_sub'] != subject:
            raise GuardianDenied('Account binding unavailable.')
        if not self.entitlement(email, user) and self.find_family(uid, email, subject) is None:
            raise GuardianDenied('Subscription access unavailable.')
        return uid

    def guardian(self, email, identity, *, fresh=False, paid=True):
        now = int(self.clock())
        issuer, subject = _identity(identity, now, fresh)
        uid = self.account(email,subject,paid=paid)
        if now - identity.authenticated_at > 300:
            raise GuardianDenied('Fresh guardian grant required.')
        return uid, subject

    def find_family(self, uid, email, subject):
        with _transaction(self.path) as db:
            row = db.execute('SELECT family_id FROM cloud_bindings WHERE uid=? AND email=? AND subject=?',(uid,email,subject)).fetchone()
            return row[0] if row else None

    def guardian_action(self, email, identity, action, data):
        self.admit()
        if action not in ('view','create','save','issue','cancel','revoke') or type(data) is not dict:
            raise ValueError('Invalid action.')
        fields={'view':set(),'create':{'adult_attestation'},'save':{'revision','domains'},'issue':set(),'cancel':set(),'revoke':{'device_id'}}
        if set(data)!=fields[action]:
            raise ValueError('Invalid fields.')
        # Guardians can revoke credentials or pending enrollment after subscription loss.
        uid,subject = self.guardian(email,identity,fresh=True,paid=action not in ('view','cancel','revoke'))
        service = AtomicHealthLab(self.path,lambda: identity,self.clock)
        family = self.find_family(uid,email,subject)
        if action == 'view':
            self.guardian_access(email, subject)
            user = self.lookup(email)
            if not user or user['id'] != uid or user['google_sub'] != subject:
                raise GuardianDenied('Account binding unavailable.')
            if not self.entitlement(email, user):
                # Only the bound guardian can see and revoke existing device IDs.
                # Do not expose policy contents or permit new enrollment.
                return {'family_created':True,'revocation_only':True,
                        'devices':service.health(family),'enforcement_verified':False}
        if action == 'create':
            if data['adult_attestation'] is not True:
                raise GuardianDenied('Adult guardian consent required.')
            if family is None:
                family = service.create_family()
                with _transaction(self.path,write=True) as db:
                    db.execute('INSERT OR IGNORE INTO cloud_bindings VALUES(?,?,?,?)',(family,uid,email,subject))
                if self.find_family(uid,email,subject)!=family:
                    raise GuardianDenied('Account conflict.')
            return {'family_created':True,'enforcement_verified':False}
        if family is None:
            if action=='view': return {'family_created':False,'enforcement_verified':False}
            raise GuardianDenied('Family not created.')
        if action=='view':
            return {'family_created':True,'policy':service.read_policy(family),'devices':service.health(family),'enforcement_verified':False}
        if action=='save': return service.save_policy(family,data['revision'],data['domains'])
        if action=='issue': return service.issue_pairing(family)
        if action=='cancel': return {'canceled':service.cancel_pairings(family)}
        return {'revoked':service.revoke_device(family,data['device_id'])}

    def binding_for_token(self, action, token, data):
        hashed=digest(token)
        now=int(self.clock())
        with _transaction(self.path) as db:
            if action=='enroll':
                row=db.execute('SELECT b.uid,b.email,b.subject FROM cloud_bindings b JOIN lab_pairings p ON p.family_id=b.family_id WHERE p.token_hash=? AND p.expires>?',(hashed,now)).fetchone()
            else:
                row=db.execute('SELECT b.uid,b.email,b.subject FROM cloud_bindings b JOIN lab_devices d ON d.family_id=b.family_id WHERE d.token_hash=? AND d.expires>?',(hashed,now)).fetchone()
                if row is None and action=='renew':
                    new=digest(data['replacement'])
                    row=db.execute('SELECT b.uid,b.email,b.subject FROM cloud_bindings b JOIN lab_devices d ON d.family_id=b.family_id JOIN lab_renewals r ON r.device_id=d.device_id WHERE r.old_hash=? AND r.new_hash=? AND r.retry_until>? AND d.token_hash=? AND d.expires>?',(hashed,new,now,new,now)).fetchone()
        if not row or self.account(row[1],row[2])!=row[0]:
            raise GuardianDenied('Device access denied.')

    def device_action(self, action, token, data):
        self.admit()
        fields={'enroll':set(),'policy':set(),'report':{'revision'},'renew':{'replacement'},'credential':set()}
        if action not in fields or type(data) is not dict or set(data)!=fields[action]:
            raise ValueError('Invalid device request.')
        self.binding_for_token(action,token,data)
        if action=='enroll': return atomic_redeem(self.path,token,self.clock)
        if action=='policy': return atomic_policy(self.path,token,self.clock)
        if action=='report': return atomic_report_health(self.path,token,data['revision'],self.clock)
        if action=='renew': return renew(self.path,token,data['replacement'],clock=self.clock,reserve=_reserve)
        with _transaction(self.path,write=True) as db:
            now=int(self.clock())
            row=db.execute('SELECT device_id,expires FROM lab_devices WHERE token_hash=? AND expires>?',(digest(token),now)).fetchone()
            if not row: raise GuardianDenied('Credential rejected.')
            _reserve(db,'device:'+row[0],now)
            return {'device_id':row[0],'expires':row[1],'enforcement_verified':False}


def register_device_api(app, factory, extension_id):
    """Flask transport, no changes to existing routes. Factory fails closed unless
    the sandbox feature gate, billing sandbox and dedicated database are valid.
    Browser origin is an additional check, never an identity credential.
    """
    from flask import jsonify,request
    def reply(data,status):
        r=jsonify(data);r.status_code=status;r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'});return r
    @app.post('/api/simo-security/family820/device/<action>')
    def family820_device(action):
        if os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true': return reply({'state':'unavailable'},404)
        if not re.fullmatch('[a-p]{32}',extension_id or '') or request.headers.get('Origin')!='chrome-extension://'+extension_id or request.host!='simonchat.ai':return reply({'state':'denied'},403)
        try:
            service=factory()
            if not request.is_json or request.content_length is None or not 0<request.content_length<=512:
                service.admit();return reply({'state':'invalid'},400)
            auth=request.headers.get('Authorization','')
            if not auth.startswith('Bearer '):
                service.admit();return reply({'state':'denied'},403)
            return reply(service.device_action(action,auth[7:],request.get_json(silent=True)),200)
        except GuardianDenied:return reply({'state':'denied'},403)
        except AtomicBudgetDenied:return reply({'state':'rate_limited'},429)
        except (ValueError,TypeError):return reply({'state':'invalid'},400)
        except (OSError,sqlite3.Error):return reply({'state':'unavailable'},503)
        except Exception:return reply({'state':'unavailable'},503)


def sandbox_factory(path, lookup):
    """Reuse deployed Step 816 billing, with a stricter sandbox-only gate."""
    from simo_security_billing816 import config, entitled, permitted, owner
    if os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true' or config(allow_closed_live=True)[0]!='sandbox':raise GuardianDenied('Sandbox pilot disabled.')
    return FamilyCloud(path,lookup,lambda email,user: not owner(email) and permitted(email,'sandbox') and entitled(email,user))


def cloud_mode():
    mode=os.getenv('SIMO_FAMILY_CLOUD_MODE','sandbox')
    if mode not in ('sandbox',LIVE_MODE,OWNER_MODE):raise GuardianDenied('Unknown cloud mode.')
    return mode


def live_allowlist():
    # One initial paid family only: 8 browser records x 2 requests per five
    # minutes = 4608/day before renewals and guardian actions. Existing global
    # caps remain authoritative. Not a public capacity or cost guarantee.
    emails={e.strip().lower() for e in os.getenv('SIMO_FAMILY_LIVE_PILOT_EMAILS','').split(',') if e.strip()}
    if len(emails)>1 or any(len(e)>320 or '@' not in e for e in emails):
        raise GuardianDenied('At most one explicitly approved pilot account allowed.')
    return emails


def cloud_factory(path, lookup):
    from simo_security_billing816 import config, entitled, owner
    if cloud_mode()==OWNER_MODE:
        # Dedicated owner test. No customer ledger, billing mode change or fallback.
        address=os.getenv('SIMO_OWNER_EMAIL','').strip().lower()
        if (os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true'
            or os.getenv('SIMO_FAMILY_OWNER_TEST911')!='true'
            or not re.fullmatch('[a-p]{32}',os.getenv('SIMO_FAMILY_CLOUD_EXTENSION_ID',''))
            or not re.fullmatch(r'[^@,\s]+@[^@,\s]+',address)
            or not owner(address)):
            raise GuardianDenied('Private owner test unavailable.')
        return FamilyCloud(path,lookup,lambda email,user: email==address and owner(email),
                           live=True,owner_test=True)
    if cloud_mode()=='sandbox':return sandbox_factory(path,lookup)
    if (os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true'
        or os.getenv('SIMO_FAMILY_LIVE_PILOT_APPROVED')!='true'
        or not re.fullmatch('[a-p]{32}',os.getenv('SIMO_FAMILY_CLOUD_EXTENSION_ID',''))):
        raise GuardianDenied('Live pilot not approved or extension not configured.')
    if config(allow_closed_live=True)[0]!='live':raise GuardianDenied('Live billing required.')
    allowed=live_allowlist()
    # No Stripe calls on child-device polling. Use the existing authenticated
    # paid ledger, whose webhook updates cancellations. The owner bypass is
    # explicitly excluded. Existing guardians can revoke after loss of access.
    return FamilyCloud(path,lookup,lambda email,user: email in allowed and not owner(email) and entitled(email,user),live=True)


def register_guardian_api(app, factory, identity_resolver):
    """Fresh verified identity resolver must return (email, VerifiedIdentity)
    ONLY after verifying a same-account OAuth reauthentication and server grant.
    Do not substitute a login email, decoded JWT, or request-supplied timestamps.
    The caller must invalidate grants on logout/account change.
    """
    import hmac
    import secrets
    from flask import jsonify, request, session

    def reply(data,status):
        r=jsonify(data);r.status_code=status;r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'});return r

    @app.get('/api/simo-security/family820/guardian')
    def family820_guardian_context():
        if os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true':return reply({'state':'unavailable'},404)
        if request.host!='simonchat.ai':return reply({'state':'denied'},403)
        try:
            email,identity=identity_resolver()
            result=factory().guardian_action(email,identity,'view',{})
            result['csrf']=session.setdefault('family820_csrf',secrets.token_urlsafe(32))
            result['state']='owner_test' if cloud_mode()==OWNER_MODE else 'live_pilot' if cloud_mode()==LIVE_MODE else 'sandbox_pilot'
            return reply(result,200)
        except GuardianDenied:return reply({'state':'guardian_auth_or_entitlement_required'},403)
        except AtomicBudgetDenied:return reply({'state':'rate_limited'},429)
        except Exception:return reply({'state':'unavailable'},503)

    @app.post('/api/simo-security/family820/guardian/<action>')
    def family820_guardian_action(action):
        if os.getenv('SIMO_FAMILY_CLOUD_PILOT')!='true':return reply({'state':'unavailable'},404)
        expected=session.get('family820_csrf',''); supplied=request.headers.get('X-Simo-Family-CSRF','')
        if request.host!='simonchat.ai' or request.headers.get('Origin')!='https://simonchat.ai' or not isinstance(expected,str) or not expected or not supplied.isascii() or not hmac.compare_digest(expected,supplied):return reply({'state':'denied'},403)
        try:
            if not request.is_json or request.content_length is None or not 0<request.content_length<=20000:return reply({'state':'invalid'},400)
            email,identity=identity_resolver()
            if action=='view':return reply({'state':'invalid'},400)
            return reply(factory().guardian_action(email,identity,action,request.get_json(silent=True)),200)
        except GuardianDenied:return reply({'state':'guardian_auth_or_entitlement_required'},403)
        except AtomicBudgetDenied:return reply({'state':'rate_limited'},429)
        except (ValueError,TypeError):return reply({'state':'invalid_or_conflict'},400)
        except Exception:return reply({'state':'unavailable'},503)

