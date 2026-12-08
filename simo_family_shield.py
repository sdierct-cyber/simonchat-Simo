"""RC18G-M1: owner-only policy draft. No device enrollment or enforcement."""
import hmac
import ipaddress
import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

MAX_DOMAINS = 50


def normalize_domains(text):
    if not isinstance(text, str) or len(text) > 16384:
        raise ValueError('Enter up to 50 domain names, one per line.')
    entries = [x.strip().lower() for x in text.splitlines() if x.strip()]
    if len(entries) > MAX_DOMAINS:
        raise ValueError('Use no more than 50 domain names.')
    result = set()
    for host in entries:
        if len(host) > 253 or not re.fullmatch(r'[a-z0-9.-]+', host):
            raise ValueError('Use plain ASCII domain names, without URLs, paths, ports or wildcards.')
        labels = host.split('.')
        if len(labels) < 2 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels) or not re.search('[a-z]', labels[-1]):
            raise ValueError('Use valid public-style domain names.')
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError('IP addresses are not supported.')
        if labels[-1] in {'local','localhost','internal','lan','home','arpa','onion'} or host == 'simonchat.ai' or host.endswith('.simonchat.ai'):
            raise ValueError('Local addresses and Simo service domains cannot be added.')
        result.add(host)
    return sorted(result)


def configured():
    return os.getenv('SIMO_FAMILY_SHIELD_PREVIEW', '') == 'true'


def _path(path):
    if not path:
        raise ValueError('Policy database path not configured.')
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir() or p.name != 'simo-family-shield.db' or p.is_symlink():
        raise ValueError('Use a dedicated absolute policy database path.')
    return p


def load_policy(path):
    p = _path(path)
    if not p.exists():
        return 0, []
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        row = db.execute('SELECT revision, domains FROM family_policy WHERE id=1').fetchone()
    if not row or not isinstance(row[0], int) or row[0] < 1:
        raise ValueError('Policy unavailable.')
    return row[0], normalize_domains(row[1])


def save_policy(path, expected_revision, text):
    domains = normalize_domains(text)
    if type(expected_revision) is not int or not 0 <= expected_revision < 2147483647:
        raise ValueError('Invalid revision.')
    p = _path(path)
    if not p.exists() and expected_revision != 0:
        raise ValueError('Another change was saved. Reload before editing.')
    with closing(sqlite3.connect(p, timeout=3)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS family_policy (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL CHECK(revision>0), domains TEXT NOT NULL)')
        row = db.execute('SELECT revision FROM family_policy WHERE id=1').fetchone()
        current = row[0] if row else 0
        if current != expected_revision:
            raise ValueError('Another change was saved. Reload before editing.')
        db.execute('INSERT INTO family_policy VALUES (1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision, domains=excluded.domains', (current+1, '\n'.join(domains)))
    return current+1, domains


def register_family_shield(app, enabled, current_email, verified_owner):
    from flask import abort, make_response, render_template, request, session, redirect, url_for

    @app.route('/simo-family-shield-preview', methods=['GET','POST'])
    def simo_family_shield_preview():
        if not configured() or not enabled() or not verified_owner(current_email()):
            abort(404)
        path = os.getenv('SIMO_FAMILY_SHIELD_DB_PATH', '')
        message = ''
        status = 200
        if request.method == 'POST':
            if request.content_length is None or request.content_length > 32768 or request.mimetype != 'application/x-www-form-urlencoded':
                abort(400)
            token = session.get('simo_family_csrf', '')
            if not token or not hmac.compare_digest(token.encode('utf-8'), request.form.get('csrf','').encode('utf-8')):
                abort(403)
            if set(request.form) != {'csrf','revision','domains'} or any(len(request.form.getlist(k)) != 1 for k in request.form):
                abort(400)
            try:
                save_policy(path, int(request.form['revision']), request.form['domains'])
                session['simo_family_saved'] = True
                response = redirect(url_for('simo_family_shield_preview'), code=303)
                response.headers['Cache-Control'] = 'no-store'
                return response
            except ValueError as exc:
                message = str(exc) if str(exc) in {'Another change was saved. Reload before editing.'} else 'Draft not saved. Check domain names and configuration.'
                status = 400
            except (sqlite3.Error, OSError):
                message = 'Draft storage unavailable. Nothing can be confirmed.'
                status = 503
        try:
            revision, domains = load_policy(path)
            available = True
        except (ValueError, sqlite3.Error, OSError):
            revision, domains, available = 0, [], False
            message = 'Policy storage unavailable. No restrictions can be confirmed.'
            status = 503
        token = session.get('simo_family_csrf') or secrets.token_urlsafe(32)
        session['simo_family_csrf'] = token
        response = make_response(render_template('simo_family_shield.html', revision=revision, domains='\n'.join(domains), csrf=token, available=available, message=message, saved=bool(session.pop('simo_family_saved', False)) and not message and available), status)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Content-Security-Policy'] = "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        return response
