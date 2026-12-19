"""Run under a Hermes interpreter with ORCHESTRA_HOST_SMOKE=1 (never the live home)."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("ORCHESTRA_HOST_SMOKE") == "1", "requires Hermes and a scratch profile")
class HostSmoke(unittest.TestCase):
    def test_dashboard_auth_cas_and_provider_share_profile_store(self):
        from agent.delegation_provider import DelegationRouteError
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from hermes_cli import web_server
        from hermes_cli.plugin_host_http_auth import with_hosted_admission

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                spec = importlib.util.spec_from_file_location("orchestra_smoke_api", ROOT / "dashboard" / "plugin_api.py")
                assert spec is not None and spec.loader is not None
                api = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = api
                self.addCleanup(sys.modules.pop, spec.name, None)
                spec.loader.exec_module(api)
                app = FastAPI()
                app.include_router(api.router)
                with patch.object(web_server, "_SESSION_TOKEN", "orchestra-smoke-session"), TestClient(app) as local:
                    self.assertEqual(401, local.get("/overview").status_code)
                    first = local.get("/overview", headers={
                        web_server._SESSION_HEADER_NAME: "orchestra-smoke-session",
                    })
                    self.assertEqual("no-store", first.headers.get("cache-control"))
                    self.assertEqual(0, first.json()["revision"])
                with TestClient(with_hosted_admission(app, False)) as anon:
                    self.assertEqual(401, anon.get("/overview").status_code)
                    self.assertEqual(401, anon.put("/policy", json={}).status_code)
                with TestClient(with_hosted_admission(app, True)) as client:
                    self.assertEqual(0, client.get("/overview").json()["revision"])
                    policy = {"enabled": True, "aliases": {"worker": {"provider": "custom:isolated", "model": "test-model"}},
                              "roles": {"scout": ["worker"]}}
                    self.assertEqual(1, client.put("/policy", json={"revision": 0, "policy": policy}).json()["revision"])
                    self.assertEqual(409, client.put("/policy", json={"revision": 0, "policy": {}}).status_code)
                    self.assertEqual(422, client.put("/policy", json={"revision": 1, "policy": {"bad": True}}).status_code)
                    self.assertEqual(415, client.put("/policy", content=b"{}").status_code)
                    headers = {"Content-Type": "application/json"}
                    self.assertEqual(422, client.put("/policy", headers=headers,
                                                    content=b'{"revision":1,"revision":1,"policy":{}}').status_code)
                    self.assertEqual(413, client.put("/policy", headers=headers,
                                                    content=b" " * (api.MAX_BODY_BYTES + 1)).status_code)
                    self.assertEqual(1, client.get("/overview").json()["revision"])
                    from engine.host import OrchestraProvider
                    from engine.state import State
                    provider = OrchestraProvider(State(Path(home) / "plugin-data" / "orchestra" / "state.sqlite3"))
                    route = provider.route_task({"goal": "Read the fixture", "agent_role": "scout"}, {})
                    self.assertEqual(("custom:isolated", "test-model", []),
                                     (route["provider"], route["model"], route["fallback_providers"]))
                    self.assertEqual(1, client.get("/overview").json()["active"][0]["used"])
                    with self.assertRaises(DelegationRouteError):
                        provider.route_task({"goal": "Look at the image", "vision_required": True}, {})
            finally:
                reset_hermes_home_override(token)

    def test_workflow_tool_uses_host_session_and_rejects_operator_arguments(self):
        import json
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.integration import workflow_tool

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                def invoke(action, session_id="own-session", **fields):
                    return json.loads(workflow_tool({"action": action, **fields}, session_id=session_id))

                self.assertFalse(invoke("catalog", actor="operator")["ok"])
                self.assertFalse(invoke("catalog", version=7)["ok"])
                proposal = invoke("create", workflow="feature", artifact="f" * 64)
                self.assertTrue(proposal["ok"], proposal)
                self.assertFalse(invoke("get", session_id="other-session", run_id=proposal["id"])["ok"])
                self.assertFalse(invoke("approve", run_id=proposal["id"], version=1)["ok"])
                started = invoke("start", run_id=proposal["id"], version=1)
                submitted = invoke("submit", run_id=proposal["id"], version=started["version"])
                self.assertEqual("verifying", submitted["state"])
                self.assertFalse(invoke("request_review", run_id=proposal["id"], version=submitted["version"])["ok"])
            finally:
                reset_hermes_home_override(token)

    def test_attachment_hook_never_guesses_backend_without_active_parent(self):
        from types import SimpleNamespace
        from engine.host import flag_attachments

        args = {"tasks": [{"goal": "Describe the diagram", "images": ["diagram.png"]}]}
        with patch("agent.subagent_lifecycle.get_active_subagent_parent", return_value=None), \
             patch("agent.delegation_backends.saved_backend", return_value="orchestra"):
            self.assertIsNone(flag_attachments(tool_name="delegate_task", args=args))
        with patch("agent.subagent_lifecycle.get_active_subagent_parent",
                   return_value=SimpleNamespace(_delegation_backend="orchestra")):
            directive = flag_attachments(tool_name="delegate_task", args=args)
            self.assertEqual("modify", directive["action"])
            self.assertTrue(directive["args"]["tasks"][0]["vision_required"])
        with patch("agent.subagent_lifecycle.get_active_subagent_parent",
                   return_value=SimpleNamespace(_delegation_backend="default")):
            self.assertIsNone(flag_attachments(tool_name="delegate_task", args=args))

    def test_engine_source_change_is_reloaded_without_reimporting_dashboard(self):
        import importlib.util
        import shutil
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from hermes_cli.plugin_host_http_auth import with_hosted_admission

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            copy = root / "plugin"
            (copy / "dashboard").mkdir(parents=True)
            shutil.copy2(ROOT / "dashboard" / "plugin_api.py", copy / "dashboard" / "plugin_api.py")
            shutil.copytree(ROOT / "engine", copy / "engine", ignore=shutil.ignore_patterns("__pycache__"))
            token = set_hermes_home_override(str(home))
            module_name = "hermes_dashboard_plugin_orchestra_reload_probe"
            try:
                spec = importlib.util.spec_from_file_location(module_name, copy / "dashboard" / "plugin_api.py")
                if spec is None or spec.loader is None:
                    self.fail("Could not build dashboard probe spec")
                api = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = api
                spec.loader.exec_module(api)
                app = FastAPI()
                app.include_router(api.router)
                source = copy / "engine" / "workflow.py"
                original = source.read_text(encoding="utf-8")
                copied = original.replace('title="Investigate"', 'title="Copied probe"', 1)
                self.assertNotEqual(original, copied)
                source.write_text(copied, encoding="utf-8")
                with TestClient(with_hosted_admission(app, True)) as client:
                    first = client.get("/overview")
                    self.assertEqual(200, first.status_code)
                    self.assertEqual("Copied probe", first.json()["workflows"][0]["title"])
                    def engine_names():
                        found = set()
                        for name, module in list(sys.modules.items()):
                            if not name.startswith(api._ENGINE_PREFIX):
                                continue
                            origin = getattr(module, "__file__", None)
                            try:
                                inside = bool(origin) and Path(str(origin)).resolve().is_relative_to(copy.resolve())
                            except (OSError, RuntimeError, ValueError):
                                inside = False
                            if inside:
                                found.add(name)
                        return found

                    before = engine_names()
                    self.assertTrue(before)
                    changed = copied.replace('title="Copied probe"', 'title="Reloaded"', 1)
                    self.assertNotEqual(copied, changed)
                    source.write_text(changed, encoding="utf-8")
                    second = client.get("/overview")
                    self.assertEqual(200, second.status_code)
                    self.assertEqual("Reloaded", second.json()["workflows"][0]["title"])
                    after = engine_names()
                    self.assertTrue(after)
                    self.assertTrue(before.isdisjoint(after))
            finally:
                reset_hermes_home_override(token)
                for name, module in list(sys.modules.items()):
                    origin = getattr(module, "__file__", None)
                    try:
                        inside = bool(origin) and Path(str(origin)).resolve().is_relative_to(copy.resolve())
                    except (OSError, RuntimeError, ValueError):
                        inside = False
                    if name == module_name or inside:
                        sys.modules.pop(name, None)
