import json
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import test_simo_identity863 as baseline
from simo_identity_preflight864 import inspect_config


@unittest.skipUnless(os.sys.platform == "linux", "Linux pilot")
class Preflight(unittest.TestCase):
    def setUp(self):
        f = self.f = baseline.Tests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.enroll()
        users = f.p / "users.db"
        with closing(sqlite3.connect(users)) as db, db:
            db.execute("CREATE TABLE users(id,email,google_sub)")
            db.execute("INSERT INTO users VALUES(1,?,?)", (f.email, f.subject))
        users.chmod(0o600)
        f.billing.chmod(0o600)
        f.c.update(users_db=str(users), state_dir=str(f.p), daily_requests=1,
                   monthly_requests=20, monthly_ceiling=8, fixed_monthly=4, per_request=2)
        f.write(f.config, f.c)
        self.enterContext(patch.dict(os.environ, SIMO_IDENTITY_STRIPE_READ_KEY="rk_live_fake",
                                     SIMO_IDENTITY_HIBP_KEY="fake_secret"))
        self.network = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    def check(self):
        f = self.f
        def snapshot():
            return {p.name: p.read_bytes() for p in f.p.iterdir()}
        before = snapshot()
        result = inspect_config(f.config, f.now)
        self.assertEqual(before, snapshot())
        self.network.assert_not_called()
        self.assertFalse(result["live_verified"])
        for private in (f.email, f.subject, str(f.p), "fake_secret", "rk_live_fake"):
            self.assertNotIn(private, json.dumps(result))
        return result

    def test_local(self):
        result = self.check()
        self.assertEqual((result["blockers"], result["due"], result["remaining_today"]), ([], 1, 1))

    def test_withdrawn(self):
        self.f.withdraw()
        self.assertIn("no_locally_eligible_enrollment", self.check()["blockers"])

    def test_spent(self):
        self.f.run_cycle()
        self.assertIn("budget_disabled_or_exhausted", self.check()["blockers"])

    def test_disabled(self):
        f = self.f
        f.write(f.config, dict(f.c, enabled=False, provider_terms_approved=False))
        self.assertEqual(self.check()["blockers"], ["enabled", "provider_terms_approved"])

    def test_private(self):
        self.f.config.chmod(0o644)
        self.assertIn("private_config_or_monitor_file", self.check()["blockers"])

    def test_missing_key(self):
        del os.environ["SIMO_IDENTITY_HIBP_KEY"]
        self.assertIn("breach_key_missing", self.check()["blockers"])

    def test_self_enrollment_reaches_scheduler(self):
        f=self.f
        f.withdraw()
        f.c['self_enrollment863']=True
        f.write(f.roster,[])
        f.write(f.config,f.c)
        from simo_identity_consent863 import change
        change(f.config,f.email,f.subject,f.lookup,'enroll',now=f.now,adult_attested=True)
        result=self.check()
        self.assertEqual((result['blockers'],result['due'],result['remaining_today']),([],1,1))

    def test_self_enrollment_missing_migration_holds(self):
        f=self.f
        f.withdraw()
        f.c['self_enrollment863']=True
        f.write(f.config,f.c)
        with closing(sqlite3.connect(f.monitor.path)) as db,db:
            db.execute('DROP TABLE identity_self863')
        self.assertFalse(f.status()['can_enroll'])
        self.assertIn('private_roster_or_users',self.check()['blockers'])
