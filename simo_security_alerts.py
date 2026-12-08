"""RC10 optional owner email alerts. Disabled by default; never sends user content."""
import os
import json
import re
import ssl
import smtplib
import sqlite3
from contextlib import closing
from email.message import EmailMessage
from datetime import datetime, timezone, timedelta
from pathlib import Path

DAILY_LIMIT, MONTHLY_LIMIT = 5, 30
COOLDOWN = 60
PREFIX = 'SIMO_SECURITY_ALERT_'


def configuration():
    if os.getenv(PREFIX+'ENABLED', '').lower() != 'true':
        return 'disabled', None
    cfg = {k: os.getenv(PREFIX+k, '') for k in ('HOST','USERNAME','PASSWORD','FROM','TO')}
    if not all(cfg.values()):
        return 'incomplete', None
    address = r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'
    if not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', cfg['HOST']) or any(not re.fullmatch(address, cfg[k]) or len(cfg[k])>254 for k in ('FROM','TO')):
        return 'incomplete', None
    return 'configured', cfg


def connect(path):
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise ValueError('Existing ledger required')
    return sqlite3.connect(p.as_uri()+'?mode=rw', uri=True, timeout=5)


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS security_alert_outbox_rc18d (id INTEGER PRIMARY KEY CHECK(id=1), attempt_id INTEGER NOT NULL, body TEXT NOT NULL, event_count INTEGER NOT NULL, state TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS security_alert_review_rc18d (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL, attempt_id INTEGER NOT NULL, decision TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS security_alert_cursor_rc10 (id INTEGER PRIMARY KEY CHECK(id=1), cursor INTEGER NOT NULL, enabled INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS security_alert_attempts_rc10 (id INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL)')


def counts(db, now):
    day = now.strftime('%Y-%m-%d')
    daily = db.execute('SELECT COUNT(*) FROM security_alert_attempts_rc10 WHERE substr(stamp,1,10)=?',(day,)).fetchone()[0]
    monthly = db.execute('SELECT COUNT(*) FROM security_alert_attempts_rc10 WHERE substr(stamp,1,7)=?',(day[:7],)).fetchone()[0]
    return daily, monthly


def reserve(db, now, kind):
    daily, monthly = counts(db, now)
    if daily >= DAILY_LIMIT or monthly >= MONTHLY_LIMIT:
        return None, 'limit'
    last = db.execute('SELECT stamp FROM security_alert_attempts_rc10 ORDER BY id DESC LIMIT 1').fetchone()
    if last and (now-datetime.fromisoformat(last[0])).total_seconds() < COOLDOWN:
        return None, 'cooldown'
    if db.execute("SELECT 1 FROM security_alert_attempts_rc10 WHERE outcome='reserved' AND stamp>=? LIMIT 1", ((now-timedelta(minutes=5)).isoformat(),)).fetchone():
        return None, 'busy'
    row = db.execute('INSERT INTO security_alert_attempts_rc10(stamp,kind,outcome) VALUES (?,?,?)',(now.isoformat(),kind,'reserved'))
    return row.lastrowid, 'reserved'


def send_email(cfg, subject, content):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = cfg['FROM'], cfg['TO'], subject
    message.set_content(content)
    client = smtplib.SMTP_SSL(cfg['HOST'], 465, timeout=10, context=ssl.create_default_context())
    try:
        client.login(cfg['USERNAME'], cfg['PASSWORD'])
        refused = client.send_message(message, from_addr=cfg['FROM'], to_addrs=[cfg['TO']])
        if refused:
            raise RuntimeError('Recipient rejected')
    finally:
        try:
            client.quit()
        except Exception:
            client.close()


def attempt(path, cfg, ident, subject, content, sender=send_email):
    # Reserve before network I/O, never retry ambiguous SMTP outcomes automatically.
    outcome = 'accepted'
    try:
        sender(cfg, subject, content)
    except Exception:
        outcome = 'failed_or_unknown'
    with closing(connect(path)) as db, db:
        db.execute('UPDATE security_alert_attempts_rc10 SET outcome=? WHERE id=? AND outcome=?',(outcome,ident,'reserved'))
    return outcome


def _deliver_batch(path, cfg, ident, body, sender):
    # An interrupted process leaves the durable batch reserved for owner review.
    outcome = 'accepted'
    try:
        sender(cfg, 'Simo Security — owner notices', body)
    except Exception:
        outcome = 'failed_or_unknown'
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        changed = db.execute("UPDATE security_alert_attempts_rc10 SET outcome=? WHERE id=? AND outcome='reserved'", (outcome, ident)).rowcount
        if changed != 1:
            raise RuntimeError('Alert attempt state conflict')
        if outcome == 'accepted':
            changed = db.execute('DELETE FROM security_alert_outbox_rc18d WHERE id=1 AND attempt_id=?', (ident,)).rowcount
        else:
            changed = db.execute("UPDATE security_alert_outbox_rc18d SET state='review_required' WHERE id=1 AND attempt_id=?", (ident,)).rowcount
        if changed != 1:
            raise RuntimeError('Alert batch state conflict')
    return outcome


def alert_tick(path, now=None, sender=send_email):
    now = now or datetime.now(timezone.utc)
    state, cfg = configuration()
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        schema(db)
        latest = db.execute('SELECT COALESCE(MAX(id),0) FROM security_notices_rc9').fetchone()[0]
        old = db.execute('SELECT cursor,enabled FROM security_alert_cursor_rc10 WHERE id=1').fetchone()
        active = state == 'configured'
        batch = db.execute('SELECT attempt_id,state FROM security_alert_outbox_rc18d WHERE id=1').fetchone()
        # Never replay disabled-period history. A previously reserved batch survives.
        if not active or not old or not old[1] or latest < old[0]:
            db.execute('INSERT INTO security_alert_cursor_rc10 VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET cursor=excluded.cursor,enabled=excluded.enabled',(latest,int(active)))
            # Replay only currently active intelligence warnings, not historical notices.
            # Cursor and replay are committed atomically, including with a retained batch.
            if active and os.getenv('SIMO_SECURITY_INTEL_NOTICE_ENABLED') == 'true':
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='intel_notice_state_rc17'").fetchone():
                    row = db.execute('SELECT warnings FROM intel_notice_state_rc17 WHERE id=1').fetchone()
                    if row:
                        for warning in sorted(set(json.loads(row[0]))):
                            db.execute('INSERT INTO security_notices_rc9(stamp,kind,message) VALUES (?,?,?)', (now.isoformat(),'warning','Threat intelligence: '+warning))
            return ('review_required' if batch else 'baseline') if active else state
        if batch:
            return 'review_required'
        events = db.execute("SELECT id,stamp,kind,message FROM security_notices_rc9 WHERE id>? AND kind IN ('warning','cleared') ORDER BY id",(old[0],)).fetchall()
        if not events:
            db.execute('UPDATE security_alert_cursor_rc10 SET cursor=? WHERE id=1',(latest,))
            return 'idle'
        ident, result = reserve(db,now,'automatic')
        if ident is None:
            return result
        body = 'Simo Security owner notice transitions (UTC):\n\n' + '\n'.join(f'{stamp} | {kind.upper()} | {message}' for _,stamp,kind,message in events)
        body += '\n\nThese are recorded conditions, not proof of continuous protection. Review the private owner dashboard.'
        # Cursor and durable payload committed together before any SMTP operation.
        db.execute('INSERT INTO security_alert_outbox_rc18d VALUES (1,?,?,?,?)', (ident,body,len(events),'reserved'))
        db.execute('UPDATE security_alert_cursor_rc10 SET cursor=? WHERE id=1',(latest,))
    return _deliver_batch(path,cfg,ident,body,sender)


def review_batch(path, decision, *, confirm_all_processes_stopped=False, now=None, sender=send_email):
    """Local owner action only. Retry may duplicate an ambiguously delivered email."""
    if not confirm_all_processes_stopped or decision not in ('acknowledge','retry'):
        raise ValueError('Explicit review and stopped processes required')
    now = now or datetime.now(timezone.utc)
    state,cfg = configuration()
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        schema(db)
        batch = db.execute('SELECT attempt_id,body FROM security_alert_outbox_rc18d WHERE id=1').fetchone()
        if not batch:
            return 'nothing_pending'
        old,body = batch
        if decision == 'retry':
            if state != 'configured':
                return state
            # Do not bypass the existing reservation cooldown or allowance.
            ident,result = reserve(db,now,'automatic')
            if ident is None:
                return result
        db.execute("UPDATE security_alert_attempts_rc10 SET outcome='failed_or_unknown' WHERE id=? AND outcome='reserved'", (old,))
        db.execute('INSERT INTO security_alert_review_rc18d(stamp,attempt_id,decision) VALUES (?,?,?)', (now.isoformat(),old,decision))
        if decision == 'acknowledge':
            db.execute('DELETE FROM security_alert_outbox_rc18d WHERE id=1')
            return 'acknowledged'
        db.execute("UPDATE security_alert_outbox_rc18d SET attempt_id=?,state='reserved' WHERE id=1", (ident,))
    return _deliver_batch(path,cfg,ident,body,sender)


def test_alert(path, now=None, sender=send_email):
    now = now or datetime.now(timezone.utc)
    state,cfg = configuration()
    if cfg is None:
        return state
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        schema(db)
        ident,result = reserve(db,now,'test')
    if ident is None:
        return result
    return attempt(path,cfg,ident,'Simo Security — test notification','This is an owner-requested Simo Security test notification. No user browsing or message data is included.',sender)


def alert_snapshot(path, now=None):
    now = now or datetime.now(timezone.utc)
    state,_ = configuration()
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        schema(db)
        daily,monthly = counts(db,now)
        history = [{'stamp':s,'kind':k,'outcome':o} for s,k,o in db.execute('SELECT stamp,kind,outcome FROM security_alert_attempts_rc10 ORDER BY id DESC LIMIT 20')]
        cursor = db.execute('SELECT cursor,enabled FROM security_alert_cursor_rc10 WHERE id=1').fetchone()
        pending = 0
        if cursor and cursor[1] and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='security_notices_rc9'").fetchone():
            pending = db.execute("SELECT COUNT(*) FROM security_notices_rc9 WHERE id>? AND kind IN ('warning','cleared')",(cursor[0],)).fetchone()[0]
        batch = db.execute('SELECT attempt_id,event_count,state FROM security_alert_outbox_rc18d WHERE id=1').fetchone()
        if batch:
            pending += batch[1]
    return {'delivery_review_required':bool(batch),'retained_batch':({'attempt_id':batch[0],'events':batch[1],'state':batch[2]} if batch else None),'state':state,'daily':daily,'monthly':monthly,'daily_limit':DAILY_LIMIT,'monthly_limit':MONTHLY_LIMIT,'history':history,'pending':pending}
