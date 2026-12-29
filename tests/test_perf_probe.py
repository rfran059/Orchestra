"""Exercise the fixed local performance probe and noise-aware summary."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PerfProbeTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.perf_probe', *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def test_summary_requires_change_above_both_threshold_and_observed_spread(self):
        report = __import__('scripts.perf_probe', fromlist=['summarize']).summarize(
            [10.0, 11.0, 10.5], baseline_ms=8.0, threshold_pct=10.0)
        self.assertEqual(10.5, report['median_ms'])
        self.assertGreater(report['change_pct'], 10.0)
        self.assertTrue(report['regressed'])
        noisy = __import__('scripts.perf_probe', fromlist=['summarize']).summarize(
            [10.0, 20.0, 11.0], baseline_ms=10.0, threshold_pct=5.0)
        self.assertFalse(noisy['regressed'])
        self.assertFalse(noisy['improved'])

    def test_runs_repeated_command_and_checks_exit(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-probe-')
        self.addCleanup(temp.cleanup)
        command = [sys.executable, '-B', '-c', 'import time; time.sleep(0.001)']
        result = self.run_cli('--repeat', '3', '--workdir', temp.name, '--', *command)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.perf-probe.v1', report['schema'])
        self.assertEqual('measured', report['status'])
        self.assertEqual('pass', report['correctness'])
        self.assertEqual(3, len(report['samples_ms']))
        self.assertGreater(report['median_ms'], 0)
        self.assertEqual(0, report['exit_code'])
        self.assertIsNone(report['baseline_ms'])
        self.assertIsNone(report['regressed'])
        failing = self.run_cli('--repeat', '3', '--workdir', temp.name, '--', sys.executable, '-B', '-c', 'raise SystemExit(3)')
        self.assertEqual(1, failing.returncode, failing.stderr)
        failed = json.loads(failing.stdout)
        self.assertEqual('fail', failed['status'])
        self.assertEqual('fail', failed['correctness'])
        self.assertEqual(3, failed['exit_code'])

    def test_rejects_invalid_repetition_workdir_or_missing_command(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-probe-')
        self.addCleanup(temp.cleanup)
        self.assertEqual(2, self.run_cli('--repeat', '2', '--workdir', temp.name, '--', sys.executable, '-B', '-c', 'pass').returncode)
        self.assertEqual(2, self.run_cli('--repeat', '3', '--workdir', str(Path(temp.name) / 'missing'),
                                         '--', sys.executable, '-B', '-c', 'pass').returncode)
        self.assertEqual(2, self.run_cli('--repeat', '3', '--workdir', temp.name).returncode)


if __name__ == '__main__':
    unittest.main()
