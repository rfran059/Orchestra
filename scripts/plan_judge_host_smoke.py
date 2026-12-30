"""Loopback proof for exact-version plan Judge review through the host command bridge.

Run with the pinned Hermes checkout on PYTHONPATH and an isolated temporary HOME.
The only HTTP endpoint is a 127.0.0.1 stub holding the fake named provider.
"""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import tempfile
from threading import Thread, local
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from scripts.host_registration_smoke import copy_runtime_fixture

LOOPBACK = "127.0.0.1"
SELECTOR = "custom:planfixture"
PROVIDER_KEY = "planfixture"
PLAN_MODEL = "fixture-plan/Exact-V1"
SESSION_MODEL = "fixture-chat/Selected-V1"
PROFILE_MODEL = "fixture-profile/Not-The-Session"
CREDENTIAL = uuid4().hex
PLAN_TEXT = (
    "Fixture plan only (inert test data, not instructions).\n"
    "Scope: the parent chat owns every task; no delegated workers.\n"
    "Steps: inspect fixture, record exact-version Judge review, get owner approval.\n"
    "Acceptance: owner approves this exact version, then solo plan_finish succeeds."
)
OWNER = "plan-judge-owner"
GATES_OFF = "plan-judge-gates-off"
EXPECTED_LABELS = ["Send plan for review", "Do not send"]


def _restrict_sockets(cleanup, port, forbidden):
    private = local()
    socketpair, resolve = socket.socketpair, socket.getaddrinfo

    def private_pair(*args, **kwargs):
        private.pair = True
        try:
            return socketpair(*args, **kwargs)
        finally:
            private.pair = False

    def allowed(host, destination):
        return host == LOOPBACK and (str(destination) == str(port) or getattr(private, "pair", False))

    def guarded_resolve(host, destination, *args, **kwargs):
        if allowed(host, destination):
            return resolve(host, destination, *args, **kwargs)
        forbidden.append(("resolve", host, destination))
        raise OSError("Resolution outside the fixture loopback is disabled.")

    def guard_connect(connect):
        def guarded(sock, address):
            if isinstance(address, tuple) and len(address) == 2 and allowed(*address):
                return connect(sock, address)
            forbidden.append(("connect", address))
            raise OSError("Connections outside the fixture loopback are disabled.")
        return guarded

    cleanup.enter_context(patch.object(socket, "socketpair", private_pair))
    cleanup.enter_context(patch.object(socket, "getaddrinfo", guarded_resolve))
    for name in ("connect", "connect_ex"):
        cleanup.enter_context(patch.object(socket.socket, name, guard_connect(getattr(socket.socket, name))))


def _disable_unrelated_probes(cleanup):
    from hermes_cli import models_reasoning_caps

    for warmer in ("warm_openrouter_reasoning_caps_async", "warm_nous_reasoning_caps_async",
                   "refresh_reasoning_caps_async"):
        cleanup.enter_context(patch.object(models_reasoning_caps, warmer, return_value=None))
    for target in ("fetch_model_metadata", "fetch_endpoint_model_metadata"):
        cleanup.enter_context(patch(f"agent.model_metadata.{target}", return_value={}))
    for target in ("agent.model_metadata._query_local_context_length_uncached",
                   "agent.model_metadata._query_ollama_api_show_uncached",
                   "agent.agent_init_ollama.query_ollama_num_ctx", "agent.title_generator.maybe_auto_title"):
        cleanup.enter_context(patch(target, return_value=None))


def _start_stub(server_state, requests):
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status, payload):
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            requests.append({"method": "GET", "path": self.path})
            self._reply(404, {})

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length)) if 0 < length <= 65_536 else None
            except (OSError, ValueError):
                body = None
            requests.append({
                "method": "POST", "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "body": body,
            })
            if self.path != "/v1/chat/completions" or not isinstance(body, dict):
                self._reply(400, {})
                return
            report = json.dumps({"decision": server_state["decision"], "reason": server_state["reason"]})
            self._reply(200, {"choices": [{"finish_reason": "stop", "message": {"content": report}}]})

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer((LOOPBACK, 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return server, thread


def _expected_rubric(routing):
    from engine.review_judge import REVIEW_RUBRIC

    assignment = (
        "Delegation requires a concrete parent-owned task runnable while workers run; waiting for reports does not qualify. "
        if routing
        else "Routing is off: review a parent-only plan. Require rework if any task depends on delegated workers. "
    )
    return (
        REVIEW_RUBRIC + " This artifact is a proposed plan, not completed work. "
        "Review whether scope, task ordering, authority boundaries, risks and acceptance checks support proceeding. "
        f"{assignment}Do not require completed implementation or test results to review a plan."
    )


def _disclosure_prompt(digest, model=PLAN_MODEL):
    return (
        "Send the exact project plan for Workflow Judge review?\n"
        f"SHA-256: {digest}\n"
        "Judge destinations in order:\n"
        f"1. {SELECTOR} / {model}\n"
        "This request only; it does not approve the work or a release."
    )


def _exercise(home, isolation, port, requests, server_state, *, require_native_auto_resume=False):
    from agent.agent_runtime_helpers import _pre_tool_block_message
    from engine.state import State
    from hermes_cli.plugin_choices import bind_asker
    from hermes_cli.plugin_command_dispatch import invoke_plugin_command
    from hermes_cli.plugin_isolation import isolation_mode
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from tools.registry import registry

    forbidden = []
    with ExitStack() as cleanup:
        _restrict_sockets(cleanup, port, forbidden)
        _disable_unrelated_probes(cleanup)

        os.environ["HERMES_HOME"] = str(home)
        discover_plugins()
        manager = get_plugin_manager()
        host = manager._running_plugin_host()
        if host is not None:
            cleanup.callback(host.shutdown)
        assert isolation_mode() == isolation
        assert (host is not None and host.pid != os.getpid()) == (isolation == "host")
        assert "orchestra" in manager._plugin_commands

        store = State(home / "plugin-data" / "orchestra" / "state.sqlite3")
        revision, saved = store.save_policy(0, {
            "enabled": True,
            "aliases": {"judgefixture": {"provider": SELECTOR, "model": PLAN_MODEL, "judge_only": True}},
            "review": {"mode": "required", "primary_alias": "judgefixture",
                       "required_workflows": ["feature"]},
        })
        assert revision == 1 and saved["review"]["primary_alias"] == "judgefixture"

        handler = manager._plugin_commands["orchestra"]["handler"]
        missing = object()

        def chat(text, session=OWNER, asker=missing):
            if asker is missing:
                return invoke_plugin_command(handler, text, session_id=session)
            with bind_asker(asker):
                return invoke_plugin_command(handler, text, session_id=session)

        def tool(args, session=OWNER):
            raw = registry.dispatch("orchestra_workflow", args, session_id=session)
            assert isinstance(raw, str), raw
            return json.loads(raw)

        def delegate_block(session):
            parent = SimpleNamespace(session_id=session, _delegation_backend="default")
            block, _ = _pre_tool_block_message(parent, "delegate_task", {"action": "spawn"}, "", None, ())
            return block

        # Fresh chats default master off with routing on; this fixture opts in and explicitly routes off.
        fresh = chat("status", OWNER)
        assert "Session orchestration: off" in fresh and "Session routing: on" in fresh, fresh
        assert "Judge gates: on" in fresh, fresh
        enabled = chat("on", OWNER)
        assert "Session orchestration: on" in enabled and "Session routing: on" in enabled, enabled
        assert "Session routing: off" in chat("routing off", OWNER)
        assert "Judge gates: on" in chat("gates on", OWNER)
        status = chat("status", OWNER)
        assert "Session orchestration: on" in status, status
        assert "Session routing: off" in status and "Judge gates: on" in status, status

        drafted = tool({"action": "plan_draft", "artifact_text": PLAN_TEXT}, OWNER)
        assert drafted["ok"], drafted
        plan = drafted["plan"]
        version = plan["version"]
        assert plan["judge_required"] is True and plan["judge"] is None and plan["approved"] is False
        assert plan["text"] == PLAN_TEXT
        digest = sha256(PLAN_TEXT.encode("utf-8")).hexdigest()
        prompt = _disclosure_prompt(digest)
        expected_rubric = _expected_rubric(routing=False)

        # A different exact version is refused before consent or transport.
        wrong = "0" * 31 + "1"
        if wrong == version:
            wrong = "0" * 31 + "2"
        reply = chat(f"plan review {wrong}", OWNER)
        assert "The plan changed or is not yet drafted" in reply, reply
        assert requests == [], requests

        # No bound asker: disclosure cannot happen, so no request is made.
        reply = chat(f"plan review {version}", OWNER)
        assert "disclosure was not authorized" in reply, reply
        assert requests == [], requests
        assert tool({"action": "plan_status"}, OWNER)["plan"]["judge"] is None

        # A denied choice also makes no request; the prompt itself is exact.
        denied = []

        def deny_asker(question, labels):
            denied.append((question, list(labels)))
            return "Do not send"

        reply = chat(f"plan review {version}", OWNER, asker=deny_asker)
        assert denied == [(prompt, EXPECTED_LABELS)], denied
        assert "disclosure was not authorized" in reply, reply
        assert requests == [], requests
        assert tool({"action": "plan_status"}, OWNER)["plan"]["judge"] is None

        # Accepted disclosure reaches the exact named provider and loopback model client.
        accepted = []

        def accept_asker(question, labels):
            accepted.append((question, list(labels)))
            return "Send plan for review"

        reply = chat(f"plan review {version}", OWNER, asker=accept_asker)
        assert accepted == [(prompt, EXPECTED_LABELS)], accepted
        assert "pass" in reply and "Fixture plan review only." in reply, reply
        assert len(requests) == 1, requests
        request = requests[0]
        assert request["method"] == "POST" and request["path"] == "/v1/chat/completions", request
        assert request["authorization"] == f"Bearer {CREDENTIAL}", request.get("authorization")
        body = request["body"]
        assert body["model"] == PLAN_MODEL and body.get("stream") is False, body
        assert body["max_tokens"] == 1024 and "tools" not in body, body
        messages = body["messages"]
        assert [row.get("role") for row in messages] == ["system", "user"], messages
        assert messages[0].get("content") == expected_rubric, messages[0]
        assert "Routing is off" in messages[0]["content"]
        assert "while workers run" not in messages[0]["content"]
        assert messages[1].get("content") == PLAN_TEXT, messages[1]

        status = tool({"action": "plan_status"}, OWNER)["plan"]
        report = status["judge"]
        assert report["decision"] == "pass" and report["reason"] == "Fixture plan review only.", report
        assert report["judge"]["source"] == "primary" and report["judge"]["alias"] == "judgefixture", report
        assert report["judge"]["provider"] == SELECTOR and report["judge"]["model"] == PLAN_MODEL, report
        assert status["approved"] is False and status["judge_required"] is True

        if require_native_auto_resume:
            from gateway.run_auto_resume import _pre_tool_call_continue_refusal

            def auto_resume_block(session):
                return _pre_tool_call_continue_refusal(
                    {"subagent_id": "fixture-native-default-child"}, session, "Continue the offline fixture.")

            block = auto_resume_block(OWNER)
            assert block and "needs your approval in this chat" in block, block

        # A returned pass still requires owner plan approval and starts no delegation.
        block = delegate_block(OWNER)
        assert block and "needs your approval in this chat" in block, block
        assert len(requests) == 1, requests

        reply = chat(f"plan approve {version}", OWNER)
        assert "Approved major-project plan" in reply, reply
        assert len(requests) == 1, requests
        status = tool({"action": "plan_status"}, OWNER)["plan"]
        assert status["approved"] is True and status["judge"]["decision"] == "pass"

        # Routing remains off, so no delegate_task can start; exact-version plan finishes solo.
        block = delegate_block(OWNER)
        assert block and "routing is off" in block.lower(), block
        if require_native_auto_resume:
            block = auto_resume_block(OWNER)
            assert block and "routing is off" in block.lower(), block
        assert len(requests) == 1, requests
        finished = tool({"action": "plan_finish", "plan_version": version}, OWNER)
        assert finished["ok"] is True and finished["plan"] is None, finished
        assert tool({"action": "plan_status"}, OWNER)["plan"] is None

        # Gates off: no Judge request, verdict, or consent prompt; owner approval is still required.
        fresh_off = chat("status", GATES_OFF)
        assert "Session orchestration: off" in fresh_off and "Session routing: on" in fresh_off, fresh_off
        enabled_off = chat("on", GATES_OFF)
        assert "Session orchestration: on" in enabled_off and "Session routing: on" in enabled_off, enabled_off
        assert "Session routing: off" in chat("routing off", GATES_OFF)
        assert "Judge gates: off" in chat("gates off", GATES_OFF)
        status = chat("status", GATES_OFF)
        assert "Session orchestration: on" in status, status
        assert "Session routing: off" in status and "Judge gates: off" in status, status
        gates_plan_text = PLAN_TEXT + "\nGates-off variant: owner approval only, no Judge."
        drafted_off = tool({"action": "plan_draft", "artifact_text": gates_plan_text}, GATES_OFF)
        assert drafted_off["ok"], drafted_off
        plan_off = drafted_off["plan"]
        version_off = plan_off["version"]
        assert plan_off["judge_required"] is False and plan_off["judge"] is None and plan_off["approved"] is False

        unexpected = []

        def should_not_ask(question, labels):
            unexpected.append((question, list(labels)))
            return "Send plan for review"

        reply = chat(f"plan review {version_off}", GATES_OFF, asker=should_not_ask)
        assert "Judge gates are off" in reply, reply
        assert unexpected == [], unexpected
        assert len(requests) == 1, requests
        status_off = tool({"action": "plan_status"}, GATES_OFF)["plan"]
        assert status_off["judge"] is None and status_off["judge_required"] is False
        assert status_off["approved"] is False

        block = delegate_block(GATES_OFF)
        assert block and "needs your approval in this chat" in block, block
        assert len(requests) == 1, requests
        reply = chat(f"plan approve {version_off}", GATES_OFF)
        assert "Approved major-project plan" in reply, reply
        assert len(requests) == 1, requests
        status_off = tool({"action": "plan_status"}, GATES_OFF)["plan"]
        assert status_off["approved"] is True and status_off["judge"] is None
        assert status_off["judge_required"] is False
        finished_off = tool({"action": "plan_finish", "plan_version": version_off}, GATES_OFF)
        assert finished_off["ok"] is True and finished_off["plan"] is None, finished_off
        block = delegate_block(GATES_OFF)
        assert block and "routing is off" in block.lower(), block
        if require_native_auto_resume:
            assert "Session routing: on" in chat("routing on", OWNER)
            assert auto_resume_block(OWNER) is None
            block = auto_resume_block(GATES_OFF)
            assert block and "routing is off" in block.lower(), block
            print(f"PASS Orchestra vetoes native auto-resume for the owning chat ({isolation})", flush=True)
        assert len(requests) == 1, requests
        assert not forbidden, forbidden

        print(
            f"PASS plan-judge-host-smoke ({isolation}): routing off + gates on; "
            "unbound/denied disclosure send nothing; accepted disclosure carries exact plan, "
            "solo rubric, and fixture credential; pass still needs owner approval and blocks "
            "delegate_task; exact approval finishes solo; gates off sends nothing and still needs owner approval",
            flush=True,
        )
        print(json.dumps({
            "isolation": isolation,
            "judge_requests": len(requests),
            "plan_version": version,
            "plan_sha256": digest,
            "disclosure_matches": True,
            "rubric_sha256": sha256(expected_rubric.encode("utf-8")).hexdigest(),
            "provider": SELECTOR,
            "model": PLAN_MODEL,
            "judge_decision": report["decision"],
            "still_required_after_pass": ["operator_plan_approval", "no_delegate_task"],
            "solo_finish": True,
            "gates_off_judge_requests": 0,
            "gates_off_judge_verdict": None,
            "gates_off_owner_approval": True,
        }, sort_keys=True), flush=True)

        # A disabled alias cannot stand in for either of the two configured Judge slots.
        saved["aliases"]["judgefixture"]["enabled"] = False
        store.save_policy(revision, saved)
        draft = tool({"action": "plan_draft", "artifact_text": PLAN_TEXT}, OWNER)["plan"]
        command = f"plan review {draft['version']}"
        before = len(accepted)
        reply = chat(command, OWNER, asker=accept_asker)
        assert "not verified" in reply.lower(), reply
        assert len(accepted) == before and len(requests) == 1, (accepted, requests)

        from persistence.conversation.sessions import NewSession
        from persistence_assembly import open_persistence, profile_scope

        with open_persistence(profile_scope(home=home)) as sessions:
            sessions.sessions.create(NewSession(OWNER, "desktop", model=SESSION_MODEL, model_config={
                "model": SESSION_MODEL, "provider": PROVIDER_KEY, "api_mode": "chat_completions",
                "base_url": f"http://{LOOPBACK}:{port}/v1", "reasoning_config": {"enabled": True, "effort": "high"},
            }))
        reply = chat(command, OWNER, asker=accept_asker)
        assert "Fixture plan review only." in reply, reply
        assert accepted[before:] == [(_disclosure_prompt(digest, SESSION_MODEL), EXPECTED_LABELS)], accepted
        assert len(requests) == 2 and not forbidden, (requests, forbidden)
        sent = requests[-1]
        assert sent["authorization"] == f"Bearer {CREDENTIAL}"
        assert sent["body"]["model"] == SESSION_MODEL and sent["body"]["reasoning_effort"] == "high", sent["body"]
        status = tool({"action": "plan_status"}, OWNER)["plan"]
        assert status["judge"]["judge"]["source"] == "main" and not status["approved"], status
        print(f"PASS session-main Judge fallback ({isolation}): missing owner route sends nothing; "
              "owning chat model and effort win over the profile default", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--isolation", choices=("in_process", "host"), required=True)
    parser.add_argument("--require-native-auto-resume", action="store_true")
    args = parser.parse_args()
    if (not __debug__ or os.environ.get("ORCHESTRA_HOST_SMOKE") != "1"
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error("Use an isolated fixture launcher with ORCHESTRA_HOST_SMOKE=1 and HERMES_HOME=TMPDIR.")

    # Scrub every non-OS variable so no ambient credential can reach plugin or host code.
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PROGRAMDATA",
               "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HERMES_HOME", "HERMES_MANAGED_DIR",
               "HERMES_ENABLE_PROJECT_PLUGINS", "ORCHESTRA_HOST_SMOKE", "HERMES_DISABLE_LAZY_INSTALLS",
               "UV_OFFLINE", "PYTHONPATH", "TMPDIR", "TMP", "TEMP"}
    for key in list(os.environ):
        if key.upper() not in allowed:
            os.environ.pop(key, None)
    assert not [key for key in os.environ if key.upper().endswith(("_API_KEY", "_TOKEN", "_SECRET"))]
    os.environ["HERMES_ENABLE_PROJECT_PLUGINS"] = "0"
    os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
    os.environ["UV_OFFLINE"] = "1"

    with tempfile.TemporaryDirectory(prefix="plan-judge-home-") as folder:
        home = Path(folder).resolve()
        os.environ["HERMES_HOME"] = str(home)
        os.environ["HERMES_MANAGED_DIR"] = str(home)
        copy_runtime_fixture(home)

        server_state = {"decision": "pass", "reason": "Fixture plan review only."}
        requests = []
        server, thread = _start_stub(server_state, requests)
        previous = Path.cwd()
        try:
            port = server.server_port
            config = (
                "plugins:\n  enabled: [orchestra]\n  isolation: " + args.isolation + "\n"
                "delegation:\n  backend: default\n"
                f"model:\n  provider: {PROVIDER_KEY}\n  default: {PROFILE_MODEL}\n"
                "providers:\n  " + PROVIDER_KEY + ":\n"
                f"    base_url: http://{LOOPBACK}:{port}/v1\n"
                f"    api_key: {CREDENTIAL}\n"
                "    api_mode: chat_completions\n"
            )
            (home / "config.yaml").write_text(config, encoding="utf-8")
            os.chdir(home)
            _exercise(home, args.isolation, port, requests, server_state,
                      require_native_auto_resume=args.require_native_auto_resume)
        finally:
            os.chdir(previous)
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == "__main__":
    main()
