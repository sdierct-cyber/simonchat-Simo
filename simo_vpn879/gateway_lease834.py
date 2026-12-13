"""Short-lived signed gateway authorization. No transport or scheduling on import.
Issuer runs with authoritative account/consent/billing data; gateway holds only
an independently provisioned Ed25519 verification key. No private WireGuard keys.
Use as sole reconciler, on a dedicated interface, never with the legacy worker.
"""
import base64, binascii, ipaddress, json, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from .provisioning import Provisioner
from .enrollment825 import PilotEnrollment
from .gateway import reconcile

MAX_TTL=300
MAX_BYTES=8192
DOMAIN=b'SIMO-VPN-PEER-LEASE-834\x00'

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',',':'), ensure_ascii=True, allow_nan=False).encode('ascii')

def unique_object(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('Duplicate JSON field')
        result[k]=v
    return result

def clock(now):
    n=int(time.time()) if now is None else now
    if type(n) is not int or n<0:raise ValueError('Invalid clock')
    return n

def network(value):
    n=ipaddress.IPv4Network(value,strict=True)
    if not n.is_private or not 24<=n.prefixlen<=29:raise ValueError('Invalid pilot network')
    return n

def peer(key,address,n,server_key):
    key=Provisioner.key(key)
    a=ipaddress.IPv4Address(address)
    if key==server_key or a not in n or a in (n.network_address,n.broadcast_address,n.network_address+1):raise ValueError('Invalid peer allocation')
    return key,str(a)+'/32'

def issue(private_key,entries,lookup,approved,retrieve,*,server_key,subnet,now=None):
    """Entries MUST come from trusted operator enrollment and allocation records.
    Each entry binds its approved account to one explicitly registered peer.
    Provider failures omit that peer; no retries or provider writes.
    """
    from simo_security_entitlements828 import authorize, verified_subscription, Denied
    n=network(subnet); server_key=Provisioner.key(server_key); started=clock(now)
    if not isinstance(private_key,Ed25519PrivateKey) or not isinstance(entries,list) or len(entries)>20:raise ValueError('Invalid issuer input')
    seen=set();keys=set();ips=set(); validated=[]
    for entry in entries:
        if not isinstance(entry,dict) or set(entry)!={'enrollment','public_key','address'}:raise ValueError('Invalid registered peer')
        e=entry['enrollment'];uid=e.get('uid') if isinstance(e,dict) else None
        k,a=peer(entry['public_key'],entry['address'],n,server_key)
        if type(uid) is not int or uid<1 or uid in seen or k in keys or a in ips:raise ValueError('Duplicate or invalid allocation')
        seen.add(uid);keys.add(k);ips.add(a);validated.append((e,k,a))
    accepted=[];subscriptions=set()
    for e,k,a in validated:
        try:
            t=clock(now);grant=authorize('vpn',e,lookup,approved,now=t)
            if grant.subscription in subscriptions:continue
            subscriptions.add(grant.subscription)
            sub=verified_subscription(grant,retrieve,now=t)
            fresh_end=sub['items']['data'][0].get('current_period_end') or sub.get('current_period_end')
            accepted.append((k,a,min(grant.paid_until,fresh_end)))
        except Denied:continue
    # Bound lifetime from the beginning of the checks, not their completion.
    end=clock(now)
    if end<started or end>=started+MAX_TTL:raise ValueError('Issuer clock or review duration invalid')
    accepted=[(k,a,expiry) for k,a,expiry in accepted if expiry>end]
    expires=min([started+MAX_TTL]+[expiry for _,_,expiry in accepted])
    payload={'version':1,'server_key':server_key,'network':str(n),'issued_at':started,'expires_at':expires,'peers':[list(x) for x in sorted((k,a) for k,a,_ in accepted)]}
    signature=private_key.sign(DOMAIN+canonical(payload))
    return canonical({'payload':payload,'signature':base64.b64encode(signature).decode('ascii')})

def verify(public_key,raw,*,server_key,subnet,capacity,now=None):
    t=clock(now);n=network(subnet);server_key=Provisioner.key(server_key)
    if not isinstance(public_key,Ed25519PublicKey) or type(raw) is not bytes or not 0<len(raw)<=MAX_BYTES or type(capacity) is not int or not 1<=capacity<=20:raise ValueError('Invalid lease input')
    doc=json.loads(raw.decode('ascii'),object_pairs_hook=unique_object)
    if not isinstance(doc,dict) or set(doc)!={'payload','signature'}:raise ValueError('Invalid envelope')
    p=doc['payload'];signature=base64.b64decode(doc['signature'],validate=True)
    public_key.verify(signature,DOMAIN+canonical(p))
    if not isinstance(p,dict) or set(p)!={'version','server_key','network','issued_at','expires_at','peers'} or type(p['version']) is not int or p['version']!=1 or p['server_key']!=server_key or p['network']!=str(n):raise ValueError('Wrong gateway lease')
    a,b=p['issued_at'],p['expires_at']
    if type(a) is not int or type(b) is not int or not 0<=a<=t<b<=a+MAX_TTL:raise ValueError('Lease expired or clock invalid')
    rows=p['peers'];keys=set();ips=set();result=set()
    if not isinstance(rows,list) or len(rows)>capacity:raise ValueError('Invalid capacity')
    for row in rows:
        if not isinstance(row,list) or len(row)!=2 or not isinstance(row[1],str) or not row[1].endswith('/32'):raise ValueError('Invalid peer entry')
        k,ip=peer(row[0],row[1][:-3],n,server_key)
        if k in keys or ip in ips:raise ValueError('Duplicate peer')
        keys.add(k);ips.add(ip);result.add((k,ip))
    return frozenset(result),b

def apply_lease(provisioner,public_key,raw,*,interface,endpoint,server_key,runner,apply=False,now=None):
    """Missing/invalid lease means no approved peers. Verify dedicated interface
    identity first; unknown peers cause refusal, not indiscriminate removal.
    No claim of traffic protection even when peer reconciliation succeeds.
    """
    if type(apply) is not bool:raise ValueError('Explicit apply flag required')
    svc=PilotEnrollment(provisioner,lambda _:None,['price_unused'],interface=interface,endpoint=endpoint,server_key=server_key,runner=runner)
    # Identity and unknown-peer checks stay in place; historical allocations
    # must not consume the active signed-lease capacity during read-only preview.
    svc._gateway(approved_peers=frozenset())
    try:
        approved,expiry=verify(public_key,raw,server_key=server_key,subnet=str(provisioner.network),capacity=provisioner.capacity,now=now)
        if clock(now)>=expiry:raise ValueError('Expired lease')
        valid=True
    except Exception:
        approved=frozenset();valid=False
    result=reconcile(provisioner,interface,dedicated=True,apply=apply,runner=runner,approved_peers=approved)
    return {'state':('reviewed' if valid else 'lease_unavailable') if apply else 'preview','lease_valid':valid,'lease_expires_at':expiry if valid else None,'gateway_verified':apply,'desired_peers':result['desired'],'removed_peers':result['remove'],'updated_peers':result['update'],'traffic_protection_verified':False}
