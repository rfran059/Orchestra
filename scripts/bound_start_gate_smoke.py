"""Exercise the disposable Hermes launch gate against Orchestra's real v3 ledger."""
import json
import os
from pathlib import Path
import tempfile
from threading import Event, Lock
import unittest
from unittest.mock import patch

from engine.state import State


def main():
    if (os.environ.get("ORCHESTRA_HOST_SMOKE") != "1"
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        print("Use scripts/verify.py --host-source CHECKOUT --bound-start-gate to isolate the fixture.")
        return 2
    from agent.delegation_provider import DelegationRouteError
    from engine.host import OrchestraProvider
    from tests.hermes_cli import test_bound_child_launch, test_bound_named_child_runtime

    class LedgerTests(test_bound_child_launch.BoundChildLaunchTests):
        def setUp(self):
            super().setUp()
            self.store = State(Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3")
            self.store.upgrade_admission_storage()
            self.store.upgrade_bound_start_storage()
            self.fixture_session = self.parent.session_id
            self.assertEqual({"orchestration": False, "gates": True, "routing": True},
                             self.store.session_controls.read(self.fixture_session))
            self.store.session_controls.set(self.fixture_session, "orchestration", True)
            self.store.save_policy(0, {"enabled": True, "roles": {"scout": ["primary"]}, "aliases": {"primary": {
                "provider": self.binding.selector, "model": self.binding.model, "request_limit": 1,
            }}}, identify=self.identify)
            self.proposal = self.store.propose_bound_start({"goal": "fixture task"}, identify=self.identify)
            self.attempt_id = "1" * 32

        def identify(self, selector):
            return {"status": "named", "selector": selector} if selector == self.binding.selector else None

        def scoped(self, document):
            return {"_orchestra_session_id": self.fixture_session, **document}

        def commit(self, attestation):
            return self.store.commit_bound_start(self.proposal, self.attempt_id, attestation).newly_recorded

        def readback(self):
            return self.store.read_bound_start_receipt(self.proposal, self.attempt_id, self.binding.attestation)

        def used(self):
            return self.store.overview(identify=self.identify)["active"][0]["used"]

        def test_host_adapter_round_trips_exact_json_and_reconciles_read_only(self):
            backend = OrchestraProvider(self.store)
            before = self.store.overview(identify=self.identify)
            proposal = json.loads(json.dumps(backend.propose_bound_start(
                self.scoped({"goal": "fixture task"}), self.identify)))
            expected = {"revision": 1, "role": "scout", "alias": "primary", "selector": self.binding.selector,
                        "model": self.binding.model, "reasoning_effort": None}
            if os.environ.get("ORCHESTRA_REQUIRE_WORKER_RUNTIME") == "1":
                expected["execution_profile"] = "no_tools"
            self.assertEqual(expected, proposal)
            read_request = proposal, self.attempt_id, list(self.binding.attestation)
            commit_request = self.scoped(proposal), self.attempt_id, list(self.binding.attestation)
            self.assertIsNone(backend.read_bound_start_receipt(*read_request))
            self.assertEqual(before, self.store.overview(identify=self.identify))
            grant = json.loads(json.dumps(backend.commit_bound_start(*commit_request)))
            self.assertEqual({"attempt_id", "at", "newly_recorded"}, grant.keys())
            self.assertEqual(self.attempt_id, grant["attempt_id"])
            self.assertIs(type(grant["at"]), int)
            self.assertIs(grant["newly_recorded"], True)
            recorded = {**grant, "newly_recorded": False}
            self.assertEqual(recorded, backend.read_bound_start_receipt(*read_request))
            self.assertEqual(recorded, backend.commit_bound_start(*commit_request))
            self.assertEqual(1, self.used())

        def test_host_adapter_rejects_widened_or_malformed_wire_objects_without_debit(self):
            backend = OrchestraProvider(self.store)
            proposal = backend.propose_bound_start(self.scoped({"goal": "fixture task"}), self.identify)
            attestation = list(self.binding.attestation)
            before = self.store.overview(identify=self.identify)
            for change in ({"api_key": "synthetic sensitive text"}, {"revision": True}, {"revision": 2**63},
                           {"model": "M" * 257}, {"alias": "Primary"}, {"role": []}, {"model": None},
                           {"reasoning_effort": ""}, {"selector": "ordinary"}):
                for operation, use_scope in ((backend.commit_bound_start, True),
                                             (backend.read_bound_start_receipt, False)):
                    bad = {**proposal, **change}
                    if use_scope:
                        bad = self.scoped(bad)
                    with self.subTest(change=list(change), operation=operation.__name__), self.assertRaises(DelegationRouteError) as caught:
                        operation(bad, self.attempt_id, attestation)
                    self.assertNotIn("synthetic sensitive text", str(caught.exception))
            for wrong in (attestation[:-1], [*attestation, "extra"], tuple(attestation),
                          [attestation[0], attestation[1].lower(), attestation[2]]):
                with self.subTest(wrong=wrong), self.assertRaises(DelegationRouteError):
                    backend.commit_bound_start(self.scoped(proposal), self.attempt_id, wrong)
            self.assertEqual(before, self.store.overview(identify=self.identify))
            self.assertIsNone(backend.read_bound_start_receipt(proposal, self.attempt_id, attestation))

        def test_host_adapter_requires_explicit_v3_cutover_before_proposal(self):
            store = State(self.store.path.with_name("v2.sqlite3"))
            store.upgrade_admission_storage()
            self.assertTrue(store.session_controls.read(self.fixture_session)["routing"])
            store.session_controls.set(self.fixture_session, "orchestration", True)
            store.save_policy(0, {"enabled": True, "roles": {"scout": ["primary"]}, "aliases": {"primary": {
                "provider": self.binding.selector, "model": self.binding.model,
            }}}, identify=self.identify)
            with self.assertRaisesRegex(DelegationRouteError, "cutover"):
                OrchestraProvider(store).propose_bound_start(self.scoped({"goal": "fixture task"}), self.identify)
            self.assertEqual(0, store.overview(identify=self.identify)["active"][0]["used"])

        def test_host_displays_only_the_fixed_refusal_code_before_binding(self):
            from agent.subagents.routes import _bound_task_route

            invalid = "Invalid bound-start proposal"
            for reply, message in (
                ({"refusal": "admission_limit"}, "refused a bound start"),
                ({"refusal": "fixture-private-text"}, invalid),
                ({"refusal": ["admission_limit"]}, invalid),
                ({"refusal": "admission_limit", "detail": "fixture-private-text"}, invalid),
            ):
                def invoke(operation, *_args):
                    self.assertEqual("propose_bound_start", operation)
                    return reply

                def lookup(_):
                    self.fail("A refusal cannot reach provider binding.")

                with self.subTest(reply=reply), self.assertRaisesRegex(DelegationRouteError, message) as caught:
                    _bound_task_route("orchestra", invoke, {"goal": "fixture"}, lookup)
                self.assertNotIn("fixture-private-text", str(caught.exception))
            self.assertEqual(0, self.used())

        def bound_config(self):
            return {"backend": "orchestra", "backends": {"orchestra": {"admission_protocol": "bound-start-v1"}}}

        def runtime_config(self, **extra):
            return {"providers": {"fixture-route": {"base_url": self.binding.base_url,
                                                    "api_key": self.binding.api_key, **extra}}}

        def test_normal_delegation_commits_separate_attempts_before_sibling_conversations(self):
            from agent import delegation_registry
            from agent.subagents import config, spawn
            from hermes_cli.runtime_provider import frozen_runtime_config
            from run_agent import AIAgent

            policy = self.store.overview(identify=self.identify)["policy"]
            policy["aliases"]["primary"]["request_limit"] = 2
            self.store.save_policy(1, policy, identify=self.identify)
            backend = OrchestraProvider(self.store)
            previous = delegation_registry.snapshot_registration(backend.name)
            delegation_registry.register_provider(backend)
            self.addCleanup(delegation_registry.restore_registration, backend.name, backend, previous)
            receipts, conversations, observed_lock = [], [], Lock()
            original = backend.commit_bound_start

            def commit(proposal, attempt, proof):
                receipt = original(proposal, attempt, proof)
                self.assertIs(receipt["newly_recorded"], True)
                with observed_lock:
                    receipts.append(attempt)
                return receipt

            def conversation(child, *_args, **_kwargs):
                marker = child._delegate_resume["route"]
                self.assertFalse(marker.allow_continuation)
                self.assertEqual({}, marker.creds)
                self.assertIsNone(marker.request)
                self.assertIsNone(marker.bound_start)
                with observed_lock:
                    conversations.append(child.session_id)
                    self.assertGreaterEqual(len(receipts), len(conversations))
                return {"final_response": "fixture response", "completed": True, "api_calls": 0}

            with (frozen_runtime_config(self.runtime_config()),
                  patch.object(config, "_load_config", return_value=self.bound_config()),
                  patch.object(backend, "commit_bound_start", side_effect=commit),
                  patch.object(AIAgent, "run_conversation", new=conversation)):
                result = json.loads(spawn.delegate_task(tasks=[{"goal": "Return fixture A"}, {"goal": "Return fixture B"}],
                                                       parent_agent=self.parent))
            self.assertEqual(["completed", "completed"], [row["status"] for row in result.get("results", [])], result)
            self.assertEqual(2, len(set(receipts)))
            self.assertEqual(2, len(set(conversations)))
            self.assertEqual(2, self.used())

        def test_ordered_steps_preserve_one_route_and_one_child(self):
            from agent import delegation_registry
            from agent.subagents import config, spawn
            from hermes_cli.runtime_provider import frozen_runtime_config
            from run_agent import AIAgent

            backend = OrchestraProvider(self.store)
            previous = delegation_registry.snapshot_registration(backend.name)
            delegation_registry.register_provider(backend)
            self.addCleanup(delegation_registry.restore_registration, backend.name, backend, previous)
            goal = "Repair the report"
            ordered = f"{goal}\n\nComplete these steps in order:\n1. Find café\n2. Verify totals"
            conversations = []

            def conversation(child, *, user_message, **_kwargs):
                conversations.append(user_message)
                self.assertEqual(1, self.used())
                return {"final_response": "fixture response", "completed": True, "api_calls": 0}

            cfg = self.bound_config() | {"max_steps_per_task": 2}
            with (frozen_runtime_config(self.runtime_config()),
                  patch.object(config, "_load_config", return_value=cfg),
                  patch.object(backend, "propose_bound_start", wraps=backend.propose_bound_start) as propose,
                  patch.object(backend, "commit_bound_start", wraps=backend.commit_bound_start) as commit,
                  patch.object(AIAgent, "run_conversation", new=conversation)):
                refused = json.loads(spawn.delegate_task(tasks=[{"goal": goal}, {
                    "goal": "Fix a second report", "steps": ["One", "Two", "Three"],
                }], parent_agent=self.parent))
                self.assertIn("'steps' must be an array", refused.get("error", ""), refused)
                propose.assert_not_called()
                commit.assert_not_called()
                self.assertEqual([], conversations)
                self.assertEqual(0, self.used())

                result = json.loads(spawn.delegate_task(tasks=[{"goal": goal, "steps": [
                    "Find café", "Verify totals",
                ]}], parent_agent=self.parent))
            self.assertEqual(["completed"], [row["status"] for row in result.get("results", [])], result)
            propose.assert_called_once()
            self.assertEqual(ordered, propose.call_args.args[0]["goal"])
            self.assertNotIn("steps", propose.call_args.args[0])
            commit.assert_called_once()
            self.assertEqual([ordered], conversations)
            self.assertEqual(1, self.used())

        def test_ineligible_binding_never_uses_ordinary_admission(self):
            from agent import delegation_registry
            from agent.subagents import routes
            from hermes_cli.runtime_provider import frozen_runtime_config

            backend = OrchestraProvider(self.store)
            previous = delegation_registry.snapshot_registration(backend.name)
            delegation_registry.register_provider(backend)
            self.addCleanup(delegation_registry.restore_registration, backend.name, backend, previous)
            with (frozen_runtime_config(self.runtime_config(extra_headers={"fixture": "header"})),
                  patch.object(backend, "route_task_with_named_provider_lookup",
                               wraps=backend.route_task_with_named_provider_lookup) as legacy):
                selected, error = routes.resolve_task_routes([{"goal": "fixture"}], self.bound_config(), self.parent)
            self.assertIsNone(error)
            self.assertIn("request overrides", selected[0].error)
            legacy.assert_not_called()
            self.assertEqual(0, self.used())

        def test_retained_and_durable_ordinary_routes_refuse_new_bound_mode_before_replay(self):
            from agent.subagents import config, continuation, resumable, routes

            backend = OrchestraProvider(self.store)
            legacy_record = {"goal": "Return stored fixture", "route_request": {}, "session_id": "stored-fixture",
                             "allow_continuation": True}
            retained = {"route": routes.TaskRoute({}, {}, backend="orchestra")}
            with (patch.object(config, "_load_config", return_value=self.bound_config()),
                  patch.object(routes, "_active_provider", return_value=backend),
                  patch.object(backend, "propose_bound_start") as propose,
                  patch.object(continuation, "_transcript_store") as transcript):
                self.assertEqual((None, resumable.CONTINUATION_DENIED),
                                 continuation._durable_spec("stored-child", legacy_record, self.parent))
                self.assertEqual((None, resumable.CONTINUATION_DENIED),
                                 continuation._start("stored-child", "Next fixture", retained, self.parent, False))
            propose.assert_not_called()
            transcript.assert_not_called()
            self.assertEqual(0, self.used())

        def test_switching_backends_cannot_hide_the_original_routes_new_bound_policy(self):
            from types import SimpleNamespace
            from agent.subagents import config, continuation, resumable, routes

            route = routes.TaskRoute({}, {}, backend="orchestra", request={})
            child = SimpleNamespace(session_id="stored-fixture", _delegate_resume={"route": route, "goal": "Stored goal"})
            record = resumable._spec(child)
            settings = {**self.bound_config(), "backend": "default"}
            with (patch.object(config, "_load_config", return_value=settings),
                  patch.object(routes, "_active_provider") as select,
                  patch.object(continuation, "_transcript_store") as transcript):
                self.assertEqual((None, resumable.CONTINUATION_DENIED),
                                 continuation._start("stored-child", "Next fixture", {"route": route}, self.parent, False))
                self.assertEqual((None, resumable.CONTINUATION_DENIED),
                                 continuation._durable_spec("stored-child", record, self.parent))
                self.assertEqual("orchestra", record.get("route_backend"))
            select.assert_not_called()
            transcript.assert_not_called()

        def test_unmatched_or_malformed_grant_cannot_start_normal_delegation(self):
            from agent import delegation_registry
            from agent.subagents import config, spawn
            from hermes_cli.runtime_provider import frozen_runtime_config
            from run_agent import AIAgent

            backend = OrchestraProvider(self.store)
            previous = delegation_registry.snapshot_registration(backend.name)
            delegation_registry.register_provider(backend)
            self.addCleanup(delegation_registry.restore_registration, backend.name, backend, previous)
            changes = ({"newly_recorded": 1}, {"newly_recorded": False}, {"at": True},
                       {"attempt_id": "0" * 32}, {"unexpected": True})
            with (frozen_runtime_config(self.runtime_config()),
                  patch.object(config, "_load_config", return_value=self.bound_config()),
                  patch.object(AIAgent, "run_conversation") as conversation):
                for change in changes:
                    with self.subTest(change=change):
                        def reply(_proposal, attempt, _proof):
                            return {"attempt_id": attempt, "at": 1, "newly_recorded": True, **change}

                        with patch.object(backend, "commit_bound_start", side_effect=reply) as commit:
                            result = json.loads(spawn.delegate_task(goal="Return a fixture", parent_agent=self.parent))
                        commit.assert_called_once()
                        self.assertEqual(["error"], [row["status"] for row in result.get("results", [])], result)
            conversation.assert_not_called()
            self.assertEqual(0, self.used())

        def test_mismatched_child_never_charges_but_matching_child_runs(self):
            observed = []
            child = self.child(self.commit)
            child.model = self.binding.model.lower()
            self.assertEqual("error", self.run_child(child, observed)["status"])
            self.assertEqual([], observed)
            self.assertIsNone(self.readback())
            self.assertEqual(0, self.used())

            def commit_then_check(attestation):
                newly_recorded = self.commit(attestation)
                observed.append("receipt written")
                return newly_recorded

            self.assertEqual("completed", self.run_child(self.child(commit_then_check), observed)["status"])
            self.assertEqual(["receipt written", "conversation"], observed)
            self.assertIsNotNone(self.readback())
            self.assertEqual(1, self.used())

        def test_reply_lost_after_real_commit_reconciles_without_start_or_recharge(self):
            def lose_reply(attestation):
                self.commit(attestation)
                raise TimeoutError("fixture reply lost after SQLite commit")

            observed = []
            result = self.run_child(self.child(lose_reply), observed)
            self.assertEqual("error", result["status"])
            recovered = self.readback()
            self.assertIsNotNone(recovered)
            self.assertFalse(recovered.newly_recorded)
            self.assertEqual("error", self.run_child(self.child(self.commit), observed)["status"])
            self.assertEqual([], observed)
            self.assertEqual(1, self.used())
            self.assertEqual(recovered, self.readback())

        def test_timed_out_reply_with_real_receipt_is_never_a_launch_grant(self):
            from agent.subagents import bound_start

            release, finished = Event(), Event()

            def delay_reply(attestation):
                try:
                    recorded = self.commit(attestation)
                    release.wait(2)
                    return recorded
                finally:
                    finished.set()

            observed = []
            child = self.child(delay_reply)
            try:
                with patch.object(bound_start, "_ADMISSION_TIMEOUT_S", 0.25):
                    result = self.run_child(child, observed)
                self.assertEqual("error", result["status"])
                self.assertIn("timed out", result["error"])
            finally:
                release.set()
                self.assertTrue(finished.wait(2))
            receipt = self.readback()
            self.assertIsNotNone(receipt)
            self.assertFalse(receipt.newly_recorded)
            self.assertEqual("error", self.run_child(self.child(self.commit), observed)["status"])
            self.assertEqual([], observed)
            self.assertEqual(1, self.used())
            self.assertEqual(receipt, self.readback())

    loader = unittest.defaultTestLoader
    names = loader.getTestCaseNames(LedgerTests)
    if os.environ.get("ORCHESTRA_ORDERED_STEPS_SMOKE") != "1":
        names.remove("test_ordered_steps_preserve_one_route_and_one_child")
    suite = unittest.TestSuite((loader.loadTestsFromModule(test_bound_named_child_runtime),
                                unittest.TestSuite(LedgerTests(name) for name in names)))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() and result.testsRun and not result.skipped else 1


if __name__ == "__main__":
    raise SystemExit(main())
