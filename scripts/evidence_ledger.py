"""Render append-only evidence ledger rows from a bounded offline plan.

The helper never edits an existing ledger. It validates an optional ledger,
requires strictly increasing monotonic entry ids, neutralizes spreadsheet
formula prefixes in text cells, and prints only the new TSV rows. It does not
run checks, call providers, or authenticate the evidence it records.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


PLAN_SCHEMA = 'orchestra.evidence-ledger-plan.v1'
HEADER = ('id', 'kind', 'summary', 'evidence', 'result', 'actor')
MAX_PLAN_BYTES = 32 * 1024
MAX_LEDGER_BYTES = 256 * 1024
MAX_ENTRIES = 64
MAX_FIELD = {'summary': 240, 'evidence': 400, 'result': 160, 'actor': 80}
KINDS = ('claim', 'artifact', 'check', 'decision', 'gap', 'approval', 'stop')
RESULTS = ('pending', 'pass', 'fail', 'not-run', 'not-verified', 'observed')
FORMULA_START = '=+-@'


def _invalid(reason='invalid_evidence_ledger_plan'):
    raise workflow.PreviewUnavailable(reason)


def _cell(value, limit):
    if (type(value) is not str or not 1 <= len(value) <= limit
            or value.strip() != value or not value.isprintable()):
        _invalid()
    if '\t' in value or '\n' in value or '\r' in value:
        _invalid()
    if value[0] in FORMULA_START:
        return "'" + value
    return value


def _entry(raw, last_id):
    if type(raw) is not dict or raw.keys() != {'id', 'kind', 'summary', 'evidence', 'result', 'actor'}:
        _invalid()
    identifier = raw['id']
    if type(identifier) is not int or identifier <= last_id or identifier > 10 ** 9:
        _invalid()
    kind, result = raw['kind'], raw['result']
    if kind not in KINDS or result not in RESULTS:
        _invalid()
    return (
        identifier,
        kind,
        _cell(raw['summary'], MAX_FIELD['summary']),
        _cell(raw['evidence'], MAX_FIELD['evidence']),
        result,
        _cell(raw['actor'], MAX_FIELD['actor']),
    )


def _existing_ids(text):
    if not text.strip():
        return 0
    if not text.endswith('\n'):
        _invalid('existing_ledger_not_newline_terminated')
    lines = text.splitlines()
    if lines[0].split('\t') != list(HEADER):
        _invalid()
    last = 0
    for line in lines[1:]:
        columns = line.split('\t')
        if len(columns) != len(HEADER):
            _invalid()
        try:
            identifier = int(columns[0])
        except ValueError:
            _invalid()
        if identifier <= last or identifier > 10 ** 9:
            _invalid()
        last = identifier
    return last


def _read_text(path, limit):
    try:
        if not path.is_file():
            raise workflow.PreviewUnavailable('input_unavailable')
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise workflow.PreviewUnavailable('input_too_large')
        return raw.decode('utf-8')
    except workflow.PreviewUnavailable:
        raise
    except (OSError, UnicodeError) as exc:
        raise workflow.PreviewUnavailable('input_unreadable') from exc


def render(raw, existing_ledger=''):
    """Return the TSV rows to append, or refuse a malformed or descending plan."""
    if type(raw) is not dict or raw.keys() != {'schema', 'entries'}:
        _invalid()
    if raw['schema'] != PLAN_SCHEMA:
        _invalid()
    entries = raw['entries']
    if type(entries) is not list or not 1 <= len(entries) <= MAX_ENTRIES:
        _invalid()
    last = _existing_ids(existing_ledger)
    rows = []
    for raw_entry in entries:
        entry = _entry(raw_entry, last)
        last = entry[0]
        rows.append('\t'.join(str(column) for column in entry))
    return '\n'.join(rows) + '\n'


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Render new TSV rows for an append-only evidence ledger without editing it.',
        epilog='Exit 0 writes rows; exit 2 refuses unreadable or malformed input.',
    )
    parser.add_argument('--plan', required=True, type=Path, help='UTF-8 JSON ledger plan')
    parser.add_argument('--ledger', type=Path, help='optional existing UTF-8 TSV ledger to validate and continue')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        raw = workflow._read_preview_input(args.plan, MAX_PLAN_BYTES)
        existing = ''
        if args.ledger is not None:
            existing = _read_text(args.ledger, MAX_LEDGER_BYTES)
        text = render(raw, existing)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(text, end='')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
