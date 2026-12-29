"""Exercise the fixture-first host diagnostic without touching live state."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class HostDiagnosticsTests(unittest.TestCase):
    def fixture(self, payload):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-host-')
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'fixture.json'
        path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.host_diagnostics', '--fixture', str(path)],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        return result

    def test_reports_configured_observed_and_unavailable_separately(self):
        result = self.fixture({
            'schema': 'orchestra.host-diagnostics-fixture.v1',
            'target': 'default',
            'signals': [
                {'id': 'registration', 'configured': True, 'observed': True, 'unavailable': False},
                {'id': 'admission', 'configured': True, 'observed': False, 'unavailable': False},
                {'id': 'readback', 'configured': True, 'observed': None, 'unavailable': True},
                {'id': 'router', 'configured': False, 'observed': False, 'unavailable': False},
            ],
        })
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.host-diagnostics.v1', report['schema'])
        self.assertEqual('default', report['target'])
        self.assertFalse(report['healthy'])
        self.assertEqual([
            {'id': 'registration', 'configured': True, 'observed': True, 'unavailable': False, 'status': 'healthy'},
            {'id': 'admission', 'configured': True, 'observed': False, 'unavailable': False, 'status': 'unobserved'},
            {'id': 'readback', 'configured': True, 'observed': None, 'unavailable': True, 'status': 'unavailable'},
            {'id': 'router', 'configured': False, 'observed': False, 'unavailable': False, 'status': 'not_configured'},
        ], report['signals'])

    def test_healthy_requires_every_signal_to_be_configured_and_observed(self):
        payload = {
            'schema': 'orchestra.host-diagnostics-fixture.v1',
            'target': 'default',
            'signals': [{'id': 'registration', 'configured': True, 'observed': True, 'unavailable': False}],
        }
        result = self.fixture(payload)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(json.loads(result.stdout)['healthy'])

    def test_rejects_unreadable_or_contradictory_fixtures_without_writing(self):
        base = {
            'schema': 'orchestra.host-diagnostics-fixture.v1',
            'target': 'default',
            'signals': [{'id': 'registration', 'configured': True, 'observed': True, 'unavailable': False}],
        }
        cases = [
            {**base, 'schema': 'wrong'},
            {**base, 'target': ''},
            {**base, 'signals': []},
            {**base, 'signals': [base['signals'][0], base['signals'][0]]},
            {**base, 'signals': [{**base['signals'][0], 'unknown': True}]},
            {**base, 'signals': [{**base['signals'][0], 'observed': None}]},
            {**base, 'signals': [{**base['signals'][0], 'unavailable': True}]},
            '{"schema": "orchestra.host-diagnostics-fixture.v1", "target": "x", "target": "y", "signals": []}',
            'not json',
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                result = self.fixture(payload)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn('not verified', result.stderr)


if __name__ == '__main__':
    unittest.main()
