"""Run checkout-only acceptance; native Desktop and real providers are not exercised."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .verify import ROOT, fixture_environment


VERDICTS = {0: "pass", 1: "fail", 2: "not_verified"}
COVERAGE_EXCLUSIONS = dict.fromkeys(("native_desktop", "real_providers"), "not_exercised")
PYTHON_FLAGS = ("-B", "-E", "-s")


def run_lane(name, command, *, scratch, react):
    """Stream existing per-check evidence, with a separate throwaway process home per lane."""
    print(f"RUN acceptance {name}", flush=True)
    status = 2
    try:
        with tempfile.TemporaryDirectory(prefix="orchestra-accept-", dir=scratch) as home:
            env = fixture_environment(os.environ, home)
            env["ORCHESTRA_REACT_ROOT"] = str(react)
            completed = subprocess.run(command, cwd=ROOT, env=env)
            if completed.returncode in VERDICTS:
                status = completed.returncode
            else:
                print(f"NOT VERIFIED {name} (unexpected exit {completed.returncode})", flush=True)
    except OSError as exc:
        print(f"NOT VERIFIED {name} (process or fixture error: {exc})", flush=True)
        return 1 if status == 1 else 2
    return status


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--hermes-repo", required=True, type=Path, help="trusted local Hermes Git checkout root")
    parser.add_argument("--admission-overlay", required=True, type=Path, help="reviewed consolidated admission patch")
    parser.add_argument("--scratch", required=True, type=Path, help="existing directory outside both checkouts")
    parser.add_argument("--react-root", type=Path, default=ROOT / "tests/react/node_modules",
                        help="trusted locked React node_modules directory (default: tests/react/node_modules)")
    parser.add_argument("--host-python", type=Path,
                        help="Hermes-compatible Python executable (default: the invoking interpreter)")
    return parser.parse_args(argv)


def check_lanes(args):
    scratch = args.scratch.resolve(strict=True)
    hermes = args.hermes_repo.resolve()
    if not scratch.is_dir() or any(scratch.is_relative_to(root) for root in (ROOT, hermes)):
        raise ValueError("Use an existing scratch directory outside both source checkouts.")
    react = args.react_root.absolute()
    host_python = str(args.host_python.absolute()) if args.host_python is not None else sys.executable
    portable = (sys.executable, *PYTHON_FLAGS, "scripts/verify.py", "--require-react", "--require-api")
    host = (host_python, *PYTHON_FLAGS, "-m", "scripts.verify_pinned_host", "--hermes-repo", str(hermes),
            "--admission-overlay", str(args.admission_overlay.absolute()), "--scratch", str(scratch), "--parallel-slots")
    return {name: run_lane(name, command, scratch=scratch, react=react)
            for name, command in (("portable_api_react", portable), ("pinned_host", host))}


def main(argv=None):
    args = parse_args(argv)
    try:
        statuses = check_lanes(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"NOT VERIFIED acceptance (invalid fixture inputs: {exc})", flush=True)
        statuses = {"portable_api_react": 2, "pinned_host": 2}
    status = 1 if 1 in statuses.values() else max(statuses.values())
    print(json.dumps({"schema": 1, "verdict": VERDICTS[status],
                      "lanes": {name: VERDICTS[code] for name, code in statuses.items()},
                      "coverage_exclusions": COVERAGE_EXCLUSIONS}, sort_keys=True), flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())