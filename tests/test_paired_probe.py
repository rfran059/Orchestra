"""Exercise the alternating paired local performance probe."""
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]

RATIONALE = 'Compare two tiny local fixture commands for the harness itself.'
LIMITER = 'Test fixture CPU loop and explicit sleep; not a product workload.'
TUNING = 'Vary only the fixture sleep or work count; do not infer product gains.'

FIXTURE = r'''
import argparse
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument('--arm', required=True)
parser.add_argument('--count', type=int, default=8)
parser.add_argument('--sleep', type=float, default=0.0)
parser.add_argument('--mode', default='ok')
parser.add_argument('--token', default='WORK')
parser.add_argument('--label', default='')
parser.add_argument('--log', default='')
args = parser.parse_args()

total = 0
for index in range(args.count):
    total = (total + index * index) % 1000003
previous = 0
if args.log:
    try:
        with open(args.log, encoding='utf-8') as stream:
            previous = sum(1 for _ in stream)
    except FileNotFoundError:
        pass
if args.mode == 'exit-second' and args.arm == 'b' and previous >= 2:
    print('progress ' + args.arm, flush=True)
    raise SystemExit(3)
if args.log:
    with open(args.log, 'a', encoding='utf-8') as stream:
        stream.write(args.arm + '|' + args.label + '\n')

if args.mode == 'slow':
    time.sleep(2.0)
time.sleep(args.sleep)

if args.mode == 'exit':
    print('progress ' + args.arm, flush=True)
    print(f'{args.token}={args.count}', flush=True)
    raise SystemExit(3)

if args.mode == 'flood':
    sys.stdout.write('RAW_SENTINEL_DATA ' * 500)
    sys.stdout.flush()

if args.mode == 'missing':
    print('progress only', flush=True)
elif args.mode == 'mismatch':
    print(f'{args.token}={args.count + 1}', flush=True)
elif args.mode == 'duplicate':
    print(f'{args.token}={args.count}', flush=True)
    print(f'{args.token}={args.count}', flush=True)
else:
    print('progress ' + args.arm, flush=True)
    print(f'{args.token}={args.count}', flush=True)
'''


class PairedProbeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-paired-probe-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.fixture = self.dir / 'fixture.py'
        self.fixture.write_text(FIXTURE, encoding='utf-8')
        self.log = self.dir / 'calls.log'

    def reset_log(self):
        if self.log.exists():
            self.log.unlink()

    def fixture_argv(self, arm, *extra):
        return [sys.executable, '-B', str(self.fixture), '--arm', arm,
                '--count', '8', '--log', str(self.log), *extra]

    def make_argv(self, a_cmd=None, b_cmd=None, *, pairs='5', timeout='10',
                  cap='512', token='WORK', count='8', rationale=RATIONALE,
                  limiter=LIMITER, tuning=TUNING, workdir=None,
                  include_guidance=True):
        a_cmd = self.fixture_argv('a') if a_cmd is None else a_cmd
        b_cmd = self.fixture_argv('b') if b_cmd is None else b_cmd
        argv = [sys.executable, '-B', '-m', 'scripts.paired_probe',
                '--pairs', str(pairs), '--timeout', str(timeout),
                '--max-stdout-bytes', str(cap), '--work-token', str(token),
                '--work-count', str(count)]
        if include_guidance:
            argv += ['--rationale', rationale, '--limiter', limiter, '--tuning', tuning]
        argv += ['--workdir', str(self.dir if workdir is None else workdir),
                 '--arm-a', *a_cmd, '--arm-b', *b_cmd]
        return argv

    def run_cli(self, argv, timeout=60):
        return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout)

    def report(self, result):
        return json.loads(result.stdout)

    def log_arms(self):
        return [line.split('|', 1)[0] for line in self.log.read_text(encoding='utf-8').splitlines()]

    def test_measured_report_alternates_ab_ba_and_reports_paired_differences(self):
        self.reset_log()
        a_cmd = self.fixture_argv('a', '--sleep', '0.01')
        b_cmd = self.fixture_argv('b', '--sleep', '0.06')
        result = self.run_cli(self.make_argv(a_cmd, b_cmd, pairs='5', timeout='10', cap='512'))
        self.assertEqual(0, result.returncode, result.stderr)
        report = self.report(result)

        self.assertEqual('orchestra.paired-probe.v1', report['schema'])
        self.assertEqual('measured', report['status'])
        self.assertIsNone(report['reason'])
        self.assertFalse(report['comparison_suppressed'])
        self.assertIsNone(report['failure'])
        self.assertEqual(5, report['pairs_requested'])
        self.assertEqual(5, report['pairs_completed'])
        self.assertEqual(10.0, report['timeout_seconds'])
        self.assertEqual(512, report['max_stdout_bytes'])
        self.assertEqual({'token': 'WORK', 'count': 8}, report['expected_work'])
        self.assertEqual({'source': 'caller', 'rationale': RATIONALE, 'limiter': LIMITER,
                          'tuning': TUNING}, report['workload_guidance'])
        self.assertEqual(a_cmd, report['arms']['a']['command'])
        self.assertEqual(b_cmd, report['arms']['b']['command'])
        self.assertEqual(['AB', 'BA', 'AB', 'BA', 'AB'], report['order_sequence'])
        self.assertEqual(['AB', 'BA', 'AB', 'BA', 'AB'], [pair['order'] for pair in report['pairs']])
        self.assertEqual(['a', 'b', 'b', 'a', 'a', 'b', 'b', 'a', 'a', 'b'], self.log_arms())

        for arm in ('a', 'b'):
            summary = report['arms'][arm]
            samples = summary['samples_ms']
            self.assertEqual(5, len(samples))
            self.assertTrue(all(value > 0 for value in samples))
            self.assertAlmostEqual(statistics.median(samples), summary['median_ms'])
            self.assertAlmostEqual(min(samples), summary['min_ms'])
            self.assertAlmostEqual(max(samples), summary['max_ms'])
            self.assertAlmostEqual(max(samples) - min(samples), summary['range_ms'])

        paired = report['paired']
        differences = [pair['b_minus_a_ms'] for pair in report['pairs']]
        self.assertEqual('b_minus_a', paired['direction'])
        self.assertEqual(differences, paired['samples_ms'])
        for pair in report['pairs']:
            self.assertAlmostEqual(pair['b_ms'] - pair['a_ms'], pair['b_minus_a_ms'])
        self.assertAlmostEqual(statistics.median(differences), paired['median_ms'])
        self.assertAlmostEqual(min(differences), paired['min_ms'])
        self.assertAlmostEqual(max(differences), paired['max_ms'])
        self.assertAlmostEqual(max(differences) - min(differences), paired['range_ms'])
        self.assertGreater(paired['median_ms'], 15.0)
        self.assertNotIn('progress a', result.stdout)
        self.assertNotIn('progress b', result.stdout)

    def test_nonzero_exit_suppresses_comparison_and_is_visible(self):
        self.reset_log()
        result = self.run_cli(self.make_argv(self.fixture_argv('a'),
                                             self.fixture_argv('b', '--mode', 'exit')))
        self.assertEqual(1, result.returncode, result.stderr)
        report = self.report(result)
        self.assertEqual('fail', report['status'])
        self.assertEqual('arm_exit', report['reason'])
        self.assertTrue(report['comparison_suppressed'])
        self.assertIsNone(report['paired'])
        self.assertEqual([], report['pairs'])
        self.assertEqual(0, report['pairs_completed'])
        failure = report['failure']
        self.assertEqual('b', failure['arm'])
        self.assertEqual(1, failure['pair'])
        self.assertEqual('AB', failure['order'])
        self.assertEqual('arm_exit', failure['reason'])
        self.assertEqual(3, failure['exit_code'])
        self.assertEqual(1, len(report['arms']['a']['samples_ms']))
        self.assertEqual(0, len(report['arms']['b']['samples_ms']))
        self.assertIsNotNone(report['arms']['a']['median_ms'])
        self.assertIsNone(report['arms']['b']['median_ms'])

    def test_late_failure_keeps_partial_data_but_suppresses_comparison(self):
        self.reset_log()
        result = self.run_cli(self.make_argv(self.fixture_argv('a'),
                                             self.fixture_argv('b', '--mode', 'exit-second')))
        self.assertEqual(1, result.returncode, result.stderr)
        report = self.report(result)
        self.assertEqual('fail', report['status'])
        self.assertEqual('arm_exit', report['reason'])
        self.assertTrue(report['comparison_suppressed'])
        self.assertIsNone(report['paired'])
        self.assertEqual(1, report['pairs_completed'])
        self.assertEqual([1], [pair['pair'] for pair in report['pairs']])
        self.assertEqual('BA', report['failure']['order'])
        self.assertEqual(2, report['failure']['pair'])
        self.assertEqual('b', report['failure']['arm'])
        self.assertEqual(3, report['failure']['exit_code'])
        self.assertEqual(1, len(report['arms']['a']['samples_ms']))
        self.assertEqual(1, len(report['arms']['b']['samples_ms']))
        self.assertEqual(['a', 'b'], self.log_arms())

    def test_missing_wrong_or_duplicate_work_marker_suppresses_comparison(self):
        for mode, reason in (('missing', 'work_token_missing'),
                             ('mismatch', 'work_counter_mismatch'),
                             ('duplicate', 'work_token_duplicate')):
            with self.subTest(mode=mode):
                self.reset_log()
                result = self.run_cli(self.make_argv(self.fixture_argv('a', '--mode', mode),
                                                     self.fixture_argv('b')))
                self.assertEqual(1, result.returncode, result.stderr)
                report = self.report(result)
                self.assertEqual('fail', report['status'])
                self.assertEqual(reason, report['reason'])
                self.assertTrue(report['comparison_suppressed'])
                self.assertIsNone(report['paired'])
                self.assertEqual([], report['pairs'])
                self.assertEqual('a', report['failure']['arm'])
                self.assertEqual(reason, report['failure']['reason'])
                self.assertEqual(0, report['failure']['exit_code'])
                self.assertNotIn('progress only', result.stdout)

    def test_bounded_stdout_rejects_overflow_without_retaining_raw_output(self):
        self.reset_log()
        result = self.run_cli(self.make_argv(self.fixture_argv('a', '--mode', 'flood'),
                                             self.fixture_argv('b'), cap='128', timeout='10'))
        self.assertEqual(1, result.returncode, result.stderr)
        report = self.report(result)
        self.assertEqual('fail', report['status'])
        self.assertEqual('stdout_limit', report['reason'])
        self.assertTrue(report['comparison_suppressed'])
        self.assertIsNone(report['paired'])
        self.assertEqual([], report['pairs'])
        self.assertEqual('a', report['failure']['arm'])
        self.assertEqual('stdout_limit', report['failure']['reason'])
        self.assertLessEqual(report['failure']['stdout_bytes'], 129)
        self.assertNotIn('RAW_SENTINEL_DATA', result.stdout)
        self.assertNotIn('progress', result.stdout)

    def test_timeout_suppresses_comparison_and_is_visible(self):
        self.reset_log()
        started = time.perf_counter()
        result = self.run_cli(self.make_argv(self.fixture_argv('a', '--mode', 'slow'),
                                             self.fixture_argv('b'), timeout='0.2'))
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 1.5)
        self.assertEqual(2, result.returncode, result.stderr)
        report = self.report(result)
        self.assertEqual('not_verified', report['status'])
        self.assertEqual('timeout', report['reason'])
        self.assertTrue(report['comparison_suppressed'])
        self.assertIsNone(report['paired'])
        self.assertEqual([], report['pairs'])
        self.assertEqual('a', report['failure']['arm'])
        self.assertEqual(1, report['failure']['pair'])
        self.assertEqual('timeout', report['failure']['reason'])
        self.assertTrue(report['failure']['timed_out'])
        self.assertEqual(0.2, report['timeout_seconds'])
        self.assertEqual([], report['arms']['a']['samples_ms'])
        self.assertIsNone(report['arms']['a']['median_ms'])

    def test_launch_failure_suppresses_comparison_and_is_visible(self):
        result = self.run_cli(self.make_argv(['orchestra-missing-command-9a7f'],
                                             self.fixture_argv('b')))
        self.assertEqual(2, result.returncode, result.stderr)
        report = self.report(result)
        self.assertEqual('not_verified', report['status'])
        self.assertEqual('command_unavailable', report['reason'])
        self.assertTrue(report['comparison_suppressed'])
        self.assertIsNone(report['paired'])
        self.assertEqual([], report['arms']['a']['samples_ms'])
        self.assertIsNone(report['arms']['a']['median_ms'])
        self.assertEqual('a', report['failure']['arm'])
        self.assertEqual('command_unavailable', report['failure']['reason'])
        self.assertEqual('FileNotFoundError', report['failure']['launch_error'])

    def test_argv_is_not_evaluated_by_a_shell(self):
        self.reset_log()
        label = "a; echo INJECTED & 'dq' \"double\""
        a_cmd = self.fixture_argv('a', '--label', label)
        b_cmd = self.fixture_argv('b', '--label', label)
        result = self.run_cli(self.make_argv(a_cmd, b_cmd, pairs='5', timeout='10'))
        self.assertEqual(0, result.returncode, result.stderr)
        lines = self.log.read_text(encoding='utf-8').splitlines()
        self.assertEqual(10, len(lines))
        self.assertTrue(all(line.split('|', 1)[1] == label for line in lines))
        self.assertEqual(['a', 'b', 'b', 'a', 'a', 'b', 'b', 'a', 'a', 'b'],
                         [line.split('|', 1)[0] for line in lines])

    def test_alternating_order_covers_five_to_fifty_pairs(self):
        from scripts import paired_probe
        self.assertEqual(['AB', 'BA', 'AB', 'BA', 'AB'], paired_probe.alternating_orders(5))
        self.assertEqual(['AB', 'BA'] * 25, paired_probe.alternating_orders(50))

    def test_rejects_out_of_range_nonfinite_or_incomplete_arguments(self):
        cases = []

        def add(label, argv):
            cases.append((label, argv))

        for value in ('4', '51'):
            add(f'pairs={value}', self.make_argv(pairs=value))
        for value in ('0', '0.09', '3600.1', 'nan', 'inf', '-inf'):
            add(f'timeout={value}', self.make_argv(timeout=value))
        for value in ('63', '65537'):
            add(f'cap={value}', self.make_argv(cap=value))
        for value in ('0', '1000000001'):
            add(f'count={value}', self.make_argv(count=value))
        for token in ('', '9BAD', 'BAD TOKEN', 'A=B', 'X' * 65):
            add(f'token={token!r}', self.make_argv(token=token))
        for field, value in (('rationale', ''), ('rationale', 'x' * 401),
                             ('rationale', 'line\nbreak'), ('limiter', ''), ('tuning', '')):
            add(f'{field}={value[:20]!r}', self.make_argv(**{field: value}))
        add('missing_workdir', self.make_argv(workdir=self.dir / 'missing'))

        missing_guidance = self.make_argv()
        index = missing_guidance.index('--tuning')
        del missing_guidance[index:index + 2]
        add('missing_tuning', missing_guidance)

        unknown_option = self.make_argv()
        index = unknown_option.index('--arm-a')
        unknown_option[index:index] = ['--unknown', 'value']
        add('unknown_option', unknown_option)

        base = self.make_argv()
        a_index, b_index = base.index('--arm-a'), base.index('--arm-b')
        add('missing_arm_a', base[:a_index])
        add('missing_arm_b', base[:b_index])
        add('empty_arm_a', base[:a_index + 1] + base[b_index:])
        add('empty_arm_b', base[:b_index + 1])

        for label, argv in cases:
            with self.subTest(case=label):
                result = self.run_cli(argv)
                self.assertEqual(2, result.returncode, f'{label}: {result.stderr}')
                self.assertTrue(result.stderr, label)


if __name__ == '__main__':
    unittest.main()
