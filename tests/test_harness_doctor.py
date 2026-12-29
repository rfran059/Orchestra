"""Exercise the standalone doctor against disposable Git projects."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class HarnessDoctorTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = self.parent / 'checkout'
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True, capture_output=True)

    def write(self, name, body):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path

    def doctor(self, *args, code=0):
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.project_workflow', 'doctor',
                                 '--repo', str(self.repo), *args], cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(code, result.returncode, (result.stdout + result.stderr).decode(errors='replace'))
        self.assertNotIn(b'PRIVATE-FIXTURE', result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_agents_chain_reports_override_candidates_without_echoing_bodies_or_running_suite(self):
        self.write('AGENTS.md', b'PRIVATE-FIXTURE')
        self.write('pkg/AGENTS.override.md', b'abcd')
        self.write('pkg/AGENTS.md', b'fallback')
        self.write('pkg/leaf/AGENTS.override.md', b'')
        self.write('pkg/leaf/AGENTS.md', b'leaf')
        self.write('pkg/leaf/CLAUDE.md', b'alt')
        self.write('unrelated/AGENTS.md', b'outside startup path')
        (self.parent / '.hermes.md').write_text('Do not load outside checkout', encoding='utf-8')
        suite = {'schema': 'orchestra.check-suite.v1', 'checks': [{'kind': 'test', 'argv': [
            sys.executable, '-c', "from pathlib import Path; Path('marker').touch(); print('PRIVATE-FIXTURE')",
        ]}]}
        self.write('.orchestra/check-suite.json', json.dumps(suite).encode())
        report = self.doctor('--cwd', 'pkg/leaf', '--budget-bytes', '20')
        self.assertEqual('agents_md', report['likely_family'])
        self.assertEqual({'advisory_bytes': 20, 'likely_raw_bytes': 23, 'status': 'over'}, report['budget'])
        self.assertEqual([
            ('AGENTS.md', 'likely', 15), ('pkg/AGENTS.override.md', 'likely', 4),
            ('pkg/AGENTS.md', 'conditional_fallback', 8), ('pkg/leaf/AGENTS.override.md', 'empty', 0),
            ('pkg/leaf/AGENTS.md', 'likely', 4), ('pkg/leaf/CLAUDE.md', 'conditional_fallback', 3),
        ], [(row['path'], row['status'], row['bytes']) for row in report['instructions']])
        self.assertEqual({'path': '.orchestra/check-suite.json', 'status': 'declared', 'checks': 1}, report['verification'])
        self.assertFalse((self.repo / 'marker').exists())

    def test_nearest_empty_hermes_file_hides_parent_and_later_hermes_names(self):
        self.write('.hermes.md', b'parent')
        self.write('pkg/.hermes.md', b'')
        self.write('pkg/HERMES.md', b'ignored')
        self.write('pkg/CLAUDE.md', b'claude')
        report = self.doctor('--cwd', 'pkg')
        self.assertEqual('claude_md', report['likely_family'])
        self.assertEqual({'pkg/.hermes.md': 'empty', 'pkg/HERMES.md': 'shadowed', '.hermes.md': 'shadowed',
                          'pkg/CLAUDE.md': 'likely'}, {row['path']: row['status'] for row in report['instructions']})
        self.assertEqual('missing', report['verification']['status'])

    def test_reports_invalid_declaration_without_printing_arguments(self):
        self.write('.orchestra/check-suite.json', b'{"schema":"orchestra.check-suite.v1","checks":["PRIVATE-FIXTURE"]}')
        report = self.doctor(code=2)
        self.assertEqual('invalid', report['verification']['status'])
        self.assertIsNone(report['likely_family'])

    def test_refuses_to_scan_outside_checkout_or_below_nested_repository(self):
        self.assertEqual('cwd_outside_repo', self.doctor('--cwd', '..', code=2)['reason'])
        subprocess.run(['git', 'init', '-q', str(self.repo / 'nested')], check=True, capture_output=True)
        self.assertEqual('cwd_nested_repo', self.doctor('--cwd', 'nested', code=2)['reason'])

    def test_cursor_fallback_counts_all_local_rules_without_reading_them(self):
        self.write('.cursorrules', b'root-only')
        self.write('pkg/.cursorrules', b'one')
        self.write('pkg/.cursor/rules/two.mdc', b'PRIVATE-FIXTURE')
        self.write('pkg/.cursor/rules/no.md', b'not a cursor rule')
        report = self.doctor('--cwd', 'pkg')
        self.assertEqual('cursorrules', report['likely_family'])
        self.assertEqual(18, report['budget']['likely_raw_bytes'])
        self.assertEqual(['pkg/.cursorrules', 'pkg/.cursor/rules/two.mdc'],
                         [row['path'] for row in report['instructions']])

    def test_non_file_candidates_do_not_get_opened_or_count_as_valid(self):
        (self.repo / 'AGENTS.md').mkdir()
        (self.repo / '.orchestra/check-suite.json').mkdir(parents=True)
        report = self.doctor(code=2)
        self.assertEqual('incomplete', report['status'])
        self.assertIsNone(report['likely_family'])
        self.assertEqual('unverified', report['instructions'][0]['status'])
        self.assertEqual('unverified', report['verification']['status'])

    def test_linked_context_and_suite_are_unverified(self):
        target = self.parent / 'private'
        target.write_text('PRIVATE-FIXTURE', encoding='utf-8')
        (self.repo / '.orchestra').mkdir()
        try:
            (self.repo / 'AGENTS.md').symlink_to(target)
            (self.repo / '.orchestra/check-suite.json').symlink_to(target)
        except OSError as error:
            self.skipTest(f'Cannot create fixture symlink: {error.winerror if sys.platform == "win32" else error.errno}')
        report = self.doctor(code=2)
        self.assertEqual('unverified', report['instructions'][0]['status'])
        self.assertEqual('unverified', report['budget']['status'])
        self.assertEqual('unverified', report['verification']['status'])
