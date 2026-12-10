"""Owner-side live pilot bridge. Uses canonical billing ledger; never writes it.
No public activation, network calls on import, or implied plan benefits.
Callers must provide trusted operator-approved enrollment records, not request data.
"""
import re, sqlite3, time
from contextlib import closing
from dataclasses import dataclass, field
import simo_security_billing816 as billing

FEATURES=frozenset(('identity','vpn','antivirus','family'))
class Denied(PermissionError): pass

@dataclass(frozen=True)
class Grant:
    uid: int
    email: str=field(repr=False)
    feature: str
    customer: str=field(repr=False)
    subscription: str=field(repr=False)
    binding: str=field(repr=False)
    paid_until: int
    prices: tuple=field(repr=False)


def authorize(feature, enrollment, lookup, approved_features, *, now=None):
    """Read-only; explicit per-feature approval + current bound live paid record.
    An enrollment is a private operator record, independently consented and verified.
    Owner access is not an automatic entitlement to paid infrastructure.
    """
    try:
        now=int(time.time()) if now is None else now
        if type(now) is not int or now<0 or feature not in FEATURES or feature not in approved_features:
            raise Denied()
        if not isinstance(enrollment,dict) or enrollment.get('feature')!=feature or any(enrollment.get(k) is not True for k in ('approved','verified','adult','consent')):
            raise Denied()
        email=enrollment['email']; uid=enrollment['uid']; subject=enrollment['subject']; expiry=enrollment['expires']
        if type(uid) is not int or uid<1 or type(expiry) is not int or not now<expiry<=now+86400*30:
            raise Denied()
        if not isinstance(email,str) or email!=email.strip().lower() or len(email)>320 or '@' not in email or not isinstance(subject,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,255}',subject):
            raise Denied()
        user=lookup(email)
        if user is None or type(user['id']) is not int or user['id']!=uid or user['google_sub']!=subject or billing.owner(email):
            raise Denied()
        mode,_,_,prices,path,_=billing.config(allow_closed_live=True)
        if mode!='live' or not path.is_file():raise Denied()
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.row_factory=sqlite3.Row
            if db.execute('PRAGMA application_id').fetchone()[0]!=billing.APP_ID:raise Denied()
            row=db.execute('SELECT uid,email,customer,subscription,binding,status,paid_until FROM accounts WHERE uid=? AND email=?',(uid,email)).fetchone()
            if not row or row['status']!='active' or type(row['paid_until']) is not int or row['paid_until']<=now:raise Denied()
            if any(not isinstance(row[k],str) or not re.fullmatch(pattern,row[k]) for k,pattern in [('customer',r'cus_[A-Za-z0-9]+'),('subscription',r'sub_[A-Za-z0-9]+'),('binding',r'[A-Za-z0-9_-]{16,128}')]):raise Denied()
            return Grant(uid,email,feature,row['customer'],row['subscription'],row['binding'],min(row['paid_until'],expiry),tuple(sorted(prices.items())))
    except Exception:
        raise Denied('Live paid pilot eligibility not verified') from None


def verified_subscription(grant, retrieve, *, now=None):
    """Independent fresh Stripe check; retrieve must expand latest_invoice.
    Reuses Step 816 paid invoice, metadata binding, exact plan and mode validation.
    One lookup only; caller owns scheduling and budget. No charge or mutation.
    """
    try:
        now=int(time.time()) if now is None else now
        if not isinstance(grant,Grant) or type(now) is not int or now<0 or grant.paid_until<=now:raise Denied()
        sub=retrieve(grant.subscription)
        if not isinstance(sub,dict) or sub.get('id')!=grant.subscription:raise Denied()
        if (sub.get('items') or {}).get('has_more') is not False:raise Denied()
        status,paid=billing.subscription_state(sub,{'customer':grant.customer,'binding':grant.binding,'subscription':grant.subscription,'status':'active'},dict(grant.prices),True,now)
        if status!='active' or paid<=now:raise Denied()
        return sub
    except Exception:
        raise Denied('Fresh live paid subscription not verified') from None


def identity_roster(grant, enrollment):
    """Adapter for existing worker; do not persist/export without explicit operator consent."""
    if not isinstance(grant,Grant) or grant.feature!='identity' or enrollment.get('email')!=grant.email or enrollment.get('uid')!=grant.uid or enrollment.get('consent') is not True:raise Denied('Identity consent unavailable')
    return dict(account=str(grant.uid),email=grant.email,verified=True,adult=True,consent=True,expires=grant.paid_until,subscription=grant.subscription,customer=grant.customer)


def vpn_mapping(grant):
    if not isinstance(grant,Grant) or grant.feature!='vpn':raise Denied('VPN eligibility unavailable')
    return (grant.customer,grant.subscription)
