"""Checkout-only project workflow commands; no Hermes runtime dependency."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import monotonic_ns

if __package__:
    from . import checkout_binding, harness_doctor
else:
    import checkout_binding
    import harness_doctor
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.workflow import catalog


SCOPE_SCHEMA = 'orchestra.change-scope.v1'
EVIDENCE_SCHEMA = 'orchestra.check-evidence.v1'
EVIDENCE_STATUS_SCHEMA = 'orchestra.check-evidence-status.v1'
EVIDENCE_BUNDLE_SCHEMA = 'orchestra.check-evidence-bundle.v1'
CHECK_SUITE_SCHEMA = 'orchestra.check-suite.v1'
CHECK_SUITE_PLAN_SCHEMA = 'orchestra.check-suite-plan.v1'
EVIDENCE_PREVIEW_SCHEMA = 'orchestra.check-evidence-preview.v1'
PLAYBOOK_CHOICE_SCHEMA = 'orchestra.playbook-choice.v1'
REVIEW_WORKSHEET_SCHEMA = 'orchestra.review-worksheet.v1'
BASE_REVIEW_SCHEMA = 'orchestra.review-worksheet.v2'
COMMIT_ID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
CHECK_KINDS = ('test', 'build', 'lint')
EVIDENCE_EXIT = {'pass': 0, 'fail': 1, 'not_verified': 2, 'blocked': 2}
EVIDENCE_STATUS_EXIT = {'matches': 0, 'stale': 1, 'unverified': 2}
MAX_EVIDENCE_BYTES = 64 * 1024
MAX_BUNDLE_BYTES = 256 * 1024
MAX_BUNDLE_RECORDS = 32
PLAYBOOK_INTENTS = {
    'investigate': ('investigate a question', 'Gather and corroborate evidence before recommending a change.'),
    'feature': ('add a feature', 'Define and verify new behavior.'),
    'bugfix': ('fix a defect', 'Reproduce a defect and restore intended behavior.'),
    'refactor': ('refactor without changing behavior', 'Improve structure while preserving behavior.'),
    'ship': ('prepare a release', 'Review release evidence and prepare a rollback plan.'),
    'artifact': ('review a deliverable', 'Review a finished document, design, or other deliverable against its requirements.'),
}
ROW_LIMIT = 100
GIT_TIMEOUT = 60
GIT_OUTPUT_LIMIT = 16 * 1024 * 1024
PROCESS_ENV_KEYS = frozenset({'PATH', 'HOME', 'USERPROFILE', 'XDG_CONFIG_HOME', 'SYSTEMROOT',
                              'SYSTEMDRIVE', 'COMSPEC', 'PATHEXT', 'WINDIR', 'TMPDIR', 'TEMP', 'TMP'})


class ScopeUnavailable(Exception):
    """A stable reason code for an inventory that could not be completed."""


def _process_env():
    return {key: value for key, value in os.environ.items() if key.upper() in PROCESS_ENV_KEYS}


def _git(repo, *args, data=None, absent_ok=False, failure='git_failed', extra_env=None):
    # Keep the normal config/ignore rules but don't inherit another command's
    # Git repo, index, config injection, credentials, or transport overrides.
    env = _process_env()
    env.update(GIT_TERMINAL_PROMPT='0', LC_ALL='C')
    if extra_env:
        env.update(extra_env)
    try:
        result = subprocess.run([
            'git', '--no-optional-locks', '--no-lazy-fetch', '--no-replace-objects', '-c', 'core.fsmonitor=false',
            '-c', 'core.untrackedCache=false', '-c', 'status.showStash=false', '-C', str(repo), *args,
        ], input=data if data is not None else b'', capture_output=True, env=env, timeout=GIT_TIMEOUT)
    except FileNotFoundError as exc:
        raise ScopeUnavailable('git_missing') from exc
    except subprocess.TimeoutExpired as exc:
        raise ScopeUnavailable('git_timeout') from exc
    except OSError as exc:
        raise ScopeUnavailable(failure) from exc
    if result.returncode == 1 and absent_ok and not result.stdout and not result.stderr:
        return b''
    if result.returncode != 0:
        raise ScopeUnavailable(failure)
    if result.stderr:
        # Git may exit successfully despite an unreadable directory or an incomplete scan.
        raise ScopeUnavailable('git_warning')
    if len(result.stdout) > GIT_OUTPUT_LIMIT:
        raise ScopeUnavailable('git_output_limit')
    return result.stdout


def _records(raw):
    if raw and not raw.endswith(b'\0'):
        raise ScopeUnavailable('invalid_git_output')
    return iter(raw.split(b'\0')[:-1])


def _path(raw):
    if not raw:
        raise ScopeUnavailable('invalid_git_output')
    # Preserve non-UTF-8 Git paths reversibly as surrogate escapes in JSON.
    return raw.decode('utf-8', errors='surrogateescape')


def _parse_status(raw):
    counts = dict(staged=0, unstaged=0, untracked=0, conflicted=0)
    rows = []
    total = 0
    records = _records(raw)
    for record in records:
        kind = record[:2]
        if kind == b'? ':
            row = {'path': _path(record[2:]), 'untracked': True}
            counts['untracked'] += 1
        elif kind in (b'1 ', b'2 ', b'u '):
            split_at = {b'1 ': 8, b'2 ': 9, b'u ': 10}[kind]
            fields = record.split(b' ', split_at)
            if len(fields) != split_at + 1 or len(fields[1]) != 2 or any(c not in b'.MTADRCU' for c in fields[1]):
                raise ScopeUnavailable('invalid_git_output')
            index, worktree = fields[1].decode('ascii')
            row = {'path': _path(fields[-1]), 'index': index, 'worktree': worktree}
            if kind == b'2 ':
                row['original_path'] = _path(next(records, b''))
            if kind == b'u ':
                row['conflicted'] = True
                counts['conflicted'] += 1
            else:
                counts['staged'] += index != '.'
                counts['unstaged'] += worktree != '.'
        else:
            raise ScopeUnavailable('invalid_git_output')
        total += 1
        if len(rows) < ROW_LIMIT:
            rows.append(row)
    return counts, rows, total - len(rows)


def _check_filters(repo, paths):
    if not paths:
        return
    # A configured driver is common (e.g. Git LFS). Refuse only if Git can
    # apply it to a tracked path during the inventory.
    filters = _git(repo, 'config', '--null', '--name-only', '--get-regexp',
                   r'^filter\..*\.(clean|process)$', absent_ok=True)
    drivers = {key.split(b'.', 1)[1].rsplit(b'.', 1)[0] for key in _records(filters)}
    if not drivers:
        return
    data = b'\0'.join(paths) + b'\0'
    attrs = _records(_git(repo, 'check-attr', '-z', '--stdin', 'filter', data=data))
    for path in paths:
        if next(attrs, None) != path or next(attrs, None) != b'filter':
            raise ScopeUnavailable('invalid_git_output')
        value = next(attrs, None)
        if value is None:
            raise ScopeUnavailable('invalid_git_output')
        if value in drivers:
            raise ScopeUnavailable('external_filters_configured')
    if next(attrs, None) is not None:
        raise ScopeUnavailable('invalid_git_output')


def _worktree_root(repo):
    try:
        repo = Path(repo).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ScopeUnavailable('not_worktree_root') from exc
    if not repo.is_dir() or _git(repo, 'rev-parse', '--is-inside-work-tree', '--show-prefix',
                                 failure='not_worktree_root').splitlines() != [b'true', b'']:
        raise ScopeUnavailable('not_worktree_root')
    return repo


def collect_scope(repo):
    """Inventory Git's observed changes at the specified worktree root."""
    try:
        repo = _worktree_root(repo)
        paths = []
        for entry in _records(_git(repo, 'ls-files', '-v', '-z')):
            if len(entry) < 3 or entry[1:2] != b' ':
                raise ScopeUnavailable('invalid_git_output')
            if entry[:1] == b'S' or entry[:1].islower():
                raise ScopeUnavailable('hidden_index_entries')
            paths.append(entry[2:])
        _check_filters(repo, paths)
        counts, rows, omitted = _parse_status(_git(
            repo, 'status', '--porcelain=v2', '-z', '--untracked-files=all',
            '--find-renames=50%', '--ignore-submodules=dirty',
        ))
    except ScopeUnavailable as exc:
        return {'schema': SCOPE_SCHEMA, 'complete': False, 'reasons': [str(exc)],
                'counts': None, 'rows': [], 'omitted_rows': None}
    return {'schema': SCOPE_SCHEMA, 'complete': True, 'reasons': [], 'counts': counts, 'rows': rows,
            'omitted_rows': omitted}


def _show(report):
    if not report['complete']:
        print(f"NOT VERIFIED: {', '.join(report['reasons'])}")
        return
    staged, unstaged, untracked, conflicted = (report['counts'][key] for key in
                                               ('staged', 'unstaged', 'untracked', 'conflicted'))
    print(f'Change scope: {staged} staged, {unstaged} unstaged, {untracked} untracked, {conflicted} conflicts')
    for row in report['rows']:
        path = json.dumps(row['path'])
        if 'original_path' in row:
            path = f"{json.dumps(row['original_path'])} -> {path}"
        label = '??' if row.get('untracked') else row['index'] + row['worktree']
        print(f'  {label}  {path}')
    if report['omitted_rows']:
        print(f"  {report['omitted_rows']} additional rows omitted (included in counts)")


def _check_executable(repo, name):
    if os.path.dirname(name):
        # An explicit relative program path is relative to the target, not Orchestra.
        return shutil.which(str(repo / name))
    # Only search explicitly named, absolute PATH directories; do not pick up
    # an executable from an implicit Windows current-directory lookup.
    for directory in os.get_exec_path():
        if os.path.isabs(directory):
            executable = shutil.which(os.path.join(directory, name))
            if executable:
                return executable
    return None


def _run_check(repo, argv, timeout, incomplete_codes, show_output):
    try:
        executable = _check_executable(repo, argv[0])
        if executable is None:
            return 'blocked', 'executable_missing', None
        if os.name == 'nt' and Path(executable).suffix.lower() not in {'.exe', '.com'}:
            return 'blocked', 'unsupported_windows_launcher', None
        stream = sys.stderr if show_output else subprocess.DEVNULL
        result = subprocess.run(argv, executable=executable, cwd=repo, env=_process_env(),
                                stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 'not_verified', 'timeout', None
    except KeyboardInterrupt:
        return 'not_verified', 'interrupted', None
    except OSError:
        return 'blocked', 'could_not_launch', None
    code = result.returncode
    if code == 0:
        return 'pass', 'command_succeeded', code
    if code < 0 or (os.name == 'nt' and code == 0xC000013A):
        return 'not_verified', 'interrupted', code
    if code in incomplete_codes:
        return 'not_verified', 'command_incomplete', code
    return 'fail', 'command_failed', code


def _observe(repo):
    return checkout_binding.observe_checkout(repo, lambda *args: _git(repo, *args))


def _read_checkout(repo):
    try:
        return _observe(_worktree_root(repo)), None
    except (ScopeUnavailable, checkout_binding.ObservationUnavailable) as exc:
        return None, str(exc)


def _compare_observation(expected, current, error):
    if expected is None:
        return 'unverified', 'no_matching_endpoints'
    if error is not None:
        return 'unverified', error
    if current != expected:
        return 'stale', 'checkout_differs'
    return 'matches', 'checkout_matches_observed_endpoints'


def _evidence_record(kind, argv, verdict, reason, *, exit_code=None, duration_ms=0, binding=None):
    return {'schema': EVIDENCE_SCHEMA, 'kind': kind, 'argv': list(argv), 'verdict': verdict,
            'reason': reason, 'exit_code': exit_code, 'duration_ms': duration_ms, 'checkout_binding': binding}


def collect_evidence(repo, kind, argv, *, timeout, incomplete_codes=(), show_output=False, bind_checkout=False,
                     expected_checkout=None, deadline=None):
    """Run one trusted check, optionally comparing its checkout endpoints."""
    started = monotonic_ns()
    binding = None
    if bind_checkout or expected_checkout is not None:
        binding = {'policy': checkout_binding.SNAPSHOT_POLICY, 'status': 'unavailable', 'before': None, 'after': None}

    def record(verdict, reason, exit_code=None):
        return _evidence_record(kind, argv, verdict, reason, exit_code=exit_code, binding=binding,
                                duration_ms=(monotonic_ns() - started) // 1_000_000)

    try:
        repo = _worktree_root(repo)
        if binding is not None:
            binding['before'] = _observe(repo)
            if expected_checkout is not None and binding['before'] != expected_checkout:
                return record('blocked', 'suite_checkout_changed_before_check')
    except (ScopeUnavailable, checkout_binding.ObservationUnavailable) as exc:
        return record('blocked', str(exc))
    if deadline is not None:
        remaining = (deadline - monotonic_ns()) / 1_000_000_000
        if remaining <= 0:
            return record('blocked', 'suite_deadline')
        timeout = min(timeout, remaining)
    verdict, reason, exit_code = _run_check(repo, argv, timeout, incomplete_codes, show_output)
    if binding is not None and verdict != 'blocked':
        try:
            binding['after'] = _observe(repo)
            binding['status'] = ('matched_before_after' if binding['before'] == binding['after']
                                 else 'changed_during_check')
        except (ScopeUnavailable, checkout_binding.ObservationUnavailable) as exc:
            binding['observation_error'] = str(exc)
        if verdict == 'pass' and binding['status'] != 'matched_before_after':
            verdict, reason = 'not_verified', 'checkout_changed' if binding['after'] else 'checkout_unavailable'
    return record(verdict, reason, exit_code)


def evidence_status(repo, record_path):
    """Compare source identity only; a match does not validate a verdict."""
    def status(value, reason, expected=None, current=None):
        return {'schema': EVIDENCE_STATUS_SCHEMA, 'status': value, 'reason': reason,
                'recorded': expected, 'current': current}

    try:
        if not record_path.is_file():
            return status('unverified', 'record_unavailable')
        with record_path.open('rb') as stream:
            raw = stream.read(MAX_EVIDENCE_BYTES + 1)
        if len(raw) > MAX_EVIDENCE_BYTES:
            return status('unverified', 'record_too_large')
        record = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return status('unverified', 'record_unreadable')
    if type(record) is not dict or record.get('schema') != EVIDENCE_SCHEMA:
        return status('unverified', 'invalid_record')
    binding = record.get('checkout_binding')
    if (type(binding) is not dict or binding.get('policy') != checkout_binding.SNAPSHOT_POLICY
            or binding.get('status') != 'matched_before_after'):
        return status('unverified', 'no_matching_endpoints')
    expected = binding.get('before')
    if not checkout_binding.is_observation(expected) or expected != binding.get('after'):
        return status('unverified', 'invalid_binding')
    current, error = _read_checkout(repo)
    value, reason = _compare_observation(expected, current, error)
    return status(value, reason, expected, current)


class PreviewUnavailable(ValueError):
    """A stable, value-free reason for rejecting imported evidence."""


def _unique_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError('duplicate JSON key')
    return result


def _reject_nonfinite_json(_token):
    raise ValueError('non-finite JSON value')


def _read_preview_input(path, limit):
    try:
        if not path.is_file():
            raise PreviewUnavailable('input_unavailable')
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise PreviewUnavailable('input_too_large')
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys, parse_constant=_reject_nonfinite_json)
    except PreviewUnavailable:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise PreviewUnavailable('input_unreadable') from exc


def _behavior_coverage(rows, check_count):
    if type(rows) is not list or not 1 <= len(rows) <= 16:
        raise PreviewUnavailable('invalid_behavior_coverage')
    ids = set()
    for row in rows:
        if type(row) is not dict or row.keys() != {'id', 'behavior', 'surface', 'expected', 'check'}:
            raise PreviewUnavailable('invalid_behavior_coverage')
        identifier, surface, check = row['id'], row['surface'], row['check']
        if (type(identifier) is not str or re.fullmatch(r'[a-z][a-z0-9-]{0,47}', identifier) is None
                or identifier in ids or surface not in ('fixture', 'cli', 'api', 'browser', 'native-desktop')
                or (check is not None and (type(check) is not int or not 1 <= check <= check_count
                                           or surface == 'native-desktop'))):
            raise PreviewUnavailable('invalid_behavior_coverage')
        for key in ('behavior', 'expected'):
            text = row[key]
            if type(text) is not str or not 1 <= len(text.strip()) <= 120 or len(text) > 120 or not text.isprintable():
                raise PreviewUnavailable('invalid_behavior_coverage')
            try:
                text.encode('utf-8')
            except UnicodeError as exc:
                raise PreviewUnavailable('invalid_behavior_coverage') from exc
        ids.add(identifier)
    return rows


def _read_check_suite(manifest):
    payload = _read_preview_input(manifest, 16 * 1024)
    required = {'schema', 'checks'}
    if (type(payload) is not dict or not required <= payload.keys() <= required | {'coverage', 'deadline_seconds'}
            or payload['schema'] != CHECK_SUITE_SCHEMA or type(payload['checks']) is not list
            or not 1 <= len(payload['checks']) <= 8):
        raise PreviewUnavailable('invalid_suite_manifest')
    coverage = _behavior_coverage(payload['coverage'], len(payload['checks'])) if 'coverage' in payload else None
    deadline = payload.get('deadline_seconds')
    if 'deadline_seconds' in payload and (type(deadline) is not int or not 1 <= deadline <= 3600):
        raise PreviewUnavailable('invalid_suite_deadline')
    checks = []
    required = {'kind', 'argv'}
    for check in payload['checks']:
        if (type(check) is not dict or not required <= check.keys() <= required | {'timeout', 'not_verified_exits'}
                or check['kind'] not in CHECK_KINDS):
            raise PreviewUnavailable('invalid_suite_check')
        argv = check['argv']
        timeout, incomplete = check.get('timeout', 120), check.get('not_verified_exits', [])
        if (type(argv) is not list or not 1 <= len(argv) <= 64 or not argv[0]
                or any(type(arg) is not str or '\0' in arg for arg in argv)
                or type(timeout) is not int or not 1 <= timeout <= 3600
                or type(incomplete) is not list or any(type(code) is not int or not 1 <= code <= 255 for code in incomplete)):
            raise PreviewUnavailable('invalid_suite_check')
        try:
            ' '.join(argv).encode('utf-8')
        except UnicodeError as exc:
            raise PreviewUnavailable('invalid_suite_check') from exc
        checks.append((check['kind'], argv, timeout, incomplete))
    return checks, coverage, deadline


def plan_check_suite(manifest):
    """Show the validated manifest in execution order without starting a check."""
    checks, coverage, deadline = _read_check_suite(manifest)
    report = {'schema': CHECK_SUITE_PLAN_SCHEMA, 'status': 'planned', 'checks': [
        {'kind': kind, 'argv': argv, 'timeout': timeout, 'not_verified_exits': incomplete}
        for kind, argv, timeout, incomplete in checks
    ]}
    if coverage is not None:
        report['coverage'] = coverage
    if deadline is not None:
        report['deadline_seconds'] = deadline
    return report


def collect_check_suite(repo, manifest, *, show_output=False):
    """Run explicitly trusted check commands against a common observed checkout."""
    checks, coverage, seconds = _read_check_suite(manifest)
    deadline = None if seconds is None else monotonic_ns() + seconds * 1_000_000_000
    records, expected, stopped = [], None, None
    for kind, argv, timeout, incomplete in checks:
        if deadline is not None and monotonic_ns() >= deadline:
            stopped = stopped or 'suite_deadline'
        if stopped is not None:
            records.append(_evidence_record(kind, argv, 'blocked', stopped))
            continue
        result = collect_evidence(repo, kind, argv, timeout=timeout, incomplete_codes=incomplete,
                                  show_output=show_output, bind_checkout=True, expected_checkout=expected,
                                  deadline=deadline)
        records.append(result)
        binding = result['checkout_binding']
        expected = expected or binding['before']
        if result['reason'] == 'suite_deadline' or (deadline is not None and monotonic_ns() >= deadline):
            stopped = 'suite_deadline'
        elif result['reason'] in {'interrupted', 'timeout'}:
            stopped = 'suite_interrupted'
        elif (binding['before'] != expected or expected is None
                or (result['verdict'] != 'blocked' and binding['status'] != 'matched_before_after')):
            stopped = 'suite_checkout_unavailable'
    report = {'schema': EVIDENCE_BUNDLE_SCHEMA, 'records': records}
    if coverage is not None:
        report['coverage'] = coverage
    return report


def _preview_record(record):
    fields = {'schema', 'kind', 'argv', 'verdict', 'reason', 'exit_code', 'duration_ms', 'checkout_binding'}
    if type(record) is not dict or record.keys() != fields or record['schema'] != EVIDENCE_SCHEMA:
        raise PreviewUnavailable('invalid_record')
    kind, verdict, argv = record['kind'], record['verdict'], record['argv']
    code, duration = record['exit_code'], record['duration_ms']
    if (kind not in CHECK_KINDS or type(verdict) is not str or verdict not in EVIDENCE_EXIT
            or type(argv) is not list or not argv or not argv[0] or any(type(arg) is not str for arg in argv)
            or type(record['reason']) is not str or not record['reason']
            or type(duration) is not int or duration < 0 or (code is not None and type(code) is not int)
            or (verdict == 'pass' and code != 0) or (verdict == 'fail' and (code is None or code <= 0))
            or (verdict == 'blocked' and code is not None)):
        raise PreviewUnavailable('invalid_record')

    binding = record['checkout_binding']
    expected = None
    if binding is not None:
        required = {'policy', 'status', 'before', 'after'}
        if (type(binding) is not dict or binding.keys() not in (required, required | {'observation_error'})
                or binding['policy'] != checkout_binding.SNAPSHOT_POLICY
                or any(value is not None and not checkout_binding.is_observation(value)
                       for value in (binding['before'], binding['after']))):
            raise PreviewUnavailable('invalid_record')
        before, after = binding['before'], binding['after']
        state = 'unavailable' if after is None else ('matched_before_after' if before == after else 'changed_during_check')
        if (binding['status'] != state or (after is not None and before is None)
                or ('observation_error' in binding and (state != 'unavailable'
                                                       or type(binding['observation_error']) is not str))
                or (verdict == 'pass' and state != 'matched_before_after')):
            raise PreviewUnavailable('invalid_record')
        if state == 'matched_before_after':
            expected = before
    return {'kind': kind, 'reported_verdict': verdict, 'reported_exit_code': code}, expected


def evidence_preview(repo, bundle, paths):
    """Project imported claims without running them or creating workflow evidence."""
    try:
        coverage = None
        if bundle is not None:
            payload = _read_preview_input(bundle, MAX_BUNDLE_BYTES)
            required = {'schema', 'records'}
            if (type(payload) is not dict or payload.keys() not in (required, required | {'coverage'})
                    or payload['schema'] != EVIDENCE_BUNDLE_SCHEMA or type(payload['records']) is not list):
                raise PreviewUnavailable('invalid_bundle')
            records = payload['records']
            if 'coverage' in payload:
                coverage = _behavior_coverage(payload['coverage'], len(records))
        else:
            if not 1 <= len(paths) <= MAX_BUNDLE_RECORDS:
                raise PreviewUnavailable('invalid_bundle')
            records = [_read_preview_input(path, MAX_EVIDENCE_BYTES) for path in paths]
        if not 1 <= len(records) <= MAX_BUNDLE_RECORDS:
            raise PreviewUnavailable('invalid_bundle')
        projected = [_preview_record(record) for record in records]
    except PreviewUnavailable as exc:
        return {'schema': EVIDENCE_PREVIEW_SCHEMA, 'status': 'unavailable', 'reason': str(exc), 'records': []}

    current, error = None, None
    if repo is not None and any(expected is not None for _, expected in projected):
        current, error = _read_checkout(repo)
    rows = []
    for position, (record, expected) in enumerate(projected, 1):
        status, reason = ('not_requested', None) if repo is None else _compare_observation(expected, current, error)
        rows.append({'position': position, **record, 'checkout_status': status, 'checkout_reason': reason})
    report = {'schema': EVIDENCE_PREVIEW_SCHEMA, 'status': 'previewed', 'reason': None, 'records': rows}
    if coverage is not None:
        report['coverage'] = [dict(row, observed=rows[row['check'] - 1]['reported_verdict']
                                   if row['check'] is not None else 'not_exercised') for row in coverage]
    return report


def _show_preview(report):
    if report['status'] != 'previewed':
        print(f"Evidence preview unavailable: {report['reason']}")
        return
    print('Evidence preview (reported results only; no workflow checks recorded)')
    for row in report['records']:
        verdict = row['reported_verdict'].replace('_', ' ')
        comparison = row['checkout_status'].replace('_', ' ')
        code = row['reported_exit_code']
        exit_detail = '' if code is None else f' (reported exit {code})'
        print(f"  {row['position']}. {row['kind']}: Reported verdict: {verdict}; checkout: {comparison}{exit_detail}")
    if 'coverage' in report:
        print('Behavior coverage (declared mapping to reported command outcomes)')
        for row in report['coverage']:
            link = f" · check {row['check']}" if row['check'] is not None else ''
            observed = row['observed'].replace('_', ' ')
            print(f"  {row['id']} [{row['surface']}{link}]: {observed}")
            print(f"    {json.dumps(row['behavior'], ensure_ascii=False)}; expected: {json.dumps(row['expected'], ensure_ascii=False)}")


def choose_playbook(task):
    """Match one local intent against the existing workflow catalog."""
    normalized = None if task is None else ' '.join(task.casefold().split())
    choices = []
    for entry in catalog():
        intent, purpose = PLAYBOOK_INTENTS[entry['id']]
        choice = {**entry, 'intent': intent, 'purpose': purpose}
        if normalized in (entry['id'], intent):
            return {'schema': PLAYBOOK_CHOICE_SCHEMA, 'status': 'recommended', 'reason': 'matched_intent',
                    'selection': choice, 'choices': []}
        choices.append(choice)
    return {'schema': PLAYBOOK_CHOICE_SCHEMA, 'status': 'listed' if task is None else 'needs_choice',
            'reason': 'catalog_requested' if task is None else 'unrecognized_intent',
            'selection': None, 'choices': choices}


def _show_playbook_choice(report):
    selected = report['selection']
    if selected is not None:
        print(f"Recommended: {selected['title']} ({selected['id']}) - {selected['purpose']}")
        print(f"Required checks: {', '.join(selected['checks'])}")
    else:
        print('Choose one primary outcome with --task:')
        for choice in report['choices']:
            print(f"  {choice['id']}: {choice['intent']} - {choice['purpose']}")
    print('Recommendation only. No checks ran and no workflow run was created.')


def committed_scope(repo, base):
    report = {'complete': False, 'reason': None, 'base': None, 'head': None,
              'counts': None, 'rows': [], 'omitted_rows': None}
    try:
        if not COMMIT_ID.fullmatch(base):
            raise ScopeUnavailable('invalid_base')
        report['base'] = base
        repo = _worktree_root(repo)
        head = _git(repo, 'rev-parse', '--verify', 'HEAD^{commit}', failure='head_unavailable').strip().decode('ascii')
        if not COMMIT_ID.fullmatch(head):
            raise ScopeUnavailable('invalid_git_output')
        report['head'] = head
        if len(base) != len(head):
            raise ScopeUnavailable('invalid_base')
        raw_base = base.encode('ascii')
        if _git(repo, 'rev-parse', '--verify', f'{base}^{{commit}}', failure='base_unavailable').strip() != raw_base:
            raise ScopeUnavailable('base_unavailable')
        if _git(repo, 'merge-base', base, head, absent_ok=True).strip() != raw_base:
            raise ScopeUnavailable('base_not_ancestor')
        records = _records(_git(repo, 'diff-tree', '--no-commit-id', '-r', '--name-status', '-z',
                                '--no-renames', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                                base, head, '--'))
        counts, rows = dict.fromkeys(('A', 'D', 'M', 'T'), 0), []
        for code in records:
            if code not in (b'A', b'D', b'M', b'T'):
                raise ScopeUnavailable('invalid_git_output')
            status = code.decode('ascii')
            path = _path(next(records, b''))
            counts[status] += 1
            if len(rows) < ROW_LIMIT:
                rows.append({'status': status, 'path': path})
    except ScopeUnavailable as exc:
        return {**report, 'reason': str(exc)}
    return {**report, 'complete': True, 'counts': counts, 'rows': rows, 'omitted_rows': sum(counts.values()) - len(rows)}


def review_worksheet(repo, bundle, paths, decisions, *, base=None):
    """Compose local observations and explicit decisions, not a review verdict."""
    committed = committed_scope(repo, base) if base is not None else None
    scope = collect_scope(repo)
    if bundle is not None or paths:
        checks = evidence_preview(repo, bundle, paths)
    else:
        checks = {'schema': EVIDENCE_PREVIEW_SCHEMA, 'status': 'not_supplied', 'reason': None, 'records': []}
    complete = scope['complete'] and checks['status'] != 'unavailable' and (committed is None or committed['complete'])
    report = {'schema': BASE_REVIEW_SCHEMA if committed is not None else REVIEW_WORKSHEET_SCHEMA,
              'status': 'rendered' if complete else 'incomplete',
              'scope': scope, 'checks': checks, 'open_decisions': list(decisions)}
    if committed is not None:
        report['committed_scope'] = committed
    return report


def _show_worksheet(report):
    print('Review worksheet (no approval or aggregate verdict)')
    if (committed := report.get('committed_scope')) is not None:
        print('\nCommitted changes:')
        if committed['complete']:
            print(f"  Base: {committed['base']}\n  Head: {committed['head']}")
            counts = committed['counts']
            print(f"  {counts['A']} added, {counts['D']} deleted, {counts['M']} modified, {counts['T']} type changes")
            for row in committed['rows']:
                print(f"  {row['status']}  {json.dumps(row['path'])}")
            if omitted := committed['omitted_rows']:
                print(f'  {omitted} additional rows omitted (included in counts)')
        else:
            print(f"NOT VERIFIED: {committed['reason']}")
    print('\nUncommitted Git-visible changes:')
    _show(report['scope'])
    print('\nReported checks:')
    if report['checks']['status'] == 'not_supplied':
        print('No receipts supplied.')
    else:
        _show_preview(report['checks'])
    print('\nOpen decisions:')
    if not report['open_decisions']:
        print('No open decisions supplied.')
    for position, decision in enumerate(report['open_decisions'], 1):
        print(f'  {position}. {json.dumps(decision)}')


def _add_receipt_options(parser, *, required=False):
    source = parser.add_mutually_exclusive_group(required=required)
    source.add_argument('--bundle', type=Path, help='Local JSON bundle containing inline check records')
    source.add_argument('--record', type=Path, action='append', help='Local JSON check record; repeatable')


def _doctor_manifest(path):
    try:
        checks, _, _ = _read_check_suite(path)
    except PreviewUnavailable as exc:
        return {'status': 'unverified' if str(exc) == 'input_unreadable' else 'invalid'}
    return {'status': 'declared', 'checks': len(checks)}


def _run_route_check(policy_path, manifest_path):
    if __package__:
        from . import route_checks
    else:
        import route_checks
    from engine.policy import PolicyError
    from engine.state import Refused
    try:
        policy = _read_preview_input(policy_path, route_checks.LIMIT)
        manifest = _read_preview_input(manifest_path, route_checks.LIMIT)
        report = route_checks.evaluate(policy, manifest)
    except (PreviewUnavailable, PolicyError, Refused) as exc:
        report = {'schema': route_checks.SCHEMA, 'status': 'not_verified', 'reason': str(exc)}
    print(json.dumps(report, separators=(',', ':')))
    return EVIDENCE_EXIT[report['status']]


def _run_brief_preview(path):
    if __package__:
        from . import brief_preview
    else:
        import brief_preview
    try:
        payload = _read_preview_input(path, brief_preview.INPUT_LIMIT)
    except PreviewUnavailable as exc:
        report = brief_preview.unavailable(str(exc))
    else:
        report = brief_preview.measure(payload)
    print(json.dumps(report, separators=(',', ':')))
    return 0 if report['status'] == 'measured' else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    scope = commands.add_parser('scope', help='Inventory local changes without writing to the checkout')
    scope.add_argument('--repo', type=Path, required=True, help='Exact Git worktree root')
    scope.add_argument('--json', action='store_true', help='Print a versioned JSON record')
    doctor = commands.add_parser('doctor', help='Inspect startup context metadata and the declared checkout suite')
    doctor.add_argument('--repo', type=Path, required=True, help='Exact Git worktree root')
    doctor.add_argument('--cwd', type=Path, default=Path('.'), help='Directory relative to the Git root (default: .)')
    doctor.add_argument('--budget-bytes', type=int, default=harness_doctor.DEFAULT_BUDGET,
                        help='Advisory on raw instruction bytes (default: 5000)')
    route_check = commands.add_parser('route-check', help='Verify route expectations against an explicit offline policy')
    route_check.add_argument('--policy', type=Path, required=True, help='Raw policy JSON, not a profile or policy receipt')
    route_check.add_argument('--manifest', type=Path, required=True, help='JSON with batches and expected routes')
    brief = commands.add_parser('brief-preview', help='Measure an explicit draft without routing or printing its content')
    brief.add_argument('--input', type=Path, required=True, help='Local JSON containing one to twelve draft tasks')
    evidence = commands.add_parser('evidence', help='Run one explicit check and print its JSON result')
    evidence.add_argument('--repo', type=Path, required=True, help='Exact Git worktree root')
    evidence.add_argument('--kind', choices=CHECK_KINDS, required=True)
    evidence.add_argument('--timeout', type=int, default=120, metavar='SECONDS', help='1–3600 (default: 120)')
    evidence.add_argument('--not-verified-exit', type=int, action='append', default=[], metavar='CODE',
                          help='A documented exit code for an incomplete check; repeatable')
    evidence.add_argument('--show-output', action='store_true', help='Send check output to stderr, not the record')
    evidence.add_argument('--bind-checkout', action='store_true', help='Compare Git-visible source before and after the check')
    evidence.add_argument('argv', nargs=argparse.REMAINDER, metavar='-- PROGRAM [ARG ...]')
    suite = commands.add_parser('check-suite', help='Run an explicit trusted check suite and print its evidence bundle')
    suite.add_argument('--repo', type=Path, help='Exact Git worktree root (required to run checks)')
    suite.add_argument('--manifest', type=Path, required=True, help='Trusted local JSON check suite; never auto-discovered')
    suite_mode = suite.add_mutually_exclusive_group()
    suite_mode.add_argument('--show-output', action='store_true', help='Send check output to stderr, not the bundle')
    suite_mode.add_argument('--plan', action='store_true', help='Print ordered arguments and limits without running checks')
    status = commands.add_parser('evidence-status', help='Compare a saved source observation with the current checkout')
    status.add_argument('--repo', type=Path, required=True, help='Exact Git worktree root')
    status.add_argument('--record', type=Path, required=True, help='Local JSON evidence record')
    preview = commands.add_parser('evidence-preview', help='Preview reported check results without recording them')
    _add_receipt_options(preview, required=True)
    preview.add_argument('--repo', type=Path, help='Exact Git worktree root for optional comparison')
    preview.add_argument('--json', action='store_true', help='Print a versioned JSON preview')
    choose = commands.add_parser('choose', help='List or recommend an existing engineering playbook')
    choose.add_argument('--task', help='One playbook ID or listed task phrase; omit to list choices')
    choose.add_argument('--json', action='store_true', help='Print a versioned recommendation')
    review = commands.add_parser('review', help='Show a local worksheet with changes, reported checks, and open decisions')
    _add_receipt_options(review)
    review.add_argument('--repo', type=Path, required=True, help='Exact Git worktree root')
    review.add_argument('--base', metavar='COMMIT', help='Compare committed changes against this full local ancestor commit ID')
    review.add_argument('--decision', action='append', default=[], help='An explicit open decision; repeatable (up to 32)')
    review.add_argument('--json', action='store_true', help='Print a versioned worksheet')
    args = parser.parse_args(argv)
    if args.command == 'route-check':
        return _run_route_check(args.policy, args.manifest)
    if args.command == 'brief-preview':
        return _run_brief_preview(args.input)
    if args.command == 'doctor':
        if not 1 <= args.budget_bytes <= 1_000_000:
            doctor.error('--budget-bytes must be from 1 to 1000000')
        try:
            report = harness_doctor.inspect(_worktree_root(args.repo), args.cwd, args.budget_bytes, _doctor_manifest)
        except (ScopeUnavailable, harness_doctor.DoctorUnavailable) as exc:
            report = {'schema': harness_doctor.SCHEMA, 'status': 'unavailable', 'reason': str(exc)}
        print(json.dumps(report, separators=(',', ':')))
        return 0 if report['status'] == 'inspected' and report['verification']['status'] in ('declared', 'missing') else 2
    if args.command == 'review':
        if len(args.decision) > 32 or any(not value.strip() or len(value) > 500 for value in args.decision):
            review.error('supply up to 32 nonblank decisions of at most 500 characters each')
        report = review_worksheet(args.repo, args.bundle, args.record, args.decision, base=args.base)
        if args.json:
            print(json.dumps(report, separators=(',', ':')))
        else:
            _show_worksheet(report)
        return 0 if report['status'] == 'rendered' else 2
    if args.command == 'choose':
        report = choose_playbook(args.task)
        if args.json:
            print(json.dumps(report, separators=(',', ':')))
        else:
            _show_playbook_choice(report)
        return 2 if report['status'] == 'needs_choice' else 0
    if args.command == 'evidence-preview':
        report = evidence_preview(args.repo, args.bundle, args.record)
        if args.json:
            print(json.dumps(report, separators=(',', ':')))
        else:
            _show_preview(report)
        return 0 if report['status'] == 'previewed' else 2
    if args.command == 'evidence-status':
        report = evidence_status(args.repo, args.record)
        print(json.dumps(report, separators=(',', ':')))
        return EVIDENCE_STATUS_EXIT[report['status']]
    if args.command == 'check-suite':
        if not args.plan and args.repo is None:
            suite.error('--repo is required to run checks')
        try:
            report = (plan_check_suite(args.manifest) if args.plan
                      else collect_check_suite(args.repo, args.manifest, show_output=args.show_output))
        except PreviewUnavailable as exc:
            print(f'Check suite unavailable: {exc}', file=sys.stderr)
            return 2
        print(json.dumps(report, separators=(',', ':')))
        if args.plan:
            return 0
        verdicts = {row['verdict'] for row in report['records']}
        return 1 if 'fail' in verdicts else 0 if verdicts == {'pass'} else 2
    if args.command == 'evidence':
        if args.argv[:1] != ['--'] or len(args.argv) < 2 or not args.argv[1]:
            evidence.error('provide an explicit command after --')
        if not 1 <= args.timeout <= 3600:
            evidence.error('--timeout must be from 1 to 3600 seconds')
        if any(not 1 <= code <= 255 for code in args.not_verified_exit):
            evidence.error('--not-verified-exit must be from 1 to 255')
        report = collect_evidence(args.repo, args.kind, args.argv[1:], timeout=args.timeout,
                                  incomplete_codes=args.not_verified_exit, show_output=args.show_output,
                                  bind_checkout=args.bind_checkout)
        print(json.dumps(report, separators=(',', ':')))
        return EVIDENCE_EXIT[report['verdict']]
    report = collect_scope(args.repo)
    if args.json:
        print(json.dumps(report, separators=(',', ':')))
    else:
        _show(report)
    return 0 if report['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
