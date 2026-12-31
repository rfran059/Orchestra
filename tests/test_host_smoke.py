"""Run under a Hermes interpreter with ORCHESTRA_HOST_SMOKE=1 (never the live home)."""

import importlib.util
import os
from pathlib import Path
import py_compile
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.host_registration_smoke import expected_delegation_readback

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("ORCHESTRA_HOST_SMOKE") == "1", "requires Hermes and a scratch profile")
class HostSmoke(unittest.TestCase):
    def test_admission_provider_groups_match_builtin_inference_aliases(self):
        from engine.admission_identity import _CANONICAL
        from hermes_cli.auth import _PROVIDER_ALIASES

        expected = {name: key for name, key in _PROVIDER_ALIASES.items() if name != key and key != "custom"}
        self.assertEqual(expected, _CANONICAL)

    def test_named_route_keeps_provider_when_parent_uses_auto_local_endpoint(self):
        from types import SimpleNamespace
        from agent.subagents import routes
        from engine.host import OrchestraProvider
        from engine.state import State
        from hermes_cli import runtime_provider
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override

        local_endpoint = "http://127.0.0.1:11434/v1"
        named_endpoint = "https://zai-fixture.invalid/v1"
        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                store = State(Path(home) / "orchestra.sqlite3")
                store.save_policy(0, {"enabled": True, "aliases": {
                    "named": {"provider": "zai", "model": "glm-fixture"},
                }, "roles": {"scout": ["named"]}})
                parent = SimpleNamespace(model="local-fixture", base_url=local_endpoint)
                backend = OrchestraProvider(store)
                store.session_controls.set("fixture", "orchestration", True)
                store.session_controls.set("fixture", "routing", True)
                # Isolate legacy credential resolution from the separate session bridge.
                legacy = SimpleNamespace(name=backend.name, route_task=lambda task, cfg: backend.route_task(
                                             {**task, "_orchestra_session_id": "fixture"}, cfg),
                                         task_parameters=backend.task_parameters)
                with (patch.object(routes, "_active_provider", return_value=legacy),
                      patch.object(runtime_provider, "_get_model_config", return_value={
                          "provider": "auto", "base_url": local_endpoint, "default": "local-fixture",
                      }), patch.dict(os.environ, {
                          "GLM_API_KEY": "test-only-placeholder-0000", "GLM_BASE_URL": named_endpoint,
                      })):
                    resolved, error = routes.resolve_task_routes([{"goal": "Return a fixture value"}], {
                        "backend": "orchestra", "fallback_providers": [{"provider": "openrouter", "model": "unused"}],
                    }, parent)
                self.assertIsNone(error)
                self.assertEqual(1, len(resolved))
                selected = resolved[0]
                self.assertIsNone(selected.error)
                self.assertEqual(("zai", "glm-fixture", named_endpoint), tuple(
                    selected.creds[field] for field in ("provider", "model", "base_url")))
                self.assertEqual([], selected.routing_cfg["fallback_providers"])
            finally:
                reset_hermes_home_override(token)

    def test_provider_health_adapter_binds_only_the_configured_selector(self):
        from engine import host
        from hermes_cli import config

        try:
            from agent.subagents import orchestra_provider_readiness as readiness
        except ImportError:
            self.assertFalse(host.provider_guard_supported())
            self.assertEqual("unknown", host.observe_provider("custom:fixture"))
            return

        snapshot = {"delegation": {"backends": {"orchestra": {"admission_protocol": "bound-start-v1"}}},
                    "providers": {"fixture": {"base_url": "http://127.0.0.1:19731/v1",
                                              "api_key": "fixture-credential", "api_mode": "chat_completions"}}}
        with (patch.object(config, "load_config_readonly", return_value=snapshot),
              patch.object(readiness, "get_model_inventory", return_value=("offline", frozenset())) as read):
            self.assertTrue(host.provider_guard_supported())
            self.assertEqual("unknown", host.observe_provider("custom:unconfigured"))
            read.assert_not_called()
            self.assertEqual("offline", host.observe_provider("custom:fixture"))
            self.assertEqual("custom:fixture", read.call_args.args[0].selector)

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
                    unauthorized = local.get("/overview")
                    self.assertEqual(401, unauthorized.status_code)
                    self.assertEqual("no-store", unauthorized.headers.get("cache-control"))
                    first = local.get("/overview", headers={
                        web_server._SESSION_HEADER_NAME: "orchestra-smoke-session",
                    })
                    self.assertEqual("no-store", first.headers.get("cache-control"))
                    self.assertEqual(0, first.json()["revision"])
                with TestClient(with_hosted_admission(app, False)) as anon:
                    denied = anon.get("/overview")
                    self.assertEqual(401, denied.status_code)
                    self.assertEqual("no-store", denied.headers.get("cache-control"))
                    self.assertEqual(401, anon.put("/policy", json={}).status_code)
                with TestClient(with_hosted_admission(app, True)) as client:
                    self.assertEqual(0, client.get("/overview").json()["revision"])
                    policy = {"enabled": True, "aliases": {"worker": {"provider": "custom:isolated", "model": "test-model"}},
                              "roles": {"scout": ["worker"]}}
                    self.assertEqual(1, client.put("/policy", json={"revision": 0, "policy": policy}).json()["revision"])
                    self.assertEqual(409, client.put("/policy", json={"revision": 0, "policy": {}}).status_code)
                    self.assertEqual(422, client.put("/policy", json={"revision": 1, "policy": {"bad": True}}).status_code)
                    duplicate = {"aliases": {
                        "one": {"provider": "z-ai", "model": "fixture"},
                        "two": {"provider": "zai", "model": "fixture"},
                    }}
                    rejected = client.put("/policy", json={"revision": 1, "policy": duplicate})
                    self.assertEqual(422, rejected.status_code)
                    self.assertIn("same provider and model", rejected.text)
                    self.assertEqual(1, client.get("/policy").json()["revision"])
                    self.assertEqual(415, client.put("/policy", content=b"{}").status_code)
                    headers = {"Content-Type": "application/json"}
                    self.assertEqual(422, client.put("/policy", headers=headers,
                                                    content=b'{"revision":1,"revision":1,"policy":{}}').status_code)
                    self.assertEqual(422, client.put("/policy", headers=headers,
                                                    content=b'{"revision":1,"policy":{"max_parallel":NaN}}').status_code)
                    self.assertEqual(422, client.put("/policy", headers=headers,
                                                    content=b'{"revision":1,"policy":{"max_parallel":Infinity}}').status_code)
                    self.assertEqual(422, client.put("/policy", headers=headers, content=b"").status_code)
                    self.assertEqual(422, client.put("/policy", headers={"Content-Type": "application/json; charset=utf-8"},
                                                    content=b'{"revision":1,"policy":{"bad":true}}').status_code)
                    self.assertEqual(413, client.put("/policy", headers=headers,
                                                    content=b" " * (api.MAX_BODY_BYTES + 1)).status_code)
                    payload = b'{"revision":0,"policy":{}}'
                    padded = b" " * (api.MAX_BODY_BYTES - len(payload)) + payload
                    self.assertEqual(409, client.put("/policy", headers=headers, content=padded).status_code)
                    self.assertEqual(1, client.get("/overview").json()["revision"])
                    from engine.host import OrchestraProvider
                    from engine.state import State
                    store = State(Path(home) / "plugin-data" / "orchestra" / "state.sqlite3")
                    store.session_controls.set("fixture", "orchestration", True)
                    store.session_controls.set("fixture", "routing", True)
                    provider = OrchestraProvider(store)
                    scope = {"_orchestra_session_id": "fixture"}
                    route = provider.route_task({**scope, "goal": "Read the fixture", "agent_role": "scout"}, {})
                    self.assertEqual(("custom:isolated", "test-model", []),
                                     (route["provider"], route["model"], route["fallback_providers"]))
                    self.assertEqual(1, client.get("/overview").json()["active"][0]["used"])
                    with self.assertRaises(DelegationRouteError):
                        provider.route_task({**scope, "goal": "Look at the image", "vision_required": True}, {})
            finally:
                reset_hermes_home_override(token)

    def test_legacy_preview_writes_nothing_until_authenticated_disabled_save(self):
        import json
        import subprocess
        from agent.delegation_provider import DelegationRouteError
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from hermes_cli import web_server
        from hermes_cli.plugin_events import dashboard_router
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.host import OrchestraProvider, profile_state

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                path = "/api/plugins/orchestra"
                app = FastAPI()
                spec = importlib.util.spec_from_file_location("orchestra_migration_api", ROOT / "dashboard/plugin_api.py")
                self.assertIsNotNone(spec)
                api = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = api
                self.addCleanup(sys.modules.pop, spec.name, None)
                spec.loader.exec_module(api)
                app.include_router(dashboard_router(api, "orchestra"), prefix=path)
                with patch.object(web_server, "_SESSION_TOKEN", "migration-fixture-session"), TestClient(app) as client:
                    client.headers[web_server._SESSION_HEADER_NAME] = "migration-fixture-session"
                    before = client.get(f"{path}/overview")
                    self.assertEqual(200, before.status_code)
                    self.assertEqual(0, before.json()["revision"])
                    self.assertEqual([], before.json()["events"])
                    files_before = sorted(Path(home).rglob("*"))
                    legacy = {"delegation": {"backend": "orchestrate", "backends": {"orchestrate": {
                        "enabled": True, "max_parallel_subagents": 7,
                        "aliases": {"first": {"provider": "custom:fixture", "model": "fixture-first"},
                                    "second": {"provider": "custom:fixture", "model": "fixture-second"}},
                        "roles": {"scout": ["second", "first"]}, "endpoint": "https://discard.invalid/v1",
                    }}}}
                    result = subprocess.run(
                        [sys.executable, "-B", str(ROOT / "scripts/migrate_orchestrate.py"), "--stdin", "json"],
                        cwd=home, env={**os.environ, "HERMES_HOME": home}, input=json.dumps(legacy),
                        text=True, capture_output=True, timeout=60, check=True,
                    )
                    draft = json.loads(result.stdout)
                    self.assertIs(draft["enabled"], False)
                    self.assertEqual(7, draft["max_parallel"])
                    self.assertEqual(["second", "first"], draft["roles"]["scout"])
                    self.assertNotIn("discard.invalid", result.stdout + result.stderr)
                    self.assertEqual(files_before, sorted(Path(home).rglob("*")))
                    persisted_before = before.json()
                    persisted_after = client.get(f"{path}/overview").json()
                    # The admission view is sampled at read time, not persisted by migration.
                    self.assertGreaterEqual(persisted_after.pop("admissions_as_of"),
                                            persisted_before.pop("admissions_as_of"))
                    self.assertEqual(persisted_before, persisted_after)

                    payload = {"revision": 0, "policy": draft}
                    with TestClient(app) as unauthenticated:
                        self.assertEqual(401, unauthenticated.put(f"{path}/policy", json=payload).status_code)
                    self.assertEqual(0, client.get(f"{path}/policy").json()["revision"])
                    saved = client.put(f"{path}/policy", json=payload)
                    self.assertEqual(200, saved.status_code, saved.text)
                    readback = client.get(f"{path}/policy")
                    self.assertEqual((200, "no-store"), (readback.status_code, readback.headers.get("cache-control")))
                    self.assertEqual({"ok": True, "revision": 1, "policy": draft,
                                      "delegation": expected_delegation_readback()}, readback.json())
                    self.assertEqual(409, client.put(f"{path}/policy", json=payload).status_code)
                    backend = OrchestraProvider(profile_state())
                    profile_state().session_controls.set("fixture", "orchestration", True)
                    profile_state().session_controls.set("fixture", "routing", False)
                    with self.assertRaisesRegex(DelegationRouteError, "routing is off"):
                        backend.route_task({"goal": "Read the migration fixture", "agent_role": "scout",
                                            "_orchestra_session_id": "fixture"}, {})
                    after = client.get(f"{path}/overview").json()
                    self.assertEqual(1, after["revision"])
                    self.assertEqual(draft, after["policy"])
                    self.assertFalse(any(counter["used"] for counter in after["active"]))
                    self.assertEqual(["policy_saved"], [item["kind"] for item in after["events"]])
            finally:
                reset_hermes_home_override(token)

    def test_workflow_tool_uses_host_session_and_rejects_operator_arguments(self):
        import json
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.integration import command_handler, workflow_tool

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                for owner in ("own-session", "other-session"):
                    command_handler("on", session_id=owner)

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

    def test_workflow_off_blocks_intake_but_not_routing_or_worker_controls(self):
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.host import flag_attachments
        from engine.integration import command_handler, workflow_tool
        import json

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                command_handler("on", session_id="chat-a")
                command_handler("on", session_id="chat-b")
                self.assertIn("Session orchestration: off", command_handler("off", session_id="chat-a"))
                # Routing defaults on independently of the workflow switch.
                for args in ({"tasks": []}, {"action": "spawn"}, {"action": "continue"}):
                    with self.subTest(routing_on=args):
                        self.assertIsNone(flag_attachments(tool_name="delegate_task", args=args, session_id="chat-a"))
                        self.assertIsNone(flag_attachments(tool_name="delegate_task", args=args, session_id="chat-b"))
                for action in ("list", "stop", "steer"):
                    self.assertIsNone(flag_attachments(tool_name="delegate_task", args={"action": action}, session_id="chat-a"))
                create = {"action": "create", "workflow": "feature", "artifact": "f" * 64}
                for args in (create, {"action": "work_setup", "signals": ["project"]}):
                    self.assertIn("off in this session", json.loads(workflow_tool(args, session_id="chat-a"))["error"])
                    accepted = json.loads(workflow_tool(args, session_id="chat-b"))
                    self.assertTrue(accepted["ok"], accepted)
                self.assertIn("intake is pending", json.loads(workflow_tool(create, session_id="chat-b"))["error"])
                self.assertIn("Session routing: off", command_handler("routing off", session_id="chat-a"))
                for args in ({"tasks": []}, {"action": "spawn"}, {"action": "continue"}):
                    with self.subTest(routing_off=args):
                        blocked = flag_attachments(tool_name="delegate_task", args=args, session_id="chat-a")
                        self.assertEqual("block", blocked["action"])
                        self.assertIn("routing is off", blocked["message"])
                for action in ("list", "stop", "steer"):
                    self.assertIsNone(flag_attachments(tool_name="delegate_task", args={"action": action}, session_id="chat-a"))
                command_handler("routing on", session_id="chat-a")
                self.assertIsNone(flag_attachments(tool_name="delegate_task", args={}, session_id="chat-a"))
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

    def test_engine_loader_is_thread_safe_and_fails_closed_on_broken_source(self):
        from concurrent.futures import ThreadPoolExecutor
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
            module_name = "hermes_dashboard_plugin_orchestra_loader_probe"
            module_name2 = "hermes_dashboard_plugin_orchestra_loader_probe_two"
            copy2 = root / "plugin-identical"
            try:
                spec = importlib.util.spec_from_file_location(module_name, copy / "dashboard" / "plugin_api.py")
                if spec is None or spec.loader is None:
                    self.fail("Could not build dashboard probe spec")
                api = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = api
                spec.loader.exec_module(api)

                def evict_probes():
                    with api._ENGINE_LOAD_LOCK:
                        for name, finder in list(api._ENGINE_FINDERS.items()):
                            if finder.directory in (copy / "engine", copy2 / "engine"):
                                api._evict_engine(name)

                self.addCleanup(evict_probes)
                with ThreadPoolExecutor(max_workers=8) as pool:
                    modules = list(pool.map(lambda _: api._modules(), range(16)))
                self.assertEqual(1, len({host.__name__ for host, _, _, _ in modules}))
                self.assertEqual(1, len({id(host) for host, _, _, _ in modules}))
                first_host = modules[0][0]
                self.assertIs(first_host, api._modules()[0])
                (copy2 / "dashboard").mkdir(parents=True)
                shutil.copy2(ROOT / "dashboard" / "plugin_api.py", copy2 / "dashboard" / "plugin_api.py")
                shutil.copytree(ROOT / "engine", copy2 / "engine", ignore=shutil.ignore_patterns("__pycache__"))
                spec2 = importlib.util.spec_from_file_location(module_name2, copy2 / "dashboard" / "plugin_api.py")
                if spec2 is None or spec2.loader is None:
                    self.fail("Could not build second dashboard probe spec")
                api2 = importlib.util.module_from_spec(spec2)
                sys.modules[module_name2] = api2
                spec2.loader.exec_module(api2)
                second_host = api2._modules()[0]
                self.assertIsNot(first_host, second_host)
                self.assertNotEqual(first_host.__name__, second_host.__name__)
                self.assertTrue(Path(second_host.__file__).resolve().is_relative_to(copy2.resolve()))
                self.assertIs(second_host, api2._modules()[0])
                self.assertIs(first_host, api._modules()[0])
                app = FastAPI()
                app.include_router(api.router)
                workflow_file = copy / "engine" / "workflow.py"
                valid = workflow_file.read_text(encoding="utf-8")
                with TestClient(with_hosted_admission(app, True)) as client:
                    original = client.get("/overview")
                    self.assertEqual(200, original.status_code)

                    # Same-size, same-mtime edit with a warm .pyc: the loader must
                    # compile source rather than trust the timestamp/size cache.
                    stat = workflow_file.stat()
                    py_compile.compile(str(workflow_file), doraise=True)
                    stale_text = valid.replace('title="Investigate"', 'title="Examinegate"', 1)
                    self.assertEqual(len(valid), len(stale_text))
                    self.assertNotEqual(valid, stale_text)
                    workflow_file.write_text(stale_text, encoding="utf-8")
                    os.utime(workflow_file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                    refreshed = client.get("/overview")
                    self.assertEqual(200, refreshed.status_code)
                    titles = {item["id"]: item["title"] for item in refreshed.json()["workflows"]}
                    self.assertEqual("Examinegate", titles["investigate"])
                    workflow_file.write_text(valid, encoding="utf-8")

                    workflow_file.write_text("def broken(:\n", encoding="utf-8")
                    broken = client.get("/overview")
                    self.assertEqual(503, broken.status_code)
                    self.assertEqual("no-store", broken.headers.get("cache-control"))
                    self.assertEqual(503, client.put("/policy", json={"revision": 0, "policy": {}}).status_code)
                    workflow_file.write_text(valid, encoding="utf-8")
                    repaired = client.get("/overview")
                    self.assertEqual(200, repaired.status_code)
                    self.assertEqual(original.json()["workflows"], repaired.json()["workflows"])
                    self.assertTrue(repaired.json()["workflow_engine_passed"])
            finally:
                reset_hermes_home_override(token)
                sys.modules.pop(module_name, None)
                sys.modules.pop(module_name2, None)

    def test_policy_preflight_and_reset_cli_recover_unreadable_policy(self):
        import contextlib
        import io
        import json
        import sqlite3
        from types import SimpleNamespace
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.host import profile_state
        from engine.integration import _operator, command_handler

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                state = profile_state()
                state.save_policy(0, {"enabled": True})
                raw = {"enabled": True, "aliases": {"leak": {"provider": "p", "model": "org/ghp_" + "a" * 24}},
                       "roles": {"scout": ["leak"]}}
                conn = sqlite3.connect(str(state.path))
                try:
                    conn.execute("UPDATE policy SET body=? WHERE id=1", (json.dumps(raw),))
                    conn.commit()
                finally:
                    conn.close()

                def operator(action, **fields):
                    buffer = io.StringIO()
                    with contextlib.redirect_stdout(buffer):
                        _operator(SimpleNamespace(action=action, **fields))
                    return json.loads(buffer.getvalue())

                preflight = operator("policy-preflight")
                self.assertEqual({"present": True, "revision": 1, "valid": False,
                                  "error": "Stored policy is invalid or unsupported."}, preflight)
                self.assertNotIn("ghp_", json.dumps(preflight))
                self.assertIn("unavailable", command_handler("status"))

                backup = Path(home) / "policy-backup.sqlite3"
                revision, policy = operator("policy-reset", revision=1, backup=str(backup))
                self.assertEqual(2, revision)
                self.assertEqual({"enabled": False, "max_parallel": 4, "max_brief_bytes": 12000,
                                  "aliases": {}, "roles": {}}, policy)
                self.assertTrue(backup.is_file())
                self.assertIn("Session controls unavailable", command_handler("status"))
                self.assertIn("revision 2", command_handler("status"))
                self.assertTrue(operator("policy-preflight")["valid"])
                with self.assertRaisesRegex(SystemExit, "Backup path already exists"):
                    operator("policy-reset", revision=2, backup=str(backup))
                with self.assertRaisesRegex(SystemExit, "policy is valid"):
                    operator("policy-reset", revision=2, backup=str(backup.with_name("unused.sqlite3")))
            finally:
                reset_hermes_home_override(token)

    def test_profile_state_reports_unresolvable_directory_without_path(self):
        from engine.host import profile_state
        from engine.state import Refused
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                with patch.object(Path, "resolve", side_effect=RuntimeError("private path detail")):
                    with self.assertRaisesRegex(Refused, "^Orchestra's data directory could not be resolved\\.$"):
                        profile_state()
            finally:
                reset_hermes_home_override(token)

    def test_profile_state_rejects_file_sidecar_and_directory_links(self):
        import os
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.host import profile_state
        from engine.state import Refused

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            target = outside / "target.sqlite3"
            target.write_bytes(b"")
            home = root / "home"
            data = home / "plugin-data" / "orchestra"
            data.mkdir(parents=True)
            token = set_hermes_home_override(str(home))
            try:
                from unittest.mock import patch
                from engine import host as host_module
                state = profile_state()
                state.save_policy(0, {"enabled": True})
                self.assertTrue((data / "state.sqlite3").is_file())
                with patch.object(host_module, "_is_link",
                                  side_effect=lambda candidate: str(candidate).endswith("state.sqlite3-wal")):
                    with self.assertRaisesRegex(Refused, "database and sidecar files must not use links"):
                        profile_state()
                with patch.object(host_module, "_is_link",
                                  side_effect=lambda candidate: candidate.name == "plugin-data"):
                    with self.assertRaisesRegex(Refused, "data directory must not use links"):
                        profile_state()
                (data / "state.sqlite3").unlink()
                try:
                    for suffix in ("", "-wal", "-shm", "-journal"):
                        link = data / f"state.sqlite3{suffix}"
                        os.symlink(str(target), str(link))
                        with self.assertRaisesRegex(Refused, "must not use links"):
                            profile_state()
                        link.unlink()
                    data.rmdir()
                    os.symlink(str(outside), str(data), target_is_directory=True)
                except (OSError, NotImplementedError) as exc:
                    self.skipTest(f"Symbolic links unavailable on this host: {exc}")
                with self.assertRaisesRegex(Refused, "data directory must not use links"):
                    profile_state()
                self.assertTrue(data.is_symlink())
            finally:
                reset_hermes_home_override(token)

    def test_session_judge_disclosure_declines_on_real_headless_host(self):
        from unittest.mock import patch

        from approval import prompt
        from engine.review_host import authorize_disclosure
        from engine.review_judge import Binding

        with patch.object(prompt._ctx, "_is_single_query_approval_context", return_value=True):
            self.assertIs(False, authorize_disclosure("a" * 64, (Binding("custom:fixture", "test-model", None),)))

    def test_operator_cli_records_checks_approves_archives_and_registers(self):
        import contextlib
        import argparse
        import io
        import json
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from engine.integration import _operator, _setup, command_handler, register_operator, workflow_tool, TOOL_SCHEMA

        parser = argparse.ArgumentParser()
        parser.add_argument("--version", action="store_true")
        commands = parser.add_subparsers(dest="command", required=True)
        _setup(commands.add_parser("orchestra"))
        self.assertIs(parser.parse_args(["--version", "orchestra", "status"]).version, True)

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                self.assertIn("Session controls unavailable", command_handler("status"))
                self.assertIn("revision 0", command_handler("status"))
                self.assertIn("/orchestra help", command_handler("unsupported"))
                command_handler("on", session_id="own-session")

                def tool(action, session_id="own-session", **fields):
                    return json.loads(workflow_tool({"action": action, **fields}, session_id=session_id))

                def operator(action, run_id, **fields):
                    argv = ["orchestra", action, run_id]
                    for name, value in fields.items():
                        if value is not None:
                            argv.extend((f"--{name}", str(value)))
                    parsed = parser.parse_args(argv)
                    self.assertIs(parsed.version, False, "Hermes would dispatch its version banner instead")
                    buffer = io.StringIO()
                    with contextlib.redirect_stdout(buffer):
                        _operator(parsed)
                    return json.loads(buffer.getvalue())

                catalog = tool("catalog")
                self.assertTrue(catalog["ok"])
                self.assertIn("optional replacement artifact on start/submit", json.dumps(TOOL_SCHEMA))
                checks = next(item["checks"] for item in catalog["workflows"] if item["id"] == "feature")
                digest = "e" * 64
                created = tool("create", workflow="feature", artifact=digest)
                started = tool("start", run_id=created["id"], version=created["version"])
                submitted = tool("submit", run_id=created["id"], version=started["version"])
                self.assertEqual("verifying", submitted["state"])
                current = submitted
                for check in checks:
                    current = operator("attest", run_id=created["id"], version=current["version"],
                                       artifact=digest, check=check, outcome="pass")
                self.assertTrue(all(cell["actor"] == "operator" and cell["outcome"] == "pass"
                                    for cell in current["evidence"]["checks"].values()))
                reviewed = tool("request_review", run_id=created["id"], version=current["version"])
                self.assertEqual("review", reviewed["state"])
                ready = operator("approve", run_id=created["id"], version=reviewed["version"], artifact=digest)
                self.assertEqual("ready", ready["state"])
                self.assertEqual({"actor": "operator", "artifact": digest, "revision": ready["revision"],
                                  "decision": "approved"}, ready["evidence"]["approval"])
                self.assertEqual("ready", operator("run", run_id=created["id"])["state"])
                archived = operator("archive", run_id=created["id"], version=ready["version"])
                self.assertEqual(created["id"], archived["id"])
                from pathlib import Path
                import engine.state as state_module
                store_dir = Path(home) / "plugin-data" / "orchestra"
                before_files = {item.name: item.read_bytes() for item in store_dir.iterdir()}
                history = operator("history", run_id=created["id"], before=None)
                self.assertEqual(created["id"], history["run_id"])
                self.assertEqual("archive", history["events"][0]["detail"]["action"])
                self.assertIn("create", [event["detail"]["action"] for event in history["events"]])
                self.assertIsNone(history["next_before"])
                self.assertTrue(all("version" not in event["detail"] for event in history["events"]))
                empty = operator("history", run_id="0" * 32, before=None)
                self.assertEqual([], empty["events"])
                self.assertIsNone(empty["next_before"])
                self.assertNotIn("history", TOOL_SCHEMA["parameters"]["properties"]["action"]["enum"])
                with patch.object(state_module, "_ACTIVITY_PAGE_SIZE", 3):
                    seen = []
                    page = operator("history", run_id=created["id"], before=None)
                    while True:
                        ids = [event["id"] for event in page["events"]]
                        self.assertTrue(all(event["detail"]["id"] == created["id"] for event in page["events"]))
                        self.assertEqual(ids, sorted(ids, reverse=True))
                        if seen:
                            self.assertTrue(all(item < seen[-1] for item in ids), "cursor pages must not overlap")
                        seen.extend(ids)
                        if page["next_before"] is None:
                            break
                        self.assertEqual(page["next_before"], ids[-1])
                        page = operator("history", run_id=created["id"], before=page["next_before"])
                    self.assertEqual(10, len(seen))
                    self.assertEqual(len(seen), len(set(seen)))
                    self.assertEqual("create", page["events"][-1]["detail"]["action"])
                self.assertEqual(before_files, {item.name: item.read_bytes() for item in store_dir.iterdir()},
                                 "read-only history must not change the stored database or sidecars")
                with self.assertRaises(SystemExit):
                    operator("history", run_id="0" * 31, before=None)
                with self.assertRaises(SystemExit):
                    operator("history", run_id=created["id"], before=0)
                with self.assertRaises(SystemExit):
                    operator("run", run_id=created["id"])
                with self.assertRaises(SystemExit):
                    operator("approve", run_id=created["id"], version=ready["version"], artifact="0" * 64)

                class FakeContext:
                    commands = []
                    def register_cli_command(self, name, help_text, setup, handler):
                        self.commands.append((name, help_text, setup, handler))

                context = FakeContext()
                register_operator(context)
                self.assertEqual("orchestra", context.commands[0][0])
                self.assertIs(_operator, context.commands[0][3])
                parser = argparse.ArgumentParser()
                _setup(parser)
                parsed = parser.parse_args(["history", created["id"], "--before", "41"])
                self.assertEqual(("history", created["id"], 41), (parsed.action, parsed.run_id, parsed.before))
                self.assertIsNone(parser.parse_args(["history", created["id"]]).before)
            finally:
                reset_hermes_home_override(token)

    def test_dashboard_remount_retires_previous_engine_generation(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import copy_context
        import importlib.util
        import shutil
        from threading import Event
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
                    [(old_finder, old_package)] = [
                        (finder, package) for finder in sys.meta_path
                        if (package := getattr(finder, "package_name", None)) in before
                    ]
                    self.addCleanup(api._evict_engine, old_package)
                    old_host = api._modules()[0]
                    profile_state = old_host.profile_state
                    resolved_engine = Event()
                    resume_old_request = Event()

                    def pause_profile_state():
                        # The authenticated handler has resolved the old engine at this point.
                        resolved_engine.set()
                        if not resume_old_request.wait(timeout=60):
                            self.fail("Timed out waiting to resume the old overview")
                        return profile_state()

                    with patch.object(old_host, "profile_state", pause_profile_state), ThreadPoolExecutor(1) as pool:
                        pending = pool.submit(copy_context().run, client.get, "/overview")
                        try:
                            self.assertTrue(resolved_engine.wait(timeout=60), "Old overview did not reach profile_state")
                            changed = copied.replace('title="Copied probe"', 'title="Reloaded"', 1)
                            self.assertNotEqual(copied, changed)
                            source.write_text(changed, encoding="utf-8")

                            # Hermes replaces the API module while the old handler is paused.
                            remounted = importlib.util.module_from_spec(spec)
                            sys.modules[module_name] = remounted
                            spec.loader.exec_module(remounted)
                            second_app = FastAPI()
                            second_app.include_router(remounted.router)
                            with TestClient(with_hosted_admission(second_app, True)) as new_client:
                                second = new_client.get("/overview")
                        finally:
                            resume_old_request.set()
                        in_flight = pending.result(timeout=60)

                    self.assertEqual(200, second.status_code)
                    self.assertEqual("Reloaded", second.json()["workflows"][0]["title"])
                    after = engine_names()
                    self.assertTrue(after)
                    self.assertTrue(before.isdisjoint(after))
                    self.assertNotIn(old_finder, sys.meta_path)
                    self.assertIs(api._ENGINE_LOAD_LOCK, remounted._ENGINE_LOAD_LOCK)
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        loaded = list(pool.map(lambda mount: mount._modules()[0], [api, remounted] * 8))
                    self.addCleanup(remounted._evict_engine, loaded[0].__package__)
                    self.assertTrue(all(module is loaded[0] for module in loaded))
                    self.assertEqual(200, in_flight.status_code, in_flight.text)
                    self.assertEqual("Copied probe", in_flight.json()["workflows"][0]["title"])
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

    def test_task_parameters_catalog_and_direct_alias_route_without_roles(self):
        from agent.delegation_provider import DelegationRouteError
        from engine.host import OrchestraProvider
        from engine.state import State
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override

        with tempfile.TemporaryDirectory() as home:
            token = set_hermes_home_override(home)
            try:
                store = State(Path(home) / "orchestra.sqlite3")
                store.save_policy(0, {"enabled": True, "aliases": {
                    "fast": {"provider": "custom:fixture", "model": "Fast-Model", "description": "Quick edits.",
                             "intelligence": 45, "speed": 95},
                    "deep": {"provider": "custom:fixture", "model": "Deep-Model", "description": "Careful review.",
                             "intelligence": 92, "speed": 35},
                    "held": {"provider": "custom:fixture", "model": "Held-Model", "availability": "manual",
                             "description": "Held."},
                }, "roles": {}})
                backend = OrchestraProvider(store)
                schema = backend.task_parameters({})
                from engine.host import _worker_authority_supported
                expected = {"alias", "min_context_tokens", "vision_required"}
                if _worker_authority_supported():
                    expected.add("work_mode")
                self.assertEqual(expected, set(schema))
                if _worker_authority_supported():
                    self.assertEqual(["web_scout", "repo_scout"], schema["work_mode"]["enum"])
                self.assertEqual(["fast", "deep"], schema["alias"]["enum"])
                description = schema["alias"]["description"]
                self.assertIn("fast · intelligence 45 · speed 95: Quick edits.", description)
                self.assertIn("deep · intelligence 92 · speed 35: Careful review.", description)
                self.assertNotIn("held", description.splitlines()[-1])
                self.assertNotIn("agent_role", schema)
                self.assertNotIn("route_pin", schema)
                store.session_controls.set("fixture", "orchestration", True)
                store.session_controls.set("fixture", "routing", True)
                scope = {"_orchestra_session_id": "fixture"}
                route = backend.route_task({**scope, "goal": "Review the change", "alias": "deep"}, {})
                self.assertEqual(("custom:fixture", "Deep-Model", "deep", []),
                                 (route["provider"], route["model"], route["label"], route["fallback_providers"]))
                events, _ = store.route_activity(role="model")
                self.assertEqual({"role": "model", "alias": "deep", "revision": 1, "reason": "configured", "skipped": []},
                                 events[0]["detail"])
                with self.assertRaises(DelegationRouteError):
                    backend.route_task({**scope, "goal": "Look at the page", "alias": "held"}, {})
                refused, _ = store.route_activity(kind="route_refused")
                self.assertEqual("inactive", refused[-1]["detail"]["skipped"][0]["reason"])
            finally:
                reset_hermes_home_override(token)
