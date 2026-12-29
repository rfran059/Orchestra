"""Check whether a reviewed patch is unchanged after a rebase.

Reads local Git objects only. Computes a whitespace-preserving patch ID of the diff
from the same base to the reviewed commit and to the current commit. Matching
identities mean the patch text is reusable; any changed patch requires a rerun.
This is not proof that the reviewed run passed, that tests still cover the
change, or that a host accepts the verdict.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from . import project_workflow as workflow


REPORT_SCHEMA = 'orchestra.review-reuse-report.v1'
REVISION = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,95}')
MAX_PATHS = 24


def _invalid(reason='invalid_review_reuse_input'):
    raise workflow.PreviewUnavailable(reason)


def _revision(value):
    if type(value) is not str or REVISION.fullmatch(value) is None or '..' in value:
        _invalid('invalid_revision')
    return value


def _path(value):
    if (type(value) is not str or not 1 <= len(value) <= 240 or value.startswith(('/', '-'))
            or '\\' in value or '\x00' in value or value.strip() != value
            or not value.isprintable()):
        _invalid('invalid_path')
    parts = value.split('/')
    if any(part in ('', '.', '..') for part in parts):
        _invalid('invalid_path')
    return value


def _git(repo, *args, input_bytes=None):
    try:
        result = subprocess.run(
            ['git', '-C', str(repo), *args],
            input=input_bytes, capture_output=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise workflow.PreviewUnavailable('git_unavailable') from exc
    if result.returncode != 0:
        raise workflow.PreviewUnavailable('git_refused')
    return result.stdout


def _diff_and_id(repo, base, commit, paths):
    scope = ['--', *paths] if paths else []
    diff = _git(repo, 'diff', '--no-ext-diff', '--no-textconv', '--binary',
                '--full-index', '--no-color', base, commit, *scope)
    if not diff:
        raise workflow.PreviewUnavailable('no_changes_in_scope')
    patched = _git(repo, 'patch-id', '--verbatim', input_bytes=diff)
    first = patched.splitlines()[0].split() if patched.strip() else []
    if not first or not re.fullmatch(r'[0-9a-f]{40,64}', first[0].decode('ascii', 'ignore')):
        raise workflow.PreviewUnavailable('patch_id_unavailable')
    paths_out = _git(repo, 'diff', '--name-only', '--no-renames', base, commit, *scope)
    files = sorted(line for line in paths_out.decode('utf-8', 'strict').splitlines() if line)
    return first[0].decode('ascii'), files


def check(raw):
    """Return a reuse report for an input mapping, or refuse malformed input."""
    if type(raw) is not dict or raw.keys() != {'schema', 'repo', 'base', 'reviewed', 'current', 'paths'}:
        _invalid()
    if raw['schema'] != 'orchestra.review-reuse-plan.v1':
        _invalid()
    if type(raw['repo']) is not str:
        _invalid('repo_unavailable')
    repo = Path(raw['repo'])
    if not repo.is_dir():
        _invalid('repo_unavailable')
    try:
        repo = repo.resolve(strict=True)
    except OSError as exc:
        raise workflow.PreviewUnavailable('repo_unavailable') from exc
    base = _revision(raw['base'])
    reviewed = _revision(raw['reviewed'])
    current = _revision(raw['current'])
    paths = raw['paths']
    if type(paths) is not list or len(paths) > MAX_PATHS:
        _invalid('invalid_path')
    checked_paths = [_path(item) for item in paths]

    base_sha = _git(repo, 'rev-parse', '--verify', f'{base}^{{commit}}').decode('ascii', 'strict').strip()
    reviewed_sha = _git(repo, 'rev-parse', '--verify', f'{reviewed}^{{commit}}').decode('ascii', 'strict').strip()
    current_sha = _git(repo, 'rev-parse', '--verify', f'{current}^{{commit}}').decode('ascii', 'strict').strip()
    reviewed_id, reviewed_files = _diff_and_id(repo, base_sha, reviewed_sha, checked_paths)
    current_id, current_files = _diff_and_id(repo, base_sha, current_sha, checked_paths)
    reusable = reviewed_id == current_id
    return {
        'schema': REPORT_SCHEMA,
        'evidence': 'local_git_diff_only',
        'base': base_sha,
        'reviewed': {'commit': reviewed_sha, 'patch_id': reviewed_id, 'files': reviewed_files},
        'current': {'commit': current_sha, 'patch_id': current_id, 'files': current_files},
        'scope': checked_paths,
        'verdict': 'reusable' if reusable else 'rerun',
        'limitations': [
            'Matching patch ids show the same textual diff in scope; they do not prove a past run passed or still covers the code.',
            'Any changed patch, path scope, dependency, or test needs a fresh verification run.',
            'No provider call, commit, checkout, rebase, or workflow transition is performed.',
        ],
    }


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Compare whitespace-preserving patch IDs to assess whether a reviewed diff is reusable.',
        epilog='Exit 0 writes a report (inspect verdict); exit 2 refuses unreadable input, missing Git objects, or an empty diff.',
    )
    parser.add_argument('--repo', default='.', type=Path, help='local Git repository (default: current directory)')
    parser.add_argument('--base', required=True, help='base revision shared by both diffs')
    parser.add_argument('--reviewed', required=True, help='commit or revision that was reviewed')
    parser.add_argument('--current', required=True, help='current commit or revision')
    parser.add_argument('--path', action='append', default=[], dest='paths',
                        help='optional repo-relative path scope; repeatable')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    payload = {
        'schema': 'orchestra.review-reuse-plan.v1',
        'repo': str(args.repo),
        'base': args.base,
        'reviewed': args.reviewed,
        'current': args.current,
        'paths': args.paths,
    }
    try:
        report = check(payload)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
