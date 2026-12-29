"""Version 2 admits only proven routes and never attributes literal v1 history."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from engine.policy import MAX_WINDOW, PolicyError
from engine.state import Refused, State


NAMED = {name: {"status": "named", "selector": name}
         for name in ("custom:kimi", "custom:kimi-coding")}
BUILT_IN = {name: {"status": "built_in", "selector": "zai"} for name in ("Z-AI", "zai")}


def policy(*routes):
    aliases = {f"route-{i}": {"provider": provider, "model": model, "request_limit": 1, "window_seconds": 60}
               for i, (provider, model) in enumerate(routes)}
    return {"enabled": True, "aliases": aliases, "roles": {"scout": list(aliases)}}


class ClassifiedAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.now = 10_000_000
        self.store = State(self.path, clock=lambda: self.now)

    def admit(self, identify=NAMED.get, **task):
        return self.store.admit({"goal": "Return the test fixture", **task}, identify=identify)

    def db(self, query):
        with closing(sqlite3.connect(self.path)) as conn:
            return conn.execute(query).fetchall()

    def seed_classified(self, rows, *, damaged=False):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            if damaged:
                conn.execute("PRAGMA ignore_check_constraints=ON")
            conn.executemany("INSERT INTO admission_usage VALUES(?,?,?,?,?)", rows)

    def test_two_named_providers_admit_independently_and_keep_the_original_route(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact"), ("custom:kimi-coding", "Exact")), identify=NAMED.get)
        self.assertEqual("custom:kimi", self.admit()["provider"])
        selected = self.admit()
        self.assertEqual(("custom:kimi-coding", "Exact"), (selected["provider"], selected["model"]))
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.admit()
        self.assertEqual([1, 1], [row["used"] for row in self.store.overview(identify=NAMED.get)["active"]])
        self.assertEqual([], self.db("SELECT * FROM usage"))

    def test_a_bare_shadow_and_no_match_are_not_evidence_of_ownership(self):
        self.store.save_policy(0, policy(("kimi", "Exact")))
        self.store.upgrade_admission_storage()
        cases = [
            {"status": "named", "selector": "custom:kimi"}, {"status": "not_named"},
            {"status": "built_in", "selector": "https://fixture.invalid"},
            {"status": "built_in", "selector": "kimi", "other": "unexpected"}, None,
        ]
        for response in cases:
            with self.subTest(response=response), self.assertRaisesRegex(Refused, "provider_identity_unverified"):
                self.admit(lambda _: response)
        self.assertEqual([], self.db("SELECT * FROM admission_usage"))
        self.assertIsNone(self.store.overview(identify=lambda _: {"status": "not_named"})["active"][0]["used"])

    def test_proven_builtin_aliases_share_the_budget_and_cannot_conflict(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("Z-AI", "Exact")), identify=BUILT_IN.get)
        self.assertEqual("Z-AI", self.admit(BUILT_IN.get)["provider"])
        self.store.save_policy(1, policy(("zai", "Exact")), identify=BUILT_IN.get)
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.admit(BUILT_IN.get)
        with self.assertRaisesRegex(PolicyError, "same provider and model"):
            self.store.save_policy(2, policy(("Z-AI", "Exact"), ("zai", "Exact")), identify=BUILT_IN.get)
        self.assertEqual(2, self.store.get_policy()[0])
        self.assertEqual([("builtin:zai", "Z-AI", "Exact", 1)],
                         self.db("SELECT identity,provider,model,count FROM admission_usage"))

    def test_literal_history_quarantines_only_its_exact_model_through_the_maximum_window(self):
        self.store.save_policy(0, policy(("kimi", "Exact")))
        self.store.admit({"goal": "A v1 admission with no proof of provider ownership"})
        self.store.upgrade_admission_storage()
        upgraded = policy(("custom:kimi", "Exact"), ("custom:kimi-coding", "exact"))
        upgraded["aliases"]["route-0"]["request_limit"] = 0
        self.store.save_policy(1, upgraded, identify=NAMED.get)
        self.now += MAX_WINDOW - 1
        with self.assertRaisesRegex(Refused, "legacy_usage_unverified"):
            self.admit(alias="route-0")
        self.assertEqual("exact", self.admit(alias="route-1")["model"])
        self.assertIsNone(self.store.overview(identify=NAMED.get)["active"][0]["used"])
        self.now += 1
        self.assertEqual("Exact", self.admit(alias="route-0")["model"])
        self.assertEqual([("kimi", "Exact", 1)], self.db("SELECT provider,model,count FROM usage"))

    def test_verified_admission_requires_explicit_cutover(self):
        self.store.save_policy(0, policy(("custom:kimi", "Exact")))
        with self.assertRaisesRegex(Refused, "storage cutover"):
            self.admit()
        self.assertEqual([(1,)], self.db("PRAGMA user_version"))
        self.assertEqual([], self.db("SELECT * FROM usage"))

    def test_enabled_v2_policy_save_requires_all_active_route_owners(self):
        self.store.upgrade_admission_storage()
        active = policy(("custom:kimi", "Exact"), ("custom:kimi-coding", "Exact"))
        for identify in (None, {"custom:kimi": NAMED["custom:kimi"]}.get):
            with self.subTest(identify=identify), self.assertRaisesRegex(PolicyError, "provider identity"):
                self.store.save_policy(0, active, identify=identify)
            self.assertEqual(0, self.store.get_policy()[0])
        self.assertEqual([], self.db("SELECT kind FROM events"))
        self.assertEqual(1, self.store.save_policy(0, active, identify=NAMED.get)[0])
        self.assertEqual(2, self.store.save_policy(1, {**active, "enabled": False})[0])

    def test_cutover_refuses_malformed_literal_history_without_changing_v1(self):
        revision, saved = self.store.save_policy(0, policy(("custom:kimi", "Exact")))
        for at, count in ((1.5, 1), ("not-a-time", 1), (self.now, 0), (self.now, 1.5)):
            with self.subTest(at=at, count=count):
                with closing(sqlite3.connect(self.path)) as conn, conn:
                    conn.execute("DELETE FROM usage")
                    conn.execute("INSERT INTO usage VALUES('legacy', 'Exact', ?, ?)", (at, count))
                with self.assertRaisesRegex(Refused, "Stored legacy admission history is invalid"):
                    self.store.upgrade_admission_storage()
                self.assertEqual([(1,)], self.db("PRAGMA user_version"))
                self.assertEqual([], self.db("SELECT name FROM sqlite_master WHERE name='admission_usage'"))
                self.assertEqual([(at, count)], self.db("SELECT at,count FROM usage"))
                self.assertEqual((revision, saved), self.store.get_policy())

    def test_classified_ledger_rejects_invalid_timestamp_at_write(self):
        self.store.upgrade_admission_storage()
        for at in (-1, 1.5, "not-a-time"):
            with self.subTest(at=at), self.assertRaises(sqlite3.IntegrityError):
                self.seed_classified([("custom:kimi", "custom:kimi", "Exact", at, 1)])
        self.assertEqual([], self.db("SELECT * FROM admission_usage"))

    def test_damaged_timestamp_cannot_hide_from_admission_or_usage_readback(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact"), ("custom:kimi-coding", "Exact")), identify=NAMED.get)
        damaged = ("custom:kimi", "custom:kimi", "Exact", 1.5, 1)
        self.seed_classified([damaged], damaged=True)
        with self.assertRaisesRegex(Refused, "Stored classified admission history is invalid"):
            self.admit()
        with self.assertRaisesRegex(Refused, "Stored classified admission history is invalid"):
            self.store.overview(identify=NAMED.get)
        self.assertEqual([damaged], self.db("SELECT * FROM admission_usage"))
        self.assertEqual([("policy_saved",)], self.db("SELECT kind FROM events"))
        self.assertEqual(2, self.store.save_policy(1, {"enabled": False})[0])

    def test_corrupt_legacy_timestamp_after_cutover_does_not_look_expired(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact")), identify=NAMED.get)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO usage VALUES('legacy', 'Exact', 1.5, 1)")
        with self.assertRaisesRegex(Refused, "Stored legacy admission history is invalid"):
            self.admit()
        self.assertEqual([], self.db("SELECT * FROM admission_usage"))

    def test_overflow_refuses_without_debit_and_policy_remains_readable(self):
        self.store.upgrade_admission_storage()
        revision, saved = self.store.save_policy(0, policy(("custom:kimi", "Exact")), identify=NAMED.get)
        self.seed_classified([("custom:kimi", "custom:kimi", "Exact", self.now - 2, 2**63 - 1),
                              ("custom:kimi", "custom:kimi", "Exact", self.now - 1, 1)])
        with self.assertRaisesRegex(Refused, "Stored admission total is unavailable"):
            self.admit()
        with self.assertRaisesRegex(Refused, "Stored admission total is unavailable"):
            self.store.overview(identify=NAMED.get)
        self.assertEqual([(2**63 - 1,), (1,)], self.db("SELECT count FROM admission_usage ORDER BY at"))
        self.assertEqual([("policy_saved",)], self.db("SELECT kind FROM events"))
        self.assertEqual((revision, saved), self.store.get_policy())

    def test_clock_rollback_keeps_the_existing_charge_even_far_in_the_future(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact")), identify=NAMED.get)
        self.admit()
        at = self.now
        self.now -= MAX_WINDOW + 1
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.admit()
        self.assertEqual([(at, 1)], self.db("SELECT at,count FROM admission_usage"))

    def test_admission_counter_rolls_back_with_audit_failure(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact")), identify=NAMED.get)
        with patch.object(State, "_event", side_effect=sqlite3.OperationalError("injected audit failure")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "injected audit failure"):
                self.admit()
        self.assertEqual([], self.db("SELECT * FROM admission_usage"))
        self.admit()
        self.assertEqual([(1,)], self.db("SELECT count FROM admission_usage"))

    def test_two_writers_cannot_admit_the_last_slot_twice(self):
        self.store.upgrade_admission_storage()
        self.store.save_policy(0, policy(("custom:kimi", "Exact")), identify=NAMED.get)

        def send():
            try:
                self.admit()
            except Refused as exc:
                self.assertIn("admission_limit", str(exc))
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            writers = [pool.submit(send) for _ in range(2)]
            self.assertCountEqual([True, False], [job.result(timeout=5) for job in writers])
        self.assertEqual([(1,)], self.db("SELECT count FROM admission_usage"))
