"""Local identity pilot diagnostics. Never starts the worker or verifies live service."""
import argparse
import datetime
import json
import os
import sys
import time

import simo_security_billing816 as billing
from simo_identity_consent863 import configuration, connect, current, private_file, roster
from simo_identity_worker863 import limits, state_dir, user_lookup
from simo_security_entitlements828 import authorize, Denied


def inspect_config(path, now=None):
    now = int(time.time()) if now is None else now
    issues = []
    report = dict(scope="local_only", blockers=issues, live_verified=False)
    if sys.platform != "linux":
        issues.append("linux_required")
        return report
    stage = "private_config_or_monitor_file"
    try:
        c, monitor = configuration(path, active=False)
        for flag in ("enabled", "provider_terms_approved"):
            if c.get(flag) is not True:
                issues.append(flag)
        if not os.getenv("SIMO_IDENTITY_STRIPE_READ_KEY", "").startswith("rk_live_"):
            issues.append("restricted_key_missing_or_wrong_prefix")
        if not os.getenv("SIMO_IDENTITY_HIBP_KEY", "").strip():
            issues.append("breach_key_missing")
        stage = "cost_configuration"
        daily, monthly = limits(c)
        stage = "private_state_directory_or_worker_clock"
        status = state_dir(c["state_dir"]) / "identity-status.json"
        if status.exists() or status.is_symlink():
            last_run = json.loads(private_file(status, 65536).read_text())["attempted_at"]
            if type(last_run) is not int or not 0 <= last_run <= now:
                raise ValueError()
            if now - last_run < 3600:
                issues.append("worker_interval")
        stage = "private_roster_or_users"
        rows = roster(c,now=now)
        users = private_file(c["users_db"])
        stage = "live_billing_configuration"
        cfg = billing.config(allow_closed_live=True)
        if cfg[0] != "live":
            raise ValueError()
        files = {monitor, users, private_file(c["roster"]), private_file(cfg[4]), private_file(path)}
        if len(files) != 5 or status in files:
            issues.append("file_collision")
        stage = "monitor_schema_or_ledger"
        day = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date().isoformat()
        with connect(monitor) as db:
            used, total, last = db.execute(
                "SELECT SUM(day=?),SUM(month=?),MAX(at) FROM attempts", (day, day[:7])
            ).fetchone()
            remaining = max(0, min(daily - (used or 0), monthly - (total or 0)))
            report["remaining_today"] = remaining
            if not remaining:
                issues.append("budget_disabled_or_exhausted")
            [(until,)] = db.execute("SELECT until FROM monitor824_cooldown").fetchall()
            if until > now or (last is not None and now - last < 60):
                issues.append("cooldown_or_clock")
            stage = "consent_or_local_entitlement"
            seen = set()
            due = 0
            for row in rows:
                account = str(row["uid"])
                consent = current(db, account, row.get("subject"))
                if not consent or consent[0] > now or not consent[1] or ("self_generation" in row and row["self_generation"]!=consent[1]):
                    continue
                try:
                    grant = authorize("identity", row, lambda e: user_lookup(users, e),
                                      ("identity",), now=now)
                except Denied:
                    continue
                if grant.subscription in seen:
                    issues.append("duplicate_subscription")
                    continue
                seen.add(grant.subscription)
                prior = db.execute("SELECT checked FROM status WHERE account=?", (account,)).fetchone()
                if not prior or now - prior[0] >= 86400:
                    due += 1
            report.update(locally_eligible=len(seen), due=due)
            if not seen:
                issues.append("no_locally_eligible_enrollment")
    except Exception:
        issues.append(stage)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    result = inspect_config(parser.parse_args().config)
    print(json.dumps(result, sort_keys=True))
    sys.exit(1 if result["blockers"] else 0)
