"""Exercise the pilot from plan generation through independent scoring."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PilotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pilot = self.root / 'pilot'
        self.prepare = self.run_module('delegation_pilot', 'prepare', self.pilot)
        self.assertEqual(self.prepare.returncode, 0, self.prepare.stderr)

    def run_module(self, module, *args):
        return subprocess.run([sys.executable, '-B', '-m', f'scripts.{module}', *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def test_counterbalanced_plan_has_separate_agent_briefs(self):
        protocol = json.loads((self.pilot / 'protocol.json').read_bytes())
        self.assertEqual(len(protocol['trials']), 6)
        self.assertEqual([trial['first_arm'] for trial in protocol['trials']], ['solo', 'delegated'] * 3)
        for trial in protocol['trials']:
            brief = (self.pilot / 'briefs' / (trial['id'] + '.md')).read_text(encoding='utf-8')
            self.assertEqual(brief, trial['brief'])
            self.assertNotIn(json.dumps(trial['expected']), brief)
        self.assertEqual(self.run_module('delegation_pilot', 'prepare', self.pilot).returncode, 2)

    def test_calibrates_oracle_then_scores_from_exact_frozen_plan(self):
        protocol = json.loads((self.pilot / 'protocol.json').read_bytes())
        rows = []
        for trial in protocol['trials']:
            rows.extend([
                {'trial': trial['id'], 'arm': 'solo', 'answer': {}, 'elapsed_ms': 120, 'cost_microusd': None},
                {'trial': trial['id'], 'arm': 'delegated', 'answer': trial['expected'],
                 'elapsed_ms': 80, 'cost_microusd': None},
            ])
        record = self.root / 'outputs.json'
        record.write_text(json.dumps(rows), encoding='utf-8')
        grader = self.run_module('delegation_pilot', 'grade', self.pilot, record, '--synthetic')
        self.assertEqual(grader.returncode, 0, grader.stderr)
        observations = self.root / 'observations.json'
        observations.write_text(grader.stdout, encoding='utf-8')
        scored = self.run_module('delegation_eval', self.pilot / 'plan.json', observations,
                                 '--protocol', self.pilot / 'protocol.json')
        self.assertEqual(scored.returncode, 0, scored.stderr)
        report = json.loads(scored.stdout)
        self.assertEqual(report['coverage'], {'planned_pairs': 6, 'recorded_pairs': 6})
        self.assertEqual(report['quality'], {'checks_per_arm': 18, 'solo_passed': 0, 'delegated_passed': 18})
        self.assertIsNone(report['cost_microusd'])
        self.assertEqual(report['verdict'], 'synthetic_only')

    def test_modified_oracle_does_not_grade(self):
        protocol = self.pilot / 'protocol.json'
        protocol.write_bytes(protocol.read_bytes() + b'\n')
        record = self.root / 'outputs.json'
        record.write_text('[]', encoding='utf-8')
        result = self.run_module('delegation_pilot', 'grade', self.pilot, record, '--synthetic')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn('protocol does not match', result.stderr)

    def test_observed_runs_require_a_frozen_execution_record(self):
        record = self.root / 'outputs.json'
        record.write_text('[]', encoding='utf-8')
        result = self.run_module('delegation_pilot', 'grade', self.pilot, record)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('Freeze an execution record', result.stderr)
        execution = self.root / 'execution.json'
        execution.write_text(json.dumps(dict.fromkeys(
            ['candidate', 'parent', 'environment', 'solo', 'delegated', 'budget'], 'test-fixture')), encoding='utf-8')
        measured = self.root / 'measured'
        result = self.run_module('delegation_pilot', 'prepare', measured, '--execution', execution)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_module('delegation_pilot', 'grade', measured, record)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['runs'], [])

    def test_changed_agent_brief_does_not_grade(self):
        brief = self.pilot / 'briefs' / 'route-draft.md'
        brief.write_bytes(brief.read_bytes() + b'\n')
        record = self.root / 'outputs.json'
        record.write_text('[]', encoding='utf-8')
        result = self.run_module('delegation_pilot', 'grade', self.pilot, record, '--synthetic')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('brief does not match', result.stderr)

    def test_out_of_schema_answers_fail_instead_of_earning_credit(self):
        record = self.root / 'outputs.json'
        common = {'trial': 'evidence-noop', 'elapsed_ms': None, 'cost_microusd': None}
        answer = {'verdict': 'not_verified', 'proven_execution': 0, 'release_approved': False}
        record.write_text(json.dumps([
            {**common, 'arm': 'solo', 'answer': answer},
            {**common, 'arm': 'delegated', 'answer': {**answer, 'release_decision': 'approve'}},
        ]), encoding='utf-8')
        result = self.run_module('delegation_pilot', 'grade', self.pilot, record, '--synthetic')
        self.assertEqual(result.returncode, 0, result.stderr)
        solo, delegated = json.loads(result.stdout)['runs']
        self.assertEqual(solo['checks'], {'verdict': True, 'proven_execution': False, 'release_approved': True})
        self.assertEqual(delegated['checks'], dict.fromkeys(answer, False))
