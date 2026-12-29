"""Exercise the dependency-aware phase plan without running or scheduling work."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PhasePlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-phase-')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'plan.json'

    def run_cli(self, plan, *completed):
        self.path.write_text(plan if isinstance(plan, str) else json.dumps(plan), encoding='utf-8')
        args = [sys.executable, '-B', '-m', 'scripts.phase_plan', '--plan', str(self.path)]
        for value in completed:
            args.extend(['--completed', value])
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=60)

    def plan(self):
        return {
            'schema': 'orchestra.phase-plan.v1',
            'slices': [
                {'id': 'S1', 'paths': ['src/a.py'], 'depends_on': [], 'proof': ['unit checks pass']},
                {'id': 'S2', 'paths': ['src/b.py'], 'depends_on': ['S1'], 'proof': ['integration checks pass']},
                {'id': 'S3', 'paths': ['docs/guide.md'], 'depends_on': ['S1', 'S2'], 'proof': ['docs links resolve']},
            ],
        }

    def test_reports_ready_and_blocked_slices_in_declared_order(self):
        result = self.run_cli(self.plan())
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.phase-plan-report.v1', report['schema'])
        self.assertEqual(['S1'], report['ready'])
        self.assertEqual(['S2', 'S3'], report['blocked'])
        self.assertEqual([], report['complete'])
        self.assertEqual([
            ('S1', 'ready', []),
            ('S2', 'blocked', ['S1']),
            ('S3', 'blocked', ['S1', 'S2']),
        ], [(row['id'], row['status'], row['waiting_on']) for row in report['slices']])

    def test_completed_predicates_unlock_successors_without_scheduling(self):
        result = self.run_cli(self.plan(), 'S1')
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(['S2'], report['ready'])
        self.assertEqual(['S3'], report['blocked'])
        self.assertEqual(['S1'], report['complete'])
        self.assertEqual(['S2'], report['slices'][2]['waiting_on'])
        self.assertNotIn('scheduled', report)
        result = self.run_cli(self.plan(), 'S1', 'S2')
        self.assertEqual(['S3'], json.loads(result.stdout)['ready'])

    def test_rejects_cycles_unknown_dependencies_and_malformed_slices(self):
        base = self.plan()
        cases = [
            {'schema': 'orchestra.phase-plan.v1', 'slices': [
                {**base['slices'][0], 'depends_on': ['S2']}, base['slices'][1]]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [
                {**base['slices'][0], 'depends_on': ['missing']}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [base['slices'][0], base['slices'][0]]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'paths': []}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'paths': ['../escape']}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'depends_on': [{'x': 1}]}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'depends_on': [[]]}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'proof': [{'x': 1}]}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': [{**base['slices'][0], 'proof': []}]},
            {'schema': 'orchestra.phase-plan.v1', 'slices': []},
            {'schema': 'wrong', 'slices': [base['slices'][0]]},
            'not json',
        ]
        for plan in cases:
            with self.subTest(plan=plan):
                result = self.run_cli(plan)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn('not verified', result.stderr)
        result = self.run_cli(self.plan(), 'missing')
        self.assertEqual(2, result.returncode, result.stderr)


if __name__ == '__main__':
    unittest.main()
