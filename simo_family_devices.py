"""RC18G-M2B: isolated single-owner device credential and read-only policy prototype.
Not imported by production Flask. No guardian enrollment or browser enforcement.
"""
import argparse
from contextlib import closing
import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
import secrets
import sqlite3
import time

from simo_family_shield import load_policy

MAX_DEVICES = 8
TTL = 86400
PORT = 5001
TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{43}')
ID_RE = re.compile(r'[0-9a-f]{32}')


class DeviceDenied(Exception):
    pass


class PolicyUnavailable(Exception):
    pass


def device_path(path):
    p = Path(path)
    if not p.is_absolute() or not p.parent.is_dir() or p.name != 'simo-family-devices-test.db' or p.is_symlink():
        raise ValueError('Dedicated absolute development device database required.')
    return p


def policy_snapshot(path):
    # Missing policy is not an empty policy: never silently clear restrictions.
    p = Path(path)
    if not p.is_file():
        raise PolicyUnavailable('Saved policy unavailable.')
    try:
        revision, domains = load_policy(str(p))
        if revision < 1:
            raise ValueError('No saved policy.')
        return revision, domains
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise PolicyUnavailable('Saved policy unavailable.') from exc


def _digest(token):
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise DeviceDenied('Credential rejected.')
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def _now(now):
    return int(time.time()) if now is None else int(now)


def issue(path, policy_path, now=None):
    """Only callable by the local operator, never a web endpoint."""
    policy_snapshot(policy_path)
    p = device_path(path)
    stamp = _now(now)
    token = secrets.token_urlsafe(32)
    device_id = secrets.token_hex(16)
    expires = stamp + TTL
    with closing(sqlite3.connect(p, timeout=3)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS family_devices (device_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL)')
        db.execute('DELETE FROM family_devices WHERE expires<=?', (stamp,))
        if db.execute('SELECT COUNT(*) FROM family_devices').fetchone()[0] >= MAX_DEVICES:
            raise ValueError('Development device limit reached. Revoke a device first.')
        db.execute('INSERT INTO family_devices VALUES (?,?,?)', (device_id, _digest(token), expires))
    return {'device_id': device_id, 'token': token, 'expires': expires}


def revoke(path, device_id):
    if not isinstance(device_id, str) or not ID_RE.fullmatch(device_id):
        raise ValueError('Invalid device identifier.')
    p = device_path(path)
    if not p.is_file():
        return False
    with closing(sqlite3.connect(p.as_uri()+'?mode=rw', uri=True, timeout=3)) as db, db:
        return db.execute('DELETE FROM family_devices WHERE device_id=?', (device_id,)).rowcount == 1


def list_devices(path, now=None):
    p = device_path(path)
    if not p.is_file():
        return []
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        rows = db.execute('SELECT device_id,expires FROM family_devices WHERE expires>? ORDER BY device_id', (_now(now),)).fetchall()
    return [{'device_id': row[0], 'expires': row[1]} for row in rows]


def retrieve(path, policy_path, token, now=None):
    digest = _digest(token)
    p = device_path(path)
    if not p.is_file():
        raise DeviceDenied('Credential rejected.')
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        row = db.execute('SELECT 1 FROM family_devices WHERE token_hash=? AND expires>?', (digest, _now(now))).fetchone()
    if not row:
        raise DeviceDenied('Credential rejected.')
    revision, domains = policy_snapshot(policy_path)
    return {'revision': revision, 'domains': domains, 'enforcement_verified': False, 'scope': 'single_owner_development'}


class LocalPolicyServer(HTTPServer):
    # Fixed IPv4 loopback, no proxy support, no production Flask routes.
    def __init__(self, path, policy_path, port=PORT):
        self.device_db = device_path(path)
        self.policy_db = Path(policy_path)
        super().__init__(('127.0.0.1', port), LocalPolicyHandler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        return sock, address

    def handle_error(self, request, client_address):
        # Never log request details, tokens, or browsing data.
        pass


class LocalPolicyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def version_string(self):
        return 'Simo-Family-Development'

    def reply(self, status, data):
        body = json.dumps(data, separators=(',', ':')).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'")
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)
        self.close_connection = True

    def send_error(self, code, message=None, explain=None):
        # Do not reflect request content in errors.
        self.reply(code, {'error': 'Request rejected.'})

    def do_GET(self):
        # Only a local explicit test client; no cross-origin browser access yet.
        if (self.client_address[0] != '127.0.0.1' or
                self.headers.get_all('Host') != [f'127.0.0.1:{self.server.server_port}'] or
                any(self.headers.get_all(h) is not None for h in ('Origin','Forwarded','X-Forwarded-For','X-Forwarded-Host','X-Forwarded-Proto','Transfer-Encoding')) or
                self.headers.get_all('Content-Length') not in (None, ['0']) or
                self.path != '/family-policy'):
            return self.reply(404, {'error': 'Not found.'})
        auth = self.headers.get_all('Authorization') or []
        if len(auth) != 1 or not auth[0].startswith('Bearer '):
            return self.reply(401, {'error': 'Credential rejected.'})
        try:
            data = retrieve(self.server.device_db, self.server.policy_db, auth[0][7:])
        except DeviceDenied:
            return self.reply(401, {'error': 'Credential rejected.'})
        except (PolicyUnavailable, ValueError, OSError, sqlite3.Error):
            return self.reply(503, {'error': 'Policy unavailable. Do not clear existing restrictions.'})
        return self.reply(200, data)

    def do_POST(self):
        return self.reply(405, {'error': 'Read-only endpoint.'})

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = do_POST


def main():
    parser = argparse.ArgumentParser(description='Local operator-only Family Shield development tool. No production use.')
    parser.add_argument('action', choices=['issue','list','revoke','serve'])
    parser.add_argument('device_id', nargs='?')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if Path.cwd().resolve() != root or root.name != 'Simo-Production-RC18GJ':
        parser.error('Run from the isolated Simo-Production-RC18GJ project root.')
    if (args.action == 'revoke') != (args.device_id is not None):
        parser.error('Only revoke requires a device ID.')
    path = root/'runtime-test'/'simo-family-devices-test.db'
    policy = root/'runtime-test'/'simo-family-shield.db'
    try:
        if args.action == 'issue':
            print('PRIVATE: token shown once. Do not share or paste into chat.')
            print(json.dumps(issue(path, policy)))
        elif args.action == 'list':
            print(json.dumps(list_devices(path)))
        elif args.action == 'revoke':
            print('Revoked:', revoke(path, args.device_id))
        else:
            with LocalPolicyServer(path, policy) as server:
                print(f'Local development only: http://127.0.0.1:{PORT}/family-policy', flush=True)
                print('No Chrome enforcement. Ctrl+C to stop.', flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except (ValueError, PolicyUnavailable, OSError, sqlite3.Error):
        parser.exit(1, 'Development operation unavailable. Check local paths, policy and device limits.\n')


if __name__ == '__main__':
    main()
