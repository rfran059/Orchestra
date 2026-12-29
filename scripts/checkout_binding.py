"""Observe the Git-visible source state of a trusted worktree, not a sandbox."""
from contextlib import nullcontext
from hashlib import sha256
import os
from pathlib import Path
import re
import stat


SNAPSHOT_POLICY = 'git-visible-endpoints.v1'
HEAD_ID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
MAX_PATHS = 30_000
MAX_BYTES = 512 * 1024 * 1024
CHUNK = 128 * 1024
INDEX_ENTRY = re.compile(rb'([A-Za-z]) (100644|100755) ([0-9a-f]{40}|[0-9a-f]{64}) 0')


class ObservationUnavailable(ValueError):
    """The selected source footprint could not be observed faithfully."""


def _entries(raw):
    if raw and not raw.endswith(b'\0'):
        raise ObservationUnavailable('invalid_git_output')
    return raw.split(b'\0')[:-1]


def _inventory(git):
    head = git('rev-parse', '--verify', 'HEAD^{commit}').decode('ascii', errors='replace').rstrip('\n')
    if not HEAD_ID.fullmatch(head):
        raise ObservationUnavailable('invalid_head')
    index = git('ls-files', '-v', '--stage', '-z')
    untracked = git('ls-files', '--others', '--exclude-standard', '-z')
    return head, index, untracked


def _reparse(metadata):
    return stat.S_ISLNK(metadata.st_mode) or bool(getattr(metadata, 'st_file_attributes', 0) &
                                                getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def _source_path(root, raw):
    parts = os.fsdecode(raw).split('/')
    if any(part in {'', '.', '..'} or Path(part).name != part or (os.name == 'nt' and ':' in part)
           for part in parts):
        raise ObservationUnavailable('unsupported_source_path')
    path = root
    for index, part in enumerate(parts):
        path = path / part
        try:
            meta = path.lstat()
        except FileNotFoundError:
            return None, None
        if _reparse(meta):
            raise ObservationUnavailable('unsupported_source_entry')
        valid = stat.S_ISREG(meta.st_mode) if index == len(parts) - 1 else stat.S_ISDIR(meta.st_mode)
        if not valid:
            raise ObservationUnavailable('unsupported_source_entry')
    return path, meta


def _file_key(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)


def _file_digest(path, meta, remaining, destination=None):
    if meta.st_size > remaining:
        raise ObservationUnavailable('source_byte_limit')
    before = _file_key(meta)
    size = 0
    digest = sha256()
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
    with path.open('rb') as stream, (destination.open('xb') if destination is not None else nullcontext()) as mirror:
        opened = _file_key(os.fstat(stream.fileno()))
        # Windows may report creation time via lstat and change time via fstat.
        if (opened[:-1] if os.name == 'nt' else opened) != (before[:-1] if os.name == 'nt' else before):
            raise ObservationUnavailable('checkout_changed_while_observing')
        while chunk := stream.read(CHUNK):
            size += len(chunk)
            if size > remaining:
                raise ObservationUnavailable('source_byte_limit')
            digest.update(chunk)
            if mirror is not None:
                mirror.write(chunk)
        if size != meta.st_size or _file_key(os.fstat(stream.fileno())) != opened or _file_key(path.lstat()) != before:
            raise ObservationUnavailable('checkout_changed_while_observing')
    return digest.digest(), size


def observe_checkout(root, git, *, copy_to=None):
    """Digest HEAD, index and visible files; optionally copy those bytes into a private empty directory."""
    initial = _inventory(git)
    head, index, untracked = initial
    tracked = set()
    for entry in _entries(index):
        meta, sep, path = entry.partition(b'\t')
        if meta[:1] == b'S' or meta[:1].islower():
            raise ObservationUnavailable('hidden_index_entries')
        if not sep or not path or not INDEX_ENTRY.fullmatch(meta) or path in tracked:
            raise ObservationUnavailable('unsupported_index_entry')
        tracked.add(path)
    paths = tracked | set(_entries(untracked))
    if len(paths) > MAX_PATHS:
        raise ObservationUnavailable('source_path_limit')
    digest = sha256()

    def field(value):
        digest.update(len(value).to_bytes(8, 'big'))
        digest.update(value)

    field(SNAPSHOT_POLICY.encode('ascii'))
    field(head.encode('ascii'))
    field(index)
    remaining = MAX_BYTES
    try:
        for raw in sorted(paths):
            path, meta = _source_path(root, raw)
            field(raw)
            if path is None:
                if raw not in tracked:
                    raise ObservationUnavailable('checkout_changed_while_observing')
                field(b'missing')
                continue
            destination = None if copy_to is None else copy_to / os.fsdecode(raw)
            contents, size = _file_digest(path, meta, remaining, destination)
            remaining -= size
            executable = os.name != 'nt' and meta.st_mode & stat.S_IXUSR
            if destination is not None and executable:
                destination.chmod(0o700)
            field(b'executable' if executable else b'regular')
            field(contents)
    except (OSError, UnicodeError) as exc:
        raise ObservationUnavailable('source_unreadable') from exc
    if _inventory(git) != initial:
        raise ObservationUnavailable('checkout_changed_while_observing')
    return {'head': head, 'sha256': digest.hexdigest()}


def is_observation(value):
    return (type(value) is dict and value.keys() == {'head', 'sha256'}
            and isinstance(value['head'], str) and HEAD_ID.fullmatch(value['head']) is not None
            and isinstance(value['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', value['sha256']) is not None)
