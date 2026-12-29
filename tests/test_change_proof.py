"""Exercise the advisory change-proof coverage checker against disposable Git repos."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('git'), 'Git is required for change-proof fixtures')
class ChangeProofTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-change-proof-')
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.repo = directory / 'checkout with spaces'
        self.plan = directory / 'plan.json'
        self.env = {key: value for key, value in os.environ.items()
                    if not key.upper().startswith('GIT_')}
        self.env.update(HOME=str(directory), USERPROFILE=str(directory),
                        XDG_CONFIG_HOME=str(directory), GIT_CONFIG_NOSYSTEM='1',
                        GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.invalid')
        self.repo.mkdir()
        self.git('init', '--quiet', '--template=', '--object-format=sha1')
        self.write('old name.txt', 'unique content\n')
        self.write('delete.txt', 'other content\n')
        self.base = self.commit()

    def git(self, *args, cwd=None):
        result = subprocess.run(
            ['git', '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false',
             '-C', str(self.repo if cwd is None else cwd), *args],
            env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')

    def commit(self):
        self.git('add', '--all')
        self.git('commit', '--quiet', '--allow-empty', '-m', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def plan_payload(self, scope, *, candidate=None, base=None, risk=None, rationale=None,
                     requirements=None, checks=None):
        candidate = self.base if candidate is None else candidate
        payload = {
            'schema': 'orchestra.change-proof-plan.v1',
            'base': self.base if base is None else base,
            'candidate': candidate,
            'scope': list(scope),
            'risk': risk if risk is not None else {
                'label': 'medium',
                'rationale': rationale if rationale is not None else 'Focused fixture change.',
                'requirements': ['R-001'] if requirements is None else requirements,
            },
            'checks': checks if checks is not None else [{
                'id': 'focused-tests',
                'outcome': 'passed',
                'provenance': {
                    'reference': 'evidence/not-read-by-checker.json',
                    'commit': candidate,
                },
            }],
        }
        return payload

    def plan_for(self, scope, **kwargs):
        self.plan.write_text(json.dumps(self.plan_payload(scope, **kwargs)), encoding='utf-8')

    def check(self, *extra):
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.change_proof', '--repo', str(self.repo),
             '--plan', str(self.plan), *extra],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=40)
        self.assertTrue(result.stdout, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_exact_candidate_is_covered_structurally_without_running_or_reading_evidence(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        self.write('delete.txt', 'uncommitted edit\n')
        self.write('untracked.txt', 'untracked\n')
        before = self.git('status', '--porcelain=v1')
        self.plan_for(['added.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual(code, 0, report)
        self.assertEqual(
            (report['schema'], report['status'], report['base'], report['candidate']),
            ('orchestra.change-proof.v1', 'covered', self.base, candidate))
        self.assertEqual(report['actual_changes'], [{'status': 'A', 'path': 'added.txt'}])
        self.assertEqual(report['declared_scope'], ['added.txt'])
        self.assertEqual(report['omitted_paths'], [])
        self.assertEqual(report['unmatched_paths'], [])
        self.assertEqual(report['risk']['label'], 'medium')
        self.assertEqual(report['risk']['requirements'], ['R-001'])
        self.assertFalse(report['checks_run'])
        self.assertEqual(report['evidence'], 'local_git_scope_and_recorded_outcomes_only')
        self.assertEqual(report['authorization'], 'none')
        self.assertTrue(report['limitations'])
        self.assertEqual(self.git('status', '--porcelain=v1'), before)
        self.assertEqual(self.git('rev-parse', 'HEAD'), candidate)
        # The provenance reference above names a file that does not exist: it is a pointer only.
        self.assertFalse((ROOT / 'evidence/not-read-by-checker.json').exists())

    def test_omitted_actual_change_fails_visibly(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        self.plan_for(['added.txt'], candidate=candidate)
        self.write('delete.txt', 'modified\n')
        self.git('add', '--all')
        self.git('commit', '--quiet', '-m', 'second change')
        second = self.git('rev-parse', 'HEAD')
        self.plan_for(['added.txt', 'delete.txt'], candidate=second)
        code, report = self.check()
        self.assertEqual((code, report['status']), (0, 'covered'))
        self.plan_for(['added.txt'], candidate=second)
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertIn('omitted_changes', report['reasons'])
        self.assertEqual(report['omitted_paths'], ['delete.txt'])

    def test_declared_path_outside_the_diff_is_a_stale_scope_claim(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        self.plan_for(['added.txt', 'old name.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertIn('stale_scope_claims', report['reasons'])
        self.assertEqual(report['unmatched_paths'], ['old name.txt'])
        self.assertEqual(report['omitted_paths'], [])

    def test_rename_is_compared_as_separate_add_and_delete_paths(self):
        self.git('mv', 'old name.txt', 'new name.txt')
        candidate = self.commit()
        self.plan_for(['old name.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertEqual(report['actual_changes'], [
            {'status': 'A', 'path': 'new name.txt'},
            {'status': 'D', 'path': 'old name.txt'},
        ])
        self.assertEqual(report['omitted_paths'], ['new name.txt'])
        self.plan_for(['old name.txt', 'new name.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status']), (0, 'covered'))

    def test_delete_and_add_are_covered_by_their_literal_paths(self):
        (self.repo / 'delete.txt').unlink()
        self.write('dir/added café.txt', 'new content\n')
        candidate = self.commit()
        self.plan_for(['dir/added café.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertEqual(report['omitted_paths'], ['delete.txt'])
        self.plan_for(['dir/added café.txt', 'delete.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status']), (0, 'covered'))
        self.assertEqual(report['actual_changes'], [
            {'status': 'D', 'path': 'delete.txt'},
            {'status': 'A', 'path': 'dir/added café.txt'},
        ])

    def test_incompatible_stale_provenance_commit_fails(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        self.plan_for(['added.txt'], candidate=candidate, checks=[{
            'id': 'focused-tests',
            'outcome': 'passed',
            'provenance': {'reference': 'evidence/old.json', 'commit': self.base},
        }])
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertIn('stale_provenance', report['reasons'])
        self.assertEqual(report['checks'][0]['issues'], ['stale_provenance'])

    def test_unverified_failed_or_unproven_outcomes_are_incomplete(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        cases = [
            ('unverified', None, 'check_unverified'),
            ('passed', None, 'missing_provenance'),
            ('failed', {'reference': 'evidence/run.json', 'commit': candidate}, 'check_failed'),
        ]
        for outcome, provenance, reason in cases:
            with self.subTest(outcome=outcome, reason=reason):
                self.plan_for(['added.txt'], candidate=candidate, checks=[{
                    'id': 'focused-tests', 'outcome': outcome, 'provenance': provenance,
                }])
                code, report = self.check()
                self.assertEqual((code, report['status']), (1, 'fail'))
                self.assertIn(reason, report['reasons'])

    def test_nominations_must_be_exact_full_local_commits_and_base_an_ancestor(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        bad = [
            ('HEAD', 'invalid_plan'),
            (candidate[:12], 'invalid_plan'),
            ('0' * 40, 'candidate_unavailable'),
        ]
        for nomination, reason in bad:
            with self.subTest(nomination=nomination):
                self.plan_for(['added.txt'], candidate=nomination)
                code, report = self.check()
                self.assertEqual((code, report['status'], report['reason']),
                                 (2, 'not_verified', reason))
        self.plan_for(['added.txt'], base=self.base[:12], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['reason']), (2, 'invalid_plan'))
        self.plan_for(['added.txt'], base='0' * 40, candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['reason']), (2, 'base_unavailable'))

        left = self.commit()
        self.git('checkout', '--quiet', '--detach', self.base)
        self.write('right.txt', 'other branch\n')
        right = self.commit()
        self.plan_for([], base=left, candidate=right, checks=[{
            'id': 'focused-tests', 'outcome': 'passed',
            'provenance': {'reference': 'evidence/run.json', 'commit': right},
        }])
        code, report = self.check()
        self.assertEqual((code, report['status'], report['reason']),
                         (2, 'not_verified', 'base_not_ancestor'))

    def test_case_mismatched_or_ambiguous_paths_are_not_verified(self):
        self.write('Case.txt', 'content\n')
        candidate = self.commit()
        self.plan_for(['case.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['status'], report['reason']),
                         (2, 'not_verified', 'ambiguous_paths'))
        self.plan_for(['a.txt', 'A.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['reason']), (2, 'ambiguous_paths'))
        self.plan_for(['added.txt', 'added.txt'], candidate=candidate)
        code, report = self.check()
        self.assertEqual((code, report['reason']), (2, 'duplicate_scope_path'))

    def test_empty_diff_covers_only_empty_scope(self):
        self.plan_for([], candidate=self.base)
        code, report = self.check()
        self.assertEqual((code, report['status']), (0, 'covered'))
        self.assertEqual(report['actual_changes'], [])
        self.plan_for(['old name.txt'], candidate=self.base)
        code, report = self.check()
        self.assertEqual((code, report['status']), (1, 'fail'))
        self.assertIn('stale_scope_claims', report['reasons'])

    def test_plan_is_bounded_and_strictly_validated(self):
        self.write('added.txt', 'new content\n')
        candidate = self.commit()
        cases = [
            (b' ' * (256 * 1024), 'input_too_large'),
            (b'{"base": "x", "base": "y"}', 'input_unreadable'),
            (json.dumps({'schema': 'wrong'}).encode('utf-8'), 'invalid_plan'),
        ]
        for raw, reason in cases:
            with self.subTest(reason=reason):
                self.plan.write_bytes(raw)
                code, report = self.check()
                self.assertEqual((code, report['status'], report['reason']),
                                 (2, 'not_verified', reason))

        modifications = [
            ('risk label', lambda p: p['risk'].update(label='extreme')),
            ('empty rationale', lambda p: p['risk'].update(rationale='')),
            ('bad requirement', lambda p: p['risk'].update(requirements=['R-1'])),
            ('duplicate requirement', lambda p: p['risk'].update(requirements=['R-001', 'R-001'])),
            ('empty checks', lambda p: p.update(checks=[])),
            ('duplicate check', lambda p: p.update(checks=[
                p['checks'][0], dict(p['checks'][0])])),
            ('unknown outcome', lambda p: p['checks'][0].update(outcome='ok')),
            ('bad scope path', lambda p: p.update(scope=['../secret'])),
            ('non-full provenance commit', lambda p: p['checks'][0]['provenance'].update(
                commit=candidate[:12])),
            ('missing reference', lambda p: p['checks'][0]['provenance'].update(reference='')),
            ('extra key', lambda p: p.update(note='not allowed')),
        ]
        for label, mutate in modifications:
            with self.subTest(label=label):
                payload = self.plan_payload(['added.txt'], candidate=candidate)
                mutate(payload)
                self.plan.write_text(json.dumps(payload), encoding='utf-8')
                code, report = self.check()
                self.assertEqual((code, report['status']), (2, 'not_verified'), label)

    def test_cli_rejects_repeated_arguments_and_subdirectory_repo(self):
        self.plan_for([], candidate=self.base)
        code, report = self.check('--plan', str(self.plan))
        self.assertEqual((code, report['reason']), (2, 'invalid_arguments'))
        sub = self.repo / 'sub'
        sub.mkdir()
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.change_proof', '--repo', str(sub),
             '--plan', str(self.plan)],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report['status'], report['reason']),
                         ('not_verified', 'not_worktree_root'))


if __name__ == '__main__':
    unittest.main()
