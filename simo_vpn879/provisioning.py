"""Owner-side WireGuard peer allocation. No network, keys, billing or deployment changes.
Call only from a trusted owner process after verifying paid entitlement externally.
Revoked addresses are deliberately never reused until a future audited reclamation procedure.
"""
import base64, binascii, ipaddress, re, sqlite3
from contextlib import closing

class Provisioner:
    def __init__(self, path, network, capacity):
        self.network=ipaddress.IPv4Network(network, strict=True)
        if not self.network.is_private or not 24 <= self.network.prefixlen <= 29:
            raise ValueError('Require private IPv4 /24 through /29')
        if type(capacity) is not int or not 1 <= capacity <= self.network.num_addresses-3:
            raise ValueError('Invalid capacity')
        self.path=path; self.capacity=capacity
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), network TEXT, capacity INTEGER)')
            db.execute('INSERT OR IGNORE INTO settings VALUES (1,?,?)',(str(self.network),capacity))
            if db.execute('SELECT network,capacity FROM settings WHERE id=1').fetchone()!=(str(self.network),capacity):
                raise ValueError('Gateway configuration mismatch')
            db.execute('CREATE TABLE IF NOT EXISTS peers (device TEXT PRIMARY KEY, account TEXT NOT NULL, public_key TEXT UNIQUE NOT NULL, address TEXT UNIQUE NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)')
    def connect(self):
        return sqlite3.connect(self.path,timeout=10)
    @staticmethod
    def identifier(value):
        if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value): raise ValueError('Invalid identifier')
        return value
    @staticmethod
    def key(value):
        try:
            raw=base64.b64decode(value,validate=True)
            if len(raw)!=32 or not any(raw) or base64.b64encode(raw).decode()!=value: raise ValueError()
        except (ValueError,TypeError,binascii.Error): raise ValueError('Invalid public key') from None
        return value
    def enroll(self, account, device, public_key, *, entitlement_verified=False, device_limit=1):
        if entitlement_verified is not True: raise PermissionError('Verified paid entitlement required')
        account=self.identifier(account);device=self.identifier(device);public_key=self.key(public_key)
        if type(device_limit) is not int or not 1<=device_limit<=10:raise ValueError('Invalid device limit')
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT account,public_key,address,revoked FROM peers WHERE device=?',(device,)).fetchone()
            if old:
                if old[:2]!=(account,public_key) or old[3]:raise PermissionError('Device conflict or revoked')
                return old[2]
            if db.execute('SELECT COUNT(*) FROM peers WHERE revoked=0').fetchone()[0]>=self.capacity:raise OverflowError('Gateway capacity reached')
            if db.execute('SELECT COUNT(*) FROM peers WHERE account=? AND revoked=0',(account,)).fetchone()[0]>=device_limit:raise OverflowError('Account device limit reached')
            used={row[0] for row in db.execute('SELECT address FROM peers')}
            address=next((str(ip) for ip in list(self.network.hosts())[1:] if str(ip) not in used),None)
            if address is None:raise OverflowError('Address pool exhausted')
            if db.execute('SELECT 1 FROM peers WHERE public_key=?',(public_key,)).fetchone():raise ValueError('Public key already assigned')
            db.execute('INSERT INTO peers VALUES (?,?,?,?,0)',(device,account,public_key,address))
            return address
    def revoke(self, account, device):
        with closing(self.connect()) as db, db:
            return db.execute('UPDATE peers SET revoked=1 WHERE account=? AND device=? AND revoked=0',(self.identifier(account),self.identifier(device))).rowcount==1
    def desired_peers(self):
        """Desired peer blocks only, not proof of applied gateway state."""
        with closing(self.connect()) as db:
            rows=db.execute('SELECT public_key,address FROM peers WHERE revoked=0 ORDER BY address').fetchall()
        return '\n'.join('[Peer]\nPublicKey = '+key+'\nAllowedIPs = '+addr+'/32\n' for key,addr in rows)
