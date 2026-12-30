"""Major-plan approval through the real workflow, chat-command, and hook handlers."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engine.review_judge import Binding
from engine.state import State

_HERMES_INSTALLED = importlib.util.find_spec("agent") is not None
if _HERMES_INSTALLED:
    from engine.host import flag_attachments
    from engine.integration import command_handler, workflow_tool


@unittest.skipUnless(_HERMES_INSTALLED, "requires the installed Hermes host package")
class MajorPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.state = State(Path(tmp) / "state.sqlite3")
        for session in ("owner", "other"):
            self.state.session_controls.set(session, "orchestration", True)
        self.enterContext(patch("engine.integration.profile_state", return_value=self.state))
        self.enterContext(patch("engine.host.profile_state", return_value=self.state))
        self.enterContext(patch("engine.review_host.require_plan_transport"))
        # The test does not need a live subagent parent or provider.
        self.enterContext(patch.dict("sys.modules", {
            "agent.delegation_backends": SimpleNamespace(pinned_backend=lambda _: None),
            "agent.subagent_lifecycle": SimpleNamespace(get_active_subagent_parent=lambda: None),
        }))
        self.plan = "Scope: update the importer.\nTasks: add parser tests, then implement.\nProof: run parser tests."

    def tool(self, action, *, session="owner", **fields):
        return json.loads(workflow_tool({"action": action, **fields}, session_id=session))

    def chat(self, argument, session="owner"):
        return command_handler(argument, session_id=session)

    def delegate(self, session="owner", action="spawn"):
        return flag_attachments(tool_name="delegate_task", args={"action": action}, session_id=session)

    def draft(self, text=None):
        result = self.tool("plan_draft", artifact_text=text or self.plan)
        self.assertTrue(result["ok"], result)
        return result["plan"]

    def judge(self, version, decision="pass", consent=True):
        with patch("engine.review_host.main_binding", return_value=Binding("custom:fixture", "fixture", None)), \
             patch("engine.review_host.authorize_disclosure", return_value=consent) as authorize, \
             patch("engine.review_host.invoke", return_value=json.dumps({"decision": decision, "reason": "Plan review fixture"})) as invoke:
            result = self.tool("plan_judge", plan_version=version)
        return result, authorize, invoke

    def test_judge_then_chat_approval_then_delegate(self):
        intake = self.tool("work_setup", signals=["project", "multi_step"])
        self.assertTrue(intake["ok"])
        hold = self.delegate()
        self.assertIsNotNone(hold, "Major intake must hold delegation before draft/approval")
        self.assertEqual("block", hold["action"])
        self.assertIn("intake is pending", self.tool("create", workflow="feature", artifact="a" * 64)["error"])
        self.assertIsNone(self.delegate(action="list"))
        self.assertIsNone(self.delegate(session="other"))
        current = self.draft()
        version = current["version"]
        self.assertIn(self.plan, self.chat("plan"))
        self.assertIn("needs a passing", self.chat(f"plan approve {version}"))
        self.assertFalse(self.tool("plan_approve", plan_version=version)["ok"])
        reviewed, authorize, invoke = self.judge(version)
        self.assertEqual("pass", reviewed["plan"]["judge"]["decision"])
        authorize.assert_called_once()
        messages = invoke.call_args.args[1]
        self.assertEqual(self.plan, messages[1]["content"])
        self.assertIn("requires a concrete parent-owned task runnable while workers run", messages[0]["content"])
        self.assertEqual("block", self.delegate()["action"])
        self.assertIn("No active", self.chat(f"plan approve {version}", session="other"))
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertIsNone(self.delegate())

    def test_routing_off_still_requires_judge_and_owner_for_a_parent_only_plan(self):
        self.state.save_policy(0, {
            "aliases": {"reviewer": {"provider": "custom:fixture", "model": "fixture", "judge_only": True}},
            "review": {"mode": "required", "primary_alias": "reviewer", "required_workflows": ["feature"]},
        })
        self.chat("routing off")
        self.chat("gates on")
        version = self.draft(self.plan + "\nThe main agent owns every task.")["version"]
        self.assertIn("needs a passing", self.chat(f"plan approve {version}"))
        reviewed, authorize, invoke = self.judge(version)
        self.assertEqual("pass", reviewed["plan"]["judge"]["decision"])
        authorize.assert_called_once()
        invoke.assert_called_once()
        rubric = invoke.call_args.args[1][0]["content"]
        self.assertIn("Routing is off", rubric)
        self.assertNotIn("while workers run", rubric)
        self.assertFalse(self.tool("create", workflow="feature", artifact="a" * 64)["ok"])
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        text = "Fixture artifact: importer handles empty rows."
        digest = sha256(text.encode()).hexdigest()
        run = self.tool("create", workflow="feature", artifact=digest)
        self.assertTrue(run["ok"], run)
        for action in ("start", "submit"):
            run = self.tool(action, run_id=run["id"], version=run["version"])
            self.assertTrue(run["ok"], run)
        blocked = self.tool("complete", run_id=run["id"], version=run["version"])
        self.assertIn("requires a passing Orchestra Workflow Judge", blocked["error"])
        with (patch("engine.review_host.main_binding", return_value=None),
              patch("engine.review_host.authorize_disclosure", return_value=True) as authorize_artifact,
              patch("engine.review_host.invoke", return_value='{"decision":"pass","reason":"Fixture reviewed"}') as invoke_artifact):
            run = self.tool("judge", run_id=run["id"], version=run["version"], artifact=digest, artifact_text=text)
        self.assertTrue(run["ok"], run)
        authorize_artifact.assert_called_once()
        invoke_artifact.assert_called_once()
        done = self.tool("complete", run_id=run["id"], version=run["version"])
        self.assertEqual("complete", done["state"])
        self.assertEqual(digest, done["evidence"]["judge_verdict"]["artifact"])
        self.assertIsNone(done["evidence"]["approval"])
        self.assertIn("Session routing: off", self.chat("status"))
        self.assertIn("routing is off", self.delegate()["message"])
        self.assertTrue(self.tool("plan_finish", plan_version=version)["ok"])

    def test_gates_off_skips_judge_but_not_owner_and_revision_invalidates(self):
        self.chat("gates off")
        version = self.draft()["version"]
        result, authorize, invoke = self.judge(version)
        self.assertIn("Judge gates are off", result["error"])
        authorize.assert_not_called()
        invoke.assert_not_called()
        self.assertEqual("block", self.delegate()["action"])
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertIsNone(self.delegate())
        new = self.draft(self.plan + "\nRevised scope.")
        self.assertNotEqual(version, new["version"])
        self.assertIsNone(new["judge"])
        self.assertIn("changed", self.chat(f"plan approve {version}"))
        self.assertEqual("block", self.delegate()["action"])
        self.assertIn("Approved", self.chat(f"plan approve {new['version']}"))
        self.assertIsNone(self.delegate())

    def test_minor_does_not_open_major_intake(self):
        self.assertTrue(self.tool("work_setup", signals=["project", "quick"])["ok"])
        self.assertIsNone(self.delegate())
        self.assertIn("No active", self.chat("plan"))

    def test_project_directory_is_pinned_to_approved_version_and_required_before_dispatch(self):
        from engine.projects import ProjectsDirectory

        projects = ProjectsDirectory(self.state)
        root = self.state.path.parent / "project root"
        other = root.with_name("later root")
        projects.save(str(root))
        self.chat("gates off")
        self.assertTrue(self.tool("work_setup", signals=["project"])["ok"])
        drafted = self.tool("plan_draft", artifact_text=self.plan, project_name="Import Tools")
        self.assertTrue(drafted["ok"], drafted)
        version = drafted["plan"]["version"]
        folder = root / "Import Tools"
        self.assertIn(str(folder), self.chat("plan"))
        self.assertFalse(self.tool("plan_scaffold", plan_version=version)["ok"])
        self.assertFalse(root.exists())
        projects.save(str(other))
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertIn("scaffold", self.delegate()["message"])
        self.assertFalse(self.tool("plan_scaffold", plan_version=version, session="other")["ok"])
        result = self.tool("plan_scaffold", plan_version=version)
        self.assertTrue(result["ok"], result)
        self.assertEqual(str(folder / "AGENTS.md"), result["project"]["agents_md"])
        self.assertTrue((folder / "AGENTS.md").is_file())
        self.assertFalse((folder / ".git").exists())
        self.assertFalse(other.exists())
        self.assertIsNone(self.delegate())
        self.assertTrue(self.tool("plan_finish", plan_version=version)["ok"])
        replacement = self.draft()
        self.assertNotIn("project", replacement)

    def test_review_includes_the_exact_scaffold_target_and_changes_invalidate_it(self):
        from engine.projects import ProjectsDirectory

        projects = ProjectsDirectory(self.state)
        root = self.state.path.parent / "projects"
        projects.save(str(root))
        draft = self.tool("plan_draft", artifact_text=self.plan, project_name="Alpha")["plan"]
        reviewed, _, invoke = self.judge(draft["version"])
        self.assertTrue(reviewed["ok"], reviewed)
        text = invoke.call_args.args[1][1]["content"]
        self.assertEqual(f"Projects directory target: {root / 'Alpha'}\n\n{self.plan}", text)
        self.assertIn(text, self.chat("plan"))
        revised = self.tool("plan_draft", artifact_text=self.plan, project_name="Beta")["plan"]
        self.assertNotEqual(draft["version"], revised["version"])
        self.assertIsNone(revised["judge"])
        self.assertIn("changed", self.chat(f"plan approve {draft['version']}"))

    def test_undisclosed_or_rejected_draft_stays_held(self):
        version = self.draft()["version"]
        refused, _, invoke = self.judge(version, consent=False)
        self.assertIn("disclosure was not authorized", refused["error"])
        invoke.assert_not_called()
        result, _, _ = self.judge(version, decision="rework")
        self.assertEqual("rework", result["plan"]["judge"]["decision"])
        self.assertIn("needs a passing", self.chat(f"plan approve {version}"))
        self.assertFalse(self.tool("plan_finish", plan_version=version)["ok"])
        self.assertEqual("block", self.delegate()["action"])

    def test_turning_gates_back_on_requires_review_then_fresh_approval(self):
        self.chat("gates off")
        version = self.draft()["version"]
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertIsNone(self.delegate())
        self.chat("gates on")
        self.assertEqual("block", self.delegate()["action"])
        result, _, _ = self.judge(version)
        self.assertFalse(result["plan"]["approved"])
        self.assertEqual("block", self.delegate()["action"])
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertTrue(self.tool("plan_finish", plan_version=version)["ok"])
        self.assertIn("No active", self.chat("plan"))
        self.assertTrue(self.tool("work_setup", signals=["project"])["ok"])
        self.assertEqual("block", self.delegate()["action"])

    def test_slash_judge_transports_choice_but_does_not_approve_plan(self):
        version = self.draft()["version"]
        prompts = []

        def choose(message, choices):
            prompts.append(message)
            self.assertIn("custom:fixture / fixture", message)
            self.assertIn("does not approve", message)
            return "send"

        with patch("engine.review_host.main_binding", return_value=Binding("custom:fixture", "fixture", None)), \
             patch("engine.review_host.invoke", return_value='{"decision":"pass","reason":"Reviewed"}') as invoke:
            reply = command_handler(f"plan review {version}", session_id="owner", ask_choice=choose)
        self.assertIn("pass — Reviewed", reply)
        self.assertEqual(1, len(prompts))
        invoke.assert_called_once()
        self.assertEqual("block", self.delegate()["action"])
        self.assertIn("Approved", self.chat(f"plan approve {version}"))
        self.assertIsNone(self.delegate())

    def test_approval_resumes_once_and_only_in_the_owning_chat(self):
        self.chat("gates off")
        version = self.draft()["version"]
        queued = []

        def inject(content, *, role, session_key):
            self.assertIsNone(self.delegate())
            queued.append((content, role, session_key))
            return True

        for owner in ("other", "owner", "owner"):
            command_handler(f"plan approve {version}", session_id=owner,
                            session_key=f"chat:{owner}", inject_message=inject)
        self.assertEqual(1, len(queued))
        self.assertIn(version, queued[0][0])
        self.assertEqual(("orchestra", "chat:owner"), queued[0][1:])
