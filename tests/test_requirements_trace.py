"""Exercise the offline requirement-to-test-and-source trace report."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TraceFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-trace-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.spec = self.dir / 'requirements.md'
        self.tests = self.dir / 'tests'
        self.source = self.dir / 'src'
        self.tests.mkdir()
        self.source.mkdir()

    def run_cli(self, *extra):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.requirements_trace',
                               '--spec', str(self.spec), '--test', str(self.tests),
                               '--source', str(self.source), *extra],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def write(self, path, text):
        path.write_text(text, encoding='utf-8')


class RequirementTraceTests(TraceFixture):
    def test_reports_pass_when_every_requirement_has_test_and_source_reference(self):
        self.write(self.spec, '- R-001: Queue refresh is read-only\n- R-002: Decisions keep rationale\n')
        self.write(self.tests / 'test_queue.py', 'def test_queue():  # R-001\n    pass\n')
        self.write(self.source / 'queue.py', '# R-001\n# R-002\ndef queue(): pass\n')
        self.write(self.tests / 'test_decisions.py', '# R-002\n')
        result = self.run_cli()
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.requirement-trace.v1', report['schema'])
        self.assertEqual('pass', report['status'])
        self.assertEqual([], report['orphans'])
        self.assertEqual(['R-001', 'R-002'], [row['id'] for row in report['requirements']])
        self.assertEqual([], report['requirements'][0]['flags'])

    def test_reports_missing_test_missing_code_and_orphans(self):
        self.write(self.spec, 'R-001: Has no test\nR-002: Has no source\n')
        self.write(self.source / 'a.py', 'R-001\nR-999\n')
        self.write(self.tests / 'test_a.py', 'R-002 R-999\n')
        result = self.run_cli()
        self.assertEqual(1, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('fail', report['status'])
        self.assertEqual([['no-test'], ['no-code']], [row['flags'] for row in report['requirements']])
        self.assertEqual([{'id': 'R-999', 'tests': [str(self.tests / 'test_a.py')],
                           'sources': [str(self.source / 'a.py')]}], report['orphans'])

    def test_rejects_duplicate_ids_and_unavailable_roots(self):
        self.write(self.spec, 'R-001: One\nR-001: Duplicate\n')
        self.assertEqual(2, self.run_cli().returncode)
        self.write(self.spec, 'R-001: One\n')
        self.tests.rmdir()
        result = self.run_cli()
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)


class ExplicitRequirementTraceTests(TraceFixture):
    def report(self, status):
        result = self.run_cli('--explicit')
        self.assertEqual(status, result.returncode, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def test_explicit_links_are_indexed_both_ways_without_executing_files(self):
        self.write(self.spec, 'R-001: Queue refresh\nR-002: Decision rationale\n'
                   'trace-link: R-001 CTRL-read\ntrace-link: R-002 CTRL-read\n'
                   'trace-link: R-001 CTRL-test\n')
        source = self.source / 'queue.py'
        test = self.tests / 'test_queue.py'
        self.write(source, 'raise RuntimeError("must not execute")\n# trace-control: CTRL-read\n')
        self.write(test, '# trace-control: CTRL-test\n')
        report = self.report(0)
        self.assertEqual('fail', report['mention_status'])
        self.assertEqual('pass', report['status'])
        self.assertEqual([], report['explicit']['issues'])
        self.assertEqual([
            {'id': 'R-001', 'controls': ['CTRL-read', 'CTRL-test'], 'exemption': None},
            {'id': 'R-002', 'controls': ['CTRL-read'], 'exemption': None},
        ], report['explicit']['requirements'])
        self.assertEqual([
            {'id': 'CTRL-read', 'requirements': ['R-001', 'R-002'], 'exemption': None,
             'locations': [{'path': str(source), 'line': 2}]},
            {'id': 'CTRL-test', 'requirements': ['R-001'], 'exemption': None,
             'locations': [{'path': str(test), 'line': 1}]},
        ], report['explicit']['controls'])
        self.assertIn('must not execute', source.read_text(encoding='utf-8'))

    def test_deleted_controls_and_unknown_requirements_leave_dangling_links(self):
        self.write(self.spec, 'R-001: Queue refresh\ntrace-link: R-001 CTRL-read\n'
                   'trace-link: R-999 CTRL-present\n')
        existing = self.source / 'queue.py'
        self.write(existing, '# trace-control: CTRL-present\n')
        # Plain mentions must not satisfy explicit coverage or recreate a deleted control.
        self.write(self.tests / 'test_queue.py', '# R-001 CTRL-read\n')
        issues = self.report(1)['explicit']['issues']
        self.assertCountEqual([
            {'code': 'dangling-link', 'requirement': 'R-001', 'control': 'CTRL-read',
             'missing': ['control']},
            {'code': 'dangling-link', 'requirement': 'R-999', 'control': 'CTRL-present',
             'missing': ['requirement']},
            {'code': 'unlinked-requirement', 'id': 'R-001'},
            {'code': 'unlinked-control', 'id': 'CTRL-present'},
        ], issues)

    def test_duplicate_control_markers_report_both_locations(self):
        self.write(self.spec, 'R-001: Queue refresh\ntrace-link: R-001 CTRL-read\n')
        control = self.source / 'queue.py'
        self.write(control, '# trace-control: CTRL-read\n# trace-control: CTRL-read\n')
        explicit = self.report(1)['explicit']
        self.assertEqual([{'code': 'duplicate-control', 'id': 'CTRL-read'}], explicit['issues'])
        self.assertEqual([{'path': str(control), 'line': line} for line in (1, 2)],
                         explicit['controls'][0]['locations'])

    def test_overlapping_roots_do_not_duplicate_a_control_marker(self):
        self.write(self.spec, 'R-001: Queue refresh\ntrace-link: R-001 CTRL-read\n')
        control = self.source / 'queue.py'
        self.write(control, '# trace-control: CTRL-read\n')
        result = self.run_cli('--explicit', '--source', str(control), '--test', str(control))
        self.assertEqual(0, result.returncode, result.stderr or result.stdout)
        self.assertEqual([{'path': str(control), 'line': 1}],
                         json.loads(result.stdout)['explicit']['controls'][0]['locations'])

    def test_exemptions_with_reasons_cover_unlinked_nodes_in_either_direction(self):
        self.write(self.spec, 'R-001: Manual check\ntrace-exempt: R-001 | Operator checklist\n'
                   'trace-exempt: CTRL-decorative | No requirement governs layout\n')
        self.write(self.source / 'layout.js', '// trace-control: CTRL-decorative\n')
        explicit = self.report(0)['explicit']
        self.assertEqual('Operator checklist', explicit['requirements'][0]['exemption'])
        self.assertEqual('No requirement governs layout', explicit['controls'][0]['exemption'])
        self.assertEqual([], explicit['issues'])

    def test_exemptions_cannot_hide_dangling_links_or_survive_linking_or_deletion(self):
        self.write(self.spec, 'R-001: Queue refresh\nR-002: Manual check\n'
                   'trace-link: R-001 CTRL-read\ntrace-link: R-002 CTRL-gone\n'
                   'trace-exempt: R-001 | Old reason\ntrace-exempt: R-002 | Operator checklist\n'
                   'trace-exempt: CTRL-gone | Old reason\n')
        self.write(self.source / 'queue.py', '# trace-control: CTRL-read\n')
        self.assertCountEqual([
            {'code': 'dangling-link', 'requirement': 'R-002', 'control': 'CTRL-gone',
             'missing': ['control']},
            {'code': 'linked-exemption', 'id': 'R-001'},
            {'code': 'dangling-exemption', 'id': 'CTRL-gone'},
        ], self.report(1)['explicit']['issues'])

    def test_duplicate_links_fail_without_duplicating_the_edge(self):
        self.write(self.spec, 'R-001: Queue refresh\ntrace-link: R-001 CTRL-read\n'
                   'trace-link: R-001 CTRL-read\n')
        self.write(self.source / 'queue.py', '# trace-control: CTRL-read\n')
        explicit = self.report(1)['explicit']
        self.assertEqual([{'code': 'duplicate-link', 'requirement': 'R-001', 'control': 'CTRL-read'}],
                         explicit['issues'])
        self.assertEqual(['CTRL-read'], explicit['requirements'][0]['controls'])

    def test_malformed_explicit_declarations_are_not_verified(self):
        for spec, control, diagnostic in [
            ('trace-exempt: R-001 |  ', 'CTRL-read', 'invalid_trace_spec'),
            ('trace-exempt: R-001 | One\ntrace-exempt: R-001 | Two', 'CTRL-read', 'invalid_trace_spec'),
            ('trace-link: R-001 CTRL-read extra', 'CTRL-read', 'invalid_trace_spec'),
            ('trace-link: R-001 CTRL-read', 'CTRL-read extra', 'invalid_trace_control'),
        ]:
            with self.subTest(spec=spec, control=control):
                self.write(self.spec, f'R-001: Queue refresh\n{spec}\n')
                self.write(self.source / 'queue.py', f'# trace-control: {control}\n')
                result = self.run_cli('--explicit')
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn(f'not verified: {diagnostic}', result.stderr)

    def test_legacy_report_ignores_unrequested_explicit_declarations(self):
        self.write(self.spec, 'R-001: Queue refresh\ntrace-link: broken\n')
        self.write(self.source / 'queue.py', '# R-001\n# trace-control: malformed extra\n')
        self.write(self.tests / 'test_queue.py', '# R-001\n')
        result = self.run_cli()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({'schema', 'status', 'requirements', 'orphans'}, set(json.loads(result.stdout)))


if __name__ == '__main__':
    unittest.main()
