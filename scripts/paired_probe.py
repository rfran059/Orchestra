"""Compare two explicit local argv commands with alternating paired timing.

Scope and trust boundary
-----------------------
This is a local, single-host timing probe.  The caller passes two literal argv
lists, one after ``--arm-a`` and one after ``--arm-b``.  Each token is passed
directly to ``subprocess.Popen`` with ``shell=False``; nothing is joined into
a shell command, parsed by a shell, sent to a provider, or fetched over the
network.  The commands are trusted by the caller to be local and finite.
Stdin and stderr are discarded.  Only stdout up to ``--max-stdout-bytes`` is
read, solely to check the successful-work marker; raw stdout is never stored
in the report or printed.  ``--arm-a`` and ``--arm-b`` are reserved
separators and cannot be part of an arm's argv.

The caller also supplies required workload guidance via ``--rationale``,
``--limiter`` and ``--tuning``.  Those strings are echoed verbatim as
caller-supplied context.  This tool does not invent workload rationale,
limiter claims, tuning advice, significance tests, or product performance
claims.  Use the observations only for the exact local workload measured.

Pairing and timing
------------------
``--pairs`` must be 5 to 50.  Each pair runs both arms once.  Odd-numbered
pairs run A then B (``AB``); even-numbered pairs run B then A (``BA``).
Wall time is measured with ``perf_counter`` from immediately before process
launch until the process exits.  Only verified successful runs contribute
timing samples.  The report contains each arm's samples, median, minimum,
maximum and range, plus per-pair and summary B-minus-A differences.  Positive
B-minus-A means B took longer.

Work and error protocol
-----------------------
A run is successful only when all of these hold:

* the process starts and exits with status 0;
* stdout stays within the byte cap, drains completely, and does not time out;
* stdout contains exactly one complete line equal to ``TOKEN=COUNT``, where
  TOKEN is ``--work-token`` and COUNT is ``--work-count`` (integers 1 to
  1,000,000,000).  The match is exact and case-sensitive; surrounding spaces
  or a different count fail.  Other output is allowed within the cap.
* the caller's expected work count is the same for both arms, so completion
  checks are comparable.  This is a completed-work check, not a correctness
  proof for the workload itself.

Nonzero exit, missing/mismatched/duplicate work markers, or stdout overflow
mark the report ``fail`` (exit 1) and suppress all paired differences and
comparative conclusions.  Timing timeout, launch failure, or incomplete
stdout drain mark it ``not_verified`` (exit 2), also with no paired
differences.  The failing arm, pair, order, reason and observed exit/byte
counts remain visible.  The run stops at the first failure; there are no
retries.

Finite bounds and process limits
--------------------------------
* ``--pairs``: integer 5 through 50.
* ``--timeout``: finite seconds 0.1 through 3600 per process (default 60).
  Worst-case process wait is therefore at most 2*pairs*timeout seconds plus
  launch/cleanup overhead; the run stops early on the first timeout.
* ``--max-stdout-bytes``: integer 64 through 65536 (default 4096).  At most
  cap+1 bytes are read to detect overflow; the process is killed on overflow.
* ``--work-count``: integer 1 through 1,000,000,000.
* ``--work-token``: 1-64 characters matching [A-Za-z][A-Za-z0-9_.-]*.
* Guidance fields: 1-400 printable non-control characters each.
* Commands run one at a time, with no shell, no parallel overlap, no retry,
  and no capture of stderr.  A command that spawns descendants which keep
  stdout open can delay EOF; that is reported as ``stdout_incomplete`` rather
  than treated as valid work.  Launch errors (for example a missing binary)
  are reported as ``command_unavailable`` without a timing sample.

Exit status
-----------
0: measured, all pairs completed with verified work.
1: fail: nonzero exit, invalid work marker/counter, or stdout overflow.
2: not verified: invalid arguments, launch failure, timing timeout, or
   incomplete stdout drain.

Example
-------
    python -B -m scripts.paired_probe --pairs 5 --timeout 30 \\
      --work-token WORK --work-count 100 \\
      --rationale "Why this local path represents the real workload" \\
      --limiter "What resource or operation bounds it" \\
      --tuning "What may be varied and how to read changes" \\
      --workdir ./fixture \\
      --arm-a python -B fixture.py old \\
      --arm-b python -B fixture.py new
"""
import argparse
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys
import threading
import time


SCHEMA = 'orchestra.paired-probe.v1'
MIN_PAIRS = 5
MAX_PAIRS = 50
MIN_TIMEOUT = 0.1
MAX_TIMEOUT = 3600.0
MIN_STDOUT_BYTES = 64
MAX_STDOUT_BYTES = 65536
MIN_WORK_COUNT = 1
MAX_WORK_COUNT = 1_000_000_000
MAX_GUIDANCE_CHARS = 400
READ_CHUNK = 4096
READER_JOIN_SECONDS = 1.0
TOKEN_RE = re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,63}')
NOT_VERIFIED_REASONS = frozenset(('timeout', 'command_unavailable', 'stdout_incomplete'))


class _UsageError(Exception):
    """The command shape or options are invalid."""


def alternating_orders(pairs):
    """Return the deterministic AB/BA order for a supported pair count."""
    if type(pairs) is not int or not MIN_PAIRS <= pairs <= MAX_PAIRS:
        raise ValueError('pairs_out_of_range')
    return ['AB' if index % 2 == 0 else 'BA' for index in range(pairs)]


def summarize(samples):
    """Describe observed milliseconds without inventing a comparison verdict."""
    if not samples:
        return {'samples_ms': [], 'median_ms': None, 'min_ms': None,
                'max_ms': None, 'range_ms': None}
    ordered = sorted(samples)
    return {
        'samples_ms': list(samples),
        'median_ms': statistics.median(ordered),
        'min_ms': ordered[0],
        'max_ms': ordered[-1],
        'range_ms': ordered[-1] - ordered[0],
    }


def _build_parser():
    parser = argparse.ArgumentParser(
        description='Compare two explicit local argv commands in alternating pairs.',
        usage='%(prog)s [OPTIONS] --arm-a ARGV... --arm-b ARGV...',
        epilog=('Options must precede --arm-a; both arm commands are literal argv lists and '
                'no shell is used. Each run must exit 0 and print exactly one stdout line '
                'TOKEN=COUNT matching --work-token/--work-count within --max-stdout-bytes; '
                'stdout is discarded after checking. Nonzero exit, bad work marker or stdout '
                'overflow is fail (1); timeout, launch failure or incomplete stdout is not '
                'verified (2). Any failure stops the run and suppresses paired differences. '
                'See the module docstring for all bounds and limits.'),
    )
    parser.add_argument('--pairs', type=int, default=MIN_PAIRS,
                        help='Pairs to run, 5-50 (default 5)')
    parser.add_argument('--timeout', type=float, default=60.0,
                        help='Per-process timeout in seconds, 0.1-3600 (default 60)')
    parser.add_argument('--max-stdout-bytes', type=int, default=4096,
                        help='Bounded stdout bytes, 64-65536 (default 4096)')
    parser.add_argument('--work-token', required=True,
                        help='Exact TOKEN expected in the stdout line TOKEN=COUNT')
    parser.add_argument('--work-count', type=int, required=True,
                        help='Expected COUNT in TOKEN=COUNT, 1-1000000000')
    parser.add_argument('--rationale', required=True,
                        help='Caller-supplied workload rationale, 1-400 printable chars')
    parser.add_argument('--limiter', required=True,
                        help='Caller-supplied workload limiter, 1-400 printable chars')
    parser.add_argument('--tuning', required=True,
                        help='Caller-supplied tuning guidance, 1-400 printable chars')
    parser.add_argument('--workdir', type=Path, default=None,
                        help='Existing working directory (default: current directory)')
    return parser


def _parse_args(argv):
    parser = _build_parser()
    if '--arm-a' in argv:
        arm_a_at = argv.index('--arm-a')
        before = argv[:arm_a_at]
    else:
        before = argv

    if any(item in ('-h', '--help') for item in before):
        parser.parse_args(['--help'])
    if '--arm-a' not in argv:
        parser.parse_args(argv)
        raise _UsageError('missing_arm_a')

    args = parser.parse_args(before)
    remainder = argv[arm_a_at + 1:]
    if '--arm-b' not in remainder:
        raise _UsageError('missing_arm_b')
    arm_b_at = remainder.index('--arm-b')
    arm_a = remainder[:arm_b_at]
    arm_b = remainder[arm_b_at + 1:]
    if not arm_a:
        raise _UsageError('missing_arm_a')
    if not arm_b:
        raise _UsageError('missing_arm_b')
    return args, arm_a, arm_b


def _valid_guidance(value):
    return (type(value) is str and 0 < len(value) <= MAX_GUIDANCE_CHARS
            and value == value.strip()
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def _validate(args, arm_a, arm_b):
    if not MIN_PAIRS <= args.pairs <= MAX_PAIRS:
        return 'pairs_out_of_range'
    if not (math.isfinite(args.timeout) and MIN_TIMEOUT <= args.timeout <= MAX_TIMEOUT):
        return 'timeout_out_of_range'
    if not MIN_STDOUT_BYTES <= args.max_stdout_bytes <= MAX_STDOUT_BYTES:
        return 'stdout_limit_out_of_range'
    if not MIN_WORK_COUNT <= args.work_count <= MAX_WORK_COUNT:
        return 'work_count_out_of_range'
    if type(args.work_token) is not str or TOKEN_RE.fullmatch(args.work_token) is None:
        return 'invalid_work_token'
    if not _valid_guidance(args.rationale):
        return 'invalid_rationale'
    if not _valid_guidance(args.limiter):
        return 'invalid_limiter'
    if not _valid_guidance(args.tuning):
        return 'invalid_tuning'
    if args.workdir is None:
        args.workdir = Path.cwd()
    if not args.workdir.is_dir():
        return 'workdir_unavailable'
    if not arm_a or not arm_b:
        return 'missing_arm_command'
    return None


def _invalid(message):
    print(f'not verified: {message}', file=sys.stderr)
    return 2


def _work_reason(raw, token, count):
    text = raw.decode('utf-8', errors='replace')
    prefix = f'{token}='
    tagged = [line for line in text.splitlines() if line.startswith(prefix)]
    if not tagged:
        return 'work_token_missing'
    if len(tagged) > 1:
        return 'work_token_duplicate'
    if tagged[0] != f'{prefix}{count}':
        return 'work_counter_mismatch'
    return None


def _run_once(argv, workdir, timeout, max_stdout_bytes, token, count):
    started = time.perf_counter()
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=str(workdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
    except (OSError, ValueError) as exc:
        return {
            'ok': False,
            'reason': 'command_unavailable',
            'exit_code': None,
            'elapsed_ms': None,
            'sampled': False,
            'timed_out': False,
            'stdout_bytes': 0,
            'stdout_complete': None,
            'launch_error': type(exc).__name__,
        }

    collected = bytearray()
    overflow = threading.Event()

    def drain_bounded():
        try:
            while len(collected) <= max_stdout_bytes:
                remaining = max_stdout_bytes + 1 - len(collected)
                chunk = proc.stdout.read(min(READ_CHUNK, remaining))
                if not chunk:
                    break
                collected.extend(chunk)
                if len(collected) > max_stdout_bytes:
                    overflow.set()
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    break
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.stdout.close()
            except OSError:
                pass

    reader = threading.Thread(target=drain_bounded, name='paired-probe-stdout', daemon=True)
    reader.start()
    timed_out = False
    try:
        remaining = max(0.0, started + timeout - time.perf_counter())
        proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    reader.join(timeout=READER_JOIN_SECONDS)
    stdout_complete = not reader.is_alive()
    raw = bytes(collected) if stdout_complete else b''

    if timed_out:
        reason = 'timeout'
    elif not stdout_complete:
        reason = 'stdout_incomplete'
    elif overflow.is_set():
        reason = 'stdout_limit'
    elif proc.returncode != 0:
        reason = 'arm_exit'
    else:
        reason = _work_reason(raw, token, count)

    sampled = reason is None
    return {
        'ok': reason is None,
        'reason': reason,
        'exit_code': proc.returncode,
        'elapsed_ms': elapsed_ms,
        'sampled': sampled,
        'timed_out': timed_out,
        'stdout_bytes': len(collected) if stdout_complete else None,
        'stdout_complete': stdout_complete,
        'launch_error': None,
    }


def _new_report(args, arm_a, arm_b, orders):
    return {
        'schema': SCHEMA,
        'status': None,
        'reason': None,
        'comparison_suppressed': False,
        'pairs_requested': args.pairs,
        'pairs_completed': 0,
        'order_sequence': orders,
        'timeout_seconds': args.timeout,
        'max_stdout_bytes': args.max_stdout_bytes,
        'expected_work': {'token': args.work_token, 'count': args.work_count},
        'workload_guidance': {
            'source': 'caller',
            'rationale': args.rationale,
            'limiter': args.limiter,
            'tuning': args.tuning,
        },
        'arms': {
            'a': {'command': list(arm_a), **summarize([])},
            'b': {'command': list(arm_b), **summarize([])},
        },
        'pairs': [],
        'paired': None,
        'failure': None,
    }


def _emit_failure(report, samples, failure):
    for arm in ('a', 'b'):
        report['arms'][arm].update(summarize(samples[arm]))
    report['status'] = 'not_verified' if failure['reason'] in NOT_VERIFIED_REASONS else 'fail'
    report['reason'] = failure['reason']
    report['comparison_suppressed'] = True
    report['failure'] = failure
    report['paired'] = None
    print(json.dumps(report, indent=2, sort_keys=True))
    return 2 if report['status'] == 'not_verified' else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        args, arm_a, arm_b = _parse_args(argv)
    except _UsageError as exc:
        return _invalid(str(exc))
    invalid = _validate(args, arm_a, arm_b)
    if invalid:
        return _invalid(invalid)

    commands = {'a': arm_a, 'b': arm_b}
    orders = alternating_orders(args.pairs)
    report = _new_report(args, arm_a, arm_b, orders)
    samples = {'a': [], 'b': []}

    for pair_number, order in enumerate(orders, start=1):
        sequence = ('a', 'b') if order == 'AB' else ('b', 'a')
        elapsed = {}
        for arm in sequence:
            result = _run_once(
                commands[arm], args.workdir, args.timeout, args.max_stdout_bytes,
                args.work_token, args.work_count,
            )
            if result['sampled']:
                samples[arm].append(result['elapsed_ms'])
            if not result['ok']:
                failure = {
                    'arm': arm,
                    'pair': pair_number,
                    'order': order,
                    'reason': result['reason'],
                    'exit_code': result['exit_code'],
                    'timed_out': result['timed_out'],
                    'stdout_bytes': result['stdout_bytes'],
                    'stdout_complete': result['stdout_complete'],
                    'launch_error': result['launch_error'],
                }
                return _emit_failure(report, samples, failure)
            elapsed[arm] = result['elapsed_ms']

        pair = {
            'pair': pair_number,
            'order': order,
            'a_ms': elapsed['a'],
            'b_ms': elapsed['b'],
            'b_minus_a_ms': elapsed['b'] - elapsed['a'],
        }
        report['pairs'].append(pair)
        report['pairs_completed'] += 1

    for arm in ('a', 'b'):
        report['arms'][arm].update(summarize(samples[arm]))
    differences = [pair['b_minus_a_ms'] for pair in report['pairs']]
    report['paired'] = {'direction': 'b_minus_a', **summarize(differences)}
    report['status'] = 'measured'
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
