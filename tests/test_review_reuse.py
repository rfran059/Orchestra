"""Exercise the local patch-id review-reuse check without provider or remote calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReviewReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='orchestra-reuse-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        self.repo.mkdir()
        self.env = os.environ.copy()
        self.env.update({
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0',
            'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_NAME': 'Test', 'GIT_COMMITTER_EMAIL': 'test@example.invalid',
            'GIT_AUTHOR_DATE': '2026-01-01T00:00:00Z', 'GIT_COMMITTER_DATE': '2026-01-01T00:00:00Z',
        })
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.base = self.commit({'base.txt': 'base\n'}, 'base')
        self.git('checkout', '-q', self.base)

    def git(self, *args):
        result = subprocess.run(['git', '-C', str(self.repo), *args],
                                env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, result.returncode, result.stderr)
        return result.stdout.strip()

    def commit(self, files, message, date='2026-01-01T00:00:00Z'):
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        self.git('add', '-A')
        self.env['GIT_AUTHOR_DATE'] = date
        self.env['GIT_COMMITTER_DATE'] = date
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def run_check(self, base, reviewed, current, *paths):
        command = [sys.executable, '-B', '-m', 'scripts.review_reuse',
                   f'--repo={self.repo}', f'--base={base}', f'--reviewed={reviewed}',
                   f'--current={current}']
        for path in paths:
            command += ['--path', path]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        payload = json.loads(result.stdout) if result.returncode == 0 else None
        return result, payload

    def test_reports_reusable_for_identical_patch_on_new_commit(self):
        reviewed = self.commit({'feature.txt': 'same change\n'}, 'reviewed')
        self.git('reset', '--hard', '-q', self.base)
        current = self.commit({'feature.txt': 'same change\n'}, 'replayed', date='2026-02-02T00:00:00Z')
        result, report = self.run_check(self.base, reviewed, current)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('reusable', report['verdict'])
        self.assertEqual(report['reviewed']['patch_id'], report['current']['patch_id'])
        self.assertEqual(['feature.txt'], report['current']['files'])
        self.assertEqual('local_git_diff_only', report['evidence'])

    def test_reports_rerun_when_patch_changes(self):
        reviewed = self.commit({'feature.txt': 'same change\n'}, 'reviewed')
        self.git('reset', '--hard', '-q', self.base)
        current = self.commit({'feature.txt': 'different change\n'}, 'changed')
        result, report = self.run_check(self.base, reviewed, current)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('rerun', report['verdict'])
        self.assertNotEqual(report['reviewed']['patch_id'], report['current']['patch_id'])

    def test_requires_rerun_when_whitespace_inside_a_string_literal_changes(self):
        reviewed = self.commit({'feature.py': 'LABEL = "a b"\n'}, 'reviewed')
        self.git('reset', '--hard', '-q', self.base)
        current = self.commit({'feature.py': 'LABEL = "ab"\n'}, 'changed')
        result, report = self.run_check(self.base, reviewed, current)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('rerun', report['verdict'])
        self.assertNotEqual(report['reviewed']['patch_id'], report['current']['patch_id'])

    def test_path_scope_excludes_unrelated_changes(self):
        reviewed = self.commit({'feature.txt': 'same change\n'}, 'reviewed')
        self.git('reset', '--hard', '-q', self.base)
        current = self.commit({'feature.txt': 'same change\n', 'other.txt': 'unrelated\n'}, 'changed')
        result, report = self.run_check(self.base, reviewed, current)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('rerun', report['verdict'])
        result, report = self.run_check(self.base, reviewed, current, 'feature.txt')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('reusable', report['verdict'])
        self.assertEqual(['feature.txt'], report['current']['files'])

    def test_refuses_missing_objects_empty_diff_and_bad_scope(self):
        with self.subTest('missing_revision'):
            result, payload = self.run_check(self.base, '0' * 40, self.base)
            self.assertEqual(2, result.returncode)
            self.assertIsNone(payload)
            self.assertIn('not verified', result.stderr)
        with self.subTest('empty_diff'):
            result, payload = self.run_check(self.base, self.base, self.base)
            self.assertEqual(2, result.returncode)
            self.assertIn('not verified', result.stderr)
        with self.subTest('bad_path'):
            result, payload = self.run_check(self.base, self.base, self.base, '../escape')
            self.assertEqual(2, result.returncode)
            self.assertIn('not verified', result.stderr)
        with self.subTest('option_revision'):
            result, payload = self.run_check('-x', self.base, self.base)
            self.assertEqual(2, result.returncode)
            self.assertIn('not verified', result.stderr)


if __name__ == '__main__':
    unittest.main()
