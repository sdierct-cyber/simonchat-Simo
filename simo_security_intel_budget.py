"""RC18B shared durable attempt accounting. Caller holds BEGIN IMMEDIATE."""
from datetime import datetime, timezone
DAILY_CAP = 96
MONTHLY_CAP = 2976

def reserve(db, now):
    day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    db.execute('CREATE TABLE IF NOT EXISTS intel_scheduler_budget (day TEXT PRIMARY KEY, count INTEGER NOT NULL CHECK(count>=0))')
    daily = db.execute('SELECT COALESCE(SUM(count),0) FROM intel_scheduler_budget WHERE day=?',(day,)).fetchone()[0]
    monthly = db.execute('SELECT COALESCE(SUM(count),0) FROM intel_scheduler_budget WHERE substr(day,1,7)=?',(day[:7],)).fetchone()[0]
    if daily >= DAILY_CAP or monthly >= MONTHLY_CAP:
        return False
    db.execute('INSERT INTO intel_scheduler_budget VALUES (?,1) ON CONFLICT(day) DO UPDATE SET count=count+1',(day,))
    return True
