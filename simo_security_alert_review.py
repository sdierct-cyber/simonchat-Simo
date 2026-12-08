"""Explicit local owner recovery; never automatically retries SMTP."""
import argparse
from pathlib import Path
from simo_security_alerts import review_batch

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('decision', choices=['acknowledge','retry'])
    p.add_argument('--confirm-all-processes-stopped', action='store_true', required=True)
    a=p.parse_args()
    from dotenv import dotenv_values
    import os
    c=dotenv_values('.env')
    for k,v in c.items():
        if k.startswith('SIMO_SECURITY_ALERT_') and v is not None:
            os.environ[k]=v
    print('Alert review:',review_batch(Path(c['SIMO_SECURITY_LEDGER_PATH']),a.decision,confirm_all_processes_stopped=a.confirm_all_processes_stopped))

if __name__=='__main__':
    main()
