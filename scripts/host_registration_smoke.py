"""Exercise real Hermes discovery in an isolated home with a copied package.

Run with the host's Python and its checkout on PYTHONPATH. No provider calls.
"""

import argparse
from importlib.util import find_spec
from itertools import product
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from uuid import uuid4

if __package__:
    from .verify import ReactFixtureUnavailable, probe_checkout_react
else:
    from verify import ReactFixtureUnavailable, probe_checkout_react

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ("__init__.py", "plugin.yaml", "engine", "dashboard", "desktop", "skills")


def expected_delegation_readback():
    return {"max_concurrent_children": 10,
            "session_slots": find_spec("agent.subagents.session_slots") is not None}


def assert_policy_readback(response, saved):
    assert response.status_code == 200 and response.headers.get("cache-control") == "no-store", response.text
    assert response.json() == {**saved, "delegation": expected_delegation_readback()}, response.text


def copy_runtime_fixture(home):
    plugin = home / "plugins" / "orchestra"
    plugin.mkdir(parents=True)
    for name in PACKAGE:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(source, plugin / name)


def main():
    if not __debug__:
        raise SystemExit("Host smoke requires enabled Python assertions.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolation", choices=("in_process", "host"), default="in_process")
    parser.add_argument("--classified-admission", action="store_true", help="require the prototype host lookup bridge")
    parser.add_argument("--timeline-render", action="store_true", help="render the real audit snapshot using checkout React fixtures")
    parser.add_argument("--rollback-rehearsal", action="store_true", help="restore the previous backend without a working activity read")
    parser.add_argument("--session-routing", action="store_true", help="exercise the real patched host's chat admission")
    args = parser.parse_args()
    if args.rollback_rehearsal and args.classified_admission:
        parser.error("--rollback-rehearsal requires the baseline registration fixture")
    if args.session_routing and not args.classified_admission:
        parser.error("--session-routing requires --classified-admission for the storage cutover fixture")
    isolation = args.isolation
    with tempfile.TemporaryDirectory(prefix="orchestra-host-") as temp:
        home = Path(temp).resolve() / "profile"
        home.mkdir()
        os.environ["HERMES_HOME"] = str(home)
        os.environ["HERMES_ENABLE_PROJECT_PLUGINS"] = "0"
        # Checkout probes must use the selected Python, not build a borrowed PM generation.
        os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
        os.environ["UV_OFFLINE"] = "1"
        copy_runtime_fixture(home)
        delegation = ("  backend: default\n  model: rollback-fixture\n" if args.rollback_rehearsal
                      else "  backend: orchestra\n")
        (home / "config.yaml").write_text(
            f"plugins:\n  enabled: [orchestra]\n  isolation: {isolation}\n"
            f"delegation:\n{delegation}"
            "providers:\n  kimi:\n    base_url: https://one.invalid/v1\n    api_key: fixture-only\n"
            "  kimi-coding:\n    base_url: https://two.invalid/v1\n", encoding="utf-8",
        )
        previous_cwd = Path.cwd()
        os.chdir(home)
        try:
            _exercise(home, isolation, args.classified_admission, args.timeline_render, args.rollback_rehearsal,
                      args.session_routing)
        finally:
            try:
                if isolation == "host":
                    from hermes_cli.plugins import get_plugin_manager
                    host = get_plugin_manager()._running_plugin_host()
                    if host is not None:
                        host.shutdown()
            finally:
                # Native-goal readback opens a cached profile store. Release the
                # fixture's handles before TemporaryDirectory removes it on Windows.
                try:
                    from persistence_assembly import close_stores_under
                    close_stores_under(home)
                finally:
                    os.chdir(previous_cwd)


def _exercise_chat_switches(manager, invoke, dispatch, isolation):
    from types import SimpleNamespace
    from agent.agent_runtime_helpers import _pre_tool_block_message

    owner, other = "smoke-control-owner", "smoke-control-other"
    assert not {"gates", "routing", "afk"} & manager._plugin_commands.keys()
    orchestra = manager._plugin_commands["orchestra"]["handler"]

    def chat(text, session=owner):
        return invoke(orchestra, text, session_id=session)

    def delegate_block(session, action="spawn"):
        parent = SimpleNamespace(session_id=session, _delegation_backend="default")
        block, _ = _pre_tool_block_message(parent, "delegate_task", {"action": action}, "", None, ())
        return block

    fresh_owner = chat("status", owner)
    initial = chat("status", other)
    for status in (fresh_owner, initial):
        assert "Session orchestration: off" in status, status
        assert "Session routing: on" in status, status
        assert "Judge gates: on" in status, status
    for session in (owner, other):
        refused = dispatch({"action": "catalog"}, session)
        assert refused["ok"] is False and "Orchestra is off" in refused["error"], refused
    for orchestration, gates, routing in product(("off", "on"), repeat=3):
        chat(orchestration)
        chat(f"gates {gates}")
        chat(f"routing {routing}")
        status = chat("status")
        assert f"Session orchestration: {orchestration}" in status, status
        assert f"Judge gates: {gates}" in status, status
        assert f"Session routing: {routing}" in status, status
        for action in ("catalog", "plan_status"):
            reply = dispatch({"action": action}, owner)
            assert reply["ok"] == (orchestration == "on"), reply
        setup = dispatch({"action": "work_setup", "signals": []}, owner)
        assert setup["ok"] == (orchestration == "on"), setup
        if orchestration == "off":
            assert "Orchestra is off" in setup["error"], setup
        if routing == "off":
            assert "routing is off" in (delegate_block(owner) or "")
            assert "routing is off" in (delegate_block(owner, "continue") or "")
        else:
            assert delegate_block(owner) is None
            assert delegate_block(owner, "continue") is None
        for action in ("list", "steer", "stop"):
            assert delegate_block(owner, action) is None
        assert chat("status", other) == initial
        # The other chat keeps its unchanged default routing on while this chat toggles.
        other_block = delegate_block(other)
        assert other_block is None, other_block

    chat("gates off")
    chat("routing on")
    chat("off")
    restored = chat("on")
    assert "Session orchestration: on" in restored, restored
    assert "Judge gates: off" in restored and "Session routing: on" in restored, restored
    assert chat("status", other) == initial
    assert "Judge gates: off" in chat("gates off", other)
    reset = chat("reset")
    assert "Session orchestration: off" in reset, reset
    assert "Judge gates: off" in reset and "Session routing: on" in reset, reset
    assert "Judge gates: off" in chat("status", other)
    routing_off = chat("routing off")
    assert "Session orchestration: off" in routing_off and "Judge gates: off" in routing_off, routing_off
    assert "Session routing: off" in routing_off, routing_off
    routing_reset = chat("routing reset")
    assert "Session orchestration: off" in routing_reset and "Judge gates: off" in routing_reset, routing_reset
    assert "Session routing: on" in routing_reset, routing_reset
    gates_reset = chat("gates reset")
    assert "Session orchestration: off" in gates_reset and "Session routing: on" in gates_reset, gates_reset
    assert "Judge gates: on" in gates_reset, gates_reset
    enabled = chat("on")
    assert "Session orchestration: on" in enabled, enabled
    assert "Judge gates: on" in enabled and "Session routing: on" in enabled, enabled
    other_reset = chat("reset", other)
    assert "Session orchestration: off" in other_reset and "Judge gates: off" in other_reset, other_reset
    assert "Session routing: on" in other_reset, other_reset
    assert chat("gates reset", other) == initial
    # Explicitly switching the other chat off leaves this chat unchanged.
    other_off = chat("routing off", other)
    assert "Session routing: off" in other_off and "Judge gates: on" in other_off, other_off
    assert "routing is off" in (delegate_block(other) or "")
    assert chat("status", owner) == enabled
    assert chat("routing reset", other) == initial
    print(f"PASS independent chat switch matrix ({isolation}; two sessions, real command and tool dispatch, "
          "master default off, routing default on, routing-only delegation, preservation and reset)", flush=True)


def _exercise_afk(manager, invoke, dispatch, isolation):
    from types import SimpleNamespace
    from agent.agent_runtime_helpers import _pre_tool_block_message

    owner, other = "smoke-afk-owner", "smoke-afk-foreign"
    orchestra = manager._plugin_commands["orchestra"]["handler"]
    question = {"questions": [{"question": "Keep the current format?", "choices": ["Keep", "Replace"]}]}

    def blocked(session, tool="clarify", args=None):
        parent = SimpleNamespace(session_id=session, _delegation_backend="default")
        message, _ = _pre_tool_block_message(parent, tool, question if args is None else args, "", None, ())
        return message

    assert "Session orchestration: off" in invoke(orchestra, "status", session_id=owner)
    assert "Session routing: on" in invoke(orchestra, "status", session_id=owner)
    assert blocked(owner) is None
    enabled = invoke(orchestra, "on", session_id=owner)
    assert "Session orchestration: on" in enabled and "Session routing: on" in enabled, enabled
    assert "AFK: on" in invoke(orchestra, "afk", session_id=owner)
    assert "Session orchestration: off" in invoke(orchestra, "status", session_id=other)
    assert "Session routing: on" in invoke(orchestra, "status", session_id=other)
    assert blocked(other) is None
    assert blocked(owner, "terminal", {"command": "git status"}) is None
    assert "deferred" in (blocked(owner) or "")
    assert "deferred" in (blocked(owner) or "")
    assert dispatch({"action": "work_setup", "signals": ["project", "quick"]}, owner)["afk"] is True
    assert dispatch({"action": "afk"}, owner) == {"ok": True, "active": True, "pending": 1}
    refused_other = dispatch({"action": "afk"}, other)
    assert refused_other["ok"] is False and "Orchestra is off" in refused_other["error"], refused_other
    other_enabled = invoke(orchestra, "on", session_id=other)
    assert "Session orchestration: on" in other_enabled and "Session routing: on" in other_enabled, other_enabled
    assert dispatch({"action": "afk"}, other) == {"ok": True, "active": False, "pending": 0}
    done = dispatch({"action": "afk", "artifact_text": "complete"}, owner)
    assert done == {"ok": True, "active": False, "reason": "complete",
                    "deferred": ["Keep the current format? (Options: Keep; Replace)"]}, done
    assert "Keep the current format" not in invoke(orchestra, "afk off", session_id=owner)
    assert blocked(owner) is None
    print(f"PASS away-mode owning-chat clarification deferral ({isolation})", flush=True)


def _exercise_native_todos(manager, invoke, dispatch, isolation):
    from types import SimpleNamespace
    from agent.inline_tool_executors import INLINE_TOOL_EXECUTORS, InlineToolContext
    from tools.todo_tool import TodoStore

    owner = "native-todos-smoke"
    orchestra = manager._plugin_commands["orchestra"]["handler"]
    enabled = invoke(orchestra, "on", session_id=owner)
    assert "Session orchestration: on" in enabled and "Session routing: on" in enabled, enabled
    steps = ["Read the inputs", "Check the results", "Record proof"]
    for count in (1, 2):
        setup = dispatch({"action": "work_setup", "signals": [], "steps": steps[:count]}, owner)
        assert setup["ok"] and not setup["goal"] and not setup["task_list"], setup
    setup = dispatch({"action": "work_setup", "signals": [], "steps": steps}, owner)
    assert setup["ok"] and not setup["goal"] and setup["task_list"], setup
    call = setup["native_planning"]["task_list"]["call"]
    agent = SimpleNamespace(session_id=owner, _todo_store=TodoStore())
    other = SimpleNamespace(session_id="native-todos-foreign", _todo_store=TodoStore())
    execute = INLINE_TOOL_EXECUTORS[call["name"]]

    def todos(target, args=None):
        result = json.loads(execute(target, args or {}, InlineToolContext(target.session_id)))
        assert "error" not in result, result
        return result["todos"]

    assert not todos(agent) and not todos(other)
    todos(agent, {"todos": [{"id": "earlier", "content": "Keep incomplete work", "status": "in_progress"}]})
    todos(agent, call["arguments"])
    readback = todos(agent)
    assert [item["content"] for item in readback] == ["Keep incomplete work", *steps], readback
    assert readback[0]["status"] == "in_progress", readback
    todos(agent, {"merge": True, "todos": [{**readback[1], "status": "completed"}]})
    updated = todos(agent)
    assert updated[0] == readback[0] and updated[1]["status"] == "completed" and updated[2:] == readback[2:], updated
    assert not todos(other)
    print(f"PASS native owning-chat task list merge/readback ({isolation})", flush=True)


def _render_timeline(home, desktop_file, overview, *, scenario="registration", batch_snapshots=()):
    env = {**os.environ, "ORCHESTRA_REQUIRE_REACT": "1"}
    try:
        probe_checkout_react(env)
    except ReactFixtureUnavailable as exc:
        print(f"NOT VERIFIED host-timeline-render ({exc})", flush=True)
        raise SystemExit(2) from None
    # Synthetic data from the authenticated request, never a live profile's response.
    snapshot = home / "timeline-snapshot.json"
    snapshot.write_text(json.dumps(overview), encoding="utf-8")
    env.update(ORCHESTRA_TIMELINE_SNAPSHOT=str(snapshot),
               ORCHESTRA_TIMELINE_SCENARIO=scenario, ORCHESTRA_TIMELINE_PLUGIN=str(desktop_file))
    checks = [("desktop.real-react.test.mjs", "real React renders a host audit snapshot", None)]
    if "route_activity" in overview:
        checks.append(("desktop.test.mjs", "route history reads the authenticated host page", None))
    if "workflow_queue" in overview:
        checks.append(("desktop.test.mjs", "workflow queue opens authenticated host detail only on request", None))
    if scenario == "workflow":
        checks.extend([
            ("desktop.test.mjs", "archive click exports exact authenticated host activity", None),
            ("desktop.test.mjs", "retained Timeline exports a host archive no longer in Overview", None),
            ("desktop.test.mjs", "checkout receipt preview leaves host workflow evidence unchanged until confirmed write", None),
        ])
    for filename, name, _batch_path in checks:
        try:
            result = subprocess.run(
                ["node", "--test", "--test-reporter=tap", f"--test-name-pattern=^{name}$", str(ROOT / "tests" / filename)],
                cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"NOT VERIFIED {name} ({type(exc).__name__})", flush=True)
            raise SystemExit(2) from None
        assert result.returncode == 0 and "# pass 1" in result.stdout.splitlines(), result.stdout + result.stderr
        print(f"PASS {name}", flush=True)


def _verify_session_routing(command, config, client, prefix, db):
    from types import SimpleNamespace
    from time import monotonic

    from agent.agent_runtime_helpers import _pre_tool_block_message
    from agent.subagents.routes import ORCHESTRA_SESSION_ROUTING_V1, resolve_task_routes
    from hermes_cli.plugin_command_dispatch import invoke_plugin_command

    assert ORCHESTRA_SESSION_ROUTING_V1 is True
    # The disposable profile pins Orchestra as its delegation backend.
    assert config.get("backend") == "orchestra", config
    settings = {**config, "backends": {"orchestra": {"admission_protocol": "bound-start-v1"}},
                "fallback_providers": [{"provider": "auto"}]}
    owner = "admission-owner"
    other = "admission-other"
    task = {"goal": "Inspect a synthetic project fixture without launching a worker.", "alias": "one"}
    try:
        from agent.subagents.worker_authority import WORKER_AUTHORITY_NO_TOOLS_V1
    except ImportError:
        WORKER_AUTHORITY_NO_TOOLS_V1 = False
    require_no_tools = os.environ.get("ORCHESTRA_REQUIRE_WORKER_RUNTIME") == "1"
    assert not require_no_tools or WORKER_AUTHORITY_NO_TOOLS_V1 is True, \
        "Prepared host is missing the text-only worker profile"

    def command_in(session, text):
        return invoke_plugin_command(command, text, session_id=session)

    def route(session, payload=task):
        routes, error = resolve_task_routes([payload], settings,
                                          SimpleNamespace(session_id=session, _delegation_backend="orchestra"))
        assert error is None and len(routes) == 1, (error, routes)
        return routes[0]

    def assert_refused(result, reason):
        # The pinned host redacts exceptions crossing bound-start IPC.
        assert result.bound_start is None and (reason in (result.error or "") or
            result.error == "The delegation backend could not propose a bound start."), result.error

    def hook_block(session):
        parent = SimpleNamespace(session_id=session, _delegation_backend="orchestra")
        block, _ = _pre_tool_block_message(parent, "delegate_task", {"action": "spawn"}, "", None, ())
        return block

    def overview():
        response = client.get(f"{prefix}/overview")
        assert response.status_code == 200, response.text
        return response.json()

    def active_usage():
        return {row["alias"]: row["used"] for row in overview()["active"]}

    def receipt_count():
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute("SELECT COUNT(*) FROM bound_start_receipts").fetchone()[0]

    baseline = overview()
    baseline_usage = {row["alias"]: row["used"] for row in baseline["active"]}
    baseline_revision = baseline["revision"]
    baseline_receipts = receipt_count()
    for session in (owner, other):
        status = command_in(session, "status")
        assert "Session orchestration: off" in status, status
        assert "Session routing: on" in status, status
        assert "Judge gates: on" in status, status
        assert hook_block(session) is None

    def assert_no_tools_proposal(result):
        assert result.error is None and result.bound_start is not None, result.error
        assert result.label == "one" and result.creds == {"provider": "custom", "model": "Shared-Exact"}, \
            (result.label, result.creds)
        assert result.backend == "orchestra" and result.routing_cfg == {}, \
            (result.backend, result.routing_cfg)
        proposal_binding = result.bound_start.binding
        assert (proposal_binding.selector, proposal_binding.model) == ("custom:kimi", "Shared-Exact"), \
            (proposal_binding.selector, proposal_binding.model)
        if WORKER_AUTHORITY_NO_TOOLS_V1 is True:
            assert result.execution_profile == "no_tools" and result.execution_root is None, \
                (result.execution_profile, result.execution_root)
            assert result.worker_authority is not None and result.worker_authority.allowed_tools == frozenset()
        return proposal_binding

    # Fresh chats default to routing-only: workflow master off, routing on, no setup or Judge step.
    other_proposal = route(other)
    assert_no_tools_proposal(other_proposal)
    assert active_usage() == baseline_usage and receipt_count() == baseline_receipts, \
        "A bound proposal changed usage or created a receipt"

    # The other fresh chat is independently routing-only on; its off switch is isolated to that chat.
    other_off = command_in(other, "routing off")
    assert "Session orchestration: off" in other_off and "Session routing: off" in other_off, other_off
    assert "Judge gates: on" in other_off, other_off
    assert "routing is off" in (hook_block(other) or "")
    assert_refused(route(other), "routing is off")
    assert hook_block(owner) is None

    # Master-off routing-only bound commit and a separate pre-commit routing-off probe.
    allowed = route(owner)
    binding = assert_no_tools_proposal(allowed)
    blocked_proposal = route(owner)
    blocked_binding = assert_no_tools_proposal(blocked_proposal)
    assert active_usage() == baseline_usage and receipt_count() == baseline_receipts, \
        "A bound proposal changed usage or created a receipt"
    assert allowed.bound_start.commit(binding.attestation, monotonic() + 5) is True
    assert active_usage() == {**baseline_usage, "one": baseline_usage["one"] + 1}, active_usage()
    assert receipt_count() == baseline_receipts + 1
    assert overview()["revision"] == baseline_revision
    after_commit = active_usage()

    # Turning routing off before commit must recheck the chat and leave no debit.
    off = command_in(owner, "routing off")
    assert "Session orchestration: off" in off and "Session routing: off" in off, off
    assert "Judge gates: on" in off, off
    assert "routing is off" in (hook_block(owner) or "")
    try:
        blocked_proposal.bound_start.commit(blocked_binding.attestation, monotonic() + 5)
    except ValueError as exc:
        assert "routing is off" in str(exc).lower(), exc
    else:
        raise AssertionError("A bound-start commit must recheck the owning chat's routing switch.")
    assert active_usage() == after_commit and receipt_count() == baseline_receipts + 1
    assert overview()["revision"] == baseline_revision
    assert_refused(route(owner), "routing is off")

    # Unscoped and spoofed requests still refuse; the other chat also remains off until reset.
    assert_refused(route(None), "trusted session")
    spoof = route(other, {**task, "_orchestra_session_id": owner})
    assert_refused(spoof, "parameters not declared")
    assert_refused(route(other), "routing is off")

    # Reset restores routing to its default on while workflow stays off and gates stay on.
    reset = command_in(owner, "routing reset")
    assert "Session orchestration: off" in reset and "Session routing: on" in reset, reset
    assert "Judge gates: on" in reset, reset
    assert hook_block(owner) is None
    limited = route(owner)
    assert limited.bound_start is None and "admission_limit" in (limited.error or ""), limited.error
    assert active_usage() == after_commit and receipt_count() == baseline_receipts + 1
    assert overview()["revision"] == baseline_revision
    other_reset = command_in(other, "routing reset")
    assert "Session orchestration: off" in other_reset and "Session routing: on" in other_reset, other_reset
    assert "Judge gates: on" in other_reset, other_reset
    assert hook_block(other) is None
    limited = route(other)
    assert limited.bound_start is None and "admission_limit" in (limited.error or ""), limited.error
    assert active_usage() == after_commit and receipt_count() == baseline_receipts + 1
    assert overview()["revision"] == baseline_revision


def _exercise(home, isolation, classified, timeline_render, rollback_rehearsal, session_routing=False):
    from agent.delegation_provider import DelegationRouteError
    from agent.delegation_registry import get_active_provider
    from agent.prompt_builder import build_context_files_prompt
    from agent.subagent_lifecycle import bind_subagent_parent
    from agent.subagents.config import _load_config
    from agent.subagents.routes import _route_one
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from hermes_cli.plugin_command_dispatch import invoke_plugin_command
    from hermes_cli.plugin_isolation import isolation_mode
    from hermes_cli.plugin_validate import validate_plugin_dir
    from hermes_cli.plugins import PluginContext, discover_plugins, get_plugin_manager
    from hermes_cli.web_server_dashboard import _mount_one_plugin_api
    from tools.delegate_task_tool import _build_dynamic_schema_overrides
    from tools.registry import registry
    from types import SimpleNamespace
    from unittest.mock import patch

    package_dir = home / "plugins" / "orchestra"
    validation = validate_plugin_dir(package_dir)
    print(json.dumps(validation.to_dict()), flush=True)
    assert validation.ok

    discover_plugins()
    previous = _activate_rollback_fixture(home) if rollback_rehearsal else None
    manager = get_plugin_manager()
    hosted = isolation == "host"
    assert isolation_mode() == isolation
    assert "orchestra_workflow" in manager._plugin_tool_names
    assert "orchestra:workflow" in manager._plugin_skills
    operator_cli = "orchestra" in manager._cli_commands
    assert operator_cli is not hosted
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
    command = manager._plugin_commands["orchestra"]["handler"]

    def enable_session(session_id):
        fresh = invoke_plugin_command(command, "status", session_id=session_id)
        assert "Session orchestration: off" in fresh and "Session routing: on" in fresh, fresh
        assert "Judge gates: on" in fresh, fresh
        reply = invoke_plugin_command(command, "on", session_id=session_id)
        assert "Session orchestration: on" in reply and "Session routing: on" in reply, reply
        return reply

    _exercise_chat_switches(manager, invoke_plugin_command, dispatch_json, isolation)
    doctor = invoke_plugin_command(command, "doctor", session_id="diagnostics-smoke")
    assert "Session orchestration: off" in doctor and "Workflow engine: passed" in doctor, doctor
    judge_modes = invoke_plugin_command(command, "catalog", session_id="diagnostics-smoke")
    assert "Artifact review (artifact): Off" in judge_modes, judge_modes
    assert not (home / "plugin-data" / "orchestra" / "state.sqlite3").exists(), "Diagnostics wrote policy state"
    _exercise_afk(manager, invoke_plugin_command, dispatch_json, isolation)
    enable_session("smoke-session")
    setup = dispatch_json({"action": "work_setup", "signals": ["project", "iterate", "multi_step"]},
                          "smoke-session")
    assert setup == {"ok": True, "advisory": True, "agents_md": True,
                     "agents_md_scope": "durable_repository_guidance_only", "goal": True, "task_list": True}, setup
    assert not (home / "plugin-data" / "orchestra" / "state.sqlite3").exists(), "Work setup touched profile state"
    assert (home / "plugin-data" / "orchestra" / "session-controls.sqlite3").is_file(), "Major intake was not persisted"
    print(f"PASS work_setup registry dispatch ({isolation}; session-local intake, no policy database)", flush=True)
    plan_request = {"action": "work_setup", "signals": ["project", "iterate"],
                    "goal_text": "Finish the fixture\nverify: all tracked checks pass\nscope: scratch\nstop when: a check fails",
                    "steps": ["Inspect fixture", "Implement change", "Verify result"]}
    enable_session("native-planning-smoke")
    native_setup = dispatch_json(plan_request, "native-planning-smoke")
    assert native_setup["ok"] and native_setup["goal"] and native_setup["task_list"], native_setup
    native = native_setup["native_planning"]
    goal_bridge = hasattr(PluginContext, "ensure_session_goal")
    assert native["goal"]["status"] == "pending_plan" and native["goal"]["command"] is None, native
    assert not native["goal"]["changed"], native
    call = native["task_list"]["call"]
    assert call["name"] == "todo_list" and call["arguments"]["merge"] and not native["task_list"]["changed"], native
    assert [item["content"] for item in call["arguments"]["todos"]] == plan_request["steps"], native
    _exercise_native_todos(manager, invoke_plugin_command, dispatch_json, isolation)
    print(f"PASS work_setup native planning handoff ({isolation}; no writes to goal or task state)", flush=True)
    if goal_bridge:
        from gateway.session_context import scoped_current_session_id
        from hermes_cli.goals import load_goal, parse_contract

        sid = "native-planning-smoke"
        foreign = "native-planning-foreign"
        orchestra = manager._plugin_commands["orchestra"]["handler"]
        assert load_goal(sid) is None
        assert "Judge gates: off" in invoke_plugin_command(orchestra, "gates off", session_id=sid)
        text = plan_request["goal_text"]
        plan = dispatch_json({"action": "plan_draft", "artifact_text": text}, sid)["plan"]
        invoke_plugin_command(orchestra, f"plan approve {plan['version']}", session_id=sid)
        with scoped_current_session_id(foreign):
            refused = dispatch_json(plan_request, sid)["native_planning"]["goal"]
        assert refused["status"] == "unsupported" and not refused["changed"], refused
        assert load_goal(sid) is None and load_goal(foreign) is None
        with scoped_current_session_id(sid):
            saved = dispatch_json(plan_request, sid)["native_planning"]["goal"]
            reused = dispatch_json(plan_request, sid)["native_planning"]["goal"]
        assert saved["status"] == "created" and saved["changed"] and not saved["kickoff_queued"], saved
        assert reused["status"] == "reused" and not reused["changed"], reused
        state = load_goal(sid)
        assert state.status == "active" and (state.goal, state.contract) == parse_contract(text), state
        assert load_goal(foreign) is None
        print(f"PASS native owning-chat goal create/readback ({isolation})", flush=True)
    catalog = dispatch_json({"action": "catalog"}, "smoke-session")
    assert catalog["ok"] and [row["id"] for row in catalog["workflows"]] == [
        "investigate", "feature", "bugfix", "refactor", "ship", "artifact",
    ], catalog
    held = dispatch_json({"action": "create", "workflow": "feature", "artifact": "a" * 64}, "smoke-session")
    assert "intake is pending" in held["error"], held
    enable_session("run-session")
    enable_session("other-session")
    created = dispatch_json({"action": "create", "workflow": "feature", "artifact": "a" * 64}, "run-session")
    assert created["ok"], created
    owner = dispatch_json({"action": "get", "run_id": created["id"]}, "run-session")
    assert owner["ok"] and owner["id"] == created["id"]
    denied = dispatch_json({"action": "get", "run_id": created["id"]}, "other-session")
    assert not denied["ok"]
    config = _load_config()
    provider = get_active_provider(config)
    assert provider.name == "orchestra", "Saved configuration did not select Orchestra."
    schemas = provider.task_parameters(config)
    assert schemas == provider.task_parameters({"backend": "orchestra", "different": True})
    task_schema = _build_dynamic_schema_overrides()["parameters"]["properties"]["tasks"]["items"]
    try:
        from agent.subagents.worker_authority import WORKER_AUTHORITY_V1
    except ImportError:
        WORKER_AUTHORITY_V1 = False
    expected_fields = {"alias", "min_context_tokens", "vision_required"}
    if WORKER_AUTHORITY_V1 is True:
        expected_fields.add("work_mode")
        assert schemas["work_mode"]["enum"] == ["web_scout", "repo_scout"]
    assert set(schemas) == expected_fields, schemas
    for key in schemas:
        assert task_schema["properties"][key] == schemas[key]
        assert key not in task_schema["required"]
    assert "route_pin" not in task_schema["properties"]
    assert "agent_role" not in task_schema["properties"]
    assert "execution_root" not in task_schema["properties"]
    loaded = manager._plugins["orchestra"]
    assert "pre_tool_call" in loaded.hooks_registered
    module = loaded.module
    if hosted:
        worker = manager._running_plugin_host()
        assert worker is not None and worker.pid is not None and worker.pid != os.getpid()
        assert module is None
    else:
        assert module is not None
        assert module.__file__ is not None and Path(module.__file__).resolve().is_relative_to(package_dir)
    routing_session = "routing-registration-smoke"
    enable_session(routing_session)
    assert "Session routing: on" in invoke_plugin_command(command, "routing on", session_id=routing_session)
    # Exercise registry/IPC independently of the optional host session bridge.
    # The routing integration smoke exercises the actual host stamping the scope.
    scoped_provider = SimpleNamespace(name=provider.name, route_task=lambda task, cfg: provider.route_task(
        {**task, "_orchestra_session_id": routing_session}, cfg))
    policy = {
        "enabled": True,
        "aliases": {
            "text": {"provider": "custom:fixture", "model": "text-fixture", "request_limit": 1,
                     "intelligence": "basic", "speed": "fast"},
            "vision": {"provider": "custom:fixture", "model": "vision-fixture", "vision": True,
                       "intelligence": "advanced", "speed": "balanced"},
        },
        "roles": {"scout": ["text", "vision"]},
    }
    app = FastAPI()
    panel = {"_api_file": "plugin_api.py", "_dir": str(package_dir / "dashboard"),
             "source": "user", "name": "orchestra", "_named_provider_identity": classified}
    assert not _mount_one_plugin_api(app, panel, set(), set())
    assert _mount_one_plugin_api(app, panel, {"orchestra"}, set())
    prefix = "/api/plugins/orchestra"
    with patch.object(web_server, "_SESSION_TOKEN", "orchestra-smoke-session"), TestClient(app) as client:
        for path in ("overview", "policy", "activity", "workflow-runs", "projects"):
            denied = client.get(f"{prefix}/{path}")
            assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store", denied.text
        scenario = {"scenario": {"brief_bytes": 32, "vision_required": True}}
        denied = client.post(f"{prefix}/route-preview", json=scenario)
        assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store", denied.text
        intake = {"revision": 1, "scope": "cross_system", "prefer_speed": True, **scenario}
        denied = client.post(f"{prefix}/route-intake", json=intake)
        assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store", denied.text
        batch = {"revision": 1, "scenarios": [{"agent_role": "scout", "brief_bytes": 32,
                                              "min_context_tokens": 0, "vision_required": False}] * 2}
        denied = client.post(f"{prefix}/route-batch-preview", json=batch)
        assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store", denied.text
        denied = client.get(f"{prefix}/route-activity")
        assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store", denied.text
        client.headers[web_server._SESSION_HEADER_NAME] = "orchestra-smoke-session"
        projects = home.parent / "project workspaces"
        projects_endpoint = f"{prefix}/projects"
        assert client.put(projects_endpoint, json={"projects_directory": "relative"}).status_code == 422
        setting = client.put(projects_endpoint, json={"projects_directory": str(projects)})
        assert setting.status_code == 200 and client.get(projects_endpoint).json() == setting.json(), setting.text
        assert not projects.exists()
        owner_session = "scaffold-registration-smoke"
        enable_session(owner_session)
        assert "Judge gates: off" in invoke_plugin_command(command, "gates off", session_id=owner_session)
        assert dispatch_json({"action": "work_setup", "signals": ["project"]}, owner_session)["ok"]
        project_plan = dispatch_json({"action": "plan_draft", "artifact_text": "Scaffold and verify a fixture project.",
                                      "project_name": "Import Tools"}, owner_session)
        assert project_plan["ok"], project_plan
        plan_version = project_plan["plan"]["version"]
        scaffold_request = {"action": "plan_scaffold", "plan_version": plan_version}
        assert not dispatch_json(scaffold_request, owner_session)["ok"] and not projects.exists()
        assert "Approved" in invoke_plugin_command(command, f"plan approve {plan_version}", session_id=owner_session)
        prepared = dispatch_json(scaffold_request, owner_session)
        context_file = projects / "Import Tools" / "AGENTS.md"
        assert prepared["ok"] and Path(prepared["project"]["agents_md"]) == context_file, prepared
        assert context_file.is_file() and not (context_file.parent / ".git").exists()
        assert "# Import Tools" in build_context_files_prompt(str(context_file.parent), skip_soul=True)
        override = context_file.with_name("AGENTS.override.md")
        override.write_text("Host fixture: this project uses a separate verification guide.", encoding="utf-8")
        rerun = dispatch_json(scaffold_request, owner_session)
        assert rerun["ok"] and not rerun["project"]["created"], rerun
        assert Path(rerun["project"]["higher_priority_context"]) == override, rerun
        effective = build_context_files_prompt(str(context_file.parent), skip_soul=True)
        assert "separate verification guide" in effective and "# Import Tools" not in effective, effective
        enable_session("foreign-chat")
        assert not dispatch_json(scaffold_request, "foreign-chat")["ok"]
        assert dispatch_json({"action": "plan_finish", "plan_version": plan_version}, owner_session)["ok"]
        print(f"PASS authenticated project directory and chat-approved scaffold ({isolation})", flush=True)
        activity = client.get(f"{prefix}/activity", params={"run_id": created["id"]})
        assert activity.status_code == 200 and activity.headers.get("cache-control") == "no-store", activity.text
        page = activity.json()
        assert page["run_id"] == created["id"] and page["next_before"] is None, page
        event, = page["events"]
        assert event["kind"] == "workflow" and event["detail"] == {
            "id": created["id"], "workflow": "feature", "state": "planned", "action": "create",
        }, event
        saved = client.put(f"{prefix}/policy", json={"revision": 0, "policy": policy})
        assert saved.status_code == 200 and saved.json()["revision"] == 1, saved.text
        assert_policy_readback(client.get(f"{prefix}/policy"), saved.json())
        listed = provider.task_parameters(config)["alias"]
        assert listed["enum"] == ["text", "vision"], listed
        assert "intelligence basic" in listed["description"] and "speed fast" in listed["description"], listed
        queue = client.get(f"{prefix}/workflow-runs",
                           params={"state": "planned", "workflow": "feature", "run_id": created["id"],
                                   "profile": "current"})
        assert queue.status_code == 200 and queue.headers.get("cache-control") == "no-store", queue.text
        assert queue.json() == {"ok": True, "runs": [{"id": created["id"], "version": 1, "workflow": "feature",
                                 "state": "planned", "revision": 0, "blocked_from": None, "policy_stale": True,
                                 "needs_operator": ["stale_policy"]}],
                                "next_cursor": None}, queue.text
        queue_detail = client.get(f"{prefix}/workflow-runs/{created['id']}")
        assert queue_detail.status_code == 200 and queue_detail.headers.get("cache-control") == "no-store", queue_detail.text
        assert queue_detail.json()["run"]["artifact"] == "a" * 64, queue_detail.text
        conflict = client.put(f"{prefix}/policy", json={"revision": 0, "policy": policy})
        assert conflict.status_code == 409, conflict.text
        assert conflict.headers.get("cache-control") == "no-store"
        assert conflict.json()["code"] == "orchestra_policy_not_written", conflict.text

        preview = client.post(f"{prefix}/route-preview", json=scenario)
        assert preview.status_code == 200 and preview.headers.get("cache-control") == "no-store", preview.text
        observed = preview.json()
        assert observed["revision"] == 1 and observed["runtime_availability"] == "not_checked", observed
        assert observed["current"]["selected"]["alias"] == "vision", observed

        before_intake = client.get(f"{prefix}/overview").json()
        recommendation = client.post(f"{prefix}/route-intake", json=intake)
        assert recommendation.status_code == 200 and recommendation.headers.get("cache-control") == "no-store", recommendation.text
        decision = recommendation.json()["decision"]
        assert decision["selected"] == {"alias": "vision", "provider": "custom:fixture", "model": "vision-fixture",
                                        "reasoning_effort": None}, decision
        pinned = {**intake, "scenario": {**scenario["scenario"], "alias": "text"}}
        refused = client.post(f"{prefix}/route-intake", json=pinned)
        assert refused.status_code == 200 and refused.json()["decision"]["selected"] is None, refused.text
        after_intake = client.get(f"{prefix}/overview").json()
        assert all(before_intake[key] == after_intake[key] for key in ("revision", "active", "events"))
        print(f"PASS tiered route intake and explicit pin refusal ({isolation}; no admissions)", flush=True)

        rehearsal = client.post(f"{prefix}/route-batch-preview", json=batch)
        assert rehearsal.status_code == 200 and rehearsal.headers.get("cache-control") == "no-store", rehearsal.text
        projection = rehearsal.json()
        assert projection["simulation"] == "ordered_admissions", projection
        assert [row["current"]["selected"]["alias"] for row in projection["rows"]] == ["text", "vision"], projection
        assert projection["rows"][1]["current"]["skipped"] == [{"alias": "text", "reason": "admission_limit"}], projection
        batch_snapshots = ()
        if timeline_render and not classified:
            before_admission = client.get(f"{prefix}/overview")
            assert before_admission.status_code == 200 and before_admission.json()["revision"] == batch["revision"]
            batch_snapshots = ({"overview": before_admission.json(), "request": batch, "projection": projection},)

        recommendation = client.post(f"{prefix}/route-intake", json={"revision": 1, "scope": "bounded",
                                    "prefer_speed": True, "scenario": {"brief_bytes": 32, "agent_role": "scout"}})
        assert recommendation.status_code == 200, recommendation.text
        reply = recommendation.json()
        selected = reply["decision"]["selected"]
        assert selected["alias"] == "text", reply
        pin = {"revision": reply["revision"], **{key: selected[key] for key in ("provider", "model", "reasoning_effort")}}
        confirmed = {"goal": "Read a fixture", "alias": selected["alias"],
                     "min_context_tokens": reply["required_context_tokens"], "vision_required": False}
        # With no trusted session scope there must be no route and no debit,
        # even with a valid policy and a task that would otherwise be eligible.
        try:
            _route_one(provider, schemas, 0, confirmed, config)
        except DelegationRouteError as refusal:
            assert "requires trusted session context" in str(refusal), str(refusal)
        else:
            raise AssertionError("Orchestra returned a route without trusted session context.")
        unscoped = client.get(f"{prefix}/overview").json()
        assert all(after_intake[key] == unscoped[key] for key in ("revision", "active", "events")), unscoped
        print(f"PASS missing session scope refuses without a route or debit ({isolation})", flush=True)
        text = _route_one(scoped_provider, schemas, 0, confirmed, config)
        assert text["label"] == "text" and text["fallback_providers"] == []
        assert (text["provider"], text["model"]) == (pin["provider"], pin["model"])
        print(f"PASS tiered handoff enters exact route admission ({isolation}; no provider calls)", flush=True)
        task = {"goal": "View a fixture", "images": ["not-opened.png"]}
        with bind_subagent_parent(SimpleNamespace(_delegation_backend="orchestra")):
            result = manager.invoke_hook("pre_tool_call", tool_name="delegate_task", args={"tasks": [task]})
        modifications = [item for item in result if item and item.get("action") == "modify"]
        if hosted:
            assert not modifications
            image_task = {**task, "vision_required": True}
        else:
            assert len(modifications) == 1
            image_task = modifications[0]["args"]["tasks"][0]
        vision = _route_one(scoped_provider, schemas, 0, image_task, config)
        assert vision["label"] == "vision" and vision["fallback_providers"] == []
        try:
            _route_one(scoped_provider, schemas, 0, {**image_task, "alias": "text"}, config)
        except DelegationRouteError as refusal:
            assert "no_eligible_route" in str(refusal) and "text: vision_required" in str(refusal), str(refusal)
        else:
            raise AssertionError("The explicit text alias must refuse a vision-required task.")
        readback = client.get(f"{prefix}/overview")
        assert readback.status_code == 200 and readback.json()["revision"] == 1, readback.text
        overview = readback.json()
        assert {row["alias"]: row["used"] for row in overview["active"]} == {"text": 1, "vision": 1}
        event = overview["events"][0]
        assert event["kind"] == "route_refused" and event["detail"]["reason"] == "no_eligible_route"
        activity = client.get(f"{prefix}/route-activity", params={"kind": "route_refused", "alias": "text",
                                                               "profile": "current"})
        assert activity.status_code == 200 and activity.headers.get("cache-control") == "no-store", activity.text
        assert activity.json() == {"ok": True, "events": [event], "next_before": None}, activity.text
        print(f"PASS Desktop-profile query on authenticated route history and workflow queue ({isolation})", flush=True)
        db = home / "plugin-data" / "orchestra" / "state.sqlite3"
        if classified:
            overview, batch_snapshots = _exercise_classified(client, prefix, db, package_dir, config, confirmed)
            if session_routing:
                _verify_session_routing(command, config, client, prefix, db)
                print(f"PASS session-routing admission ({isolation})", flush=True)
                print("  Workflow off, routing on by default; text-only bound commit, foreign chat refused, "
                      "no fallback, routing-off recheck without debit, reset on.", flush=True)
        if timeline_render:
            _render_timeline(home, package_dir / "desktop" / "plugin.js",
                             {**overview, "route_activity": activity.json(), "workflow_queue": {
                                 "page": queue.json(), "detail": queue_detail.json(), "overview": readback.json(),
                             }}, batch_snapshots=batch_snapshots)
            mode = "classified" if classified else "baseline"
            print(f"PASS host-timeline-render ({isolation}, {mode}; authenticated snapshot, real React)", flush=True)
        if classified:
            print(json.dumps({"classified_admission": "pass", "isolation": isolation, "provider_calls": 0}), flush=True)
            return
        with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as conn:
            conn.execute("INSERT INTO events(at, kind, detail) VALUES(?, ?, ?)", (2, "fixture", "not-json"))
            conn.commit()
        damaged = client.get(f"{prefix}/overview")
        assert damaged.status_code == 503, damaged.text
        if previous is not None:
            before_rollback = _database_snapshot(db)
            _restore_backend(home, previous)
            still_enabled = client.get(f"{prefix}/policy")
            assert_policy_readback(still_enabled, saved.json())
            assert still_enabled.json()["policy"]["enabled"] is True
            assert client.get(f"{prefix}/overview").status_code == 503
        else:
            disabled = client.put(f"{prefix}/policy", json={"revision": 1, "policy": {**policy, "enabled": False}})
            assert disabled.status_code == 200 and disabled.json()["revision"] == 2, disabled.text
            policy_readback = client.get(f"{prefix}/policy")
            assert_policy_readback(policy_readback, disabled.json())
            assert policy_readback.json()["policy"]["enabled"] is False
            assert client.get(f"{prefix}/overview").status_code == 503
    if previous is not None:
        _disable_rollback_fixture(home)
        assert _database_snapshot(db) == before_rollback, "Orchestra state changed during rollback."
        print(f"PASS host-rollback-rehearsal ({isolation}; default route restored, SQLite preserved, no provider calls)",
              flush=True)
    print(json.dumps({"registration": "pass", "mounted_api": "pass", "policy_readback": "pass", "isolation": isolation,
                      "out_of_process": hosted, "operator_cli": operator_cli,
                      "tool_schema_bytes": len(json.dumps(definitions[0], separators=(",", ":"))),
                      "delegate_properties": len(schemas), "text_route": text["label"],
                      "vision_route": vision["label"], "provider_execution": "not_exercised"}))


def _fixture_config_path(home):
    from hermes_cli.config import get_config_path

    path = get_config_path().resolve(strict=True)
    assert path == home / "config.yaml", "Rollback fixture resolved a different profile config."
    return path


def _check_default_route():
    from agent.delegation_registry import get_active_provider
    from agent.subagents.config import _load_config
    from agent.subagents.routes import _route_one, schema_extension

    config = _load_config()
    provider = get_active_provider(config)
    assert provider.name == "default" and schema_extension(config) == ({}, "")
    # The pinned host predates the optional context keyword; its default is
    # equivalent to context=None on hosts that accept it.
    route = _route_one(provider, {}, 0, {"goal": "Check the previous route"}, config)
    assert route["model"] == "rollback-fixture" and "label" not in route


def _activate_rollback_fixture(home):
    from agent.delegation_backends import saved_backend, set_global_backend
    from hermes_cli.config import read_user_config_raw

    path = _fixture_config_path(home)
    previous = read_user_config_raw(path)
    assert saved_backend() == previous["delegation"]["backend"] == "default"
    _check_default_route()
    set_global_backend("orchestra")
    assert saved_backend() == "orchestra"
    return previous


def _database_snapshot(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        return tuple(conn.iterdump())


def _restore_backend(home, previous):
    from agent.delegation_backends import saved_backend, set_global_backend
    from hermes_cli.config import read_user_config_raw

    path = _fixture_config_path(home)
    assert saved_backend() == "orchestra"
    set_global_backend(previous["delegation"]["backend"])
    assert read_user_config_raw(path) == previous, "Previous Hermes configuration was not restored."
    _check_default_route()


def _disable_rollback_fixture(home):
    from agent.delegation_registry import backend_status
    from hermes_cli.config import atomic_config_write, read_user_config_raw
    from hermes_cli.plugins import discover_plugins
    from tools.registry import registry

    path = _fixture_config_path(home)
    config = read_user_config_raw(path)
    config["plugins"].update(enabled=[], disabled=["orchestra"])
    atomic_config_write(path, config)
    assert read_user_config_raw(path) == config, "The fixture plugin settings were not saved."
    discover_plugins(force=True)
    provider, reason = backend_status("orchestra")
    assert provider is None and reason and not registry.get_definitions({"orchestra_workflow"})
    _check_default_route()


def _exercise_classified(client, prefix, db, package_dir, config, confirmed):
    from types import SimpleNamespace
    from unittest.mock import patch

    from agent.subagents.routes import resolve_task_routes
    from hermes_cli import runtime_provider

    sys.path.insert(0, str(package_dir))
    try:
        from engine.state import State
    finally:
        sys.path.pop(0)
    store = State(db)
    eligible = {"goal": "Read an offline fixture"}
    parent = SimpleNamespace(_delegation_backend="orchestra", session_id="routing-registration-smoke")
    with patch.object(runtime_provider, "resolve_runtime_with_fallback",
                      side_effect=AssertionError("A v1 store must not bind a route via the lookup bridge")) as resolver:
        routes, error = resolve_task_routes([eligible], config, parent)
        assert error is None and len(routes) == 1 and "storage cutover" in (routes[0].error or ""), (error, routes)
        resolver.assert_not_called()
    assert store.upgrade_admission_storage()

    policy = {"enabled": True, "aliases": {
        "one": {"provider": "custom:kimi", "model": "Shared-Exact", "request_limit": 1},
        "two": {"provider": "custom:kimi-coding", "model": "Shared-Exact", "request_limit": 1},
    }, "roles": {"scout": ["one", "two"]}}
    previous = client.get(f"{prefix}/policy").json()
    for provider, reason in (("kimi", "verified provider identity"), ("custom:kimi", "same provider and model")):
        invalid = {**policy, "aliases": {**policy["aliases"], "two": {**policy["aliases"]["two"], "provider": provider}}}
        refused = client.put(f"{prefix}/policy", json={"revision": 1, "policy": invalid})
        assert refused.status_code == 422 and reason in refused.json()["error"], refused.text
        assert client.get(f"{prefix}/policy").json() == previous
    saved = client.put(f"{prefix}/policy", json={"revision": 1, "policy": policy})
    assert saved.status_code == 200 and saved.json()["revision"] == 2, saved.text
    assert_policy_readback(client.get(f"{prefix}/policy"), saved.json())

    def bind_fixture(cfg, *, requested, target_model, explicit_base_url):
        # Bind below real route selection, at the last point before credential or network work.
        assert cfg == {"fallback_providers": []} and explicit_base_url is None
        assert target_model == "Shared-Exact"
        declaration = runtime_provider.load_config()["providers"][requested.removeprefix("custom:")]
        return {"provider": "custom", "base_url": declaration["base_url"], "api_key": uuid4().hex,
                "api_mode": "chat_completions"}, None

    with patch.object(runtime_provider, "resolve_runtime_with_fallback", side_effect=bind_fixture) as resolver:
        routes, error = resolve_task_routes([confirmed], config, parent)
        assert error is None and len(routes) == 1 and "must be one of one, two (got 'text')" in (routes[0].error or ""), (error, routes)
        assert routes[0].refused_entry(0)["api_calls"] == 0, routes[0]
        resolver.assert_not_called()
        held = client.get(f"{prefix}/overview").json()
        assert held["revision"] == 2 and [row["used"] for row in held["active"]] == [0, 0], held
        print("PASS removed alias refused by the refreshed catalog enum before runtime binding or debit", flush=True)
        tasks = [{**eligible, "alias": "one"}, {**eligible, "alias": "two"}, eligible]
        routes, error = resolve_task_routes(tasks, {**config, "fallback_providers": [{"provider": "auto"}]}, parent)
        assert error is None and len(routes) == 3, (error, [r.error for r in routes])
        assert [(r.label, r.creds["provider"], r.creds["base_url"]) for r in routes[:2]] == [
            ("one", "custom:kimi", "https://one.invalid/v1"), ("two", "custom:kimi-coding", "https://two.invalid/v1"),
        ], [r.error for r in routes]
        assert "admission_limit" in routes[2].error, routes[2].error
        assert resolver.call_count == 2, resolver.call_count

    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        rows = conn.execute("SELECT identity,provider,model,count FROM admission_usage ORDER BY identity").fetchall()
        assert rows == [(name, name, "Shared-Exact", 1) for name in ("custom:kimi", "custom:kimi-coding")], rows
        assert conn.execute("SELECT SUM(count) FROM usage").fetchone() == (2,)
    observed = client.get(f"{prefix}/overview")
    assert observed.status_code == 200, observed.text
    body = observed.json()
    assert body["revision"] == 2 and [row["used"] for row in body["active"]] == [1, 1], body
    assert [event["kind"] for event in body["events"][:3]] == [
        "route_refused", "route_admitted", "route_admitted",
    ]
    return body, _exercise_post_cutover_batch(client, prefix, store, saved.json())


def _exercise_post_cutover_batch(client, prefix, store, saved):
    # Retain both classified debits but raise `one`'s current and draft limits.
    policy = saved["policy"]
    aliases = policy["aliases"]
    updated = client.put(f"{prefix}/policy", json={"revision": saved["revision"], "policy": {
        **policy, "max_parallel": 4, "aliases": {**aliases, "one": {**aliases["one"], "request_limit": 3}},
    }})
    assert updated.status_code == 200, updated.text
    committed = updated.json()
    revision, policy = committed["revision"], committed["policy"]
    aliases = policy["aliases"]
    request = {"revision": revision, "scenarios": [{"agent_role": "scout", "brief_bytes": 32,
                                                  "min_context_tokens": 0, "vision_required": False}] * 4,
               "draft": {"revision": revision, "policy": {
                   **policy, "aliases": {**aliases, "one": {**aliases["one"], "request_limit": 4}},
               }}}

    def snapshot_files():
        return {path.name: path.read_bytes() for path in store.path.parent.glob(store.path.name + "*")}

    snapshots = []
    for mode, used, slots in (("classified", 1, (2, 3)), ("bound_start", 2, (1, 2))):
        if mode == "bound_start":
            assert store.upgrade_bound_start_storage()
            selector = "custom:kimi"

            def identify(candidate):
                return {"status": "named", "selector": selector} if candidate == selector else None

            # Commit a debit and receipt to the isolated fixture ledger without launching a child.
            proposal = store.propose_bound_start({"goal": "Spend one fixture slot", "alias": "one"},
                                                 identify=identify, require_cutover=True)
            receipt = store.commit_bound_start(proposal, uuid4().hex, (selector, "Shared-Exact", "chat_completions"))
            assert receipt.newly_recorded

        observed = client.get(f"{prefix}/overview")
        assert observed.status_code == 200, observed.text
        overview = observed.json()
        assert overview["revision"] == revision
        assert {row["alias"]: row["used"] for row in overview["active"]} == {"one": used, "two": 1}, overview
        if mode == "bound_start":
            assert (overview["events"][0]["kind"], overview["events"][0]["detail"]["reason"]) == (
                "route_admitted", "bound_start"), overview

        before = snapshot_files()
        reply = client.post(f"{prefix}/route-batch-preview", json=request)
        assert reply.status_code == 200 and reply.headers.get("cache-control") == "no-store", reply.text
        projection = reply.json()
        assert (projection["revision"], projection["admission_mode"], projection["simulation"],
                projection["runtime_availability"]) == (revision, mode, "ordered_admissions", "not_checked"), projection
        expected = {}
        for lane, count in zip(("current", "proposed"), slots):
            expected[lane] = ["one"] * count + [None] * (4 - count)
            decisions = [row[lane] for row in projection["rows"]]
            assert [(row["selected"] or {}).get("alias") for row in decisions] == expected[lane], projection
            assert [row["reason"] for row in decisions] == ["configured"] * count + ["no_eligible_route"] * (4 - count), projection
            assert all(row["skipped"] == [{"alias": alias, "reason": "admission_limit"} for alias in ("one", "two")]
                       for row in decisions[count:]), projection
        assert snapshot_files() == before, f"Batch preview changed the {mode} ledger or audit bytes."
        assert_policy_readback(client.get(f"{prefix}/policy"), committed)
        snapshots.append({"overview": overview, "request": request, "projection": projection, "expected": expected})
        print(f"PASS post-cutover batch preview ({mode}; ordered current/draft, ledger and audit bytes unchanged)", flush=True)
    return snapshots


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
