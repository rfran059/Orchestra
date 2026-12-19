"""Exercise real Hermes discovery in an isolated home with a copied package.

Run with the host's Python and its checkout on PYTHONPATH. No provider calls.
"""

import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ("__init__.py", "plugin.yaml", "engine", "dashboard", "desktop", "skills")


def main():
    with tempfile.TemporaryDirectory(prefix="orchestra-host-") as temp:
        home = Path(temp).resolve()
        os.environ["HERMES_HOME"] = str(home)
        os.environ["HERMES_ALLOW_PROJECT_PLUGINS"] = "0"
        plugin = home / "plugins" / "orchestra"
        plugin.mkdir(parents=True)
        for name in PACKAGE:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(source, plugin / name)
        (home / "config.yaml").write_text(
            "plugins:\n  enabled: [orchestra]\n  isolation: in_process\n"
            "delegation:\n  backend: orchestra\n", encoding="utf-8",
        )
        previous_cwd = Path.cwd()
        os.chdir(home)
        try:
            _exercise(home)
        finally:
            os.chdir(previous_cwd)


def _exercise(home):
    from agent.delegation_registry import get_active_provider
    from agent.subagent_lifecycle import bind_subagent_parent
    from agent.subagents.routes import _route_one
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from hermes_cli.plugin_validate import validate_plugin_dir
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from hermes_cli.web_server_dashboard import _mount_one_plugin_api
    from tools.registry import registry
    from types import SimpleNamespace
    from unittest.mock import patch

    package_dir = home / "plugins" / "orchestra"
    validation = validate_plugin_dir(package_dir)
    print(json.dumps(validation.to_dict()), flush=True)
    assert validation.ok

    discover_plugins()
    manager = get_plugin_manager()
    assert "orchestra_workflow" in manager._plugin_tool_names
    assert "orchestra:workflow" in manager._plugin_skills
    assert "orchestra" in manager._cli_commands
    assert "orchestra" in manager._plugin_commands
    assert not manager._system_prompt_sections
    assert not (home / "plugin-data" / "orchestra" / "state.sqlite3").exists()
    definitions = registry.get_definitions({"orchestra_workflow"})
    assert len(definitions) == 1
    assert len(json.dumps(definitions[0], separators=(",", ":"))) <= 1200
    def dispatch_json(args, session_id):
        raw = registry.dispatch("orchestra_workflow", args, session_id=session_id)
        assert isinstance(raw, str), raw
        return json.loads(raw)
    catalog = dispatch_json({"action": "catalog"}, "smoke-session")
    assert catalog["ok"] and len(catalog["workflows"]) == 5
    created = dispatch_json({"action": "create", "workflow": "feature", "artifact": "a" * 64}, "smoke-session")
    assert created["ok"], created
    denied = dispatch_json({"action": "get", "run_id": created["id"]}, "other-session")
    assert not denied["ok"]
    config = {"backend": "orchestra"}
    provider = get_active_provider(config)
    assert provider.name == "orchestra"
    schemas = provider.task_parameters(config)
    assert schemas == provider.task_parameters({"backend": "orchestra", "different": True})
    module = manager._plugins["orchestra"].module
    assert module is not None
    assert module.__file__ is not None and Path(module.__file__).resolve().is_relative_to(package_dir)
    host = importlib.import_module(f"{module.__name__}.engine.host")
    policy = {
        "enabled": True,
        "aliases": {
            "text": {"provider": "custom:fixture", "model": "text-fixture"},
            "vision": {"provider": "custom:fixture", "model": "vision-fixture", "vision": True},
        },
        "roles": {"scout": ["text", "vision"]},
    }
    app = FastAPI()
    panel = {"_api_file": "plugin_api.py", "_dir": str(package_dir / "dashboard"),
             "source": "user", "name": "orchestra"}
    assert not _mount_one_plugin_api(app, panel, set(), set())
    assert _mount_one_plugin_api(app, panel, {"orchestra"}, set())
    prefix = "/api/plugins/orchestra"
    with patch.object(web_server, "_SESSION_TOKEN", "orchestra-smoke-session"), TestClient(app) as client:
        assert client.get(f"{prefix}/overview").status_code == 401
        client.headers[web_server._SESSION_HEADER_NAME] = "orchestra-smoke-session"
        saved = client.put(f"{prefix}/policy", json={"revision": 0, "policy": policy})
        assert saved.status_code == 200, saved.json()
        assert saved.json()["revision"] == 1
    assert host.profile_state().get_policy()[0] == 1
    assert _route_one(provider, schemas, 0, {"goal": "Read a fixture"}, config)["label"] == "text"
    task = {"goal": "View a fixture", "images": ["not-opened.png"]}
    with bind_subagent_parent(SimpleNamespace(_delegation_backend="orchestra")):
        result = manager.invoke_hook("pre_tool_call", tool_name="delegate_task", args={"tasks": [task]})
    directive = next(item for item in result if item and item.get("action") == "modify")
    route = _route_one(provider, schemas, 0, directive["args"]["tasks"][0], config)
    assert route["label"] == "vision" and route["fallback_providers"] == []
    print(json.dumps({"registration": "pass", "mounted_api": "pass", "tool_schema_bytes": len(json.dumps(definitions[0], separators=(",", ":"))),
                      "delegate_properties": len(schemas), "text_route": "text", "vision_route": "vision", "model_calls": 0}))


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
