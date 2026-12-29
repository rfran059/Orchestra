"""Prepare and grade the six-case delegation pilot without running agents."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from .delegation_eval import (
    ARMS, InvalidEvaluation, index_runs, read_bounded, read_json, read_plan,
    require_keys, valid_label,
)


FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "delegation-pilot.json"
EXECUTION_FIELDS = "candidate parent environment solo delegated budget"


def json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def load_trials(protocol):
    if protocol.get("schema") != "orchestra.eval-pilot.v1" or not isinstance(protocol.get("trials"), list):
        raise InvalidEvaluation("Invalid pilot protocol.")
    trials = {}
    for row in protocol["trials"]:
        require_keys(row, "id first_arm brief expected", "pilot trial")
        key, brief, expected = row["id"], row["brief"], row["expected"]
        if (not valid_label(key) or key in trials or row["first_arm"] not in ARMS
                or not isinstance(brief, str) or not brief.strip()
                or not isinstance(expected, dict) or not expected or not all(map(valid_label, expected))):
            raise InvalidEvaluation("Invalid pilot trial.")
        trials[key] = row
    if not trials:
        raise InvalidEvaluation("No pilot trials.")
    return trials


def execution_record(path):
    if path is None:
        return None
    _, data = read_json(path)
    require_keys(data, EXECUTION_FIELDS, "execution record")
    if any(not isinstance(value, str) or not value.strip() or len(value) > 2000 for value in data.values()):
        raise InvalidEvaluation("Execution fields must be nonempty text of at most 2000 characters each.")
    return data


def prepare(output, execution_path):
    _, fixture = read_json(FIXTURE)
    execution = execution_record(execution_path)
    trials = load_trials(fixture)
    protocol = json_bytes({**fixture, "execution": execution})
    plan = {"schema": "orchestra.eval-plan.v1", "protocol_sha256": sha256(protocol).hexdigest(),
            "trials": [{"id": key, "checks": sorted(row["expected"])} for key, row in trials.items()]}
    output.mkdir()
    (output / "briefs").mkdir()
    for key, row in trials.items():
        (output / "briefs" / f"{key}.md").write_bytes(row["brief"].encode("utf-8"))
    (output / "protocol.json").write_bytes(protocol)
    (output / "plan.json").write_bytes(json_bytes(plan))


def same_value(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(same_value(a, e) for a, e in zip(actual, expected))
    return actual == expected


def grade_answer(answer, expected):
    if answer is None:
        return dict.fromkeys(expected, None)
    if answer.keys() - expected.keys():
        return dict.fromkeys(expected, False)
    return {name: name in answer and same_value(answer[name], correct) for name, correct in expected.items()}


def grade_runs(rows, trials, plan):
    if not isinstance(rows, list) or len(rows) > len(trials) * len(ARMS):
        raise InvalidEvaluation("Invalid number of pilot runs.")
    graded = []
    for row in rows:
        require_keys(row, "trial arm answer elapsed_ms cost_microusd", "pilot run")
        key, answer = row["trial"], row["answer"]
        if not valid_label(key) or key not in trials or (answer is not None and not isinstance(answer, dict)):
            raise InvalidEvaluation("Invalid pilot trial or answer.")
        graded.append({"trial": key, "arm": row["arm"], "checks": grade_answer(answer, trials[key]["expected"]),
                       "elapsed_ms": row["elapsed_ms"], "cost_microusd": row["cost_microusd"]})
    index_runs(graded, plan)
    return graded


def grade(pilot, runs_path, *, synthetic):
    protocol_path = pilot / "protocol.json"
    plan_digest, protocol_digest, plan = read_plan(pilot / "plan.json", protocol_path)
    raw, protocol = read_json(protocol_path)
    if sha256(raw).hexdigest() != protocol_digest:
        raise InvalidEvaluation("The protocol does not match the plan.")
    if not synthetic and protocol.get("execution") is None:
        raise InvalidEvaluation("Freeze an execution record before grading observed runs.")
    trials = load_trials(protocol)
    if {key: row["expected"].keys() for key, row in trials.items()} != plan:
        raise InvalidEvaluation("Pilot rubric does not match the plan.")
    for key, row in trials.items():
        if read_bounded(pilot / "briefs" / f"{key}.md") != row["brief"].encode("utf-8"):
            raise InvalidEvaluation("A pilot brief does not match the protocol.")
    _, rows = read_json(runs_path)
    return {"schema": "orchestra.eval-observations.v1", "plan_sha256": plan_digest,
            "source": "synthetic" if synthetic else "observed", "runs": grade_runs(rows, trials, plan)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("prepare", help="Write a pilot into a new directory")
    setup.add_argument("output", type=Path)
    setup.add_argument("--execution", type=Path, help="Freeze the caller's execution record for observed runs")
    grading = commands.add_parser("grade", help="Emit scorecard observations from recorded answers")
    grading.add_argument("pilot", type=Path)
    grading.add_argument("runs", type=Path)
    grading.add_argument("--synthetic", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.output, args.execution)
        else:
            sys.stdout.write(json_bytes(grade(args.pilot, args.runs, synthetic=args.synthetic)).decode("ascii"))
    except InvalidEvaluation as exc:
        print(f"Pilot refused: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("Pilot refused: could not read inputs or create a new pilot directory.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
