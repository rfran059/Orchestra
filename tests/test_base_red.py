"""Exercise the offline attribution CLI against disposable real Git histories."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
OBSERVATION = 'orchestra.failure-observation.v1'


class BaseRedTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / 'repo'
        self.repo.mkdir()
        self.base_file = Path(tmp.name) / 'base.json'
        self.head_file = Path(tmp.name) / 'head.json'
        self.git('init', '-q')
        self.write('src/logic.py', 'original\n')
        self.write('notes.txt', 'before\n')
        self.base = self.commit('base')
        self.write('notes.txt', 'after\n')
        self.head = self.commit('unrelated change')

    def git(self, *args):
        return subprocess.check_output(
            ['git', '-C', str(self.repo), *args], stderr=subprocess.STDOUT, timeout=60,
        ).decode().strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def commit(self, message):
        self.git('add', '--all')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=.git/no-hooks',
                 'commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def observation(self, pin, **overrides):
        return {'schema': OBSERVATION, 'commit': pin, 'check_id': 'python-unit',
                'outcome': 'failed', 'complete': True, 'failure_id': 'suite.test_logic',
                'signature': 'AssertionError: expected true', 'source_paths': ['src/logic.py'],
                **overrides}

    def observe(self, *, base=None, head=None):
        for path, data, commit in ((self.base_file, base, self.base), (self.head_file, head, self.head)):
            if data is None:
                data = self.observation(commit)
            path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())

    def compare(self, *, base_pin=None, head_pin=None, repo=None):
        run = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.base_red', '--repo', str(repo or self.repo),
             '--base', self.base if base_pin is None else base_pin,
             '--head', self.head if head_pin is None else head_pin,
             '--check', 'python-unit', '--base-observation', str(self.base_file),
             '--head-observation', str(self.head_file)],
            cwd=ROOT, capture_output=True, timeout=60, check=False,
        )
        self.assertTrue(run.stdout, run.stderr.decode(errors='replace'))
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode, 1, report)
        self.assertEqual(report['schema'], 'orchestra.base-red.v1')
        return report

    def test_matches_named_red_with_unrelated_committed_change_and_ignores_dirty_files(self):
        self.observe()
        self.write('src/logic.py', 'dirty only\n')
        before = (self.git('rev-parse', 'HEAD'), (self.repo / '.git/index').read_bytes())
        report = self.compare()
        after = (self.git('rev-parse', 'HEAD'), (self.repo / '.git/index').read_bytes())
        self.assertEqual(report['attribution'], 'pre-existing')
        self.assertEqual(report['head_outcome'], 'failed')
        self.assertEqual(report['failure_id'], 'suite.test_logic')
        self.assertEqual(before, after)
        self.assertEqual((self.repo / 'src/logic.py').read_text(), 'dirty only\n')

    def assert_unattributed(self, reason, **pins):
        report = self.compare(**pins)
        self.assertEqual(report['attribution'], 'unattributed')
        self.assertEqual(report['reason'], reason)
        return report

    def test_committed_touch_is_not_hidden_by_revert(self):
        self.write('src/logic.py', 'committed touch\n')
        self.commit('touch')
        self.write('src/logic.py', 'original\n')
        self.head = self.commit('revert touch')
        self.observe()
        self.assertEqual(self.git('diff', '--name-only', self.base, self.head), 'notes.txt')
        self.assert_unattributed('implicated_path_touched')

    def test_committed_deletion_is_a_touch(self):
        (self.repo / 'src/logic.py').unlink()
        self.head = self.commit('delete implicated path')
        self.observe()
        self.assert_unattributed('implicated_path_touched')

    def test_merge_resolution_relative_to_second_parent_counts_as_touch(self):
        self.git('branch', 'side', self.base)
        first_parent = self.head
        self.git('checkout', '-q', 'side')
        self.write('src/logic.py', 'side edit\n')
        other_parent = self.commit('touch on side branch')
        self.git('checkout', '--detach', '-q', first_parent)
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 '-c', 'commit.gpgsign=false', 'merge', '-q', '-s', 'ours', other_parent)
        self.head = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.git('diff', '--name-only', self.base, self.head), 'notes.txt')
        self.observe()
        self.assert_unattributed('implicated_path_touched')

    def test_different_signature_or_failure_name_is_not_pre_existing(self):
        for changed in ({'signature': 'AssertionError: expected true '}, {'failure_id': 'suite.other'}):
            with self.subTest(changed=changed):
                self.observe(base=self.observation(self.base, **changed))
                report = self.assert_unattributed('failure_mismatch')
                self.assertEqual(report['head_outcome'], 'failed')

    def test_unavailable_incomplete_and_unnamed_observations_fail_closed(self):
        for field, value, suffix in (
            ('outcome', 'unavailable', 'failure_not_complete'),
            ('complete', False, 'failure_not_complete'),
            ('complete', 1, 'failure_not_complete'),
            ('failure_id', '  ', 'failure_unnamed_or_unsigned'),
            ('signature', '', 'failure_unnamed_or_unsigned'),
            ('source_paths', [], 'source_paths_invalid'),
            ('source_paths', ['../src/logic.py'], 'source_paths_invalid'),
            ('source_paths', ['src/logic.py'] * 33, 'source_paths_invalid'),
            ('check_id', 'other-check', 'observation_identity_mismatch'),
            ('commit', self.base, 'observation_identity_mismatch'),
        ):
            with self.subTest(field=field, value=value):
                self.observe(head=self.observation(self.head, **{field: value}))
                report = self.assert_unattributed(f'head_{suffix}')
                self.assertEqual(report['head_outcome'], 'unknown')
        self.observe()
        self.base_file.unlink()
        report = self.assert_unattributed('base_observation_unavailable')
        self.assertEqual(report['head_outcome'], 'failed')

    def test_malformed_duplicate_and_oversized_observation_rejected(self):
        for raw, reason in (
            (b'not json', 'base_observation_invalid'),
            (b'{"complete":false,"complete":true}', 'base_observation_invalid'),
            (b' ' * (64 * 1024 + 1), 'base_observation_too_large'),
        ):
            with self.subTest(reason=reason):
                self.observe(base=raw)
                self.assert_unattributed(reason)

    def test_pin_is_exact_available_commit_and_ancestor(self):
        self.observe()
        self.assert_unattributed('invalid_commit_pins', base_pin='HEAD~1')
        self.assert_unattributed('invalid_commit_pins', base_pin=self.base[:12])
        self.assert_unattributed('invalid_commit_pins', head_pin=self.base)
        nonexistent = '0' * len(self.base)
        self.observe(base=self.observation(nonexistent))
        self.assert_unattributed('commit_unavailable', base_pin=nonexistent)
        self.git('checkout', '--detach', '-q', self.base)
        self.write('side.txt', 'not an ancestor\n')
        other = self.commit('separate branch')
        self.observe(base=self.observation(other))
        self.assert_unattributed('base_not_ancestor', base_pin=other)

    def test_missing_implicated_path_fails_closed(self):
        self.observe(base=self.observation(self.base, source_paths=['src/missing.py']))
        self.assert_unattributed('implicated_path_unavailable')

    def test_touch_checks_paths_relative_to_checkout_root(self):
        self.write('src/logic.py', 'changed\n')
        self.head = self.commit('touch from nested cwd')
        self.observe()
        self.assert_unattributed('implicated_path_touched', repo=self.repo / 'src')

    def test_replacement_objects_do_not_hide_committed_touches(self):
        untouched = self.head
        self.write('src/logic.py', 'changed\n')
        self.head = self.commit('touch under replacement')
        self.git('replace', self.head, untouched)
        self.assertEqual(self.git('diff', '--name-only', self.base, self.head), 'notes.txt')
        self.observe()
        self.assert_unattributed('implicated_path_touched')

    def test_shallow_history_is_not_complete_evidence(self):
        (self.repo / '.git/shallow').write_text(self.head + '\n', encoding='ascii')
        self.assertEqual(self.git('rev-parse', '--is-shallow-repository'), 'true')
        self.observe()
        self.assert_unattributed('incomplete_git_history')

    def test_sha256_pins_must_not_be_abbreviated_to_sha1_length(self):
        self.repo = self.repo.parent / 'sha256'
        self.repo.mkdir()
        self.git('init', '-q', '--object-format=sha256')
        self.write('src/logic.py', 'original\n')
        self.base = self.commit('sha256 base')
        self.write('notes.txt', 'unrelated\n')
        self.head = self.commit('sha256 head')
        self.observe()
        self.assertEqual(self.compare()['attribution'], 'pre-existing')
        shortened = self.base[:40]
        self.observe(base=self.observation(shortened))
        self.assert_unattributed('invalid_commit_pins', base_pin=shortened)

    def test_uses_both_observations_implicated_paths_literally(self):
        self.write('src/[a].py', 'original\n')
        self.write('src/a.py', 'original\n')
        self.base = self.commit('add filenames')
        self.write('src/a.py', 'unrelated despite glob\n')
        self.head = self.commit('change a.py')
        source_paths = ['src/[a].py']
        self.observe(base=self.observation(self.base, source_paths=source_paths))
        self.assertEqual(self.compare()['attribution'], 'pre-existing')
        self.write('src/[a].py', 'committed touch\n')
        self.head = self.commit('change literal path')
        self.observe(base=self.observation(self.base, source_paths=source_paths))
        self.assert_unattributed('implicated_path_touched')
