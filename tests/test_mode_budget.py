"""Exercise offline mode-plan word caps without changing host mode or calling providers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def plan(**overrides):
    base = {
        'schema': 'orchestra.mode-budget-plan.v1',
        'mode': 'lean',
        'limits': {'read_set_words': 2000, 'worker_card_words': 300},
        'read_set': ['AGENTS.md'],
        'worker_card': 'one two three',
    }
    base.update(overrides)
    return base


class ModeBudgetTests(unittest.TestCase):
    def fixture(self, payload, files=None):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-mode-')
        self.addCleanup(temp.cleanup)
        repo = Path(temp.name) / 'repo'
        repo.mkdir()
        (repo / 'AGENTS.md').write_text('one two three four\n', encoding='utf-8')
        for name, content in (files or {}).items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        plan_path = Path(temp.name) / 'plan.json'
        plan_path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding='utf-8')
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.mode_budget', '--plan', str(plan_path), '--repo', str(repo)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        return result

    def test_reports_within_and_over(self):
        result = self.fixture(plan())
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.mode-budget-report.v1', report['schema'])
        self.assertEqual('within', report['verdict'])
        self.assertEqual(4, report['read_set_words'])
        self.assertEqual(3, report['worker_card_words'])
        self.assertEqual([{'path': 'AGENTS.md', 'words': 4}], report['read_set'])

        over_read = self.fixture(plan(limits={'read_set_words': 3, 'worker_card_words': 300}))
        self.assertEqual(0, over_read.returncode, over_read.stderr)
        self.assertEqual('over', json.loads(over_read.stdout)['verdict'])

        over_card = self.fixture(plan(limits={'read_set_words': 2000, 'worker_card_words': 2}))
        self.assertEqual(0, over_card.returncode, over_card.stderr)
        report = json.loads(over_card.stdout)
        self.assertEqual('over', report['verdict'])
        self.assertEqual('within', report['checks'][0]['status'])
        self.assertEqual('over', report['checks'][1]['status'])

    def test_counts_multiple_files_and_ignores_punctuation_layout(self):
        data = plan(read_set=['AGENTS.md', 'docs/notes.md'], worker_card='one\n two\tthree')
        result = self.fixture(data, {'docs/notes.md': 'alpha beta\n'})
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(6, report['read_set_words'])
        self.assertEqual(3, report['worker_card_words'])
        self.assertEqual(['AGENTS.md', 'docs/notes.md'], [row['path'] for row in report['read_set']])

    def test_rejects_malformed_and_escaping_input(self):
        base = plan()
        cases = [
            {**base, 'schema': 'wrong'},
            {**base, 'mode': 'Bad Mode'},
            {**base, 'limits': {'read_set_words': 1}},
            {**base, 'limits': {'read_set_words': -1, 'worker_card_words': 1}},
            {**base, 'limits': {'read_set_words': True, 'worker_card_words': 1}},
            {**base, 'read_set': ['AGENTS.md', 'AGENTS.md']},
            {**base, 'read_set': ['../escape.md']},
            {**base, 'read_set': ['/absolute.md']},
            {**base, 'read_set': ['missing.md']},
            {**base, 'read_set': ['docs']},
            {**base, 'worker_card': 3},
            {**base, 'worker_card': 'x' * 8001},
            {**base, 'extra': True},
            '{"schema": "orchestra.mode-budget-plan.v1", "schema": "orchestra.mode-budget-plan.v1"}',
            'not json',
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                result = self.fixture(payload)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn('not verified', result.stderr)

    def test_rejects_directory_or_missing_repo(self):
        result = self.fixture(plan(read_set=['docs']))
        self.assertEqual(2, result.returncode)
        temp = tempfile.TemporaryDirectory(prefix='orchestra-mode-')
        self.addCleanup(temp.cleanup)
        plan_path = Path(temp.name) / 'plan.json'
        plan_path.write_text(json.dumps(plan()), encoding='utf-8')
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.mode_budget', '--plan', str(plan_path),
             '--repo', str(Path(temp.name) / 'missing')],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)


if __name__ == '__main__':
    unittest.main()
