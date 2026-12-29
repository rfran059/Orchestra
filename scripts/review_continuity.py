"""Read-only review continuity for a trusted Git checkout and explicit operator input.

Checkpoint schema ``orchestra.review-checkpoints.v1``: ``base`` is the full
review baseline; ``first_reviewed`` is the fixed first reviewed revision (or
null); ``checkpoints`` is an oldest-to-newest list of ``{revision, clean}``
entries; ``unresolved_findings`` is a list of ``{id, summary}`` entries kept by
its author for this base. ``clean`` asserts a review of the committed tree,
without worktree changes in its scope; it is not a verdict. Git verifies
lineage, not the authored claims. No checkpoint is recorded by this module.
"""
import argparse
import json
from pathlib import Path
import stat


CHECKPOINT_SCHEMA = 'orchestra.review-checkpoints.v1'
REPORT_SCHEMA = 'orchestra.review-continuity.v1'
MAX_CHECKPOINT_BYTES = 64 * 1024
MAX_CHECKPOINTS = 32
MAX_FINDINGS = 100


class CheckpointUnavailable(ValueError):
    """An explicit checkpoint could not be used."""


def _workflow():
    # Deferred so the worksheet can import this advisory without a cycle at load time.
    if __package__:
        from . import project_workflow
    else:
        import project_workflow
    return project_workflow


def _unique_keys(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise CheckpointUnavailable('invalid_checkpoint')
    return value


def _read_checkpoints(path, commit_id):
    try:
        path = Path(path)
        if not stat.S_ISREG(path.lstat().st_mode):
            raise CheckpointUnavailable('checkpoint_unreadable')
        with path.open('rb') as stream:
            raw = stream.read(MAX_CHECKPOINT_BYTES + 1)
    except (OSError, ValueError) as exc:
        raise CheckpointUnavailable('checkpoint_unreadable') from exc
    if len(raw) > MAX_CHECKPOINT_BYTES:
        raise CheckpointUnavailable('checkpoint_byte_limit')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise CheckpointUnavailable('invalid_checkpoint') from exc

    def revision(value):
        return type(value) is str and commit_id.fullmatch(value) is not None

    if (type(data) is not dict or data.keys() != {'schema', 'base', 'first_reviewed', 'checkpoints',
                                                 'unresolved_findings'}
            or data['schema'] != CHECKPOINT_SCHEMA or not revision(data['base'])
            or (data['first_reviewed'] is not None and not revision(data['first_reviewed']))):
        raise CheckpointUnavailable('invalid_checkpoint')
    width = len(data['base'])
    first = data['first_reviewed']
    history, findings = data['checkpoints'], data['unresolved_findings']
    if (first is not None and len(first) != width
            or type(history) is not list or len(history) > MAX_CHECKPOINTS
            or type(findings) is not list or len(findings) > MAX_FINDINGS):
        raise CheckpointUnavailable('invalid_checkpoint')
    revisions = set()
    for entry in history:
        if (type(entry) is not dict or entry.keys() != {'revision', 'clean'}
                or not revision(entry['revision']) or len(entry['revision']) != width
                or type(entry['clean']) is not bool or entry['revision'] in revisions):
            raise CheckpointUnavailable('invalid_checkpoint')
        revisions.add(entry['revision'])
    ids = set()
    for finding in findings:
        if (type(finding) is not dict or finding.keys() != {'id', 'summary'}
                or type(finding['id']) is not str or not 1 <= len(finding['id']) <= 80
                or not finding['id'].strip() or finding['id'] in ids
                or type(finding['summary']) is not str or not 1 <= len(finding['summary']) <= 500
                or not finding['summary'].strip()):
            raise CheckpointUnavailable('invalid_checkpoint')
        ids.add(finding['id'])
    return data


def _is_commit(git, revision, failure):
    return git('rev-parse', '--verify', f'{revision}^{{commit}}', failure=failure).strip() == revision.encode('ascii')


def _is_ancestor(git, older, newer):
    return git('merge-base', older, newer, absent_ok=True).strip() == older.encode('ascii')


def _blob_size(repo, commit, path, workflow):
    raw = workflow._git(repo, 'ls-tree', '-l', '-z', commit, '--', path)
    if not raw:
        return 0
    records = workflow._records(raw)
    record = next(records, b'')
    if next(records, None) is not None or b'\t' not in record:
        raise workflow.ScopeUnavailable('growth_unavailable')
    header, name = record.split(b'\t', 1)
    fields = header.split()
    if (name != path.encode('utf-8', 'surrogateescape') or len(fields) != 4
            or fields[0] not in (b'100644', b'100755') or fields[1] != b'blob'
            or not fields[3].isdigit()):
        raise workflow.ScopeUnavailable('growth_unavailable')
    return int(fields[3])


def _growth(repo, first, head, workflow):
    growth = {'status': 'not_measured', 'reason': None, 'first_reviewed': first, 'head': head}
    if first is None:
        return {**growth, 'reason': 'first_reviewed_missing'}
    try:
        if workflow.COMMIT_ID.fullmatch(first) is None:
            raise CheckpointUnavailable('first_reviewed_unavailable')
        if not _is_commit(lambda *args, **kwargs: workflow._git(repo, *args, **kwargs),
                          first, 'first_reviewed_unavailable'):
            raise CheckpointUnavailable('first_reviewed_unavailable')
        if not _is_ancestor(lambda *args, **kwargs: workflow._git(repo, *args, **kwargs), first, head):
            raise CheckpointUnavailable('first_reviewed_not_ancestor')
        raw = workflow._git(repo, 'diff', '--numstat', '-z', '--no-renames', '--no-ext-diff',
                            '--no-textconv', '--ignore-submodules=none', first, head, '--',
                            extra_env={'GIT_ATTR_SOURCE': head})
        insertions = deletions = 0
        binary_paths = 0
        before_bytes = after_bytes = 0
        for record in workflow._records(raw):
            fields = record.split(b'\t')
            if len(fields) != 3:
                raise workflow.ScopeUnavailable('growth_unavailable')
            added, deleted, raw_path = fields
            path = workflow._path(raw_path)
            if added == b'-' and deleted == b'-':
                binary_paths += 1
                before_bytes += _blob_size(repo, first, path, workflow)
                after_bytes += _blob_size(repo, head, path, workflow)
            elif added.isdigit() and deleted.isdigit():
                insertions += int(added)
                deletions += int(deleted)
            else:
                raise workflow.ScopeUnavailable('growth_unavailable')
    except (CheckpointUnavailable, workflow.ScopeUnavailable) as exc:
        return {**growth, 'status': 'not_verified', 'reason': str(exc)}
    return {**growth, 'status': 'measured', 'text': {
        'insertions': insertions, 'deletions': deletions, 'net_lines': insertions - deletions,
    }, 'binary': {
        'changed_paths': binary_paths, 'before_bytes': before_bytes, 'after_bytes': after_bytes,
        'net_bytes': after_bytes - before_bytes,
    }}


def review_continuity(repo, base, checkpoints):
    """Return a JSON-ready committed review advisory; a fallback is not an error."""
    workflow = _workflow()
    full = workflow.committed_scope(repo, base if isinstance(base, str) else '')
    head = full['head']
    report = {'schema': REPORT_SCHEMA, 'mode': 'full', 'reason': full['reason'], 'base': full['base'],
              'head': head, 'delta_base': None, 'committed_scope': full, 'unresolved_findings': [],
              'growth': _growth(repo, None, head, workflow)}
    try:
        data = _read_checkpoints(checkpoints, workflow.COMMIT_ID)
        if data['base'] != full['base']:
            raise CheckpointUnavailable('checkpoint_base_mismatch')
    except CheckpointUnavailable as exc:
        report['reason'] = report['reason'] or str(exc)
        return report
    report['growth'] = _growth(repo, data['first_reviewed'], head, workflow)
    report['unresolved_findings'] = data['unresolved_findings']
    if not full['complete']:
        return report

    def git(*args, **kwargs):
        return workflow._git(repo, *args, **kwargs)

    report['reason'] = 'no_clean_ancestor'
    try:
        for entry in reversed(data['checkpoints']):
            revision = entry['revision']
            if not entry['clean']:
                continue
            if not _is_commit(git, revision, 'checkpoint_revision_unavailable'):
                raise CheckpointUnavailable('checkpoint_revision_unavailable')
            if not _is_ancestor(git, base, revision) or not _is_ancestor(git, revision, head):
                continue
            delta = workflow.committed_scope(repo, revision)
            if not delta['complete'] or delta['omitted_rows'] or delta['head'] != head:
                raise CheckpointUnavailable('delta_scope_unavailable')
            return {**report, 'mode': 'delta', 'reason': None, 'delta_base': revision, 'committed_scope': delta}
    except (CheckpointUnavailable, workflow.ScopeUnavailable) as exc:
        report['reason'] = str(exc)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read an explicit review checkpoint; print an advisory JSON report.')
    parser.add_argument('--repo', required=True, help='Trusted Git worktree root')
    parser.add_argument('--base', required=True, help='Trusted full review baseline commit ID')
    parser.add_argument('--checkpoints', required=True, help='Explicit local review-checkpoints JSON file')
    args = parser.parse_args(argv)
    print(json.dumps(review_continuity(args.repo, args.base, args.checkpoints), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
