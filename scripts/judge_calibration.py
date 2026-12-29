"""Summarize human/judge label agreement from explicit offline calibration data.

This helper is deliberately separate from the runtime Workflow Judge. It does
not run a judge, read a profile or transcript, execute commands, call a
provider, change workflow state, or claim authorization. It validates one
caller-supplied, sanitized JSON file and prints a deterministic JSON report of
descriptive agreement statistics to stdout.

Input schema: orchestra.judge-calibration.v1
    {
      "schema": "orchestra.judge-calibration.v1",
      "cases": [
        {
          "id": "opaque-case-id",
          "expected": "pass | rework | stop",
          "observed": "pass | rework | stop",
          "category": "optional-short-category"
        }
      ]
    }

* ``cases`` holds 1 to 512 paired records with unique opaque IDs of 1 to 64
  characters from ``[A-Za-z0-9][A-Za-z0-9._:-]*`` (no paths or whitespace).
* ``expected`` and ``observed`` are independently supplied labels from the
  fixed workflow labels ``pass``, ``rework``, and ``stop``. The tool never
  alters, infers, or fills either side.
* ``category`` is optional; when present it is 1 to 32 characters from
  ``[A-Za-z0-9][A-Za-z0-9_-]*``.

Report schema: orchestra.judge-calibration-report.v1

The report contains the exact case count, agreement count and rate, a fixed
3x3 confusion table, Cohen's kappa (``null`` with reason ``zero_denominator``
when chance agreement is 1), sorted disagreement case IDs, a descriptive 95%
Wilson score interval for the raw agreement rate, label counts, optional
per-category agreement rows, and visibility flags for small, rare-label,
unbalanced, missing-label, or undefined-kappa cohorts. Visibility flags are
descriptive only: ``small_cohort`` below 30 cases, ``rare_label`` when any label
has fewer than 5 expected or observed cases, ``unbalanced_labels`` when a
majority label exceeds 50% in either rater, ``missing_labels`` when a supported
label is absent, and ``kappa_undefined`` when kappa's denominator is zero.
Flags describe only this supplied cohort; they are not a gate, certification,
recommendation, or automatic pass threshold. Small, unbalanced, and undefined
cohorts are still reported rather than refused.

Limits: the input file is capped at 64 KiB and strict JSON rejects duplicate
keys and non-finite constants. Exit 0 prints one report; exit 2 refuses an
invalid argument or input with an empty stdout and ``not verified: <reason>``
on stderr.

Example:
    python -B -m scripts.judge_calibration --input examples/judge-calibration.json
"""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import sys


INPUT_SCHEMA = 'orchestra.judge-calibration.v1'
REPORT_SCHEMA = 'orchestra.judge-calibration-report.v1'
LABELS = ('pass', 'rework', 'stop')
LABEL_SET = frozenset(LABELS)
MAX_INPUT_BYTES = 64 * 1024
MAX_CASES = 512
CASE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}')
CATEGORY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}')
SMALL_COHORT_BELOW = 30
RARE_LABEL_BELOW = 5
UNBALANCED_SHARE_ABOVE = 0.5
WILSON_Z_95 = 1.959963984540054
LIMITATIONS = [
    'Labels are caller-supplied and unauthenticated; this helper reads only the named input file.',
    'Agreement, Cohen kappa, and the Wilson interval describe this supplied cohort only; they are not a certification, gate, or authorization.',
    'No pass threshold, minimum sample rule, or automatic recommendation is applied; small, unbalanced, rare-label, missing-label, and undefined-kappa cohorts stay reported with flags.',
    'The Wilson interval is a descriptive 95% score interval for the raw agreement rate and assumes independent, representative cases.',
    'Category rows are descriptive counts for caller-supplied categories only.',
    'This helper never opens profiles or transcripts, executes commands, calls providers, or changes state.',
]


class CalibrationUnavailable(ValueError):
    """Stable, value-free reason for refusing a calibration input."""


def _invalid(reason):
    raise CalibrationUnavailable(reason)


def _unique_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError('duplicate JSON key')
    return result


def _reject_nonfinite_json(_token):
    raise ValueError('non-finite JSON value')


def _read_input(path):
    try:
        if not path.is_file():
            raise CalibrationUnavailable('input_unavailable')
        with path.open('rb') as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            raise CalibrationUnavailable('input_too_large')
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys,
                          parse_constant=_reject_nonfinite_json)
    except CalibrationUnavailable:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise CalibrationUnavailable('input_unreadable') from exc


def _case(raw, seen):
    if type(raw) is not dict:
        _invalid('invalid_case')
    keys = raw.keys()
    if not ({'id', 'expected', 'observed'} <= keys
            <= {'id', 'expected', 'observed', 'category'}):
        _invalid('invalid_case')
    identifier = raw['id']
    if type(identifier) is not str or CASE_ID.fullmatch(identifier) is None:
        _invalid('invalid_case_id')
    if identifier in seen:
        _invalid('duplicate_case_id')
    seen.add(identifier)
    expected, observed = raw['expected'], raw['observed']
    if type(expected) is not str or expected not in LABEL_SET:
        _invalid('unsupported_label')
    if type(observed) is not str or observed not in LABEL_SET:
        _invalid('unsupported_label')
    category = None
    if 'category' in raw:
        category = raw['category']
        if type(category) is not str or CATEGORY.fullmatch(category) is None:
            _invalid('invalid_category')
    return {'id': identifier, 'expected': expected, 'observed': observed,
            'category': category}


def _parse(raw):
    if type(raw) is not dict or raw.keys() != {'schema', 'cases'}:
        _invalid('invalid_plan')
    if raw['schema'] != INPUT_SCHEMA:
        _invalid('invalid_schema')
    cases = raw['cases']
    if type(cases) is not list or not 1 <= len(cases) <= MAX_CASES:
        _invalid('invalid_cases')
    seen = set()
    return [_case(item, seen) for item in cases]


def _wilson_interval(matches, count):
    rate = matches / count
    z_squared = WILSON_Z_95 * WILSON_Z_95
    denominator = 1 + z_squared / count
    center = (rate + z_squared / (2 * count)) / denominator
    half = (WILSON_Z_95
            * math.sqrt(rate * (1 - rate) / count + z_squared / (4 * count * count))
            / denominator)
    return [round(max(0.0, center - half), 6), round(min(1.0, center + half), 6)]


def calibrate(raw):
    """Validate one calibration object and return a descriptive report."""
    cases = _parse(raw)
    count = len(cases)
    confusion = {expected: {observed: 0 for observed in LABELS} for expected in LABELS}
    expected_counts = {label: 0 for label in LABELS}
    observed_counts = {label: 0 for label in LABELS}
    matches = 0
    disagreements = []
    grouped = {}
    uncategorized = 0
    for item in cases:
        expected, observed = item['expected'], item['observed']
        confusion[expected][observed] += 1
        expected_counts[expected] += 1
        observed_counts[observed] += 1
        agreed = expected == observed
        if agreed:
            matches += 1
        else:
            disagreements.append(item['id'])
        category = item['category']
        if category is None:
            uncategorized += 1
        else:
            total, agreement = grouped.get(category, (0, 0))
            grouped[category] = (total + 1, agreement + (1 if agreed else 0))

    chance = sum(Fraction(expected_counts[label] * observed_counts[label], count * count)
                 for label in LABELS)
    denominator = 1 - chance
    if denominator == 0:
        kappa = {'value': None, 'reason': 'zero_denominator'}
        kappa_defined = False
    else:
        observed_agreement = Fraction(matches, count)
        kappa = {'value': round(float((observed_agreement - chance) / denominator), 6),
                 'reason': None}
        kappa_defined = True

    missing_expected = [label for label in LABELS if expected_counts[label] == 0]
    missing_observed = [label for label in LABELS if observed_counts[label] == 0]
    small_cohort = count < SMALL_COHORT_BELOW
    rare_label = any(value < RARE_LABEL_BELOW
                     for value in (*expected_counts.values(), *observed_counts.values()))
    majority_share = max(max(expected_counts.values()), max(observed_counts.values())) / count
    unbalanced = majority_share > UNBALANCED_SHARE_ABOVE
    flags = []
    for condition, name in (
        (small_cohort, 'small_cohort'),
        (rare_label, 'rare_label'),
        (unbalanced, 'unbalanced_labels'),
        (bool(missing_expected or missing_observed), 'missing_labels'),
        (not kappa_defined, 'kappa_undefined'),
    ):
        if condition:
            flags.append(name)

    category_rows = [
        {'category': category, 'case_count': total, 'agreement_count': agreement,
         'agreement_rate': round(agreement / total, 6)}
        for category, (total, agreement) in sorted(grouped.items())
    ]
    return {
        'schema': REPORT_SCHEMA,
        'mode': 'offline_descriptive_agreement',
        'labels': list(LABELS),
        'case_count': count,
        'agreement': {'count': matches, 'rate': round(matches / count, 6)},
        'confusion_table': [
            {'expected': expected, 'observed': dict(confusion[expected])}
            for expected in LABELS
        ],
        'kappa': kappa,
        'wilson_95_interval': _wilson_interval(matches, count),
        'wilson_interval_note': 'descriptive_95_percent_wilson_score_interval_for_observed_agreement',
        'disagreement_case_ids': sorted(disagreements),
        'cohort': {
            'case_count': count,
            'label_counts': {'expected': expected_counts, 'observed': observed_counts},
            'missing_labels': {'expected': missing_expected, 'observed': missing_observed},
            'majority_share': {
                'expected': round(max(expected_counts.values()) / count, 6),
                'observed': round(max(observed_counts.values()) / count, 6),
            },
            'small_cohort': small_cohort,
            'rare_label': rare_label,
            'unbalanced_labels': unbalanced,
            'kappa_defined': kappa_defined,
            'flags': flags,
        },
        'category_agreement': category_rows,
        'uncategorized_case_count': uncategorized,
        'interpretation': 'descriptive_only',
        'authorization': 'none',
        'gate': 'none',
        'pass_threshold': None,
        'limitations': list(LIMITATIONS),
    }


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parse_args(argv):
    parser = _Parser(
        description='Summarize offline human/judge label agreement from explicit JSON.',
        allow_abbrev=False,
        epilog='Exit 0 prints a descriptive JSON report; exit 2 refuses invalid input '
               'with empty stdout and a diagnostic on stderr.',
    )
    parser.add_argument('--input', required=True, action='append', type=Path,
                        help='Bounded sanitized UTF-8 calibration JSON')
    args = vars(parser.parse_args(argv))
    if any(values is not None and len(values) != 1 for values in args.values()):
        parser.error('arguments must not be repeated')
    return args['input'][0]


def main(argv=None):
    try:
        raw = _read_input(_parse_args(argv))
        report = calibrate(raw)
    except CalibrationUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    except ValueError:
        print('not verified: invalid_arguments', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
