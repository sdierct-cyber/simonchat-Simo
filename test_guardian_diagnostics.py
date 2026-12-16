import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
import simo_family_guardian_auth821 as auth


class GuardianDiagnostics(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        service = Mock()
        service.path = Path(folder.name) / 'ledger.db'
        service.path.touch()
        self.guard = auth.GuardianAuth(lambda: service, 'client', clock=lambda: 50000)
        self.session = dict(user_email='a@example.org', verified_google_sub='owner')
        self.state = self.guard.start(self.session)['state']
        self.info = dict(email='a@example.org', sub='owner', iss='https://accounts.google.com',
                         aud='client', email_verified=True, iat=50000, exp=51000, auth_time=49701)

    def accept(self):
        self.guard.accept(self.session, self.state,
                          lambda: dict(id_token='private', userinfo=self.info))

    def denied(self, stage, error=auth.GuardianDenied):
        with self.assertLogs(auth.__name__, level='WARNING') as logs:
            with self.assertRaises(error):
                self.accept()
        self.assertEqual([r.getMessage() for r in logs.records],
                         ['Family Shield guardian denied stage=' + stage])
        for key in (auth.GRANT, auth.CLAIMS, auth.PENDING):
            self.assertNotIn(key, self.session)

    def test_missing(self):
        del self.info['auth_time']
        self.denied('missing_auth_time')

    def test_old(self):
        self.info['auth_time'] = 49700
        self.denied('stale_auth_time')

    def test_invalid(self):
        self.info['auth_time'] = True
        self.denied('invalid_auth_time')

    def test_other_account(self):
        self.info['sub'] = 'different'
        self.denied('account')

    def test_callback(self):
        def fail():
            raise ValueError('private')
        self.accept = lambda: self.guard.accept(self.session, self.state, fail)
        self.denied('google_callback', ValueError)

    def test_fresh_then_replay(self):
        self.accept()
        self.assertEqual(self.guard.resolve(self.session)[0], 'a@example.org')
        self.denied('session')


class GuardianStart(unittest.TestCase):
    def setUp(self):
        self.service = Mock()
        self.guard = auth.GuardianAuth(Mock(return_value=self.service), 'client')
        self.guard.ledger = Mock(return_value=Mock())
        self.session = dict(user_email='a@example.org', verified_google_sub='owner')
        self.google = Mock()

    def begin(self):
        return auth.begin_redirect(self.guard, self.session, self.google)

    def check_denial(self, stage):
        with self.assertLogs(auth.__name__, level='WARNING') as logs:
            with self.assertRaises(auth.StartDenied) as denied:
                self.begin()
        self.assertEqual(denied.exception.stage, stage)
        self.assertEqual([r.getMessage() for r in logs.records],
                         ['Family Shield guardian denied stage=' + stage])
        self.assertNotIn(auth.PENDING, self.session)
        if stage != 'google_redirect':
            self.google.authorize_redirect.assert_not_called()

    def test_no_session(self):
        self.session.clear()
        self.check_denial('start_session')

    def test_config(self):
        self.guard.factory.side_effect = ValueError('private')
        self.check_denial('start_config')

    def test_account(self):
        self.service.account.side_effect = ValueError('private')
        self.check_denial('start_account')

    def test_permission(self):
        self.service.guardian_access.side_effect = ValueError('private')
        self.check_denial('start_permission')

    def test_admission(self):
        self.service.admit.side_effect = ValueError('private')
        self.check_denial('start_admission')

    def test_clear(self):
        self.session[auth.GRANT] = 'private'
        self.guard.ledger.return_value.revoke.side_effect = ValueError('private')
        self.check_denial('start_clear')

    def test_state(self):
        with unittest.mock.patch.object(auth.reauth, 'begin', side_effect=ValueError('private')):
            self.check_denial('start_state')

    def test_ledger(self):
        self.guard.ledger.return_value.start.side_effect = ValueError('private')
        self.check_denial('start_ledger')

    def test_redirect(self):
        self.google.authorize_redirect.side_effect = ValueError('private')
        self.check_denial('google_redirect')

    def test_success(self):
        self.assertIs(self.begin(), self.google.authorize_redirect.return_value)
        self.assertEqual(self.google.authorize_redirect.call_args.kwargs['state'],
                         self.session[auth.PENDING]['state'])

