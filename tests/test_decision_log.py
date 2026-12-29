"""Exercise project-local decision records separately from any authorization."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DecisionLogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-decisions-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir / 'decisions.json'

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.decision_log', *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def record(self, identifier, decision, rationale, *extra):
        return self.run_cli('record', '--file', str(self.path), '--id', identifier,
                            '--decision', decision, '--rationale', rationale,
                            '--scope', 'docs/', '--link', 'docs/handoff.md', *extra)

    def test_records_decision_and_supersession_without_granting_permissions(self):
        result = self.record('D1', 'Keep the queue read-only', 'The operator needs catch-up without writes.')
        self.assertEqual(0, result.returncode, result.stderr)
        result = self.record('D2', 'Add a needs-operator column', 'Show waiting work in one refresh.',
                             '--supersedes', 'D1')
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.decision-log-report.v1', report['schema'])
        self.assertEqual(['D2'], report['active'])
        self.assertEqual(['D1'], report['superseded'])
        self.assertEqual('superseded', report['decisions'][0]['status'])
        self.assertEqual('D2', report['decisions'][0]['superseded_by'])
        self.assertEqual('active', report['decisions'][1]['status'])
        stored = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual('orchestra.decisions.v1', stored['schema'])
        self.assertEqual(['D1', 'D2'], [row['id'] for row in stored['decisions']])
        self.assertNotIn('authorization', json.dumps(report).lower())

    def test_rejects_duplicates_unknown_supersession_bad_paths_and_extra_fields(self):
        self.assertEqual(0, self.record('D1', 'Keep read-only', 'No writes from the queue.').returncode)
        before = self.path.read_bytes()
        cases = [
            ('--id', 'D1', '--decision', 'Duplicate', '--rationale', 'No'),
            ('--id', 'D2', '--decision', 'Unknown target', '--rationale', 'No', '--supersedes', 'D9'),
            ('--id', 'D2', '--decision', 'Bad scope', '--rationale', 'No', '--scope', '../outside'),
            ('--id', 'D2', '--decision', 'Bad link', '--rationale', 'No', '--link', '/absolute'),
            ('--id', 'D2', '--decision', '', '--rationale', 'No'),
        ]
        for args in cases:
            with self.subTest(args=args):
                result = self.run_cli('record', '--file', str(self.path), *args)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual(before, self.path.read_bytes())
        result = self.run_cli('report', '--file', str(self.dir / 'missing.json'))
        self.assertEqual(2, result.returncode, result.stderr)
        for field, value in [('scope', [{'x': 1}]), ('scope', [[]]), ('links', [{'x': 1}]), ('links', [['x']])]:
            with self.subTest(field=field, value=value):
                bad = {'schema': 'orchestra.decisions.v1', 'decisions': [{
                    'id': 'D1', 'decision': 'x', 'rationale': 'y', 'scope': ['docs/'],
                    'supersedes': None, 'links': [], field: value,
                }]}
                self.path.write_text(json.dumps(bad), encoding='utf-8')
                before_bad = self.path.read_bytes()
                for args in (('report', '--file', str(self.path)),
                             ('record', '--file', str(self.path), '--id', 'D2', '--decision', 'z',
                              '--rationale', 'r', '--scope', 'docs/')):
                    result = self.run_cli(*args)
                    self.assertEqual(2, result.returncode, result.stderr)
                    self.assertIn('not verified', result.stderr)
                    self.assertEqual(before_bad, self.path.read_bytes())
        self.path.write_text('{"schema":"orchestra.decisions.v1","decisions":[{"id":"D1","decision":"x",'
                             '"rationale":"y","scope":["docs/"],"supersedes":null,"links":[],"extra":true}]}',
                             encoding='utf-8')
        self.assertEqual(2, self.run_cli('report', '--file', str(self.path)).returncode)


if __name__ == '__main__':
    unittest.main()
