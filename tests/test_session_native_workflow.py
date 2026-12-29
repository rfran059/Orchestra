"""Verify that session completion never creates human authorization."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from engine import review_host, workflow
from engine.review_judge import Binding, JudgeNotVerified


class SessionNativeWorkflowTests(unittest.TestCase):
    def test_agent_cannot_approve_even_with_all_checks_passing(self):
        run = workflow.create("feature", "a" * 64, 1)
        run = workflow.transition(run, "start", actor="agent")
        run = workflow.transition(run, "submit", actor="agent")
        # host records passes
        for c in ("requirements_defined", "implementation_complete", "tests_added", "tests_pass"):
            run = workflow.transition(run, "record_check", actor="host", check=c, outcome="pass")
        run = workflow.transition(run, "request_review", actor="agent")
        with self.assertRaises(workflow.WorkflowError):
            workflow.transition(run, "approve", actor="agent")

    def test_new_revision_invalidates_prior_approval(self):
        run = workflow.create("feature", "a" * 64, 1)
        run = workflow.transition(run, "start", actor="agent")
        run = workflow.transition(run, "submit", actor="agent")
        for c in ("requirements_defined", "implementation_complete", "tests_added", "tests_pass"):
            run = workflow.transition(run, "record_check", actor="host", check=c, outcome="pass")
        run = workflow.transition(run, "request_review", actor="agent")
        run = workflow.transition(run, "approve", actor="operator")
        self.assertEqual(run["state"], "ready")
        # new artifact resets evidence
        run2 = workflow.transition(run, "revise", actor="agent", updated_artifact="b" * 64)
        self.assertIsNone(run2["evidence"]["approval"])
        self.assertNotEqual(run2["artifact"], run["artifact"])

    def test_host_without_disclosure_prompt_stops_with_a_distinct_error(self):
        with patch.dict(sys.modules, {"approval.prompt": None}):
            with self.assertRaisesRegex(JudgeNotVerified, "cannot request artifact disclosure in the active session"):
                review_host.authorize_disclosure("a" * 64, [Binding("custom:fixture", "exact", "high")])

    def test_command_only_approval_card_can_show_informed_disclosure(self):
        request = Mock(return_value="decline")
        host = SimpleNamespace(request_elicitation_consent=request)
        digest = "a" * 64
        routes = [Binding("custom:fixture", "primary", "high"), Binding("custom:backup", "secondary", None)]
        with patch.dict(sys.modules, {"approval.prompt": host}):
            self.assertFalse(review_host.authorize_disclosure(digest, routes))
        request.assert_called_once()
        visible_message = request.call_args.args[0]
        self.assertIn("artifact contents and recorded check statuses", visible_message)
        self.assertIn(digest, visible_message)
        self.assertLess(visible_message.index("custom:fixture / primary"), visible_message.index("custom:backup / secondary"))
        self.assertIn("This request only", visible_message)
        self.assertIn("does not approve the work or a release", visible_message)
        self.assertIsNone(request.call_args.kwargs.get("remember_key"))


if __name__ == "__main__":
    unittest.main()
