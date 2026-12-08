"""RC11 owner-only preview: advisory checks and optional commercial reputation lookup."""
import os
import secrets
import hmac
import ipaddress
import re
import time
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit
import requests
from flask import abort, make_response, render_template, request, jsonify, session
from simo_security_limits import reserve, existing_ledger
from simo_security_probe import tick as probe_tick, snapshot as probe_snapshot
from simo_security_monitor import monitor_tick, monitor_snapshot
from simo_security_alerts import alert_tick, alert_snapshot, test_alert, configuration as alert_configuration
from simo_security_capabilities import wrap_chat
from simo_operations_evidence import snapshot as operations_snapshot
import sqlite3
from pathlib import Path

THREATS = ('MALWARE','SOCIAL_ENGINEERING','UNWANTED_SOFTWARE')


def validate_url(raw):
    if not isinstance(raw,str) or not 1 <= len(raw) <= 2048 or re.search(r'[\s\\\x00-\x1f\x7f]',raw):
        raise ValueError('Enter a complete public HTTP(S) link.')
    u = urlsplit(raw)
    if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None:
        raise ValueError('Only public HTTP(S) links without credentials are supported.')
    # Never forward query strings or fragments which may contain credentials.
    if u.query or u.fragment:
        raise ValueError('Remove query strings and fragments before a provider lookup. This changes the URL checked.')
    host = u.hostname.encode('idna').decode('ascii').lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError('Numeric addresses are not forwarded.')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',host) or '.' not in host or host.rsplit('.',1)[1] in ('local','internal','localhost','test','invalid','example','onion','home','lan','corp','arpa') or not re.search('[a-z]',host.rsplit('.',1)[1]):
        raise ValueError('Only public-style domain names are supported.')
    if u.port not in (None,80,443):
        raise ValueError('Nonstandard ports are not forwarded.')
    return urlunsplit((u.scheme,u.netloc,u.path or '/', '', ''))


def lookup(url,key):
    # No direct requests to the user-provided destination; no redirects or retries.
    with requests.Session() as client:
        client.trust_env = False
        with client.get('https://webrisk.googleapis.com/v1/uris:search',params=[('uri',url),('key',key)]+[('threatTypes',t) for t in THREATS],timeout=(4,6),allow_redirects=False,stream=True) as res:
            if res.status_code != 200:
                raise ValueError('Provider unavailable')
            data = bytearray()
            for chunk in res.iter_content(4096):
                data.extend(chunk)
                if len(data)>32768:
                    raise ValueError('Oversized response')
            import json
            result=json.loads(data)
    if result == {}:
        return {'status':'no_match','message':'No match on the provider lists. This does not establish safety.'}
    types=result.get('threat',{}).get('threatTypes',[])
    if not isinstance(types,list) or not types or any(t not in THREATS for t in types):
        raise ValueError('Unexpected response')
    return {'status':'match','message':'Provider threat match: '+', '.join(types)+'. Do not visit.', '_expiry':result['threat'].get('expireTime')}


class ThreatCache:
    """Owner-preview, process-local cache; never persist URLs or provider keys."""
    def __init__(self):
        self.entries = {}
        self.secret = secrets.token_bytes(32)
        self.lock = threading.Lock()

    def check(self, url, provider_key, ledger_path):
        cache_key = hmac.digest(self.secret, (provider_key + '\0' + ledger_path + '\0' + url).encode(), 'sha256')
        # Serialize preview lookups to avoid duplicate concurrent provider charges.
        with self.lock:
            now = time.time()
            mono = time.monotonic()
            for key, (expiry, deadline, _) in list(self.entries.items()):
                if expiry <= now or deadline <= mono:
                    del self.entries[key]
            if cache_key in self.entries:
                return dict(self.entries[cache_key][2], cached=True), 200
            if not reserve(ledger_path):
                return {'status':'limit','message':'Preview lookup allowance reached. No provider request made.'}, 429
            try:
                result = lookup(url, provider_key)
            except Exception:
                record_provider_outcome(ledger_path, 'failure')
                raise
            record_provider_outcome(ledger_path, 'success')
            expiry_text = result.pop('_expiry', None)
            if result.get('status') == 'match' and isinstance(expiry_text, str):
                try:
                    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z', expiry_text):
                        raise ValueError('Invalid expiry')
                    expiry = datetime.fromisoformat(expiry_text[:-1] + '+00:00').timestamp()
                    ttl = min(300, expiry - time.time())
                    if ttl > 0:
                        if len(self.entries) >= 256:
                            self.entries.pop(next(iter(self.entries)))
                        self.entries[cache_key] = (expiry, time.monotonic()+ttl, dict(result))
                except (ValueError, OverflowError, OSError):
                    pass
            return dict(result, cached=False), 200



def record_provider_outcome(path, outcome):
    # Monitoring must not suppress a genuine threat result.
    try:
        with existing_ledger(path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS security_provider_rc7 (kind TEXT PRIMARY KEY, stamp TEXT NOT NULL)')
            db.execute('INSERT INTO security_provider_rc7 VALUES (?,?) ON CONFLICT(kind) DO UPDATE SET stamp=excluded.stamp', (outcome, datetime.now(timezone.utc).isoformat()))
    except Exception:
        pass


def control_snapshot(path):
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir():
        raise ValueError('Invalid ledger location')
    day = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    with existing_ledger(p) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        daily = monthly = 0
        if 'security_attempts' in tables:
            daily = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE day=?',(day,)).fetchone()[0]
            monthly = db.execute('SELECT COALESCE(SUM(count),0) FROM security_attempts WHERE substr(day,1,7)=?',(day[:7],)).fetchone()[0]
        health = dict(db.execute('SELECT kind,stamp FROM security_provider_rc7')) if 'security_provider_rc7' in tables else {}
    return {'daily':daily,'monthly':monthly,'daily_limit':20,'monthly_limit':200,
            'success':health.get('success'),'failure':health.get('failure')}


ACTIVITY_KEYS = ('links', 'threats', 'scams', 'qr', 'cached')


def activity_snapshot(path, account, increments=()):
    """Only per-account daily aggregates; no submitted content or event log."""
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir():
        raise ValueError('Invalid ledger location')
    day = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    with existing_ledger(p) as db:
        db.execute('CREATE TABLE IF NOT EXISTS security_activity_rc6 (account TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, count INTEGER NOT NULL CHECK(count>=0), PRIMARY KEY(account,day,kind))')
        for kind in increments:
            if kind not in ACTIVITY_KEYS:
                raise ValueError('Invalid activity kind')
            db.execute('INSERT INTO security_activity_rc6 VALUES (?,?,?,1) ON CONFLICT(account,day,kind) DO UPDATE SET count=count+1', (account,day,kind))
        result = {}
        for period, clause, args in [('today',' AND day=?',(day,)), ('month',' AND substr(day,1,7)=?',(day[:7],)), ('all','',())]:
            counts = dict.fromkeys(ACTIVITY_KEYS,0)
            counts.update(db.execute('SELECT kind,SUM(count) FROM security_activity_rc6 WHERE account=?'+clause+' GROUP BY kind',(account,)+args).fetchall())
            result[period] = counts
        return result

def register_simo_security(app, enabled, current_email, verified_owner):
    from simo_family_shield import register_family_shield, configured as family_preview_configured
    register_family_shield(app, enabled, current_email, verified_owner)
    cache = ThreatCache()
    def guard():
        if not enabled() or not verified_owner(current_email()):
            abort(404)
    def activity(increments=()):
        # Stable only while the application secret and account email remain unchanged.
        secret = app.secret_key
        if isinstance(secret,str):
            secret = secret.encode()
        if not secret:
            raise ValueError('Application secret unavailable')
        account = hmac.digest(secret, ('simo-security-activity-v1\0'+current_email().strip().lower()).encode(), 'sha256').hex()
        return activity_snapshot(os.environ['SIMO_SECURITY_LEDGER_PATH'], account, increments)
    def activity_reply(data,status=200):
        response = jsonify(data)
        response.status_code = status
        response.headers['Cache-Control'] = 'no-store'
        return response
    @app.route('/api/simo-security-preview/activity', methods=['GET','POST'])
    def simo_security_activity():
        guard()
        token = session.get('simo_security_csrf','')
        if not token or not hmac.compare_digest(token,request.headers.get('X-Simo-Security-CSRF','')):
            return activity_reply({'message':'Reload the dashboard.'},403)
        increments = ()
        if request.method == 'POST':
            if request.content_length is None or request.content_length>128 or not request.is_json:
                return activity_reply({'message':'Invalid activity request.'},400)
            body = request.get_json(silent=True)
            if not isinstance(body,dict) or set(body) != {'kind'} or body['kind'] not in ('scams','qr'):
                return activity_reply({'message':'Invalid activity request.'},400)
            increments = (body['kind'],)
        try:
            return activity_reply({'activity':activity(increments)})
        except Exception:
            return activity_reply({'message':'Saved activity unavailable.'},503)
    def mode():
        return 'live' if os.getenv('SIMO_SECURITY_WEBRISK_ENABLED','').lower()=='true' and os.getenv('SIMO_SECURITY_WEBRISK_KEY') and os.getenv('SIMO_SECURITY_LEDGER_PATH') else 'demo'
    def probe_enabled():
        return mode() == "live" and os.getenv("SIMO_SECURITY_PROBE_ENABLED", "").lower() == "true"
    # RC12: wrap the already registered chat endpoint only for explicit security help.
    original_chat = app.view_functions.get('api_chat')
    if original_chat is not None:
        app.view_functions['api_chat'] = wrap_chat(original_chat, request, jsonify, enabled, current_email, verified_owner, mode, probe_enabled, alert_configuration)
    # Scheduled probes are opt-in and share the existing provider quota.
    # Start only in an explicitly enabled preview. Multiple worker ticks share
    # one atomic state row; no external messages are emitted.
    def monitor_loop():
        while True:
            try:
                if enabled():
                    if probe_enabled():
                        try:
                            probe_tick(os.environ['SIMO_SECURITY_LEDGER_PATH'], lookup, os.environ['SIMO_SECURITY_WEBRISK_KEY'], record_provider_outcome)
                        except Exception:
                            pass
                    monitor_tick(os.environ['SIMO_SECURITY_LEDGER_PATH'], mode() == 'live')
                    alert_tick(os.environ['SIMO_SECURITY_LEDGER_PATH'])
            except Exception:
                # Old heartbeat becomes stale; no secrets or URLs are logged.
                pass
            time.sleep(30)
    if enabled():
        threading.Thread(target=monitor_loop, name='simo-security-monitor', daemon=True).start()
    @app.get('/api/simo-security-preview/control')
    def simo_security_control():
        guard()
        token = session.get('simo_security_csrf','')
        if not token or not hmac.compare_digest(token, request.headers.get('X-Simo-Security-CSRF','')):
            return activity_reply({'message':'Reload the dashboard.'},403)
        try:
            path = os.environ['SIMO_SECURITY_LEDGER_PATH']
            control = control_snapshot(path)
            try:
                monitoring = monitor_snapshot(path)
            except Exception:
                monitoring = {'state':'unavailable'}
            try:
                alerts = alert_snapshot(path)
            except Exception:
                alerts = {'state':'unavailable'}
            try:
                probe = probe_snapshot(path)
                probe['enabled'] = probe_enabled()
                probe['budget_hold'] = control['daily'] >= 16 or control['monthly'] >= 160
            except Exception:
                probe = {'unavailable':True}
            try:
                from simo_security_intel_monitor import report
                intel = report(os.getenv('SIMO_SECURITY_INTEL_DB_PATH', ''))
            except Exception:
                intel = {'configuration':'unavailable','warnings':[]}
            return activity_reply({'control':control, 'mode':mode(), 'monitor':monitoring, 'alerts':alerts, 'probe':probe, 'intel':intel, 'operations':operations_snapshot()})
        except Exception:
            return activity_reply({'message':'Usage monitoring unavailable.'},503)
    @app.post('/api/simo-security-preview/test-alert')
    def simo_security_test_alert():
        guard()
        token = session.get('simo_security_csrf','')
        if not token or not hmac.compare_digest(token, request.headers.get('X-Simo-Security-CSRF','')):
            return activity_reply({'message':'Reload the dashboard.'},403)
        if request.content_length not in (None, 0):
            return activity_reply({'message':'No request data allowed.'},400)
        try:
            result = test_alert(os.environ['SIMO_SECURITY_LEDGER_PATH'])
            messages = {'accepted':'SMTP server accepted test email. Check your inbox.', 'failed_or_unknown':'Email failed or delivery outcome unknown. No automatic retry.', 'disabled':'External email is disabled.', 'incomplete':'Email configuration incomplete.', 'limit':'Email attempt allowance reached.', 'cooldown':'Wait at least 60 seconds between email attempts.', 'busy':'Another email attempt is in progress or unconfirmed.'}
            return activity_reply({'message':messages.get(result,'Email status unavailable.')}, 200 if result=='accepted' else 409)
        except Exception:
            return activity_reply({'message':'Email attempt unavailable or outcome unknown. Check delivery history.'},503)
    @app.get('/simo-security-preview')
    def simo_security_preview():
        guard()
        token=secrets.token_urlsafe(32)
        session['simo_security_csrf']=token
        from simo_family737.local_preview import local_request, frame_source
        response=make_response(render_template('simo_security.html',security_csrf=token,security_mode=mode(),family_policy_preview=family_preview_configured(),guardian_development=local_request(request)))
        response.headers['Cache-Control']='no-store'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        frame = frame_source(request)
        if frame:
            response.headers['Content-Security-Policy'] += '; frame-src ' + frame
        return response
    @app.post('/api/simo-security-preview/reputation')
    def simo_security_reputation():
        guard()
        def reply(data,status=200):
            response=jsonify(data); response.status_code=status
            response.headers['Cache-Control']='no-store'
            return response
        token=session.get('simo_security_csrf','')
        if not token or not hmac.compare_digest(token,request.headers.get('X-Simo-Security-CSRF','')):
            return reply({'message':'Reload the dashboard before checking.'},403)
        if request.content_length is None or request.content_length>8192 or not request.is_json:
            return reply({'message':'Invalid request.'},400)
        body=request.get_json(silent=True)
        if not isinstance(body,dict):
            return reply({'message':'Invalid request.'},400)
        if mode()=='demo':
            # Synthetic examples only; never imply a genuine provider result.
            if body.get('url')=='https://malware.example/':
                return reply({'status':'demo_match','message':'SIMULATED threat match (test only). No provider was contacted.'})
            if body.get('url')=='https://ordinary.example/':
                return reply({'status':'demo_no_match','message':'SIMULATED no match (test only). No provider was contacted.'})
            return reply({'status':'disabled','message':'Live provider disabled. Only the two synthetic test links are supported.'})
        if body.get('consent') is not True:
            return reply({'message':'Consent required before forwarding a link to the provider.'},400)
        try:
            url=validate_url(body.get('url'))
        except (ValueError,UnicodeError):
            return reply({'message':'Enter a public HTTP(S) domain URL without credentials, query, fragment or unusual port.'},400)
        try:
            data, status = cache.check(url, os.environ['SIMO_SECURITY_WEBRISK_KEY'], os.environ['SIMO_SECURITY_LEDGER_PATH'])
            if data.get('cached'):
                data['message'] += ' Recent confirmed result reused; no new provider request made.'
            if status == 200 and data.get('status') in ('match','no_match'):
                increments = ['links']
                if data['status'] == 'match':
                    increments.append('threats')
                    if data.get('cached') is True:
                        increments.append('cached')
                try:
                    data['activity'] = activity(increments)
                except Exception:
                    # A statistics failure must never suppress a real threat warning.
                    data['activity_unavailable'] = True
            return reply(data, status)
        except Exception:
            # Never log or echo URL/key; count failed attempts conservatively.
            return reply({'status':'unavailable','message':'Lookup unavailable. No safety determination can be made.'},503)
