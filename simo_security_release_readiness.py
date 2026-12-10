"""Owner CLI: read-only readiness report. No provider calls, no database initialization, no credentials printed."""
import json, os, sqlite3
from pathlib import Path
from contextlib import closing

def flag(k):return os.getenv(k,'').lower()=='true'
def ledger(k,expected=None):
 try:
  p=Path(os.environ[k])
  if not p.is_absolute() or not p.is_file() or p.is_symlink():return 'unavailable'
  with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
   if expected is not None and db.execute('PRAGMA application_id').fetchone()[0]!=expected:return 'wrong_database'
   return 'readable' if db.execute('PRAGMA quick_check').fetchall()==[('ok',)] else 'integrity_issue'
 except Exception:return 'unavailable'
def report():
 import simo_security_billing816 as billing
 from simo_operations_evidence import snapshot
 from simo_family_setup832 import readiness
 evidence=snapshot()
 output={
 'customer_center':flag('SIMO_SECURITY_CUSTOMER_ENABLED'),
 'automatic_browser_configured':flag('SIMO_SECURITY_CUSTOMER_AUTO_ENABLED'),
 'browser_device_protection_verified':False,
 'manual_reputation_configured':flag('SIMO_SECURITY_WEBRISK_ENABLED') and bool(os.getenv('SIMO_SECURITY_WEBRISK_KEY')),
 'owner_usage_database':ledger('SIMO_SECURITY_LEDGER_PATH'),
 'threat_intelligence_database':ledger('SIMO_SECURITY_INTEL_DB_PATH'),
 'automatic_confirmation_configured':flag('SIMO_SECURITY_CUSTOMER_CONFIRM_ENABLED') and bool(os.getenv('SIMO_SECURITY_INTEL_WEBRISK_KEY')),
 'live_sales_switch':flag('SIMO_SECURITY_BILLING_PUBLIC_ENABLED'),
 'restricted_live_pilot_switch':flag('SIMO_SECURITY_BILLING_LIVE_PILOT_ENABLED'),
 'billing_configuration':'unavailable',
 'family_shield':readiness(),
 'vpn_worker_report':evidence['vpn']['state'],
 'identity_worker_report':evidence['identity']['state'],
 'identity_customer_status_enabled':flag('SIMO_IDENTITY_STATUS838_ENABLED'),
 'windows_customer_protection_verified':False,
 'public_full_suite_verified':False,
 }
 try:
  cfg=billing.config(allow_closed_live=True);output['billing_configuration']=cfg[0];output['billing_database']=ledger('SIMO_SECURITY_BILLING_DB_PATH',billing.APP_ID)
 except Exception:pass
 return output
if __name__=='__main__':print(json.dumps(report(),indent=2,sort_keys=True))
