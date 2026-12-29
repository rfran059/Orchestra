"""Pin the public Hermes registration surface without loading Hermes."""

import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from ruamel.yaml import YAML


ROOT = Path(__file__).resolve().parents[1]
TOOL = "orchestra_workflow"
HOOK = "pre_tool_call"
SKILL = ROOT / "skills" / "workflow" / "SKILL.md"


class RecordingContext:
    """Admit only the forms used by Orchestra, with Hermes's parameter names."""

    def __init__(self):
        self.calls = []

    def register_delegation_provider(self, provider):
        self.calls.append(("provider", (provider,)))

    def register_skill(self, name, path, description=""):
        self.calls.append(("skill", (name, path)))

    def register_tool(self, name, toolset, schema, handler):
        self.calls.append(("tool", (name, toolset, schema, handler)))

    def register_hook(self, hook_name, callback):
        self.calls.append(("hook", (hook_name, callback)))

    def register_command(self, name, handler, description="", args_hint=""):
        self.calls.append(("slash", (name, handler)))

    def register_cli_command(self, name, help, setup_fn, handler_fn=None):
        self.calls.append(("cli", (name, setup_fn, handler_fn)))


def registration_calls(*, ensure_goal=None):
    # Exercise Orchestra's real package and adapters. Only imports owned by
    # Hermes are stubbed; reading profile state during registration must fail.
    agent = ModuleType("agent")
    agent.__path__ = []
    delegation = ModuleType("agent.delegation_provider")
    delegation.DelegationProvider = type("DelegationProvider", (), {})
    delegation.DelegationRouteError = type("DelegationRouteError", (Exception,), {})
    constants = ModuleType("hermes_constants")
    for name in ("get_hermes_home", "mkdir_under_hermes_home"):
        setattr(constants, name, Mock(side_effect=AssertionError("Registration must not access a Hermes home")))
    spec = importlib.util.spec_from_file_location(
        "_orchestra_registration_fixture", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)],
    )
    entry = importlib.util.module_from_spec(spec)
    ctx = RecordingContext()
    if ensure_goal is not None:
        ctx.ensure_session_goal = ensure_goal
    with patch.dict(sys.modules, {"agent": agent, delegation.__name__: delegation,
                                  constants.__name__: constants, spec.name: entry}):
        spec.loader.exec_module(entry)
        entry.register(ctx)
    constants.get_hermes_home.assert_not_called()
    constants.mkdir_under_hermes_home.assert_not_called()
    return entry, ctx.calls


class RegistrationContractTests(unittest.TestCase):
    def test_slash_switches_isolate_sessions_and_keep_profile_policy_unchanged(self):
        entry, _ = registration_calls()
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            state = entry.command_handler.__globals__["profile_state"].__globals__["State"](directory / "state.sqlite3")
            with patch.dict(entry.command_handler.__globals__, {"profile_state": lambda: state}):
                command = entry.command_handler
                baseline = state.read_policy_snapshot()
                for owner in ("chat-a", "chat-b"):
                    status = command("status", session_id=owner)
                    self.assertIn("Session orchestration: off", status)
                    self.assertIn("Session routing: on", status)
                    self.assertIn("Judge gates: on", status)
                self.assertFalse(state.session_controls.path.exists())
                self.assertIn("Session orchestration: off", command("routing on", session_id="chat-a"))
                self.assertIn("Session routing: on", command("on", session_id="chat-a"))
                self.assertIn("Session orchestration: off", command("status", session_id="chat-b"))
                self.assertIn("Judge gates: off", entry.command_handler("gates off", session_id="chat-b"))
                self.assertIn("Judge gates: on", command("status", session_id="chat-a"))
                self.assertIn("Session orchestration: off", command("reset", session_id="chat-a"))
                self.assertIn("Session routing: on", command("status", session_id="chat-a"))
                self.assertIn("Session routing: off", command("routing off", session_id="chat-b"))
                self.assertIn("Session routing: off", command("on", session_id="chat-b"))
                self.assertIn("requires a Hermes chat session", command("off"))
                self.assertIn("Session orchestration: on", command("status", session_id="chat-b"))
                self.assertEqual(state.read_policy_snapshot(), baseline)

    def test_work_setup_recommends_independent_tools_without_accessing_profile(self):
        _, calls = registration_calls()
        _, _, schema, handler = dict(calls)["tool"]
        cases = [
            ([], (False, False, False)),
            (["project", "quick"], (False, False, False)),
            (["project"], (True, False, False)),
            (["project", "iterate"], (True, True, False)),
            (["goal"], (False, True, False)),
            (["multi_step"], (False, False, True)),
            (["project", "quick", "goal", "multi_step"], (False, True, True)),
            (["project", "iterate", "multi_step"], (True, True, True)),
        ]
        for signals, expected in cases:
            with self.subTest(signals=signals):
                result = json.loads(handler({"action": "work_setup", "signals": signals}))
                self.assertEqual(result, {"ok": True, "advisory": True,
                                          "agents_md_scope": "durable_repository_guidance_only",
                                          **dict(zip(("agents_md", "goal", "task_list"), expected))})
        self.assertIn("work_setup", schema["parameters"]["properties"]["action"]["enum"])

    def test_work_setup_uses_three_step_threshold_and_returns_native_calls_without_claiming_writes(self):
        _, calls = registration_calls()
        _, _, _, handler = dict(calls)["tool"]
        request = {"action": "work_setup", "signals": ["project", "iterate", "multi_step"],
                   "goal_text": "Produce a passing import fixture within the approved checkout."}
        steps = ["Inspect fixtures", "Implement the parser", "Run the import tests"]
        short = json.loads(handler({**request, "steps": steps[:2]}))
        self.assertTrue(short["ok"], short)
        self.assertFalse(short["task_list"])
        setup = json.loads(handler({**request, "steps": steps}))
        self.assertTrue(setup["ok"], setup)
        self.assertTrue(setup["goal"] and setup["task_list"])
        native = setup["native_planning"]
        self.assertEqual("unsupported", native["goal"]["status"])
        self.assertFalse(native["goal"]["changed"])
        self.assertEqual("native_tool_call", native["task_list"]["status"])
        self.assertFalse(native["task_list"]["changed"])
        call = native["task_list"]["call"]
        self.assertEqual("todo_list", call["name"])
        self.assertTrue(call["arguments"]["merge"])
        self.assertEqual(steps, [item["content"] for item in call["arguments"]["todos"]])

    def test_native_goal_call_is_deferred_until_exact_major_plan_approval(self):
        ensure = Mock(return_value={"status": "created", "changed": True, "kickoff_queued": False})
        entry, calls = registration_calls(ensure_goal=ensure)
        handler = dict(calls)["tool"][3]
        owner = "chat-native-goal"
        text = "Prove stable imports\nverify: test logs\nscope: fixture only\nstop when: proof is blocked"
        request = {"action": "work_setup", "signals": ["iterate", "project"], "goal_text": text}
        with TemporaryDirectory() as temporary:
            state = entry.command_handler.__globals__["profile_state"].__globals__["State"](Path(temporary) / "state.sqlite3")
            with patch.dict(entry.command_handler.__globals__, {"profile_state": lambda: state}):
                entry.command_handler("on", session_id=owner)
                entry.command_handler("gates off", session_id=owner)
                before = json.loads(handler(request, session_id=owner))
                self.assertEqual("pending_plan", before["native_planning"]["goal"]["status"])
                self.assertIsNone(before["native_planning"]["goal"]["command"])
                ensure.assert_not_called()
                draft = json.loads(handler({"action": "plan_draft", "artifact_text": text}, session_id=owner))
                version = draft["plan"]["version"]
                entry.command_handler(f"plan approve {version}", session_id=owner)
                after = json.loads(handler(request, session_id=owner))
                self.assertEqual("created", after["native_planning"]["goal"]["status"])
                self.assertFalse(after["native_planning"]["goal"]["kickoff_queued"])
                ensure.assert_called_once_with(owner, text)

    def test_unsupported_host_does_not_offer_goal_command_before_major_plan_approval(self):
        entry, calls = registration_calls()
        handler = dict(calls)["tool"][3]
        owner = "chat-native-goal-stock"
        text = "Verify the imported mesh without changing production."
        request = {"action": "work_setup", "signals": ["project", "iterate"], "goal_text": text}
        with TemporaryDirectory() as temporary:
            state = entry.command_handler.__globals__["profile_state"].__globals__["State"](Path(temporary) / "state.sqlite3")
            with patch.dict(entry.command_handler.__globals__, {"profile_state": lambda: state}):
                entry.command_handler("on", session_id=owner)
                entry.command_handler("gates off", session_id=owner)
                goal = json.loads(handler(request, session_id=owner))["native_planning"]["goal"]
                self.assertEqual("pending_plan", goal["status"])
                self.assertIsNone(goal["command"])
                draft = json.loads(handler({"action": "plan_draft", "artifact_text": text}, session_id=owner))
                entry.command_handler(f"plan approve {draft['plan']['version']}", session_id=owner)
                goal = json.loads(handler(request, session_id=owner))["native_planning"]["goal"]
                self.assertEqual("unsupported", goal["status"])
                self.assertEqual("/goal -- " + text, goal["command"])

    def test_work_setup_rejects_missing_or_unrecognized_signals_and_run_fields(self):
        _, calls = registration_calls()
        _, _, _, handler = dict(calls)["tool"]
        for fields in ({}, {"signals": "project"}, {"signals": ["other"]}, {"signals": [True]},
                       {"signals": ["quick"]}, {"signals": [], "run_id": "x"},
                       {"signals": ["project"], "target": "one-session task"},
                       {"signals": ["goal"], "goal": "one-session outcome"},
                       {"signals": ["project"], "project_dir": "session-checkout"}):
            with self.subTest(fields=fields):
                self.assertFalse(json.loads(handler({"action": "work_setup", **fields}))["ok"])
        self.assertFalse(json.loads(handler({"action": "catalog", "signals": []}))["ok"])

    def test_manifest_declares_only_the_reviewed_tool_and_hook(self):
        manifest = YAML(typ="safe").load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
        self.assertEqual("orchestra", manifest["name"])
        self.assertEqual([TOOL], manifest["provides_tools"])
        self.assertEqual([HOOK], manifest["provides_hooks"])

    def test_entrypoint_registers_only_the_reviewed_surface(self):
        entry, calls = registration_calls()
        self.assertCountEqual([kind for kind, _ in calls], ["provider", "skill", "tool", "hook", "slash", "slash", "cli"])
        args = dict(calls)
        (provider,) = args["provider"]
        self.assertEqual("orchestra", provider.name)
        self.assertIsInstance(provider, entry.OrchestraProvider)
        skill_name, skill_path = args["skill"]
        self.assertEqual(("workflow", SKILL), (skill_name, skill_path))
        self.assertTrue(SKILL.is_file(), "The registered skill must ship with the plugin")
        tool_name, toolset, schema, handler = args["tool"]
        self.assertEqual((TOOL, "orchestra", TOOL), (tool_name, toolset, schema["name"]))
        self.assertEqual(entry.TOOL_SCHEMA, schema)
        self.assertTrue(json.loads(handler({"action": "catalog"}))["ok"])
        hook, callback = args["hook"]
        self.assertEqual(HOOK, hook)
        self.assertIs(entry.session_tool_guard, callback)
        commands = dict(args for kind, args in calls if kind == "slash")
        self.assertEqual({"orchestra", "orchestrate"}, set(commands))
        self.assertIs(commands["orchestra"], commands["orchestrate"])
        help_text = commands["orchestra"]("help")
        self.assertIn("/orchestra plan", help_text)
        self.assertIn("/orchestra gates", help_text)
        self.assertIn("/orchestra routing", help_text)
        self.assertIn("/orchestra afk", help_text)
        self.assertNotIn("`/gates`", help_text)
        name, setup, handler = args["cli"]
        self.assertEqual("orchestra", name)
        self.assertTrue(callable(setup))
        self.assertTrue(callable(handler))
