"""Exercise the offline human/judge agreement calibration helper."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'judge-calibration.json'
INPUT_SCHEMA = 'orchestra.judge-calibration.v1'
REPORT_SCHEMA = 'orchestra.judge-calibration-report.v1'
MAX_CASES = 512
MAX_INPUT_BYTES = 64 * 1024


def case(identifier, expected, observed, category=None):
    record = {'id': identifier, 'expected': expected, 'observed': observed}
    if category is not None:
        record['category'] = category
    return record


def plan(cases):
    return {'schema': INPUT_SCHEMA, 'cases': cases}


# Hand-calibrated 12-case matrix:
#   expected pass   -> observed pass 3, rework 1, stop 0
#   expected rework -> observed pass 1, rework 3, stop 0
#   expected stop   -> observed pass 0, rework 1, stop 3
# Agreement 9/12 = 0.75; chance agreement 48/144 = 1/3; kappa 0.625.
MATRIX = [
    case('c-01', 'pass', 'pass', 'format'),
    case('c-02', 'pass', 'pass', 'format'),
    case('c-03', 'pass', 'rework', 'format'),
    case('c-04', 'rework', 'rework', 'policy'),
    case('c-05', 'rework', 'rework', 'policy'),
    case('c-06', 'rework', 'pass', 'policy'),
    case('c-07', 'stop', 'stop', 'safety'),
    case('c-08', 'stop', 'stop', 'safety'),
    case('c-09', 'stop', 'stop', 'safety'),
    case('c-10', 'pass', 'pass', 'policy'),
    case('c-11', 'rework', 'rework', 'safety'),
    case('c-12', 'stop', 'rework', 'safety'),
]


class JudgeCalibrationFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-judge-calibration-')
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.input_path = self.directory / 'input.json'

    def run_cli(self, payload, *, path=None):
        target = self.input_path if path is None else path
        if payload is not None:
            target.write_text(payload if isinstance(payload, str) else json.dumps(payload),
                              encoding='utf-8')
        return subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.judge_calibration', '--input', str(target)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )

    def refused(self, payload, reason=None):
        result = self.run_cli(payload)
        self.assertEqual(2, result.returncode, result.stderr or result.stdout)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)
        if reason is not None:
            self.assertIn(reason, result.stderr)
        return result


class JudgeCalibrationReportTests(JudgeCalibrationFixture):
    def test_hand_calibrated_matrix_reports_exact_counts_confusion_and_kappa(self):
        result = self.run_cli(plan(MATRIX))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(REPORT_SCHEMA, report['schema'])
        self.assertEqual(['pass', 'rework', 'stop'], report['labels'])
        self.assertEqual(12, report['case_count'])
        self.assertEqual({'count': 9, 'rate': 0.75}, report['agreement'])
        self.assertEqual([
            {'expected': 'pass', 'observed': {'pass': 3, 'rework': 1, 'stop': 0}},
            {'expected': 'rework', 'observed': {'pass': 1, 'rework': 3, 'stop': 0}},
            {'expected': 'stop', 'observed': {'pass': 0, 'rework': 1, 'stop': 3}},
        ], report['confusion_table'])
        self.assertEqual({'value': 0.625, 'reason': None}, report['kappa'])
        self.assertEqual(['c-03', 'c-06', 'c-12'], report['disagreement_case_ids'])
        self.assertEqual([0.467695, 0.911058], report['wilson_95_interval'])
        self.assertEqual(
            {'expected': {'pass': 4, 'rework': 4, 'stop': 4},
             'observed': {'pass': 4, 'rework': 5, 'stop': 3}},
            report['cohort']['label_counts'])
        self.assertEqual(
            [{'category': 'format', 'case_count': 3, 'agreement_count': 2, 'agreement_rate': 0.666667},
             {'category': 'policy', 'case_count': 4, 'agreement_count': 3, 'agreement_rate': 0.75},
             {'category': 'safety', 'case_count': 5, 'agreement_count': 4, 'agreement_rate': 0.8}],
            report['category_agreement'])
        self.assertEqual(0, report['uncategorized_case_count'])
        self.assertEqual('descriptive_only', report['interpretation'])
        self.assertEqual('none', report['authorization'])
        self.assertEqual('none', report['gate'])
        self.assertIsNone(report['pass_threshold'])
        self.assertTrue(report['limitations'])
        self.assertNotIn('passed', report)
        self.assertNotIn('certified', report)
        self.assertTrue(report['cohort']['small_cohort'])
        self.assertTrue(report['cohort']['rare_label'])
        self.assertFalse(report['cohort']['unbalanced_labels'])
        self.assertTrue(report['cohort']['kappa_defined'])
        self.assertIn('small_cohort', report['cohort']['flags'])
        self.assertIn('rare_label', report['cohort']['flags'])
        self.assertNotIn('kappa_undefined', report['cohort']['flags'])

    def test_disagreement_only_cohort_reports_negative_kappa_and_sorted_ids(self):
        cases = [
            case('z-3', 'pass', 'stop'),
            case('a-1', 'rework', 'pass'),
            case('m-2', 'stop', 'rework'),
        ]
        result = self.run_cli(plan(cases))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual({'count': 0, 'rate': 0.0}, report['agreement'])
        self.assertEqual({'value': -0.5, 'reason': None}, report['kappa'])
        self.assertEqual(['a-1', 'm-2', 'z-3'], report['disagreement_case_ids'])
        low, high = report['wilson_95_interval']
        self.assertEqual(0.0, low)
        self.assertGreater(high, 0.0)
        self.assertLess(high, 1.0)
        self.assertTrue(report['cohort']['kappa_defined'])
        # Evenly spread labels are not unbalanced, but the cohort is small/rare.
        self.assertFalse(report['cohort']['unbalanced_labels'])
        self.assertTrue(report['cohort']['small_cohort'])
        self.assertTrue(report['cohort']['rare_label'])

    def test_all_same_label_cohort_keeps_undefined_kappa_visible(self):
        cases = [case('same-1', 'pass', 'pass'), case('same-2', 'pass', 'pass')]
        result = self.run_cli(plan(cases))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual({'count': 2, 'rate': 1.0}, report['agreement'])
        self.assertEqual({'value': None, 'reason': 'zero_denominator'}, report['kappa'])
        self.assertEqual([], report['disagreement_case_ids'])
        self.assertFalse(report['cohort']['kappa_defined'])
        self.assertIn('kappa_undefined', report['cohort']['flags'])
        self.assertIn('small_cohort', report['cohort']['flags'])
        self.assertIn('unbalanced_labels', report['cohort']['flags'])
        low, high = report['wilson_95_interval']
        self.assertLessEqual(low, 1.0)
        self.assertEqual(1.0, high)
        self.assertTrue(report['limitations'])

    def test_single_disagreement_case_has_zero_kappa_and_wilson_interval(self):
        result = self.run_cli(plan([case('only', 'pass', 'stop')]))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(1, report['case_count'])
        self.assertEqual({'count': 0, 'rate': 0.0}, report['agreement'])
        self.assertEqual({'value': 0.0, 'reason': None}, report['kappa'])
        self.assertEqual(['only'], report['disagreement_case_ids'])
        low, high = report['wilson_95_interval']
        self.assertEqual(0.0, low)
        self.assertAlmostEqual(0.793458, high, places=4)
        self.assertEqual({'expected': ['rework', 'stop'], 'observed': ['pass', 'rework']},
                         report['cohort']['missing_labels'])
        self.assertIn('small_cohort', report['cohort']['flags'])
        self.assertIn('missing_labels', report['cohort']['flags'])

    def test_small_unbalanced_and_missing_label_cohorts_stay_descriptive(self):
        large = [case(f'p-{index:02d}', 'pass', 'pass')
                 for index in range(20)]
        large += [case(f'r-{index:02d}', 'rework', 'rework') for index in range(10)]
        large.append(case('s-01', 'stop', 'stop'))
        result = self.run_cli(plan(large))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(31, report['case_count'])
        self.assertEqual({'value': 1.0, 'reason': None}, report['kappa'])
        self.assertFalse(report['cohort']['small_cohort'])
        self.assertTrue(report['cohort']['unbalanced_labels'])
        self.assertTrue(report['cohort']['rare_label'])
        self.assertTrue(report['cohort']['kappa_defined'])
        self.assertIn('unbalanced_labels', report['cohort']['flags'])
        self.assertIn('rare_label', report['cohort']['flags'])
        self.assertNotIn('small_cohort', report['cohort']['flags'])
        self.assertEqual({'expected': [], 'observed': []}, report['cohort']['missing_labels'])

        small = [
            case('p-01', 'pass', 'pass'),
            case('p-02', 'pass', 'pass'),
            case('r-01', 'rework', 'rework'),
            case('r-02', 'rework', 'rework'),
        ]
        result = self.run_cli(plan(small))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual({'expected': ['stop'], 'observed': ['stop']},
                         report['cohort']['missing_labels'])
        self.assertTrue(report['cohort']['small_cohort'])
        self.assertIn('missing_labels', report['cohort']['flags'])
        self.assertIn('small_cohort', report['cohort']['flags'])
        # 0.5 majority share is not "above 50%" and is not flagged.
        self.assertFalse(report['cohort']['unbalanced_labels'])
        self.assertEqual('none', report['authorization'])
        self.assertEqual('none', report['gate'])
        self.assertIsNone(report['pass_threshold'])

    def test_categories_are_optional_and_uncategorized_cases_are_counted(self):
        cases = [
            case('a-1', 'pass', 'pass', 'format'),
            case('a-2', 'pass', 'rework', 'format'),
            case('b-1', 'stop', 'stop'),
            case('b-2', 'rework', 'rework'),
        ]
        result = self.run_cli(plan(cases))
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(2, report['uncategorized_case_count'])
        self.assertEqual(
            [{'category': 'format', 'case_count': 2, 'agreement_count': 1, 'agreement_rate': 0.5}],
            report['category_agreement'])
        self.assertEqual(['a-2'], report['disagreement_case_ids'])

    def test_example_cli_output_is_deterministic_and_matches_expected_matrix(self):
        command = [sys.executable, '-B', '-m', 'scripts.judge_calibration',
                   '--input', str(EXAMPLE)]
        first = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        second = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        report = json.loads(first.stdout)
        self.assertEqual(REPORT_SCHEMA, report['schema'])
        self.assertEqual(12, report['case_count'])
        self.assertEqual({'count': 9, 'rate': 0.75}, report['agreement'])
        self.assertEqual({'value': 0.625, 'reason': None}, report['kappa'])
        self.assertEqual(['c-03', 'c-06', 'c-12'], report['disagreement_case_ids'])
        self.assertEqual('none', report['authorization'])
        self.assertEqual('none', report['gate'])


class JudgeCalibrationRefusalTests(JudgeCalibrationFixture):
    def test_rejects_malformed_json_envelopes_schema_and_bounds(self):
        base = plan(MATRIX[:2])
        bad = [
            ('not json', 'input_unreadable'),
            ('"just a string"', 'invalid_plan'),
            ({'schema': INPUT_SCHEMA, 'cases': 'not a list'}, 'invalid_cases'),
            ({'schema': INPUT_SCHEMA, 'cases': []}, 'invalid_cases'),
            ({**base, 'schema': 'wrong'}, 'invalid_schema'),
            ({k: v for k, v in base.items() if k != 'cases'}, 'invalid_plan'),
            ({k: v for k, v in base.items() if k != 'schema'}, 'invalid_plan'),
            ({**base, 'extra': 'x'}, 'invalid_plan'),
        ]
        for payload, reason in bad:
            with self.subTest(payload=payload):
                self.refused(payload, reason)

    def test_rejects_duplicate_json_keys_and_nonfinite_constants(self):
        duplicate = ('{"schema": "orchestra.judge-calibration.v1", '
                     '"schema": "orchestra.judge-calibration.v1", "cases": []}')
        nan_cases = ('{"schema": "orchestra.judge-calibration.v1", '
                     '"cases": [{"id": "a", "expected": NaN, "observed": "pass"}]}')
        for raw in (duplicate, nan_cases):
            with self.subTest(raw=raw):
                self.refused(raw, 'input_unreadable')

    def test_rejects_oversized_missing_and_directory_inputs(self):
        oversized = self.directory / 'oversized.json'
        oversized.write_bytes(b' ' * (MAX_INPUT_BYTES + 1))
        result = self.run_cli(None, path=oversized)
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified: input_too_large', result.stderr)

        missing = self.directory / 'missing.json'
        result = self.run_cli(None, path=missing)
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified: input_unavailable', result.stderr)

        result = self.run_cli(None, path=self.directory)
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified: input_unavailable', result.stderr)

    def test_rejects_more_than_the_record_limit(self):
        many = [case(f'case-{index:04d}', 'pass', 'pass') for index in range(MAX_CASES + 1)]
        self.refused(plan(many), 'invalid_cases')

    def test_rejects_duplicate_ids_malformed_records_and_invalid_categories(self):
        base = case('case-1', 'pass', 'pass')
        bad = [
            ([case('case-1', 'pass', 'pass'), case('case-1', 'rework', 'rework')], 'duplicate_case_id'),
            (['not a record'], 'invalid_case'),
            ([{k: v for k, v in base.items() if k != 'id'}], 'invalid_case'),
            ([{k: v for k, v in base.items() if k != 'expected'}], 'invalid_case'),
            ([{k: v for k, v in base.items() if k != 'observed'}], 'invalid_case'),
            ([{**base, 'extra': 'x'}], 'invalid_case'),
            ([case('', 'pass', 'pass')], 'invalid_case_id'),
            ([case('has space', 'pass', 'pass')], 'invalid_case_id'),
            ([case('../escape', 'pass', 'pass')], 'invalid_case_id'),
            ([case('slash/id', 'pass', 'pass')], 'invalid_case_id'),
            ([case('x' * 65, 'pass', 'pass')], 'invalid_case_id'),
            ([case('line\nbreak', 'pass', 'pass')], 'invalid_case_id'),
            ([case(7, 'pass', 'pass')], 'invalid_case_id'),
            ([case('case-1', 'approved', 'pass')], 'unsupported_label'),
            ([case('case-1', 'PASS', 'pass')], 'unsupported_label'),
            ([case('case-1', 'pass', 'maybe')], 'unsupported_label'),
            ([case('case-1', None, 'pass')], 'unsupported_label'),
            ([case('case-1', 'pass', 3)], 'unsupported_label'),
            ([case('case-1', 'pass', 'pass', '')], 'invalid_category'),
            ([case('case-1', 'pass', 'pass', 'has space')], 'invalid_category'),
            ([case('case-1', 'pass', 'pass', 'bad\ncategory')], 'invalid_category'),
            ([case('case-1', 'pass', 'pass', 'x' * 33)], 'invalid_category'),
            ([case('case-1', 'pass', 'pass', 5)], 'invalid_category'),
        ]
        for cases, reason in bad:
            with self.subTest(cases=cases[:1], reason=reason):
                self.refused(plan(cases), reason)

    def test_rejects_missing_or_repeated_input_arguments(self):
        self.input_path.write_text(json.dumps(plan(MATRIX[:1])), encoding='utf-8')
        command = [sys.executable, '-B', '-m', 'scripts.judge_calibration']
        missing = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(2, missing.returncode)
        self.assertEqual('', missing.stdout)
        self.assertIn('not verified', missing.stderr)
        repeated = subprocess.run(
            [*command, '--input', str(self.input_path), '--input', str(self.input_path)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(2, repeated.returncode)
        self.assertEqual('', repeated.stdout)
        self.assertIn('not verified', repeated.stderr)

    def test_invalid_input_does_not_create_or_modify_sibling_files(self):
        self.input_path.write_text('{}', encoding='utf-8')
        before = sorted(path.name for path in self.directory.iterdir())
        self.assertEqual(['input.json'], before)
        self.refused(plan([case('case-1', 'nope', 'pass')]), 'unsupported_label')
        after = sorted(path.name for path in self.directory.iterdir())
        self.assertEqual(before, after)


if __name__ == '__main__':
    unittest.main()
