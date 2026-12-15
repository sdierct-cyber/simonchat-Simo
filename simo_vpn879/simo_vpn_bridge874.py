"""Bridge existing signed paid-peer leases to durable Step 873 quota reservations.
Owner-side publisher only. No customer inputs, no Stripe mutations.
Requires authoritative reconciliation callbacks; never fabricate provider evidence.
"""
import base64, hashlib, json, time
from pathlib import Path
from .simo_growth873 import from_source, month
from .simo_vpn_budget869 import check, number

DOMAIN=b'SIMO-VPN-QUOTA-874\0'
MAX_TTL=120
MAX_BYTES=16384

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode('ascii')

def unique(pairs):
    out={}
    for k,v in pairs:
        check(k not in out);out[k]=v
    return out

def make_grant(path, policy, source, signer, lease, binding, *, clock=time.time, on_reserved=None):
    """Use existing 834 lease and 873 live-account verifier; no independent billing ledger.
    `source` must return the existing 873 trusted source snapshot plus `roster`
    (the existing 837 private registered allocation entries). Source is called once.
    An absent/invalid signed grant must mean no forwarding on the gateway.
    """
    from .gateway_lease834 import verify
    now=int(clock()); peers,deadline=verify(signer.public_key(),lease,now=now,**binding)
    snap=source(); devices=snap['devices']; rows=snap['rows']
    check(type(devices) is dict and type(rows) is list and type(snap['roster']) is list)
    by_uid={}
    for row in rows:
        uid=row['uid'];check(number(uid)>0 and uid not in by_uid);by_uid[uid]=row
    # Bind the *same* private enrollment and peer allocation used by 837.
    from .gateway_lease834 import peer, network
    approved={}; registered=set(); all_devices={}
    for entry in snap['roster']:
        check(set(entry)=={'enrollment','public_key','address'})
        row=entry['enrollment'];uid=row['uid'];addr=entry['address']
        check(uid in by_uid and row==by_uid[uid] and addr not in all_devices)
        k,a=peer(entry['public_key'],addr,network(binding['subnet']),binding['server_key'])
        check((k,a) not in registered);registered.add((k,a));all_devices[addr]=uid
        if (k,a) in peers:approved[addr]=uid
    check(all_devices==devices and peers<=registered and len(approved)==len(peers))
    result=from_source(path,policy,lambda:{**snap,'devices':approved,'subnet':binding['subnet']},clock,on_reserved=on_reserved)
    end=int(clock()); expires=min(deadline,result.get('expires',0))
    check(end<expires<=end+MAX_TTL and result.get('decision')!='hold')
    grants=result['bytes']; check(type(grants) is dict)
    payload={'v':1,'lease_sha256':hashlib.sha256(lease).hexdigest(),
             'server_key':binding['server_key'],'network':binding['subnet'],
             'stamp':snap['stamp'],'expires':expires,
             'groups':[[uid,n,sorted(a for a,u in approved.items() if u==uid)] for uid,n in sorted(grants.items())]}
    return canonical({'payload':payload,'signature':base64.b64encode(signer.sign(DOMAIN+canonical(payload))).decode('ascii')})

def verify_grant(raw,lease,public_key,binding,now):
    from .gateway_lease834 import verify
    import ipaddress
    check(type(raw) is bytes and 0<len(raw)<=MAX_BYTES)
    doc=json.loads(raw.decode('ascii'),object_pairs_hook=unique)
    check(type(doc) is dict and set(doc)=={'payload','signature'})
    p=doc['payload'];public_key.verify(base64.b64decode(doc['signature'],validate=True),DOMAIN+canonical(p))
    check(type(p) is dict and set(p)=={'v','lease_sha256','server_key','network','stamp','expires','groups'})
    check(type(p['v']) is int and p['v']==1 and p['server_key']==binding['server_key'] and p['network']==binding['subnet'])
    check(p['lease_sha256']==hashlib.sha256(lease).hexdigest())
    peers,deadline=verify(public_key,lease,now=now,**binding)
    check(number(p['stamp'])<=now<number(p['expires'])<=min(deadline,p['stamp']+MAX_TTL) and month(p['stamp'])==month(p['expires']))
    allowed={a[:-3] for _,a in peers}; seen=set();uids=set();groups=[]
    check(type(p['groups']) is list and len(p['groups'])<=binding['capacity'])
    for row in p['groups']:
        check(type(row) is list and len(row)==3)
        uid,n,addresses=row
        check(number(uid)>0 and uid not in uids and number(n)>0 and type(addresses) is list and addresses)
        uids.add(uid)
        for addr in addresses:
            check(type(addr) is str and str(ipaddress.IPv4Address(addr))==addr and addr in allowed and addr not in seen)
            seen.add(addr)
        groups.append((uid,n,addresses))
    return p['stamp'],p['expires'],groups
