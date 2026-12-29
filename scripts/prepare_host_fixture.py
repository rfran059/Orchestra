"""Prepare a disposable source fixture from pinned local Hermes inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile


HOST_COMMIT = "a6a705983d77be85fa50121eb5f7768f4f6c321d"
HOST_TREE = "0226d3eb1179b675d4cc54ea522c58d9244c3b04"
ADMISSION_SHA256 = "f40f5839c7b3919f2fa962e6c45daf8bb79e16d00cf1a184b17bc68905589a88"
REFUSAL_SHA256 = "d37195a8f88172d53b0c93802ec619eb25722208348f0ddd3fcf033c81439f8a"
REFUSAL_PATCH = Path(__file__).resolve().parents[1] / "docs/patches/bound-start-refusal.patch"
DEADLINE_SHA256 = "5042b2ea947b8bde7b8fb6018b1069a5a2dcb2113fa04e9f66dcfcce33ae24db"
DEADLINE_PATCH = REFUSAL_PATCH.with_name("bound-start-deadline.patch")
ORDERED_STEPS_SHA256 = "671257ce0ef340aed3a14d344d5e50e9deee4509c0c0f9a1688782dec28cbdb6"
ORDERED_STEPS_PATCH = REFUSAL_PATCH.with_name("ordered-assignment-steps.patch")
BOUND_OUTCOME_SHA256 = "49fa628e9c4dfbc15dc444de47b29fcfe876f40e69b1967be1714424b2296425"
BOUND_OUTCOME_PATCH = REFUSAL_PATCH.with_name("bound-child-outcomes.patch")
BASALT_SHA256 = "537beafc331f634f429e6e2c21d23cb1169565244e9c6a0217de4d884c7dac03"
BASALT_PATCH = REFUSAL_PATCH.with_name("orchestra-basalt.patch")
PARALLEL_SHA256 = "f516e688223e41d8ce5a68f01e78abc586c5bfd882e3ef4f875f262561e2ebb0"
PARALLEL_PATCH = REFUSAL_PATCH.with_name("orchestra-parallel.patch")
PROVIDER_GUARD_SHA256 = "11ebb9c244ddcb8582846f89ec95b50d248b278d4e4aa143652a7810f4b57252"
PROVIDER_GUARD_PATCH = REFUSAL_PATCH.with_name("orchestra-provider-guard.patch")
RESIDENT_IDENTITY_SHA256 = "ac89e5c6ec518826685ea996f55b0f591069f933125bc60c275661e4c70bff00"
RESIDENT_IDENTITY_PATCH = REFUSAL_PATCH.with_name("orchestra-resident-identity.patch")
SESSION_ROUTING_SHA256 = "6b8fa3ed66f838ddea0b3769b3835343095cf4d14a6a3d57e641c298b8bc91a1"
SESSION_ROUTING_OUTCOME_SHA256 = "6c00ad15261066b5c3003da71c4493c10fc400a7f764b296d980296e996151de"
SESSION_ROUTING_PATCH = REFUSAL_PATCH.with_name("orchestra-session-routing.patch")
SESSION_ROUTING_OUTCOME_PATCH = REFUSAL_PATCH.with_name("orchestra-session-routing-outcome.patch")
NATIVE_GOAL_SHA256 = "d14008f1f8167dac71dc0edba47c17e44302f30eb716c390508ce80c462b2077"
NATIVE_GOAL_PATCH = REFUSAL_PATCH.with_name("orchestra-native-goal.patch")
WORKER_AUTHORITY_SHA256 = "04b30bddc6d875af472fe30f5b2ca59e91031c57018dd344ae2bdb7b29072958"
WORKER_AUTHORITY_PATCH = REFUSAL_PATCH.with_name("orchestra-worker-authority.patch")
WORKER_AUTHORITY_NO_TOOLS_SHA256 = "3e892a7823d30e988d7eef0d1f623092eb053d296638bbf3cd3a0bf3f6642d33"
WORKER_AUTHORITY_NO_TOOLS_PATCH = REFUSAL_PATCH.with_name("orchestra-worker-authority-no-tools.patch")
WORKER_SUPERVISION_SHA256 = "216e964da1ca89839dc49d16c9fab850a7c76879c48ebd729778eead048c3711"
WORKER_SUPERVISION_PATCH = REFUSAL_PATCH.with_name("orchestra-worker-supervision.patch")
MAX_PATCH_BYTES = 512 * 1024
PROCESS_ENV = {"PATH", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR"}


class PreparationError(Exception):
    """The pinned fixture could not be prepared."""


def git(directory, *args, stage, data=None, stdout=subprocess.PIPE, git_dir=None):
    env = {key: value for key, value in os.environ.items() if key.upper() in PROCESS_ENV}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    if git_dir is not None:
        # Without explicit repository boundaries, Git can discover a parent checkout
        # and silently skip every patch path outside the relative worktree prefix.
        env.update(GIT_DIR=str(git_dir), GIT_WORK_TREE=str(directory))
    command = ["git", "--no-replace-objects", "--no-lazy-fetch", "-c", f"core.attributesFile={os.devnull}",
               "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "tar.umask=0002",
               "-C", str(directory), *args]
    try:
        result = subprocess.run(command, input=data, stdout=stdout, stderr=subprocess.PIPE, env=env, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PreparationError(f"{stage}: Git could not complete the command") from exc
    if result.returncode:
        raise PreparationError(f"{stage}: Git exited {result.returncode}")
    return result.stdout


def read_overlay(path, expected, label):
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_PATCH_BYTES + 1)
    except OSError as exc:
        raise PreparationError(f"Could not read the {label} overlay") from exc
    if len(data) > MAX_PATCH_BYTES or hashlib.sha256(data).hexdigest() != expected:
        raise PreparationError(f"{label} overlay SHA-256 does not match the reviewed bytes")
    return data


def archive_filter(member, destination):
    if not (member.isfile() or member.isdir()):
        raise PreparationError("Hermes archive contains a non-file entry")
    return tarfile.data_filter(member, destination)


def prepare(repo, admission_overlay, scratch, *, bound_outcomes=False, basalt=False, parallel_slots=False,
            provider_guard=False, session_routing=False, worker_runtime=False):
    """Return a preparation receipt, leaving only a fresh source directory in scratch."""
    if worker_runtime and not (session_routing and provider_guard):
        raise PreparationError("Worker runtime requires session routing and provider guard")
    if not hasattr(tarfile, "data_filter"):
        raise PreparationError("Use a Python version with tarfile.data_filter support")
    if not repo.is_dir() or not scratch.is_dir():
        raise PreparationError("Both --hermes-repo and --scratch must be existing directories")
    tree = git(repo, "rev-parse", "--verify", f"{HOST_COMMIT}^{{tree}}", stage="Resolve pinned Hermes revision")
    if tree.decode("ascii").strip() != HOST_TREE:
        raise PreparationError("Repository does not match the pinned Hermes tree")
    attrs = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "info/attributes",
                stage="Resolve local archive attributes")
    if os.path.lexists(os.fsdecode(attrs.rstrip(b"\r\n"))):
        raise PreparationError("Use a Hermes repository without local info/attributes overrides")
    admission = read_overlay(admission_overlay, ADMISSION_SHA256, "admission")
    refusal = read_overlay(REFUSAL_PATCH, REFUSAL_SHA256, "refusal")
    deadline = read_overlay(DEADLINE_PATCH, DEADLINE_SHA256, "deadline")
    ordered_steps = read_overlay(ORDERED_STEPS_PATCH, ORDERED_STEPS_SHA256, "ordered steps")
    overlays = (("admission", admission, ()), ("refusal", refusal, ("--ignore-space-change",)),
                ("deadline", deadline, ()), ("ordered steps", ordered_steps, ()))
    parallel_slots = parallel_slots or provider_guard
    basalt = basalt or parallel_slots
    if bound_outcomes or basalt:
        outcomes = read_overlay(BOUND_OUTCOME_PATCH, BOUND_OUTCOME_SHA256, "bound child outcomes")
        overlays = (*overlays, ("bound child outcomes", outcomes, ()))
    if basalt:
        overlays = (*overlays, ("Basalt", read_overlay(BASALT_PATCH, BASALT_SHA256, "Basalt"), ()))
    if parallel_slots:
        overlays = (*overlays, ("session slots", read_overlay(PARALLEL_PATCH, PARALLEL_SHA256, "session slots"), ()))
    if provider_guard:
        guard = read_overlay(PROVIDER_GUARD_PATCH, PROVIDER_GUARD_SHA256, "provider guard")
        identity = read_overlay(RESIDENT_IDENTITY_PATCH, RESIDENT_IDENTITY_SHA256, "resident identity")
        overlays = (*overlays, ("provider guard", guard, ()), ("resident identity", identity, ()))
    if session_routing:
        if provider_guard:
            routing = SESSION_ROUTING_PATCH, SESSION_ROUTING_SHA256
        elif bound_outcomes and not basalt:
            routing = SESSION_ROUTING_OUTCOME_PATCH, SESSION_ROUTING_OUTCOME_SHA256
        else:
            raise PreparationError("Session routing requires the outcome or full provider-guard fixture")
        overlays = (*overlays, ("session routing", read_overlay(*routing, "session routing"), ()),
                    ("native goal", read_overlay(NATIVE_GOAL_PATCH, NATIVE_GOAL_SHA256, "native goal"), ()))
    runtime = ()
    if worker_runtime:
        runtime = (("worker_authority", WORKER_AUTHORITY_PATCH, WORKER_AUTHORITY_SHA256),
                   ("worker_authority_no_tools", WORKER_AUTHORITY_NO_TOOLS_PATCH, WORKER_AUTHORITY_NO_TOOLS_SHA256),
                   ("worker_supervision", WORKER_SUPERVISION_PATCH, WORKER_SUPERVISION_SHA256))
        for key, path, digest in runtime:
            label = key.replace("_", " ")
            overlays = (*overlays, (label, read_overlay(path, digest, label), ()))
    scratch = scratch.resolve()
    host = Path(tempfile.mkdtemp(prefix="hermes-host-", dir=scratch))
    complete = False
    try:
        with tempfile.TemporaryFile(dir=scratch) as exported:
            git(repo, "archive", "--format=tar", HOST_COMMIT, stage="Export pinned Hermes commit", stdout=exported)
            exported.seek(0)
            digest = hashlib.file_digest(exported, "sha256").hexdigest()
            exported.seek(0)
            with tarfile.open(fileobj=exported, mode="r:") as archive:
                if archive.pax_headers.get("comment") != HOST_COMMIT:
                    raise PreparationError("Hermes archive does not identify the pinned commit")
                archive.extractall(host, filter=archive_filter)
        with tempfile.TemporaryDirectory(prefix="hermes-patch-git-", dir=scratch) as metadata:
            git(metadata, "init", "--quiet", "--bare", "--template=", stage="Initialize isolated patch context")
            for label, data, options in overlays:
                args = ("apply", "--whitespace=error", *options)
                git(host, *args, "--check", "-", stage=f"{label} overlay apply check", data=data, git_dir=metadata)
                git(host, *args, "-", stage=f"{label} overlay apply", data=data, git_dir=metadata)
        complete = True
    finally:
        if not complete:
            try:
                shutil.rmtree(host)
            except OSError:
                print(f"Could not clean up the incomplete fixture at {host}.", file=sys.stderr)
    overlay_hashes = {"admission": ADMISSION_SHA256, "refusal": REFUSAL_SHA256, "deadline": DEADLINE_SHA256,
                      "ordered_steps": ORDERED_STEPS_SHA256}
    if bound_outcomes or basalt:
        overlay_hashes["bound_outcomes"] = BOUND_OUTCOME_SHA256
    if basalt:
        overlay_hashes["basalt"] = BASALT_SHA256
    if parallel_slots:
        overlay_hashes["parallel_slots"] = PARALLEL_SHA256
    if provider_guard:
        overlay_hashes["provider_guard"] = PROVIDER_GUARD_SHA256
        overlay_hashes["resident_identity"] = RESIDENT_IDENTITY_SHA256
    if session_routing:
        overlay_hashes["session_routing"] = routing[1]
        overlay_hashes["native_goal"] = NATIVE_GOAL_SHA256
    overlay_hashes.update((key, digest) for key, _, digest in runtime)
    return {"host_source": str(host), "hermes_commit": HOST_COMMIT, "hermes_tree": HOST_TREE,
            "archive_sha256": digest, "overlay_sha256": overlay_hashes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--hermes-repo", required=True, type=Path, help="local Git repository containing the pinned commit")
    parser.add_argument("--admission-overlay", required=True, type=Path, help="reviewed consolidated admission patch")
    parser.add_argument("--scratch", required=True, type=Path, help="existing directory for a fresh disposable fixture")
    parser.add_argument("--bound-outcomes", action="store_true", help="also apply the optional worker observation overlay")
    parser.add_argument("--basalt", action="store_true", help="also apply the Basalt guard (includes worker observation)")
    parser.add_argument("--parallel-slots", action="store_true", help="also apply the session-slot and Basalt guards")
    parser.add_argument("--provider-guard", action="store_true", help="also apply the provider guard and its prerequisites")
    parser.add_argument("--session-routing", action="store_true", help="also apply the reviewed per-chat routing bridge")
    parser.add_argument("--worker-runtime", action="store_true", help="also apply worker authority and supervision")
    args = parser.parse_args(argv)
    try:
        receipt = prepare(args.hermes_repo, args.admission_overlay, args.scratch,
                          bound_outcomes=args.bound_outcomes, basalt=args.basalt, parallel_slots=args.parallel_slots,
                          provider_guard=args.provider_guard, session_routing=args.session_routing,
                          worker_runtime=args.worker_runtime)
    except PreparationError as exc:
        print(f"Not prepared: {exc}.", file=sys.stderr)
        return 1
    except (OSError, tarfile.TarError, UnicodeError) as exc:
        print(f"Not prepared: fixture filesystem or archive operation failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
