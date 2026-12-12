"""Conservative invoice settlement adapter, read-only, Stripe API 2020-08-27.
Rejects pending, refunded/disputed, manually paid, credit-backed or mismatched
payments. Historical losses and nonpayment costs still need separate reconciliation.
Never sets a complete-snapshot flag itself. Restricted read key only.
"""
import json, re, ssl, urllib.request, urllib.parse
from .simo_vpn_budget869 import check,number
from .vpn_worker import NoRedirect
from .gateway_lease834 import unique_object

VERSION='2020-08-27'

def read_invoice(secret,invoice_id,*,opener=None):
    check(isinstance(secret,str) and secret.startswith('rk_live_') and re.fullmatch(r'in_[A-Za-z0-9]+',invoice_id))
    query=urllib.parse.urlencode([('expand[]','charge.balance_transaction')])
    url='https://api.stripe.com/v1/invoices/'+invoice_id+'?'+query
    if opener is None:opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+secret,'Stripe-Version':VERSION,'Accept':'application/json'})
    with opener.open(req,timeout=5) as r:
        check(r.status==200 and r.geturl()==url and r.headers.get_content_type()=='application/json')
        raw=r.read(1048577);check(0<len(raw)<=1048576)
        return json.loads(raw,object_pairs_hook=unique_object)

def net_receipts(invoice_id,invoice,*,reserve_cents):
    """Returns zero for ineligible or unsupported payments, raises for missing evidence.
    Chargebacks/refunds on historical invoices require a separate loss feed.
    """
    check(invoice['id']==invoice_id and invoice['livemode'] is True and invoice['currency']=='usd')
    if invoice['status']!='paid' or invoice['paid_out_of_band'] is not False or invoice['amount_remaining']!=0:return 0
    amount=number(invoice['amount_paid']);tax=number(invoice['tax'] or 0);reserve=number(reserve_cents)
    if not amount or invoice['total']!=amount or invoice['starting_balance']!=0 or invoice['ending_balance']!=0 or invoice['post_payment_credit_notes_amount']!=0 or invoice['pre_payment_credit_notes_amount']!=0:return 0
    ch=invoice['charge']
    if not isinstance(ch,dict):return 0
    check(ch['livemode'] is True and ch['invoice']==invoice_id and ch['customer']==invoice['customer'] and ch['currency']=='usd')
    if ch['paid'] is not True or ch['captured'] is not True or ch['status']!='succeeded' or ch['disputed'] is not False or ch['refunded'] is not False or ch['amount_refunded']!=0:return 0
    if ch['amount']!=amount or ch['amount_captured']!=amount:return 0
    bt=ch['balance_transaction']
    if not isinstance(bt,dict):return 0
    check(bt['source']==ch['id'] and bt['currency']=='usd' and bt['type']=='charge' and bt['amount']==amount)
    if bt['status']!='available':return 0
    fee=number(bt['fee']);net=number(bt['net']);check(net==amount-fee)
    return max(0,net-tax-reserve)

def settlement(secret,*,reserve_cents,reader=read_invoice):
    """Build existing Step 869 settled(invoice_id) callback. No provider writes."""
    return lambda invoice_id:net_receipts(invoice_id,reader(secret,invoice_id),reserve_cents=reserve_cents)
