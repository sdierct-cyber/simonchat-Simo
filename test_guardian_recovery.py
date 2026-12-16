import test_guardian_diagnostics as diagnostics
import unittest
import simo_family_guardian_auth821 as auth

class Recovery(unittest.TestCase):
    setUp = diagnostics.GuardianDiagnostics.setUp
    accept = diagnostics.GuardianDiagnostics.accept

    def test_day_old(self):
        self.guard.clock = lambda: 200000
        self.state = self.guard.start(self.session)['state']
        self.info.update(iat=200000, exp=200600, auth_time=100000)
        with self.assertRaises(auth.StaleAuthentication):
            self.accept()

    def test_late_callback(self):
        old = self.state
        new = self.guard.start(self.session)['state']
        with self.assertRaises(auth.GuardianDenied):
            self.accept()
        self.assertEqual(self.session[auth.PENDING]['state'], new)
        self.state = new
        self.accept()
        self.assertEqual(self.guard.resolve(self.session)[0], 'a@example.org')

    def test_wrong_subject_precedes_stale(self):
        self.info.update(sub='other', auth_time=1)
        with self.assertRaises(auth.GuardianDenied) as denial:
            self.accept()
        self.assertNotIsInstance(denial.exception, auth.StaleAuthentication)
        self.assertNotIn(auth.GRANT, self.session)

    def test_repeated_stale_response_cannot_grant(self):
        self.info.update(auth_time=49700)
        with self.assertRaises(auth.StaleAuthentication):
            self.accept()
        self.info.update(auth_time=50000)
        with self.assertRaises(auth.GuardianDenied):
            self.accept()
        self.assertNotIn(auth.GRANT, self.session)

    def test_new_attempt_after_denial(self):
        self.info.update(auth_time=49700)
        with self.assertRaises(auth.StaleAuthentication):
            self.accept()
        self.state = self.guard.start(self.session)['state']
        self.info.update(auth_time=50000)
        self.accept()
        self.assertEqual(self.guard.resolve(self.session)[0], 'a@example.org')
