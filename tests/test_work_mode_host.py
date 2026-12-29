"""Exercise Orchestra worker work modes through the real authority host overlay."""

import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from engine.major_plan import MajorPlans
from engine.projects import ProjectsDirectory
from engine.state import State


def _require_worker_runtime():
    return os.environ.get("ORCHESTRA_REQUIRE_WORKER_RUNTIME") == "1"


@unittest.skipUnless(os.environ.get("ORCHESTRA_HOST_SMOKE") == "1", "requires Hermes and a scratch profile")
class WorkModeHostTests(unittest.TestCase):
    def test_bound_work_modes_route_through_host_authority_before_any_debit(self):
        from agent.delegation_registry import register_provider, restore_registration
        from agent.subagents import routes
        from engine.host import OrchestraProvider, _worker_authority_supported, _worker_no_tools_supported
        from hermes_constants import hermes_home_key, reset_hermes_home_override, set_hermes_home_override
        from hermes_logging import _reset_queued_handlers

        self.assertTrue(_worker_authority_supported())
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # AIAgent's process-level log handlers keep Windows lock files open after close().
        self.addCleanup(_reset_queued_handlers)
        home = tmp / "profile"
        home.mkdir()
        token = set_hermes_home_override(home)
        self.addCleanup(reset_hermes_home_override, token)
        store = State(home / "plugin-data" / "orchestra" / "state.sqlite3", clock=lambda: 30_000_000)
        store.upgrade_admission_storage()
        store.upgrade_bound_start_storage()
        store.session_controls.set("chat", "orchestration", True)
        store.session_controls.set("chat", "routing", True)
        store.session_controls.set("chat", "gates", False)
        selector, model = "custom:fixture", "Exact-Model"
        binding = (selector, model, "chat_completions")

        def identify(name):
            return {"status": "named", "selector": name} if name == selector else None

        store.save_policy(0, {
            "enabled": True,
            "roles": {"scout": ["primary"]},
            "aliases": {"primary": {"provider": selector, "model": model, "request_limit": 5}},
        }, identify=identify)
        projects_root = tmp / "projects"
        projects_root.mkdir()
        ProjectsDirectory(store).save(str(projects_root))
        plans = MajorPlans(store)
        plans.begin("chat")
        plan = plans.draft("chat", "Inspect an approved project.\nVerify with fixtures.", project_name="Scout Project")
        plans.approve("chat", plan["version"])
        root = Path(plans.scaffold("chat", plan["version"])["directory"])
        provider = OrchestraProvider(store)
        scope = hermes_home_key()
        register_provider(provider, scope=scope)
        self.addCleanup(lambda: restore_registration(provider.name, provider, None, scope=scope))
        config = {
            "backend": "orchestra",
            "backends": {"orchestra": {"admission_protocol": "bound-start-v1"}},
            "providers": {"fixture": {
                "base_url": "http://127.0.0.1:1/v1", "api_key": "fixture-only", "api_mode": "chat_completions",
            }},
        }
        surface = {"web_search", "web_extract", "read_file", "search_files"}

        def resolve(parent, task):
            with (patch("hermes_cli.runtime_provider.load_config", return_value=config),
                  patch("agent.subagents.progress._resolve_workspace_hint", return_value=None),
                  patch("terminal_backends.workspace_paths._authoritative_workspace_root", return_value=None),
                  patch("hermes_cli.projects_db.list_profile_projects", return_value=[])):
                resolved, error = routes.resolve_task_routes([task], config, parent)
            self.assertIsNone(error)
            route, = resolved
            return route

        parent = SimpleNamespace(session_id="chat", _delegation_backend="orchestra", cwd=str(root),
                                 valid_tool_names=surface)
        if _require_worker_runtime():
            self.assertTrue(_worker_no_tools_supported(), "prepared host is missing the text-only worker profile")
        if _worker_no_tools_supported():
            text_only = resolve(parent, {"goal": "Compare the supplied excerpts"})
            self.assertIsNone(text_only.error, text_only.error)
            self.assertEqual(("no_tools", None), (text_only.execution_profile, text_only.execution_root))
            self.assertIsNotNone(text_only.bound_start)
            self.assertIsNotNone(text_only.worker_authority)
            self.assertEqual(frozenset(), text_only.worker_authority.allowed_tools)
            self._verify_text_worker(text_only, root)
        web = resolve(parent, {"goal": "Research public sources", "work_mode": "web_scout"})
        self.assertIsNone(web.error, web.error)
        self.assertEqual(("web", None), (web.execution_profile, web.execution_root))
        self.assertEqual("web", web.worker_authority.profile)
        self.assertEqual(frozenset({"web_search", "web_extract"}), web.worker_authority.allowed_tools)
        self.assertIsNotNone(web.bound_start)
        repo = resolve(parent, {"goal": "Inspect the approved project", "work_mode": "repo_scout"})
        self.assertIsNone(repo.error, repo.error)
        self.assertEqual("repo_read", repo.execution_profile)
        self.assertEqual(root.resolve(), Path(repo.execution_root).resolve())
        self.assertEqual(root.resolve(), repo.worker_authority.root)
        self.assertEqual(frozenset({"read_file", "search_files"}), repo.worker_authority.allowed_tools)
        refused = resolve(parent, {"goal": "Unsupported mode", "work_mode": "shell_admin"})
        self.assertTrue(refused.error)
        self.assertIsNone(refused.bound_start)
        self.assertIsNone(refused.worker_authority)
        self.assertEqual(0, store.overview(identify=identify)["active"][0]["used"])
        # The host independently refuses a root outside its trusted workspace/projects scope.
        outside = tmp / "untrusted"
        outside.mkdir()
        other = SimpleNamespace(session_id="chat", _delegation_backend="orchestra", cwd=str(outside),
                                valid_tool_names=surface)
        denied = resolve(other, {"goal": "Inspect from an untrusted workspace", "work_mode": "repo_scout"})
        self.assertTrue(denied.error, (denied.execution_root, denied.worker_authority))
        self.assertIn("outside the host", denied.error)
        self.assertIsNone(denied.bound_start)
        self.assertIsNone(denied.worker_authority)
        self.assertEqual(0, store.overview(identify=identify)["active"][0]["used"])
        self.assertEqual([], store.route_activity(kind="route_admitted")[0])

    def _verify_text_worker(self, route, root):
        from agent.subagents.spawn import _build_children
        from agent.subagents.worker_authority import bound_worker_authority
        from agent.system_prompt import _auto_load_parts, _skills_prompt
        from run_agent import AIAgent
        from tools.calls import handle_function_call

        for method in ("connect", "connect_ex"):
            self.enterContext(patch(f"socket.socket.{method}", side_effect=AssertionError("worker fixture attempted I/O")))
        parent = AIAgent(
            model="anthropic/claude-sonnet-4.6", provider="openrouter", api_mode="chat_completions",
            api_key="fixture-only", base_url="http://127.0.0.1:1/v1", enabled_toolsets=["file", "terminal"],
            cwd=str(root), session_id="chat", quiet_mode=True, skip_context_files=True, skip_memory=True,
            save_trajectories=False,
        )
        self.addCleanup(parent.close)
        self.assertIn("read_file", parent.valid_tool_names)
        children, error = _build_children(
            [{"goal": "Compare the supplied excerpts"}], [None], [route], top_role="orchestrator", max_iterations=1,
            parent_agent=parent, live_deleg_id=None, live_writers=[],
        )
        self.assertIsNone(error, error)
        (_, _, child), = children
        self.addCleanup(child.close)
        self.assertEqual([], child.tools)
        self.assertEqual(set(), child.valid_tool_names)
        self.assertEqual("leaf", child._delegate_role)
        self.assertEqual("", _skills_prompt(child))
        self.assertEqual([], _auto_load_parts(child))
        with bound_worker_authority(child._worker_authority):
            for tool in ("read_file", "terminal", "skill_view", "delegate_task", "tool_call"):
                response = handle_function_call(tool, {}, task_id="fixture", session_id="chat")
                self.assertIn("does not allow tool", response)

    @unittest.skipUnless(_require_worker_runtime(), "requires the supervision overlay")
    def test_supervisor_coalesces_and_invalidates_exact_owner_check_in(self):
        from agent.subagents import supervision

        clock, notices = [0.0], []
        scope = {"backend": "orchestra", "owner_sid": "chat", "profile_home": "fixture-profile"}
        worker = {"delegation_id": "fixture-child", "status": "running", "goal": "Supply an offline result",
                  "dispatched_at": 0.0, "model": "fixture-model", "seconds_since_progress": 0.0,
                  "session_key": "fixture-route", "parent_session_id": "chat", "origin_ui_session_id": "fixture-ui",
                  "supervision_scope": scope, "profile_home": scope["profile_home"]}
        records = [worker]
        timer = supervision.WorkerSupervisor(clock=lambda: clock[0], list_workers=lambda: records,
                                             enqueue=notices.append, pending_probe=notices.__contains__)
        timer.tick()
        clock[0] = 899.0
        timer.tick()
        self.assertEqual([], notices)
        clock[0] = 900.0
        timer.tick()
        event, = notices
        self.assertTrue(supervision.validate_supervision_event(event, list_workers=lambda: records))
        self.assertFalse(supervision.validate_supervision_event(
            event, list_workers=lambda: records, profile_home="foreign-profile"))
        clock[0] = 1800.0
        timer.tick()
        self.assertEqual([event], notices)
        worker["status"] = "completed"
        records.append({**worker, "status": "running", "delegation_id": "new-sibling"})
        self.assertFalse(supervision.validate_supervision_event(event, list_workers=lambda: records))
