"""Runtime routing requires exact host session scope, not a saved profile switch."""
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_registration_contract import registration_calls

_CONTEXT = "_orchestra_session_id"
_TASK = {"goal": "Run the isolated routing fixture", "alias": "worker"}
_SELECTOR = "custom:fixture"


def identify(selector):
    return {"status": "named", "selector": selector} if selector == _SELECTOR else None


class SessionRoutingTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.entry, calls = registration_calls()
        self.provider, = dict(calls)["provider"]
        self.handler = dict(calls)["tool"][3]
        profile_state = self.entry.command_handler.__globals__["profile_state"]
        self.state = profile_state.__globals__["State"](directory / "state.sqlite3")
        self.route_error = self.provider.route_task.__globals__["DelegationRouteError"]
        self.enterContext(patch.dict(self.entry.command_handler.__globals__, {"profile_state": lambda: self.state}))
        self.enterContext(patch.dict(self.provider.route_task.__globals__, {"profile_state": lambda: self.state}))

    def chat(self, args, session="owner"):
        return self.entry.command_handler(args, session_id=session)

    def policy(self, *, legacy_enabled=False, bound=False):
        if bound:
            self.state.upgrade_admission_storage()
            self.state.upgrade_bound_start_storage()
            self.state.upgrade_bound_outcome_storage()
        self.state.save_policy(0, {"enabled": legacy_enabled, "aliases": {
            "worker": {"provider": _SELECTOR, "model": "Exact", "request_limit": 1},
        }}, identify=identify if bound else None)
        return self.state.read_policy_snapshot()

    def route(self, session="owner", *, task=None):
        return self.provider.route_task({**(task or _TASK), _CONTEXT: session}, {})

    def test_default_and_reset_are_on_and_routing_off_is_chat_local(self):
        baseline = self.state.read_policy_snapshot()
        status = self.chat("status")
        self.assertIn("Session routing: on", status)
        self.assertIn("Session orchestration: off", status)
        self.assertIn("requires a Hermes chat session", self.chat("routing on", None))
        self.assertFalse(self.state.session_controls.path.exists())
        self.assertIn("Session routing: off", self.chat("routing off"))
        self.assertIn("Session routing: on", self.chat("status", "other"))
        self.assertIn("Session routing: on", self.chat("routing reset"))
        self.assertIn("Session routing: on", self.chat("routing status", "other"))
        self.assertEqual(baseline, self.state.read_policy_snapshot())

    def test_master_preserves_independent_gates_and_routing_and_disables_workflow_surface(self):
        baseline = self.policy()
        for orchestration, gates, routing in product((False, True), repeat=3):
            with self.subTest(orchestration=orchestration, gates=gates, routing=routing):
                self.chat("on" if orchestration else "off")
                self.chat("gates on" if gates else "gates off")
                self.chat("routing on" if routing else "routing off")
                self.assertEqual({"orchestration": orchestration, "gates": gates, "routing": routing},
                                 self.state.session_controls.read("owner"))
                catalogue = json.loads(self.handler({"action": "catalog"}, session_id="owner"))
                self.assertIs(orchestration, catalogue["ok"], catalogue)
                for action in ("work_setup", "plan_status", "create", "get", "judge", "complete"):
                    if not orchestration:
                        fields = {"signals": []} if action == "work_setup" else {}
                        response = json.loads(self.handler({"action": action, **fields}, session_id="owner"))
                        self.assertEqual({"ok": False, "error": "Orchestra is off in this session. Use /orchestra on."}, response)
                self.assertFalse(json.loads(self.handler({"action": "catalog"}, session_id="other"))["ok"])
                self.assertEqual({"orchestration": False, "gates": True, "routing": True},
                                 self.state.session_controls.read("other"))
        self.assertEqual(baseline, self.state.read_policy_snapshot())

    def test_policy_enabled_does_not_allow_an_off_or_unscoped_session(self):
        self.policy(legacy_enabled=True)
        self.chat("routing off")
        with self.assertRaisesRegex(self.route_error, "routing is off"):
            self.route()
        with self.assertRaisesRegex(self.route_error, "trusted session"):
            self.provider.route_task(_TASK, {})
        with self.assertRaisesRegex(self.route_error, "trusted session"):
            self.provider.route_task({**_TASK, "session_id": "owner"}, {"session_id": "owner"})
        self.assertFalse(any(e["kind"] == "route_admitted" for e in self.state.overview()["events"]))

    def test_routing_only_uses_saved_alias_and_limits_without_workflow(self):
        baseline = self.policy()
        self.assertIn("worker", self.provider.task_parameters({})["alias"]["enum"])
        self.assertIn("Session orchestration: off", self.chat("status"))
        self.assertIn("Session routing: on", self.chat("status"))
        self.assertFalse(self.state.session_controls.path.exists())
        self.chat("routing off", "other")
        with self.assertRaisesRegex(self.route_error, "routing is off"):
            self.route("other")
        self.assertFalse(json.loads(self.handler({"action": "work_setup", "signals": ["project"]},
                                                session_id="owner"))["ok"])
        self.assertEqual({"provider": _SELECTOR, "model": "Exact", "label": "worker", "fallback_providers": []}, self.route())
        with self.assertRaisesRegex(self.route_error, "admission_limit"):
            self.route()
        self.assertEqual(baseline, self.state.read_policy_snapshot())

    def test_turning_workflow_off_does_not_bypass_an_existing_plan_hold(self):
        self.policy()
        self.chat("routing on")
        self.chat("on")
        major_plan = self.entry.workflow_tool.__globals__["MajorPlans"](self.state)
        major_plan.begin("owner")
        for master in ("on", "off"):
            with self.subTest(master=master):
                self.chat(master)
                self.assertIn("intake is pending", major_plan.delegation_hold("owner"))
                with self.assertRaisesRegex(self.route_error, "intake is pending"):
                    self.route()
        self.assertFalse(any(e["kind"] == "route_admitted" for e in self.state.overview()["events"]))

    def test_bound_commit_checks_current_session_then_charges_once(self):
        self.policy(bound=True)
        proposal = self.provider.propose_bound_start({**_TASK, _CONTEXT: "owner"}, identify)
        proposed = {**proposal, _CONTEXT: "owner"}
        proof = [_SELECTOR, "Exact", "chat_completions"]
        attempt = "a" * 32
        self.chat("routing off")
        with self.assertRaisesRegex(self.route_error, "routing is off"):
            self.provider.commit_bound_start_observed_v1(proposed, attempt, proof)
        self.assertIsNone(self.provider.read_bound_start_receipt(proposal, attempt, proof))
        self.chat("routing on")
        self.assertTrue(self.provider.commit_bound_start_observed_v1(proposed, attempt, proof)["newly_recorded"])
        self.chat("routing off")
        self.assertFalse(self.provider.read_bound_start_receipt(proposal, attempt, proof)["newly_recorded"])
        admissions = [event for event in self.state.overview(identify=identify)["events"] if event["kind"] == "route_admitted"]
        self.assertEqual(1, len(admissions))
