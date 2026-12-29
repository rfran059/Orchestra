"""Attribute an already observed, named head failure without running any check.

Provide one UTF-8 JSON object per commit (at most 64 KiB each):
  {"schema":"orchestra.failure-observation.v1","commit":"<full commit ID>",
   "check_id":"<check identity>","outcome":"failed","complete":true,
   "failure_id":"<test or diagnostic name>","signature":"<exact signature>",
   "source_paths":["<implicated repository-relative path>"]}

The producer is responsible for collecting complete observations on the
specified commits and identifying all implicated paths. This advisory checks
consistency and committed history, not the provenance of those observations.
Both attribution outcomes exit 1: pre-existing does not make a check pass.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic


OBSERVATION_SCHEMA = 'orchestra.failure-observation.v1'
REPORT_SCHEMA = 'orchestra.base-red.v1'
MAX_OBSERVATION_BYTES = 64 * 1024
MAX_PATHS = 32
GIT_TIMEOUT = 60
OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
FIELDS = {'schema', 'commit', 'check_id', 'outcome', 'complete', 'failure_id',
          'signature', 'source_paths'}


class NoAttribution(ValueError):
    """The supplied evidence cannot establish a pre-existing failure."""


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate key')
        obj[key] = value
    return obj


def text(value, limit):
    return (isinstance(value, str) and len(value) <= limit and bool(value.strip())
            and all(not 0xD800 <= ord(char) <= 0xDFFF for char in value))


def source_path(value):
    return (text(value, 256) and ':' not in value and '\\' not in value
            and all(ord(char) >= 32 and ord(char) != 127 for char in value)
            and all(part and part not in {'.', '..'} and part.lower() != '.git'
                    for part in value.split('/')))


def read_observation(path, commit, check, role):
    try:
        if not path.is_file():
            raise OSError('not a regular file')
        with path.open('rb') as stream:
            raw = stream.read(MAX_OBSERVATION_BYTES + 1)
    except OSError as exc:
        raise NoAttribution(f'{role}_observation_unavailable') from exc
    if len(raw) > MAX_OBSERVATION_BYTES:
        raise NoAttribution(f'{role}_observation_too_large')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (ValueError, RecursionError) as exc:
        raise NoAttribution(f'{role}_observation_invalid') from exc
    if not isinstance(data, dict) or data.keys() != FIELDS or data['schema'] != OBSERVATION_SCHEMA:
        raise NoAttribution(f'{role}_observation_invalid')
    if data['commit'] != commit or data['check_id'] != check:
        raise NoAttribution(f'{role}_observation_identity_mismatch')
    if data['outcome'] != 'failed' or data['complete'] is not True:
        raise NoAttribution(f'{role}_failure_not_complete')
    if not text(data['failure_id'], 512) or not text(data['signature'], 8192):
        raise NoAttribution(f'{role}_failure_unnamed_or_unsigned')
    paths = data['source_paths']
    if (not isinstance(paths, list) or not 1 <= len(paths) <= MAX_PATHS
            or not all(source_path(path) for path in paths) or len(set(paths)) != len(paths)):
        raise NoAttribution(f'{role}_source_paths_invalid')
    return data


def check_committed_history(repo, base, head, paths):
    # Compare exact local Git objects. Do not inherit repository overrides,
    # follow replacement objects, or fetch missing objects from a promisor.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_GRAFT_FILE=os.devnull,
               GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='', GIT_OPTIONAL_LOCKS='0')
    deadline = monotonic() + GIT_TIMEOUT

    def git(*args, statuses=(0,), data=None):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise NoAttribution('git_unavailable')
        try:
            result = subprocess.run(
                ['git', '--no-pager', '--literal-pathspecs', *args], cwd=repo, env=env,
                input=data, stdin=subprocess.DEVNULL if data is None else None,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=remaining, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NoAttribution('git_unavailable') from exc
        if result.returncode not in statuses:
            raise NoAttribution('git_unavailable')
        return result

    root = git('rev-parse', '--show-toplevel', statuses=(0, 128))
    if root.returncode or not root.stdout.endswith(b'\n'):
        raise NoAttribution('checkout_unavailable')
    repo = Path(os.fsdecode(root.stdout[:-1]))
    if git('rev-parse', '--is-shallow-repository').stdout.splitlines() != [b'false']:
        raise NoAttribution('incomplete_git_history')
    object_format = git('rev-parse', '--show-object-format').stdout.strip()
    width = {b'sha1': 40, b'sha256': 64}.get(object_format)
    if len(base) != width or len(head) != width:
        raise NoAttribution('invalid_commit_pins')
    for pin in (base, head):
        if git('cat-file', '-t', pin, statuses=(0, 128)).stdout.splitlines() != [b'commit']:
            raise NoAttribution('commit_unavailable')
    if git('merge-base', '--is-ancestor', base, head, statuses=(0, 1)).returncode:
        raise NoAttribution('base_not_ancestor')
    # Walk the selected history (including merge parents), not just an
    # endpoint diff: a committed touch followed by a revert still counts.
    # Query paths literally in small batches to stay below Windows argv bounds.
    paths = sorted(paths)
    for offset in range(0, len(paths), 8):
        result = git('log', '--full-history', '--diff-merges=separate', '--max-count=1', '--format=%H',
                     '--no-show-signature', '--no-notes', '--no-decorate', '--no-color',
                     '--no-renames', f'{base}..{head}', '--', *paths[offset:offset + 8])
        if result.stdout:
            raise NoAttribution('implicated_path_touched')
    # Reject typos and untracked paths rather than counting them as unchanged.
    # No %(rest) in this batch format: spaces in path names are literal.
    queries = ''.join(f'{pin}:{path}\n' for pin in (base, head) for path in paths).encode('utf-8')
    kinds = git('cat-file', '--batch-check=%(objecttype)', data=queries).stdout.splitlines()
    if len(kinds) != 2 * len(paths) or any(kind not in {b'blob', b'tree'} for kind in kinds):
        raise NoAttribution('implicated_path_unavailable')


def attribute(args):
    report = {'schema': REPORT_SCHEMA, 'base': args.base, 'head': args.head,
              'check_id': args.check, 'attribution': 'unattributed', 'head_outcome': 'unknown'}
    try:
        if not OID.fullmatch(args.base) or not OID.fullmatch(args.head) or args.base == args.head:
            raise NoAttribution('invalid_commit_pins')
        if not text(args.check, 512):
            raise NoAttribution('invalid_check_identity')
        head = read_observation(args.head_observation, args.head, args.check, 'head')
        report.update(head_outcome='failed', failure_id=head['failure_id'])
        base = read_observation(args.base_observation, args.base, args.check, 'base')
        if base['failure_id'] != head['failure_id'] or base['signature'] != head['signature']:
            raise NoAttribution('failure_mismatch')
        paths = set(base['source_paths']) | set(head['source_paths'])
        check_committed_history(args.repo, args.base, args.head, paths)
    except NoAttribution as exc:
        report['reason'] = str(exc)
    else:
        report.update(attribution='pre-existing', reason='matched_failure_untouched_paths')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--repo', type=Path, default=Path.cwd(), help='local checkout (default: current directory)')
    parser.add_argument('--base', required=True, help='full base commit object ID')
    parser.add_argument('--head', required=True, help='full head commit object ID')
    parser.add_argument('--check', required=True, help='exact check identity present in both observations')
    parser.add_argument('--base-observation', type=Path, required=True)
    parser.add_argument('--head-observation', type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(attribute(args), sort_keys=True))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
