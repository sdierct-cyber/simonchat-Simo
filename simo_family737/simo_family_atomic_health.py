"""M2G-P atomic health lab; reported health is never proof of enforcement.
Fresh lab database only. Authenticated interval-limited reports consume budget;
invalid operations roll back. No network, real authentication or browsing data.
"""
import time
from .simo_family_guardians import GuardianDenied, _transaction, _family, MAX_REVISION
from .simo_family_pairing import digest
from .simo_family_renewal import RENEW_WINDOW
from .simo_family_health import REPORT_INTERVAL, STALE_SECONDS
from .simo_family_atomic import _reserve
from .simo_family_atomic_pairing import AtomicPairingLab


def atomic_report_health(path, device_token, revision, clock=time.time):
    hashed = digest(device_token)
    if type(revision) is not int or not 0 <= revision <= MAX_REVISION:
        raise ValueError('Invalid reported revision.')
    with _transaction(path, write=True) as db:
        now = int(clock())
        row = db.execute('SELECT d.device_id,f.revision FROM lab_devices d JOIN lab_families f ON f.family_id=d.family_id WHERE d.token_hash=? AND d.expires>?', (hashed,now)).fetchone()
        if not row:
            raise GuardianDenied('Credential rejected.')
        device, latest = row
        if revision > latest:
            raise ValueError('Invalid reported revision.')
        _reserve(db, 'device:'+device, now)
        previous = db.execute('SELECT reported_at FROM lab_health WHERE device_id=?',(device,)).fetchone()
        if previous and now-previous[0] < REPORT_INTERVAL:
            result = {'state':'rate_limited','enforcement_verified':False}
        else:
            db.execute('INSERT INTO lab_health VALUES (?,?,?) ON CONFLICT(device_id) DO UPDATE SET reported_at=excluded.reported_at,revision=excluded.revision',(device,now,revision))
            result = {'state':'recorded','enforcement_verified':False}
    return result


class AtomicHealthLab(AtomicPairingLab):
    def health(self, family_id):
        with _transaction(self.path, write=True) as db:
            now = int(self.clock())
            key = self._authorize(now)
            latest,_ = _family(db,key,family_id)
            self._account(db,key,now)
            rows = db.execute('SELECT d.device_id,d.expires,h.reported_at,h.revision FROM lab_devices d LEFT JOIN lab_health h ON h.device_id=d.device_id WHERE d.family_id=? ORDER BY d.device_id',(family_id,)).fetchall()
            result = []
            for device,expires,seen,revision in rows:
                credential = 'expired' if expires<=now else 'renewal_due' if expires-now<=RENEW_WINDOW else 'valid'
                connectivity = 'awaiting_report' if seen is None else 'unverified' if seen>now else 'stale' if now-seen>=STALE_SECONDS else 'recent_report'
                policy = 'unknown' if revision is None or revision>latest else 'reported_current' if revision==latest else 'reported_outdated'
                result.append({'device_id':device,'expires':expires,'credential':credential,'connectivity':connectivity,'policy':policy,'reported_at':seen,'reported_revision':revision,'latest_revision':latest,'enforcement_verified':False})
        return result
