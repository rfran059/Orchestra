"""Show one trusted Python regression test catching a local baseline behavior."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir

from . import checkout_binding
from .project_workflow import ScopeUnavailable, _git, _process_env, _worktree_root

SCHEMA = 'orchestra.regression-proof.v1'
TIMEOUT = 60
EXPECTED = ('pass', 'expected_assertion', 'pass')
WORKER = Path(__file__).resolve().with_name('prove_test_worker.py')


class ProofUnavailable(ValueError):
    """A stable reason the selected test did not prove its regression."""


def python_path(value):
    if (len(value) > 400 or '\\' in value or ':' in value or '\x00' in value
            or any(part.lower() in {'', '.', '..', '.git'} for part in value.split('/'))
            or not value.endswith('.py')):
        raise ProofUnavailable('invalid_python_path')
    return PurePosixPath(value)


def baseline_bytes(repo, base, head, path):
    if not checkout_binding.HEAD_ID.fullmatch(base):
        raise ProofUnavailable('invalid_base')
    resolved = _git(repo, 'rev-parse', '--verify', f'{base}^{{commit}}', failure='base_unavailable')
    if resolved.strip() != base.encode('ascii'):
        raise ProofUnavailable('invalid_base')
    ancestor = _git(repo, 'merge-base', base, head, absent_ok=True, failure='base_unavailable')
    if ancestor.strip() != base.encode('ascii'):
        raise ProofUnavailable('base_not_ancestor')
    entry = _git(repo, '--literal-pathspecs', 'ls-tree', '-z', base, '--', str(path))
    header, sep, name = entry.partition(b'\t')
    if not sep or name.rstrip(b'\0').decode('utf-8') != str(path):
        raise ProofUnavailable('baseline_file_unavailable')
    mode, kind, oid = header.split(b' ')
    if mode not in {b'100644', b'100755'} or kind != b'blob':
        raise ProofUnavailable('baseline_file_unavailable')
    return _git(repo, 'cat-file', 'blob', oid.decode('ascii'), failure='baseline_file_unavailable')


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def run_phase(root, label, test, implementation, test_id, message):
    def boundary():
        return digest(root / test), digest(root / implementation)

    before = boundary()
    sidecar = root.parent / 'result.json'
    env = {key: value for key, value in _process_env().items()
           if key.upper() not in {'HOME', 'USERPROFILE', 'XDG_CONFIG_HOME', 'TMP', 'TEMP', 'TMPDIR'}}
    env.update(HOME=str(root), USERPROFILE=str(root), TMP=str(root), TEMP=str(root), TMPDIR=str(root))
    command = [sys.executable, '-I', '-S', '-B', str(WORKER), str(sidecar), str(test), test_id, message]
    try:
        child = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIMEOUT)
        if child.returncode != 0 or not sidecar.is_file() or sidecar.stat().st_size > 64:
            raise ProofUnavailable('test_not_observed')
        result = json.loads(sidecar.read_bytes())
    except subprocess.TimeoutExpired as exc:
        raise ProofUnavailable('test_timeout') from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ProofUnavailable('test_not_observed') from exc
    if result not in (*EXPECTED, 'not_verified'):
        raise ProofUnavailable('test_not_observed')
    if boundary() != before:
        raise ProofUnavailable('phase_files_changed')
    return {'phase': label, 'outcome': result, 'test_sha256': before[0], 'implementation_sha256': before[1]}


def collect_proof(args):
    report = {'schema': SCHEMA, 'status': 'not_verified', 'reason': None, 'base': args.base,
              'selection': None, 'checkout': {'before': None, 'after': None}, 'phases': []}
    try:
        repo = _worktree_root(args.repo)
        test = python_path(args.test_file)
        implementation = python_path(args.implementation)
        parts = args.test_id.split('.')
        if len(parts) < 3 or not all(part.isidentifier() for part in parts):
            raise ProofUnavailable('invalid_test_id')
        if '.'.join(test.with_suffix('').parts) != '.'.join(parts[:-2]):
            raise ProofUnavailable('test_not_observed')
        if test == implementation or not 1 <= len(args.expected_assertion) <= 1024:
            raise ProofUnavailable('invalid_regression_selection')
        report['selection'] = {'test_file': str(test), 'implementation_file': str(implementation), 'test_id': args.test_id}
        scratch = Path(gettempdir()).resolve()
        if scratch.is_relative_to(repo):
            raise ProofUnavailable('scratch_inside_checkout')
        def git(*command):
            return _git(repo, *command)

        head = git('rev-parse', '--verify', 'HEAD^{commit}').decode('ascii').strip()
        baseline = baseline_bytes(repo, args.base, head, implementation)
        with TemporaryDirectory(prefix='orchestra-prove-', dir=scratch) as temporary:
            root = Path(temporary)
            snapshot = root / 'captured'
            snapshot.mkdir()
            report['checkout']['before'] = checkout_binding.observe_checkout(repo, git, copy_to=snapshot)
            if report['checkout']['before']['head'] != head:
                raise ProofUnavailable('checkout_changed')
            # -B prevents writes, not imports from a copied bytecode cache.
            if any(path.suffix.lower() in {'.pyc', '.pyo'} for path in snapshot.rglob('*')):
                raise ProofUnavailable('compiled_python_in_checkout')
            if not (snapshot / test).is_file() or not (snapshot / implementation).is_file():
                raise ProofUnavailable('selected_file_unavailable')
            if (snapshot / test).samefile(snapshot / implementation):
                raise ProofUnavailable('invalid_regression_selection')
            test_hash = digest(snapshot / test)
            candidate_hash = digest(snapshot / implementation)
            baseline_hash = sha256(baseline).hexdigest()
            if candidate_hash == baseline_hash:
                raise ProofUnavailable('unchanged_implementation')
            workspace = root / 'workspace'
            for label in ('candidate_before', 'baseline', 'candidate_after'):
                with TemporaryDirectory(prefix='phase-', dir=root) as staging:
                    fresh = Path(staging) / 'workspace'
                    shutil.copytree(snapshot, fresh / 'checkout')
                    if label == 'baseline':
                        (fresh / 'checkout' / implementation).write_bytes(baseline)
                    # Present the same paths and arguments to every worker. Return
                    # each used copy to its own cleanup context after execution.
                    fresh.rename(workspace)
                    try:
                        result = run_phase(workspace / 'checkout', label, test, implementation,
                                           args.test_id, args.expected_assertion)
                    finally:
                        workspace.rename(fresh)
                if (result['test_sha256'] != test_hash
                        or result['implementation_sha256'] != (baseline_hash if label == 'baseline' else candidate_hash)):
                    raise ProofUnavailable('phase_files_changed')
                report['phases'].append(result)
        if tuple(phase['outcome'] for phase in report['phases']) != EXPECTED:
            raise ProofUnavailable('regression_not_proven')
    except (ScopeUnavailable, checkout_binding.ObservationUnavailable, ProofUnavailable) as exc:
        report['reason'] = str(exc)
    except (OSError, UnicodeError):
        report['reason'] = 'proof_io_failure'
    if report['checkout']['before'] is not None:
        try:
            report['checkout']['after'] = checkout_binding.observe_checkout(repo, git)
        except (ScopeUnavailable, checkout_binding.ObservationUnavailable):
            report['reason'] = 'checkout_readback_unavailable'
        else:
            if report['checkout']['before'] != report['checkout']['after']:
                report['reason'] = 'checkout_changed'
    if report['reason'] is None:
        report['status'] = 'verified'
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--repo', type=Path, required=True, help='trusted Git checkout root')
    parser.add_argument('--base', required=True, help='full local ancestor commit ID')
    parser.add_argument('--test-file', required=True, help='repository-relative Python test file')
    parser.add_argument('--implementation', required=True, help='repository-relative Python implementation file')
    parser.add_argument('--test-id', required=True, help='module.Class.test_method')
    parser.add_argument('--expected-assertion', required=True, help='exact built-in AssertionError message')
    report = collect_proof(parser.parse_args(argv))
    print(json.dumps(report, sort_keys=True))
    return 0 if report['status'] == 'verified' else 2


if __name__ == '__main__':
    raise SystemExit(main())
