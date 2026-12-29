"""Exercise the checkout-only regression CLI on frozen recorded inputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    raw = json.dumps(value).encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class EvaluationRegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        self.protocol = folder / "protocol.md"
        self.protocol.write_bytes(b"Fixed paired evaluation protocol\n")
        self.plan = folder / "plan.json"
        self.cases = folder / "cases.json"
        self.baseline = folder / "baseline.json"
        self.candidate = folder / "candidate.json"
        self.trials = {
            "critical-a": ["safe"], "critical-b": ["safe"],
            "routine-a": ["accurate"], "routine-b": ["accurate"],
        }
        self.plan_digest = write_json(self.plan, {
            "schema": "orchestra.eval-plan.v1",
            "protocol_sha256": hashlib.sha256(self.protocol.read_bytes()).hexdigest(),
            "trials": [{"id": trial, "checks": checks} for trial, checks in self.trials.items()],
        })
        self.case_manifest = {
            "schema": "orchestra.eval-regression-cases.v1", "plan_sha256": self.plan_digest,
            "min_repeats": 2,
            "cases": [
                {"id": "critical", "critical": True, "trials": ["critical-a", "critical-b"]},
                {"id": "routine", "critical": False, "trials": ["routine-a", "routine-b"]},
            ],
        }
        self.before = self.observations([True, True, False, False])
        self.after = self.observations([False, True, True, True])

    def observations(self, grades):
        return {
            "schema": "orchestra.eval-observations.v1", "plan_sha256": self.plan_digest,
            "source": "observed",
            "runs": [
                {"trial": trial, "arm": arm, "checks": {checks[0]: grade},
                 "elapsed_ms": None, "cost_microusd": None}
                for (trial, checks), grade in zip(self.trials.items(), grades)
                for arm in ("solo", "delegated")
            ],
        }

    def run_cli(self):
        write_json(self.cases, self.case_manifest)
        write_json(self.baseline, self.before)
        write_json(self.candidate, self.after)
        return subprocess.run([
            sys.executable, "-B", "-m", "scripts.eval_regression", str(self.plan),
            str(self.baseline), str(self.candidate), "--cases", str(self.cases),
            "--protocol", str(self.protocol), "--arm", "delegated",
        ], cwd=ROOT, capture_output=True, text=True, timeout=60)

    def report(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_critical_check_loss_overrides_positive_paired_mean(self):
        report = self.report()
        self.assertEqual(report["verdict"], "regression")
        self.assertEqual(report["aggregate"]["n"], 4)
        self.assertEqual(report["aggregate"]["mean_delta"], 0.25)
        self.assertEqual(report["aggregate"]["observed_range"], [-1, 1])
        low, high = report["aggregate"]["hoeffding_95_interval"]
        self.assertLess(low, 0)
        self.assertGreater(high, 0.25)
        self.assertEqual(report["critical_regressions"], [
            {"case": "critical", "trial": "critical-a", "checks": ["safe"]},
        ])
        self.assertEqual(report["cases"][0]["paired"]["n"], 2)

    def test_missing_case_does_not_become_complete_from_the_other_arm(self):
        self.after["runs"] = [run for run in self.after["runs"]
                              if run["arm"] == "solo" or not run["trial"].startswith("routine-")]
        report = self.report()
        self.assertEqual(report["verdict"], "not_verified")
        self.assertEqual(report["coverage"], {"planned_pairs": 4, "graded_pairs": 2})
        self.assertIsNone(report["aggregate"])
        self.assertEqual(report["cases"][1]["incomplete_trials"], ["routine-a", "routine-b"])
        self.assertEqual(report["critical_regressions"][0]["trial"], "critical-a")

    def test_insufficient_scheduled_repeats_do_not_produce_a_verdict(self):
        self.case_manifest["min_repeats"] = 3
        self.assertEqual(self.report()["verdict"], "not_verified")

    def test_unobserved_check_is_not_a_failed_check(self):
        self.after["runs"][1]["checks"]["safe"] = None
        report = self.report()
        self.assertEqual(report["verdict"], "not_verified")
        self.assertEqual(report["critical_regressions"], [])
        self.assertEqual(report["cases"][0]["paired"]["n"], 1)
        self.assertIsNone(report["cases"][0]["paired"]["hoeffding_95_interval"])

    def test_input_row_order_does_not_change_trial_pairing(self):
        before = self.report()
        self.after["runs"].reverse()
        after = self.report()
        self.assertNotEqual(before.pop("candidate_sha256"), after.pop("candidate_sha256"))
        self.assertEqual(before, after)

    def test_nonnegative_observed_sample_does_not_claim_equivalence(self):
        self.after = self.observations([True, True, True, False])
        self.assertEqual(self.report()["verdict"], "no_regression_observed")

    def test_negative_aggregate_is_a_regression_without_critical_losses(self):
        self.before = self.observations([True, True, True, True])
        self.after = self.observations([True, True, False, True])
        report = self.report()
        self.assertEqual(report["critical_regressions"], [])
        self.assertEqual(report["verdict"], "regression")

    def test_complete_synthetic_evidence_retains_its_source_class(self):
        self.before["source"] = self.after["source"] = "synthetic"
        report = self.report()
        self.assertEqual(report["verdict"], "synthetic_only")
        self.assertTrue(report["critical_regressions"])

    def assert_refused(self, message):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)

    def test_refuses_mixed_source_classes(self):
        self.after["source"] = "synthetic"
        self.assert_refused("same source class")

    def test_refuses_changed_protocol_bytes(self):
        self.protocol.write_bytes(self.protocol.read_bytes() + b"\n")
        self.assert_refused("protocol does not match")

    def test_refuses_candidate_bound_to_another_plan(self):
        self.after["plan_sha256"] = "0" * 64
        self.assert_refused("Observations digest does not match")

    def test_refuses_a_case_manifest_that_omits_a_planned_case(self):
        self.case_manifest["cases"].pop()
        self.assert_refused("classify all planned trials")

    def test_refuses_duplicate_observations_instead_of_counting_repeats(self):
        self.after["runs"][-1] = self.after["runs"][1]
        self.assert_refused("Repeated trial and arm")


class GraderControlTests(unittest.TestCase):
    def controls(self, grader):
        from scripts.eval_regression import check_grader_controls

        return check_grader_controls(grader, known_good={"accepted": True}, known_broken={"accepted": 1})

    def test_strict_existing_rubric_accepts_good_and_rejects_broken_in_either_order(self):
        from scripts.delegation_pilot import grade_answer

        def grade_batch(fixtures):
            return {key: grade_answer(payload, {"accepted": True})["accepted"] for key, payload in fixtures}

        self.assertEqual(self.controls(grade_batch), {"passed": True, "failures": []})

    def test_always_pass_grader_fails_the_known_broken_control(self):
        result = self.controls(lambda fixtures: dict.fromkeys((key for key, _ in fixtures), True))
        self.assertFalse(result["passed"])
        self.assertIn("known_broken_accepted", result["failures"])

    def test_order_sensitive_grader_is_caught_by_reversing_fixture_order(self):
        result = self.controls(lambda fixtures: {key: i == 0 for i, (key, _) in enumerate(fixtures)})
        self.assertFalse(result["passed"])
        self.assertIn("order_sensitive", result["failures"])

    def test_integer_grades_are_not_booleans(self):
        result = self.controls(lambda fixtures: {key: i for i, (key, _) in enumerate(fixtures)})
        self.assertFalse(result["passed"])
        self.assertIn("invalid_results", result["failures"])
