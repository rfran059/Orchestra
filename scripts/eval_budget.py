"""Price a declared evaluation budget plan from caller-supplied inputs only.

The plan lists per-purpose calls, elapsed time, and cost, each marked as
estimated, metered, or unknown. It is an offline plan, not a provider call,
billing lookup, or proof that a running host can stop at a limit.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


INPUT_SCHEMA = 'orchestra.eval-budget-plan.v1'
REPORT_SCHEMA = 'orchestra.eval-budget-report.v1'
MAX_BYTES = 64 * 1024
MAX_PURPOSES = 32
MAX_VALUE = 10 ** 12
PURPOSE_ID = re.compile(r'[a-z][a-z0-9._:-]{0,47}')
BASES = ('estimated', 'metered', 'unknown')
METRICS = ('calls', 'elapsed_ms', 'cost_microusd')


def _invalid():
    raise workflow.PreviewUnavailable('invalid_eval_budget_plan')


def _bounded(value):
    return type(value) is int and 0 <= value <= MAX_VALUE


def _metric(raw):
    if type(raw) is not dict or raw.keys() != {'value', 'basis'}:
        _invalid()
    value, basis = raw['value'], raw['basis']
    if basis not in BASES:
        _invalid()
    if basis == 'unknown':
        if value is not None:
            _invalid()
    elif not _bounded(value):
        _invalid()
    return {'value': value, 'basis': basis}


def price(raw):
    """Return the advisory budget report, or refuse malformed input."""
    if type(raw) is not dict or raw.keys() != {'schema', 'gate', 'limits', 'purposes'}:
        _invalid()
    gate = raw['gate']
    if (type(gate) is not str or not 1 <= len(gate) <= 200 or gate.strip() != gate
            or not gate.isprintable()):
        _invalid()
    if raw['schema'] != INPUT_SCHEMA:
        _invalid()
    limits = raw['limits']
    if type(limits) is not dict or limits.keys() != set(METRICS):
        _invalid()
    checked_limits = {}
    for name in METRICS:
        value = limits[name]
        if value is not None and not _bounded(value):
            _invalid()
        checked_limits[name] = value
    purposes = raw['purposes']
    if type(purposes) is not list or not 1 <= len(purposes) <= MAX_PURPOSES:
        _invalid()
    seen, rows = set(), []
    for purpose in purposes:
        if (type(purpose) is not dict
                or purpose.keys() != {'id', *METRICS}):
            _invalid()
        identifier = purpose['id']
        if (type(identifier) is not str or PURPOSE_ID.fullmatch(identifier) is None
                or identifier in seen):
            _invalid()
        seen.add(identifier)
        rows.append({'id': identifier, **{name: _metric(purpose[name]) for name in METRICS}})

    by_basis = {basis: {name: 0 for name in METRICS} for basis in ('estimated', 'metered')}
    unknown_entries = {name: 0 for name in METRICS}
    for row in rows:
        for name in METRICS:
            metric = row[name]
            if metric['basis'] == 'unknown':
                unknown_entries[name] += 1
            else:
                by_basis[metric['basis']][name] += metric['value']

    checks = []
    for name in METRICS:
        limit = checked_limits[name]
        known = by_basis['estimated'][name] + by_basis['metered'][name]
        if limit is None:
            status = 'unbounded'
        elif known > limit:
            status = 'over'
        elif unknown_entries[name]:
            status = 'unknown'
        else:
            status = 'within'
        checks.append({'metric': name, 'limit': limit, 'known_total': known,
                       'unknown_entries': unknown_entries[name], 'status': status})

    if any(check['status'] == 'over' for check in checks):
        verdict = 'over'
    elif any(check['status'] == 'unknown' for check in checks):
        verdict = 'unknown'
    elif any(check['status'] == 'within' for check in checks):
        verdict = 'within'
    else:
        verdict = 'unbounded'

    return {
        'schema': REPORT_SCHEMA,
        'gate': gate,
        'evidence': 'caller_supplied_not_authenticated',
        'purposes': rows,
        'totals': by_basis,
        'unknown_entries': unknown_entries,
        'checks': checks,
        'verdict': verdict,
        'limitations': [
            'Caller-supplied plan only; no provider calls, billing lookup, or proof of execution.',
            'Limits are advisory plan constraints; no host is stopped mid-turn and provider spend is not enforced.',
            'An admission counter is not provider spend; unknown entries are not zero and a known zero needs separate evidence.',
        ],
    }


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Price an evaluation budget plan from caller-supplied values without running it.',
        epilog='Exit 0 writes a report (inspect verdict); exit 2 refuses unreadable or malformed input.',
    )
    parser.add_argument('--plan', required=True, type=Path, help='UTF-8 JSON plan file')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        report = price(workflow._read_preview_input(args.plan, MAX_BYTES))
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
