"""Independent one-shot watchdog. No threat provider calls; separately opt-in owner email delivery."""
import os
from pathlib import Path
from simo_security_intel_monitor import report, publish_notices
from simo_security_intel_health import ledger_path
from simo_security_alerts import alert_tick


def check():
    if os.getenv('SIMO_SECURITY_INTEL_WATCHDOG_ENABLED') != 'true':
        return {'watchdog':'disabled'}
    try:
        path = Path(os.getenv('SIMO_SECURITY_INTEL_DB_PATH',''))
        ledger = ledger_path(path)
        state = report(path)
        notice = publish_notices(path, ledger)
        result = {'watchdog':'checked','health':state['worker_health'],'warnings':state['warnings'],'notices':notice}
        if os.getenv('SIMO_SECURITY_INTEL_WATCHDOG_EMAIL_ENABLED') == 'true':
            try:
                result['email'] = alert_tick(ledger)
            except Exception:
                result['email'] = 'unavailable'
        return result
    except Exception:
        return {'watchdog':'unavailable'}


def main():
    result = check()
    print(result, flush=True)
    return 1 if result['watchdog'] != 'checked' or result.get('warnings') or result.get('notices') not in ('published','unchanged') or result.get('email') in ('unavailable','review_required','failed_or_unknown','incomplete','disabled','limit') else 0

if __name__ == '__main__':
    raise SystemExit(main())
