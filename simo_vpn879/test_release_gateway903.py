"""Offline gateway failure-path tests. Never run nft, WireGuard or provider calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from . import simo_quota_worker877 as worker


class GatewayFailure(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.root.chmod(0o700)
        self.config = dict(enabled=True, dedicated=True, quota876=True,
                           interface='simo0', network='10.77.84.0/24',
                           state_dir=str(self.root), server_key='synthetic', capacity=20)
        self.runner = Mock(side_effect=AssertionError('no actual firewall calls'))
        self.fetch = Mock(side_effect=AssertionError('no network calls'))
        self.identity = Mock(side_effect=ValueError('synthetic identity failure'))

    def test_identity_failure_closes_gate(self):
        with patch.object(worker, 'replace') as close:
            result = worker.cycle(self.config, runner=self.runner,
                                  fetcher=self.fetch, verify_interface=self.identity)
        close.assert_called_once_with([], 0, self.runner)
        self.fetch.assert_not_called()
        self.runner.assert_not_called()
        self.assertEqual(result, {'state':'gateway_identity_unverified',
                                  'traffic_protection_verified':False})

    def test_identity_failure_and_close_failure_are_visible(self):
        with patch.object(worker, 'replace', side_effect=OSError('synthetic firewall failure')) as close:
            result = worker.cycle(self.config, runner=self.runner,
                                  fetcher=self.fetch, verify_interface=self.identity)
        close.assert_called_once_with([], 0, self.runner)
        self.fetch.assert_not_called()
        self.assertEqual(result, {'state':'isolation_unverified',
                                  'traffic_protection_verified':False})
