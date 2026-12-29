"""Only instrumented, retained bound admissions can acquire an outcome."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from engine.state import Refused, State

_ATTEMPT = "a" * 32
_SIBLING = "b" * 32
_SELECTOR = "custom:fixture"
_BINDING = (_SELECTOR, "Exact", "chat_completions")
_SCOPE = {"_orchestra_session_id": "fixture"}


def identify(selector):
    return {"status": "named", "selector": selector} if selector == _SELECTOR else None


class BoundChildOutcomeTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.store = State(path, clock=lambda: 400_000)
        self.store.upgrade_admission_storage()
        self.store.upgrade_bound_start_storage()
        self.store.save_policy(0, {"enabled": True, "roles": {"scout": ["primary"]}, "aliases": {
            "primary": {"provider": _SELECTOR, "model": "Exact", "request_limit": 5},
        }}, identify=identify)
        self.proposal = self.store.propose_bound_start({"goal": "Return the fixture"}, identify=identify)

    def commit(self, attempt, *, track):
        return self.store.commit_bound_start(self.proposal, attempt, _BINDING, track_outcome=track)

    def overview(self):
        return self.store.overview(identify=identify)

    def admissions(self):
        return [row["detail"] for row in self.overview()["events"] if row["kind"] == "route_admitted"]

    def test_only_tracked_sibling_changes_and_no_attempt_ids_are_exported(self):
        self.store.commit_bound_start(self.proposal, _ATTEMPT, _BINDING)
        before = self.overview()
        self.assertTrue(self.store.upgrade_bound_outcome_storage())
        self.assertFalse(self.store.upgrade_bound_outcome_storage())
        self.assertEqual(before, self.overview())
        self.assertFalse(self.commit(_ATTEMPT, track=True).newly_recorded)
        self.assertTrue(self.commit(_SIBLING, track=True).newly_recorded)
        self.assertEqual(["unknown", None], [x.get("child_outcome") for x in self.admissions()])
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_ATTEMPT, "completed")
        self.assertTrue(self.store.record_bound_child_outcome(_SIBLING, "completed"))
        self.assertFalse(self.store.record_bound_child_outcome(_SIBLING, "completed"))
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_SIBLING, "failed")
        self.assertEqual(["completed", None], [x.get("child_outcome") for x in self.admissions()])
        overview = self.overview()
        self.assertEqual(2, overview["active"][0]["used"])
        self.assertNotIn(_SIBLING, repr(overview))
        self.assertFalse(self.store.upgrade_bound_start_storage())

    def test_pruning_expires_the_link_but_never_reopens_the_admission(self):
        self.store.upgrade_bound_outcome_storage()
        self.commit(_ATTEMPT, track=True)
        self.store.record_bound_child_outcome(_ATTEMPT, "never_started")
        with patch("engine.state.MAX_EVENTS", 2):
            self.commit(_SIBLING, track=False)
            revision, policy = self.store.get_policy()
            policy["enabled"] = False
            self.store.save_policy(revision, policy, identify=identify)
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_ATTEMPT, "never_started")
        self.assertIsNotNone(self.store.read_bound_start_receipt(self.proposal, _ATTEMPT, _BINDING))
        self.assertFalse(self.commit(_ATTEMPT, track=True).newly_recorded)
        self.assertEqual([None], [x.get("child_outcome") for x in self.admissions()])
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual([], db.execute("SELECT * FROM bound_child_outcomes").fetchall())

    def test_requires_cutover_and_rejects_uncommitted_or_unrecognized_evidence(self):
        self.assertTrue(self.commit(_SIBLING, track=True).newly_recorded)
        self.assertEqual([None], [detail.get("child_outcome") for detail in self.admissions()])
        self.assertEqual(1, self.overview()["active"][0]["used"])
        self.store.upgrade_bound_outcome_storage()
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_ATTEMPT, "completed")
        self.commit(_ATTEMPT, track=True)
        with self.assertRaises(Refused):
            self.store.record_bound_child_outcome(_ATTEMPT, "parent_timeout")
        self.assertEqual("unknown", self.admissions()[0]["child_outcome"])

    def test_basalt_requires_guarded_host_before_debit(self):
        try:
            from agent.delegation_provider import DelegationRouteError
        except ModuleNotFoundError:
            self.skipTest("Hermes host checkout required")
        from dataclasses import asdict
        from engine.host import OrchestraProvider

        selector = "custom:basalt"
        identify_basalt = lambda name: {"status": "named", "selector": name} if name == selector else None
        path = self.store.path.with_name("basalt.sqlite3")
        store = State(path, clock=lambda: 400_000)
        store.upgrade_admission_storage()
        store.save_policy(0, {"enabled": True, "roles": {"scout": ["local"]}, "aliases": {
            "local": {"provider": selector, "model": "Qwen4", "request_limit": 2},
        }}, identify=identify_basalt)
        provider = OrchestraProvider(store)
        store.session_controls.set("fixture", "orchestration", True)
        store.session_controls.set("fixture", "routing", True)
        task = {**_SCOPE, "goal": "Return the fixture", "alias": "local"}
        with self.assertRaisesRegex(DelegationRouteError, "Basalt.*guard"):
            provider.route_task_with_named_provider_lookup(task, identify_basalt)
        revision, policy = store.get_policy()
        policy["enabled"] = False
        store.save_policy(revision, policy, identify=identify_basalt)
        store.upgrade_bound_start_storage()
        revision, policy = store.get_policy()
        policy["enabled"] = True
        store.save_policy(revision, policy, identify=identify_basalt)
        proposal = provider.propose_bound_start(task, identify_basalt)
        attestation = [selector, "Qwen4", "chat_completions"]
        with self.assertRaisesRegex(DelegationRouteError, "Basalt.*guard"):
            provider.commit_bound_start(proposal, _ATTEMPT, attestation)
        self.assertIsNone(provider.read_bound_start_receipt(proposal, _ATTEMPT, attestation))
        receipt = provider.commit_bound_start({**proposal, **_SCOPE}, _ATTEMPT, [*attestation, "orchestra-basalt-residency-v1"])
        self.assertTrue(receipt["newly_recorded"])
        self.assertFalse(provider.read_bound_start_receipt(proposal, _ATTEMPT, attestation)["newly_recorded"])

    def test_provider_guard_has_separate_attestation_and_no_receipt_on_refusal(self):
        try:
            from agent.delegation_provider import DelegationRouteError
        except ModuleNotFoundError:
            self.skipTest("Hermes host checkout required")
        from engine.host import OrchestraProvider

        for selector in (_SELECTOR, "custom:basalt"):
            with self.subTest(selector=selector):
                store = State(self.store.path.with_stem(selector.split(":")[1]), provider_guard=True)
                lookup = lambda name: {"status": "named", "selector": name} if name == selector else None
                store.upgrade_admission_storage()
                store.upgrade_bound_start_storage()
                store.upgrade_bound_outcome_storage()
                store.save_policy(0, {"enabled": True, "aliases": {"local": {"provider": selector, "model": "Exact"}},
                                      "provider_guard": {"provider": selector, "limit_enabled": True}}, identify=lookup)
                provider = OrchestraProvider(store)
                store.session_controls.set("fixture", "orchestration", True)
                store.session_controls.set("fixture", "routing", True)
                proposal = provider.propose_bound_start({**_SCOPE, "goal": "Return the fixture", "alias": "local"}, lookup)
                self.assertEqual({"check_availability": False, "limit": 1}, proposal["provider_guard"])
                binding = [selector, "Exact", "chat_completions"]
                evidence = binding + (["orchestra-basalt-residency-v1"] if selector == "custom:basalt" else [])
                proof = [*evidence, "orchestra-provider-guard-distinct-models-v1"]
                for payload, invalid in ((proposal, evidence), (proposal, [*evidence, True]),
                                         ({**proposal, "provider_guard": {"check_availability": True, "limit": 1}}, proof),
                                         ({**proposal, "provider_guard": {"check_availability": False, "limit": True}}, proof)):
                    with self.assertRaises(DelegationRouteError):
                        provider.commit_bound_start_observed_v1({**payload, **_SCOPE}, _ATTEMPT, invalid)
                self.assertIsNone(provider.read_bound_start_receipt(proposal, _ATTEMPT, binding))
                self.assertTrue(provider.commit_bound_start_observed_v1({**proposal, **_SCOPE}, _ATTEMPT, proof)["newly_recorded"])
                self.assertFalse(provider.read_bound_start_receipt(proposal, _ATTEMPT, binding)["newly_recorded"])

    def test_host_adapter_negotiates_and_preserves_the_v1_receipt(self):
        try:
            from agent.delegation_provider import DelegationRouteError
        except ModuleNotFoundError:
            self.skipTest("Hermes host checkout required")
        from engine.host import OrchestraProvider

        provider = OrchestraProvider(self.store)
        self.store.session_controls.set("fixture", "orchestration", True)
        self.store.session_controls.set("fixture", "routing", True)
        proposal = provider.propose_bound_start({**_SCOPE, "goal": "Return the fixture"}, identify)
        self.assertNotIn("parallel", proposal)
        legacy = provider.commit_bound_start_observed_v1({**proposal, **_SCOPE}, _ATTEMPT, list(_BINDING))
        self.assertEqual([None], [detail.get("child_outcome") for detail in self.admissions()])
        self.store.upgrade_bound_outcome_storage()
        tracked = provider.commit_bound_start_observed_v1({**proposal, **_SCOPE}, _SIBLING, list(_BINDING))
        self.assertEqual({"attempt_id": _SIBLING, "at": legacy["at"], "newly_recorded": True}, tracked)
        with self.assertRaises(DelegationRouteError):
            provider.record_bound_child_outcome_v1(_ATTEMPT, "completed")
        self.assertTrue(provider.record_bound_child_outcome_v1(_SIBLING, "completed"))
        self.assertFalse(provider.record_bound_child_outcome_v1(_SIBLING, "completed"))

    def test_host_adapter_binds_parallel_and_refuses_unbound_routing(self):
        try:
            from agent.delegation_provider import DelegationRouteError
        except ModuleNotFoundError:
            self.skipTest("Hermes host checkout required")
        from engine.host import OrchestraProvider

        store = State(self.store.path.with_name("parallel.sqlite3"), parallel_slots=True)
        store.upgrade_admission_storage()
        _, raw = self.store.get_policy()
        store.save_policy(0, raw, identify=identify)
        provider = OrchestraProvider(store)
        store.session_controls.set("fixture", "orchestration", True)
        store.session_controls.set("fixture", "routing", True)
        task = {**_SCOPE, "goal": "Return the fixture", "alias": "primary"}
        with self.assertRaisesRegex(DelegationRouteError, "session concurrency guard"):
            provider.route_task_with_named_provider_lookup(task, identify)
        self.assertEqual([], store.route_activity(kind="route_admitted")[0])

        store.upgrade_bound_start_storage()
        proposal = provider.propose_bound_start(task, identify)
        self.assertEqual(5, proposal["parallel"])
        with self.assertRaises(DelegationRouteError):
            provider.commit_bound_start({**proposal, **_SCOPE, "parallel": True}, _ATTEMPT, list(_BINDING))
        self.assertIsNone(provider.read_bound_start_receipt(proposal, _ATTEMPT, list(_BINDING)))
        self.assertTrue(provider.commit_bound_start({**proposal, **_SCOPE}, _ATTEMPT, list(_BINDING))["newly_recorded"])
