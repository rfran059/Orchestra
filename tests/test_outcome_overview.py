"""Retained tracked-child outcome counts in the read-only overview."""
from pathlib import Path
import tempfile
import unittest

from engine.state import Refused, State

_SELECTOR = "custom:fixture"
_ATTEMPT_A = "a" * 32
_ATTEMPT_B = "b" * 32
_ATTEMPT_C = "c" * 32
_BINDING_A = (_SELECTOR, "Exact", "chat_completions")
_BINDING_B = (_SELECTOR, "Other", "chat_completions")


def identify(selector):
    return {"status": "named", "selector": selector} if selector == _SELECTOR else None


class OutcomeOverviewTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.store = State(path, clock=lambda: 400_000)
        self.store.upgrade_admission_storage()
        self.store.upgrade_bound_start_storage()
        self.store.upgrade_bound_outcome_storage()
        self.store.save_policy(0, {"enabled": True, "aliases": {
            "primary": {"provider": _SELECTOR, "model": "Exact", "request_limit": 5},
            "secondary": {"provider": _SELECTOR, "model": "Other", "request_limit": 5},
        }}, identify=identify)

    def proposal(self, alias):
        return self.store.propose_bound_start({"goal": "fixture", "alias": alias}, identify=identify)

    def overview(self):
        return self.store.overview(identify=identify)

    def outcomes(self):
        return {row["alias"]: row for row in self.overview().get("outcomes", [])}

    def test_tracked_admissions_report_pending_then_recorded_outcomes_without_attempt_ids(self):
        self.assertNotIn("outcomes", self.overview())
        self.store.commit_bound_start(self.proposal("primary"), _ATTEMPT_A, _BINDING_A, track_outcome=True)
        pending = self.outcomes()["primary"]
        self.assertEqual({"alias": "primary", "tracked": 1, "pending": 1, "completed": 0,
                          "failed": 0, "interrupted": 0, "never_started": 0}, pending)
        self.assertNotIn(_ATTEMPT_A, repr(self.overview()))
        self.assertTrue(self.store.record_bound_child_outcome(_ATTEMPT_A, "completed"))
        self.assertEqual(1, self.outcomes()["primary"]["completed"])
        self.assertEqual(0, self.outcomes()["primary"]["pending"])
        self.store.commit_bound_start(self.proposal("secondary"), _ATTEMPT_B, _BINDING_B, track_outcome=True)
        self.store.record_bound_child_outcome(_ATTEMPT_B, "never_started")
        self.assertEqual(1, self.outcomes()["secondary"]["never_started"])
        self.assertEqual(["primary", "secondary"], [row["alias"] for row in self.overview()["outcomes"]])

    def test_untracked_admission_is_not_counted_as_a_child_outcome(self):
        self.store.commit_bound_start(self.proposal("primary"), _ATTEMPT_C, _BINDING_A, track_outcome=False)
        self.assertNotIn("outcomes", self.overview())
        self.assertTrue(self.store.commit_bound_start(self.proposal("primary"), _ATTEMPT_A, _BINDING_A,
                                                      track_outcome=True).newly_recorded)
        self.assertEqual(1, self.outcomes()["primary"]["tracked"])
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_ATTEMPT_C, "completed")
        self.assertEqual(1, self.outcomes()["primary"]["pending"])

    def test_removed_alias_keeps_its_retained_outcome_evidence(self):
        self.store.commit_bound_start(self.proposal("primary"), _ATTEMPT_A, _BINDING_A, track_outcome=True)
        self.store.record_bound_child_outcome(_ATTEMPT_A, "failed")
        revision, policy = self.store.get_policy()
        policy["aliases"].pop("primary")
        self.store.save_policy(revision, policy, identify=identify)
        row = self.outcomes()["primary"]
        self.assertEqual(1, row["tracked"])
        self.assertEqual(1, row["failed"])
        self.assertNotIn("primary", self.overview()["policy"]["aliases"])


if __name__ == "__main__":
    unittest.main()
