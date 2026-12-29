"""Behavior tests for the checkout-only matched evaluation report."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class MatchedEvaluationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.plan = Path(directory.name) / "plan.json"
        self.protocol = Path(directory.name) / "protocol.md"
        self.protocol.write_bytes(b"# Fixture protocol\n")
        self.observations = Path(directory.name) / "observations.json"
        self.plan.write_bytes(json.dumps({
            "schema": "orchestra.eval-plan.v1",
            "protocol_sha256": hashlib.sha256(self.protocol.read_bytes()).hexdigest(),
            "trials": [
                {"id": "docs-1", "checks": ["accurate", "scoped"]},
                {"id": "docs-2", "checks": ["accurate", "scoped"]},
            ],
        }).encode("utf-8"))
        self.data = {
            "schema": "orchestra.eval-observations.v1",
            "plan_sha256": hashlib.sha256(self.plan.read_bytes()).hexdigest(),
            "source": "synthetic",
            "runs": [
                {"trial": "docs-1", "arm": "solo", "checks": {"accurate": True, "scoped": False},
                 "elapsed_ms": 1200, "cost_microusd": 10},
                {"trial": "docs-1", "arm": "delegated", "checks": {"accurate": True, "scoped": True},
                 "elapsed_ms": 1000, "cost_microusd": 5},
                {"trial": "docs-2", "arm": "solo", "checks": {"accurate": True, "scoped": False},
                 "elapsed_ms": 800, "cost_microusd": 5},
                {"trial": "docs-2", "arm": "delegated", "checks": {"accurate": True, "scoped": True},
                 "elapsed_ms": 500, "cost_microusd": 0},
            ],
        }

    def score(self, *, raw=None):
        self.observations.write_bytes(raw if raw is not None else json.dumps(self.data).encode("utf-8"))
        return subprocess.run([sys.executable, "-B", "-m", "scripts.delegation_eval", str(self.plan),
                               str(self.observations), "--protocol", str(self.protocol)],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def report(self):
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_synthetic_run_demonstrates_arithmetic_not_model_improvement(self):
        report = self.report()
        self.assertEqual(report["verdict"], "synthetic_only")
        self.assertEqual(report["coverage"], {"planned_pairs": 2, "recorded_pairs": 2})
        self.assertEqual(report["quality"], {"checks_per_arm": 4, "solo_passed": 2, "delegated_passed": 4})
        self.assertEqual(report["elapsed_ms"], {"solo": 2000, "delegated": 1500})
        self.assertEqual(report["cost_microusd"], {"solo": 15, "delegated": 5})

    def declare_diagnostics(self, **by_trial):
        plan = json.loads(self.plan.read_bytes())
        for trial in plan["trials"]:
            if trial["id"] in by_trial:
                trial["diagnostic_checks"] = by_trial[trial["id"]]
        self.plan.write_bytes(json.dumps(plan).encode("utf-8"))
        self.data["plan_sha256"] = hashlib.sha256(self.plan.read_bytes()).hexdigest()

    def test_delegated_only_pass_does_not_inflate_quality(self):
        # Use synthetic fixture grades under the observed-report verdict path.
        self.data["source"] = "observed"
        self.assertEqual(self.report()["verdict"], "observed_win")
        self.declare_diagnostics(**{"docs-1": ["scoped"], "docs-2": ["scoped"]})
        self.assertEqual(self.report()["verdict"], "observed_no_win")
        self.data["runs"][2]["checks"]["scoped"] = None
        report = self.report()
        self.assertEqual(report["quality"], {"checks_per_arm": 2, "solo_passed": 2, "delegated_passed": 2})
        self.assertEqual(report["verdict"], "observed_no_win")
        self.assertEqual(report["trials"][0]["quality"],
                         {"checks_per_arm": 1, "solo_passed": 1, "delegated_passed": 1})
        self.assertEqual(report["trials"][0]["diagnostics"],
                         {"scoped": {"solo": False, "delegated": True}})
        self.assertEqual(report["trials"][1]["diagnostics"],
                         {"scoped": {"solo": None, "delegated": True}})

    def test_diagnostic_only_plan_has_no_comparative_quality(self):
        self.declare_diagnostics(**dict.fromkeys(("docs-1", "docs-2"), ["accurate", "scoped"]))
        self.data["source"] = "observed"
        report = self.report()
        self.assertIsNone(report["quality"])
        self.assertIsNone(report["trials"][0]["quality"])
        self.assertEqual(report["trials"][0]["diagnostics"]["scoped"], {"solo": False, "delegated": True})
        self.assertEqual(report["verdict"], "not_verified")

    def test_diagnostics_are_scoped_to_the_declaring_trial(self):
        self.declare_diagnostics(**{"docs-1": ["accurate", "scoped"]})
        report = self.report()
        self.assertIsNone(report["trials"][0]["quality"])
        self.assertNotIn("diagnostics", report["trials"][1])
        self.assertEqual(report["quality"], {"checks_per_arm": 2, "solo_passed": 1, "delegated_passed": 2})

    def test_diagnostics_require_a_unique_subset_of_planned_checks(self):
        for invalid in (None, "scoped", ["unknown"], ["scoped", "scoped"], [{}]):
            with self.subTest(invalid=invalid):
                self.declare_diagnostics(**{"docs-1": invalid})
                result = self.score()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Diagnostic check IDs", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_diagnostics_report_a_recorded_arm_without_filling_in_the_missing_arm(self):
        self.declare_diagnostics(**{"docs-2": ["scoped"]})
        self.data["runs"].pop()
        report = self.report()
        self.assertEqual(report["trials"][1]["diagnostics"], {"scoped": {"solo": False}})
        self.assertEqual(report["trials"][1]["missing_arms"], ["delegated"])
        self.assertIsNone(report["quality"])

    def test_missing_bill_is_not_free(self):
        self.data["source"] = "observed"
        self.data["runs"][-1]["cost_microusd"] = None
        report = self.report()
        self.assertIsNone(report["cost_microusd"])
        self.assertEqual(report["verdict"], "not_verified")

    def test_missing_pair_is_not_removed_from_denominator(self):
        self.data["source"] = "observed"
        self.data["runs"].pop()
        report = self.report()
        self.assertEqual(report["coverage"], {"planned_pairs": 2, "recorded_pairs": 1})
        self.assertEqual(report["trials"][-1], {"id": "docs-2", "missing_arms": ["delegated"]})
        self.assertIsNone(report["quality"])
        self.assertEqual(report["verdict"], "not_verified")

    def test_complete_observations_must_win_all_three_dimensions(self):
        self.data["source"] = "observed"
        self.assertEqual(self.report()["verdict"], "observed_win")
        self.data["runs"][-1]["cost_microusd"] = 10
        self.assertEqual(self.report()["verdict"], "observed_no_win")

    def test_report_cannot_be_scored_against_a_different_protocol(self):
        self.protocol.write_bytes(self.protocol.read_bytes() + b"\n")
        result = self.score()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protocol does not match", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_plan_byte_changes_cannot_be_silently_accepted(self):
        self.plan.write_bytes(self.plan.read_bytes() + b"\n")
        result = self.score()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("does not match the plan", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_duplicate_or_invalid_observations_are_refused(self):
        duplicate = {**self.data, "runs": self.data["runs"] + [self.data["runs"][0]]}
        unexpected = {**self.data["runs"][0], "checks": {"accurate": True, "scoped": 1}}
        for raw in (json.dumps(duplicate).encode(),
                    json.dumps({**self.data, "runs": [unexpected]}).encode(),
                    b'{"runs":[],"runs":[]}'):
            with self.subTest(raw=raw):
                result = self.score(raw=raw)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(raw.decode(), result.stderr)
