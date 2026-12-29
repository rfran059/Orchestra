"""Reconcile operator-exported benchmark measurements. Never calls a provider."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from .delegation_eval import InvalidEvaluation, read_json, require_keys, require_metric, valid_label

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
_ROLES = {"parent", "child", "verifier"}
_MAX_ROWS = 256


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _rows(value, label):
    if not isinstance(value, list) or not 1 <= len(value) <= _MAX_ROWS:
        raise InvalidEvaluation(f"Expected 1–{_MAX_ROWS} {label} rows.")
    return value


def _timestamp(value):
    return type(value) is int and 0 <= value < 2**63


def verify_capture(capture, ledger, *, synthetic):
    """Return a reconciliation report for submitted files, not a provenance verdict."""
    require_keys(capture, "schema source run_id start_ns delivered_ns finished_ns attempts", "capture")
    require_keys(ledger, "schema source run_id total_microusd charges", "ledger")
    if capture["schema"] != "orchestra.canary-capture.v1" or ledger["schema"] != "orchestra.canary-ledger.v1":
        raise InvalidEvaluation("Expected v1 canary files.")
    source = "synthetic" if synthetic else "observed"
    if capture["source"] != source or ledger["source"] != source:
        raise InvalidEvaluation(f"Both files must declare the {source} source.")
    if not valid_label(capture["run_id"]) or capture["run_id"] != ledger["run_id"]:
        raise InvalidEvaluation("Capture and ledger must name the same canary window.")
    start, delivered, end = (capture[key] for key in ("start_ns", "delivered_ns", "finished_ns"))
    if not all(map(_timestamp, (start, delivered, end))) or not start < delivered <= end:
        raise InvalidEvaluation("Expected ordered monotonic timestamps through delivery and grading.")
    elapsed_ms = (end - start + 999_999) // 1_000_000
    require_metric(elapsed_ms)

    requests, workers = {}, {}
    for attempt in _rows(capture["attempts"], "attempt"):
        require_keys(attempt, "request_id worker role sent_ns finished_ns", "attempt")
        request, worker, role = (attempt[key] for key in ("request_id", "worker", "role"))
        if not _identifier(request) or request in requests or not valid_label(worker):
            raise InvalidEvaluation("Attempt has an invalid or repeated request ID or invalid worker label.")
        if not isinstance(role, str) or role not in _ROLES or workers.get(worker, role) != role:
            raise InvalidEvaluation("An attempt must use one consistent worker role.")
        sent, finished = attempt["sent_ns"], attempt["finished_ns"]
        if not all(map(_timestamp, (sent, finished))) or not start <= sent < finished <= end:
            raise InvalidEvaluation("An attempt falls outside the coordinator clock window.")
        requests[request] = role
        workers[worker] = role
    if list(workers.values()).count("parent") != 1 or "child" not in workers.values():
        raise InvalidEvaluation("A canary must record one parent and at least one child.")

    charge_ids, matched = set(), set()
    totals = dict.fromkeys(sorted(set(workers.values())), 0)
    for entry in _rows(ledger["charges"], "charge"):
        require_keys(entry, "request_id charge_id kind microusd", "charge")
        request, charge, amount = entry["request_id"], entry["charge_id"], entry["microusd"]
        if (not _identifier(request) or request not in requests or request in matched
                or not _identifier(charge) or charge in charge_ids):
            raise InvalidEvaluation("Ledger rows must match requests one-to-one with unique charge IDs.")
        if entry["kind"] != "settled_usd" or amount is None:
            raise InvalidEvaluation("Every request needs a settled USD charge, not a rate or allowance.")
        require_metric(amount)
        matched.add(request)
        charge_ids.add(charge)
        totals[requests[request]] += amount
    cost = sum(totals.values())
    require_metric(cost)
    require_metric(ledger["total_microusd"])
    if matched != requests.keys() or ledger["total_microusd"] != cost:
        raise InvalidEvaluation("Ledger coverage or window total does not reconcile.")

    return {"verdict": "synthetic_only" if synthetic else "reconciled_input", "elapsed_ms": elapsed_ms,
            "cost_microusd": cost, "attempt_count": len(requests), "worker_count": len(workers),
            "cost_by_role_microusd": totals}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("capture", type=Path)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--source", required=True, choices=("synthetic", "observed"))
    args = parser.parse_args(argv)
    try:
        _, capture = read_json(args.capture)
        _, ledger = read_json(args.ledger)
        result = verify_capture(capture, ledger, synthetic=args.source == "synthetic")
    except OSError as error:
        print(f"NOT VERIFIED: Could not read canary inputs ({type(error).__name__}).", file=sys.stderr)
        return 2
    except InvalidEvaluation as error:
        print(f"NOT VERIFIED: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
