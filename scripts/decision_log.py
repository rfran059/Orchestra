"""Maintain project-local decision rationale without conveying permission.

Decisions link to existing project artifacts instead of copying handoff or
evidence text. Supersession is historical metadata; no record authorizes a
commit, install, release, or workflow action.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from . import lane_check
from . import project_workflow as workflow


SCHEMA = 'orchestra.decisions.v1'
REPORT_SCHEMA = 'orchestra.decision-log-report.v1'
MAX_BYTES = 64 * 1024
MAX_DECISIONS = 128
MAX_REFS = 8
DECISION_ID = re.compile(r'[A-Z][A-Z0-9-]{0,31}')
FIELDS = ('id', 'decision', 'rationale', 'scope', 'supersedes', 'links')


def _text(value, limit=240):
    return (type(value) is str and 0 < len(value) <= limit and value.strip() == value
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def _reference(value, allow_directory=False):
    if type(value) is not str or not 1 <= len(value) <= 200:
        return False
    if allow_directory and value.endswith('/'):
        value = value[:-1]
    return bool(value) and lane_check._exact_path(value)


def _references(values, allow_directory):
    return (type(values) is list and len(values) <= MAX_REFS
            and all(_reference(value, allow_directory) for value in values)
            and len(set(values)) == len(values))


def _validate(raw):
    if type(raw) is not dict or raw.keys() != {'schema', 'decisions'} or raw['schema'] != SCHEMA:
        raise workflow.PreviewUnavailable('invalid_decision_log')
    rows = raw['decisions']
    if type(rows) is not list or len(rows) > MAX_DECISIONS:
        raise workflow.PreviewUnavailable('invalid_decision_log')
    seen = set()
    superseded_by = {}
    for index, row in enumerate(rows):
        if type(row) is not dict or set(row) != set(FIELDS):
            raise workflow.PreviewUnavailable('invalid_decision_log')
        identifier, decision, rationale = row['id'], row['decision'], row['rationale']
        scope, supersedes, links = row['scope'], row['supersedes'], row['links']
        if (type(identifier) is not str or DECISION_ID.fullmatch(identifier) is None or identifier in seen
                or not _text(decision) or not _text(rationale)
                or not isinstance(scope, list) or not 1 <= len(scope) <= MAX_REFS
                or not _references(scope, True) or not _references(links, False)
                or (supersedes is not None
                    and (type(supersedes) is not str or DECISION_ID.fullmatch(supersedes) is None
                         or supersedes == identifier or supersedes not in seen
                         or supersedes in superseded_by))):
            raise workflow.PreviewUnavailable('invalid_decision_log')
        if supersedes is not None:
            superseded_by[supersedes] = identifier
        seen.add(identifier)
    report = {'schema': REPORT_SCHEMA, 'decisions': [], 'active': [], 'superseded': []}
    for row in rows:
        successor = superseded_by.get(row['id'])
        status = 'superseded' if successor else 'active'
        report['decisions'].append({**row, 'status': status, 'superseded_by': successor})
        report[status].append(row['id'])
    return report


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.decisions-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(raw, indent=2, sort_keys=True) + '\n')
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _parse_args(argv):
    parser = argparse.ArgumentParser(description='Read or append project-local decision rationale.')
    commands = parser.add_subparsers(dest='action', required=True)
    report = commands.add_parser('report', help='Validate and summarize an existing decision log')
    report.add_argument('--file', required=True, type=Path, help='Decision JSON file')
    record = commands.add_parser('record', help='Validate and append one decision')
    record.add_argument('--file', required=True, type=Path, help='Decision JSON file')
    record.add_argument('--id', required=True, help='Stable decision ID')
    record.add_argument('--decision', required=True, help='What was decided')
    record.add_argument('--rationale', required=True, help='Why it was decided')
    record.add_argument('--scope', action='append', default=[], help='Relative path or directory scope')
    record.add_argument('--supersedes', default=None, help='Earlier decision ID this replaces')
    record.add_argument('--link', dest='links', action='append', default=[], help='Relative supporting path')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        if args.action == 'report':
            return _emit(_validate(workflow._read_preview_input(args.file, MAX_BYTES)))
        if args.file.exists():
            raw = workflow._read_preview_input(args.file, MAX_BYTES)
            if (type(raw) is not dict or raw.keys() != {'schema', 'decisions'} or raw['schema'] != SCHEMA
                    or type(raw['decisions']) is not list):
                raise workflow.PreviewUnavailable('invalid_decision_log')
        else:
            raw = {'schema': SCHEMA, 'decisions': []}
        _validate(raw)
        row = {'id': args.id, 'decision': args.decision, 'rationale': args.rationale,
               'scope': list(args.scope), 'supersedes': args.supersedes, 'links': list(args.links)}
        updated = {'schema': SCHEMA, 'decisions': [*raw['decisions'], row]}
        report = _validate(updated)
        _write(args.file, updated)
        return _emit(report)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2


def _emit(report):
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
