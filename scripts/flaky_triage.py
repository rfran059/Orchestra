"""Characterize one trusted command with bounded repetitions and a preserved seed.

A passing run is reported as not reproduced, not as repaired. Preserve the
command, seed, and per-iteration outcomes for comparison with a later run;
never replace a failing check with a retry or wider timeout.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from . import project_workflow as workflow


SCHEMA = 'orchestra.flaky-triage.v1'
MAX_REPEAT = 50
SEED_ENV = 'ORCHESTRA_FLAKE_SEED'


def _seed(value):
    if (type(value) is not str or not 1 <= len(value) <= 128 or value.strip() != value
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise workflow.PreviewUnavailable('invalid_seed')
    return value


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Repeat one trusted command to characterize a reproduced flake without claiming a repair.',
    )
    parser.add_argument('--repeat', type=int, default=5, help='Repetitions (3-50, default 5)')
    parser.add_argument('--seed', required=True, help='Seed value exported as ORCHESTRA_FLAKE_SEED')
    parser.add_argument('--workdir', type=Path, default=Path.cwd(), help='Existing working directory')
    parser.add_argument('--timeout', type=int, default=120, help='Per-repetition timeout in seconds (1-3600)')
    parser.add_argument('--expect-exit', type=int, default=0, help='Expected passing exit code (default 0)')
    parser.add_argument('command', nargs='+', help='Command and arguments after --')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    command = list(args.command)
    if command and command[0] == '--':
        command = command[1:]
    try:
        seed = _seed(args.seed)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    if not 3 <= args.repeat <= MAX_REPEAT:
        print('not verified: repeat_out_of_range', file=sys.stderr)
        return 2
    if not 1 <= args.timeout <= 3600:
        print('not verified: timeout_out_of_range', file=sys.stderr)
        return 2
    if not command:
        print('not verified: missing_command', file=sys.stderr)
        return 2
    if not args.workdir.is_dir():
        print('not verified: workdir_unavailable', file=sys.stderr)
        return 2

    env = {**os.environ, SEED_ENV: seed}
    outcomes = []
    try:
        for iteration in range(args.repeat):
            result = subprocess.run(command, cwd=args.workdir, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=args.timeout, check=False)
            outcomes.append({'iteration': iteration, 'exit_code': result.returncode,
                             'pass': result.returncode == args.expect_exit})
    except subprocess.TimeoutExpired:
        print(f'not verified: timeout after {args.timeout}s', file=sys.stderr)
        return 2
    except OSError as exc:
        print(f'not verified: command_unavailable: {exc.__class__.__name__}', file=sys.stderr)
        return 2

    passed = sum(1 for row in outcomes if row['pass'])
    failed = len(outcomes) - passed
    if passed == len(outcomes):
        status = 'not_reproduced'
        code = 0
    elif failed == len(outcomes):
        status = 'consistently_failing'
        code = 1
    else:
        status = 'reproduced'
        code = 1
    report = {'schema': SCHEMA, 'status': status, 'seed': seed, 'seed_env': SEED_ENV,
              'repeat': args.repeat, 'command': command, 'expect_exit': args.expect_exit,
              'passed': passed, 'failed': failed, 'outcomes': outcomes}
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
