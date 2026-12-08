"""RC17A offline threat-list foundation. No network, URL processing or verdicts."""
import base64
import hashlib
import hmac
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

TYPES = ('MALWARE', 'SOCIAL_ENGINEERING', 'UNWANTED_SOFTWARE')
MAX_ENTRIES = 2_000_000
MAX_BATCH = 2_000_000

@contextmanager
def connect(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise ValueError('Existing dedicated intelligence database required')
    with closing(sqlite3.connect(p.as_uri()+'?mode=rw', uri=True, timeout=5)) as db:
        with db:
            yield db


def initialize(path):
    """Explicitly create a NEW dedicated DB; never replace an existing file."""
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir():
        raise ValueError('Absolute database path required')
    with p.open('xb'):
        pass
    with connect(p) as db:
        db.execute('CREATE TABLE lists (kind TEXT PRIMARY KEY, token BLOB NOT NULL, updated INTEGER NOT NULL, next_update INTEGER NOT NULL, digest BLOB NOT NULL)')
        db.execute('CREATE TABLE prefixes (kind TEXT NOT NULL, prefix BLOB NOT NULL, PRIMARY KEY(kind,prefix)) WITHOUT ROWID')


def decode(value, limit):
    if not isinstance(value, str) or len(value) > ((limit+2)//3)*4:
        raise ValueError('Invalid base64 size')
    raw = base64.b64decode(value, validate=True)
    if len(raw)>limit:
        raise ValueError('Invalid decoded size')
    return raw


def apply(path, kind, response, expected_token, now=None, *, progress=None):
    """Apply a trusted caller's RAW computeDiff-shaped response atomically.
    Caller must authenticate transport; checksum alone is not authentication.
    No network operations occur in this function.
    """
    if kind not in TYPES or not isinstance(expected_token, bytes):
        raise ValueError('Invalid list or token')
    now = int(datetime.now(timezone.utc).timestamp()) if now is None else int(now)
    if not isinstance(response, dict):
        raise ValueError('Invalid response')
    mode = response['responseType']
    if mode not in ('RESET','DIFF'):
        raise ValueError('Unknown response type')
    token = decode(response['newVersionToken'], 4096)
    checksum = decode(response['checksum']['sha256'], 32)
    if not token or len(checksum)!=32:
        raise ValueError('Missing token/checksum')
    next_update = int(datetime.fromisoformat(response['recommendedNextDiff'].replace('Z','+00:00')).timestamp())
    if next_update <= now:
        raise ValueError('Invalid recommended update time')
    additions = response.get('additions') or {}
    removals = response.get('removals') or {}
    if set(additions)-{'rawHashes'} or set(removals)-{'rawIndices'}:
        raise ValueError('Unsupported compression or response fields')
    groups = additions.get('rawHashes', [])
    if not isinstance(groups,list) or len(groups)>29:
        raise ValueError('Invalid hash groups')
    indices = (removals.get('rawIndices') or {}).get('indices', [])
    if not isinstance(indices,list) or len(indices)>MAX_BATCH or any(type(i) is not int or i<0 for i in indices):
        raise ValueError('Invalid removal indices')
    with connect(path) as db:
        # Keep temporary removal keys and SQLite page caches bounded in RAM.
        db.execute('PRAGMA temp_store=FILE')
        db.execute('PRAGMA cache_size=-2048')
        db.execute('PRAGMA temp.cache_size=-2048')
        db.execute('BEGIN IMMEDIATE')
        prior=db.execute('SELECT token,next_update FROM lists WHERE kind=?',(kind,)).fetchone()
        if (prior[0] if prior else b'') != expected_token:
            raise ValueError('Version conflict')
        if prior and now<prior[1]:
            raise ValueError('Update not due')
        if mode=='RESET':
            if indices:
                raise ValueError('RESET cannot remove indices')
            db.execute('DELETE FROM prefixes WHERE kind=?',(kind,))
        else:
            if not prior:
                raise ValueError('Initial response must RESET')
            if indices:
                db.execute('CREATE TEMP TABLE removal_indices (idx INTEGER PRIMARY KEY)')
                db.execute('CREATE TEMP TABLE removal_keys (prefix BLOB PRIMARY KEY) WITHOUT ROWID')
                try:
                    db.executemany('INSERT INTO removal_indices VALUES (?)', ((i,) for i in indices))
                except (sqlite3.IntegrityError, OverflowError) as exc:
                    raise ValueError('Invalid removal indices') from exc
                targets=iter(db.execute('SELECT idx FROM removal_indices ORDER BY idx'))
                target=next(targets,None)
                for i,(prefix,) in enumerate(db.execute('SELECT prefix FROM prefixes WHERE kind=? ORDER BY prefix',(kind,))):
                    if target is None:
                        break
                    if i==target[0]:
                        db.execute('INSERT INTO removal_keys VALUES (?)',(prefix,))
                        target=next(targets,None)
                if target is not None:
                    raise ValueError('Removal outside list')
                db.execute('DELETE FROM prefixes WHERE kind=? AND prefix IN (SELECT prefix FROM removal_keys)',(kind,))
        added_count=0
        for group in groups:
            size=group['prefixSize']
            if type(size) is not int or not 4<=size<=32:
                raise ValueError('Invalid prefix length')
            encoded=group['rawHashes']
            if not isinstance(encoded,str) or len(encoded)>((MAX_BATCH*size+2)//3)*4 or len(encoded)%4:
                raise ValueError('Invalid base64 size')
            # Each nonfinal encoded block represents a multiple of prefix size.
            # Decode at most 30,000 prefixes at a time; no whole-list Python sets.
            step=40000*size
            for offset in range(0,len(encoded),step):
                piece=encoded[offset:offset+step]
                if offset+step<len(encoded) and '=' in piece:
                    raise ValueError('Invalid base64 padding')
                raw=base64.b64decode(piece,validate=True)
                if len(raw)%size or added_count+len(raw)//size>MAX_BATCH:
                    raise ValueError('Invalid batch size')
                for start in range(0,len(raw),10000*size):
                    end=min(start+10000*size,len(raw))
                    try:
                        db.executemany('INSERT INTO prefixes VALUES (?,?)', ((kind,raw[i:i+size]) for i in range(start,end,size)))
                    except sqlite3.IntegrityError as exc:
                        raise ValueError('Duplicate additions or existing prefix') from exc
                    added_count+=(end-start)//size
                    if progress is not None:
                        progress(f'Inserted {added_count:,} additions (not yet committed)')
        count=db.execute('SELECT COUNT(*) FROM prefixes WHERE kind=?',(kind,)).fetchone()[0]
        if count>MAX_ENTRIES:
            raise ValueError('List capacity exceeded')
        digest=hashlib.sha256()
        for (prefix,) in db.execute('SELECT prefix FROM prefixes WHERE kind=? ORDER BY prefix',(kind,)):
            digest.update(prefix)
        if not hmac.compare_digest(digest.digest(),checksum):
            raise ValueError('Checksum mismatch; old list preserved')
        db.execute('INSERT INTO lists VALUES (?,?,?,?,?) ON CONFLICT(kind) DO UPDATE SET token=excluded.token,updated=excluded.updated,next_update=excluded.next_update,digest=excluded.digest',(kind,token,now,next_update,checksum))
    return count


def snapshot(path, now=None):
    now=int(datetime.now(timezone.utc).timestamp()) if now is None else int(now)
    with connect(path) as db:
        rows={r[0]:r[1:] for r in db.execute('SELECT kind,updated,next_update FROM lists')}
        counts=dict(db.execute('SELECT kind,COUNT(*) FROM prefixes GROUP BY kind'))
    return {k: {'state': 'missing' if k not in rows else ('due' if now>=rows[k][1] else 'not_due'), 'count':counts.get(k,0), 'updated':rows[k][0] if k in rows else None,'next_update':rows[k][1] if k in rows else None} for k in TYPES}


def candidates(path, kind, full_hash, now=None):
    """Offline candidate matches only; never proof of threat or safety."""
    if kind not in TYPES or not isinstance(full_hash,bytes) or len(full_hash)!=32:
        raise ValueError('Invalid hash or list')
    now=int(datetime.now(timezone.utc).timestamp()) if now is None else int(now)
    with connect(path) as db:
        db.execute('BEGIN')
        row=db.execute('SELECT updated,next_update FROM lists WHERE kind=?',(kind,)).fetchone()
        if not row or not row[0]<=now<row[1]:
            return None
        return any(db.execute('SELECT 1 FROM prefixes WHERE kind=? AND prefix=?',(kind,full_hash[:n])).fetchone() for n in range(4,33))
