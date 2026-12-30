import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.state import Conflict, Refused, State
from engine.workflow_store import WorkflowStore

_HERMES_INSTALLED = importlib.util.find_spec("agent") is not None


class WorkflowStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = State(Path(temp.name) / "state.sqlite3")
        self.state.session_controls.set("session-one", "orchestration", True)
        self.repo = WorkflowStore(self.state)
        self.record = self.repo.begin("session-one", "feature", "a" * 64)

    def test_agent_cannot_read_or_mutate_another_sessions_run(self):
        with self.assertRaises(Refused):
            self.repo.get(self.record["id"], owner="session-two")
        with self.assertRaises(Refused):
            self.repo.agent_step("session-two", self.record["id"], 1, "start")
        self.assertEqual(self.record["id"], self.repo.get(self.record["id"], owner="session-one")["id"])

    def test_model_cannot_attest_or_grant_approval(self):
        for action in ("approve", "record", "record_check"):
            with self.subTest(action=action), self.assertRaises(Refused):
                self.repo.agent_step("session-one", self.record["id"], 1, action)
        self.assertEqual(1, self.repo.get(self.record["id"])["version"])

    @unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
    def test_session_can_complete_without_operator_or_invented_checks(self):
        import json
        from engine.integration import workflow_tool

        run_id = self.record["id"]
        with patch("engine.integration.profile_state", return_value=self.state):
            def step(action, version, owner="session-one", **fields):
                return json.loads(workflow_tool({"action": action, "run_id": run_id,
                                                 "version": version, **fields}, session_id=owner))

            self.assertTrue(step("start", 1)["ok"])
            submitted = step("submit", 2, artifact="b" * 64)
            self.assertTrue(submitted["ok"])
            self.assertFalse(step("complete", 3, owner="session-two")["ok"])
            self.assertFalse(step("complete", 2)["ok"])
            self.assertFalse(step("complete", 3, actor="operator")["ok"])
            done = step("complete", 3)
        self.assertTrue(done["ok"], done)
        self.assertEqual("complete", done["state"])
        self.assertEqual(submitted["evidence"], done["evidence"])
        self.assertIsNone(done["evidence"]["approval"])
        self.assertEqual("b" * 64, done["artifact"])
        readback = self.repo.operator_detail(run_id)
        self.assertEqual(["archive"], readback["run"]["allowed_actions"])
        self.assertEqual("complete", readback["history"]["entries"][0]["action"])
        self.assertEqual([], self.repo.operator_queue(run_id=run_id)["runs"][0]["needs_operator"])
        self.assertEqual("complete", self.repo.archive(run_id, done["version"])["state"])

    def test_session_cannot_complete_after_resuming_a_failed_check(self):
        run_id = self.record["id"]
        self.repo.agent_step("session-one", run_id, 1, "start")
        self.repo.agent_step("session-one", run_id, 2, "submit")
        self.repo.operator_step(run_id, 3, "record_check", artifact=self.record["artifact"],
                                check="tests_pass", outcome="fail")
        run = self.repo.agent_step("session-one", run_id, 4, "resume")
        with self.assertRaisesRegex(ValueError, "failed or blocked checks"):
            self.repo.agent_step("session-one", run_id, run["version"], "complete")
        self.assertEqual(run["version"], self.repo.get(run_id)["version"])

    def test_policy_change_makes_existing_workflow_revision_stale(self):
        self.state.save_policy(0, {"max_parallel": 3})
        with self.assertRaises(Conflict):
            self.repo.agent_step("session-one", self.record["id"], 1, "start")

    def test_neither_owner_nor_artifact_is_copied_into_events(self):
        dashboard = self.state.overview()
        self.assertEqual("feature", dashboard["runs"][0]["workflow"])
        self.assertNotIn("session-one", repr(dashboard))
        self.assertNotIn("a" * 64, repr(dashboard["events"]))

    def test_agent_and_operator_complete_a_real_workflow(self):
        from engine.workflow import catalog

        run_id = self.record["id"]
        def step(version, action, **fields):
            return self.repo.agent_step("session-one", run_id, version, action, **fields)

        step(1, "start")
        verified = step(2, "submit", artifact="b" * 64)
        self.assertEqual("verifying", verified["state"])
        with self.assertRaises(Conflict):
            self.repo.operator_step(run_id, 3, "record_check", artifact="a" * 64,
                                    check="tests_pass", outcome="pass")
        checks = next(item["checks"] for item in catalog() if item["id"] == "feature")
        for check in checks:
            verified = self.repo.operator_step(run_id, verified["version"], "record_check",
                                               artifact="b" * 64, check=check, outcome="pass")
        review = step(verified["version"], "request_review")
        ready = self.repo.operator_step(run_id, review["version"], "approve", artifact="b" * 64)
        self.assertEqual("ready", ready["state"])
        self.assertEqual("b" * 64, ready["evidence"]["approval"]["artifact"])
        revised = step(ready["version"], "revise", artifact="c" * 64)
        self.assertIsNone(revised["evidence"]["approval"])

    def test_agent_cannot_store_free_text_in_artifact_fields(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            self.repo.begin("session-one", "feature", "brief content")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.repo.agent_step("session-one", self.record["id"], 1, "start", artifact="brief content")
        self.assertEqual(1, len(self.state.overview()["runs"]))

    def test_archive_removes_blocked_runs_and_refuses_live_ones(self):
        run_id = self.record["id"]
        with self.assertRaisesRegex(Refused, "ready or blocked"):
            self.repo.archive(run_id, 1)
        started = self.repo.agent_step("session-one", run_id, 1, "start")
        blocked = self.repo.agent_step("session-one", run_id, started["version"], "block")
        archived = self.repo.archive(run_id, blocked["version"])
        self.assertEqual("blocked", archived["state"])
        with self.assertRaises(Refused):
            self.repo.get(run_id)
