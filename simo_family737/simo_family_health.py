"""M2G-D local health-report lab. Reports are device claims, not enforcement proof.
No network endpoints, scheduler, browsing data, or production migration.
"""
import time
from .simo_family_guardians import GuardianDenied, _transaction, _family
from .simo_family_pairing import PairingLab, digest
from .simo_family_renewal import RENEW_WINDOW

STALE_SECONDS = 900
REPORT_INTERVAL = 60


def initialize_health(path):
    with _transaction(path, write=True) as db:
        db.execute('SELECT device_id FROM lab_devices LIMIT 0')
        db.execute('CREATE TABLE IF NOT EXISTS lab_health (device_id TEXT PRIMARY KEY REFERENCES lab_devices(device_id) ON DELETE CASCADE, reported_at INTEGER NOT NULL, revision INTEGER NOT NULL CHECK(revision BETWEEN 0 AND 2147483647))')


def report_health(path, device_token, revision, clock=time.time):
    hashed = digest(device_token)
    if type(revision) is not int or not 0 <= revision <= 2147483647:
        raise ValueError('Invalid reported revision.')
    with _transaction(path, write=True) as db:
        now = int(clock())
        row = db.execute('SELECT d.device_id,f.revision FROM lab_devices d JOIN lab_families f ON f.family_id=d.family_id WHERE d.token_hash=? AND d.expires>?', (hashed,now)).fetchone()
        if not row:
            raise GuardianDenied('Credential rejected.')
        device, latest = row
        if revision > latest:
            raise ValueError('Invalid reported revision.')
        previous = db.execute('SELECT reported_at FROM lab_health WHERE device_id=?',(device,)).fetchone()
        if previous and now-previous[0] < REPORT_INTERVAL:
            return {'state':'rate_limited','enforcement_verified':False}
        db.execute('INSERT INTO lab_health VALUES (?,?,?) ON CONFLICT(device_id) DO UPDATE SET reported_at=excluded.reported_at,revision=excluded.revision',(device,now,revision))
        return {'state':'recorded','enforcement_verified':False}


class HealthLab(PairingLab):
    def health(self, family_id):
        key = self._key()
        with _transaction(self.path) as db:
            latest,_ = _family(db,key,family_id)
            now = int(self._clock())
            rows = db.execute('SELECT d.device_id,d.expires,h.reported_at,h.revision FROM lab_devices d LEFT JOIN lab_health h ON h.device_id=d.device_id WHERE d.family_id=? ORDER BY d.device_id',(family_id,)).fetchall()
            result = []
            for device,expires,seen,revision in rows:
                credential = 'expired' if expires<=now else 'renewal_due' if expires-now<=RENEW_WINDOW else 'valid'
                connectivity = 'awaiting_report' if seen is None else 'unverified' if seen>now else 'stale' if now-seen>=STALE_SECONDS else 'recent_report'
                policy = 'unknown' if revision is None or revision>latest else 'reported_current' if revision==latest else 'reported_outdated'
                result.append({'device_id':device,'expires':expires,'credential':credential,'connectivity':connectivity,'policy':policy,'reported_at':seen,'reported_revision':revision,'latest_revision':latest,'enforcement_verified':False})
            return result
