import json
import os
import unittest
from unittest.mock import patch
from flask import Flask
import test_simo_identity864 as previous
import simo_identity_service865 as service
from simo_identity_status838 import register_identity_status


@unittest.skipUnless(os.sys.platform == "linux", "Linux pilot")
class Scheduled(unittest.TestCase):
    def setUp(self):
        base = previous.Preflight()
        self.addCleanup(base.doCleanups)
        base.setUp()
        f = self.f = base.f
        self.enterContext(patch.dict(os.environ, SIMO_IDENTITY_SCHEDULE865="true",
            SIMO_IDENTITY_STATUS838_ENABLED="true", SIMO_SECURITY_CUSTOMER_ENABLED="true",
            SIMO_IDENTITY_CONFIG838=str(f.config), DB_PATH=f.c["users_db"]))
        self.enterContext(patch("time.time", return_value=f.now))
        self.stripe = self.enterContext(patch("simo_identity_worker863.stripe_retrieve", return_value=f.sub))
        self.open = self.enterContext(patch("urllib.request.OpenerDirector.open"))
        response = self.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'[{"Name":"Demo"}]'
        self.addCleanup(base.network.assert_not_called)
        f.c["schedule865"] = True
        f.write(f.config, f.c)
        app = Flask(__name__)
        app.secret_key = "test-only"
        register_identity_status(app, lambda: True, lambda: f.email, f.lookup)
        self.client = app.test_client()
        with self.client.session_transaction() as s:
            s["google_sub"] = s["verified_google_sub"] = f.subject

    def action(self, action):
        url = "/simo-security/identity"
        self.assertEqual(self.client.get(url).status_code, 200)
        with self.client.session_transaction() as s:
            data = dict(action=action, csrf=s["identity863_csrf"])
        if action == "enroll":
            data["consent"] = "yes"
        self.assertEqual(self.client.post(url, data=data, headers={"Origin":"https://simonchat.ai"}).status_code,303)

    def test_customer_cycle(self):
        f = self.f
        f.withdraw()
        self.action("enroll")
        self.assertEqual(service.run_once(), "checked")
        status = self.client.get("/api/simo-security/identity/status")
        self.assertEqual(status.json["state"], "exposed")
        self.assertIn(b"Known breach records found", self.client.get("/simo-security/identity").data)
        self.action("withdraw")
        with patch("time.time", return_value=f.now+86400):
            self.assertIn("no_locally_eligible_enrollment", service.run_once())
        self.assertEqual(f.attempts(), 1)
        self.assertEqual(self.open.call_count, 1)
        self.assertEqual(self.stripe.call_count, 1)

    def test_shutdown(self):
        del os.environ["SIMO_IDENTITY_SCHEDULE865"]
        self.assertEqual(service.run_once(), "disabled")
        self.stripe.assert_not_called()

    def test_database_mismatch(self):
        os.environ["DB_PATH"] = str(self.f.billing)
        self.assertEqual(service.run_once(), "account_database_mismatch")
        self.stripe.assert_not_called()

    def test_no_duplicate_spend(self):
        self.assertEqual(service.run_once(), "checked")
        self.assertIn("budget_disabled_or_exhausted", service.run_once())
        self.assertEqual(self.stripe.call_count, 1)
        self.assertEqual(self.open.call_count, 1)

    def test_payment_denied(self):
        self.f.sub["latest_invoice"]["status"] = "open"
        self.assertEqual(service.run_once(), "degraded")
        self.open.assert_not_called()
        self.assertEqual(self.f.attempts(), 0)

    def test_new_only(self):
        f = self.f
        state = f.p / "fresh"
        state.mkdir(mode=0o700)
        db = state / "identity-monitor865.db"
        f.write(f.config, dict(f.c, state_dir=str(state), db=str(db), enabled=False))
        service.initialize_new(f.config)
        before = db.read_bytes()
        with self.assertRaises(FileExistsError):
            service.initialize_new(f.config)
        self.assertEqual(db.read_bytes(), before)

    def test_visible_provider(self):
        from pathlib import Path
        from jinja2 import Environment
        for name in ("simo_identity863", "simo_security_customer"):
            body = (Path(__file__).parent / "templates" / (name+".html")).read_text()
            Environment().parse(body)
            self.assertIn('href="https://haveibeenpwned.com/"', body)
            self.assertNotIn("Identity monitoring — not activated here", body)
