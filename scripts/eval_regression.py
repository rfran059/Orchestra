"""Compare two recorded Orchestra evaluation captures for the same arm, offline.

Use existing delegation_eval plan/protocol/observation files. Supply a case
manifest with schema "orchestra.eval-regression-cases.v1", plan_sha256 (exact
plan bytes), min_repeats (at least 2), and cases: [{"id": "case-id", "critical":
true, "trials": ["repeat-a", "repeat-b"]}]. The cases must partition the plan;
all repeats of a case must have the same planned checks. Nominate the cases
before inspecting grades. Digests bind supplied bytes, not their provenance.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from fractions import Fraction
from hashlib import sha256
import json
from math import log, sqrt
from pathlib import Path
import sys

if __package__:
    from . import delegation_eval as evaluation
else:
    import delegation_eval as evaluation


CASE_SCHEMA = "orchestra.eval-regression-cases.v1"
REPORT_SCHEMA = "orchestra.eval-regression-report.v1"


def check_grader_controls(grade_batch, *, known_good, known_broken):
    """Test a pure local grader on two caller-supplied controls, in both orders.

    grade_batch takes a tuple of (control ID, payload) pairs and returns an
    ID-to-bool mapping. It must not modify payloads or call external services.
    This probes discrimination and order dependence for these fixtures only.
    Grader exceptions propagate; no payloads are included in the result.
    """
    good_id, broken_id = "control-a", "control-b"
    fixtures = ((good_id, known_good), (broken_id, known_broken))
    expected_ids = {good_id, broken_id}
    readings = []
    for batch in (fixtures, fixtures[::-1]):
        grades = grade_batch(batch)
        if (not isinstance(grades, Mapping) or grades.keys() != expected_ids
                or any(type(value) is not bool for value in grades.values())):
            return {"passed": False, "failures": ["invalid_results"]}
        readings.append(dict(grades))
    failures = []
    if any(not grades[good_id] for grades in readings):
        failures.append("known_good_rejected")
    if any(grades[broken_id] for grades in readings):
        failures.append("known_broken_accepted")
    if readings[0] != readings[1]:
        failures.append("order_sensitive")
    return {"passed": not failures, "failures": failures}


def read_cases(path, plan_digest, trials):
    raw, manifest = evaluation.read_json(path)
    evaluation.require_keys(manifest, "schema plan_sha256 min_repeats cases", "case manifest")
    if manifest["schema"] != CASE_SCHEMA or manifest["plan_sha256"] != plan_digest:
        raise evaluation.InvalidEvaluation("Case manifest does not match the schema or plan.")
    cases, minimum = manifest["cases"], manifest["min_repeats"]
    if (type(minimum) is not int or not 2 <= minimum <= evaluation.MAX_TRIALS
            or not isinstance(cases, list) or not 1 <= len(cases) <= len(trials)):
        raise evaluation.InvalidEvaluation("Expected planned cases and a minimum of 2–128 repeats.")
    remaining, case_ids = set(trials), set()
    for case in cases:
        evaluation.require_keys(case, "id critical trials", "case")
        case_id, members = case["id"], case["trials"]
        if (not evaluation.valid_label(case_id) or case_id in case_ids or type(case["critical"]) is not bool
                or not isinstance(members, list) or not 1 <= len(members) <= len(remaining)):
            raise evaluation.InvalidEvaluation("Invalid or repeated case, or invalid repeat list.")
        case_ids.add(case_id)
        for trial in members:
            if not evaluation.valid_label(trial) or trial not in remaining:
                raise evaluation.InvalidEvaluation("Unexpected or repeated trial in case manifest.")
            remaining.remove(trial)
        if any(trials[trial] != trials[members[0]] for trial in members):
            raise evaluation.InvalidEvaluation("Repeats must use the same planned checks within a case.")
    if remaining:
        raise evaluation.InvalidEvaluation("Case manifest must classify all planned trials.")
    return sha256(raw).hexdigest(), minimum, cases


def read_capture(path, plan_digest, trials, arm):
    raw, capture = evaluation.read_json(path)
    evaluation.require_keys(capture, "schema plan_sha256 source runs", "observation file")
    if capture["schema"] != "orchestra.eval-observations.v1" or capture["source"] not in ("observed", "synthetic"):
        raise evaluation.InvalidEvaluation("Invalid observation schema or source.")
    if capture["plan_sha256"] != plan_digest:
        raise evaluation.InvalidEvaluation("Observations digest does not match the plan.")
    indexed = evaluation.index_runs(capture["runs"], trials)
    return sha256(raw).hexdigest(), capture["source"], {
        trial: run for (trial, recorded_arm), run in indexed.items() if recorded_arm == arm
    }


def paired_summary(deltas):
    if not deltas:
        return {"n": 0, "mean_delta": None, "observed_range": None, "hoeffding_95_interval": None}
    n = len(deltas)
    mean = float(sum(deltas) / n)
    # Hoeffding for independent, not necessarily identically distributed,
    # repeat pairs whose score differences lie in [-1, 1].
    radius = sqrt(2 * log(40) / n) if n >= 2 else None
    interval = None if radius is None else [max(-1, mean - radius), min(1, mean + radius)]
    return {"n": n, "mean_delta": mean, "observed_range": [float(min(deltas)), float(max(deltas))],
            "hoeffding_95_interval": interval}


def compare_case(case, baseline, candidate, minimum):
    deltas, incomplete, losses = [], [], []
    for trial in case["trials"]:
        before, after = baseline.get(trial), candidate.get(trial)
        if before is None or after is None:
            incomplete.append(trial)
            continue
        old, new = before["checks"], after["checks"]
        lost = sorted(check for check in old if old[check] is True and new[check] is False)
        if case["critical"] and lost:
            losses.append({"case": case["id"], "trial": trial, "checks": lost})
        if None in old.values() or None in new.values():
            incomplete.append(trial)
            continue
        deltas.append(Fraction(sum(new.values()) - sum(old.values()), len(old)))
    row = {"id": case["id"], "critical": case["critical"], "planned_pairs": len(case["trials"]),
           "incomplete_trials": incomplete, "paired": paired_summary(deltas),
           "complete": not incomplete and len(deltas) >= minimum}
    return row, deltas, losses


def compare(plan, baseline, candidate, *, protocol, cases, arm):
    """Return a descriptive report; incompatible or malformed inputs are refused."""
    if arm not in evaluation.ARMS:
        raise evaluation.InvalidEvaluation("Select a planned arm for both captures.")
    plan_digest, protocol_digest, trials = evaluation.read_plan(plan, protocol)
    cases_digest, minimum, case_set = read_cases(cases, plan_digest, trials)
    baseline_digest, source, before = read_capture(baseline, plan_digest, trials, arm)
    candidate_digest, candidate_source, after = read_capture(candidate, plan_digest, trials, arm)
    if source != candidate_source:
        raise evaluation.InvalidEvaluation("Baseline and candidate must use the same source class.")

    rows, deltas, losses = [], [], []
    for case in case_set:
        row, case_deltas, case_losses = compare_case(case, before, after, minimum)
        rows.append(row)
        deltas.extend(case_deltas)
        losses.extend(case_losses)
    complete = all(row["complete"] for row in rows)
    if not complete:
        verdict = "not_verified"
    elif source == "synthetic":
        verdict = "synthetic_only"
    elif losses or sum(deltas) < 0:
        verdict = "regression"
    else:
        verdict = "no_regression_observed"
    return {"schema": REPORT_SCHEMA, "evidence": "caller_supplied_not_authenticated", "source": source,
            "arm": arm, "plan_sha256": plan_digest, "protocol_sha256": protocol_digest, "cases_sha256": cases_digest,
            "baseline_sha256": baseline_digest, "candidate_sha256": candidate_digest, "min_repeats": minimum,
            "coverage": {"planned_pairs": len(trials), "graded_pairs": len(deltas)}, "cases": rows,
            "critical_regressions": losses, "aggregate": paired_summary(deltas) if complete else None,
            "uncertainty_assumption": "independent paired repeats, pointwise interval; not a verdict threshold",
            "verdict": verdict}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit 0 writes a report (inspect verdict); exit 2 refuses incompatible or invalid input.\n"
        "Positive deltas favor the candidate. The aggregate weights each trial equally.\n"
        "Any paired true-to-false critical check is listed, even with incomplete coverage.\n"
        "A nonnegative sample mean is not proof of equivalence or of future quality.",
    )
    parser.add_argument("plan", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--arm", required=True, choices=evaluation.ARMS)
    args = parser.parse_args(argv)
    try:
        report = compare(args.plan, args.baseline, args.candidate, protocol=args.protocol, cases=args.cases, arm=args.arm)
    except evaluation.InvalidEvaluation as exc:
        print(f"Not compared: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Not compared: could not read an input file.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
