"""Subprocess tests for the checkout-only regression proof."""
from hashlib import sha256
import json
from pathlib import Path
import py_compile
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


HARNESS = Path(__file__).resolve().parents[1]
BASELINE = b'def normalize(value):\n    return value\n'
CANDIDATE = b'def normalize(value):\n    return value.strip()\n'
TEST = b'''import unittest
from trim import normalize

class TrimTest(unittest.TestCase):
    def test_padded(self):
        assert normalize(' name ') == 'name', 'trim-padded-text'
'''
MESSAGE = 'trim-padded-text'


class RegressionProofTests(unittest.TestCase):
    def git(self, repo, *args):
        return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.STDOUT).decode().strip()

    def create_fixture(self, repo, baseline=BASELINE, test=TEST):
        self.git(repo, 'init', '-q')
        self.git(repo, 'config', 'user.email', 'fixture@example.invalid')
        self.git(repo, 'config', 'user.name', 'Fixture')
        self.git(repo, 'config', 'core.autocrlf', 'false')
        (repo / 'trim.py').write_bytes(baseline)
        self.git(repo, 'add', '--', 'trim.py')
        self.git(repo, 'commit', '-qm', 'baseline trim')
        commit = self.git(repo, 'rev-parse', 'HEAD')
        (repo / 'trim.py').write_bytes(CANDIDATE)
        (repo / 'test_trim.py').write_bytes(test)
        self.git(repo, 'add', '--', 'test_trim.py')
        return commit

    def proof(self, repo, base, **overrides):
        options = {'repo': str(repo), 'base': base, 'test-file': 'test_trim.py', 'implementation': 'trim.py',
                   'test-id': 'test_trim.TrimTest.test_padded', 'expected-assertion': MESSAGE}
        options.update(overrides)
        args = [part for name, value in options.items() for part in (f'--{name}', value)]
        run = subprocess.run([sys.executable, '-B', '-m', 'scripts.prove_test', *args],
                             cwd=HARNESS, capture_output=True, timeout=45, check=False)
        self.assertTrue(run.stdout, run.stderr.decode(errors='replace'))
        return run.returncode, json.loads(run.stdout)

    def test_proves_regression_with_unchanged_test_and_source_index(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo)
            names = ('trim.py', 'test_trim.py', '.git/index')
            before = [(repo / name).read_bytes() for name in names]
            status, record = self.proof(repo, base)
            self.assertEqual([(repo / name).read_bytes() for name in names], before)
            self.assertEqual(status, 0, record)
            self.assertEqual(record['schema'], 'orchestra.regression-proof.v1')
            self.assertEqual(record['status'], 'verified')
            self.assertEqual(record['base'], base)
            self.assertEqual(record['checkout']['before'], record['checkout']['after'])
            self.assertEqual(record['checkout']['before']['head'], base)
            phases = record['phases']
            self.assertEqual([row['outcome'] for row in phases], ['pass', 'expected_assertion', 'pass'])
            self.assertEqual([row['test_sha256'] for row in phases], [sha256(TEST).hexdigest()] * 3)
            self.assertEqual([row['implementation_sha256'] for row in phases],
                             [sha256(data).hexdigest() for data in (CANDIDATE, BASELINE, CANDIDATE)])

    def test_refuses_always_passing_wrong_assertion_and_import_error(self):
        for name, old_bytes, test in (
            ('always pass', BASELINE, TEST.replace(b"normalize(' name ') == 'name'", b'True')),
            ('wrong assertion', BASELINE, TEST.replace(MESSAGE.encode(), b'wrong assertion')),
            ('import error', b'from absent_trim_fixture import normalize\n', TEST),
        ):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                repo = Path(tmp)
                base = self.create_fixture(repo, old_bytes, test)
                status, record = self.proof(repo, base)
                self.assertEqual(status, 2, record)
                self.assertEqual(record['status'], 'not_verified')
                self.assertNotIn('expected_assertion', [row['outcome'] for row in record['phases']])

    def test_refuses_wrong_test_path_and_invalid_base(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo)
            (repo / 'different_test.py').write_bytes(TEST)
            for chosen_base, override, reason in (
                (base[:12], {}, 'invalid_base'),
                (base, {'test-file': 'different_test.py'}, 'test_not_observed'),
            ):
                with self.subTest(reason=reason):
                    status, record = self.proof(repo, chosen_base, **override)
                    self.assertEqual(status, 2, record)
                    self.assertEqual(record['status'], 'not_verified')
                    self.assertEqual(record['reason'], reason)

    def test_refuses_identical_baseline(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo, CANDIDATE)
            status, record = self.proof(repo, base)
            self.assertEqual(status, 2, record)
            self.assertEqual(record['status'], 'not_verified')
            self.assertEqual(record['reason'], 'unchanged_implementation')

    def test_refuses_an_assertion_in_setup_instead_of_the_selected_method(self):
        test = TEST.replace(b'def test_padded(self):', b'def setUp(self):') + b'    def test_padded(self):\n        pass\n'
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo, test=test)
            status, record = self.proof(repo, base)
            self.assertEqual(status, 2, record)
            self.assertEqual(record['reason'], 'regression_not_proven')
            self.assertNotIn('expected_assertion', [row['outcome'] for row in record['phases']])

    def test_refuses_an_assertion_caused_by_the_phase_directory_name(self):
        cwd_test = TEST.replace(b'from trim import normalize', b'from pathlib import Path').replace(
            b"normalize(' name ') == 'name'", b"Path.cwd().name != 'baseline'")
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo, test=cwd_test)
            status, record = self.proof(repo, base)
            self.assertEqual(status, 2, record)
            self.assertEqual([row['outcome'] for row in record['phases']], ['pass'] * 3)

    def test_refuses_git_visible_stale_test_bytecode(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo)
            test = repo / 'test_trim.py'
            cache = py_compile.compile(str(test), doraise=True,
                                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            self.git(repo, 'add', '--force', '--', str(Path(cache).relative_to(repo)))
            test.write_bytes(TEST.replace(b"normalize(' name ') == 'name'", b'True'))
            status, record = self.proof(repo, base)
            self.assertEqual(status, 2, record)
            self.assertEqual(record['reason'], 'compiled_python_in_checkout')
            self.assertEqual(record['phases'], [])

    def test_reports_checkout_drift_even_when_all_three_phases_match(self):
        from scripts import prove_test

        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            base = self.create_fixture(repo)
            original_run_phase = prove_test.run_phase

            def change_checkout_after_start(*args):
                result = original_run_phase(*args)
                if result['phase'] == 'candidate_before':
                    (repo / 'trim.py').write_bytes(b'# unrelated concurrent edit\n' + CANDIDATE)
                return result

            options = SimpleNamespace(repo=repo, base=base, test_file='test_trim.py', implementation='trim.py',
                                      test_id='test_trim.TrimTest.test_padded', expected_assertion=MESSAGE)
            with patch.object(prove_test, 'run_phase', side_effect=change_checkout_after_start):
                record = prove_test.collect_proof(options)
            self.assertEqual([row['outcome'] for row in record['phases']], ['pass', 'expected_assertion', 'pass'])
            self.assertEqual(record['reason'], 'checkout_changed')
            self.assertEqual(record['status'], 'not_verified')


if __name__ == '__main__':
    unittest.main()
