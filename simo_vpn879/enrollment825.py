"""Owner-side pilot enrollment. No public API, key generation or network changes on import.
Only public configuration is returned; a trusted owner delivers it to the verified
account/device out of band. Never treat an enrolled peer as a working VPN.
"""
import ipaddress
import re
import subprocess
import time
from contextlib import closing
from .provisioning import Provisioner
from .vpn_entitlements import EntitlementService
from .gateway import reconcile


def validate_gateway(endpoint, server_key, network):
    # IPv4-only pilot. Hostname or globally routable IPv4, explicit UDP port.
    if not isinstance(endpoint, str) or len(endpoint) > 260:
        raise ValueError('Invalid gateway endpoint')
    host, sep, port = endpoint.rpartition(':')
    if not sep or not re.fullmatch(r'[0-9]{1,5}',port) or not 1 <= int(port) <= 65535:
        raise ValueError('Invalid gateway port')
    try:
        addr = ipaddress.IPv4Address(host)
    except ValueError:
        labels=host.split('.')
        if len(labels)<2 or len(host)>253 or not re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*',labels[-1]) or labels[-1].lower() in {'localhost','local','invalid','test','example','internal'} or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',x) for x in labels):
            raise ValueError('Require public gateway hostname') from None
    else:
        if not addr.is_global or addr.is_multicast or addr.is_reserved:
            raise ValueError('Require public gateway IPv4 address')
    return endpoint, Provisioner.key(server_key), str(network.network_address+1)


class PilotEnrollment:
    def __init__(self, provisioner, retrieve, approved_prices, *, interface, endpoint, server_key, enabled=False, runner=None):
        self.p=provisioner
        self.endpoint,self.server_key,self.gateway_ip=validate_gateway(endpoint,server_key,provisioner.network)
        if not re.fullmatch(r'simo[a-zA-Z0-9_-]{1,11}',interface):
            raise ValueError('Require dedicated Simo interface')
        if provisioner.capacity>20: raise ValueError('Pilot capacity limited to 20 devices')
        self.interface=interface; self.enabled=enabled is True
        self.runner=runner or subprocess.run
        def live_retrieve(subscription):
            result=retrieve(subscription)
            if not isinstance(result,dict) or result.get('livemode') is not True:
                raise PermissionError('Live subscription evidence required')
            return result
        self.service=EntitlementService(provisioner,live_retrieve,approved_prices,max_checks=20)

    def _gateway(self, *, approved_peers=None):
        def read(field):
            return self.runner(['/usr/bin/wg','show',self.interface,field],check=True,capture_output=True,text=True,timeout=15).stdout.strip()
        if read('public-key')!=self.server_key or read('listen-port')!=self.endpoint.rpartition(':')[2]:
            raise RuntimeError('Gateway key or listen port mismatch')
        return reconcile(self.p,self.interface,dedicated=True,apply=False,runner=self.runner,approved_peers=approved_peers)

    def enroll(self, account, device, key, mapping, *, verified_owner_roster=False):
        # mapping MUST be from a private trusted owner roster, not a request body.
        if not self.enabled or verified_owner_roster is not True:
            raise PermissionError('Explicit owner pilot approval required')
        account=Provisioner.identifier(account); device=Provisioner.identifier(device); key=Provisioner.key(key)
        if key==self.server_key: raise ValueError('Client key cannot be gateway key')
        self._gateway()  # refuse unknown peers before calling Stripe
        return self.service.enroll(account,device,key,mapping,device_limit=1)

    def profile(self, account, device, mapping, *, verified_owner_roster=False):
        if not self.enabled or verified_owner_roster is not True:
            raise PermissionError('Explicit owner pilot approval required')
        account=Provisioner.identifier(account); device=Provisioner.identifier(device)
        with closing(self.p.connect()) as db:
            row=db.execute('SELECT public_key,address FROM peers WHERE account=? AND device=? AND revoked=0',(account,device)).fetchone()
        if not row: raise PermissionError('No active device allocation')
        if not self.service.check(mapping,int(time.time())): raise PermissionError('Live entitlement required')
        evidence=self._gateway()
        if evidence['remove'] or evidence['update']:
            raise RuntimeError('Gateway peer reconciliation pending')
        with closing(self.p.connect()) as db:
            if db.execute('SELECT public_key,address FROM peers WHERE account=? AND device=? AND revoked=0',(account,device)).fetchone()!=row:
                raise PermissionError('Allocation changed')
        # Narrow pilot route only: gateway tunnel IP. No internet exit, DNS or IPv6 claims.
        # No client or gateway private key; client supplies private key locally.
        return {'state':'pilot_peer_configured','client_public_key':row[0],
                'configuration_fragment':f'Address = {row[1]}/32\n\n[Peer]\nPublicKey = {self.server_key}\nEndpoint = {self.endpoint}\nAllowedIPs = {self.gateway_ip}/32\nPersistentKeepalive = 25\n',
                'scope':'gateway connectivity only; internet traffic is not routed through Simo',
                'traffic_protection_verified':False}
