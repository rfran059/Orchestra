"""Score a frozen matched evaluation without running agents or calling providers.

In a v1 plan trial, optional diagnostic_checks lists check IDs from checks
that are not equally available to both arms. Declare them before collecting
grades. Both arms still record each planned check (bool or null); diagnostics
are reported separately and only the remaining checks count toward quality.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


ARMS = ("solo", "delegated")
MAX_INPUT = 512 * 1024
MAX_TRIALS = 128
MAX_CHECKS = 16
MAX_METRIC = 10**12
LABEL = re.compile(r"[a-z][a-z0-9_-]{0,47}")


class InvalidEvaluation(ValueError):
    """Input failed the bounded evaluation contract."""


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise InvalidEvaluation("Duplicate JSON key.")
    return obj


def read_bounded(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise InvalidEvaluation("Input exceeds 512 KiB.")
    return raw


def read_json(path):
    raw = read_bounded(path)
    try:
        return raw, json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except InvalidEvaluation:
        raise
    except (ValueError, RecursionError):
        raise InvalidEvaluation("Expected bounded UTF-8 JSON.") from None


def require_keys(value, keys, label):
    if not isinstance(value, dict) or value.keys() != set(keys.split()):
        raise InvalidEvaluation(f"Unexpected or missing {label} fields.")


def valid_label(value):
    return isinstance(value, str) and LABEL.fullmatch(value) is not None


def read_plan(path, protocol_path):
    """Read an all-comparable plan for callers without diagnostic handling."""
    digest, protocol_digest, trials, diagnostics = read_comparison_plan(path, protocol_path)
    if diagnostics:
        raise InvalidEvaluation("This reader does not support diagnostic-only checks.")
    return digest, protocol_digest, trials


def read_comparison_plan(path, protocol_path):
    raw, plan = read_json(path)
    require_keys(plan, "schema protocol_sha256 trials", "plan")
    trials = plan["trials"]
    if (plan["schema"] != "orchestra.eval-plan.v1" or not isinstance(trials, list)
            or not 1 <= len(trials) <= MAX_TRIALS):
        raise InvalidEvaluation("Expected a v1 plan with 1–128 trials.")
    protocol = read_bounded(protocol_path)
    protocol_digest = hashlib.sha256(protocol).hexdigest()
    if not protocol.strip() or plan["protocol_sha256"] != protocol_digest:
        raise InvalidEvaluation("The protocol does not match the plan or is empty.")
    expected, diagnostics = {}, {}
    for trial in trials:
        if isinstance(trial, dict) and "diagnostic_checks" in trial:
            require_keys(trial, "id checks diagnostic_checks", "trial")
        else:
            require_keys(trial, "id checks", "trial")
        key, checks = trial["id"], trial["checks"]
        if not valid_label(key) or key in expected:
            raise InvalidEvaluation("Invalid or repeated trial ID.")
        if (not isinstance(checks, list) or not 1 <= len(checks) <= MAX_CHECKS
                or not all(map(valid_label, checks)) or len(set(checks)) != len(checks)):
            raise InvalidEvaluation("Expected 1–16 unique check IDs per trial.")
        expected[key] = frozenset(checks)
        excluded = trial.get("diagnostic_checks", [])
        if (not isinstance(excluded, list) or len(excluded) > len(checks)
                or not all(valid_label(check) and check in expected[key] for check in excluded)
                or len(set(excluded)) != len(excluded)):
            raise InvalidEvaluation("Diagnostic check IDs must be a unique subset of planned checks.")
        if excluded:
            diagnostics[key] = frozenset(excluded)
    return hashlib.sha256(raw).hexdigest(), protocol_digest, expected, diagnostics


def require_metric(value):
    if value is not None and (type(value) is not int or not 0 <= value <= MAX_METRIC):
        raise InvalidEvaluation("Elapsed time and cost must be bounded nonnegative integers or null.")


def index_runs(runs, trials):
    if not isinstance(runs, list) or len(runs) > len(trials) * len(ARMS):
        raise InvalidEvaluation("Invalid number of observations.")
    indexed = {}
    for run in runs:
        require_keys(run, "trial arm checks elapsed_ms cost_microusd", "observation")
        trial, arm = run["trial"], run["arm"]
        if not valid_label(trial) or trial not in trials or arm not in ARMS:
            raise InvalidEvaluation("Observation names an unplanned trial or arm.")
        key = (trial, arm)
        if key in indexed:
            raise InvalidEvaluation("Repeated trial and arm.")
        checks = run["checks"]
        if (not isinstance(checks, dict) or checks.keys() != trials[trial]
                or any(value is not None and type(value) is not bool for value in checks.values())):
            raise InvalidEvaluation("Observation checks must match the plan and use booleans or null.")
        require_metric(run["elapsed_ms"])
        require_metric(run["cost_microusd"])
        indexed[key] = run
    return indexed


def totals(arms, key):
    if any(run[key] is None for runs in arms.values() for run in runs):
        return None
    return {arm: sum(run[key] for run in runs) for arm, runs in arms.items()}


def quality_totals(arms, diagnostics):
    checks = {arm: [grade for row in rows for check, grade in row["checks"].items()
                    if check not in diagnostics.get(row["trial"], ())] for arm, rows in arms.items()}
    if not checks["solo"] or any(grade is None for grades in checks.values() for grade in grades):
        return None
    return {"checks_per_arm": len(checks["solo"]),
            "solo_passed": sum(checks["solo"]), "delegated_passed": sum(checks["delegated"])}


def verdict_for(source, quality, elapsed, cost):
    if source == "synthetic":
        return "synthetic_only"
    if quality is None or elapsed is None or cost is None:
        return "not_verified"
    if (quality["delegated_passed"] > quality["solo_passed"]
            and elapsed["delegated"] < elapsed["solo"] and cost["delegated"] < cost["solo"]):
        return "observed_win"
    return "observed_no_win"


def trial_report(trials, indexed, diagnostics):
    output = []
    for trial in trials:
        missing = [arm for arm in ARMS if (trial, arm) not in indexed]
        row = {"id": trial, "missing_arms": missing}
        if trial in diagnostics:
            row["diagnostics"] = {
                check: {arm: indexed[trial, arm]["checks"][check] for arm in ARMS if arm not in missing}
                for check in sorted(diagnostics[trial])
            }
        if not missing:
            arms = {arm: [indexed[trial, arm]] for arm in ARMS}
            row.update(quality=quality_totals(arms, diagnostics), elapsed_ms=totals(arms, "elapsed_ms"),
                       cost_microusd=totals(arms, "cost_microusd"))
        output.append(row)
    return output


def score(plan_path, observations_path, protocol_path):
    digest, protocol_digest, trials, diagnostics = read_comparison_plan(plan_path, protocol_path)
    _, data = read_json(observations_path)
    require_keys(data, "schema plan_sha256 source runs", "observation file")
    if data["schema"] != "orchestra.eval-observations.v1" or data["source"] not in ("synthetic", "observed"):
        raise InvalidEvaluation("Invalid observation schema or source.")
    if data["plan_sha256"] != digest:
        raise InvalidEvaluation("Observations digest does not match the plan.")
    indexed = index_runs(data["runs"], trials)
    rows = trial_report(trials, indexed, diagnostics)
    recorded = sum(not row["missing_arms"] for row in rows)
    quality = elapsed = cost = None
    if recorded == len(trials):
        arms = {arm: [indexed[trial, arm] for trial in trials] for arm in ARMS}
        quality = quality_totals(arms, diagnostics)
        elapsed, cost = totals(arms, "elapsed_ms"), totals(arms, "cost_microusd")
    return {"schema": "orchestra.eval-report.v1", "plan_sha256": digest, "source": data["source"],
            "protocol_sha256": protocol_digest,
            "evidence": "caller_supplied_not_authenticated",
            "coverage": {"planned_pairs": len(trials), "recorded_pairs": recorded},
            "trials": rows, "quality": quality, "elapsed_ms": elapsed, "cost_microusd": cost,
            "verdict": verdict_for(data["source"], quality, elapsed, cost)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--protocol", type=Path, required=True, help="Exact frozen evaluation protocol file")
    args = parser.parse_args(argv)
    try:
        report = score(args.plan, args.observations, args.protocol)
    except InvalidEvaluation as exc:
        print(f"Not scored: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Not scored: could not read an input file.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
