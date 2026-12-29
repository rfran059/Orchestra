"""Exercise the standalone lane CLI against disposable, real Git checkouts."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('git'), 'Git is required for lane audit fixtures')
class LaneCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-lane-')
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.repo = directory / 'checkout with spaces'
        self.plan = directory / 'plan.json'
        self.env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
        self.env.update(HOME=str(directory), USERPROFILE=str(directory), XDG_CONFIG_HOME=str(directory),
                        GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.invalid')
        self.repo.mkdir()
        self.git('init', '--quiet', '--template=', '--object-format=sha1')
        self.write('old name.txt', 'unique content\n')
        self.write('delete.txt', 'other content\n')
        self.base = self.commit()

    def git(self, *args):
        result = subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false',
                                 '-C', str(self.repo), *args], env=self.env,
                                capture_output=True, text=True, timeout=60)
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

    def plan_for(self, *path_lists, base=None):
        self.plan.write_text(json.dumps({'base': self.base if base is None else base, 'lanes': [
            {'id': str(index), 'paths': paths} for index, paths in enumerate(path_lists, 1)
        ]}), encoding='utf-8')

    def audit(self, *args, repo=None):
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.lane_check',
                                 '--repo', str(self.repo if repo is None else repo),
                                 '--plan', str(self.plan), *args], cwd=ROOT, env=self.env,
                                capture_output=True, text=True, timeout=40)
        self.assertTrue(result.stdout, result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_disjoint_preflight_is_bound_to_nominated_base(self):
        head = self.commit()
        self.assertNotEqual(head, self.base)
        self.plan_for(['old name.txt'], ['addition.txt'])
        code, report = self.audit()
        self.assertEqual((code, report['status'], report['mode'], report['base']),
                         (0, 'pass', 'preflight', self.base))
        self.assertIsNone(report['head'])

    def test_overlap_does_not_mask_unavailable_repository_scope(self):
        self.plan_for(['same.txt'], ['same.txt'])
        for repo in [self.repo.parent / 'missing checkout', self.repo.parent]:
            with self.subTest(repo=repo):
                code, report = self.audit(repo=repo)
                self.assertEqual((code, report['status'], report['reason'], report['overlaps']),
                                 (2, 'not_verified', 'not_worktree_root', []))

    def test_overlap_does_not_mask_invalid_or_unavailable_base(self):
        for base, reason in [('HEAD', 'invalid_base'), (self.base[:12], 'invalid_base'),
                             ('0' * 40, 'base_unavailable')]:
            with self.subTest(base=base):
                self.plan_for(['same.txt'], ['same.txt'], base=base)
                code, report = self.audit()
                self.assertEqual((code, report['status'], report['reason'], report['overlaps']),
                                 (2, 'not_verified', reason, []))

    def test_overlap_does_not_mask_invalid_or_unavailable_head(self):
        self.plan_for(['same.txt'], ['same.txt'])
        for head, reason in [('HEAD', 'invalid_head'), ('0' * 40, 'head_unavailable')]:
            with self.subTest(head=head):
                code, report = self.audit('--lane', '1', '--head', head)
                self.assertEqual((code, report['status'], report['reason'], report['overlaps']),
                                 (2, 'not_verified', reason, []))

    def test_preflight_refuses_exact_and_casefold_overlaps(self):
        for right, reason in [('same.txt', 'overlapping_paths'), ('SAME.TXT', 'ambiguous_paths')]:
            with self.subTest(right=right):
                self.plan_for(['same.txt'], [right])
                code, report = self.audit()
                self.assertNotEqual(code, 0)
                self.assertEqual(report['reason'], reason)
                self.assertEqual(report['overlaps'], [[{'lane': '1', 'path': 'same.txt'},
                                                       {'lane': '2', 'path': right}]])

    def test_audit_uses_pinned_commit_not_worktree_or_current_head(self):
        self.write('dir/added café.txt', 'new content\n')
        head = self.commit()
        self.write('outside.txt', 'committed after nominated head\n')
        current = self.commit()
        self.write('delete.txt', 'uncommitted edit\n')
        self.write('untracked.txt', 'untracked\n')
        before = self.git('status', '--porcelain=v1')
        self.plan_for(['dir/added café.txt'])
        code, report = self.audit('--lane', '1', '--head', head)
        self.assertEqual((code, report['status'], report['mode'], report['base'], report['head']),
                         (0, 'pass', 'return', self.base, head))
        self.assertEqual(report['changes'], [{'status': 'A', 'path': 'dir/added café.txt'}])
        self.assertEqual(self.git('rev-parse', 'HEAD'), current)
        self.assertEqual(self.git('status', '--porcelain=v1'), before)

    def test_rename_checks_both_endpoints_as_addition_and_deletion(self):
        self.git('mv', 'old name.txt', 'new name.txt')
        head = self.commit()
        for allowed, outside in [('old name.txt', 'new name.txt'), ('new name.txt', 'old name.txt')]:
            with self.subTest(allowed=allowed):
                self.plan_for([allowed])
                code, report = self.audit('--lane', '1', '--head', head)
                self.assertEqual((code, report['status'], report['outside_paths']),
                                 (1, 'fail', [outside]))
        self.plan_for(['new name.txt', 'old name.txt'])
        code, report = self.audit('--lane', '1', '--head', head)
        self.assertEqual(code, 0)
        self.assertEqual(report['changes'], [{'status': 'A', 'path': 'new name.txt'},
                                             {'status': 'D', 'path': 'old name.txt'}])

    def test_audit_reports_every_change_past_display_scope_limit(self):
        for index in range(101):
            self.write(f'{index:03}.txt', 'content\n')
        head = self.commit()
        self.plan_for([f'{index:03}.txt' for index in range(100)], ['100.txt'])
        code, report = self.audit('--lane', '1', '--head', head)
        self.assertEqual((code, report['outside_paths']), (1, ['100.txt']))
        self.assertEqual(len(report['changes']), 101)

    def test_case_mismatch_with_assignment_is_unverified(self):
        self.write('Case.txt', 'content\n')
        head = self.commit()
        self.plan_for(['case.txt'])
        code, report = self.audit('--lane', '1', '--head', head)
        self.assertEqual((code, report['status'], report['reason']), (2, 'not_verified', 'ambiguous_paths'))

    def test_nomination_must_be_an_existing_full_commit(self):
        for base, reason in [('HEAD', 'invalid_base'), (self.base[:12], 'invalid_base'),
                             ('0' * 40, 'base_unavailable')]:
            with self.subTest(base=base):
                self.plan_for(['delete.txt'], base=base)
                code, report = self.audit()
                self.assertEqual((code, report['status'], report['reason']), (2, 'not_verified', reason))
        self.plan_for(['delete.txt'])
        for head, reason in [('HEAD', 'invalid_head'), ('0' * 40, 'head_unavailable'),
                             (self.git('rev-parse', 'HEAD^{tree}'), 'head_unavailable')]:
            with self.subTest(head=head):
                code, report = self.audit('--lane', '1', '--head', head)
                self.assertEqual((code, report['status'], report['reason']), (2, 'not_verified', reason))

    def test_nonancestor_is_not_verified(self):
        self.write('one.txt', 'left\n')
        left = self.commit()
        self.git('checkout', '--quiet', '--detach', self.base)
        self.write('two.txt', 'right\n')
        right = self.commit()
        self.plan_for(['two.txt'], base=left)
        code, report = self.audit('--lane', '1', '--head', right)
        self.assertEqual((code, report['status'], report['reason']), (2, 'not_verified', 'base_not_ancestor'))

    def test_plan_rejects_nonliteral_or_aliased_paths(self):
        for path in ['', '../secret', '/root', 'C:/file', 'dir/./file', 'dir//file',
                     'dir/', 'dir\\file', '*.txt', 'file?.txt', 'file.txt ', 'file.txt.', 'NUL.txt']:
            with self.subTest(path=path):
                self.plan_for([path])
                code, report = self.audit()
                self.assertEqual((code, report['reason']), (2, 'invalid_plan_path'))

    def test_plan_is_bounded_and_rejects_duplicate_json_keys(self):
        for raw, reason in [(b' ' * (256 * 1024), 'input_too_large'),
                            (b'{"base": "HEAD", "base": "HEAD", "lanes": []}', 'input_unreadable')]:
            with self.subTest(reason=reason):
                self.plan.write_bytes(raw)
                code, report = self.audit()
                self.assertEqual((code, report['reason']), (2, reason))

    def test_missing_commit_tree_is_not_verified(self):
        self.write('new.txt', 'content\n')
        head = self.commit()
        tree = self.git('rev-parse', 'HEAD^{tree}')
        object_file = self.repo / '.git' / 'objects' / tree[:2] / tree[2:]
        object_file.chmod(stat.S_IREAD | stat.S_IWRITE)
        object_file.unlink()
        self.plan_for(['new.txt'])
        code, report = self.audit('--lane', '1', '--head', head)
        self.assertEqual((code, report['status'], report['changes']), (2, 'not_verified', []))

    def test_empty_diff_matches_but_a_directory_path_does_not_authorize_descendants(self):
        self.plan_for(['dir'])
        code, report = self.audit('--lane', '1', '--head', self.base)
        self.assertEqual((code, report['changes']), (0, []))
        self.write('dir/file.txt', 'content\n')
        code, report = self.audit('--lane', '1', '--head', self.commit())
        self.assertEqual((code, report['outside_paths']), (1, ['dir/file.txt']))

    def test_duplicate_cli_nominations_are_not_verified(self):
        self.plan_for(['delete.txt'])
        code, report = self.audit('--lane', '1', '--head', self.base, '--head', self.base)
        self.assertEqual((code, report['reason']), (2, 'invalid_arguments'))

    def test_return_arguments_are_paired_and_lane_must_exist(self):
        self.plan_for(['delete.txt'])
        for args, reason in [(('--lane', '1'), 'lane_head_pair_required'),
                             (('--head', self.base), 'lane_head_pair_required'),
                             (('--lane', 'unknown', '--head', self.base), 'unknown_lane')]:
            with self.subTest(args=args):
                code, report = self.audit(*args)
                self.assertEqual((code, report['reason']), (2, reason))


if __name__ == '__main__':
    unittest.main()
