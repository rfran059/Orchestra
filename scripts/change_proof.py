"""Check structural proof coverage for one exact base-to-candidate Git diff.

This is an advisory coverage report, not admission authority and not a test
verdict. It resolves two full local commit IDs, compares their committed tree
difference with a caller-supplied path scope, and reviews caller-supplied check
outcomes and provenance pointers. It never runs check commands, reads
provenance targets, commits, fetches, installs, contacts a provider, or changes
workflow state.

Plan schema: orchestra.change-proof-plan.v1
    {
      "schema": "orchestra.change-proof-plan.v1",
      "base": "<full 40- or 64-character lowercase commit ID>",
      "candidate": "<full 40- or 64-character lowercase commit ID>",
      "scope": ["relative/path.txt"],
      "risk": {
        "label": "low | medium | high",
        "rationale": "Short nonblank explanation.",
        "requirements": ["R-001"]
      },
      "checks": [
        {
          "id": "focused-tests",
          "outcome": "passed | failed | unverified",
          "provenance": null or {
            "reference": "Caller-supplied evidence pointer (not opened)",
            "commit": "<full candidate commit ID>"
          }
        }
      ]
    }

Statuses and exits:
  covered (0): the declared scope exactly covers the observed no-rename diff,
    every recorded check passed, and each pass/failure provenance is bound to
    the exact candidate commit. This means structural coverage only.
  fail (1): omitted changes, stale scope claims, stale provenance commits,
    unverified/failed checks, or missing provenance visibly block coverage.
  not_verified (2): unreadable/malformed/oversized plan, invalid scope paths,
    ambiguous casefold paths, missing or non-ancestor commits, or Git refused
    the inventory.

Adds, deletes, and renames are compared as literal no-rename paths; both sides
of a rename must be declared. Recorded check outcomes and provenance are
caller-supplied claims, not proof that any historical check executed. The
depository example file is a shape example; replace its commit IDs, scope, and
provenance with values from a real local checkout.
"""
import argparse
import json
from pathlib import Path
import re

from . import project_workflow as git


SCHEMA = 'orchestra.change-proof-plan.v1'
REPORT_SCHEMA = 'orchestra.change-proof.v1'
EXIT = {'covered': 0, 'fail': 1, 'not_verified': 2}
MAX_PLAN_BYTES = 64 * 1024
MAX_SCOPE_PATHS = 1024
MAX_CHECKS = 32
MAX_REQUIREMENTS = 32
MAX_CHANGES = 4096
RISK_LABELS = frozenset({'low', 'medium', 'high'})
CHECK_OUTCOMES = frozenset({'passed', 'failed', 'unverified'})
CHECK_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}')
REQUIREMENT_ID = re.compile(r'R-\d{3}')
INVALID_PATH_CHAR = re.compile(r'[\x00-\x1f\ud800-\udfff\\:*?"<>|]')
WINDOWS_DEVICE = re.compile(r'(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])')
LIMITATIONS = [
    'Structural and observed Git scope only; no check command is executed.',
    'Check outcomes and provenance references are caller-supplied and are not opened, verified, or authenticated.',
    'A covered report does not prove a historical check ran and is not a test verdict or authorization.',
    'Only the committed base-to-candidate tree difference is observed; uncommitted, ignored, and submodule-internal changes are out of scope.',
    'Adds, deletes, and renames use literal no-rename paths; both sides of a rename must be declared.',
    'No commit, checkout, install, network request, provider call, workflow change, or profile access is performed.',
]


def _invalid(reason='invalid_plan'):
    raise git.ScopeUnavailable(reason)


def _exact_path(path):
    if type(path) is not str or INVALID_PATH_CHAR.search(path) or len(path.encode('utf-8')) > 4096:
        return False
    for part in path.split('/'):
        if not part or part.endswith((' ', '.')) or part.casefold() == '.git':
            return False
        if WINDOWS_DEVICE.fullmatch(part.partition('.')[0].rstrip().casefold()):
            return False
    return True


def _text(value, limit):
    if (type(value) is not str or not 1 <= len(value) <= limit
            or value.strip() != value or not value.isprintable()):
        _invalid()
    try:
        value.encode('utf-8')
    except UnicodeError as exc:
        raise git.ScopeUnavailable('invalid_plan') from exc
    return value


def _provenance(raw):
    if raw is None:
        return None
    if type(raw) is not dict or raw.keys() != {'reference', 'commit'}:
        _invalid()
    reference = _text(raw['reference'], 240)
    commit = raw['commit']
    if type(commit) is not str or not git.COMMIT_ID.fullmatch(commit):
        _invalid()
    return {'reference': reference, 'commit': commit}


def _check_row(raw, seen):
    if type(raw) is not dict or raw.keys() != {'id', 'outcome', 'provenance'}:
        _invalid()
    identifier, outcome = raw['id'], raw['outcome']
    if type(identifier) is not str or not CHECK_ID.fullmatch(identifier):
        _invalid()
    if identifier.casefold() in seen:
        _invalid('duplicate_check_id')
    seen.add(identifier.casefold())
    if type(outcome) is not str or outcome not in CHECK_OUTCOMES:
        _invalid()
    return {'id': identifier, 'outcome': outcome, 'provenance': _provenance(raw['provenance'])}


def _read_plan(plan):
    raw = git._read_preview_input(plan, MAX_PLAN_BYTES)
    expected = {'schema', 'base', 'candidate', 'scope', 'risk', 'checks'}
    if type(raw) is not dict or raw.keys() != expected:
        _invalid()
    if raw['schema'] != SCHEMA:
        _invalid()
    base, candidate = raw['base'], raw['candidate']
    for oid in (base, candidate):
        if type(oid) is not str or not git.COMMIT_ID.fullmatch(oid):
            _invalid()

    risk = raw['risk']
    if type(risk) is not dict or risk.keys() != {'label', 'rationale', 'requirements'}:
        _invalid()
    if type(risk['label']) is not str or risk['label'] not in RISK_LABELS:
        _invalid()
    rationale = _text(risk['rationale'], 500)
    requirements = risk['requirements']
    if type(requirements) is not list or not 1 <= len(requirements) <= MAX_REQUIREMENTS:
        _invalid()
    seen_requirements = set()
    for requirement in requirements:
        if (type(requirement) is not str or not REQUIREMENT_ID.fullmatch(requirement)
                or requirement in seen_requirements):
            _invalid()
        seen_requirements.add(requirement)

    scope = raw['scope']
    if type(scope) is not list or len(scope) > MAX_SCOPE_PATHS:
        _invalid('invalid_scope_path')
    seen_scope, folded_scope = set(), set()
    for path in scope:
        if not _exact_path(path):
            _invalid('invalid_scope_path')
        if path in seen_scope:
            _invalid('duplicate_scope_path')
        if path.casefold() in folded_scope:
            _invalid('ambiguous_paths')
        seen_scope.add(path)
        folded_scope.add(path.casefold())

    checks = raw['checks']
    if type(checks) is not list or not 1 <= len(checks) <= MAX_CHECKS:
        _invalid()
    seen_checks = set()
    checked = [_check_row(item, seen_checks) for item in checks]
    return {'base': base, 'candidate': candidate, 'scope': list(scope),
            'risk': {'label': risk['label'], 'rationale': rationale, 'requirements': list(requirements)},
            'checks': checked}


def _verify_commit(repo, oid, role):
    if not git.COMMIT_ID.fullmatch(oid):
        _invalid()
    reason = f'{role}_unavailable'
    result = git._git(repo, 'rev-parse', '--verify', '--end-of-options', f'{oid}^{{commit}}',
                      failure=reason)
    if result.strip() != oid.encode('ascii'):
        raise git.ScopeUnavailable(reason)


def _changes(repo, base, candidate):
    if git._git(repo, 'merge-base', base, candidate, absent_ok=True).strip() != base.encode('ascii'):
        raise git.ScopeUnavailable('base_not_ancestor')
    # Never infer renames: separate A/D records cover both endpoints even when
    # similarity heuristics would miss or mispair them.
    records = git._records(git._git(
        repo, 'diff-tree', '--no-commit-id', '-r', '--name-status', '-z', '--no-relative',
        '--no-renames', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
        base, candidate, '--',
    ))
    rows, folded = {}, {}
    for code in records:
        if code not in (b'A', b'D', b'M', b'T'):
            raise git.ScopeUnavailable('invalid_git_output')
        path = git._path(next(records, b''))
        if not _exact_path(path):
            raise git.ScopeUnavailable('unsupported_git_path')
        if path in rows:
            raise git.ScopeUnavailable('ambiguous_git_path')
        key = path.casefold()
        if key in folded and folded[key] != path:
            raise git.ScopeUnavailable('ambiguous_paths')
        folded[key] = path
        if len(rows) == MAX_CHANGES:
            raise git.ScopeUnavailable('change_limit')
        rows[path] = code.decode('ascii')
    return [{'path': path, 'status': rows[path]} for path in sorted(rows)]


def _report():
    return {
        'schema': REPORT_SCHEMA,
        'status': 'not_verified',
        'reason': None,
        'reasons': [],
        'base': None,
        'candidate': None,
        'risk': None,
        'declared_scope': [],
        'actual_changes': [],
        'omitted_paths': [],
        'unmatched_paths': [],
        'checks': [],
        'checks_run': False,
        'evidence': 'local_git_scope_and_recorded_outcomes_only',
        'authorization': 'none',
        'limitations': list(LIMITATIONS),
    }


def _add_reason(reasons, reason):
    if reason not in reasons:
        reasons.append(reason)


def check(repo, plan):
    """Return an advisory coverage report, or a visible refusal reason."""
    report = _report()
    try:
        parsed = _read_plan(plan)
        report.update(base=parsed['base'], candidate=parsed['candidate'],
                      risk=parsed['risk'], declared_scope=parsed['scope'])
        root = git._worktree_root(repo)
        _verify_commit(root, parsed['base'], 'base')
        _verify_commit(root, parsed['candidate'], 'candidate')
        changes = _changes(root, parsed['base'], parsed['candidate'])
        report['actual_changes'] = changes

        actual_paths = [row['path'] for row in changes]
        actual_set, scope_set = set(actual_paths), set(parsed['scope'])
        actual_folded = {path.casefold(): path for path in actual_paths}
        for path in parsed['scope']:
            other = actual_folded.get(path.casefold())
            if other is not None and other != path:
                raise git.ScopeUnavailable('ambiguous_paths')

        omitted = [path for path in actual_paths if path not in scope_set]
        unmatched = [path for path in parsed['scope'] if path not in actual_set]
        report['omitted_paths'] = omitted
        report['unmatched_paths'] = unmatched
        reasons = []
        if omitted:
            _add_reason(reasons, 'omitted_changes')
        if unmatched:
            _add_reason(reasons, 'stale_scope_claims')

        rows = []
        for item in parsed['checks']:
            outcome, provenance = item['outcome'], item['provenance']
            issues = []
            if outcome == 'unverified':
                issues.append('unverified')
                _add_reason(reasons, 'check_unverified')
            elif outcome == 'failed':
                issues.append('failed')
                _add_reason(reasons, 'check_failed')
            if outcome in ('passed', 'failed') and provenance is None:
                issues.append('missing_provenance')
                _add_reason(reasons, 'missing_provenance')
            if provenance is not None and provenance['commit'] != parsed['candidate']:
                issues.append('stale_provenance')
                _add_reason(reasons, 'stale_provenance')
            rows.append({'id': item['id'], 'outcome': outcome, 'provenance': provenance,
                         'issues': issues})
        report['checks'] = rows
        if reasons:
            report.update(status='fail', reason=reasons[0], reasons=reasons)
        else:
            report.update(status='covered', reason=None, reasons=[])
        return report
    except (git.ScopeUnavailable, git.PreviewUnavailable) as exc:
        reason = str(exc)
        report.update(status='not_verified', reason=reason, reasons=[reason])
        return report


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parse_args(argv):
    parser = _Parser(description=__doc__.splitlines()[0], allow_abbrev=False,
                     epilog='Exit 0 means structurally covered, 1 means visible coverage failure, '
                            'and 2 means the plan or Git inventory could not be verified.')
    parser.add_argument('--repo', type=Path, required=True, action='append', help='Git worktree root')
    parser.add_argument('--plan', type=Path, required=True, action='append',
                        help='Bounded UTF-8 JSON change-proof plan')
    args = vars(parser.parse_args(argv))
    if any(values is not None and len(values) != 1 for values in args.values()):
        parser.error('arguments must not be repeated')
    return {name: values[0] if values else None for name, values in args.items()}


def main(argv=None):
    try:
        args = _parse_args(argv)
    except ValueError:
        report = _report()
        report.update(reason='invalid_arguments', reasons=['invalid_arguments'])
    else:
        report = check(**args)
    print(json.dumps(report, indent=2, sort_keys=True))
    return EXIT[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
