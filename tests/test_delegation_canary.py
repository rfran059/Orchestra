from copy import deepcopy
import json
from pathlib import Path
import unittest

from scripts.delegation_canary import verify_capture
from scripts.delegation_eval import InvalidEvaluation


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def fixture():
    return tuple(json.loads((EXAMPLES / f"delegation-canary-{name}.json").read_text(encoding="utf-8"))
                 for name in ("capture", "ledger"))


class CanaryTests(unittest.TestCase):
    def test_rehearsal_counts_retry_without_summing_child_durations(self):
        capture, ledger = fixture()
        self.assertEqual({"verdict": "synthetic_only", "elapsed_ms": 127, "cost_microusd": 16,
                          "attempt_count": 3, "worker_count": 2, "cost_by_role_microusd": {"parent": 11, "child": 5}},
                         verify_capture(capture, ledger, synthetic=True))

    def test_observed_mode_rejects_synthetic_input(self):
        capture, ledger = fixture()
        with self.assertRaisesRegex(InvalidEvaluation, "source"):
            verify_capture(capture, ledger, synthetic=False)
        capture["source"] = ledger["source"] = "observed"
        self.assertEqual("reconciled_input", verify_capture(capture, ledger, synthetic=False)["verdict"])

    def test_missing_extra_or_duplicate_attempt_or_charge_is_rejected(self):
        for mode in ("missing", "extra", "duplicate-request", "duplicate-charge", "duplicate-attempt", "missing-child"):
            with self.subTest(mode=mode):
                capture, ledger = fixture()
                charges = ledger["charges"]
                if mode == "missing":
                    charges.pop()
                elif mode == "extra":
                    charges.append(dict(charges[0], request_id="routeA/req9", charge_id="billA-9", microusd=0))
                elif mode == "duplicate-request":
                    charges[1]["request_id"] = charges[0]["request_id"]
                elif mode == "duplicate-charge":
                    charges[1]["charge_id"] = charges[0]["charge_id"]
                elif mode == "duplicate-attempt":
                    capture["attempts"].append(deepcopy(capture["attempts"][0]))
                else:
                    capture["attempts"][1:] = []
                    charges[1:] = []
                    ledger["total_microusd"] = 11
                with self.assertRaises(InvalidEvaluation):
                    verify_capture(capture, ledger, synthetic=True)

    def test_false_equivalence_is_rejected(self):
        for field, value in (("kind", "list_price"), ("kind", "credits"), ("kind", "pending"),
                             ("microusd", None), ("microusd", True), ("microusd", -1)):
            with self.subTest(field=field, value=value):
                capture, ledger = fixture()
                ledger["charges"][0][field] = value
                with self.assertRaises(InvalidEvaluation):
                    verify_capture(capture, ledger, synthetic=True)

    def test_window_totals_and_capture_bounds(self):
        for field, value in (("delivered_ns", None), ("finished_ns", 7), ("start_ns", True),
                             ("finished_ns", 2**80)):
            with self.subTest(field=field):
                capture, ledger = fixture()
                capture[field] = value
                with self.assertRaises(InvalidEvaluation):
                    verify_capture(capture, ledger, synthetic=True)
        for key, value in (("run_id", "wrong-window"), ("total_microusd", 17)):
            capture, ledger = fixture()
            ledger[key] = value
            with self.assertRaises(InvalidEvaluation):
                verify_capture(capture, ledger, synthetic=True)
        capture, ledger = fixture()
        capture["attempts"][0]["finished_ns"] = capture["finished_ns"] + 1
        with self.assertRaises(InvalidEvaluation):
            verify_capture(capture, ledger, synthetic=True)
