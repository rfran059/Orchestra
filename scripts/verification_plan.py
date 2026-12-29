"""Recommend Orchestra verification lanes from Git scope without running checks."""
import argparse
import json
from pathlib import Path

from .project_workflow import (
    ScopeUnavailable, _git, _reject_nonfinite_json, _unique_keys, collect_scope, committed_scope,
)

SCHEMA = 'orchestra.verification-plan.v1'
TRUSTED_SCHEMA = 'orchestra.verification-plan.v2'
PROOF_FLOOR_PATH = '.orchestra/proof-floor.json'
PROOF_FLOOR_SCHEMA = 'orchestra.proof-floor.v1'
PROOF_FLOOR_MAX_BYTES = 16 * 1024
TRUSTED_BASE_REASONS = {
    'invalid_base': 'invalid_trusted_base',
    'base_unavailable': 'trusted_base_unavailable',
    'base_not_ancestor': 'trusted_base_not_ancestor',
}
PORTABLE = ('--require-react', '--require-api')
HOST_GROUPS = {
    'routing': ('--classified-admission', '--bound-start-gate', '--bound-start-ipc',
                '--bound-start-loopback', '--ordered-steps', '--bound-outcomes'),
    'operator': ('--timeline-render', '--workflow-lifecycle', '--rollback-rehearsal'),
    'context': ('--context-budget',),
}
PORTABLE_LANES = {f'portable.{flag[2:]}': flag for flag in PORTABLE}
HOST_LANES = {f'host.{flag[2:]}': flag for flags in HOST_GROUPS.values() for flag in flags}
LANES = {**PORTABLE_LANES, **HOST_LANES}
ROUTING = frozenset({'engine/admission_identity.py', 'engine/arguments.py', 'engine/policy.py'})
OPERATOR = frozenset({'dashboard/manifest.json', 'engine/private_backup.py'})
ROUTE_UI = frozenset({'dashboard/plugin_api.py', 'desktop/plugin.js'})
WORKFLOW_CONTEXT = frozenset({'engine/workflow.py', 'engine/workflow_store.py', 'skills/workflow/SKILL.md'})
CHECKOUT_ONLY = frozenset({'AGENTS.md', 'README.md', 'LICENSE', 'scripts/project_workflow.py',
                           'scripts/checkout_binding.py', 'scripts/prove_test.py',
                           'scripts/verification_plan.py', 'tests/test_verification_plan.py'})


def groups_for(path):
    if path in CHECKOUT_ONLY or path.startswith('docs/') and path.endswith('.md'):
        return ()
    if path in ROUTING or path in ROUTE_UI:
        # The hosted routing checks exercise the API and render loopback/outcome snapshots.
        return ('routing', 'operator')
    if path in OPERATOR:
        return ('operator',)
    if path in WORKFLOW_CONTEXT:
        # The context gate measures the deferred skill, tool schema, and workflow catalog.
        return ('operator', 'context')
    # Host wiring, shared storage, tests, and unknown paths can cross boundaries.
    return HOST_GROUPS.keys()


def _proof_floor_blob(repo, trusted_base):
    entry = _git(repo, 'ls-tree', '--full-tree', '-lz', trusted_base, '--', PROOF_FLOOR_PATH,
                 failure='trusted_floor_unreadable')
    if not entry:
        raise ScopeUnavailable('trusted_floor_missing')
    header, _, path = entry.partition(b'\t')
    fields = header.split()
    if (path != PROOF_FLOOR_PATH.encode('ascii') + b'\0' or len(fields) != 4
            or fields[0] not in (b'100644', b'100755') or fields[1] != b'blob' or not fields[3].isdigit()):
        raise ScopeUnavailable('trusted_floor_invalid')
    _, _, oid, size = fields
    if int(size) > PROOF_FLOOR_MAX_BYTES:
        raise ScopeUnavailable('trusted_floor_too_large')
    # Read the immutable blob by ID only after checking its size; never apply working-tree filters.
    raw = _git(repo, 'cat-file', 'blob', oid.decode('ascii'), failure='trusted_floor_unreadable')
    if len(raw) != int(size):
        raise ScopeUnavailable('trusted_floor_unreadable')
    return raw


def _read_proof_floor(repo, trusted_base):
    raw = _proof_floor_blob(repo, trusted_base)
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys, parse_constant=_reject_nonfinite_json)
    except (ValueError, RecursionError) as exc:
        raise ScopeUnavailable('trusted_floor_invalid') from exc
    if (not isinstance(data, dict) or set(data) != {'schema', 'required_lanes'}
            or data['schema'] != PROOF_FLOOR_SCHEMA):
        raise ScopeUnavailable('trusted_floor_invalid')
    lanes = data['required_lanes']
    if (not isinstance(lanes, list) or not 0 < len(lanes) <= len(LANES)
            or any(not isinstance(lane, str) or lane not in LANES for lane in lanes)
            or len(set(lanes)) != len(lanes)):
        raise ScopeUnavailable('trusted_floor_invalid')
    return set(lanes)


def _apply_trusted_floor(repo, result, trusted_base, trusted_scope):
    reasons = result['reasons']
    floor = set()
    if not trusted_scope['complete']:
        reason = trusted_scope['reason']
        reasons.append(TRUSTED_BASE_REASONS.get(reason, f'trusted_scope_{reason}'))
    elif trusted_scope['head'] != result['head']:
        reasons.append('trusted_scope_head_changed')
    else:
        try:
            floor = _read_proof_floor(repo, trusted_base)
        except ScopeUnavailable as exc:
            reasons.append(str(exc))

    candidate_flags = set(result['portable'] + result['host'])
    lanes = {} if reasons else {
        lane: (['candidate_scope'] if flag in candidate_flags else []) + (['trusted_floor'] if lane in floor else [])
        for lane, flag in LANES.items() if flag in candidate_flags or lane in floor
    }
    result.update(schema=TRUSTED_SCHEMA, trusted_base=trusted_base, lanes=lanes,
                  status='not_verified' if reasons else 'planned',
                  portable=[flag for lane, flag in PORTABLE_LANES.items() if lane in lanes],
                  host=[flag for lane, flag in HOST_LANES.items() if lane in lanes])
    if reasons:
        result['host_by_group'] = {}


def plan(repo, *, base=None, trusted_base=None):
    """Recommend lanes from observed Git changes, optionally adding a trusted commit's proof floor.

    If no separate scope base is supplied, use the trusted base for the committed range too.
    """
    working = collect_scope(repo)
    scope_base = base if base is not None else trusted_base
    committed = committed_scope(repo, scope_base) if scope_base is not None else None
    reasons = list(working['reasons'])
    if working['omitted_rows']:
        reasons.append('working_scope_truncated')
    if working['complete'] and working['counts']['conflicted']:
        reasons.append('working_scope_conflicted')
    if committed is not None:
        if not committed['complete']:
            if scope_base != trusted_base:
                reasons.append(committed['reason'])
        elif committed['omitted_rows']:
            reasons.append('committed_scope_truncated')
    working_paths = sorted({row[key] for row in working['rows'] for key in ('path', 'original_path') if key in row})
    committed_paths = sorted({row['path'] for row in committed['rows']}) if committed is not None else []
    by_group = {group: [] for group in HOST_GROUPS}
    if not reasons:
        for path in sorted(set(committed_paths) | set(working_paths)):
            for group in groups_for(path):
                by_group[group].append(path)
    result = {
        'schema': SCHEMA, 'status': 'not_verified' if reasons else 'planned', 'reasons': reasons,
        'base': None if committed is None else committed['base'],
        'head': None if committed is None else committed['head'],
        'working_paths': working_paths, 'committed_paths': committed_paths,
        'portable': [] if reasons else list(PORTABLE),
        'host': [flag for group, flags in HOST_GROUPS.items() if by_group[group] for flag in flags],
        'host_by_group': {group: paths for group, paths in by_group.items() if paths},
        'checks_run': False,
    }
    if trusted_base is not None:
        trusted_scope = committed if scope_base == trusted_base else committed_scope(repo, trusted_base)
        _apply_trusted_floor(repo, result, trusted_base, trusted_scope)
    return result


def _show(result):
    if result['status'] == 'not_verified':
        print(f"NOT VERIFIED: {', '.join(result['reasons'])}. No verification recommendation.")
    else:
        print('Recommended commands (run from the Orchestra checkout):')
        print('  python -B scripts/verify.py ' + ' '.join(result['portable']))
        if result['host']:
            print('  python -B scripts/verify.py --host-source HERMES_FIXTURE ' + ' '.join(result['host']))
            print('  Replace HERMES_FIXTURE with the path to the pinned disposable Hermes checkout.')
            for group, paths in result['host_by_group'].items():
                print(f'  {group}: ' + ', '.join(json.dumps(path) for path in paths))
        if 'trusted_base' in result:
            print(f"Trusted proof floor: {result['trusted_base']}:{PROOF_FLOOR_PATH}")
            for lane, reasons in result['lanes'].items():
                print(f"  {lane}: {', '.join(reasons)}")
    print('No checks ran. This is not a verification verdict or authorization.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog='Git scope excludes ignored files and submodule internals.')
    parser.add_argument('--repo', type=Path, default=Path('.'), metavar='CHECKOUT')
    parser.add_argument('--base', metavar='COMMIT', help='also inspect the committed range from this full ancestor commit')
    parser.add_argument('--trusted-base', metavar='COMMIT',
                        help=f'add the proof floor from {PROOF_FLOOR_PATH} in this full ancestor commit '
                             '(also the scope base unless --base is given)')
    parser.add_argument('--json', action='store_true', help='print a machine-readable recommendation or scope error')
    args = parser.parse_args(argv)
    result = plan(args.repo, base=args.base, trusted_base=args.trusted_base)
    if args.json:
        print(json.dumps(result, separators=(',', ':')))
    else:
        _show(result)
    return 0 if result['status'] == 'planned' else 2


if __name__ == '__main__':
    raise SystemExit(main())
