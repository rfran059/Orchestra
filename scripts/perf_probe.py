"""Run one fixed local command repeatedly and report noise-aware timing.

Use this only for a concrete workload whose correctness is checked by the
command's exit status. It runs no shell, stores no output, and is not a
provider benchmark or a substitute for a correctness test.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time


SCHEMA = 'orchestra.perf-probe.v1'
MAX_REPEAT = 50


def summarize(samples, baseline_ms=None, threshold_pct=10.0):
    ordered = sorted(samples)
    median = statistics.median(ordered)
    spread = ordered[-1] - ordered[0]
    noise_pct = (spread / median * 100) if median > 0 else None
    change_pct = regressed = improved = above_noise = None
    if baseline_ms is not None:
        change_pct = (median - baseline_ms) / baseline_ms * 100
        margin = max(threshold_pct, noise_pct or 0.0)
        above_noise = abs(change_pct) > margin
        regressed = change_pct > 0 and above_noise
        improved = change_pct < 0 and above_noise
    return {
        'samples_ms': samples,
        'median_ms': median,
        'min_ms': ordered[0],
        'max_ms': ordered[-1],
        'spread_ms': spread,
        'noise_pct': noise_pct,
        'baseline_ms': baseline_ms,
        'threshold_pct': threshold_pct,
        'change_pct': change_pct,
        'above_noise': above_noise,
        'regressed': regressed,
        'improved': improved,
    }


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Repeat one trusted local command and report median timing above observed noise.',
    )
    parser.add_argument('--repeat', type=int, default=5, help='Repetitions (3-50, default 5)')
    parser.add_argument('--workdir', type=Path, default=Path.cwd(), help='Existing working directory')
    parser.add_argument('--timeout', type=int, default=120, help='Per-repetition timeout in seconds (1-3600)')
    parser.add_argument('--baseline-ms', type=float, default=None, help='Previously measured median baseline')
    parser.add_argument('--threshold-pct', type=float, default=10.0, help='Minimum relative change percent (0-1000)')
    parser.add_argument('--expect-exit', type=int, default=0, help='Expected command exit code (default 0)')
    parser.add_argument('command', nargs='+', help='Command and arguments after --')
    return parser.parse_args(argv)


def _invalid(message):
    print(f'not verified: {message}', file=sys.stderr)
    return 2


def main(argv=None):
    args = _parse_args(argv)
    command = list(args.command)
    if command and command[0] == '--':
        command = command[1:]
    if not 3 <= args.repeat <= MAX_REPEAT:
        return _invalid('repeat_out_of_range')
    if not 1 <= args.timeout <= 3600:
        return _invalid('timeout_out_of_range')
    if not command:
        return _invalid('missing_command')
    if not args.workdir.is_dir():
        return _invalid('workdir_unavailable')
    if args.baseline_ms is not None and not (args.baseline_ms > 0 and args.baseline_ms < float('inf')):
        return _invalid('invalid_baseline')
    if not (0 <= args.threshold_pct <= 1000):
        return _invalid('invalid_threshold')

    samples = []
    exit_code = None
    try:
        for _ in range(args.repeat):
            started = time.perf_counter()
            result = subprocess.run(command, cwd=args.workdir, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=args.timeout, check=False)
            samples.append((time.perf_counter() - started) * 1000)
            exit_code = result.returncode
            if exit_code != args.expect_exit:
                report = {'schema': SCHEMA, 'status': 'fail', 'reason': 'command_exit',
                          'correctness': 'fail', 'exit_code': exit_code, 'command': command,
                          'repeat': args.repeat,
                          **summarize(samples, args.baseline_ms, args.threshold_pct)}
                print(json.dumps(report, indent=2, sort_keys=True))
                return 1
    except subprocess.TimeoutExpired:
        print(f'not verified: timeout after {args.timeout}s', file=sys.stderr)
        return 2
    except OSError as exc:
        return _invalid(f'command_unavailable: {exc.__class__.__name__}')

    summary = summarize(samples, args.baseline_ms, args.threshold_pct)
    report = {'schema': SCHEMA, 'status': 'measured', 'reason': None,
              'correctness': 'pass', 'exit_code': exit_code, 'command': command,
              'repeat': args.repeat, **summary}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if summary['regressed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
