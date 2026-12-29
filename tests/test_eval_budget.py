"""Exercise the offline evaluation budget planner without provider calls."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def metric(value, basis):
    return {'value': value, 'basis': basis}


def plan(**overrides):
    base = {
        'schema': 'orchestra.eval-budget-plan.v1',
        'gate': 'python -B -m scripts.delegation_pilot grade pilot runs.json',
        'limits': {'calls': 200, 'elapsed_ms': 600_000, 'cost_microusd': 5_000_000},
        'purposes': [
            {'id': 'answer', 'calls': metric(100, 'estimated'), 'elapsed_ms': metric(300_000, 'estimated'),
             'cost_microusd': metric(2_000_000, 'estimated')},
            {'id': 'judge', 'calls': metric(50, 'metered'), 'elapsed_ms': metric(100_000, 'metered'),
             'cost_microusd': metric(500_000, 'metered')},
        ],
    }
    base.update(overrides)
    return base


class EvalBudgetTests(unittest.TestCase):
    def fixture(self, payload):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-eval-budget-')
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'plan.json'
        path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.eval_budget', '--plan', str(path)],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        return result

    def test_keeps_estimated_metered_and_unknown_separate(self):
        data = plan()
        data['purposes'].append({
            'id': 'retry', 'calls': metric(None, 'unknown'), 'elapsed_ms': metric(None, 'unknown'),
            'cost_microusd': metric(None, 'unknown'),
        })
        result = self.fixture(data)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.eval-budget-report.v1', report['schema'])
        self.assertEqual('caller_supplied_not_authenticated', report['evidence'])
        self.assertEqual({'calls': 100, 'elapsed_ms': 300_000, 'cost_microusd': 2_000_000},
                         report['totals']['estimated'])
        self.assertEqual({'calls': 50, 'elapsed_ms': 100_000, 'cost_microusd': 500_000},
                         report['totals']['metered'])
        self.assertEqual({'calls': 1, 'elapsed_ms': 1, 'cost_microusd': 1}, report['unknown_entries'])
        self.assertEqual('unknown', report['verdict'])
        self.assertEqual('unknown', report['checks'][0]['status'])
        self.assertEqual(150, report['checks'][0]['known_total'])
        self.assertEqual(1, report['checks'][0]['unknown_entries'])
        self.assertEqual(data['gate'], report['gate'])
        self.assertIn('admission counter is not provider spend', report['limitations'][2])

    def test_reports_within_over_and_unbounded(self):
        result = self.fixture(plan())
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('within', report['verdict'])
        self.assertTrue(all(check['status'] == 'within' for check in report['checks']))

        over = plan(limits={'calls': 149, 'elapsed_ms': 600_000, 'cost_microusd': 5_000_000})
        result = self.fixture(over)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('over', report['verdict'])
        self.assertEqual('over', report['checks'][0]['status'])
        self.assertEqual(150, report['checks'][0]['known_total'])

        unbounded = plan(limits={'calls': None, 'elapsed_ms': None, 'cost_microusd': None})
        result = self.fixture(unbounded)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('unbounded', report['verdict'])
        self.assertTrue(all(check['status'] == 'unbounded' for check in report['checks']))

    def test_over_wins_when_another_metric_is_unknown(self):
        data = plan(limits={'calls': 149, 'elapsed_ms': 600_000, 'cost_microusd': 5_000_000})
        data['purposes'][0]['elapsed_ms'] = metric(None, 'unknown')
        result = self.fixture(data)
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('over', report['verdict'])
        self.assertEqual('unknown', report['checks'][1]['status'])

    def test_rejects_malformed_or_contradictory_input(self):
        base = plan()
        cases = [
            {**base, 'schema': 'wrong'},
            {**base, 'gate': ''},
            {**base, 'limits': {'calls': 1}},
            {**base, 'limits': {'calls': -1, 'elapsed_ms': None, 'cost_microusd': None}},
            {**base, 'limits': {'calls': True, 'elapsed_ms': None, 'cost_microusd': None}},
            {**base, 'purposes': []},
            {**base, 'purposes': [base['purposes'][0], base['purposes'][0]]},
            {**base, 'purposes': [{**base['purposes'][0], 'unknown': 1}]},
            {**base, 'purposes': [{**base['purposes'][0], 'calls': {'value': None, 'basis': 'estimated'}}]},
            {**base, 'purposes': [{**base['purposes'][0], 'calls': {'value': 1, 'basis': 'unknown'}}]},
            {**base, 'purposes': [{**base['purposes'][0], 'calls': {'value': 1, 'basis': 'guessed'}}]},
            {**base, 'purposes': [{**base['purposes'][0], 'calls': {'value': 0, 'basis': 'estimated', 'x': 1}}]},
            {**base, 'purposes': [{**base['purposes'][0], 'id': 'Bad Name'}]},
            '{"schema": "orchestra.eval-budget-plan.v1", "schema": "orchestra.eval-budget-plan.v1"}',
            '{"schema": "orchestra.eval-budget-plan.v1", "schema": "orchestra.eval-budget-plan.v1", "gate": "x", "limits": {}, "purposes": []}',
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
