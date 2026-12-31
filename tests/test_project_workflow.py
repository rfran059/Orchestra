"""Exercise the checkout-only scope command against disposable Git worktrees."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engine.workflow import catalog
from scripts import project_workflow


ROOT = Path(__file__).resolve().parents[1]


class ProjectWorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / 'checkout'
        self.repo.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
        self.env.update(HOME=str(self.root), USERPROFILE=str(self.root), XDG_CONFIG_HOME=str(self.root))
        self.git('init', '-q', '--template=')
        self.git('config', 'core.autocrlf', 'false')
        self.put('.gitignore', '*.generated\n')
        for path in ('both.txt', 'staged.txt', 'unstaged.txt', 'rename.txt', 'removed.txt'):
            self.put(path, f'{path} baseline\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')

    def put(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode('utf-8'))

    def git(self, *args):
        return subprocess.check_output([
            'git', '-c', 'user.name=Orchestra Fixture', '-c', 'user.email=fixture@example.invalid',
            '-c', 'commit.gpgsign=false', *args,
        ], cwd=self.repo, env=self.env, stderr=subprocess.PIPE, timeout=60)

    def scope(self, repo=None, *, as_json=True, overrides=None):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'scope', '--repo',
                               str(repo if repo is not None else self.repo), *(['--json'] if as_json else [])],
                              cwd=ROOT, env={**self.env, **(overrides or {})}, capture_output=True, timeout=60)

    def evidence(self, kind, *argv, repo=None, options=()):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'evidence', '--repo',
                               str(repo or self.repo), '--kind', kind, *options, '--', *argv], cwd=ROOT,
                              env={**self.env, 'ORCHESTRA_TEST_PRIVATE': 'private-fixture'},
                              capture_output=True, timeout=60)

    def report(self, result, exit_code=0):
        self.assertEqual(exit_code, result.returncode, (result.stdout + result.stderr).decode(errors='replace'))
        return json.loads(result.stdout)

    def check_suite(self, checks, *options, include_repo=True, **metadata):
        manifest = self.root / 'checks.json'
        manifest.write_text(json.dumps({'schema': 'orchestra.check-suite.v1', 'checks': checks, **metadata}),
                            encoding='utf-8')

        # The same manifest is used by preflight and collection.
        repo = ['--repo', str(self.repo)] if include_repo else []
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'check-suite',
                               *repo, '--manifest', str(manifest), *options], cwd=ROOT, env=self.env,
                              capture_output=True, timeout=60)

    def test_check_suite_bundles_real_results_for_existing_evidence_preview(self):
        result = self.check_suite([
            {'kind': 'test', 'argv': [sys.executable, '-c', "print('child' + '-output-fixture')"]},
            {'kind': 'build', 'argv': [sys.executable, '-c', 'raise SystemExit(1)']},
            {'kind': 'lint', 'argv': [sys.executable, '-c', 'raise SystemExit(2)'], 'not_verified_exits': [2]},
        ])
        bundle = self.report(result, 1)
        self.assertNotIn(b'child-output-fixture', result.stdout + result.stderr)
        self.assertEqual(['pass', 'fail', 'not_verified'], [r['verdict'] for r in bundle['records']])
        path = self.root / 'bundle.json'
        path.write_bytes(result.stdout)
        preview = project_workflow.evidence_preview(self.repo, path, [])
        self.assertEqual('previewed', preview['status'])
        self.assertEqual(['matches'] * 3, [row['checkout_status'] for row in preview['records']])

    def test_behavior_coverage_separates_command_observations_from_native_gaps(self):
        coverage = [
            {'id': 'alias', 'behavior': 'Edit an alias', 'surface': 'fixture',
             'expected': 'Only Save policy persists it.', 'check': 1},
            {'id': 'stale-pin', 'behavior': 'Keep a stale pin', 'surface': 'fixture',
             'expected': 'Preview remains unavailable.', 'check': 2},
            {'id': 'chooser', 'behavior': 'Open the file chooser', 'surface': 'native-desktop',
             'expected': 'The operating system opens the picker.', 'check': None},
        ]
        checks = [{'kind': 'test', 'argv': [sys.executable, '-c', f'raise SystemExit({code})']}
                  for code in (0, 1)]
        self.assertEqual(coverage, self.report(self.check_suite(checks, '--plan', coverage=coverage))['coverage'])
        result = self.check_suite(checks, coverage=coverage)
        bundle = self.root / 'coverage.json'
        bundle.write_text(json.dumps(self.report(result, 1)), encoding='utf-8')
        preview = project_workflow.evidence_preview(self.repo, bundle, [])
        self.assertEqual([('alias', 'pass'), ('stale-pin', 'fail'), ('chooser', 'not_exercised')],
                         [(row['id'], row['observed']) for row in preview['coverage']])
        self.assertTrue(all('expected' in row for row in preview['coverage']))
        self.assertEqual(['matches', 'matches'], [row['checkout_status'] for row in preview['records']])

    def test_check_suite_deadline_emits_timeout_and_never_launches_next_command(self):
        later = [sys.executable, '-c', "from pathlib import Path; Path('later.generated').touch()"]
        checks = [{'kind': 'test', 'argv': [sys.executable, '-c', 'import time; time.sleep(3)']},
                  {'kind': 'test', 'argv': later}]
        records = self.report(self.check_suite(checks, deadline_seconds=1), 2)['records']
        self.assertEqual(['timeout', 'suite_deadline'], [row['reason'] for row in records])
        self.assertFalse((self.repo / 'later.generated').exists())

    def test_check_suite_refuses_linking_native_desktop_coverage_to_a_command(self):
        checks = [{'kind': 'test', 'argv': [sys.executable, '-c', "raise SystemExit(99)"]}]
        native = {'id': 'chooser', 'behavior': 'Open a picker', 'surface': 'native-desktop',
                  'expected': 'The picker opens.', 'check': 1}
        result = self.check_suite(checks, coverage=[native])
        self.assertEqual(2, result.returncode)
        self.assertIn(b'invalid_behavior_coverage', result.stderr)
        self.assertEqual(b'', result.stdout)

    def test_check_suite_does_not_start_a_later_check_after_source_changed(self):
        mutate = [sys.executable, '-c', "from pathlib import Path; Path('both.txt').write_text('changed')"]
        later = [sys.executable, '-c', "from pathlib import Path; Path('later.generated').touch()"]
        records = self.report(self.check_suite([{'kind': 'test', 'argv': mutate},
                                                {'kind': 'lint', 'argv': later}]), 2)['records']
        self.assertEqual([('not_verified', 'checkout_changed'), ('blocked', 'suite_checkout_unavailable')],
                         [(record['verdict'], record['reason']) for record in records])
        self.assertFalse((self.repo / 'later.generated').exists())

    def test_check_suite_validates_all_commands_before_starting_any(self):
        first = [sys.executable, '-c', "from pathlib import Path; Path('started.generated').touch()"]
        result = self.check_suite([{'kind': 'test', 'argv': first}, {'kind': 'lint', 'argv': 'bad'}])
        self.assertEqual(2, result.returncode)
        self.assertIn(b'invalid_suite_check', result.stderr)
        self.assertEqual(b'', result.stdout)
        self.assertFalse((self.repo / 'started.generated').exists())

    def test_check_suite_plan_reports_exact_order_and_defaults_without_execution(self):
        marker = self.root / 'started marker.generated'
        first = [sys.executable, '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).touch()', str(marker)]
        second = [sys.executable, '-c', 'raise SystemExit(2)']
        checks = [{'kind': 'test', 'argv': first},
                  {'kind': 'lint', 'argv': second, 'timeout': 15, 'not_verified_exits': [2]}]
        result = self.check_suite(checks, '--plan', include_repo=False)
        self.assertEqual(self.report(result), {
            'schema': 'orchestra.check-suite-plan.v1', 'status': 'planned',
            'checks': [{'kind': 'test', 'argv': first, 'timeout': 120, 'not_verified_exits': []}, checks[1]],
        })
        self.assertEqual(b'', result.stderr)
        self.assertFalse(marker.exists())
        plan = self.root / 'plan.json'
        plan.write_bytes(result.stdout)
        self.assertNotEqual('previewed', project_workflow.evidence_preview(self.repo, plan, [])['status'])

    def test_check_suite_plan_refuses_a_malformed_later_check_without_partial_output(self):
        result = self.check_suite([{'kind': 'test', 'argv': [sys.executable]},
                                   {'kind': 'lint', 'argv': 'bad'}], '--plan')
        self.assertEqual(2, result.returncode)
        self.assertIn(b'invalid_suite_check', result.stderr)
        self.assertEqual(b'', result.stdout)

    def test_running_a_check_suite_still_requires_an_explicit_checkout(self):
        result = self.check_suite([{'kind': 'test', 'argv': [sys.executable]}], include_repo=False)
        self.assertEqual(2, result.returncode)
        self.assertIn(b'--repo is required to run checks', result.stderr)
        self.assertEqual(b'', result.stdout)

    def test_dirty_scope_counts_index_and_worktree_without_mutating_checkout(self):
        clean = self.report(self.scope())
        self.assertTrue(clean['complete'])
        self.assertEqual({'staged': 0, 'unstaged': 0, 'untracked': 0, 'conflicted': 0}, clean['counts'])
        for path in ('both.txt', 'staged.txt'):
            self.put(path, 'staged\n')
        self.git('add', '--', 'both.txt', 'staged.txt')
        self.git('mv', 'rename.txt', 'renamed café.txt')
        for path in ('both.txt', 'unstaged.txt', 'renamed café.txt'):
            self.put(path, 'worktree\n')
        (self.repo / 'removed.txt').unlink()
        self.put('nested/new.txt', 'untracked\n')
        self.put('private.generated', 'ignored\n')
        index = self.repo / '.git/index'
        before = index.read_bytes(), index.stat().st_mtime_ns, self.git('rev-parse', 'HEAD')
        report = self.report(self.scope(overrides={'GIT_INDEX_FILE': str(self.root / 'wrong-index')}))
        self.assertTrue(report['complete'])
        self.assertEqual({'staged': 3, 'unstaged': 4, 'untracked': 1, 'conflicted': 0}, report['counts'])
        self.assertEqual(0, report['omitted_rows'])
        rows = {row['path']: row for row in report['rows']}
        self.assertEqual({'path': 'renamed café.txt', 'index': 'R', 'worktree': 'M', 'original_path': 'rename.txt'},
                         rows['renamed café.txt'])
        self.assertEqual({'path': 'both.txt', 'index': 'M', 'worktree': 'M'}, rows['both.txt'])
        self.assertEqual({'path': 'removed.txt', 'index': '.', 'worktree': 'D'}, rows['removed.txt'])
        self.assertEqual({'path': 'nested/new.txt', 'untracked': True}, rows['nested/new.txt'])
        self.assertNotIn('private.generated', rows)
        text = self.scope(as_json=False)
        self.assertEqual(0, text.returncode, text.stderr)
        self.assertIn(b'3 staged, 4 unstaged, 1 untracked, 0 conflicts', text.stdout)
        self.assertIn(b'"rename.txt" -> "renamed caf\\u00e9.txt"', text.stdout)
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns, self.git('rev-parse', 'HEAD')))
        self.assertEqual(b'worktree\n', (self.repo / 'both.txt').read_bytes())

    def test_row_cap_preserves_exact_counts(self):
        for index in range(110):
            self.put(f'new/{index:03d}', '')
        result = self.report(self.scope())
        self.assertTrue(result['complete'])
        self.assertEqual(110, result['counts']['untracked'])
        self.assertEqual(100, len(result['rows']))
        self.assertEqual(10, result['omitted_rows'])

    def test_invalid_or_nested_locations_never_report_clean(self):
        nested = self.repo / 'nested'
        nested.mkdir()
        for path in (nested, self.root):
            with self.subTest(path=path.name):
                result = self.report(self.scope(path), 2)
                self.assertFalse(result['complete'])
                self.assertIsNone(result['counts'])
                self.assertNotIn(b'clean', self.scope(path, as_json=False).stdout.lower())

    def test_hidden_index_entries_and_external_filters_are_unverified(self):
        self.git('update-index', '--assume-unchanged', 'both.txt')
        result = self.report(self.scope(), 2)
        self.assertEqual(['hidden_index_entries'], result['reasons'])
        self.assertIsNone(result['counts'])
        self.git('update-index', '--no-assume-unchanged', 'both.txt')
        self.git('config', 'filter.marker.clean', 'not-an-orchestra-command')
        self.assertTrue(self.report(self.scope())['complete'], 'an unused driver must not block scope')
        self.put('.gitattributes', 'both.txt filter=marker\n')
        self.put('both.txt', 'worktree change\n')
        result = self.report(self.scope(), 2)
        self.assertEqual(['external_filters_configured'], result['reasons'])
        self.assertIsNone(result['counts'])

    def test_conflicts_are_reported_separately(self):
        # Replace the ordinary entry with stage 1/2/3 entries without running a merge driver.
        mode, oid, _ = self.git('ls-files', '--stage', '--', 'both.txt').split(maxsplit=2)
        entries = b'0 ' + b'0' * len(oid) + b'\tboth.txt\n'
        entries += b''.join(mode + b' ' + oid + b' ' + stage + b'\tboth.txt\n' for stage in (b'1', b'2', b'3'))
        subprocess.run(['git', 'update-index', '--index-info'], input=entries, env=self.env, cwd=self.repo, check=True,
                       capture_output=True, timeout=60)
        report = self.report(self.scope())
        self.assertEqual({'staged': 0, 'unstaged': 0, 'untracked': 0, 'conflicted': 1}, report['counts'])
        self.assertEqual([{'path': 'both.txt', 'index': 'U', 'worktree': 'U', 'conflicted': True}], report['rows'])

    def test_successful_git_status_with_a_warning_does_not_report_zero_changes(self):
        real_run = subprocess.run

        def warn_on_status(args, **kwargs):
            if 'status' in args:
                return subprocess.CompletedProcess(args, 0, b'', b'warning: could not open directory')
            return real_run(args, **kwargs)

        with patch.object(project_workflow.subprocess, 'run', side_effect=warn_on_status):
            result = project_workflow.collect_scope(self.repo)
        self.assertFalse(result['complete'])
        self.assertEqual(['git_warning'], result['reasons'])
        self.assertIsNone(result['counts'])

    def test_evidence_runs_the_explicit_check_at_root_without_exporting_output_or_environment(self):
        self.put('verify_fixture.py', '''import os, sys
from pathlib import Path
assert Path('both.txt').read_text() == 'both.txt baseline\\n'
assert sys.argv[1:] == ['--arg', 'literal; with spaces']
assert 'ORCHESTRA_TEST_PRIVATE' not in os.environ
print('fixture check output')
''')
        argv = [sys.executable, '-B', 'verify_fixture.py', '--arg', 'literal; with spaces']
        result = self.evidence('test', *argv, options=['--show-output'])
        report = self.report(result)
        self.assertIn(b'fixture check output', result.stderr)
        self.assertNotIn(b'fixture check output', result.stdout)
        self.assertNotIn(b'private-fixture', result.stdout + result.stderr)
        elapsed = report.pop('duration_ms')
        self.assertIs(type(elapsed), int)
        self.assertGreaterEqual(elapsed, 0)
        self.assertEqual({'schema': 'orchestra.check-evidence.v1', 'kind': 'test', 'argv': argv,
                          'verdict': 'pass', 'reason': 'command_succeeded', 'exit_code': 0,
                          'checkout_binding': None}, report)

    def test_evidence_distinguishes_a_failure_timeout_and_unavailable_check(self):
        self.put('failing.py', 'raise SystemExit(7)\n')
        self.put('slow.py', 'import time\ntime.sleep(5)\n')
        cases = [
            ('lint', [sys.executable, 'failing.py'], [], 1, 'fail', 'command_failed', 7),
            ('test', [sys.executable, 'failing.py'], ['--not-verified-exit', '7'], 2, 'not_verified', 'command_incomplete', 7),
            ('test', [sys.executable, 'slow.py'], ['--timeout', '1'], 2, 'not_verified', 'timeout', None),
            ('build', ['missing-orchestra-fixture-tool'], [], 2, 'blocked', 'executable_missing', None),
        ]
        for kind, argv, options, status, verdict, reason, exit_code in cases:
            with self.subTest(reason=reason):
                report = self.report(self.evidence(kind, *argv, options=options), status)
                self.assertEqual((kind, verdict, reason, exit_code),
                                 (report['kind'], report['verdict'], report['reason'], report['exit_code']))

    def test_evidence_does_not_execute_outside_the_exact_root(self):
        self.put('touch_fixture.py', "from pathlib import Path\nPath('unexpected.txt').touch()\n")
        nested = self.repo / 'nested'
        nested.mkdir()
        for target in (nested, self.root):
            report = self.report(self.evidence('build', sys.executable, str(self.repo / 'touch_fixture.py'), repo=target), 2)
            self.assertEqual(('blocked', 'not_worktree_root', None),
                             (report['verdict'], report['reason'], report['exit_code']))
            self.assertFalse((target / 'unexpected.txt').exists())

    def evidence_status(self, report, *, exit_code=0):
        record = self.root / 'record.json'
        record.write_text(json.dumps(report), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'evidence-status',
                                 '--repo', str(self.repo), '--record', str(record)], cwd=ROOT, env=self.env,
                                capture_output=True, timeout=60)
        return self.report(result, exit_code)

    def test_bound_evidence_detects_byte_changes_even_when_git_status_is_unchanged(self):
        self.put('verify_fixture.py', 'pass\n')
        self.put('both.txt', 'edited a\n')
        self.git('add', 'both.txt')
        self.put('both.txt', 'edited b\n')
        self.put('private.generated', 'not part of source scope\n')
        argv = [sys.executable, '-B', 'verify_fixture.py']
        original = self.report(self.evidence('test', *argv, options=['--bind-checkout']))
        binding = original['checkout_binding']
        self.assertEqual('matched_before_after', binding['status'])
        self.assertEqual(binding['before'], binding['after'])
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), binding['before']['head'])
        self.assertRegex(binding['before']['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual('matches', self.evidence_status(original)['status'])
        self.put('private.generated', 'ignored file changed\n')
        self.assertEqual('matches', self.evidence_status(original)['status'])
        self.put('visible.txt', 'untracked source\n')
        self.assertEqual('stale', self.evidence_status(original, exit_code=1)['status'])
        (self.repo / 'visible.txt').unlink()
        self.assertEqual('matches', self.evidence_status(original)['status'])
        previous_inventory = self.report(self.scope())
        self.put('both.txt', 'edited c\n')
        self.assertEqual(previous_inventory, self.report(self.scope()))
        self.assertEqual('stale', self.evidence_status(original, exit_code=1)['status'])
        self.put('both.txt', 'edited b\n')
        self.git('add', 'both.txt')
        self.put('both.txt', 'edited b\n')
        self.assertEqual('stale', self.evidence_status(original, exit_code=1)['status'], 'index bytes also matter')

    def test_evidence_status_compares_head_even_when_commit_changes_no_source_bytes(self):
        self.put('verify_fixture.py', 'pass\n')
        report = self.report(self.evidence('test', sys.executable, '-B', 'verify_fixture.py',
                                           options=['--bind-checkout']))
        self.git('commit', '--allow-empty', '-qm', 'different HEAD')
        status = self.evidence_status(report, exit_code=1)
        self.assertEqual('stale', status['status'])
        self.assertNotEqual(status['recorded']['head'], status['current']['head'])
        report['checkout_binding']['after']['sha256'] = 'a' * 64
        self.assertEqual('invalid_binding', self.evidence_status(report, exit_code=2)['reason'])

    def test_bound_evidence_preserves_check_failure_and_does_not_pass_a_changed_checkout(self):
        self.put('verify_fixture.py', '''import sys
from pathlib import Path
Path('both.txt').write_text('changed by check')
raise SystemExit(int(sys.argv[1]))
''')
        for code, verdict, status in ((0, 'not_verified', 2), (7, 'fail', 1)):
            with self.subTest(code=code):
                self.put('both.txt', 'before check\n')
                report = self.report(self.evidence('build', sys.executable, '-B', 'verify_fixture.py', str(code),
                                                   options=['--bind-checkout']), status)
                self.assertEqual((verdict, code, 'changed_during_check'),
                                 (report['verdict'], report['exit_code'], report['checkout_binding']['status']))
                self.assertEqual('unverified', self.evidence_status(report, exit_code=2)['status'])

    def test_binding_hidden_file_blocks_launch_and_unbound_record_cannot_be_current(self):
        self.put('verify_fixture.py', "from pathlib import Path\nPath('launched').touch()\n")
        argv = [sys.executable, '-B', 'verify_fixture.py']
        self.git('update-index', '--assume-unchanged', 'both.txt')
        blocked = self.report(self.evidence('lint', *argv, options=['--bind-checkout']), 2)
        self.assertEqual(('blocked', 'hidden_index_entries', 'unavailable'),
                         (blocked['verdict'], blocked['reason'], blocked['checkout_binding']['status']))
        self.assertFalse((self.repo / 'launched').exists())
        report = self.report(self.evidence('lint', *argv))
        self.assertEqual('unverified', self.evidence_status(report, exit_code=2)['status'])
        self.assertTrue((self.repo / 'launched').is_file())

    def preview(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'evidence-preview', *args],
                              cwd=ROOT, env=self.env, capture_output=True, timeout=60)

    def test_evidence_preview_separates_reported_results_from_the_checkout_comparison(self):
        self.put('check.py', 'import sys\nraise SystemExit(int(sys.argv[1]))\n')
        self.put('inert.py', "import sys\nfrom pathlib import Path\nPath(sys.argv[1]).touch()\n")
        invocation = [sys.executable, '-B', 'check.py']
        stale = self.report(self.evidence('test', *invocation, '0', options=['--bind-checkout']))
        self.put('both.txt', 'new revision\n')
        matching = self.report(self.evidence('build', *invocation, '7', 'private-argument',
                                            options=['--bind-checkout']), 1)
        unbound = self.report(self.evidence('lint', *invocation, '0'))
        marker = self.root / 'unexpected-execution'
        unbound['argv'] = [sys.executable, '-B', str(self.repo / 'inert.py'), str(marker)]
        bundle = self.root / 'bundle.json'
        bundle.write_text(json.dumps({'schema': 'orchestra.check-evidence-bundle.v1',
                                      'records': [stale, matching, unbound]}), encoding='utf-8')
        status = self.scope()
        result = self.preview('--bundle', str(bundle), '--repo', str(self.repo), '--json')
        self.assertNotIn(b'private-argument', result.stdout + result.stderr)
        report = self.report(result)
        self.assertEqual('orchestra.check-evidence-preview.v1', report['schema'])
        self.assertEqual([('test', 'pass', 'stale'), ('build', 'fail', 'matches'), ('lint', 'pass', 'unverified')],
                         [(row['kind'], row['reported_verdict'], row['checkout_status']) for row in report['records']])
        self.assertNotIn('verdict', report)
        self.assertFalse(marker.exists())
        self.assertEqual(status.stdout, self.scope().stdout)
        text = self.preview('--bundle', str(bundle))
        self.assertEqual(0, text.returncode, text.stderr)
        self.assertIn(b'Reported verdict: fail; checkout: not requested', text.stdout)
        self.assertIn(b'no workflow checks recorded', text.stdout)

    def test_evidence_preview_rejects_malformed_bundles_without_echoing_the_input(self):
        path = self.root / 'bundle.json'
        base = '{"schema":"orchestra.check-evidence-bundle.v1","records":%s}'
        cases = [
            ('{"schema":"private-input","schema":"orchestra.check-evidence-bundle.v1","records":[]}',
             'input_unreadable'),
            (base % '[]', 'invalid_bundle'),
            (base % '[{"path":"private-input"}]', 'invalid_record'),
            (base % ('[' + ','.join(['null'] * 33) + ']'), 'invalid_bundle'),
            (' ' * (256 * 1024 + 1), 'input_too_large'),
        ]
        for raw, reason in cases:
            with self.subTest(reason=reason):
                path.write_text(raw, encoding='utf-8')
                result = self.preview('--bundle', str(path), '--json')
                self.assertNotIn(b'private-input', result.stdout + result.stderr)
                report = self.report(result, 2)
                self.assertEqual(('unavailable', reason), (report['status'], report['reason']))
                self.assertEqual([], report['records'])

    def test_evidence_preview_accepts_saved_receipts_without_repackaging(self):
        self.put('check.py', 'pass\n')
        record = self.report(self.evidence('test', sys.executable, '-B', 'check.py'))
        paths = [self.root / f'{kind}.json' for kind in ('test', 'lint')]
        for path in paths:
            path.write_text(json.dumps({**record, 'kind': path.stem}), encoding='utf-8')
        report = self.report(self.preview('--record', str(paths[0]), '--record', str(paths[1]), '--json'))
        self.assertEqual(['test', 'lint'], [row['kind'] for row in report['records']])
        self.assertTrue(all(row['checkout_status'] == 'not_requested' for row in report['records']))
        paths[0].write_text(json.dumps({**record, 'exit_code': 7}), encoding='utf-8')
        invalid = self.report(self.preview('--record', str(paths[0]), '--json'), 2)
        self.assertEqual('invalid_record', invalid['reason'])

    def review(self, *args, repo=None):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'review',
                               '--repo', str(repo or self.repo), *args], cwd=ROOT, env=self.env,
                              capture_output=True, timeout=60)

    def test_review_keeps_reported_checks_changes_and_open_decisions_separate(self):
        self.put('check.py', 'import sys\nraise SystemExit(int(sys.argv[1]))\n')
        argv = [sys.executable, '-B', 'check.py']
        older = self.report(self.evidence('test', *argv, '0', options=['--bind-checkout']))
        self.put('staged.txt', 'change to stage\n')
        self.git('add', '--', 'staged.txt')
        self.put('unstaged.txt', 'work in progress\n')
        failure = self.report(self.evidence('build', *argv, '9', options=['--bind-checkout']), 1)
        marker = self.root / 'unexpected-execution'
        inert = self.root / 'inert.py'
        inert.write_text('import sys\nfrom pathlib import Path\nPath(sys.argv[1]).touch()\n', encoding='utf-8')
        failure['argv'] = [sys.executable, '-B', str(inert), str(marker), 'private-argument']
        first, second = self.root / 'old.json', self.root / 'failure.json'
        first.write_text(json.dumps(older), encoding='utf-8')
        second.write_text(json.dumps(failure), encoding='utf-8')
        before = self.scope().stdout
        decision = 'Review migration\nInjected heading'
        args = ('--record', str(first), '--record', str(second), '--decision', decision, '--decision', 'Keep rollback?')
        result = self.review(*args, '--json')
        worksheet = self.report(result)
        self.assertEqual('orchestra.review-worksheet.v1', worksheet['schema'])
        self.assertEqual('rendered', worksheet['status'])
        self.assertEqual({'staged': 1, 'unstaged': 1, 'untracked': 1, 'conflicted': 0}, worksheet['scope']['counts'])
        self.assertEqual([('pass', 'stale'), ('fail', 'matches')],
                         [(r['reported_verdict'], r['checkout_status']) for r in worksheet['checks']['records']])
        self.assertEqual([decision, 'Keep rollback?'], worksheet['open_decisions'])
        self.assertNotIn('verdict', worksheet)
        self.assertNotIn(b'private-argument', result.stdout + result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(before, self.scope().stdout)
        text = self.review(*args)
        self.assertEqual(0, text.returncode, text.stderr)
        self.assertIn(b'Review migration\\nInjected heading', text.stdout)

    def test_review_base_separates_committed_and_worktree_changes(self):
        base = self.git('rev-parse', 'HEAD').decode().strip()
        self.put('feature.txt', 'committed addition\n')
        self.git('rm', '--', 'removed.txt')
        self.git('add', '--', 'feature.txt')
        self.git('commit', '-qm', 'feature')
        head = self.git('rev-parse', 'HEAD').decode().strip()
        self.put('feature.txt', 'edited after commit\n')
        self.put('scratch.txt', 'not tracked\n')
        index = self.repo / '.git/index'
        before = index.read_bytes(), index.stat().st_mtime_ns

        report = self.report(self.review('--base', base, '--json'))
        self.assertEqual('orchestra.review-worksheet.v2', report['schema'])
        self.assertEqual({'complete': True, 'reason': None, 'base': base, 'head': head,
                          'counts': {'A': 1, 'D': 1, 'M': 0, 'T': 0}, 'omitted_rows': 0,
                          'rows': [{'status': 'A', 'path': 'feature.txt'}, {'status': 'D', 'path': 'removed.txt'}]},
                         report['committed_scope'])
        self.assertEqual([{'path': 'feature.txt', 'index': '.', 'worktree': 'M'},
                          {'path': 'scratch.txt', 'untracked': True}], report['scope']['rows'])
        text = self.review('--base', base).stdout
        self.assertIn(b'Committed changes:', text)
        self.assertIn(b'Uncommitted Git-visible changes:', text)
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))
        self.assertNotIn('committed_scope', self.report(self.review('--json')))

    def test_review_base_unavailable_preserves_local_inventory(self):
        root = self.git('rev-parse', 'HEAD').decode().strip()
        self.put('feature.txt', 'committed elsewhere\n')
        self.git('add', '--', 'feature.txt')
        self.git('commit', '-qm', 'other tip')
        other = self.git('rev-parse', 'HEAD').decode().strip()
        self.git('switch', '-q', '--detach', root)
        self.put('scratch.txt', 'not tracked\n')
        for base, reason in ((root[:8], 'invalid_base'), ('0' * len(root), 'base_unavailable'),
                             (other, 'base_not_ancestor')):
            with self.subTest(base=base):
                report = self.report(self.review('--base', base, '--json'), 2)
                self.assertEqual('incomplete', report['status'])
                self.assertEqual(reason, report['committed_scope']['reason'])
                self.assertIsNone(report['committed_scope']['counts'])
                self.assertTrue(report['scope']['complete'])
                self.assertEqual(1, report['scope']['counts']['untracked'])
                self.assertEqual('not_supplied', report['checks']['status'])

    def test_review_base_caps_rows_without_truncating_counts(self):
        base = self.git('rev-parse', 'HEAD').decode().strip()
        for index in range(104):
            self.put(f'features/{index:03d}.txt', '')
        self.git('add', '--', 'features')
        self.git('commit', '-qm', 'batch of features')
        committed = self.report(self.review('--base', base, '--json'))['committed_scope']
        self.assertEqual({'A': 104, 'D': 0, 'M': 0, 'T': 0}, committed['counts'])
        self.assertEqual(100, len(committed['rows']))
        self.assertEqual(4, committed['omitted_rows'])

    def test_review_reports_missing_inputs_and_incomplete_inventory_separately(self):
        text = self.review()
        self.assertEqual(0, text.returncode, text.stderr)
        self.assertIn(b'No receipts supplied.', text.stdout)
        self.assertIn(b'No open decisions supplied.', text.stdout)
        partial = self.report(self.review('--record', str(self.root / 'missing.json'), '--json'), 2)
        self.assertEqual(('incomplete', 'input_unavailable'), (partial['status'], partial['checks']['reason']))
        self.assertTrue(partial['scope']['complete'])
        partial = self.report(self.review('--json', repo=self.root), 2)
        self.assertIsNone(partial['scope']['counts'])
        self.assertEqual('not_supplied', partial['checks']['status'])


class PlaybookChooserTests(unittest.TestCase):
    def choose(self, *args, json_output=True, code=0):
        env = {**os.environ, 'PATH': ''}
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'choose', *args,
                                 *(['--json'] if json_output else [])], cwd=ROOT, env=env,
                                capture_output=True, timeout=60)
        self.assertEqual(code, result.returncode, (result.stdout + result.stderr).decode(errors='replace'))
        self.assertEqual(b'', result.stderr)
        return json.loads(result.stdout) if json_output else result.stdout.decode()

    def test_chooser_lists_the_catalog_and_resolves_every_documented_choice(self):
        available = self.choose()
        self.assertEqual('orchestra.playbook-choice.v1', available['schema'])
        self.assertEqual('listed', available['status'])
        self.assertIsNone(available['selection'])
        self.assertEqual(catalog(), [{key: choice[key] for key in ('id', 'title', 'checks')}
                                     for choice in available['choices']])
        inputs = {'investigate': 'investigate a question', 'feature': 'add a feature', 'bugfix': 'fix a defect',
                  'refactor': 'refactor without changing behavior', 'ship': 'prepare a release',
                  'artifact': 'review a deliverable'}
        for entry in catalog():
            for task in (entry['id'], inputs[entry['id']]):
                with self.subTest(task=task):
                    selected = self.choose('--task', task)
                    self.assertEqual(('recommended', 'matched_intent', []),
                                     (selected['status'], selected['reason'], selected['choices']))
                    self.assertEqual(entry, {key: selected['selection'][key] for key in entry})

    def test_chooser_normalizes_case_and_spacing_and_explains_limits(self):
        result = self.choose('--task', '  FIX  a\tDEFECT ', json_output=False)
        self.assertIn('Recommended: Bugfix (bugfix)', result)
        self.assertIn('regression_test_added', result)
        self.assertIn('No checks ran and no workflow run was created.', result)

    def test_chooser_does_not_guess_or_repeat_unrecognized_input(self):
        for task in ('feature and ship', 'private arbitrary prompt', ''):
            with self.subTest(task=task):
                report = self.choose('--task', task, code=2)
                self.assertEqual('needs_choice', report['status'])
                self.assertIsNone(report['selection'])
                self.assertEqual([entry['id'] for entry in catalog()], [entry['id'] for entry in report['choices']])
        text = self.choose('--task', 'private arbitrary prompt', json_output=False, code=2)
        self.assertNotIn('private arbitrary prompt', text)
        self.assertIn('Choose one primary outcome', text)


class LocalWorkflowExampleTests(unittest.TestCase):
    def test_both_examples_rehearse_red_green_and_preview_current_evidence(self):
        for name in ('feature', 'bugfix'):
            with self.subTest(example=name):
                result = subprocess.run([sys.executable, '-B', 'examples/local_workflow.py', name],
                                        cwd=ROOT, capture_output=True, timeout=60)
                output = result.stdout.decode()
                self.assertEqual(0, result.returncode, output + result.stderr.decode(errors='replace'))
                self.assertIn(f'Recommended: {name.title()} ({name})', output)
                self.assertIn('Red: expected assertion failed', output)
                self.assertIn('Green: same check passed', output)
                self.assertIn('Reported verdict: fail; checkout: stale', output)
                self.assertIn('Reported verdict: pass; checkout: matches', output)
                self.assertIn('no workflow checks recorded', output)
