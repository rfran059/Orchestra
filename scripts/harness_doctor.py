"""Offline, metadata-only estimate of pinned Hermes startup project context."""
from fnmatch import fnmatch
from itertools import islice
import os
from pathlib import Path
import stat

SCHEMA = 'orchestra.harness-doctor.v1'
MANIFEST = Path('.orchestra/check-suite.json')
DEFAULT_BUDGET = 5_000
MAX_DEPTH = 32
MAX_CURSOR_ENTRIES = 512
MAX_CURSOR_RULES = 32


class DoctorUnavailable(Exception):
    """Stable reason for a project that cannot be inventoried."""


def _metadata(path, type_test):
    """Return metadata only for a plain entry; never follow links or junctions."""
    try:
        result = path.lstat()
    except FileNotFoundError:
        return 'missing', None
    except OSError:
        return 'unverified', None
    reparse = getattr(result, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if reparse or not type_test(result.st_mode):
        return 'unverified', None
    return 'observed', result


def _directories(repo, cwd):
    if cwd.anchor or '..' in cwd.parts:
        raise DoctorUnavailable('cwd_outside_repo')
    if len(cwd.parts) > MAX_DEPTH:
        raise DoctorUnavailable('cwd_depth_limit')
    chain = [repo]
    for part in cwd.parts:
        directory = chain[-1] / part
        if _metadata(directory, stat.S_ISDIR)[0] != 'observed':
            raise DoctorUnavailable('cwd_not_plain_directory')
        if _metadata(directory / '.git', stat.S_ISREG)[0] != 'missing':
            raise DoctorUnavailable('cwd_nested_repo')
        chain.append(directory)
    return chain


def _rows(repo, family, paths):
    # Path equality treats differently cased aliases as the same path on Windows.
    for path in dict.fromkeys(paths):
        status, meta = _metadata(path, stat.S_ISREG)
        if status != 'missing':
            yield {'path': path.relative_to(repo).as_posix(), 'family': family,
                   'bytes': meta.st_size if meta else None, 'status': status}


def _cursor_paths(cwd):
    directory = cwd / '.cursor' / 'rules'
    for parent in (directory.parent, directory):
        state, _ = _metadata(parent, stat.S_ISDIR)
        if state != 'observed':
            return [], state != 'unverified'
    try:
        with os.scandir(directory) as entries:
            bounded = list(islice(entries, MAX_CURSOR_ENTRIES + 1))
    except OSError:
        return [], False
    if len(bounded) > MAX_CURSOR_ENTRIES:
        return [], False
    paths = sorted(directory / entry.name for entry in bounded if fnmatch(entry.name, '*.mdc'))
    return paths[:MAX_CURSOR_RULES], len(paths) <= MAX_CURSOR_RULES


def _mark_groups(groups, earlier_family):
    """Choose one likely file per group; later files remain conditional fallbacks."""
    for group in groups:
        earlier_name = False
        for row in group:
            if row['status'] == 'unverified':
                continue
            if row['bytes'] == 0:
                row['status'] = 'empty'
            else:
                row['status'] = 'conditional_fallback' if earlier_family or earlier_name else 'likely'
                earlier_name = True


def _instructions(repo, chain):
    # Hermes finds one nearest plain Hermes Markdown file before checking if it has content.
    hermes = list(_rows(repo, 'hermes_md', (directory / name for directory in reversed(chain)
                                         for name in ('.hermes.md', 'HERMES.md'))))
    first = next((row for row in hermes if row['status'] == 'observed'), None)
    for row in hermes:
        if row is not first and row['status'] == 'observed':
            row['status'] = 'shadowed'
    hermes_group = [[first]] if first else []
    agents = [list(_rows(repo, 'agents_md', (directory / name for name in
              ('AGENTS.override.md', 'AGENTS.md', 'agents.md')))) for directory in chain]
    cwd = chain[-1]
    claude = [list(_rows(repo, 'claude_md', (cwd / name for name in ('CLAUDE.md', 'claude.md'))))]
    cursor_paths, cursor_complete = _cursor_paths(cwd)
    cursor = [[row] for row in _rows(repo, 'cursorrules', [cwd / '.cursorrules', *cursor_paths])]
    likely_family = None
    likely_bytes = 0
    for groups in (hermes_group, agents, claude, cursor):
        _mark_groups(groups, likely_family is not None)
        for row in (row for group in groups for row in group if row['status'] == 'likely'):
            likely_family = row['family']
            likely_bytes += row['bytes']
    rows = hermes + [row for groups in (agents, claude, cursor) for group in groups for row in group]
    complete = cursor_complete and all(row['status'] != 'unverified' for row in rows)
    return rows, likely_family, likely_bytes, complete


def inspect(repo, cwd, budget_bytes, verify_declared):
    """Inventory context metadata without reading instruction bodies or executing checks."""
    chain = _directories(repo, cwd)
    rows, family, raw_bytes, complete = _instructions(repo, chain)
    directory_state, _ = _metadata(repo / MANIFEST.parent, stat.S_ISDIR)
    manifest_state = (_metadata(repo / MANIFEST, stat.S_ISREG)[0] if directory_state == 'observed'
                      else directory_state)
    verification = {'path': MANIFEST.as_posix()}
    if manifest_state == 'observed':
        verification.update(verify_declared(repo / MANIFEST))
    else:
        verification['status'] = manifest_state
    return {
        'schema': SCHEMA, 'status': 'inspected' if complete else 'incomplete',
        'cwd': cwd.as_posix(), 'likely_family': family if complete else None,
        'instructions': rows,
        'budget': {'advisory_bytes': budget_bytes, 'likely_raw_bytes': raw_bytes if complete else None,
                   'status': ('over' if raw_bytes > budget_bytes else 'within') if complete else 'unverified'},
        'verification': verification,
    }
