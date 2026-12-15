"""Conservative quota retirement candidate; explicit opt-in after gateway validation.
No new secret or provider call. Dedicated gateway is the trusted meter authority.
Unknown/reset counters, changed rules, boot drift, or delivery failure keep full debit.
"""
import hashlib, json, os, re, time, ssl, urllib.request
from pathlib import Path
from contextlib import closing
from .simo_vpn_budget869 import check, number
from .simo_growth873 import connection
from .simo_vpn_bridge874 import canonical, unique
from .simo_meter_common878 import URL as METER_URL
from .vpn_worker import private_path, write_status, NoRedirect

PATH='/api/simo-security/vpn/gateway-meter/retirement'
URL=METER_URL+'/retirement'
MAX=8192
MAX_AGE=86400
TABLE='simo_quota874'
GUARD='simo_vpn_guard'
TAG='simo-retire903'


def receipt(data):
    check(type(data) is dict and set(data)=={'version','stamp','totals'})
    check(type(data['version']) is int and data['version']==1 and number(data['stamp'])>0)
    rows=data['totals'];check(type(rows) is list and 0<len(rows)<=20)
    out={}
    for row in rows:
        check(type(row) is list and len(row)==2)
        uid,used=row;check(number(uid)>0 and uid not in out);out[uid]=number(used)
    return data['stamp'],out


def settle_receipt(path,data,now):
    """Atomic, replay-idempotent. Never change a different existing final debit."""
    stamp,totals=receipt(data);check(stamp<now<=stamp+MAX_AGE)
    with closing(connection(path)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        epoch=db.execute('SELECT end_at FROM epochs WHERE stamp=?',(stamp,)).fetchone()
        check(epoch and now>=epoch[0])
        rows=db.execute('SELECT uid,reserved,final FROM charges WHERE stamp=?',(stamp,)).fetchall()
        check(rows and set(totals)=={r[0] for r in rows})
        for uid,reserved,final in rows:
            number(totals[uid],reserved)
            check(final is None or final==totals[uid])
        check(all(r[2] is None for r in rows) or all(r[2] is not None for r in rows))
        db.executemany('UPDATE charges SET final=? WHERE stamp=? AND uid=? AND final IS NULL',
                       [(total,stamp,uid) for uid,total in totals.items()])


def _view(runner,table,*,frozen=False):
    """Fingerprint immutable structure; exclude only changing named quota use,
    expiring membership in our known timed sets, and our exact freeze markers.
    Require stable kernel handles, quota byte units and full structural evidence.
    """
    doc=json.loads(runner(['-j','-a','list','table','inet',table]),object_pairs_hook=unique)
    rows=doc['nftables'];check(type(rows) is list)
    stable=[];quotas={};freeze=[];table_seen=False;regular_chains=set()
    for item in rows:
        check(type(item) is dict and len(item)==1)
        kind,obj=next(iter(item.items()))
        if kind=='metainfo':continue
        check(type(obj) is dict and obj.get('family')=='inet')
        if kind=='table':
            check(not table_seen and obj.get('name')==table);table_seen=True
        else:check(obj.get('table')==table)
        check(number(obj.get('handle'))>0)
        obj=dict(obj)
        if kind=='quota':
            name=obj['name'];check(name not in quotas and number(obj['bytes'])>0)
            used=number(obj.pop('used',None))
            # nft JSON reports byte counts; reject unexpected unit instead of guessing.
            check(obj.get('unit','bytes')=='bytes' and obj.pop('used_unit','bytes')=='bytes')
            quotas[name]=(obj['bytes'],used)
        elif kind=='set' and obj.get('name') in ('active4','active894','simo_paid4_877'):
            obj.pop('elem',None) # timed elements naturally expire
        elif kind=='rule' and obj.get('comment')==TAG:
            check(frozen and table==TABLE and obj['chain'] not in regular_chains);freeze.append(obj);continue
        if kind=='rule':regular_chains.add(obj['chain'])
        stable.append({kind:obj})
    check(table_seen)
    return hashlib.sha256(canonical(stable)).hexdigest(),quotas,freeze


def _read_pair(runner,*,frozen=False):
    a,quotas,freeze=_view(runner,TABLE,frozen=frozen)
    b,_,other=_view(runner,GUARD)
    check(not other)
    return {'quota':a,'guard':b},quotas,freeze


def capture(runner,groups,port):
    """After successful installation, save exact kernel identities for retirement."""
    check(0<number(port,65535))
    ids,quotas,freeze=_read_pair(runner)
    grants={str(uid):number(size) for uid,size,_ in groups}
    check(grants and len(grants)==len(groups) and all(grants.values()))
    expected={f'u{uid}':size for uid,size in grants.items()}
    expected['wire894']=sum(grants.values())
    check({name:size for name,(size,_) in quotas.items()}==expected and not freeze)
    return {'identities':ids,'grants':grants,'port':port,
            'initial_used':{name:used for name,(_,used) in quotas.items()}}


def verify_applied(runner, proof, groups, port):
    """Recheck a cached grant against the actual kernel, never refill quota.
    Also retain the latest counters so later regressions cannot be mistaken
    for unused bandwidth. No settlement or traffic changes here.
    """
    check(proof['port']==port)
    current=capture(runner,groups,port)
    check(current['identities']==proof['identities'] and current['grants']==proof['grants'])
    previous=proof['initial_used'];new=current['initial_used']
    check(set(previous)==set(new) and all(new[k]>=number(previous[k]) for k in new))
    return current


def _freeze_batch(port):
    check(0<number(port,65535))
    t='inet '+TABLE
    return '\n'.join([f'insert rule {t} forward iifname "simo0" drop comment "{TAG}"',
        f'insert rule {t} forward oifname "simo0" drop comment "{TAG}"',
        f'insert rule {t} egress894 oifname "eth0" iifname "simo0" drop comment "{TAG}"',
        f'insert rule {t} egress894 oifname "eth0" udp sport {port} drop comment "{TAG}"'])+'\n'


def _expected_freeze(port):
    def match(key,value):return {'match':{'op':'==','left':{'meta':{'key':key}},'right':value}}
    udp={'match':{'op':'==','left':{'payload':{'protocol':'udp','field':'sport'}},'right':port}}
    return [('forward',[match('iifname','simo0'),{'drop':None}]),
            ('forward',[match('oifname','simo0'),{'drop':None}]),
            ('egress894',[match('oifname','eth0'),match('iifname','simo0'),{'drop':None}]),
            ('egress894',[match('oifname','eth0'),udp,{'drop':None}])]


def retire(runner,proof,stamp):
    """Stop both forwarding and WireGuard egress before final counter snapshot.
    Any unknown rule representation/counter regression means no credit. Caller
    always replaces this frozen table with deny-only state before a new grant.
    Count the entire aggregate wire counter against EACH account plus its inner
    counter (clamped at its reservation). Never credit based on an estimate.
    """
    check(number(stamp)>0)
    ids,old,freeze=_read_pair(runner)
    check(ids==proof['identities'] and not freeze)
    grants=proof['grants'];port=proof['port']
    expected={f'u{uid}':size for uid,size in grants.items()};expected['wire894']=sum(grants.values())
    check({n:s for n,(s,_) in old.items()}==expected)
    check(set(proof['initial_used'])==set(old) and all(u>=proof['initial_used'][n] for n,(_,u) in old.items()))
    batch=_freeze_batch(port)
    runner(['--check','--file','-'],data=batch);runner(['--file','-'],data=batch)
    after,final,markers=_read_pair(runner,frozen=True)
    check(after==ids and {n:s for n,(s,_) in final.items()}==expected)
    check(len(markers)==4)
    # Verify actual installed drop expressions, not merely successful exit code.
    shapes=[(m['chain'],m['expr']) for m in markers]
    check(sorted(map(canonical,shapes))==sorted(map(canonical,_expected_freeze(port))))
    check(all(u>=old[n][1] for n,(_,u) in final.items()))
    wire=final['wire894'][1]
    result={'version':1,'stamp':stamp,'totals':[[int(uid),min(size,final['u'+uid][1]+wire)]
                                               for uid,size in sorted(grants.items(),key=lambda row:int(row[0]))]}
    receipt(result);return result


def queue(state,data):
    stamp,_=receipt(data);p=state/f'retired903-{stamp}.json'
    if p.exists() or p.is_symlink():
        check(json.loads(private_path(p).read_text(),object_pairs_hook=unique)==data);return
    write_status(p,data)


def deliver_pending(state,token_path,now,*,opener=None):
    """One bounded retry per cycle; failure leaves full ledger charge intact.
    The existing authenticated meter secret, not the delivery credential, is used.
    """
    from .meter_agent879 import read_token
    for p in sorted(state.glob('retired903-*.json')):
        if not re.fullmatch(r'retired903-[0-9]+\.json',p.name):continue
        try:
            data=json.loads(private_path(p).read_text(),object_pairs_hook=unique)
            stamp,_=receipt(data);check(p.name==f'retired903-{stamp}.json')
            if now>stamp+MAX_AGE:p.unlink();continue
            if now<stamp+120:continue
            raw=canonical(data);check(len(raw)<=MAX)
            op=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
            req=urllib.request.Request(URL,data=raw,headers={'Authorization':'Bearer '+read_token(token_path),'Content-Type':'application/json','Accept':'application/json'},method='POST')
            with op.open(req,timeout=5) as r:check(r.status==200 and r.geturl()==URL and r.read(MAX+1)==b'{}')
            p.unlink();return True
        except Exception:return False
    return False
