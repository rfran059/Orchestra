"""Offline route checks exercise real ordered preview with an empty ledger."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PRIMARY = {"provider": "custom:primary", "model": "Exact-Model", "reasoning_effort": "high"}
BACKUP = {"provider": "custom:backup", "model": "Backup-Model", "reasoning_effort": None}


class RouteCheckTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.policy = {"enabled": True, "roles": {"scout": ["primary", "backup"]}, "aliases": {
            "primary": {**PRIMARY, "request_limit": 1}, "backup": BACKUP,
        }}
        first = {"scenario": {"brief_bytes": 100},
                 "expect": {"reason": "configured", "selected": {"alias": "primary", **PRIMARY}}}
        self.suite = {"schema": "orchestra.route-check.v1", "batches": [
            {"id": "burst", "rows": [first, {"scenario": {"brief_bytes": 100},
             "expect": {"reason": "fallback", "selected": {"alias": "backup", **BACKUP}}},
             {"scenario": {"brief_bytes": 100, "alias": "primary"},
              "expect": {"reason": "no_eligible_route", "selected": None}}]},
            {"id": "fresh", "rows": [copy.deepcopy(first)]},
        ]}

    def run_check(self, *, code, manifest=None):
        policy, checks = self.dir / "policy.json", self.dir / "checks.json"
        policy.write_text(json.dumps(self.policy), encoding="utf-8")
        checks.write_text(json.dumps(self.suite) if manifest is None else manifest, encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.dir.iterdir()}
        result = subprocess.run([sys.executable, "-B", "-m", "scripts.project_workflow", "route-check",
                                 "--policy", str(policy), "--manifest", str(checks)], cwd=ROOT,
                                env={**os.environ, "HERMES_HOME": str(self.dir / "not-a-profile")},
                                capture_output=True, timeout=60)
        self.assertEqual(code, result.returncode, result.stdout + result.stderr)
        self.assertNotIn(b"DO-NOT-ECHO-THIS-FIXTURE", result.stdout + result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.dir.iterdir()})
        return json.loads(result.stdout)

    def test_batches_reset_hypothetical_usage_and_expected_refusal_passes(self):
        report = self.run_check(code=0)
        self.assertEqual({"schema": "orchestra.route-check.v1", "status": "pass", "observed": 4,
                          "simulation": "literal_empty_ledger", "mismatches": []}, report)

    def test_unchanged_alias_does_not_hide_model_drift(self):
        self.policy["aliases"]["primary"]["model"] = "Other-Model"
        report = self.run_check(code=1)
        self.assertEqual("fail", report["status"])
        self.assertEqual([("burst", 1, "Exact-Model", "Other-Model"), ("fresh", 1, "Exact-Model", "Other-Model")],
                         [(m["batch"], m["row"], m["expected"]["selected"]["model"],
                           m["observed"]["selected"]["model"]) for m in report["mismatches"]])

    def test_rejects_goal_text_without_a_partial_verdict_or_echo(self):
        self.suite["batches"][-1]["rows"][0]["scenario"]["goal"] = "DO-NOT-ECHO-THIS-FIXTURE"
        report = self.run_check(code=2)
        self.assertEqual("not_verified", report["status"])
        self.assertNotIn("mismatches", report)

    def test_manifest_reader_rejects_duplicate_keys_and_oversize(self):
        for raw in ('{"schema":"orchestra.route-check.v1","schema":"route-check","batches":[]}', ' ' * 65_537):
            with self.subTest(bytes=len(raw)):
                self.assertEqual("not_verified", self.run_check(code=2, manifest=raw)["status"])
