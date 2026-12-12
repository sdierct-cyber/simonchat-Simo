"""Linux identity scheduler. Use as a Gunicorn config only on the pilot service."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


def initialize_new(raw):
    from simo_identity_consent863 import private_file, initialize
    from simo_identity_monitor863 import Monitor
    from simo_identity_worker863 import state_dir
    c = json.loads(private_file(raw, 65536).read_text())
    if c.get("enabled") is not False or c.get("customer_consent863") is not True:
        raise ValueError()
    state = state_dir(c["state_dir"])
    db = Path(c["db"])
    if db.parent != state or db.name != "identity-monitor865.db":
        raise ValueError()
    # Fresh dedicated directory only. Never rotate a pilot to reset its allowance.
    if any(state.iterdir()):
        raise FileExistsError()
    os.close(os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    Monitor(db)
    initialize(db)


def run_once():
    from simo_identity_consent863 import configuration, private_file
    from simo_identity_preflight864 import inspect_config
    from simo_identity_worker863 import state_dir, main
    import fcntl
    if any(os.environ.get(k) != "true" for k in (
            "SIMO_IDENTITY_SCHEDULE865", "SIMO_IDENTITY_STATUS838_ENABLED",
            "SIMO_SECURITY_CUSTOMER_ENABLED")):
        return "disabled"
    raw = os.environ["SIMO_IDENTITY_CONFIG838"]
    c, db = configuration(raw)
    state = state_dir(c["state_dir"])
    if private_file(os.environ["DB_PATH"]) != private_file(c["users_db"]):
        return "account_database_mismatch"
    if state_dir(db.parent) != state or c.get("schedule865") is not True:
        return "schedule_not_approved"
    fd = os.open(state / "scheduler865.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        report = inspect_config(raw)
        if report["blockers"]:
            return ",".join(report["blockers"])
        if not report["due"]:
            return "not_due"
        # Only the existing worker can authorize, reserve or contact providers.
        original = sys.argv
        try:
            sys.argv = ["simo_identity_worker863.py", "--config", raw, "--apply"]
            started = int(time.time())
            if main() != 0:
                return "degraded"
        finally:
            sys.argv = original
        status = json.loads(private_file(state / "identity-status.json", 65536).read_text())
        if status.get("attempted_at", 0) < started or status.get("state") != "cycle_completed":
            return "unverified"
        return "checked" if status.get("checked", 0) else "no_completed_check"


def _loop(worker):
    while worker.alive:
        try:
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--scheduled"],
                timeout=600, stdin=subprocess.DEVNULL, close_fds=True, check=False)
            if result.returncode:
                worker.log.warning("Identity scheduler could not verify a cycle")
        except Exception:
            worker.log.warning("Identity scheduler subprocess unavailable")
        time.sleep(300)


def post_worker_init(worker):
    if os.getenv("SIMO_IDENTITY_SCHEDULE865") == "true":
        threading.Thread(target=_loop, args=(worker,), daemon=True, name="identity865").start()


def _cli():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--initialize-new", metavar="PRIVATE_CONFIG")
    group.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    if sys.platform != "linux":
        return 1
    try:
        if args.initialize_new:
            initialize_new(args.initialize_new)
            print("New disabled monitoring ledger initialized")
            return 0
        outcome = run_once()
        print("Identity scheduler", outcome, flush=True)
        return int(outcome not in ("checked", "not_due", "busy", "worker_interval",
                                   "no_locally_eligible_enrollment", "disabled"))
    except Exception:
        print("Identity operation unavailable. Check private configuration and ledger.")
        return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
