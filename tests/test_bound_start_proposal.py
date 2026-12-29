"""The offline proposal stage selects candidates without spending a start."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from engine.policy import PolicyError
from engine.state import AdmissionLimitRefused, Refused, State


TASK = {"goal": "private fixture prompt", "context": "private fixture context"}
NAMED = {"status": "named", "selector": "custom:alpha"}


class BoundStartProposalTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.state = State(self.path, clock=lambda: 10_000_000)

    def policy(self, provider="custom:alpha"):
        return {
            "enabled": True,
            "roles": {"scout": ["primary"]},
            "aliases": {"primary": {
                "provider": provider, "model": "Exact-Model", "request_limit": 1,
                "window_seconds": 60, "reasoning_effort": "high",
            }},
        }

    def lookup(self, selector):
        return NAMED if selector == "custom:alpha" else None

    def test_proposal_pins_one_candidate_and_does_not_debit_or_write_audit(self):
        self.state.upgrade_admission_storage()
        self.state.save_policy(0, self.policy(), identify=self.lookup)
        before = self.state.overview(identify=self.lookup)

        proposal = self.state.propose_bound_start(TASK, identify=self.lookup)
        self.assertEqual((1, "scout", "primary", "custom:alpha", "Exact-Model", "high"),
                         (proposal.revision, proposal.role, proposal.alias, proposal.selector,
                          proposal.model, proposal.reasoning_effort))
        self.assertNotIn("private fixture", repr(proposal))
        self.assertEqual(proposal, self.state.propose_bound_start(TASK, identify=self.lookup))
        self.assertEqual(before, self.state.overview(identify=self.lookup))

    def test_existing_rolling_count_rules_apply_without_changing_the_count(self):
        self.state.upgrade_admission_storage()
        self.state.save_policy(0, self.policy(), identify=self.lookup)
        self.state.admit(TASK, identify=self.lookup)
        before = self.state.overview(identify=self.lookup)
        self.assertEqual(1, before["active"][0]["used"])

        with self.assertRaisesRegex(AdmissionLimitRefused, "admission_limit"):
            self.state.propose_bound_start(TASK, identify=self.lookup)
        self.assertEqual(before, self.state.overview(identify=self.lookup))

    def test_parallel_slots_are_not_a_batch_position_or_rolling_admission_limit(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        policy = self.policy()
        entry = policy["aliases"]["primary"]
        del entry["request_limit"], entry["window_seconds"]
        entry["parallel"] = 1
        self.state.save_policy(0, policy, identify=self.lookup)

        # All three successive starts occur at exactly the same wall time. The
        # host's live slot (not this persistent admission history) limits overlap.
        for i in range(3):
            proposal = self.state.propose_bound_start({**TASK, "index": 7}, identify=self.lookup)
            receipt = self.state.commit_bound_start(
                proposal, f"{i:032x}", ("custom:alpha", "Exact-Model", "chat_completions"),
            )
            self.assertTrue(receipt.newly_recorded)
        recent, _ = self.state.route_activity(kind="route_admitted")
        self.assertEqual(3, len(recent))

    def test_migration_preserves_saved_parallel_value_without_reusing_old_quota(self):
        from engine import policy as policy_schema

        self.state.upgrade_admission_storage()
        before_revision, old_policy = self.state.save_policy(0, self.policy(), identify=self.lookup)
        self.state.admit(TASK, identify=self.lookup)  # The old daily/rolling quota is now full.
        self.state.upgrade_bound_start_storage()
        old_events, _ = self.state.route_activity(kind="route_admitted")

        new_revision, migrated = self.state.save_policy(
            before_revision, policy_schema.with_parallel_slots(old_policy), identify=self.lookup,
        )
        self.assertEqual(1, migrated["aliases"]["primary"]["parallel"])
        self.assertEqual(0, migrated["aliases"]["primary"]["request_limit"])
        self.assertEqual("primary", self.state.propose_bound_start(TASK, identify=self.lookup).alias)
        self.assertEqual(old_events, self.state.route_activity(kind="route_admitted")[0])
        self.assertEqual((new_revision, migrated), self.state.save_policy(
            new_revision, policy_schema.with_parallel_slots(migrated), identify=self.lookup,
        ))

    def test_guarded_host_uses_saved_parallel_values_before_any_policy_write(self):
        self.state.upgrade_admission_storage()
        revision, _ = self.state.save_policy(0, self.policy(), identify=self.lookup)
        self.state.admit(TASK, identify=self.lookup)
        self.state.upgrade_bound_start_storage()
        before = self.path.read_bytes()

        guarded = State(self.path, clock=lambda: 10_000_000, parallel_slots=True)
        proposal = guarded.propose_bound_start({**TASK, "index": 9}, identify=self.lookup)
        self.assertEqual((revision, 1), (proposal.revision, proposal.parallel))
        self.assertEqual(1, guarded.read_policy_snapshot()[1]["aliases"]["primary"]["parallel"])
        self.assertEqual(before, self.path.read_bytes())

        # A widened grant is rejected before a debit; only the stored limit is valid.
        from dataclasses import replace
        binding = ("custom:alpha", "Exact-Model", "chat_completions")
        with self.assertRaisesRegex(Refused, "no longer eligible"):
            guarded.commit_bound_start(replace(proposal, parallel=2), "1" * 32, binding)
        recent, _ = guarded.route_activity(kind="route_admitted")
        self.assertEqual(1, len(recent))
        self.assertTrue(guarded.commit_bound_start(proposal, "2" * 32, binding).newly_recorded)

    def test_stale_confirmed_pin_is_audited_before_any_identity_lookup_or_debit(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        self.state.save_policy(0, self.policy(), identify=self.lookup)
        pin = {"revision": 1, "provider": "custom:alpha", "model": "Exact-Model", "reasoning_effort": "high"}
        task = {**TASK, "agent_role": "scout", "alias": "primary", "route_pin": pin}
        self.assertEqual(1, self.state.propose_bound_start(task, identify=self.lookup).revision)
        self.state.save_policy(1, {**self.policy(), "max_parallel": 12}, identify=self.lookup)
        with self.assertRaisesRegex(Refused, "route_pin_stale"):
            self.state.propose_bound_start(task, identify=lambda _: self.fail("lookup on stale pin"), audit_refusal=True)
        events, _ = self.state.route_activity(kind="route_refused")
        self.assertEqual("route_pin_stale", events[0]["detail"]["reason"])
        self.assertEqual(0, self.state.overview(identify=self.lookup)["active"][0]["used"])

    def test_mixed_skip_reasons_do_not_claim_the_entire_chain_is_capped(self):
        self.state.upgrade_admission_storage()
        policy = self.policy()
        policy["roles"]["scout"].append("off")
        policy["aliases"]["off"] = {"provider": "custom:beta", "model": "Other", "enabled": False}
        self.state.save_policy(0, policy, identify=self.lookup)
        self.state.admit(TASK, identify=self.lookup)
        before = self.state.overview(identify=self.lookup)

        with self.assertRaisesRegex(Refused, "primary: admission_limit, off: inactive") as caught:
            self.state.propose_bound_start(TASK, identify=self.lookup)
        self.assertNotIsInstance(caught.exception, AdmissionLimitRefused)
        self.assertEqual(before, self.state.overview(identify=self.lookup))

    def test_audited_refusal_uses_one_database_connection_without_locking_identity_lookup(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        self.state.save_policy(0, self.policy(), identify=self.lookup)
        proposal = self.state.propose_bound_start(TASK, identify=self.lookup)
        self.state.commit_bound_start(proposal, "1" * 32, ("custom:alpha", "Exact-Model", "chat_completions"))
        before = self.state.overview(identify=self.lookup)
        connect = sqlite3.connect

        def identify(selector):
            # This must succeed before the selection connection takes a writer lock.
            with closing(connect(self.path, timeout=0)) as independent:
                independent.execute("BEGIN IMMEDIATE")
                independent.rollback()
            return self.lookup(selector)

        with patch("engine.state.sqlite3.connect", wraps=connect) as observed:
            with self.assertRaises(AdmissionLimitRefused):
                self.state.propose_bound_start(TASK, identify=identify, audit_refusal=True)
        self.assertEqual(1, observed.call_count, "The audit must not reopen a possibly replaced database.")
        after = self.state.overview(identify=self.lookup)
        self.assertEqual(before["active"], after["active"])
        self.assertEqual(before["events"], after["events"][1:])
        self.assertEqual("route_refused", after["events"][0]["kind"])
        self.assertEqual(1, after["events"][0]["detail"]["revision"])

    def test_audited_refusal_fails_closed_when_a_concurrent_writer_invalidates_its_snapshot(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual("wal", conn.execute("PRAGMA journal_mode=WAL").fetchone()[0])
        policy = self.policy()
        self.state.save_policy(0, policy, identify=self.lookup)
        task = {**TASK, "vision_required": True}

        def identify(selector):
            self.state.save_policy(1, {**policy, "max_parallel": 3}, identify=self.lookup)
            return self.lookup(selector)

        with self.assertRaises(sqlite3.OperationalError) as failed:
            self.state.propose_bound_start(task, identify=identify, audit_refusal=True)
        self.assertEqual(sqlite3.SQLITE_BUSY_SNAPSHOT, failed.exception.sqlite_errorcode)
        after = self.state.overview(identify=self.lookup)
        self.assertEqual(2, after["revision"])
        self.assertEqual(0, after["active"][0]["used"])
        self.assertEqual(["policy_saved", "policy_saved"], [event["kind"] for event in after["events"]])

    def test_proposal_requires_classified_storage_without_initializing_or_upgrading_it(self):
        with self.assertRaisesRegex(Refused, "classified admission storage"):
            self.state.propose_bound_start(TASK, identify=self.lookup)
        self.assertFalse(self.path.exists())
        self.state.save_policy(0, self.policy())
        before = self.path.read_bytes()
        with self.assertRaisesRegex(Refused, "classified admission storage"):
            self.state.propose_bound_start(TASK, identify=self.lookup)
        self.assertEqual(before, self.path.read_bytes())

    def test_positive_builtin_proof_cannot_propose_an_unimplemented_binding_type(self):
        def builtin(_):
            return {"status": "built_in", "selector": "anthropic"}

        self.state.upgrade_admission_storage()
        self.state.save_policy(0, self.policy("anthropic"), identify=builtin)
        before = self.state.overview(identify=builtin)
        self.assertEqual(1, before["revision"])
        self.assertEqual(["primary"], [row["alias"] for row in before["active"]])
        with self.assertRaisesRegex(Refused, "provider_identity_unverified"):
            self.state.propose_bound_start(TASK, identify=builtin)
        self.assertEqual(before, self.state.overview(identify=builtin))

    def test_bound_start_store_refuses_active_builtin_or_mixed_case_alias_at_save(self):
        def builtin(_):
            return {"status": "built_in", "selector": "anthropic"}

        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        with self.assertRaisesRegex(PolicyError, "lowercase custom: provider identities"):
            self.state.save_policy(0, self.policy("anthropic"), identify=builtin)
        with self.assertRaisesRegex(PolicyError, "lowercase custom: provider identities"):
            self.state.save_policy(0, self.policy("custom:Mixed"), identify=self.lookup)
        held = self.policy("anthropic")
        held["aliases"]["primary"]["enabled"] = False
        revision, saved = self.state.save_policy(0, held, identify=builtin)
        self.assertEqual((1, "anthropic"), (revision, saved["aliases"]["primary"]["provider"]))
        enabled = self.policy("anthropic")
        with self.assertRaisesRegex(PolicyError, "lowercase custom: provider identities"):
            self.state.save_policy(1, enabled, identify=builtin)
        self.assertEqual(1, self.state.read_policy_snapshot()[0])
        revision, saved = self.state.save_policy(1, {**held, "aliases": {
            "primary": {"provider": "custom:alpha", "model": "Exact-Model", "request_limit": 1,
                        "window_seconds": 60, "reasoning_effort": "high"}}}, identify=self.lookup)
        self.assertEqual(2, revision)
