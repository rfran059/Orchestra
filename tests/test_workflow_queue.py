import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from engine.state import Refused, State
from engine.workflow_store import WorkflowStore


class WorkflowQueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = State(self.root / "profile" / "state.sqlite3", clock=lambda: 100)
        self.store = WorkflowStore(self.state)

    def begin(self, index, name="feature", owner="session-one"):
        with patch("engine.workflow_store.uuid4", return_value=UUID(int=index)):
            return self.store.begin(owner, name, "a" * 64)

    def test_pages_same_clock_and_version_by_stable_run_id(self):
        ids = {index: self.begin(index)["id"] for index in (*range(1, 62, 2), *range(2, 62, 2))}
        expected = [ids[index] for index in range(61, 0, -1)]
        first = self.store.operator_queue()
        self.assertEqual(expected[:30], [run["id"] for run in first["runs"]])
        self.assertEqual(expected[29], first["next_cursor"])
        second = self.store.operator_queue(cursor=first["next_cursor"])
        self.assertEqual(expected[30:60], [run["id"] for run in second["runs"]])
        self.assertEqual(expected[59], second["next_cursor"])
        final = self.store.operator_queue(cursor=second["next_cursor"])
        self.assertEqual(expected[60:], [run["id"] for run in final["runs"]])
        self.assertNotIn("next_cursor", final)

    def test_filters_and_exact_id_apply_before_page_limit(self):
        matching = [self.begin(index, owner="session-two")["id"] for index in range(30, 0, -1)]
        for index in range(61, 92):
            self.begin(index, "bugfix")
        for index in range(31, 61):
            run = self.begin(index)
            self.store.agent_step("session-one", run["id"], 1, "start")
        page = self.store.operator_queue(state="planned", workflow_name="feature")
        self.assertEqual(matching, [run["id"] for run in page["runs"]])
        self.assertNotIn("next_cursor", page)
        exact = self.store.operator_queue(run_id=matching[-1])
        self.assertEqual(matching[-1:], [run["id"] for run in exact["runs"]])
        self.assertEqual({"runs": []}, self.store.operator_queue(run_id=matching[-1], state="building"))
        self.assertEqual({"runs": []}, self.store.operator_queue(run_id=matching[-1], cursor=matching[-1]))

    def test_input_validation_is_strict_even_on_missing_store(self):
        for filters in ({"state": "Ready"}, {"state": []}, {"workflow_name": "feature "},
                        {"workflow_name": "unknown"}, {"workflow_name": 1}, {"run_id": "A" * 32},
                        {"run_id": "ab"}, {"cursor": True}, {"cursor": "0" * 32 + "\n"},
                        {"needs": "unknown"}, {"needs": "Ready"}, {"needs": []}, {"needs": True}):
            with self.subTest(filters=filters), self.assertRaises(Refused):
                self.store.operator_queue(**filters)
        self.assertFalse(self.state.path.parent.exists())

    def test_needs_filter_pages_before_limit_and_combines_with_other_filters(self):
        stale = [self.begin(index)["id"] for index in range(31, 0, -1)]
        self.state.save_policy(0, {"max_parallel": 3})
        fresh = self.begin(32)["id"]
        first = self.store.operator_queue(needs="stale_policy")
        self.assertEqual(stale[:30], [run["id"] for run in first["runs"]])
        self.assertTrue(all("stale_policy" in run["needs_operator"] for run in first["runs"]))
        self.assertEqual(stale[29], first["next_cursor"])
        second = self.store.operator_queue(needs="stale_policy", cursor=first["next_cursor"])
        self.assertEqual(stale[30:], [run["id"] for run in second["runs"]])
        self.assertNotIn("next_cursor", second)
        self.assertEqual({"runs": []}, self.store.operator_queue(needs="stale_policy", workflow_name="bugfix"))
        self.assertIn(fresh, [run["id"] for run in self.store.operator_queue()["runs"]])
        self.assertNotIn(fresh, [run["id"] for run in self.store.operator_queue(needs="stale_policy")["runs"]])

        verifying = self.begin(33)["id"]
        started = self.store.agent_step("session-one", verifying, 1, "start")
        submitted = self.store.agent_step("session-one", verifying, started["version"], "submit")
        self.assertEqual("verifying", submitted["state"])
        page = self.store.operator_queue(needs="pending_checks", run_id=verifying)
        self.assertEqual([verifying], [run["id"] for run in page["runs"]])
        self.assertEqual(["pending_checks"], page["runs"][0]["needs_operator"])

    def test_review_queue_does_not_report_an_optional_verdict_as_a_blocker(self):
        for mode, required in (("off", []), ("on_demand", []), ("required", ["ship"])):
            with self.subTest(mode=mode):
                revision, _ = self.state.get_policy()
                self.state.save_policy(revision, {"review": {"mode": mode, "required_workflows": required}})
                run = self.store.begin("session-one", "feature", "a" * 64)
                for action in ("start", "submit"):
                    run = self.store.agent_step("session-one", run["id"], run["version"], action)
                for check in run["evidence"]["checks"]:
                    run = self.store.operator_step(run["id"], run["version"], "record_check",
                                                   artifact=run["artifact"], check=check, outcome="pass")
                run = self.store.agent_step("session-one", run["id"], run["version"], "request_review")
                summary, = self.store.operator_queue(run_id=run["id"])["runs"]
                self.assertNotIn("judge_verdict", summary["needs_operator"])
                self.assertEqual({"runs": []}, self.store.operator_queue(run_id=run["id"], needs="judge_verdict"))

    def test_missing_and_uninitialized_store_are_not_initialized(self):
        self.assertEqual({"runs": []}, self.store.operator_queue())
        self.assertFalse(self.state.path.parent.exists())
        self.state.path.parent.mkdir()
        self.state.path.touch()
        self.assertEqual({"runs": []}, self.store.operator_queue())
        self.assertEqual(b"", self.state.path.read_bytes())
        self.assertEqual([self.state.path], list(self.state.path.parent.iterdir()))

    def test_allowlisted_summary_matches_detail_and_reports_stale_without_writes(self):
        old_id = self.begin(2)["id"]
        self.store.agent_step("session-one", old_id, 1, "start")
        self.store.agent_step("session-one", old_id, 2, "block")
        self.state.save_policy(0, {"max_parallel": 3})
        fresh_id = self.begin(1, "bugfix", "session-two")["id"]
        expected = {"runs": [
            {"id": old_id, "version": 3, "workflow": "feature", "state": "blocked",
             "revision": 0, "blocked_from": "building", "policy_stale": True},
            {"id": fresh_id, "version": 1, "workflow": "bugfix", "state": "planned",
             "revision": 1, "blocked_from": None, "policy_stale": False},
        ]}
        for run in expected["runs"]:
            detail = self.store.operator_detail(run["id"])["run"]
            self.assertEqual(run, {key: detail[key] for key in run})
        queued = {"runs": [
            {**expected["runs"][0], "needs_operator": ["stale_policy"]},
            {**expected["runs"][1], "needs_operator": []},
        ]}

        def snapshot():
            return {path.name: path.read_bytes() for path in self.state.path.parent.iterdir()}

        before = snapshot()
        self.assertEqual(queued, self.store.operator_queue())
        self.assertEqual(queued, self.store.operator_queue())
        self.assertEqual(before, snapshot())

    def test_archived_cursor_keeps_paging_but_exact_read_returns_no_asset(self):
        expected = [self.begin(index)["id"] for index in range(31, 0, -1)]
        cursor = self.store.operator_queue()["next_cursor"]
        self.assertEqual(expected[29], cursor)
        self.state.save_policy(0, {"max_parallel": 3})
        self.store.archive(cursor, 1)
        self.assertIsNotNone(self.store.archive_marker(cursor))
        self.assertEqual({"runs": []}, self.store.operator_queue(run_id=cursor))
        final = self.store.operator_queue(cursor=cursor)
        self.assertEqual(expected[30:], [run["id"] for run in final["runs"]])
        self.assertNotIn("next_cursor", final)
