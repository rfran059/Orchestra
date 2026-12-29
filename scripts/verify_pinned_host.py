"""Prepare and exercise all pinned Hermes release checks in one disposable run."""

import argparse
import json
import os
from pathlib import Path
import tarfile
import tempfile

from .prepare_host_fixture import PreparationError, git, prepare
from .verify import ROOT, basalt_unsupported_checks, host_checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--hermes-repo", type=Path, required=True, help="root of a trusted local Hermes checkout")
    parser.add_argument("--admission-overlay", type=Path, required=True, help="reviewed consolidated admission patch")
    parser.add_argument("--scratch", type=Path, required=True, help="existing scratch directory outside the source checkouts")
    parser.add_argument("--bound-outcomes", action="store_true", help="also prepare and verify the worker observation overlay")
    parser.add_argument("--basalt", action="store_true", help="also prepare and verify the Basalt guard overlay")
    parser.add_argument("--parallel-slots", action="store_true", help="also verify the session-slot and Basalt guards")
    parser.add_argument("--provider-guard", action="store_true", help="also verify the provider guard and its prerequisites")
    parser.add_argument("--session-routing", action="store_true", help="also verify the reviewed per-chat routing bridge")
    parser.add_argument("--worker-runtime", action="store_true", help="also verify worker authority and supervision")
    args = parser.parse_args(argv)
    try:
        scratch = args.scratch.resolve(strict=True)
        repo = args.hermes_repo.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        print(f"NOT VERIFIED pinned-host (input path could not be resolved: {type(error).__name__})", flush=True)
        return 2
    result = 2
    try:
        if any(scratch.is_relative_to(root) for root in (ROOT, repo)):
            raise PreparationError("Scratch must be outside the source checkouts")
        top = git(repo, "rev-parse", "--show-toplevel", stage="Resolve the Hermes checkout root")
        if Path(os.fsdecode(top.rstrip(b"\r\n"))).resolve(strict=True) != repo:
            raise PreparationError("Point --hermes-repo at the root of the checkout")
        with tempfile.TemporaryDirectory(prefix="orchestra-pinned-host-", dir=scratch) as directory:
            run_dir = Path(directory)
            options = {"basalt": True} if args.basalt or args.parallel_slots or args.provider_guard else {}
            if args.parallel_slots or args.provider_guard:
                options["parallel_slots"] = True
            if args.provider_guard:
                options["provider_guard"] = True
            observe = args.bound_outcomes or bool(options)
            if args.session_routing:
                options["session_routing"] = True
            if args.worker_runtime:
                options["worker_runtime"] = True
            receipt = prepare(repo, args.admission_overlay, run_dir, bound_outcomes=observe, **options)
            print(f"PREPARED pinned-host {json.dumps(receipt, sort_keys=True)}", flush=True)
            result = host_checks(Path(receipt["host_source"]), os.environ, classified=True,
                                 bound_start_ipc=True, bound_start_loopback=True, timeline_render=True,
                                 rollback_rehearsal=True, workflow_lifecycle=True, context_budget=True,
                                 ordered_steps=True, bound_outcomes=observe, scratch=run_dir, **options)
            if result == 0 and options.get("basalt"):
                unguarded = prepare(repo, args.admission_overlay, run_dir, bound_outcomes=True,
                                    **({"session_routing": True} if args.session_routing else {}))
                print(f"PREPARED Basalt-unguarded {json.dumps(unguarded, sort_keys=True)}", flush=True)
                result = basalt_unsupported_checks(Path(unguarded["host_source"]), os.environ, scratch=run_dir)
    except PreparationError as error:
        print(f"NOT VERIFIED pinned-host ({error})", flush=True)
        return 2
    except (OSError, tarfile.TarError, UnicodeError) as error:
        print(f"Fixture operation failed: {type(error).__name__}", flush=True)
        if result != 1:
            result = 2
    verdict = {0: "PASS", 1: "FAIL", 2: "NOT VERIFIED"}[result]
    print(f"{verdict} pinned-host", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
