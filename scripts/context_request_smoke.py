"""Offline request-context smoke for Orchestra's Hermes plugin.

Runs four isolated turns against a disposable Hermes host checkout, each in a fresh
synthetic HERMES_HOME (same path for every scenario, stripped subprocess environment
as in scripts/verify.py) and with a fake Chat Completions client:

    disabled        Orchestra is not enabled in plugins
    enabled         Orchestra is enabled; the model answers without calling a tool
    invocation      Orchestra is enabled; the model calls orchestra_workflow action=catalog
    enabled-repeat  repeat of enabled, to show the reported serialization is deterministic

No credentials, live config, provider or network calls: the only inference client is a
fake, outbound sockets are guarded, and no token billing is computed. The report gives
UTF-8 byte sizes of the captured Chat Completions messages/tools under the stated
canonical serialization, plus the observed tool-name, schema and prompt changes between
scenarios. The optional budget checks size and deferral, not schema snapshots.

Run it with the host's Python (the children inherit that interpreter's dependencies):
    python -B scripts/context_request_smoke.py --host-source <disposable Hermes checkout>
"""

import argparse
import copy
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ("__init__.py", "plugin.yaml", "engine", "dashboard", "desktop", "skills")
TOOL_NAME = "orchestra_workflow"
CONTEXT_BUDGET = {"messages_plus_tools_bytes": 2048, "tools_bytes": 768, "catalog_content_bytes": 896}
USER_MESSAGE = "Check the orchestra workflow catalog."
SCENARIOS = ("disabled", "enabled", "invocation", "enabled-repeat")
# Only OS process/navigation settings cross into the check subprocesses (scripts/verify.py).
OS_ENV_KEYS = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PROGRAMDATA"}
HOME_ENV_KEYS = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HERMES_HOME", "HERMES_MANAGED_DIR",
                 "TMPDIR", "TMP", "TEMP")
CONTROL_ENV = {"HERMES_ENABLE_PROJECT_PLUGINS": "0", "HERMES_DISABLE_LAZY_INSTALLS": "1", "UV_OFFLINE": "1"}
SERIALIZATION = (
    "UTF-8 bytes of canonical JSON: json.dumps(value, ensure_ascii=False, sort_keys=True, "
    "separators=(',', ':')) encoded as UTF-8, after replacing the synthetic HERMES_HOME path "
    "(native and forward-slash forms) and any 'Conversation started:' line with '<HERMES_HOME>' and '<DATE>'"
)


# ── serialization and diffs ──────────────────────────────────────────────────────────────

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def stabilize(value, home):
    """Replace run-specific text so sizes and diffs only reflect request-context changes."""
    if isinstance(value, str):
        text = value.replace(str(home), "<HERMES_HOME>").replace(home.as_posix(), "<HERMES_HOME>")
        return re.sub(r"Conversation started:[^\n]*", "Conversation started: <DATE>", text)
    if isinstance(value, list):
        return [stabilize(item, home) for item in value]
    if isinstance(value, dict):
        return {key: stabilize(item, home) for key, item in value.items()}
    return value


def utf8_size(value, home):
    return len(canonical(stabilize(value, home)).encode("utf-8"))


def _short(value, limit=240):
    text = value if isinstance(value, str) else canonical(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def value_changes(before, after, path=""):
    """Recursive field-level differences between two JSON values."""
    rows = []
    if before == after:
        return rows
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            child = f"{path}.{key}" if path else key
            if key not in before:
                rows.append({"path": child, "kind": "added", "after": _short(after[key])})
            elif key not in after:
                rows.append({"path": child, "kind": "removed", "before": _short(before[key])})
            else:
                rows.extend(value_changes(before[key], after[key], child))
    elif isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            rows.append({"path": path, "kind": "length_changed",
                         "before_length": len(before), "after_length": len(after)})
        for index, (old, new) in enumerate(zip(before, after)):
            rows.extend(value_changes(old, new, f"{path}[{index}]"))
    elif isinstance(before, str) and isinstance(after, str):
        old_lines, new_lines = before.splitlines(), after.splitlines()
        rows.append({
            "path": path, "kind": "text",
            "before_bytes": len(before.encode("utf-8")), "after_bytes": len(after.encode("utf-8")),
            "added_lines": [_short(line, 400) for line in new_lines if line not in old_lines][:40],
            "removed_lines": [_short(line, 400) for line in old_lines if line not in new_lines][:40],
        })
    else:
        rows.append({"path": path, "kind": "changed", "before": _short(before), "after": _short(after)})
    return rows


def line_diff(before, after):
    return {
        "added_lines": [_short(line, 400) for line in after.splitlines() if line not in before.splitlines()][:40],
        "removed_lines": [_short(line, 400) for line in before.splitlines() if line not in after.splitlines()][:40],
    }


def request_sizes(request, home):
    messages = request.get("messages") or []
    tools = request.get("tools") or []
    system = messages[0] if messages and isinstance(messages[0], dict) and messages[0].get("role") == "system" else None
    return {
        "messages": len(messages),
        "tools": len(tools),
        "system_prompt_bytes": utf8_size(system, home) if system is not None else 0,
        "messages_bytes": utf8_size(messages, home),
        "tools_bytes": utf8_size(tools, home),
        "messages_plus_tools_bytes": utf8_size({"messages": messages, "tools": tools}, home),
    }


def tool_names(request):
    return [definition["function"]["name"] for definition in request.get("tools") or []]


def tools_by_name(request):
    return {definition["function"]["name"]: definition["function"] for definition in request.get("tools") or []}


# ── the child: one scenario, one synthetic home ─────────────────────────────────────────

def _response(content="Done.", finish_reason="stop", tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
                           model="test/model", usage=None)


def _tool_call(call_id, name, arguments):
    return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(
        name=name, arguments=json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))))


def prepare_home(scenario, home):
    if any(home.iterdir()):
        raise ValueError("Request-context smoke needs an empty synthetic home.")
    plugin = home / "plugins" / "orchestra"
    if scenario != "disabled":
        plugin.mkdir(parents=True)
        for name in PACKAGE:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(source, plugin / name)
    enabled = "  enabled: []" if scenario == "disabled" else "  enabled: [orchestra]"
    (home / "config.yaml").write_text(
        f"plugins:\n{enabled}\n  isolation: in_process\n"
        "agent:\n  environment_probe: false\n"
        "delegation:\n  backend: orchestra\n",
        encoding="utf-8",
    )


def _loopback(address):
    host = address[0] if isinstance(address, tuple) and address else address
    return str(host) in {"127.0.0.1", "::1", "localhost"}


def run_child(scenario, home, host_source, result_path):
    """Run one turn in this process against the synthetic home; returns the captured payload."""
    if not __debug__:
        raise SystemExit("Request-context smoke requires enabled Python assertions.")
    initial_keys = sorted(key for key in os.environ if not key.startswith("="))
    allowed_env = set(OS_ENV_KEYS) | set(HOME_ENV_KEYS) | set(CONTROL_ENV) | {"PYTHONPATH"}
    unknown_env = [key for key in initial_keys if key not in allowed_env]
    assert not unknown_env, unknown_env
    home = home.resolve()
    home.mkdir(parents=True, exist_ok=True)
    prepare_home(scenario, home)
    previous = Path.cwd()
    os.chdir(home)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(host_source))
    network_attempts = []
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_create_connection = socket.create_connection
    original_getaddrinfo = socket.getaddrinfo

    def _guard_connect(self, address):
        if _loopback(address):
            return original_connect(self, address)
        network_attempts.append(["connect", str(address)])
        raise RuntimeError("context-request-smoke: outbound network use is forbidden")

    def _guard_connect_ex(self, address):
        if _loopback(address):
            return original_connect_ex(self, address)
        network_attempts.append(["connect_ex", str(address)])
        raise RuntimeError("context-request-smoke: outbound network use is forbidden")

    def _guard_create_connection(address, *args, **kwargs):
        if _loopback(address):
            return original_create_connection(address, *args, **kwargs)
        network_attempts.append(["create_connection", str(address)])
        raise RuntimeError("context-request-smoke: outbound network use is forbidden")

    def _guard_getaddrinfo(host, port, *args, **kwargs):
        if host is None or _loopback((host, port)):
            return original_getaddrinfo(host, port, *args, **kwargs)
        network_attempts.append(["getaddrinfo", str(host)])
        raise RuntimeError("context-request-smoke: outbound network use is forbidden")

    try:
        with ExitStack() as stack:
            stack.enter_context(patch.object(socket.socket, "connect", _guard_connect))
            stack.enter_context(patch.object(socket.socket, "connect_ex", _guard_connect_ex))
            stack.enter_context(patch("socket.create_connection", _guard_create_connection))
            stack.enter_context(patch("socket.getaddrinfo", _guard_getaddrinfo))
            # The Relay runtime warms a provider model catalog over HTTP when it starts; the
            # reduced-capability no-op host is the host's own path for hosts without Relay.
            from agent import relay_runtime
            stack.enter_context(patch.object(
                relay_runtime.RelayHostRegistry, "for_profile",
                lambda self, profile_key=None, *, create=True: None,
            ))
            # Provider model-catalog warmers are background HTTP fetches, never request assembly.
            from hermes_cli import models_reasoning_caps
            for warmer in ("warm_openrouter_reasoning_caps_async", "warm_nous_reasoning_caps_async"):
                stack.enter_context(patch.object(models_reasoning_caps, warmer, lambda: None))
            stack.enter_context(patch.object(models_reasoning_caps, "refresh_reasoning_caps_async",
                                             lambda *args, **kwargs: None))

            from hermes_cli.plugins import discover_plugins, get_plugin_manager
            from run_agent import AIAgent
            from tools.registry import registry

            discover_plugins()
            manager = get_plugin_manager()
            registered_plugin_tools = sorted(manager._plugin_tool_names)
            plugin_skills = sorted(manager._plugin_skills)
            registry_schema_present = registry.get_schema(TOOL_NAME) is not None
            if scenario == "disabled":
                assert TOOL_NAME not in registered_plugin_tools, registered_plugin_tools
            else:
                assert TOOL_NAME in registered_plugin_tools, registered_plugin_tools
                assert "orchestra:workflow" in plugin_skills, plugin_skills
            if scenario == "invocation":
                from hermes_cli.plugin_command_dispatch import invoke_plugin_command

                handler = manager._plugin_commands["orchestra"]["handler"]
                fresh = invoke_plugin_command(handler, "status", session_id="smoke-session")
                assert "Session orchestration: off" in fresh and "Session routing: on" in fresh, fresh
                assert "Judge gates: on" in fresh, fresh
                enabled = invoke_plugin_command(handler, "on", session_id="smoke-session")
                assert "Session orchestration: on" in enabled and "Session routing: on" in enabled, enabled

            requests = []
            route = {}

            def create(**kwargs):
                requests.append(copy.deepcopy(kwargs))
                if scenario == "invocation" and len(requests) == 1:
                    names = [definition["function"]["name"] for definition in kwargs.get("tools") or []]
                    if TOOL_NAME in names:
                        route["target"] = "direct"
                        call = _tool_call("call_catalog", TOOL_NAME, {"action": "catalog"})
                    elif "tool_call" in names:
                        route["target"] = "tool_call"
                        call = _tool_call("call_catalog", "tool_call",
                                          {"calls": [{"name": TOOL_NAME, "arguments": {"action": "catalog"}}]})
                    else:
                        raise AssertionError(f"{TOOL_NAME} is neither advertised nor reachable via tool_call")
                    return _response(content="", finish_reason="tool_calls", tool_calls=[call])
                return _response()

            client = MagicMock()
            client.chat.completions.create.side_effect = create
            with (
                patch("tools.schemas.check_toolset_requirements", return_value={}),
                patch("agent.process_bootstrap.OpenAI", return_value=client),
                patch("agent.model_metadata.fetch_model_metadata", return_value={}),
                patch("agent.title_generator.maybe_auto_title", lambda *args, **kwargs: None),
            ):
                agent = AIAgent(
                    api_key=uuid4().hex, base_url="https://openrouter.ai/api/v1", model="test/model",
                    quiet_mode=True, skip_context_files=True, skip_memory=True, save_trajectories=False,
                    session_id="smoke-session",
                )
            agent.compression_enabled = False
            agent._use_prompt_caching = False
            agent._use_native_cache_layout = False
            agent.skip_background_review = True
            with (
                patch.object(agent, "_persist_session"),
                patch.object(agent, "_save_trajectory"),
                patch.object(agent, "_cleanup_task_resources"),
            ):
                result = agent.run_conversation(USER_MESSAGE)

            expected_requests = 2 if scenario == "invocation" else 1
            assert len(requests) == expected_requests, (scenario, len(requests))
            assert result.get("completed") is True, result
            assert result.get("api_calls") == expected_requests, result.get("api_calls")

            catalog = None
            if scenario == "invocation":
                second_messages = requests[1].get("messages") or []
                tool_messages = [message for message in second_messages if message.get("role") == "tool"]
                assert len(tool_messages) == 1, tool_messages
                content = tool_messages[0].get("content")
                assert isinstance(content, str), type(content)
                parsed = json.loads(content)
                assert parsed.get("ok") is True, parsed
                workflows = parsed.get("workflows")
                assert isinstance(workflows, list) and workflows, workflows
                catalog = {
                    "route": route.get("target"),
                    "tool_call_id": tool_messages[0].get("tool_call_id"),
                    "content_bytes": len(content.encode("utf-8")),
                    "ok": True,
                    "workflow_count": len(workflows),
                    "workflow_ids": [item.get("id") for item in workflows],
                }

            assert not network_attempts, network_attempts
            present = sorted(key for key in os.environ if not key.startswith("="))
            host_added_env = sorted(set(present) - set(initial_keys))

            payload = {
                "scenario": scenario,
                "registered_plugin_tools": registered_plugin_tools,
                "plugin_skills": plugin_skills,
                "registry_schema_present": registry_schema_present,
                "turn": {key: result.get(key) for key in ("final_response", "completed", "failed", "api_calls")},
                "requests": requests,
                "invocation": catalog,
                "network_attempts": network_attempts,
                "env_keys": initial_keys,
                "env_unknown": unknown_env,
                "env_added_by_host": host_added_env,
            }
    finally:
        os.chdir(previous)
    Path(result_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


# ── the parent: four child processes, sizes, and observed changes ──────────────────────

def fixture_environment(home, host_source):
    env = {key: value for key, value in os.environ.items() if key.upper() in OS_ENV_KEYS}
    env.update(dict.fromkeys(HOME_ENV_KEYS, str(home)))
    env.update(CONTROL_ENV)
    env["PYTHONPATH"] = str(host_source)
    return env


def _first(result):
    return result["requests"][0]


def _pair(first_scenario, second_scenario, results, home):
    before, after = _first(results[first_scenario]), _first(results[second_scenario])
    return {
        "messages_equal": canonical(stabilize(before.get("messages"), home)) == canonical(stabilize(after.get("messages"), home)),
        "tools_equal": canonical(stabilize(before.get("tools"), home)) == canonical(stabilize(after.get("tools"), home)),
        "request_messages_plus_tools_equal": (
            canonical(stabilize({"messages": before.get("messages"), "tools": before.get("tools")}, home))
            == canonical(stabilize({"messages": after.get("messages"), "tools": after.get("tools")}, home))
        ),
    }


def build_report(results, home, host_source):
    scenarios = {}
    for scenario in SCENARIOS:
        result = results[scenario]
        requests = result["requests"]
        scenarios[scenario] = {
            "plugin_tool_registered": TOOL_NAME in result["registered_plugin_tools"],
            "plugin_skills": result["plugin_skills"],
            "registry_schema_present": result["registry_schema_present"],
            "turn": result["turn"],
            "captured_requests": len(requests),
            "request_keys": sorted(requests[0].keys()),
            "tool_names": tool_names(requests[0]),
            "requests": [{"request": index + 1, **request_sizes(request, home)} for index, request in enumerate(requests)],
            "invocation": result["invocation"],
            "env_keys": result["env_keys"],
            "env_unknown": result["env_unknown"],
            "env_added_by_host": result.get("env_added_by_host", []),
            "network_attempts": result["network_attempts"],
        }

    disabled, enabled = _first(results["disabled"]), _first(results["enabled"])
    disabled_names, enabled_names = tool_names(disabled), tool_names(enabled)
    disabled_tools, enabled_tools = tools_by_name(disabled), tools_by_name(enabled)
    changed_tools, unchanged_tools = [], []
    for name in sorted(set(disabled_tools) & set(enabled_tools)):
        old = stabilize(disabled_tools[name], home)
        new = stabilize(enabled_tools[name], home)
        if canonical(old) == canonical(new):
            unchanged_tools.append(name)
        else:
            changed_tools.append({
                "name": name,
                "disabled_bytes": utf8_size(old, home),
                "enabled_bytes": utf8_size(new, home),
                "changes": value_changes(old, new),
            })
    disabled_prompt = stabilize(disabled["messages"][0].get("content"), home)
    enabled_prompt = stabilize(enabled["messages"][0].get("content"), home)
    prompt_comparison = {
        "equal": disabled_prompt == enabled_prompt,
        "disabled_bytes": utf8_size(disabled["messages"][0], home),
        "enabled_bytes": utf8_size(enabled["messages"][0], home),
        "delta_bytes": utf8_size(enabled["messages"][0], home) - utf8_size(disabled["messages"][0], home),
        **line_diff(disabled_prompt, enabled_prompt),
    }
    disabled_vs_enabled = {
        "tool_names": {
            "disabled": disabled_names,
            "enabled": enabled_names,
            "added": sorted(set(enabled_names) - set(disabled_names)),
            "removed": sorted(set(disabled_names) - set(enabled_names)),
            "order_equal": disabled_names == enabled_names,
        },
        "changed_tool_schemas": changed_tools,
        "unchanged_tool_schema_names": unchanged_tools,
        "prompt": prompt_comparison,
        "sizes": {
            "disabled": request_sizes(disabled, home),
            "enabled": request_sizes(enabled, home),
            "delta": {key: request_sizes(enabled, home)[key] - request_sizes(disabled, home)[key]
                      for key in request_sizes(enabled, home)},
        },
    }

    invocation_result = results["invocation"]
    invocation_first = _first(invocation_result)
    invocation_second = invocation_result["requests"][1]
    first_messages = invocation_first.get("messages") or []
    second_messages = invocation_second.get("messages") or []
    invocation_step = {
        "first_vs_enabled": _pair("enabled", "invocation", results, home),
        "second_vs_first": {
            "tools_equal": (
                canonical(stabilize(invocation_second.get("tools"), home))
                == canonical(stabilize(invocation_first.get("tools"), home))
            ),
            "system_prompt_equal": (
                stabilize(second_messages[0].get("content"), home) == stabilize(first_messages[0].get("content"), home)
                if second_messages and first_messages else False
            ),
            "messages_before": len(first_messages),
            "messages_after": len(second_messages),
            "appended_roles": [message.get("role") for message in second_messages[len(first_messages):]],
            "appended": [
                {
                    "role": message.get("role"),
                    "content_bytes": len(str(message.get("content") or "").encode("utf-8")),
                    "tool_call_id": message.get("tool_call_id"),
                }
                for message in second_messages[len(first_messages):]
            ],
            "catalog": invocation_result["invocation"],
            "sizes": {
                "request_1": request_sizes(invocation_first, home),
                "request_2": request_sizes(invocation_second, home),
            },
        },
    }
    repeat = _pair("enabled", "enabled-repeat", results, home)

    total_requests = sum(len(results[scenario]["requests"]) for scenario in SCENARIOS)
    return {
        "smoke": "context_request_smoke",
        "serialization": SERIALIZATION,
        "host": {"checkout": str(host_source)},
        "synthetic_home": "<HERMES_HOME>",
        "provider": {
            "mode": "fake Chat Completions client",
            "provider_execution": "not_exercised",
            "credentials_used": False,
            "network_attempts": sum(len(results[scenario]["network_attempts"]) for scenario in SCENARIOS),
            "socket_guard": "outbound connect/create_connection/getaddrinfo blocked; loopback allowed",
        },
        "scenarios": scenarios,
        "comparisons": {
            "disabled_to_enabled": disabled_vs_enabled,
            "enabled_to_enabled_repeat": repeat,
            "enabled_to_invocation_first_request": invocation_step["first_vs_enabled"],
            "invocation_request_1_to_request_2": invocation_step["second_vs_first"],
        },
        "counts": {
            "scenarios": len(SCENARIOS),
            "captured_requests": total_requests,
            "captured_messages": sum(len(request.get("messages") or [])
                                     for scenario in SCENARIOS for request in results[scenario]["requests"]),
            "captured_tools": sum(len(request.get("tools") or [])
                                  for scenario in SCENARIOS for request in results[scenario]["requests"]),
            "disabled_tool_names": len(disabled_names),
            "enabled_tool_names": len(enabled_names),
            "added_tool_names": len(set(enabled_names) - set(disabled_names)),
            "removed_tool_names": len(set(disabled_names) - set(enabled_names)),
            "changed_tool_schemas": len(changed_tools),
            "unchanged_tool_schemas": len(unchanged_tools),
            "workflows_returned": (invocation_result["invocation"] or {}).get("workflow_count", 0),
        },
        "determinism": {
            "enabled_repeat_messages_equal": repeat["messages_equal"],
            "enabled_repeat_tools_equal": repeat["tools_equal"],
            "invocation_first_request_equals_enabled": invocation_step["first_vs_enabled"]["request_messages_plus_tools_equal"],
            "stabilization": "synthetic HERMES_HOME path and 'Conversation started:' line only",
        },
    }


def validate_report(report):
    checks = {
        "repeat produces identical enabled request context": (
            report["determinism"]["enabled_repeat_messages_equal"] and report["determinism"]["enabled_repeat_tools_equal"]
        ),
        "invocation starts from the same request context as enabled": (
            report["determinism"]["invocation_first_request_equals_enabled"]
        ),
        "invocation keeps tools and prompt while appending the tool exchange": (
            report["comparisons"]["invocation_request_1_to_request_2"]["tools_equal"]
            and report["comparisons"]["invocation_request_1_to_request_2"]["system_prompt_equal"]
            and report["comparisons"]["invocation_request_1_to_request_2"]["appended_roles"][-1:] == ["tool"]
        ),
        "disabled run did not register the plugin tool": (
            not report["scenarios"]["disabled"]["plugin_tool_registered"]
        ),
        "enabled run registered the plugin tool": (
            report["scenarios"]["enabled"]["plugin_tool_registered"]
        ),
        "no network attempt was made in any scenario": all(
            not report["scenarios"][scenario]["network_attempts"] for scenario in SCENARIOS
        ),
        "child processes saw only OS and synthetic-home environment keys": all(
            not report["scenarios"][scenario]["env_unknown"] for scenario in SCENARIOS
        ),
    }
    return checks


def validate_budget(report):
    comparison = report["comparisons"]["disabled_to_enabled"]
    delta = comparison["sizes"]["delta"]
    names = comparison["tool_names"]
    catalog = report["comparisons"]["invocation_request_1_to_request_2"]["catalog"]
    return {
        "initial request growth within budget": (
            delta["messages_plus_tools_bytes"] <= CONTEXT_BUDGET["messages_plus_tools_bytes"]),
        "top-level tool schema growth within budget": delta["tools_bytes"] <= CONTEXT_BUDGET["tools_bytes"],
        "workflow catalog result within budget": catalog["content_bytes"] <= CONTEXT_BUDGET["catalog_content_bytes"],
        "workflow tool remains deferred": (
            catalog["route"] == "tool_call" and names["disabled"] == names["enabled"]
            and TOOL_NAME not in names["enabled"]),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-source", type=Path, default=os.environ.get("HERMES_HOST_SOURCE"),
                        help="disposable Hermes checkout (or HERMES_HOST_SOURCE)")
    parser.add_argument("--require-budget", action="store_true", help="enforce the pinned fixture's byte budget")
    parser.add_argument("--scenario", choices=SCENARIOS, help=argparse.SUPPRESS)  # child mode
    parser.add_argument("--home", type=Path, help=argparse.SUPPRESS)             # child mode
    parser.add_argument("--result", type=Path, help=argparse.SUPPRESS)           # child mode
    args = parser.parse_args(argv)

    if args.scenario:
        if not (args.home and args.result and args.host_source):
            parser.error("child mode needs --home, --result and --host-source")
        host_source = args.host_source.resolve(strict=True)
        os.environ["HERMES_HOME"] = str(args.home.resolve())
        os.environ["HERMES_ENABLE_PROJECT_PLUGINS"] = "0"
        os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
        os.environ["UV_OFFLINE"] = "1"
        os.environ["PYTHONPATH"] = str(host_source)
        try:
            run_child(args.scenario, args.home, host_source, args.result)
        except Exception:
            import traceback
            traceback.print_exc()
            return 1
        return 0

    host_source = args.host_source
    try:
        host_source = host_source.resolve(strict=True) if host_source else None
        valid = bool(host_source) and (host_source / "hermes_constants.py").is_file() \
            and (host_source / "hermes_cli" / "plugins.py").is_file()
    except (OSError, RuntimeError):
        valid = False
    if not valid:
        print("NOT VERIFIED context-request-smoke (pass --host-source or HERMES_HOST_SOURCE pointing at a Hermes checkout)",
              flush=True)
        return 2

    base = Path(tempfile.gettempdir()).resolve()
    run_dir = Path(tempfile.mkdtemp(prefix="orchestra-context-", dir=str(base)))
    results = {}
    try:
        for scenario in SCENARIOS:
            # Windows may hold a previous child's working directory after exit.
            home = run_dir / f"home-{scenario}"
            home.mkdir()
            result_path = run_dir / f"{scenario}.json"
            argv_child = [sys.executable, "-B", str(Path(__file__).resolve()),
                          "--scenario", scenario, "--home", str(home),
                          "--host-source", str(host_source), "--result", str(result_path)]
            print(f"RUN  context-request-smoke {scenario}", file=sys.stderr, flush=True)
            try:
                completed = subprocess.run(argv_child, cwd=str(home), env=fixture_environment(home, host_source),
                                           capture_output=True, text=True, timeout=180)
            except subprocess.TimeoutExpired:
                print(f"NOT VERIFIED context-request-smoke {scenario} (timed out)", flush=True)
                return 2
            except OSError as error:
                print(f"NOT VERIFIED context-request-smoke {scenario} (could not start: {type(error).__name__})",
                      flush=True)
                return 2
            if completed.returncode:
                print(f"FAIL context-request-smoke {scenario} (exit {completed.returncode})", flush=True)
                if completed.stderr:
                    print(completed.stderr[-4000:], file=sys.stderr, flush=True)
                return 1
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["requests"] = stabilize(result["requests"], home)
            results[scenario] = result
        report = build_report(results, run_dir, host_source)
        checks = validate_report(report)
        if args.require_budget:
            report["budget_limits_bytes"] = CONTEXT_BUDGET
            checks.update(validate_budget(report))
        report["checks"] = checks
        print("REPORT " + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
        failed = [name for name, passed in checks.items() if not passed]
        if failed:
            print("FAIL context-request-smoke (" + "; ".join(failed) + ")", flush=True)
            return 1
        print(f"PASS context-request-smoke ({report['counts']['scenarios']} scenarios, "
              f"{report['counts']['captured_requests']} captured requests)", flush=True)
        return 0
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
