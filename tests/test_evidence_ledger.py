"""Exercise the append-only evidence ledger planner without touching the ledger."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER = 'id\tkind\tsummary\tevidence\tresult\tactor\n'


def plan(**overrides):
    base = {
        'schema': 'orchestra.evidence-ledger-plan.v1',
        'entries': [{
            'id': 2,
            'kind': 'check',
            'summary': 'Exact candidate receipt matches',
            'evidence': 'evidence/receipt.json',
            'result': 'pass',
            'actor': 'operator',
        }],
    }
    base.update(overrides)
    return base


class EvidenceLedgerTests(unittest.TestCase):
    def fixture(self, payload, ledger=None):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-ledger-')
        self.addCleanup(temp.cleanup)
        plan_path = Path(temp.name) / 'plan.json'
        plan_path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding='utf-8')
        command = [sys.executable, '-B', '-m', 'scripts.evidence_ledger', '--plan', str(plan_path)]
        if ledger is not None:
            ledger_path = Path(temp.name) / 'ledger.tsv'
            ledger_path.write_text(ledger, encoding='utf-8')
            command += ['--ledger', str(ledger_path)]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        return result, temp.name

    def test_renders_rows_without_modifying_an_existing_ledger(self):
        ledger = HEADER + '1\tdecision\tKeep the map editable\tdocs/prior-art.md\tpass\towner\n'
        result, temp_dir = self.fixture(plan(), ledger)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            '2\tcheck\tExact candidate receipt matches\tevidence/receipt.json\tpass\toperator\n',
            result.stdout,
        )
        self.assertEqual(ledger, (Path(temp_dir) / 'ledger.tsv').read_text(encoding='utf-8'))

    def test_neutralizes_spreadsheet_formula_prefixes(self):
        data = plan()
        data['entries'] = [
            {'id': 2, 'kind': 'claim', 'summary': '=HYPERLINK("http://x")',
             'evidence': '+SUM(1,2)', 'result': 'observed', 'actor': '@team'},
            {'id': 3, 'kind': 'gap', 'summary': '-danger', 'evidence': 'plain',
             'result': 'pending', 'actor': 'owner'},
        ]
        result, _ = self.fixture(data)
        self.assertEqual(0, result.returncode, result.stderr)
        rows = [line.split('\t') for line in result.stdout.strip().split('\n')]
        self.assertEqual(["'=HYPERLINK(\"http://x\")", "'+SUM(1,2)", "'@team"],
                         [rows[0][2], rows[0][3], rows[0][5]])
        self.assertEqual("'-danger", rows[1][2])
        self.assertEqual('plain', rows[1][3])

    def test_requires_ascending_ids_after_existing_ledger(self):
        ledger = HEADER + '4\tartifact\tExisting\tevidence/x\tobserved\towner\n'
        result, _ = self.fixture(plan(), ledger)
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)

    def test_rejects_malformed_or_unsafe_input(self):
        base = plan()
        bad_entries = [
            {**base['entries'][0], 'id': 0},
            {**base['entries'][0], 'id': True},
            {**base['entries'][0], 'kind': 'note'},
            {**base['entries'][0], 'result': 'maybe'},
            {**base['entries'][0], 'summary': ''},
            {**base['entries'][0], 'summary': ' leading'},
            {**base['entries'][0], 'summary': 'two\tcells'},
            {**base['entries'][0], 'summary': 'line\nbreak'},
            {**base['entries'][0], 'extra': 'x'},
        ]
        cases = [
            {**base, 'schema': 'wrong'},
            {**base, 'entries': []},
            {**base, 'entries': [base['entries'][0], base['entries'][0]]},
            {**base, 'entries': [base['entries'][0], {**base['entries'][0], 'id': 1}]},
            '{"schema": "orchestra.evidence-ledger-plan.v1", "schema": "orchestra.evidence-ledger-plan.v1"}',
            'not json',
        ] + [{**base, 'entries': [entry]} for entry in bad_entries]
        for payload in cases:
            with self.subTest(payload=payload):
                result, _ = self.fixture(payload)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn('not verified', result.stderr)

    def test_rejects_a_malformed_existing_ledger(self):
        for ledger, reason in [
            ('id\tkind\n', 'invalid'),
            (HEADER + 'x\tclaim\tx\tx\tpass\towner\n', 'invalid'),
            (HEADER + '2\tclaim\tx\tx\tpass\towner\n1\tclaim\tx\tx\tpass\towner\n', 'invalid'),
            ('id\tkind\tsummary\tevidence\tresult\tactor\textra\n', 'invalid'),
            (HEADER + '1\tclaim\tx\tx\tpass\towner', 'not_newline_terminated'),
        ]:
            with self.subTest(ledger=ledger):
                result, _ = self.fixture(plan(), ledger)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
                self.assertIn('not verified', result.stderr)
                if reason == 'not_newline_terminated':
                    self.assertIn('newline', result.stderr)


if __name__ == '__main__':
    unittest.main()
