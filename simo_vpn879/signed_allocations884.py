"""Import only cryptographically verified, current peer allocations into the gateway DB."""
import contextlib
import ipaddress


def remember(provisioner, peers):
    # Caller must verify the signed lease and high-water mark before calling this.
    if not isinstance(peers,frozenset) or len(peers)>provisioner.capacity:raise ValueError('Invalid peer set')
    with contextlib.closing(provisioner.connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        for key,cidr in sorted(peers):
            key=provisioner.key(key);ip=ipaddress.IPv4Interface(cidr)
            if ip.network.prefixlen!=32 or ip.ip not in provisioner.network or ip.ip in (provisioner.network.network_address,provisioner.network.broadcast_address,provisioner.network.network_address+1):raise ValueError('Invalid signed address')
            address=str(ip.ip)
            bykey=db.execute('SELECT address,revoked FROM peers WHERE public_key=?',(key,)).fetchone()
            byaddr=db.execute('SELECT public_key FROM peers WHERE address=?',(address,)).fetchone()
            if bykey:
                if bykey!=(address,0) or byaddr!=(key,):raise ValueError('Existing allocation conflict')
                continue
            if byaddr or (int(ip.ip)&255)<32:raise ValueError('Reserved or previously allocated address')
            import hashlib
            device='signed884-'+hashlib.sha256(key.encode('ascii')).hexdigest()
            db.execute('INSERT INTO peers(device,account,public_key,address,revoked) VALUES(?,?,?,?,0)',(device,'signed884',key,address))
