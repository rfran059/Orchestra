"""Provider guard settings are revisioned policy; observed health is not."""
from contextlib import closing
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from engine.policy import PolicyError, parse_policy
from engine.state import Brief, Conflict, Refused, State

_HERMES_INSTALLED = importlib.util.find_spec("agent") is not None


class ProviderGuardPolicyTests(unittest.TestCase):
    @unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
    def test_legacy_worker_counting_host_does_not_advertise_model_capacity(self):
        from engine import host

        module_name = "agent.subagents.bound_start"
        worker_counting_host = ModuleType(module_name)
        worker_counting_host.PROVIDER_GUARD_V1 = True
        with patch.dict(sys.modules, {module_name: worker_counting_host}), patch.object(
                host, "_bound_start_enabled", return_value=True):
            self.assertFalse(host.provider_guard_supported())
            worker_counting_host.PROVIDER_GUARD_DISTINCT_MODELS_V1 = True
            self.assertTrue(host.provider_guard_supported())

    @unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
    def test_residency_classification_is_host_proof_not_selector(self):
        from engine.host import DelegationRouteError, OrchestraProvider

        resident = "orchestra-basalt-residency-v1"
        generic = "orchestra-resident-engine-generic-v1"
        guard = "orchestra-provider-guard-distinct-models-v1"
        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3", provider_guard=True)
            store.upgrade_admission_storage()
            store.upgrade_bound_start_storage()
            store.upgrade_bound_outcome_storage()
            session = "provider-guard-fixture"
            store.session_controls.set(session, "orchestration", True)
            store.session_controls.set(session, "routing", True)
            scope = {"_orchestra_session_id": session}
            backend = OrchestraProvider(store)
            selectors = {"renamed": "custom:renamed-engine", "legacy": "custom:basalt"}

            def identify(selector):
                return {"status": "named", "selector": selector} if selector in selectors.values() else None

            store.save_policy(0, {"enabled": True, "aliases": {
                key: {"provider": selector, "model": "Exact"} for key, selector in selectors.items()
            }, "provider_guard": {"provider": selectors["renamed"], "limit_enabled": True}}, identify=identify)
            cases = (
                ("legacy", [], False), ("legacy", [generic], True),
                ("legacy", [resident, generic], False), ("legacy", ["unknown-proof"], False),
                ("renamed", [resident], False), ("renamed", [guard, resident], False),
                ("renamed", [resident, "orchestra-provider-guard-v1"], False),
                ("renamed", [resident, guard], True),
            )
            for index, (alias, proofs, succeeds) in enumerate(cases, 1):
                with self.subTest(alias=alias, proofs=proofs):
                    proposal = backend.propose_bound_start(
                        {**scope, "goal": "Run the exact configured model", "alias": alias}, identify)
                    commit_document = {**proposal, **scope}
                    attestation = [selectors[alias], "Exact", "chat_completions"]
                    attempt = f"{index:032x}"
                    if succeeds:
                        receipt = backend.commit_bound_start_observed_v1(commit_document, attempt, attestation + proofs)
                        self.assertTrue(receipt["newly_recorded"])
                        self.assertIsNotNone(backend.read_bound_start_receipt(proposal, attempt, attestation))
                    else:
                        with self.assertRaises(DelegationRouteError):
                            backend.commit_bound_start_observed_v1(commit_document, attempt, attestation + proofs)
                        self.assertIsNone(backend.read_bound_start_receipt(proposal, attempt, attestation))

    def test_legacy_policy_does_not_gain_a_guard(self):
        old = parse_policy({"aliases": {"local": {"provider": "custom:basalt", "model": "Qwen4"}}})
        self.assertNotIn("provider_guard", old)
        self.assertEqual(old, parse_policy(old))

    def test_default_limit_and_independent_switches_round_trip(self):
        for check_availability, limit_enabled in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(check_availability=check_availability, limit_enabled=limit_enabled):
                guard = {"provider": "custom:renamed-engine", "check_availability": check_availability,
                         "limit_enabled": limit_enabled}
                normalized = parse_policy({"provider_guard": guard})
                self.assertEqual({**guard, "limit": 1}, normalized["provider_guard"])
                self.assertEqual(normalized, parse_policy(normalized))
                raised = parse_policy({"provider_guard": {**guard, "limit": 3}})
                self.assertEqual({**guard, "limit": 3}, raised["provider_guard"])

    def test_rejects_invalid_control_values_and_live_status(self):
        guard = {"provider": "custom:renamed-engine", "check_availability": True, "limit_enabled": True}
        for patch in ({"provider": ""}, {"provider": "http://127.0.0.1:8080/v1"}, {"check_availability": 1},
                      {"limit_enabled": "true"}, {"limit": 0}, {"limit": -1}, {"limit": 1.5},
                      {"limit": True}, {"limit": "2"}, {"limit": 1_000_001}, {"status": "offline"}):
            with self.subTest(patch=patch), self.assertRaises(PolicyError):
                parse_policy({"provider_guard": {**guard, **patch}})

    def test_enabled_controls_cannot_be_saved_without_a_host_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3")
            before = store.read_policy_snapshot()
            for checks, cap in ((True, False), (False, True)):
                raw = {"provider_guard": {"provider": "custom:fixture", "check_availability": checks,
                                          "limit_enabled": cap, "limit": 1}}
                with self.subTest(checks=checks, cap=cap), self.assertRaisesRegex(PolicyError, "requires a Hermes host"):
                    store.save_policy(0, raw)
                self.assertEqual(before, store.read_policy_snapshot())

    def test_restored_guarded_policy_cannot_debit_without_host_support(self):
        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3")
            provider = "custom:fixture"

            def identify(selector):
                return {"status": "named", "selector": selector}

            guarded = {"goal": "Check the configured provider", "alias": "local"}
            unrelated = {**guarded, "alias": "other"}
            store.upgrade_admission_storage()
            revision, policy = store.save_policy(0, {"enabled": True, "aliases": {
                "local": {"provider": provider, "model": "Exact"},
                "other": {"provider": "custom:other", "model": "Exact"},
            }}, identify=identify)
            earlier = store.propose_bound_start(guarded, identify=identify)
            guarded_policy = parse_policy({**policy, "provider_guard": {
                "provider": provider, "check_availability": True, "limit_enabled": False,
            }})
            # Represent a database produced by a guard-capable host, independent of the
            # unsupported host's policy writer. The existing alias table stays intact.
            with closing(sqlite3.connect(store.path)) as db, db:
                db.execute("UPDATE policy SET body=? WHERE id=1", (json.dumps(guarded_policy),))

            for label, launch in (("prebind", lambda: store.admit(guarded, identify=identify)),
                                  ("proposal", lambda: store.propose_bound_start(guarded, identify=identify))):
                with self.subTest(label=label), self.assertRaisesRegex(Refused, "provider guard"):
                    launch()
            store.upgrade_bound_start_storage()
            with self.assertRaisesRegex(Refused, "provider guard"):
                store.commit_bound_start(earlier, "1" * 32, (provider, "Exact", "chat_completions"))
            with closing(sqlite3.connect(store.path)) as db:
                self.assertEqual([], db.execute("SELECT * FROM admission_usage").fetchall())
                self.assertEqual([], db.execute("SELECT * FROM bound_start_receipts").fetchall())
            self.assertEqual((revision, guarded_policy), store.read_policy_snapshot())
            self.assertEqual("other", store.propose_bound_start(unrelated, identify=identify).alias)

    def test_supported_guard_requires_a_current_matching_proposal_and_launch_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3", provider_guard=True)
            provider = "custom:fixture"
            entry = {"provider": provider, "model": "Exact"}
            task = {"goal": "Count the configured provider's worker", "alias": "local"}

            def identify(selector):
                return {"status": "named", "selector": provider} if selector == provider else None

            raw = {"enabled": True, "aliases": {"local": entry}, "provider_guard": {
                "provider": provider, "check_availability": True, "limit_enabled": True}}
            store.upgrade_admission_storage()
            with self.assertRaisesRegex(PolicyError, "bound-start storage"):
                store.save_policy(0, raw, identify=identify)
            store.upgrade_bound_start_storage()
            for unknown in ("custom:unknown", "CUSTOM:FIXTURE", "fixture"):
                with self.subTest(provider=unknown), self.assertRaisesRegex(PolicyError, "canonical named provider"):
                    store.save_policy(0, {**raw, "provider_guard": {**raw["provider_guard"], "provider": unknown}},
                                      identify=identify)
            revision, policy = store.save_policy(0, raw, identify=identify)
            self.assertEqual(entry["model"], policy["aliases"]["local"]["model"])
            first = store.propose_bound_start(task, identify=identify)
            self.assertTrue(first.provider_guard.check_availability)
            self.assertEqual(1, first.provider_guard.limit)
            binding = (provider, "Exact", "chat_completions")
            with self.assertRaisesRegex(Refused, "provider guard"):
                store.commit_bound_start(first, "1" * 32, binding)
            with self.assertRaisesRegex(Refused, "provider guard"):
                store.commit_bound_start(replace(first, provider_guard=None), "1" * 32, binding,
                                         provider_guard_verified=True)
            with self.assertRaisesRegex(Refused, "provider guard"):
                store.commit_bound_start(replace(first, provider_guard=replace(first.provider_guard, limit=3)),
                                         "1" * 32, binding, provider_guard_verified=True)
            store.save_policy(revision, {**policy, "provider_guard": {**policy["provider_guard"], "limit": 3}},
                              identify=identify)
            with self.assertRaises(Conflict):
                store.commit_bound_start(first, "1" * 32, binding, provider_guard_verified=True)
            with closing(sqlite3.connect(store.path)) as db:
                self.assertEqual([], db.execute("SELECT * FROM admission_usage").fetchall())
                self.assertEqual([], db.execute("SELECT * FROM bound_start_receipts").fetchall())
            fresh = store.propose_bound_start(task, identify=identify)
            self.assertEqual(3, fresh.provider_guard.limit)
            self.assertTrue(store.commit_bound_start(fresh, "1" * 32, binding,
                                                     provider_guard_verified=True).newly_recorded)
            self.assertFalse(store.commit_bound_start(fresh, "1" * 32, binding,
                                                      provider_guard_verified=True).newly_recorded)

    def test_guard_only_save_audits_bounded_change_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3", provider_guard=True)
            provider = "custom:fixture"

            def identify(selector):
                return {"status": "named", "selector": selector} if selector == provider else None

            store.upgrade_admission_storage()
            store.upgrade_bound_start_storage()
            revision, policy = store.save_policy(0, {"enabled": True, "aliases": {
                "local": {"provider": provider, "model": "Exact"},
            }}, identify=identify)
            revision, saved = store.save_policy(revision, {**policy, "provider_guard": {
                "provider": provider, "check_availability": True, "limit_enabled": True, "limit": 2,
            }}, identify=identify)
            event = store.overview(identify=identify)["events"][0]
            self.assertEqual(("policy_saved", revision), (event["kind"], event["detail"]["revision"]))
            self.assertEqual({"provider_guard": {
                "provider_changed": True, "check_availability": [False, True],
                "limit_enabled": [False, True], "limit": [1, 2],
            }}, event["detail"]["changes"])
            self.assertNotIn(provider, repr(event["detail"]))

            revision, saved = store.save_policy(revision, {**saved, "provider_guard": {
                **saved["provider_guard"], "limit": 3,
            }}, identify=identify)
            event = store.overview(identify=identify)["events"][0]
            self.assertEqual({"provider_guard": {"limit": [2, 3]}}, event["detail"]["changes"])

    def test_legacy_route_records_capability_refusal_without_debit(self):
        provider = "custom:fixture"
        raw = {"enabled": True, "aliases": {"local": {"provider": provider, "model": "Exact"}}}
        guarded = parse_policy({**raw, "provider_guard": {
            "provider": provider, "check_availability": True,
        }})

        def identify(selector):
            return {"status": "named", "selector": selector} if selector == provider else None

        for version in (1, 2):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                store = State(Path(directory) / "state.sqlite3")
                if version == 2:
                    store.upgrade_admission_storage()
                store.save_policy(0, raw, identify=identify)
                with closing(sqlite3.connect(store.path)) as db, db:
                    db.execute("UPDATE policy SET body=? WHERE id=1", (json.dumps(guarded),))
                with self.assertRaisesRegex(Refused, "provider guard"):
                    store.admit({"goal": "Check", "alias": "local"},
                                identify=identify if version == 2 else None)
                refused, _ = store.route_activity(kind="route_refused")
                self.assertEqual(1, len(refused))
                self.assertEqual({
                    "role": "model", "revision": 1, "reason": "provider_guard_unsupported",
                    "skipped": [{"alias": "local", "reason": "provider_guard_unsupported"}],
                }, refused[0]["detail"])
                self.assertEqual([], store.route_activity(kind="route_admitted")[0])
                with closing(sqlite3.connect(store.path)) as db:
                    self.assertEqual([], db.execute("SELECT * FROM usage").fetchall())
                    if version == 2:
                        self.assertEqual([], db.execute("SELECT * FROM admission_usage").fetchall())

    def test_bound_route_capability_refusals_are_audited_without_receipt_debit_or_simulation(self):
        provider = "custom:fixture"
        raw = {"enabled": True, "roles": {"scout": ["local"]}, "aliases": {
            "local": {"provider": provider, "model": "Exact"},
        }, "provider_guard": {"provider": provider, "check_availability": True}}
        task = {"goal": "Check the configured provider", "agent_role": "scout", "alias": "local"}

        def identify(selector):
            return {"status": "named", "selector": selector} if selector == provider else None

        with tempfile.TemporaryDirectory() as directory:
            store = State(Path(directory) / "state.sqlite3", provider_guard=True)
            store.upgrade_admission_storage()
            store.upgrade_bound_start_storage()
            revision, policy = store.save_policy(0, raw, identify=identify)
            proposal = store.propose_bound_start(task, identify=identify)
            downgraded = State(Path(directory) / "state.sqlite3", provider_guard=False)
            saved_events = downgraded.overview(identify=identify)["events"]

            downgraded.preview_route(Brief.parse_scenario({"alias": "local", "brief_bytes": 8}),
                                     identify=identify)
            batch = downgraded.preview_route_batch(
                [{"alias": "local", "brief_bytes": 8}], revision=revision, identify=identify)
            self.assertEqual("local", batch["rows"][0]["current"]["selected"]["alias"])
            self.assertEqual(saved_events, downgraded.overview(identify=identify)["events"])

            with self.assertRaisesRegex(Refused, "provider guard"):
                downgraded.propose_bound_start(task, identify=identify)
            self.assertEqual(saved_events, downgraded.overview(identify=identify)["events"])

            with self.assertRaisesRegex(Refused, "provider guard"):
                downgraded.propose_bound_start(task, identify=identify, audit_refusal=True)
            refused, _ = downgraded.route_activity(kind="route_refused")
            self.assertEqual([{
                "role": "scout", "revision": revision, "reason": "provider_guard_unsupported",
                "skipped": [{"alias": "local", "reason": "provider_guard_unsupported"}],
            }], [row["detail"] for row in refused])

            attempt = "1" * 32
            binding = (provider, "Exact", "chat_completions")
            with self.assertRaisesRegex(Refused, "provider guard"):
                downgraded.commit_bound_start(proposal, attempt, binding, provider_guard_verified=True)
            refused, _ = downgraded.route_activity(kind="route_refused")
            self.assertEqual(2, len(refused))
            self.assertEqual({
                "role": "scout", "revision": revision, "reason": "provider_guard_unsupported",
                "skipped": [{"alias": "local", "reason": "provider_guard_unsupported"}],
            }, refused[0]["detail"])
            self.assertEqual([], downgraded.route_activity(kind="route_admitted")[0])
            self.assertEqual(2, len(downgraded.route_activity(role="scout", alias="local")[0]))
            with closing(sqlite3.connect(store.path)) as db:
                self.assertEqual([], db.execute("SELECT * FROM admission_usage").fetchall())
                self.assertEqual([], db.execute("SELECT * FROM bound_start_receipts").fetchall())
                self.assertEqual([(revision, policy)],
                                 [(row[0], json.loads(row[1])) for row in
                                  db.execute("SELECT rev, body FROM policy")])
