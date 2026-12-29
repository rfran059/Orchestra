"""Exercise bounded flaky-test characterization with a preserved seed."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class FlakyTriageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-flaky-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.flaky_triage', *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def command(self, code):
        return [sys.executable, '-B', '-c', code]

    def test_repeated_pass_is_not_reported_as_fixed(self):
        result = self.run_cli('--repeat', '4', '--seed', 'seed-1', '--workdir', str(self.dir),
                              '--', *self.command('pass'))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.flaky-triage.v1', report['schema'])
        self.assertEqual('not_reproduced', report['status'])
        self.assertEqual('seed-1', report['seed'])
        self.assertEqual(4, report['passed'])
        self.assertEqual(0, report['failed'])
        self.assertNotIn('fixed', report)

    def test_mixed_and_consistent_failures_are_distinguished(self):
        marker = self.dir / 'counter.txt'
        code = ('import pathlib, sys\n'
                f'p = pathlib.Path(r"{marker}")\n'
                'n = int(p.read_text()) if p.exists() else 0\n'
                'p.write_text(str(n + 1))\n'
                'raise SystemExit(1 if n % 2 == 0 else 0)\n')
        result = self.run_cli('--repeat', '4', '--seed', 'seed-2', '--workdir', str(self.dir),
                              '--', *self.command(code))
        self.assertEqual(1, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('reproduced', report['status'])
        self.assertEqual((2, 2), (report['passed'], report['failed']))
        self.assertEqual([0, 1, 2, 3], [row['iteration'] for row in report['outcomes']])
        result = self.run_cli('--repeat', '3', '--seed', 'seed-3', '--workdir', str(self.dir),
                              '--', *self.command('raise SystemExit(3)'))
        self.assertEqual(1, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('consistently_failing', report['status'])
        self.assertEqual(3, report['failed'])

    def test_rejects_invalid_repetition_or_missing_seed(self):
        self.assertEqual(2, self.run_cli('--repeat', '2', '--seed', 'x', '--workdir', str(self.dir),
                                         '--', *self.command('pass')).returncode)
        self.assertEqual(2, self.run_cli('--repeat', '3', '--seed', '', '--workdir', str(self.dir),
                                         '--', *self.command('pass')).returncode)
        self.assertEqual(2, self.run_cli('--repeat', '3', '--seed', 'x', '--workdir',
                                         str(self.dir / 'missing'), '--', *self.command('pass')).returncode)


if __name__ == '__main__':
    unittest.main()
