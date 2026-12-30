"""SQLite workflow judge, artifact binding, and the owner approval boundary."""
from hashlib import sha256
import importlib.util
from pathlib import Path
import tempfile
import unittest

from engine.review_judge import Binding, JudgeNotVerified, JudgeUnavailable
from engine.state import Conflict, Refused, State
from engine.workflow import catalog
from engine.workflow_store import WorkflowStore

_HERMES_INSTALLED = importlib.util.find_spec("agent") is not None


class WorkflowJudgeStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.state = State(Path(tmp) / "state.sqlite3")
        self.state.session_controls.set("session-one", "orchestration", True)
        self.store = WorkflowStore(self.state)
        self.content = "diff --git a/doc.md b/doc.md\n+verified evidence\n"
        self.digest = sha256(self.content.encode()).hexdigest()
        self.policy = {"aliases": {"reviewer": {"provider": "custom:fixture", "model": "demo-judge:free",
                                              "judge_only": True}},
                       "review": {"mode": "required", "primary_alias": "reviewer", "required_workflows": ["feature"]}}
        self.state.save_policy(0, self.policy)
        run = self.store.begin("session-one", "feature", self.digest)
        self.id = run["id"]
        self.store.agent_step("session-one", self.id, 1, "start")
        run = self.store.agent_step("session-one", self.id, 2, "submit")
        for check in next(row["checks"] for row in catalog() if row["id"] == "feature"):
            run = self.store.operator_step(self.id, run["version"], "record_check", artifact=self.digest,
                                           check=check, outcome="pass")
        self.run = self.store.agent_step("session-one", self.id, run["version"], "request_review")
        self.version = self.run["version"]

    def judge(self, invoke, *, version=None, content=None):
        return self.store.run_judge(self.id, self.version if version is None else version, self.digest,
                                    self.content if content is None else content, invoke=invoke, main=lambda _owner: None)

    def test_required_review_blocks_manual_bypass_and_only_owner_approval_makes_ready(self):
        allowed = self.store.operator_detail(self.id)["run"]["allowed_actions"]
        self.assertEqual(["run_workflow_judge"], allowed)
        self.assertEqual(["judge_verdict"], self.store.operator_queue(run_id=self.id)["runs"][0]["needs_operator"])
        with self.assertRaisesRegex(Refused, "Workflow Judge"):
            self.store.operator_step(self.id, self.version, "approve", artifact=self.digest)
        with self.assertRaisesRegex(Refused, "Workflow Judge"):
            self.store.operator_step(self.id, self.version, "record_judge_verdict", artifact=self.digest,
                                     verdict={"decision": "pass", "report_digest": "a" * 64})
        def invoke(binding, messages, timeout):
            self.assertEqual(Binding("custom:fixture", "demo-judge:free", None), binding)
            return '{"decision":"pass","reason":"Evidence checks out"}'
        reviewed = self.judge(invoke)
        self.assertEqual("review", reviewed["state"])
        self.assertIsNone(reviewed["evidence"]["approval"])
        stored = self.store.operator_detail(self.id)["run"]
        self.assertEqual(["approve"], stored["allowed_actions"])
        self.assertEqual(["approval"], self.store.operator_queue(run_id=self.id)["runs"][0]["needs_operator"])
        verdict = stored["evidence"]["judge_verdict"]
        self.assertEqual("workflow_judge", verdict["recorded_by"])
        self.assertEqual(self.version, verdict["reviewed_version"])
        self.assertEqual("reviewer", verdict["judge"]["alias"])
        self.assertEqual(self.digest, verdict["artifact"])
        self.assertEqual("ready", self.store.operator_step(self.id, reviewed["version"], "approve",
                                                           artifact=self.digest)["state"])

    def test_invalid_or_stale_inputs_do_not_invoke_a_model(self):
        def never(*args):
            self.fail("The provider must not be called")
        with self.assertRaises(Conflict):
            self.judge(never, version=self.version - 1)
        with self.assertRaises(Refused):
            self.judge(never, content="different artifact")

    def test_dashboard_fallback_resolves_the_stored_workflow_owner(self):
        selected = Binding("custom:fixture", "owner-session-model", None)

        def main(owner):
            self.assertEqual("session-one", owner)
            return selected

        def invoke(binding, messages, timeout):
            if binding.model == "demo-judge:free":
                raise JudgeUnavailable()
            self.assertEqual(selected, binding)
            return '{"decision":"pass","reason":"Reviewed by the session model"}'

        reviewed = self.store.run_judge(self.id, self.version, self.digest, self.content, invoke=invoke, main=main)
        judge = reviewed["evidence"]["judge_verdict"]["judge"]
        self.assertEqual(("main", "owner-session-model"), (judge["source"], judge["model"]))

    def test_required_judge_pass_allows_completion_without_authorization(self):
        with self.assertRaisesRegex(Refused, "requires a passing Orchestra Workflow Judge"):
            self.store.agent_step("session-one", self.id, self.version, "complete")
        reviewed = self.judge(lambda *args: '{"decision":"pass","reason":"Evidence checks out"}')
        done = self.store.agent_step("session-one", self.id, reviewed["version"], "complete")
        self.assertEqual("complete", done["state"])
        self.assertEqual(reviewed["evidence"], done["evidence"])
        self.assertIsNone(done["evidence"]["approval"])

    def test_session_judge_preserves_unverified_checks_and_requires_authorized_disclosure(self):
        run = self.store.begin("session-one", "feature", self.digest)
        self.store.agent_step("session-one", run["id"], 1, "start")
        submitted = self.store.agent_step("session-one", run["id"], 2, "submit")
        calls = []

        def judge(owner, authorize, *, text=self.content, version=3):
            def invoke(binding, messages, timeout):
                calls.append(binding.model)
                self.assertIn('"tests_pass": "not_verified"', messages[-1]["content"])
                return '{"decision":"pass","reason":"This artifact passes review without claiming tests ran"}'

            return self.store.session_judge(owner, run["id"], version, self.digest, text,
                                            invoke=invoke, main=lambda: None, authorize=authorize)

        def unexpected_consent(*args):
            self.fail("Consent cannot be requested before validating the run and exact artifact")

        with self.assertRaises(Refused):
            judge("session-two", unexpected_consent)
        with self.assertRaises(Conflict):
            judge("session-one", unexpected_consent, version=2)
        with self.assertRaises(Refused):
            judge("session-one", unexpected_consent, text="different bytes")
        with self.assertRaises(Refused):
            judge("session-one", lambda *_: False)
        self.assertEqual([], calls)
        self.assertEqual({**submitted, "policy_stale": False}, self.store.get(run["id"]))

        reviewed = judge("session-one", lambda *_: True)
        self.assertEqual("verifying", reviewed["state"])
        self.assertEqual("workflow_judge", reviewed["evidence"]["judge_verdict"]["recorded_by"])
        self.assertEqual(["demo-judge:free"], calls)
        self.assertEqual(submitted["evidence"]["checks"], reviewed["evidence"]["checks"])
        done = self.store.agent_step("session-one", run["id"], reviewed["version"], "complete")
        self.assertEqual("complete", done["state"])
        self.assertEqual(reviewed["evidence"], done["evidence"])
        self.assertIsNone(done["evidence"]["approval"])

    @unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
    def test_workflow_tool_demands_real_host_consent_and_never_accepts_a_model_flag(self):
        import json
        from unittest.mock import patch
        from engine.integration import workflow_tool

        args = {"action": "judge", "run_id": self.id, "version": self.version,
                "artifact": self.digest, "artifact_text": self.content}
        with patch("engine.integration.profile_state", return_value=self.state), \
             patch("engine.review_host.authorize_disclosure", side_effect=[False, True]) as consent, \
             patch("engine.review_host.main_binding", return_value=None), \
             patch("engine.review_host.invoke", return_value='{"decision":"pass","reason":"Artifact reviewed"}') as provider:
            forged = json.loads(workflow_tool({**args, "confirm": True}, session_id="session-one"))
            self.assertIn("Unsupported arguments", forged["error"])
            consent.assert_not_called()
            denied = json.loads(workflow_tool(args, session_id="session-one"))
            self.assertIn("disclosure was not authorized", denied["error"])
            provider.assert_not_called()
            verdict = json.loads(workflow_tool(args, session_id="session-one"))
        self.assertTrue(verdict["ok"], verdict)
        consent.assert_called_with(self.digest, (Binding("custom:fixture", "demo-judge:free", None),))
        provider.assert_called_once()
        self.assertIsNone(verdict["evidence"]["approval"])
        self.assertNotIn(self.content, repr(verdict))

    def test_gates_off_refuses_optional_review_only_for_this_session(self):
        self.state.session_controls.set("session-one", "gates", False)
        self.state.save_policy(1, {**self.policy, "review": {"mode": "on_demand", "primary_alias": "reviewer"}})

        def submit(owner):
            run_id = self.store.begin(owner, "feature", self.digest)["id"]
            self.store.agent_step(owner, run_id, 1, "start")
            self.store.agent_step(owner, run_id, 2, "submit")
            return run_id

        def forbidden(*_):
            self.fail("An optional review in a disabled session must not request consent or invoke the model")

        with self.assertRaisesRegex(Refused, "Judge gates are off"):
            self.store.session_judge("session-one", submit("session-one"), 3, self.digest, self.content,
                                     invoke=forbidden, main=lambda: None, authorize=forbidden)
        other = self.store.session_judge("session-two", submit("session-two"), 3, self.digest, self.content,
                                         invoke=lambda *_: '{"decision":"pass","reason":"Reviewed"}',
                                         main=lambda: None, authorize=lambda _: True)
        self.assertIn("judge_verdict", other["evidence"])

    def test_gates_off_completes_required_workflow_without_inventing_judge_pass(self):
        self.state.session_controls.set("session-one", "gates", False)
        done = self.store.agent_step("session-one", self.id, self.version, "complete")
        self.assertEqual("complete", done["state"])
        self.assertNotIn("judge_verdict", done["evidence"])
        self.assertIsNone(done["evidence"]["approval"])
        self.assertEqual(1, self.state.read_policy_snapshot()[0])

    def test_gates_off_refuses_required_judge_call_before_disclosure_or_inference(self):
        self.state.session_controls.set("session-one", "gates", False)
        with self.assertRaisesRegex(Refused, "Judge gates are off"):
            self.store.session_judge("session-one", self.id, self.version, self.digest, self.content,
                                     invoke=lambda *_: self.fail("No model call when gates are off"),
                                     main=lambda: self.fail("No binding lookup when gates are off"),
                                     authorize=lambda *_: self.fail("No disclosure prompt when gates are off"))
        with self.assertRaisesRegex(Refused, "Judge gates are off"):
            self.judge(lambda *_: self.fail("No CLI or dashboard-triggered model call when gates are off"))

    def test_gates_off_exposes_human_approval_but_not_judge_actions(self):
        self.state.session_controls.set("session-one", "gates", False)
        self.assertEqual(["approval"], self.store.operator_queue(run_id=self.id)["runs"][0]["needs_operator"])
        self.assertEqual(["approve"], self.store.operator_detail(self.id)["run"]["allowed_actions"])
        with self.assertRaisesRegex(Refused, "Judge gates are off"):
            self.store.operator_step(self.id, self.version, "record_judge_verdict", artifact=self.digest,
                                     verdict={"decision": "pass", "report_digest": "a" * 64})
        ready = self.store.operator_step(self.id, self.version, "approve", artifact=self.digest)
        self.assertEqual("ready", ready["state"])
        self.assertNotIn("judge_verdict", ready["evidence"])

    def test_gates_reenabled_restores_required_review_and_consent(self):
        self.state.session_controls.set("session-one", "gates", False)
        self.state.session_controls.set("session-one", "gates", True)
        with self.assertRaisesRegex(Refused, "requires a passing Orchestra Workflow Judge"):
            self.store.agent_step("session-one", self.id, self.version, "complete")
        calls = []
        with self.assertRaisesRegex(Refused, "disclosure was not authorized"):
            self.store.session_judge("session-one", self.id, self.version, self.digest, self.content,
                                     invoke=lambda *_: self.fail("Denied consent must not disclose the artifact"),
                                     main=lambda: None, authorize=lambda _: calls.append("consent") or False)
        self.assertEqual(calls, ["consent"])

    def test_consent_for_an_older_policy_never_sends_artifact(self):
        def consent(*_):
            self.state.save_policy(1, {**self.policy, "max_parallel": 5})
            return True

        with self.assertRaises(Conflict):
            self.store.session_judge("session-one", self.id, self.version, self.digest, self.content,
                                     invoke=lambda *_: self.fail("stale consent must not send artifact"),
                                     main=lambda: None, authorize=consent)
        self.assertNotIn("judge_verdict", self.store.get(self.id)["evidence"])

    def test_session_judge_negative_reports_cannot_be_completed_or_resumed(self):
        for decision in ("rework", "stop"):
            with self.subTest(decision=decision):
                run_id = self.store.begin("session-one", "feature", self.digest)["id"]
                self.store.agent_step("session-one", run_id, 1, "start")
                self.store.agent_step("session-one", run_id, 2, "submit")
                result = self.store.session_judge(
                    "session-one", run_id, 3, self.digest, self.content, main=lambda: None,
                    authorize=lambda _: True,
                    invoke=lambda *_: f'{{"decision":"{decision}","reason":"Blocking defect"}}',
                )
                self.assertEqual(("blocked", "verifying"), (result["state"], result["blocked_from"]))
                for action in ("complete", "resume"):
                    with self.subTest(action=action), self.assertRaises(ValueError):
                        self.store.agent_step("session-one", run_id, result["version"], action)
                self.assertIsNone(result["evidence"]["approval"])

    def test_duplicate_in_flight_review_does_not_call_a_second_model(self):
        calls = []
        def first(*args):
            calls.append("first")
            with self.assertRaisesRegex(Conflict, "already running"):
                self.judge(lambda *args: self.fail("An in-flight review must prevent a second call"))
            return '{"decision":"pass","reason":"Evidence checks out"}'
        self.judge(first)
        self.assertEqual(["first"], calls)

    def test_policy_change_while_model_runs_discards_even_a_valid_verdict(self):
        def delayed(binding, messages, timeout):
            self.state.save_policy(1, {"max_parallel": 5, **self.policy})
            return '{"decision":"pass","reason":"Evidence checks out"}'
        with self.assertRaises(Conflict):
            self.judge(delayed)
        self.assertNotIn("judge_verdict", self.store.get(self.id)["evidence"])

    def test_invalid_model_response_leaves_no_verdict_or_approval(self):
        with self.assertRaises(JudgeNotVerified):
            self.judge(lambda *args: '{"decision":"pass"}')
        run = self.store.get(self.id)
        self.assertEqual(self.version, run["version"])
        self.assertNotIn("judge_verdict", run["evidence"])
        self.assertIsNone(run["evidence"]["approval"])
