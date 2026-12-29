"""Failure-injection tests: every partial write must roll back atomically."""

from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.policy import parse_policy
from engine.state import Refused, State
from engine.workflow_store import WorkflowStore


def policy(request_limit=2):
    return {
        "enabled": True,
        "roles": {"scout": ["route"]},
        "aliases": {
            "route": {
                "provider": "custom:fixture", "model": "alpha", "request_limit": request_limit,
                "window_seconds": 60,
            },
        },
    }


class FailureInjectionTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "orchestra.sqlite3"
        self.state = State(self.path, clock=lambda: 1000)

    def test_policy_save_rolls_back_when_audit_event_fails(self):
        with patch.object(self.state, "_event", side_effect=RuntimeError("audit disk full")):
            with self.assertRaises(RuntimeError):
                self.state.save_policy(0, policy())
        revision, current = self.state.get_policy()
        self.assertEqual(0, revision)
        self.assertFalse(current["enabled"])
        self.assertEqual([], self.state.overview()["events"])
        self.assertEqual((1, parse_policy(policy())), self.state.save_policy(0, policy()))

    def test_admission_rolls_back_usage_and_events_when_audit_fails(self):
        self.state.save_policy(0, policy(request_limit=2))
        with patch.object(self.state, "_event", side_effect=RuntimeError("audit locked")):
            with self.assertRaises(RuntimeError):
                self.state.admit({"goal": "Read a file"})
        overview = self.state.overview()
        self.assertEqual(0, overview["active"][0]["used"])
        self.assertEqual(1, len(overview["events"]))
        self.assertEqual("policy_saved", overview["events"][0]["kind"])
        self.assertEqual("route", self.state.admit({"goal": "Read a file"})["alias"])
        self.assertEqual("route", self.state.admit({"goal": "Read another"})["alias"])
        with self.assertRaises(Refused):
            self.state.admit({"goal": "Too many"})
        self.assertEqual(2, self.state.overview()["active"][0]["used"])

    def test_transaction_rolls_back_on_base_exception(self):
        self.state.save_policy(0, policy())
        with self.assertRaises(KeyboardInterrupt):
            with self.state.transaction(write=True) as conn:
                conn.execute("INSERT INTO usage VALUES('custom:fixture','alpha',1000,9)")
                raise KeyboardInterrupt
        self.assertEqual(0, self.state.overview()["active"][0]["used"])
        with self.state.transaction(write=True) as conn:
            conn.execute("INSERT INTO usage VALUES('custom:fixture','alpha',1000,1)")
        self.assertEqual(1, self.state.overview()["active"][0]["used"])

    def test_workflow_begin_step_and_archive_roll_back_on_event_failure(self):
        self.state.save_policy(0, policy())
        store = WorkflowStore(self.state)
        digest = "a" * 64
        with patch.object(store, "_event", side_effect=RuntimeError("audit down")):
            with self.assertRaises(RuntimeError):
                store.begin("own-session", "feature", digest)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM events WHERE kind='workflow'").fetchone()[0])

        run = store.begin("own-session", "feature", digest)
        with patch.object(store, "_event", side_effect=RuntimeError("audit down")):
            with self.assertRaises(RuntimeError):
                store.agent_step("own-session", run["id"], run["version"], "start")
        current = store.get(run["id"], owner="own-session")
        self.assertEqual(1, current["version"])
        self.assertEqual("planned", current["state"])
        started = store.agent_step("own-session", run["id"], current["version"], "start")
        self.assertEqual(2, started["version"])
        submitted = store.agent_step("own-session", run["id"], started["version"], "submit")
        self.assertEqual("verifying", submitted["state"])
        self.state.save_policy(1, policy(request_limit=3))
        with patch.object(store, "_event", side_effect=RuntimeError("audit down")):
            with self.assertRaises(RuntimeError):
                store.archive(run["id"], submitted["version"])
        kept = store.get(run["id"], owner="own-session")
        self.assertTrue(kept["policy_stale"])
        self.assertEqual(submitted["version"], kept["version"])
        archived = store.archive(run["id"], kept["version"])
        self.assertEqual(run["id"], archived["id"])
        with self.assertRaises(Refused):
            store.get(run["id"], owner="own-session")

    def test_corrupt_or_partial_schema_is_refused_without_rewriting(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("CREATE TABLE policy (bad TEXT)")
            conn.commit()
        with self.assertRaisesRegex(Refused, "incomplete or incompatible"):
            self.state.get_policy()
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(0, conn.execute("PRAGMA user_version").fetchone()[0])
            columns = [row[1] for row in conn.execute("PRAGMA table_info(policy)")]
            self.assertEqual(["bad"], columns)

        other = Path(tempfile.mkdtemp()) / "v1.sqlite3"
        with closing(sqlite3.connect(other)) as conn:
            conn.execute("CREATE TABLE policy (id INTEGER, rev INTEGER, body TEXT)")
            conn.execute("PRAGMA user_version=1")
            conn.commit()
        with self.assertRaisesRegex(Refused, "schema is incompatible"):
            State(other).get_policy()
        with closing(sqlite3.connect(other)) as conn:
            self.assertEqual(1, conn.execute("PRAGMA user_version").fetchone()[0])
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual({"policy"}, tables)


if __name__ == "__main__":
    unittest.main()
