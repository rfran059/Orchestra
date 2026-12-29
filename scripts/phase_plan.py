"""Preview dependency-aware slice status without scheduling any work.

The plan is an explicit declaration of file boundaries, prerequisites, and
proof predicates. Completed predicates come from the command line; this tool
never runs a predicate, dispatches a worker, or writes workflow state.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import lane_check
from . import project_workflow as workflow


SCHEMA = 'orchestra.phase-plan.v1'
REPORT_SCHEMA = 'orchestra.phase-plan-report.v1'
MAX_BYTES = 64 * 1024
MAX_SLICES = 32
MAX_PATHS = 128
MAX_PROOF = 8
SLICE_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}')


def _text(value, limit=240):
    return (type(value) is str and 0 < len(value) <= limit and value.strip() == value
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def _unique_texts(values, limit, max_items):
    if type(values) is not list or not 1 <= len(values) <= max_items:
        return None
    if any(not _text(value, limit) for value in values) or len(set(values)) != len(values):
        return None
    return values


def plan(raw, completed=()):
    if type(raw) is not dict or raw.keys() != {'schema', 'slices'} or raw['schema'] != SCHEMA:
        raise workflow.PreviewUnavailable('invalid_phase_plan')
    rows = raw['slices']
    if type(rows) is not list or not 1 <= len(rows) <= MAX_SLICES:
        raise workflow.PreviewUnavailable('invalid_phase_plan')

    parsed = []
    ids = set()
    for row in rows:
        if type(row) is not dict or row.keys() != {'id', 'paths', 'depends_on', 'proof'}:
            raise workflow.PreviewUnavailable('invalid_phase_plan')
        identifier, paths, depends, proof = row['id'], row['paths'], row['depends_on'], row['proof']
        if (type(identifier) is not str or SLICE_ID.fullmatch(identifier) is None or identifier in ids
                or type(paths) is not list or not 1 <= len(paths) <= MAX_PATHS
                or any(not lane_check._exact_path(path) for path in paths) or len(set(paths)) != len(paths)
                or type(depends) is not list
                or any(type(dep) is not str for dep in depends)
                or len(set(depends)) != len(depends)):
            raise workflow.PreviewUnavailable('invalid_phase_plan')
        checked_proof = _unique_texts(proof, 240, MAX_PROOF)
        if checked_proof is None:
            raise workflow.PreviewUnavailable('invalid_phase_plan')
        ids.add(identifier)
        parsed.append({'id': identifier, 'paths': list(paths), 'depends_on': list(depends),
                       'proof': list(checked_proof)})

    if any(type(item) is not str or item not in ids for item in completed):
        raise workflow.PreviewUnavailable('invalid_completed_predicate')
    completed = set(completed)
    graph = {item['id']: item['depends_on'] for item in parsed}
    for identifier, depends in graph.items():
        if identifier in depends or any(dep not in ids for dep in depends):
            raise workflow.PreviewUnavailable('invalid_phase_plan')
    visiting, visited = set(), set()

    def visit(identifier):
        if identifier in visiting:
            raise workflow.PreviewUnavailable('invalid_phase_cycle')
        if identifier in visited:
            return
        visiting.add(identifier)
        for dependency in graph[identifier]:
            visit(dependency)
        visiting.remove(identifier)
        visited.add(identifier)

    for identifier in graph:
        visit(identifier)

    report = {'schema': REPORT_SCHEMA, 'slices': [], 'ready': [], 'blocked': [], 'complete': []}
    for item in parsed:
        waiting = [dep for dep in item['depends_on'] if dep not in completed]
        if item['id'] in completed:
            status = 'complete'
        elif waiting:
            status = 'blocked'
        else:
            status = 'ready'
        report['slices'].append({**item, 'status': status, 'waiting_on': waiting})
        report[status].append(item['id'])
    return report


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Preview ready and blocked phase slices from a declared dependency plan.',
    )
    parser.add_argument('--plan', required=True, type=Path, help='UTF-8 JSON phase plan')
    parser.add_argument('--completed', action='append', default=[], metavar='SLICE_ID',
                        help='A slice whose proof predicate is complete (repeatable)')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        raw = workflow._read_preview_input(args.plan, MAX_BYTES)
        report = plan(raw, args.completed)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
