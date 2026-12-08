"""RC17B staged computeDiff adapter. No automatic startup or URL lookups."""
import base64
import http.client
import json
import os
import ssl
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
from simo_security_intel import TYPES, connect, apply
from simo_security_intel_budget import reserve
from simo_security_resource_guard import required, memory_state

HOST = 'webrisk.googleapis.com'
MAX_BYTES = 48 * 1024 * 1024
MIN_INTERVAL = 3600
GLOBAL_SPACING = 61  # whole-second clock; conservative one-minute floor

def global_wait(db):
    db.execute("CREATE TABLE IF NOT EXISTS intel_provider_spacing (id INTEGER PRIMARY KEY CHECK(id=1), next_allowed INTEGER NOT NULL)")
    row = db.execute("SELECT next_allowed FROM intel_provider_spacing WHERE id=1").fetchone()
    return row[0] if row else 0

def extend_global_wait(db, now):
    global_wait(db)
    db.execute("INSERT INTO intel_provider_spacing VALUES (1,?) ON CONFLICT(id) DO UPDATE SET next_allowed=MAX(next_allowed,excluded.next_allowed)", (now+GLOBAL_SPACING,))

class UpdateError(RuntimeError):
    pass

def fetch(kind, token, key):
    if kind not in TYPES or not isinstance(token, bytes) or not key:
        raise UpdateError('Invalid provider configuration')
    query = urlencode({'threatType': kind, 'versionToken': base64.b64encode(token).decode('ascii'), 'constraints.maxDiffEntries': 1048576, 'constraints.maxDatabaseEntries': 1048576, 'constraints.supportedCompressions': 'RAW'})
    conn = http.client.HTTPSConnection(HOST, timeout=30, context=ssl.create_default_context())
    try:
        conn.request('GET', '/v1/threatLists:computeDiff?' + query, headers={'X-Goog-Api-Key': key, 'Accept': 'application/json', 'Accept-Encoding': 'identity'})
        with conn.getresponse() as response:
            if response.status != 200:
                raise UpdateError('Provider HTTP status ' + str(response.status))
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise UpdateError('Provider response exceeds size limit')
            # RC18F-B: release the full wire buffer before JSON parsing.
            # Preserve json.loads(bytes) encoding and surrogate semantics.
            document = raw.decode(json.detect_encoding(raw), 'surrogatepass')
            del raw
            data = json.loads(document)
            del document
            if not isinstance(data, dict):
                raise UpdateError('Invalid provider response')
            return data
    except UpdateError:
        raise
    except Exception:
        raise UpdateError('Provider transport or response failure') from None
    finally:
        conn.close()

def update_once(path, kind, *, transport=None, clock=time.time, progress=None):
    """Explicit invocation only; reserve attempt before network. No retries."""
    if os.getenv('SIMO_SECURITY_INTEL_DOWNLOAD_ENABLED') != 'true':
        return 'disabled'
    if kind not in TYPES:
        raise ValueError('Invalid list')
    key = os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY', '')
    if not key:
        return 'missing_key'
    now = int(clock())
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        # Require the RC17A schema before reserving any request.
        prior = db.execute('SELECT token,next_update FROM lists WHERE kind=?', (kind,)).fetchone()
        db.execute('CREATE TABLE IF NOT EXISTS intel_attempts (kind TEXT PRIMARY KEY, next_attempt INTEGER NOT NULL, outcome TEXT NOT NULL)')
        last = db.execute('SELECT next_attempt FROM intel_attempts WHERE kind=?', (kind,)).fetchone()
        if (prior and now < prior[1]) or (last and now < last[0]):
            return 'not_due'
        # A previous interrupted or failed update requires explicit operator review.
        outcome = db.execute('SELECT outcome FROM intel_attempts WHERE kind=?', (kind,)).fetchone()
        if outcome and outcome[0] not in ('success','reviewed'):
            return 'review_required'
        # RC18G-A: serialize all threat categories in this dedicated DB.
        # Pending survives a crash; only explicit stopped-process recovery may
        # release an interrupted attempt. Never spend budget while blocked.
        if db.execute("SELECT 1 FROM intel_attempts WHERE outcome='pending' LIMIT 1").fetchone():
            return 'provider_busy'
        if now < global_wait(db):
            return 'provider_cooldown'
        if required() and memory_state() != 'ready':
            return 'resource_deferred'
        if not reserve(db, now):
            return 'budget_exhausted'
        extend_global_wait(db, now)
        db.execute('CREATE TABLE IF NOT EXISTS intel_rc18b_accounted (kind TEXT PRIMARY KEY)')
        db.execute('INSERT OR IGNORE INTO intel_rc18b_accounted VALUES (?)',(kind,))
        db.execute('INSERT INTO intel_attempts VALUES (?,?,?) ON CONFLICT(kind) DO UPDATE SET next_attempt=excluded.next_attempt,outcome=excluded.outcome', (kind,now+MIN_INTERVAL,'pending'))
    try:
        if progress is not None:
            progress('Request reserved; downloading provider response')
        data = (transport or fetch)(kind, prior[0] if prior else b'', key)
        finished = max(now, int(clock()))
        # Provider may omit the recommended time; enforce a conservative local floor.
        raw_time = data.get('recommendedNextDiff')
        recommended = int(datetime.fromisoformat(raw_time.replace('Z','+00:00')).timestamp()) if raw_time else finished+MIN_INTERVAL
        next_time = max(recommended, finished+MIN_INTERVAL)
        # Persist the provider wait even if checksum/application subsequently fails.
        with connect(path) as db:
            db.execute('UPDATE intel_attempts SET next_attempt=? WHERE kind=?',(next_time,kind))
        data = dict(data, recommendedNextDiff=datetime.fromtimestamp(next_time,timezone.utc).isoformat())
        if progress is not None:
            progress('Response received; validating checksum and preparing database')
        apply(path, kind, data, prior[0] if prior else b'', finished, progress=progress)
    except Exception:
        with connect(path) as db:
            db.execute('BEGIN IMMEDIATE')
            extend_global_wait(db, max(now, int(clock())))
            db.execute('UPDATE intel_attempts SET outcome=? WHERE kind=?', ('failed',kind))
        return 'review_required'
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        extend_global_wait(db, max(now, int(clock())))
        db.execute('UPDATE intel_attempts SET outcome=? WHERE kind=?', ('success',kind))
    return 'updated'
