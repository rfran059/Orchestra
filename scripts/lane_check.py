"""Audit explicitly claimed paths before delegation or against a pinned commit.

This checks only the net Git tree difference. It does not sandbox workers,
inspect their worktrees, or attest to intermediate changes.
"""
import argparse
import json
from pathlib import Path
import re

from . import project_workflow as git


SCHEMA = 'orchestra.lane-check.v1'
EXIT = {'pass': 0, 'fail': 1, 'not_verified': 2}
MAX_PLAN_BYTES = 64 * 1024
MAX_LANES = 32
MAX_PLAN_PATHS = 1024
MAX_CHANGES = 4096
LANE_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}')
INVALID_PATH_CHAR = re.compile(r'[\x00-\x1f\ud800-\udfff\\:*?"<>|]')
WINDOWS_DEVICE = re.compile(r'(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])')


def _exact_path(path):
    if type(path) is not str or INVALID_PATH_CHAR.search(path) or len(path.encode('utf-8')) > 4096:
        return False
    for part in path.split('/'):
        if not part or part.endswith((' ', '.')) or part.casefold() == '.git':
            return False
        if WINDOWS_DEVICE.fullmatch(part.partition('.')[0].rstrip().casefold()):
            return False
    return True


def _read_plan(plan):
    raw = git._read_preview_input(plan, MAX_PLAN_BYTES)
    if type(raw) is not dict or raw.keys() != {'base', 'lanes'}:
        raise git.ScopeUnavailable('invalid_plan')
    base, lanes = raw['base'], raw['lanes']
    if type(base) is not str or not git.COMMIT_ID.fullmatch(base):
        raise git.ScopeUnavailable('invalid_base')
    if type(lanes) is not list or not 1 <= len(lanes) <= MAX_LANES:
        raise git.ScopeUnavailable('invalid_plan_lanes')

    claims, ids, path_count = {}, set(), 0
    for lane in lanes:
        if type(lane) is not dict or lane.keys() != {'id', 'paths'}:
            raise git.ScopeUnavailable('invalid_plan_lane')
        lane_id, paths = lane['id'], lane['paths']
        if type(lane_id) is not str or not LANE_ID.fullmatch(lane_id) or lane_id in ids:
            raise git.ScopeUnavailable('invalid_lane_id')
        ids.add(lane_id)
        if type(paths) is not list or not paths:
            raise git.ScopeUnavailable('invalid_plan_paths')
        path_count += len(paths)
        if path_count > MAX_PLAN_PATHS:
            raise git.ScopeUnavailable('plan_path_limit')
        for path in paths:
            if not _exact_path(path):
                raise git.ScopeUnavailable('invalid_plan_path')
            claims.setdefault(path.casefold(), []).append({'lane': lane_id, 'path': path})
    return base, ids, claims


def _verify_commit(repo, oid, role):
    if not git.COMMIT_ID.fullmatch(oid):
        raise git.ScopeUnavailable(f'invalid_{role}')
    reason = f'{role}_unavailable'
    result = git._git(repo, 'rev-parse', '--verify', '--end-of-options', f'{oid}^{{commit}}', failure=reason)
    if result.strip() != oid.encode('ascii'):
        raise git.ScopeUnavailable(reason)


def _changes(repo, base, head):
    if git._git(repo, 'merge-base', base, head, absent_ok=True).strip() != base.encode('ascii'):
        raise git.ScopeUnavailable('base_not_ancestor')
    # Do not infer renames: separate A/D records cover both endpoints even
    # when similarity heuristics would miss or mispair them.
    records = git._records(git._git(
        repo, 'diff-tree', '--no-commit-id', '-r', '--name-status', '-z', '--no-relative',
        '--no-renames', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none', base, head, '--',
    ))
    rows = {}
    for code in records:
        if code not in (b'A', b'D', b'M', b'T'):
            raise git.ScopeUnavailable('invalid_git_output')
        path = git._path(next(records, b''))
        if not _exact_path(path) or path in rows:
            raise git.ScopeUnavailable('ambiguous_git_path')
        if len(rows) == MAX_CHANGES:
            raise git.ScopeUnavailable('change_limit')
        rows[path] = code.decode('ascii')
    return [{'path': path, 'status': rows[path]} for path in sorted(rows)]


def _outside_paths(changes, claims, lane):
    outside, seen = [], {}
    for row in changes:
        path = row['path']
        key = path.casefold()
        claim = claims.get(key, [None])[0]
        if (claim is not None and claim['path'] != path) or seen.setdefault(key, path) != path:
            raise git.ScopeUnavailable('ambiguous_paths')
        if claim is None or claim['lane'] != lane:
            outside.append(path)
    return outside


def _report(lane=None, head=None):
    mode = 'return' if lane is not None or head is not None else 'preflight'
    return {'schema': SCHEMA, 'mode': mode, 'status': 'not_verified', 'reason': None,
            'base': None, 'lane': lane, 'head': head, 'overlaps': [], 'changes': [], 'outside_paths': []}


def check(repo, plan, *, lane=None, head=None):
    report = _report(lane, head)
    try:
        if (lane is None) != (head is None):
            raise git.ScopeUnavailable('lane_head_pair_required')
        base, ids, claims = _read_plan(plan)
        report['base'] = base
        if lane is not None and lane not in ids:
            raise git.ScopeUnavailable('unknown_lane')
        # Trust local Git scope before reporting a plan-level overlap: an
        # unavailable repository or commit is not verified, not a lane fail.
        repo = git._worktree_root(repo)
        _verify_commit(repo, base, 'base')
        if head is not None:
            _verify_commit(repo, head, 'head')
        overlaps = [group for group in claims.values() if len(group) > 1]
        report['overlaps'] = overlaps
        if any(len({claim['path'] for claim in group}) > 1 for group in overlaps):
            raise git.ScopeUnavailable('ambiguous_paths')
        if overlaps:
            return {**report, 'status': 'fail', 'reason': 'overlapping_paths'}

        if head is None:
            return {**report, 'status': 'pass', 'reason': 'disjoint_paths'}
        report['changes'] = _changes(repo, base, head)
        outside = _outside_paths(report['changes'], claims, lane)
        if outside:
            return {**report, 'status': 'fail', 'reason': 'out_of_scope', 'outside_paths': outside}
        return {**report, 'status': 'pass', 'reason': 'within_lane'}
    except (git.ScopeUnavailable, git.PreviewUnavailable) as exc:
        return {**report, 'reason': str(exc)}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parse_args(argv):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--repo', type=Path, required=True, action='append', help='Git worktree root')
    parser.add_argument('--plan', type=Path, required=True, action='append',
                        help='JSON file with base (full commit ID) and lanes (list of {id, paths})')
    parser.add_argument('--lane', action='append', help='lane ID to audit; requires --head')
    parser.add_argument('--head', action='append', help='full returned commit ID; requires --lane')
    args = vars(parser.parse_args(argv))
    if any(values is not None and len(values) != 1 for values in args.values()):
        parser.error('arguments must not be repeated')
    return {name: values[0] if values else None for name, values in args.items()}


def main(argv=None):
    try:
        args = _parse_args(argv)
    except ValueError:
        report = {**_report(), 'reason': 'invalid_arguments'}
    else:
        report = check(**args)
    print(json.dumps(report))
    return EXIT[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
