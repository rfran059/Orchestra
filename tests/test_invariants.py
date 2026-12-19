from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from engine.policy import PolicyError, parse_policy
from engine.state import Refused, State


def policy_for(alias="route", window=60):
    return {"enabled": True, "roles": {"scout": [alias]}, "aliases": {
        alias: {"provider": "custom:fixture", "model": "alpha", "request_limit": 1, "window_seconds": window},
    }}


class AdmissionInvariants(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "orchestra.sqlite3"
        self.time = 1000
        self.store = State(self.path, clock=lambda: self.time)
        self.brief = {"goal": "Read project docs"}

    def test_understated_context_hint_cannot_admit_oversized_brief(self):
        config = policy_for("tiny")
        config["aliases"]["tiny"]["context_tokens"] = 1024
        self.store.save_policy(0, config)
        with self.assertRaises(Refused):
            self.store.admit({"goal": "x" * 5000})
        self.assertEqual(0, self.store.overview()["active"][0]["used"])

    def test_context_estimate_includes_prompt_overhead(self):
        config = policy_for("tiny")
        config["aliases"]["tiny"]["context_tokens"] = 1024
        self.store.save_policy(0, config)
        with self.assertRaises(Refused):
            self.store.admit({"goal": "x" * 513})
        self.assertEqual(0, self.store.overview()["active"][0]["used"])
        self.assertEqual("tiny", self.store.admit({"goal": "x" * 512})["alias"])

    def test_context_window_parity_accepts_ten_million_tokens(self):
        config = policy_for("large")
        config["aliases"]["large"]["context_tokens"] = 10_000_000
        config["aliases"]["large"]["reasoning_effort"] = "ultra"
        self.store.save_policy(0, config)
        self.assertEqual("large", self.store.admit({"goal": "Read project docs"})["alias"])
        with self.assertRaises(PolicyError):
            self.store.save_policy(1, {**config, "aliases": {
                **config["aliases"], "large": {**config["aliases"]["large"], "context_tokens": 10_000_001},
            }})

    def test_window_cutover_uses_current_policy_and_renaming_keeps_history(self):
        self.store.save_policy(0, policy_for())
        self.store.admit(self.brief)
        self.time = 1059
        self.store.save_policy(1, policy_for("renamed"))
        with self.assertRaises(Refused):
            self.store.admit(self.brief)
        self.time = 1060
        self.assertEqual("renamed", self.store.admit(self.brief)["alias"])

    def test_counter_has_conservative_behavior_if_clock_moves_backwards(self):
        self.store.save_policy(0, policy_for())
        self.store.admit(self.brief)
        self.time = 800
        with self.assertRaises(Refused):
            self.store.admit(self.brief)

    def test_too_small_context_does_not_charge(self):
        self.store.save_policy(0, policy_for())
        with self.assertRaises(Refused):
            self.store.admit({**self.brief, "min_context_tokens": 50_000})
        self.assertEqual(0, self.store.overview()["active"][0]["used"])

    def test_newer_schema_is_not_overwritten(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA user_version=999")
        with self.assertRaises(Refused):
            self.store.admit(self.brief)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(999, conn.execute("PRAGMA user_version").fetchone()[0])

    def test_duplicate_route_identity_cannot_reset_cap(self):
        config = policy_for()
        config["aliases"]["copy"] = {"provider": "CUSTOM:fixture", "model": "alpha"}
        with self.assertRaises(PolicyError):
            parse_policy(config)
