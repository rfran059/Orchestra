"""Verify an exact, trusted Orchestra commit without installing or enabling it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

from .candidate_privacy import scan_archive
from .prepare_host_fixture import PreparationError, archive_filter, git
from .verify import (PLAN_JUDGE_CHECKS, PORTABLE_PYTHON_TIMEOUT, PROVIDER_GUARD_CHECKS, REACT_FILES, RESIDENT_IDENTITY_CHECK,
                     ReactFixtureUnavailable, fixture_environment, probe_react)
from .verify_candidate_package import Mismatch, NotVerified, entries


PACKAGE_CHECK = "scripts/verify_candidate_package.py"
REQUIRED_SCRIPTS = (PACKAGE_CHECK, "scripts/verify.py", "scripts/verify_pinned_host.py")
OUTCOME_OVERLAY = "docs/patches/bound-child-outcomes.patch"
BASALT_OVERLAY = "docs/patches/orchestra-basalt.patch"
PARALLEL_OVERLAY = "docs/patches/orchestra-parallel.patch"
PARALLEL_SMOKE = "scripts/parallel_loopback_smoke.py"
PROVIDER_GUARD_OVERLAY = "docs/patches/orchestra-provider-guard.patch"
RESIDENT_IDENTITY_OVERLAY = "docs/patches/orchestra-resident-identity.patch"
PROVIDER_GUARD_SMOKE = "scripts/provider_guard_loopback_smoke.py"
SESSION_ROUTING_OVERLAY = "docs/patches/orchestra-session-routing.patch"
SESSION_ROUTING_OUTCOME_OVERLAY = "docs/patches/orchestra-session-routing-outcome.patch"
NATIVE_GOAL_OVERLAY = "docs/patches/orchestra-native-goal.patch"
WORKER_AUTHORITY_OVERLAY = "docs/patches/orchestra-worker-authority.patch"
WORKER_AUTHORITY_NO_TOOLS_OVERLAY = "docs/patches/orchestra-worker-authority-no-tools.patch"
WORKER_SUPERVISION_OVERLAY = "docs/patches/orchestra-worker-supervision.patch"
WORKER_RUNTIME_MARKER = b"PASS host-orchestra-worker-runtime"
WORKER_RUNTIME_PASSES = {WORKER_RUNTIME_MARKER, *(f"PASS {name}".encode("ascii") for name, _ in PLAN_JUDGE_CHECKS)}
BASE_OVERLAYS = frozenset({"admission", "refusal", "deadline", "ordered_steps"})
COMMIT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
SHA256 = re.compile(r"[0-9a-f]{64}")
RELEASE_SUMMARY = "release-summary.md"


def checkout_root(path):
    root = path.resolve(strict=True)
    top = git(root, "rev-parse", "--show-toplevel", stage="Resolve checkout root")
    if Path(os.fsdecode(top.rstrip(b"\r\n"))).resolve(strict=True) != root:
        raise NotVerified("Use checkout roots, not subdirectories.")
    return root


def candidate_tree(repo, commit):
    if not COMMIT_ID.fullmatch(commit):
        raise NotVerified("Provide the full commit ID, not a branch, tag, or abbreviated ID.")
    resolved = git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}", stage="Resolve candidate commit")
    if resolved.decode("ascii").strip() != commit:
        raise NotVerified("The supplied ID must identify the commit itself.")
    tree = git(repo, "rev-parse", "--verify", f"{commit}^{{tree}}",
               stage="Resolve candidate tree").decode("ascii").strip()
    # These are Git object identities, not security claims about an untrusted repo.
    expected = {}
    rows = git(repo, "ls-tree", "-rz", "--full-tree", tree, stage="Read candidate inventory")
    for row in rows.split(b"\0")[:-1]:
        meta, raw_name = row.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise NotVerified("Candidate must contain only ordinary files (no links or submodules).")
        expected[raw_name.decode("utf-8")] = oid
    if any(name not in expected for name in REQUIRED_SCRIPTS):
        raise NotVerified("The candidate does not contain all required verification scripts.")
    return tree, expected


def require_tree(root, expected, label, algorithm):
    actual = entries(root, label)
    if missing := expected.keys() - actual.keys():
        raise Mismatch(f"{label}: missing: {min(missing)}")
    if extra := actual.keys() - expected.keys():
        raise Mismatch(f"{label}: unexpected: {min(extra)}")
    for name, path in sorted(actual.items()):
        data = path.read_bytes()
        blob = hashlib.new(algorithm, usedforsecurity=False)
        blob.update(f"blob {len(data)}\0".encode("ascii"))
        blob.update(data)
        if blob.hexdigest() != expected[name]:
            raise Mismatch(f"{label}: differs: {name}")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def host_identity(log, *, outcome_digest, basalt_digest=None, parallel_digest=None, provider_guard_digest=None,
                  resident_identity_digest=None, session_routing_digest=None, session_routing_outcome_digest=None,
                  native_goal_digest=None, worker_authority_digest=None, worker_authority_no_tools_digest=None,
                  worker_supervision_digest=None):
    """Read provenance only after the host gate has returned success."""
    prefix = b"PREPARED pinned-host "
    negative_prefix = b"PREPARED Basalt-unguarded "
    worker_digests = (worker_authority_digest, worker_authority_no_tools_digest, worker_supervision_digest)
    has_worker = any(digest is not None for digest in worker_digests)
    required_passes = set()
    if basalt_digest is not None:
        required_passes.update({b"PASS host-orchestra-basalt-unsupported-in_process",
                                b"PASS host-orchestra-basalt-unsupported-host"})
    if provider_guard_digest is not None:
        required_passes.update(f"PASS {name}".encode("ascii") for name, _ in PROVIDER_GUARD_CHECKS)
        required_passes.update({b"PASS host-orchestra-basalt-in_process", b"PASS host-orchestra-basalt-host",
                                f"PASS {RESIDENT_IDENTITY_CHECK[0]}".encode("ascii")})
    if session_routing_digest is not None:
        required_passes.update({b"PASS session-routing admission (in_process)",
                                b"PASS session-routing admission (host)",
                                b"PASS host-orchestra-session-routing-unit"})
    if native_goal_digest is not None:
        required_passes.update({f"PASS native owning-chat {check} ({mode})".encode("ascii")
                                for mode in ("in_process", "host")
                                for check in ("goal create/readback", "task list merge/readback")})
        required_passes.add(b"PASS host-orchestra-native-goal-unit")
    if has_worker:
        required_passes.update(WORKER_RUNTIME_PASSES)
    records, negatives, passed = [], [], set()
    runtime_passes, misplaced_passes = [], []
    in_guarded = False
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(prefix):
                records.append(line[len(prefix):])
                in_guarded = not negatives
            elif line.startswith(negative_prefix):
                negatives.append(line[len(negative_prefix):])
                in_guarded = False
            else:
                marker = line.rstrip(b"\r\n")
                if marker in WORKER_RUNTIME_PASSES:
                    (runtime_passes if in_guarded else misplaced_passes).append(marker)
                if marker in required_passes:
                    passed.add(marker)
    try:
        raw, = records
        data = json.loads(raw)
        fields = {key: data[key] for key in ("hermes_commit", "hermes_tree", "archive_sha256", "overlay_sha256")}
        overlays = fields["overlay_sha256"]
        expected = BASE_OVERLAYS if outcome_digest is None else BASE_OVERLAYS | {"bound_outcomes"}
        if basalt_digest is not None:
            expected = expected | {"basalt"}
        if parallel_digest is not None:
            expected = expected | {"parallel_slots"}
        if provider_guard_digest is not None:
            if any(digest is None for digest in (outcome_digest, basalt_digest, parallel_digest, resident_identity_digest)):
                raise ValueError("missing provider guard prerequisites")
            expected = expected | {"provider_guard", "resident_identity"}
        if session_routing_digest is not None:
            if provider_guard_digest is None or session_routing_outcome_digest is None:
                raise ValueError("missing session-routing prerequisites")
            expected = expected | {"session_routing"}
        if native_goal_digest is not None:
            expected = expected | {"native_goal"}
        if has_worker:
            if (not all(digest is not None for digest in worker_digests)
                    or any(digest is None for digest in (
                        outcome_digest, basalt_digest, parallel_digest, provider_guard_digest,
                        resident_identity_digest, session_routing_digest, session_routing_outcome_digest,
                        native_goal_digest))):
                raise ValueError("missing worker runtime prerequisites")
            expected = expected | {"worker_authority", "worker_authority_no_tools", "worker_supervision"}
        if (not COMMIT_ID.fullmatch(fields["hermes_commit"]) or not COMMIT_ID.fullmatch(fields["hermes_tree"])
                or not SHA256.fullmatch(fields["archive_sha256"]) or not isinstance(overlays, dict)
                or overlays.keys() != expected or overlays.get("bound_outcomes") != outcome_digest
                or overlays.get("basalt") != basalt_digest
                or overlays.get("parallel_slots") != parallel_digest
                or overlays.get("provider_guard") != provider_guard_digest
                or overlays.get("resident_identity") != resident_identity_digest
                or overlays.get("session_routing") != session_routing_digest
                or overlays.get("native_goal") != native_goal_digest
                or overlays.get("worker_authority") != worker_authority_digest
                or overlays.get("worker_authority_no_tools") != worker_authority_no_tools_digest
                or overlays.get("worker_supervision") != worker_supervision_digest
                or not all(SHA256.fullmatch(digest) for digest in overlays.values())):
            raise ValueError("invalid host identity")
        if passed != required_passes:
            raise ValueError("missing host loopback evidence")
        if misplaced_passes or sorted(runtime_passes) != sorted(WORKER_RUNTIME_PASSES if has_worker else ()):
            raise ValueError("missing worker runtime host evidence")
        if basalt_digest is not None:
            negative_raw, = negatives
            negative = json.loads(negative_raw)
            base = {key: value for key, value in overlays.items()
                    if key not in {"basalt", "parallel_slots", "provider_guard", "resident_identity",
                                   "worker_authority", "worker_authority_no_tools", "worker_supervision"}}
            if session_routing_outcome_digest is not None:
                base["session_routing"] = session_routing_outcome_digest
            sources = (data["host_source"], negative["host_source"])
            if (not all(isinstance(source, str) and source for source in sources)
                    or sources[0] == sources[1]
                    or any(negative[key] != fields[key] for key in fields if key != "overlay_sha256")
                    or negative["overlay_sha256"] != base):
                raise ValueError("unverified unguarded Basalt fixture")
    except (KeyError, TypeError, ValueError) as exc:
        raise NotVerified("Expected one valid host preparation record in host.log.") from exc
    return fields


def run_lane(run, source, name, command, env):
    log = run / f"{name}.log"
    print(f"RUN {name} ({log})", flush=True)
    # Leave time for the portable schema, Desktop, React, and API checks after Python.
    timeout = PORTABLE_PYTHON_TIMEOUT + 300 if name == "portable" else 1200
    try:
        with log.open("xb") as stream:
            result = subprocess.run(command, cwd=source, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NotVerified(f"{name} could not finish ({type(exc).__name__}); see {log}.") from exc
    if result.returncode == 1:
        raise Mismatch(f"{name} failed; see {log}.")
    if result.returncode:
        raise NotVerified(f"{name} returned {result.returncode}; see {log}.")
    return log.name


def release_summary(receipt):
    """Summarize this successful local run without inferring extra coverage."""
    return f"""# Orchestra candidate release summary

- Orchestra commit: `{receipt['commit']}`
- Orchestra tree: `{receipt['tree']}`
- Hermes fixture commit: `{receipt['hermes']['hermes_commit']}`
- Hermes fixture tree: `{receipt['hermes']['hermes_tree']}`
- Evidence: [receipt.json](receipt.json), with hashes for the archive and lane logs.

## Verified in this run

The exported source and copied Desktop bundle matched the expected Git tree's
file inventory and contents at the required readbacks. The archive digest
matched the clean publication privacy preflight and the final readback. The
preflight checks specific disclosure patterns, not all possible secrets.
The following verification commands exited zero. See each log for what ran and
what was skipped:

- Candidate package and Desktop bundle: [package.log](package.log).
- Portable checkout checks: [portable.log](portable.log).
- Pinned Hermes fixture checks: [host.log](host.log).

## Unverified coverage

- Native Electron and installer-to-loader behavior on the target profile.
- Live provider routing, model availability, and production behavior.
- Changes restored between readbacks. The local run directory is writable;
  this summary and its receipt are not signed attestations.

## Operator actions

- Review the exact candidate IDs, lane logs, and unverified coverage.
- Keep installation and activation separate from local verification. This
  summary does not authorize either action, a push, or a release.
"""


def verify_release(args):
    repo = checkout_root(args.repo)
    hermes = checkout_root(args.hermes_repo)
    scratch = args.scratch.resolve(strict=True)
    react = args.react_root.resolve(strict=True)
    overlay = args.admission_overlay.resolve(strict=True)
    if not scratch.is_dir() or not overlay.is_file():
        raise NotVerified("Provide an existing scratch directory and admission patch.")
    if any(scratch.is_relative_to(root) for root in (repo, hermes)):
        raise NotVerified("Scratch must be outside the source checkouts.")
    if not all((react / name).is_file() for name in REACT_FILES):
        raise NotVerified("The React fixture is incomplete; provide the locked node_modules directory.")
    tree, expected = candidate_tree(repo, args.commit)
    algorithm = "sha1" if len(args.commit) == 40 else "sha256"
    run = Path(tempfile.mkdtemp(prefix="orchestra-candidate-", dir=scratch))
    print(f"Candidate run: {run}", flush=True)
    home = run / "process-home"
    home.mkdir()
    env = fixture_environment(os.environ, str(home))
    env["ORCHESTRA_REACT_ROOT"] = str(react)
    react_log = run / "react-preflight.log"
    try:
        with react_log.open("xb") as stream:
            probe_react(react, env, cwd=run, output=stream)
    except ReactFixtureUnavailable as exc:
        raise NotVerified(f"{exc}; see {react_log}.") from exc
    archive_path = run / "candidate.tar"
    with archive_path.open("xb") as stream:
        git(repo, "archive", "--format=tar", args.commit, stage="Export candidate commit", stdout=stream)
    privacy = scan_archive(archive_path)
    if privacy["status"] != "pass":
        diagnostic = run / "privacy.json"
        diagnostic.write_text(json.dumps(privacy, sort_keys=True) + "\n", encoding="utf-8")
        if privacy["status"] == "fail":
            raise Mismatch(f"Candidate privacy preflight found disclosures; see {diagnostic}.")
        raise NotVerified(f"Candidate privacy preflight could not finish; see {diagnostic}.")
    archive_digest = privacy["archive_sha256"]
    source = run / "source"
    source.mkdir()
    with tarfile.open(archive_path, mode="r:") as archive:
        if archive.pax_headers.get("comment") != args.commit:
            raise NotVerified("Candidate archive does not identify the requested commit.")
        archive.extractall(source, filter=archive_filter)
    require_tree(source, expected, "Candidate source", algorithm)
    outcome_digest = sha256(source / OUTCOME_OVERLAY) if OUTCOME_OVERLAY in expected else None
    basalt_digest = sha256(source / BASALT_OVERLAY) if BASALT_OVERLAY in expected else None
    parallel_digest = sha256(source / PARALLEL_OVERLAY) if PARALLEL_OVERLAY in expected else None
    provider_guard_digest = sha256(source / PROVIDER_GUARD_OVERLAY) if PROVIDER_GUARD_OVERLAY in expected else None
    resident_identity_digest = sha256(source / RESIDENT_IDENTITY_OVERLAY) if RESIDENT_IDENTITY_OVERLAY in expected else None
    routing_digest = sha256(source / SESSION_ROUTING_OVERLAY) if SESSION_ROUTING_OVERLAY in expected else None
    routing_outcome_digest = (sha256(source / SESSION_ROUTING_OUTCOME_OVERLAY)
                              if SESSION_ROUTING_OUTCOME_OVERLAY in expected else None)
    native_goal_digest = sha256(source / NATIVE_GOAL_OVERLAY) if NATIVE_GOAL_OVERLAY in expected else None
    worker_authority_digest = (sha256(source / WORKER_AUTHORITY_OVERLAY)
                               if WORKER_AUTHORITY_OVERLAY in expected else None)
    worker_authority_no_tools_digest = (sha256(source / WORKER_AUTHORITY_NO_TOOLS_OVERLAY)
                                        if WORKER_AUTHORITY_NO_TOOLS_OVERLAY in expected else None)
    worker_supervision_digest = (sha256(source / WORKER_SUPERVISION_OVERLAY)
                                 if WORKER_SUPERVISION_OVERLAY in expected else None)
    worker_digests = (worker_authority_digest, worker_authority_no_tools_digest, worker_supervision_digest)
    has_worker_files = all(digest is not None for digest in worker_digests)
    if any(digest is not None for digest in worker_digests) != has_worker_files:
        raise NotVerified("The worker-runtime host patches must ship together.")
    if (parallel_digest is not None) != (PARALLEL_SMOKE in expected) or (
            parallel_digest is not None and (basalt_digest is None or outcome_digest is None)):
        raise NotVerified("The session-slot patch, smoke, and prerequisite overlays must ship together.")
    has_guard = provider_guard_digest is not None
    if (has_guard != (PROVIDER_GUARD_SMOKE in expected) or has_guard != (resident_identity_digest is not None)
            or (has_guard and parallel_digest is None)):
        raise NotVerified("The provider guard patch, smoke, and prerequisite overlays must ship together.")
    if bool(routing_digest) != bool(routing_outcome_digest) or (routing_digest and not has_guard):
        raise NotVerified("Both session-routing host patches and the full provider-guard prerequisites must ship together.")
    if bool(routing_digest) != bool(native_goal_digest):
        raise NotVerified("The session-routing and native-goal host patches must ship together.")
    if has_worker_files and any(digest is None for digest in (
            outcome_digest, basalt_digest, parallel_digest, provider_guard_digest, resident_identity_digest,
            routing_digest, routing_outcome_digest, native_goal_digest)):
        raise NotVerified("The worker-runtime host patches require the full session-routing and provider-guard stack.")

    desktop = run / "desktop-copy"
    shutil.copytree(source / "desktop", desktop)
    python = (sys.executable, "-B", "-E", "-s")
    logs = [run_lane(run, source, "package", (*python, PACKAGE_CHECK, "--repo", repo,
                     "--commit", args.commit, "--installed-package", source, "--desktop-copy", desktop), env)]
    logs.append(run_lane(run, source, "portable", (*python, "scripts/verify.py", "--require-react", "--require-api"), env))
    require_tree(source, expected, "Candidate source", algorithm)
    # The pinned gate allocates its own unique run; don't nest its large checkout
    # under this run as its longest member paths can fail to extract on Windows.
    outcome_flags = ("--bound-outcomes",) if outcome_digest is not None else ()
    basalt_flags = ("--basalt",) if basalt_digest is not None else ()
    parallel_flags = ("--parallel-slots",) if parallel_digest is not None else ()
    provider_guard_flags = ("--provider-guard",) if provider_guard_digest is not None else ()
    routing_flags = ("--session-routing",) if routing_digest is not None else ()
    worker_flags = ("--worker-runtime",) if has_worker_files else ()
    logs.append(run_lane(run, source, "host", (*python, "-m", "scripts.verify_pinned_host",
                         "--hermes-repo", hermes, "--admission-overlay", overlay, "--scratch", scratch,
                         *outcome_flags, *basalt_flags, *parallel_flags, *provider_guard_flags, *routing_flags,
                         *worker_flags), env))

    require_tree(source, expected, "Candidate source", algorithm)
    require_tree(desktop, {name.removeprefix("desktop/"): oid for name, oid in expected.items()
                           if name.startswith("desktop/")}, "Desktop copy", algorithm)
    if sha256(archive_path) != archive_digest:
        raise Mismatch("Candidate archive changed during verification.")
    receipt = {"schema": 2, "run_id": run.name, "commit": args.commit, "tree": tree, "status": "pass",
               "privacy": privacy,
               "roots": {"package": source.name, "desktop": desktop.name},
               "hermes": host_identity(run / "host.log", outcome_digest=outcome_digest, basalt_digest=basalt_digest,
                                       parallel_digest=parallel_digest, provider_guard_digest=provider_guard_digest,
                                       resident_identity_digest=resident_identity_digest,
                                       session_routing_digest=routing_digest,
                                       session_routing_outcome_digest=routing_outcome_digest,
                                       native_goal_digest=native_goal_digest,
                                       worker_authority_digest=worker_authority_digest,
                                       worker_authority_no_tools_digest=worker_authority_no_tools_digest,
                                       worker_supervision_digest=worker_supervision_digest),
               "sha256": {archive_path.name: archive_digest, **{name: sha256(run / name) for name in logs}}}
    temporary = run / "receipt.tmp"
    temporary.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    summary = run / "release-summary.tmp"
    summary.write_text(release_summary(receipt), encoding="utf-8")
    summary.replace(run / RELEASE_SUMMARY)
    path = run / "receipt.json"
    temporary.replace(path)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, required=True, help="trusted local Orchestra checkout root")
    parser.add_argument("--commit", required=True, help="full Orchestra commit ID")
    parser.add_argument("--hermes-repo", type=Path, required=True, help="trusted local Hermes checkout root")
    parser.add_argument("--admission-overlay", type=Path, required=True, help="reviewed consolidated admission patch")
    parser.add_argument("--react-root", type=Path, required=True, help="trusted locked React node_modules directory")
    parser.add_argument("--scratch", type=Path, required=True, help="existing scratch outside both checkouts")
    try:
        receipt = verify_release(parser.parse_args(argv))
    except Mismatch as exc:
        print(f"FAIL candidate-release ({exc})", flush=True)
        return 1
    except (NotVerified, PreparationError) as exc:
        print(f"NOT VERIFIED candidate-release ({exc})", flush=True)
        return 2
    except (OSError, RuntimeError, tarfile.TarError, ValueError) as exc:
        print(f"NOT VERIFIED candidate-release ({type(exc).__name__})", flush=True)
        return 2
    print(f"PASS candidate-release ({receipt})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
