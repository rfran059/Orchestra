"""Away mode uses trusted chat ownership and never grants approval."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.state import State

_HERMES_INSTALLED = importlib.util.find_spec("agent") is not None
if _HERMES_INSTALLED:
    from engine.integration import command_handler, session_tool_guard, workflow_tool


@unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
class AwayModeTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "state.sqlite3"
        self.state = State(self.path)
        for session in ("owning-chat", "other-chat"):
            self.state.session_controls.set(session, "orchestration", True)
        self.mock_profile = self.enterContext(patch("engine.integration.profile_state", return_value=self.state))

    def chat(self, args, owner="owning-chat"):
        return command_handler(args, session_id=owner)

    def action(self, text=None, owner="owning-chat", **fields):
        args = {"action": "afk", **fields}
        if text is not None:
            args["artifact_text"] = text
        return json.loads(workflow_tool(args, session_id=owner))

    def test_command_only_activation_deduplication_and_manual_return(self):
        policy_before = self.state.read_policy_snapshot()
        self.assertIn("off", self.chat("afk status"))
        self.assertFalse(self.action("on")["ok"])
        self.assertFalse(self.action("defer: Needs a user choice")["ok"])
        self.assertIn("AFK: on", self.chat("afk"))
        self.assertTrue(self.action("defer: Needs a user choice")["ok"])
        self.assertTrue(self.action("defer: Needs  a user choice")["ok"])
        self.assertIn("1 deferred", self.chat("afk status"))
        self.assertEqual({"ok": True, "active": False, "pending": 0}, self.action(owner="other-chat"))
        self.assertNotIn("Needs a user choice", self.chat("afk off", "other-chat"))
        self.mock_profile.return_value = State(self.path)
        self.assertIn("1 deferred", self.chat("afk status"))
        self.assertIn("Needs a user choice", self.chat("afk off"))
        self.assertNotIn("Needs a user choice", self.chat("afk off"))
        self.assertEqual(policy_before, self.state.read_policy_snapshot())

    def test_complete_can_finish_without_a_run_and_returns_items_once(self):
        self.chat("afk")
        self.assertTrue(self.action("defer: Should we keep the current defaults?")["ok"])
        done = self.action("complete")
        self.assertEqual({"ok": True, "active": False, "reason": "complete",
                          "deferred": ["Should we keep the current defaults?"]}, done)
        self.assertFalse(self.action("complete")["ok"])
        self.assertIn("AFK: off", self.chat("afk status"))

    def test_hard_plan_approval_survives_away_mode(self):
        self.chat("gates off")
        self.chat("afk")
        draft = json.loads(workflow_tool({"action": "plan_draft", "artifact_text": "Change process output."},
                                        session_id="owning-chat"))
        self.assertTrue(draft["ok"], draft)
        create = {"action": "create", "workflow": "feature", "artifact": "b" * 64}
        self.assertFalse(json.loads(workflow_tool(create, session_id="owning-chat"))["ok"])
        self.assertFalse(self.action("blocked")["ok"])
        self.assertTrue(self.action("defer: Approve the exact plan in this chat.")["ok"])
        self.assertTrue(self.action()["active"])
        held = self.action("blocked")
        self.assertEqual(["Approve the exact plan in this chat."], held["deferred"])
        self.assertEqual("blocked", held["reason"])
        self.assertFalse(json.loads(workflow_tool(create, session_id="owning-chat"))["ok"])
        self.assertIn("Approved", self.chat(f"plan approve {draft['plan']['version']}"))
        self.assertTrue(json.loads(workflow_tool(create, session_id="owning-chat"))["ok"])

    def test_missing_host_owner_invalid_payload_and_master_off_never_append(self):
        self.assertIn("requires a Hermes chat", self.chat("afk", None))
        self.assertFalse(self.action("defer: Question", owner=None)["ok"])
        self.chat("afk")
        for payload in ("defer:", "defer: " + "é" * 500, "defer: a\x00b", "defer: a\nb", "approve"):
            with self.subTest(payload=payload[:30]):
                self.assertFalse(self.action(payload)["ok"])
        self.assertFalse(self.action("defer: Question", session_id="other-chat")["ok"])
        self.assertEqual(0, self.action()["pending"])
        self.assertTrue(self.action("defer: Keep the original item")["ok"])
        self.chat("off")
        self.assertFalse(self.action("defer: Must not append")["ok"])
        self.assertIn("paused", self.chat("afk status"))
        self.assertIn("Keep the original item", self.chat("afk off"))
        self.assertIn("Orchestra is off", self.chat("afk"))
        self.assertIn("AFK: off", self.chat("afk status"))

    def test_batch_with_invalid_question_or_overflow_never_drops_or_partially_appends(self):
        self.chat("afk")
        for index in range(7):
            self.assertTrue(self.action(f"defer: Existing item {index}")["ok"])
        for bad in ({"question": "Extra valid question?"}, {"question": "", "choices": ["Invalid"]}):
            questions = [{"question": "Uncommitted item?"}, bad]
            blocked = session_tool_guard(tool_name="clarify", args={"questions": questions}, session_id="owning-chat")
            self.assertEqual("block", blocked["action"])
            self.assertIn("not saved", blocked["message"])
            self.assertEqual(7, self.action()["pending"])
        self.assertTrue(self.action("defer: Last valid item")["ok"])
        self.assertTrue(self.action("defer: Last valid item")["ok"])
        self.assertFalse(self.action("defer: Item beyond capacity")["ok"])
        self.assertEqual([*(f"Existing item {i}" for i in range(7)), "Last valid item"], self.action("complete")["deferred"])
