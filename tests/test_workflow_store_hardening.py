"""Session isolation, compare-and-set, archive, and corruption hardening for workflow storage."""

from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import workflow as workflow_module
from engine import workflow_store as workflow_store_module
from engine.state import Conflict, Refused, State
from engine.workflow import WorkflowError, catalog
from engine.workflow_store import AGENT_ACTIONS, WorkflowStore


def checks_for(workflow_id="feature"):
    return list(next(item["checks"] for item in catalog() if item["id"] == workflow_id))


class WorkflowStoreHardeningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = State(Path(temp.name) / "state.sqlite3")
        self.repo = WorkflowStore(self.state)
        self.record = self.repo.begin("session-one", "feature", "a" * 64)
        self.run_id = self.record["id"]

    def _advance(self, steps, version=None, owner="session-one"):
        version = self.record["version"] if version is None else version
        for action, kwargs in steps:
            result = self.repo.agent_step(owner, self.run_id, version, action, **kwargs)
            version = result["version"]
        return result

    def _to_verifying(self):
        return self._advance([("start", {}), ("submit", {})])

    def test_begin_validates_owner_workflow_and_digest_before_writing(self):
        for owner in (None, "", 7, [], "o" * 257):
            with self.subTest(owner=owner), self.assertRaises(Refused):
                self.repo.begin(owner, "feature", "b" * 64)
        for name in (None, "", "Feature", "unknown", 1):
            with self.subTest(name=name), self.assertRaises(WorkflowError):
                self.repo.begin("session-one", name, "b" * 64)
        for digest in (None, "", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n", 1, []):
            with self.subTest(digest=repr(digest)[:30]), self.assertRaises(Refused):
                self.repo.begin("session-one", "feature", digest)
        overview = self.state.overview()
        self.assertEqual(1, len(overview["runs"]))
        self.assertEqual(["create"], [event["detail"].get("action") for event in overview["events"]
                                      if event["kind"] == "workflow"])

    def test_begin_accepts_every_catalog_workflow_and_64_lowercase_hex(self):
        for entry in catalog():
            digest = hashlib.sha256(entry["id"].encode()).hexdigest()
            result = self.repo.begin("session-one", entry["id"], digest)
            self.assertEqual("planned", result["state"])
            self.assertEqual(entry["id"], result["workflow"])
            self.assertEqual(digest, result["artifact"])
            self.assertEqual(1, result["version"])
            self.assertEqual(result["id"], self.repo.get(result["id"], owner="session-one")["id"])

    def test_get_validates_ids_owner_and_policy_staleness_without_events(self):
        result = self.repo.get(self.run_id)
        self.assertEqual(("feature", "planned", 1, False),
                         (result["workflow"], result["state"], result["version"], result["policy_stale"]))
        self.assertTrue(result["id"] == self.run_id)
        for bad_id in (None, "", "A" * 32, "a" * 31, "a" * 33, "g" * 32, 7, []):
            with self.subTest(run_id=bad_id), self.assertRaises(Refused):
                self.repo.get(bad_id)
        with self.assertRaises(Refused):
            self.repo.get(self.run_id, owner="session-two")
        for bad_owner in ("", "   ", " session-one", "session-one ", "a\nb", 7, None):
            with self.subTest(owner=bad_owner):
                if bad_owner is None:
                    with self.assertRaises(Refused):
                        self.repo.begin(bad_owner, "feature", "a" * 64)
                else:
                    with self.assertRaises(Refused):
                        self.repo.get(self.run_id, owner=bad_owner)
        events_before = len(self.state.overview()["events"])
        self.repo.get(self.run_id)
        self.assertEqual(events_before, len(self.state.overview()["events"]))
        self.state.save_policy(0, {"max_parallel": 2})
        stale = self.repo.get(self.run_id, owner="session-one")
        self.assertTrue(stale["policy_stale"])
        self.state.save_policy(1, {"max_parallel": 3})
        self.assertTrue(self.repo.get(self.run_id)["policy_stale"])

    def test_agent_step_rejects_operator_actions_outside_owner_and_bad_versions(self):
        for action in ("approve", "record_check", "archive", "", None, 1):
            with self.subTest(action=action), self.assertRaises(Refused):
                self.repo.agent_step("session-one", self.run_id, 1, action)
        with self.assertRaises(Refused):
            self.repo.agent_step("session-two", self.run_id, 1, "start")
        for version in (0, -1, True, False, 1.0, "1", None, 2**53 - 1):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.repo.agent_step("session-one", self.run_id, version, "start")
        before = self.repo.get(self.run_id)
        with self.assertRaises(Conflict):
            self.repo.agent_step("session-one", self.run_id, 2, "start")
        self.assertEqual(before, self.repo.get(self.run_id))
        for action in sorted(AGENT_ACTIONS):
            with self.subTest(action=action), self.assertRaises(Refused):
                self.repo.agent_step("session-one", self.run_id, 1, action, artifact="not-a-digest")
        self.assertEqual(1, self.repo.get(self.run_id)["version"])

    def test_agent_artifacts_only_change_on_permitted_actions_and_are_validated(self):
        started = self.repo.agent_step("session-one", self.run_id, 1, "start", artifact="b" * 64)
        self.assertEqual("b" * 64, started["artifact"])
        with self.assertRaises(WorkflowError):
            self.repo.agent_step("session-one", self.run_id, started["version"], "block", artifact="c" * 64)
        self.assertEqual(started["version"], self.repo.get(self.run_id)["version"])
        submitted = self.repo.agent_step("session-one", self.run_id, started["version"], "submit",
                                         artifact="c" * 64)
        self.assertEqual("c" * 64, submitted["artifact"])
        with self.assertRaises(Refused):
            self.repo.agent_step("session-one", self.run_id, submitted["version"], "submit",
                                 artifact="C" * 64)
        self.assertEqual(submitted["version"], self.repo.get(self.run_id)["version"])
        blocked = self.repo.agent_step("session-one", self.run_id, submitted["version"], "block")
        with self.assertRaises(WorkflowError):
            self.repo.agent_step("session-one", self.run_id, blocked["version"], "resume", artifact="d" * 64)
        self.assertEqual(blocked["version"], self.repo.get(self.run_id)["version"])

    def test_agent_cannot_record_proof_or_pass_and_operator_evidence_is_artifact_bound(self):
        verified = self._to_verifying()
        check_id = checks_for()[0]
        before = self.repo.get(self.run_id)
        with self.assertRaises(Refused):
            self.repo.agent_step("session-one", self.run_id, verified["version"], "record_check")
        with self.assertRaises(Refused):
            self.repo.operator_step(self.run_id, 3, "archive", artifact="a" * 64)
        with self.assertRaises(Conflict):
            self.repo.operator_step(self.run_id, verified["version"], "record_check",
                                    artifact="b" * 64, check=check_id, outcome="pass")
        for bad_artifact in (None, "not-a-digest", "C" * 64, 123):
            with self.subTest(artifact=bad_artifact), self.assertRaises(Refused):
                self.repo.operator_step(self.run_id, verified["version"], "record_check",
                                        artifact=bad_artifact, check=check_id, outcome="pass")
        with self.assertRaises(WorkflowError):
            self.repo.operator_step(self.run_id, verified["version"], "record_check",
                                    artifact="a" * 64, check="missing", outcome="pass")
        with self.assertRaises(Conflict):
            self.repo.operator_step(self.run_id, verified["version"], "approve", artifact="b" * 64)
        after = self.repo.operator_step(self.run_id, verified["version"], "record_check",
                                        artifact="a" * 64, check=check_id, outcome="pass")
        self.assertEqual({"outcome": "pass", "actor": "operator"},
                         after["evidence"]["checks"][check_id])
        self.assertEqual(4, after["version"])
        self.assertEqual(before["artifact"], after["artifact"])

    def test_policy_revision_staleness_blocks_transitions_but_permits_archive(self):
        self.state.save_policy(0, {"max_parallel": 2})
        with self.assertRaises(Conflict):
            self.repo.agent_step("session-one", self.run_id, 1, "start")
        self.assertTrue(self.repo.get(self.run_id)["policy_stale"])
        archived = self.repo.archive(self.run_id, 1)
        self.assertEqual("planned", archived["state"])
        with self.assertRaises(Refused):
            self.repo.get(self.run_id)

    def test_archive_version_cas_and_states(self):
        with self.assertRaises(Refused):
            self.repo.archive(self.run_id, 1)
        for version in (0, True, 1.0, "1", 2**53, None):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.repo.archive(self.run_id, version)
        with self.assertRaises(Conflict):
            self.repo.archive(self.run_id, 2)
        started = self.repo.agent_step("session-one", self.run_id, 1, "start")
        with self.assertRaises(Refused):
            self.repo.archive(self.run_id, started["version"])
        blocked = self.repo.agent_step("session-one", self.run_id, started["version"], "block")
        with self.assertRaises(Conflict):
            self.repo.archive(self.run_id, started["version"])
        archived = self.repo.archive(self.run_id, blocked["version"])
        self.assertEqual("blocked", archived["state"])
        self.assertEqual(blocked["version"], archived["version"])
        events = [event for event in self.state.overview()["events"] if event["kind"] == "workflow"]
        self.assertEqual("archive", events[0]["detail"]["action"])
        self.assertNotIn("session-one", repr(events))
        self.assertNotIn("a" * 64, repr(events))

    def test_ready_runs_archive_and_stale_verifying_runs_archive(self):
        ready = self._advance([("start", {}), ("submit", {})])
        version = ready["version"]
        for check_id in checks_for():
            ready = self.repo.operator_step(self.run_id, version, "record_check", artifact="a" * 64,
                                            check=check_id, outcome="pass")
            version = ready["version"]
        review = self.repo.agent_step("session-one", self.run_id, version, "request_review")
        approved = self.repo.operator_step(self.run_id, review["version"], "approve", artifact="a" * 64)
        archived = self.repo.archive(self.run_id, approved["version"])
        self.assertEqual("ready", archived["state"])
        self.assertIs(archived["policy_stale"], False)
        self.assertIsNotNone(archived["evidence"]["approval"])

        stale = self.repo.begin("session-one", "feature", "b" * 64)
        stale_verify = self.repo.agent_step("session-one", stale["id"], stale["version"], "start")
        stale_verify = self.repo.agent_step("session-one", stale["id"], stale_verify["version"], "submit")
        self.state.save_policy(0, {"max_parallel": 2})
        archived_stale = self.repo.archive(stale["id"], stale_verify["version"])
        self.assertEqual("verifying", archived_stale["state"])
        self.assertIs(archived_stale["policy_stale"], True)

    def test_run_capacity_bound_uses_configured_limit_and_archive_frees_slot(self):
        with patch.object(workflow_store_module, "_MAX_RUNS", 2):
            second = self.repo.begin("session-one", "bugfix", "b" * 64)
            with self.assertRaisesRegex(Refused, "full"):
                self.repo.begin("session-one", "bugfix", "c" * 64)
            blocked = self.repo.agent_step("session-one", self.run_id, 1, "block")
            self.repo.archive(self.run_id, blocked["version"])
            third = self.repo.begin("session-one", "refactor", "c" * 64)
            self.assertEqual("refactor", third["workflow"])
            self.assertEqual(2, len(self.state.overview()["runs"]))
            self.assertEqual(second["id"], self.state.overview()["runs"][1]["id"])

    def test_concurrent_transitions_on_same_version_only_one_wins(self):
        def start(_):
            try:
                return "ok", self.repo.agent_step("session-one", self.run_id, 1, "start")["version"]
            except Conflict:
                return "conflict", None
        with ThreadPoolExecutor(max_workers=8) as pool:
            observed = list(pool.map(start, range(8)))
        self.assertEqual(1, sum(1 for outcome, _ in observed if outcome == "ok"))
        self.assertEqual(7, sum(1 for outcome, _ in observed if outcome == "conflict"))
        self.assertEqual(2, self.repo.get(self.run_id)["version"])

    def test_per_owner_quota_prevents_one_session_from_blocking_other_sessions(self):
        self.repo.begin("session-one", "feature", "b" * 64)
        with patch.object(workflow_store_module, "_MAX_RUNS_PER_OWNER", 2), \
                patch.object(workflow_store_module, "_MAX_RUNS", 10):
            with self.assertRaisesRegex(Refused, "quota"):
                self.repo.begin("session-one", "bugfix", "c" * 64)
            self.assertEqual("planned", self.repo.begin("session-two", "feature", "d" * 64)["state"])
            self.assertEqual("planned", self.repo.begin("session-two", "bugfix", "e" * 64)["state"])
            with self.assertRaisesRegex(Refused, "quota"):
                self.repo.begin("session-two", "refactor", "f" * 64)

    def test_overview_fails_closed_on_corrupt_run_rows(self):
        valid_body = workflow_module.create("feature", "a" * 64, 0)
        non_digest = workflow_module.create("feature", "plain-artifact", 0)
        cases = [(f"{index:032x}", "s", 1, body) for index, body in enumerate((
            "{", "{}", "[]", '{"revision": true}', '{"revision": -1}'))]
        cases += [
            (self.run_id, "s", "true", json.dumps(valid_body)),
            (self.run_id, "s", 0, json.dumps(valid_body)),
            (self.run_id, "s", 2**53, json.dumps(valid_body)),
            (self.run_id, " s ", 1, json.dumps(valid_body)),
            (self.run_id, "s", 1, json.dumps(non_digest)),
            (self.run_id, "s", 1, '{"artifact":"plain"}'),
            (self.run_id, "s", 1, "[" * 2_000 + "null" + "]" * 2_000),
            ("bad id", "s", 1, json.dumps(valid_body)),
        ]
        for index, (run_id, owner, version, body) in enumerate(cases):
            with self.subTest(index=index):
                with self.state.transaction(write=True) as conn:
                    conn.execute("DELETE FROM runs")
                    conn.execute("INSERT INTO runs VALUES(?,?,?,?)", (run_id, owner, version, body))
                try:
                    with self.assertRaises(Refused):
                        self.state.overview()
                    if run_id == self.run_id:
                        with self.assertRaises(Refused):
                            self.repo.get(self.run_id)
                        with self.assertRaises(Refused):
                            self.repo.get(self.run_id, owner="s")
                finally:
                    with self.state.transaction(write=True) as conn:
                        conn.execute("DELETE FROM runs")

    def test_overview_refuses_unreadable_audit_detail_without_rewriting_it(self):
        for detail in ("{", "[]", '{"revision": NaN}', '{"revision": 1e999}',
                       '{"revision": 1,"revision": 2}', "[" * 2_000 + "null" + "]" * 2_000):
            with self.subTest(prefix=detail[:32]):
                with self.state.transaction(write=True) as conn:
                    conn.execute("UPDATE events SET detail=?", (detail,))
                with self.assertRaisesRegex(Refused, "^Stored audit event is invalid\\.$"):
                    self.state.overview()
                with self.state.transaction() as conn:
                    self.assertEqual([detail], [row[0] for row in conn.execute("SELECT detail FROM events")])

    def test_events_have_only_safe_workflow_fields(self):
        self._advance([("start", {}), ("submit", {})])
        events = [event for event in self.state.overview()["events"] if event["kind"] == "workflow"]
        self.assertEqual({"id", "workflow", "state", "action"}, set(events[0]["detail"]))
        self.assertEqual(["submit", "start", "create"], [event["detail"]["action"] for event in events])


if __name__ == "__main__":
    unittest.main()
