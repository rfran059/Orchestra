"""Render a bounded checkout-only handoff packet from a caller plan and Git scope.

This helper is offline and read-only. It validates one explicit caller-supplied
JSON plan, verifies two nominated local Git commits (a base that is an ancestor
of the candidate), reads the scoped changed path names and statuses, and prints
a deterministic Markdown debrief to stdout. It never runs checks, opens
evidence pointers, reads transcripts, configuration, secrets, or profiles,
contacts providers or remotes, or modifies the checkout. Check statuses,
evidence pointers, owner decisions, and the next action are caller-reported;
this renderer is not an independent verifier and its output is not an approval.

Schema: orchestra.handoff-packet-plan.v1 (UTF-8 JSON, at most 65536 bytes):

    {
      "schema": "orchestra.handoff-packet-plan.v1",
      "task": "bounded single-line plain text, 1-120 characters",
      "scope": "bounded single-line plain text, 1-400 characters",
      "checks": [
        {
          "name": "bounded single-line plain text, 1-120 characters; unique",
          "status": "pass | fail | blocked | unverified",
          "evidence": "bounded plain-text pointer, or null",
          "reason": "bounded single-line plain text, 1-300 characters"
        }
      ],
      "decisions": [
        {
          "question": "bounded single-line plain text, 1-240 characters; unique",
          "reason": "bounded single-line plain text, 1-300 characters",
          "evidence": "bounded plain-text pointer, 1-400 characters"
        }
      ],
      "next_action": "bounded single-line plain text, 1-400 characters"
    }

Checks pass and fail require an evidence pointer. Blocked and unverified checks
may use null when no pointer exists; unverified checks stay visible in the
report and are never inferred away. A decision is unresolved by definition and
is rendered as open, not as an approval. At most 32 checks and 16 decisions are
accepted. Evidence pointers are rendered as text and are not opened or checked
for existence. Unsafe Markdown or HTML syntax in plan text is rendered literal.

Command:

    python -B -m scripts.handoff_packet --repo REPO --plan PLAN.json \
        --base FULL_BASE_COMMIT --candidate FULL_CANDIDATE_COMMIT

Base and candidate must be full lowercase Git commit IDs of locally available
commits; base must be an ancestor of candidate; shallow repositories are
refused. Changed path names come from local `git diff-tree` only. At most 100
path rows are shown and the counts cover the whole scope. Exit 0 renders the
report even when checks failed, are blocked or unverified, or decisions remain
open. Exit 2 refuses malformed input or an unverified commit scope with an
empty stdout and a diagnostic on stderr.
"""
import argparse
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys


SCHEMA = 'orchestra.handoff-packet-plan.v1'
MAX_PLAN_BYTES = 64 * 1024
MAX_CHECKS = 32
MAX_DECISIONS = 16
MAX_TASK = 120
MAX_SCOPE = 400
MAX_NEXT_ACTION = 400
MAX_CHECK_NAME = 120
MAX_CHECK_REASON = 300
MAX_EVIDENCE = 400
MAX_QUESTION = 240
MAX_DECISION_REASON = 300
CHECK_STATUSES = ('pass', 'fail', 'blocked', 'unverified')
EVIDENCE_REQUIRED = ('pass', 'fail')
ROW_LIMIT = 100
GIT_TIMEOUT = 60
GIT_OUTPUT_LIMIT = 16 * 1024 * 1024
PLAN_KEYS = {'schema', 'task', 'scope', 'checks', 'decisions', 'next_action'}
CHECK_KEYS = {'name', 'status', 'evidence', 'reason'}
DECISION_KEYS = {'question', 'reason', 'evidence'}

LIMITATIONS = (
    'This renderer reads only the caller plan and local Git commit metadata (commit\n'
    'objects, ancestry, and changed path names) for the nominated base and\n'
    'candidate. It does not run checks, open evidence pointers, read transcripts,\n'
    'configuration, secrets, or profiles, contact providers or remotes, or modify\n'
    'the checkout. It does not establish that any check passed, that evidence\n'
    'exists, or that an owner decision was made.'
)


class NotVerified(Exception):
    """The requested handoff packet could not be verified from local data."""


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(f'not verified: {message}')


class Git:
    def __init__(self, repo):
        self.repo = repo
        # Do not let ambient Git overrides substitute the repo, objects or history.
        self.env = {key: value for key, value in os.environ.items()
                    if not key.upper().startswith('GIT_')}
        self.env.update(
            GIT_CONFIG_NOSYSTEM='1',
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_REPLACE_OBJECTS='1',
            GIT_GRAFT_FILE=os.devnull,
            GIT_NO_LAZY_FETCH='1',
            GIT_ALLOW_PROTOCOL='',
            GIT_OPTIONAL_LOCKS='0',
            GIT_TERMINAL_PROMPT='0',
            LC_ALL='C',
        )

    def read(self, *args, failure=None):
        try:
            result = subprocess.run(
                ['git', '--no-pager', '-c', 'core.commitGraph=false',
                 '-c', 'advice.graftFileDeprecated=false', *args],
                cwd=self.repo,
                env=self.env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=False,
                timeout=GIT_TIMEOUT,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise NotVerified(failure or 'Git could not read local data') from exc
        if result.returncode:
            raise NotVerified(failure or f'Git could not read local data ({args[0]})')
        if result.stderr:
            raise NotVerified(failure or 'Git reported a local read warning')
        if len(result.stdout) > GIT_OUTPUT_LIMIT:
            raise NotVerified('Git output exceeded the local read limit')
        return result.stdout


def _unique_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError('duplicate JSON key')
    return result


def _reject_nonfinite(_token):
    raise ValueError('non-finite JSON value')


def read_plan(path):
    try:
        if not path.is_file():
            raise NotVerified('input_unavailable')
        with path.open('rb') as stream:
            raw = stream.read(MAX_PLAN_BYTES + 1)
        if len(raw) > MAX_PLAN_BYTES:
            raise NotVerified('input_too_large')
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys,
                          parse_constant=_reject_nonfinite)
    except NotVerified:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise NotVerified('input_unreadable') from exc


def _invalid(reason):
    raise NotVerified(reason)


def _text(value, limit, reason):
    if (type(value) is not str or not 1 <= len(value) <= limit
            or value.strip() != value or not value.isprintable()):
        _invalid(reason)
    return value


def _check(raw, seen):
    if type(raw) is not dict or raw.keys() != CHECK_KEYS:
        _invalid('invalid_handoff_packet_check')
    name = _text(raw['name'], MAX_CHECK_NAME, 'invalid_handoff_packet_check')
    if name in seen:
        _invalid('duplicate_handoff_packet_check')
    seen.add(name)
    status = raw['status']
    if type(status) is not str or status not in CHECK_STATUSES:
        _invalid('invalid_handoff_packet_check')
    evidence = raw['evidence']
    if evidence is not None:
        evidence = _text(evidence, MAX_EVIDENCE, 'invalid_handoff_packet_check')
    if status in EVIDENCE_REQUIRED and evidence is None:
        _invalid('invalid_handoff_packet_check')
    reason = _text(raw['reason'], MAX_CHECK_REASON, 'invalid_handoff_packet_check')
    return {'name': name, 'status': status, 'evidence': evidence, 'reason': reason}


def _decision(raw, seen):
    if type(raw) is not dict or raw.keys() != DECISION_KEYS:
        _invalid('invalid_handoff_packet_decision')
    question = _text(raw['question'], MAX_QUESTION, 'invalid_handoff_packet_decision')
    if question in seen:
        _invalid('duplicate_handoff_packet_decision')
    seen.add(question)
    reason = _text(raw['reason'], MAX_DECISION_REASON, 'invalid_handoff_packet_decision')
    evidence = _text(raw['evidence'], MAX_EVIDENCE, 'invalid_handoff_packet_decision')
    return {'question': question, 'reason': reason, 'evidence': evidence}


def validate(raw):
    if type(raw) is not dict or raw.keys() != PLAN_KEYS:
        _invalid('invalid_handoff_packet_plan')
    if raw['schema'] != SCHEMA:
        _invalid('invalid_handoff_packet_plan')
    task = _text(raw['task'], MAX_TASK, 'invalid_handoff_packet_plan')
    scope = _text(raw['scope'], MAX_SCOPE, 'invalid_handoff_packet_plan')
    next_action = _text(raw['next_action'], MAX_NEXT_ACTION, 'invalid_handoff_packet_plan')
    checks_raw = raw['checks']
    if type(checks_raw) is not list or len(checks_raw) > MAX_CHECKS:
        _invalid('invalid_handoff_packet_plan')
    seen = set()
    checks = [_check(item, seen) for item in checks_raw]
    decisions_raw = raw['decisions']
    if type(decisions_raw) is not list or len(decisions_raw) > MAX_DECISIONS:
        _invalid('invalid_handoff_packet_plan')
    seen = set()
    decisions = [_decision(item, seen) for item in decisions_raw]
    return {'task': task, 'scope': scope, 'next_action': next_action,
            'checks': checks, 'decisions': decisions}


def verify_scope(git, base, candidate):
    object_format = git.read('rev-parse', '--show-object-format=storage').strip()
    length = {b'sha1': 40, b'sha256': 64}.get(object_format)
    if length is None:
        raise NotVerified('unsupported Git object format')
    for label, oid in (('base', base), ('candidate', candidate)):
        if not re.fullmatch(rf'[0-9a-f]{{{length}}}', oid):
            raise NotVerified(f'{label} must be a full {length}-digit lowercase Git commit ID')
        failure = f'{label} is not a locally available commit'
        if git.read('cat-file', '-t', oid, failure=failure).strip() != b'commit':
            raise NotVerified(failure)
    if git.read('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise NotVerified('complete Git history is required; shallow repositories are not supported')
    git.read('merge-base', '--is-ancestor', base, candidate,
             failure='could not verify that base is an ancestor of candidate')
    git.read('rev-list', '--quiet', f'^{base}', candidate,
             failure='could not read the complete commit range locally')


def changed_paths(git, base, candidate):
    raw = git.read('diff-tree', '--no-commit-id', '-r', '--name-status', '-z',
                   '--no-renames', '--no-ext-diff', '--no-textconv',
                   '--ignore-submodules=none', base, candidate, '--')
    if raw and not raw.endswith(b'\0'):
        raise NotVerified('invalid Git diff output')
    records = raw.split(b'\0')[:-1] if raw else []
    counts = {'A': 0, 'D': 0, 'M': 0, 'T': 0}
    rows = []
    iterator = iter(records)
    for code in iterator:
        path = next(iterator, None)
        if path is None or not path or code not in (b'A', b'D', b'M', b'T'):
            raise NotVerified('invalid Git diff output')
        status = code.decode('ascii')
        counts[status] += 1
        if len(rows) < ROW_LIMIT:
            # JSON quoting keeps control characters and quotes textual; _md below
            # neutralizes Markdown syntax. Invalid UTF-8 bytes stay escaped.
            text = json.dumps(path.decode('utf-8', errors='backslashreplace'),
                              ensure_ascii=False)
            rows.append((status, text))
    total = sum(counts.values())
    return counts, rows, total, total - len(rows)


def _md(value):
    escaped = html.escape(value, quote=False)
    escaped = re.sub(r'([\\`*_\[\]~!|])', r'\\\1', escaped)
    return re.sub(r'^(\d*)([.)#+-])', r'\1\\\2', escaped)


def render(plan, base, candidate, counts, rows, omitted):
    check_counts = {status: sum(1 for item in plan['checks'] if item['status'] == status)
                    for status in CHECK_STATUSES}
    lines = [
        '# Handoff packet',
        '',
        '> **Caller-reported handoff.** This report was rendered offline from an explicit',
        '> caller plan and local Git commit metadata. It is not an independent verifier,',
        '> a test result, a judge verdict, or an approval. Check statuses, evidence',
        '> pointers, owner decisions, and the next action were supplied by the caller',
        '> and were not verified here; evidence pointers were not opened. A passing',
        '> check or completed packet never authorizes a commit, install, push, or',
        '> release.',
        '',
        f"- **Task:** {_md(plan['task'])}",
        f"- **Scope:** {_md(plan['scope'])}",
        f'- **Base:** `{base}`',
        f'- **Candidate:** `{candidate}`',
        '',
        '## Commit scope (base..candidate)',
        '',
        'Changed paths from local Git (`git diff-tree`, names and status only):',
        f"{sum(counts.values())} path(s): {counts['A']} added, {counts['D']} deleted, "
        f"{counts['M']} modified, {counts['T']} type change(s).",
        '',
    ]
    if rows:
        lines.extend(f'- {status}  {_md(path)}' for status, path in rows)
    else:
        lines.append('No changed paths in the nominated commit scope.')
    if omitted:
        lines.extend(['',
                      f'{omitted} additional path(s) omitted from this report; '
                      'counts above include them.'])
    lines.extend([
        '',
        '## Checks (caller-reported; not verified here)',
        '',
        f"{len(plan['checks'])} caller-supplied check(s): {check_counts['pass']} pass, "
        f"{check_counts['fail']} fail, {check_counts['blocked']} blocked, "
        f"{check_counts['unverified']} unverified.",
        'Failed, blocked, and unverified checks remain unresolved; a pass is caller-reported only.',
        '',
    ])
    if plan['checks']:
        for item in plan['checks']:
            pointer = (_md(item['evidence']) if item['evidence'] is not None
                       else '(none supplied)')
            lines.append(
                f"- **{item['status']}** - {_md(item['name'])} - {_md(item['reason'])} - "
                f'Evidence pointer (caller-supplied, not opened): {pointer}'
            )
    else:
        lines.append('No checks were supplied; no check is verified by this report.')
    lines.extend([
        '',
        '## Unresolved owner decisions (not approvals)',
        '',
        f"{len(plan['decisions'])} unresolved owner decision(s); listing a decision "
        'records no answer and grants no permission.',
        '',
    ])
    if plan['decisions']:
        for item in plan['decisions']:
            lines.append(
                f"- {_md(item['question'])} - {_md(item['reason'])} - "
                f'Evidence needed to decide (caller-supplied, not opened): '
                f"{_md(item['evidence'])}"
            )
    else:
        lines.append('No unresolved owner decisions were supplied.')
    lines.extend([
        '',
        '## Next action (caller-supplied; not executed)',
        '',
        _md(plan['next_action']),
        '',
        '## Limits',
        '',
        LIMITATIONS,
    ])
    return '\n'.join(lines) + '\n'


def _parse_args(argv):
    parser = ArgumentParser(
        description='Render a bounded checkout-only handoff packet to stdout.',
        epilog=(
            f'Input schema: {SCHEMA} (bounded UTF-8 JSON; see the module docstring).\n'
            'Base and candidate must be full lowercase commit IDs of locally available\n'
            'commits; base must be an ancestor of candidate; shallow repositories are\n'
            f'refused. Changed path names are read from local Git only (at most {ROW_LIMIT}\n'
            'rows shown; counts cover the whole scope). Exit 0 renders the report even\n'
            'with failed, blocked, or unverified checks and open decisions; exit 2\n'
            'refuses malformed input or an unverified commit scope with empty stdout.\n'
            'The renderer does not run checks, open evidence pointers, read profiles,\n'
            'secrets, or transcripts, contact providers or remotes, or modify the\n'
            'checkout. Caller-supplied statuses are not independently verified and\n'
            'grant no approval.'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument('--repo', type=Path, default=Path('.'),
                        help='local Git checkout (default: current directory)')
    parser.add_argument('--plan', required=True, type=Path,
                        help='bounded UTF-8 JSON handoff plan')
    parser.add_argument('--base', required=True,
                        help='full lowercase base commit ID; must be an ancestor of candidate')
    parser.add_argument('--candidate', required=True,
                        help='full lowercase candidate commit ID')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        plan = validate(read_plan(args.plan))
        git = Git(args.repo)
        verify_scope(git, args.base, args.candidate)
        counts, rows, _total, omitted = changed_paths(git, args.base, args.candidate)
        output = render(plan, args.base, args.candidate, counts, rows, omitted)
    except (NotVerified, OSError) as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    sys.stdout.buffer.write(output.encode('utf-8'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
