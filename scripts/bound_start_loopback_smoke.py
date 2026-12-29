"""Run a real Hermes child against a synthetic streaming HTTP endpoint."""

import argparse
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
from threading import Thread, local
from unittest.mock import patch
from uuid import uuid4

from engine.state import State
from scripts.host_registration_smoke import _render_timeline, copy_runtime_fixture

LOOPBACK = "127.0.0.1"
HTTP_PATH = "/fixture/v1/chat/completions"
MODEL = "fixture/Exact-Case"
FALLBACK_MODEL = "fixture/Alternate"
SELECTOR = "custom:loopback-fixture"
CREDENTIAL_ENV = "ORCHESTRA_LOOPBACK_CREDENTIAL"
GOAL = "Return the synthetic canary marker."
PARENT_SESSION = "loopback-parent"


def _start_endpoint(cleanup, credential, marker, requests, used):
    base = {"id": "fixture-chat", "object": "chat.completion.chunk", "created": 1, "model": MODEL}
    chunks = (
        {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": marker}, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
    )
    response = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()

    class Endpoint(BaseHTTPRequestHandler):
        def parse_request(self):
            if not super().parse_request():
                return False
            self.observation = {"path_matches": self.command == "POST" and self.path == HTTP_PATH}
            requests.append(self.observation)
            return True

        def do_POST(self):
            self.connection.settimeout(5)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 262_144:
                    raise ValueError("Invalid fixture body length.")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Expected a fixture request object.")
            except (OSError, ValueError):
                self.send_error(400)
                return
            messages = body.get("messages")
            self.observation.update(
                authorized=self.headers.get("Authorization") == f"Bearer {credential}",
                model_matches=body.get("model") == MODEL,
                goal_matches=isinstance(messages, list) and any(
                    isinstance(row, dict) and row.get("role") == "user" and GOAL in str(row.get("content", ""))
                    for row in messages),
                streaming=body.get("stream") is True,
                reasoning_effort=body.get("reasoning_effort"),
                admission_count=used(),
            )
            if not all(self.observation.values()) or self.observation["admission_count"] != 1:
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *_args):
            pass

    server = cleanup.enter_context(ThreadingHTTPServer((LOOPBACK, 0), Endpoint))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cleanup.callback(thread.join, 5)
    cleanup.callback(server.shutdown)
    return server.server_port


def _restrict_test_process_sockets(cleanup, port, refused, *, other_ports=()):
    internal = local()
    ports = {str(value) for value in (port, *other_ports)}
    socketpair, resolve = socket.socketpair, socket.getaddrinfo

    def private_socketpair(*args, **kwargs):
        # Windows builds asyncio's private socketpair via a TCP loopback connection.
        internal.pair = True
        try:
            return socketpair(*args, **kwargs)
        finally:
            internal.pair = False

    def allowed(host, destination):
        return host == LOOPBACK and (str(destination) in ports or getattr(internal, "pair", False))

    def guarded_resolve(host, destination, *args, **kwargs):
        if allowed(host, destination):
            return resolve(host, destination, *args, **kwargs)
        refused.append("resolve")
        raise OSError("Resolution outside the loopback fixture is disabled.")

    def guard_connect(connect):
        def guarded(sock, address):
            if isinstance(address, tuple) and len(address) == 2 and allowed(*address):
                return connect(sock, address)
            refused.append("connect")
            raise OSError("Connections outside the loopback fixture are disabled.")
        return guarded

    cleanup.enter_context(patch.object(socket, "socketpair", private_socketpair))
    cleanup.enter_context(patch.object(socket, "getaddrinfo", guarded_resolve))
    for name in ("connect", "connect_ex"):
        cleanup.enter_context(patch.object(socket.socket, name, guard_connect(getattr(socket.socket, name))))


def _disable_unrelated_network_probes(cleanup):
    from hermes_cli import models_reasoning_caps

    for warmer in ("warm_openrouter_reasoning_caps_async", "warm_nous_reasoning_caps_async", "refresh_reasoning_caps_async"):
        cleanup.enter_context(patch.object(models_reasoning_caps, warmer, return_value=None))
    for target in ("fetch_model_metadata", "fetch_endpoint_model_metadata"):
        cleanup.enter_context(patch(f"agent.model_metadata.{target}", return_value={}))
    for target in ("agent.model_metadata._query_local_context_length_uncached",
                   "agent.model_metadata._query_ollama_api_show_uncached",
                   "agent.agent_init_ollama.query_ollama_num_ctx", "agent.title_generator.maybe_auto_title"):
        cleanup.enter_context(patch(target, return_value=None))


def _identify(selector):
    return {"status": "named", "selector": SELECTOR} if selector == SELECTOR else None


def _usage(overview):
    return {row["alias"]: row["used"] for row in overview["active"]}


def _check_continuation_refused(parent, subagent_id):
    from agent.subagents import registry, spawn
    from persistence_assembly import open_persistence, profile_scope

    def durable_record():
        with open_persistence(profile_scope(), eager=True) as persistence:
            return persistence.coordination.get_subagent(subagent_id=subagent_id)

    record = durable_record()
    assert record is not None and record.document.get("allow_continuation") is False

    def attempt():
        result = json.loads(spawn.delegate_task(action="continue", subagent_id=subagent_id,
                                                message="Continue this fixture task.", parent_agent=parent))
        assert result == {"error": "This route does not allow continuation. Spawn a new task instead."}, result
        assert durable_record() == record

    with registry._active_subagents_lock:
        retained = registry._recent_subagents[subagent_id]
        assert retained["state"] == "resumable" and retained["resume"]["route"].allow_continuation is False
    attempt()
    # Force durable lookup without replacing the real ledger or restarting a gateway.
    with registry._active_subagents_lock:
        assert registry._recent_subagents.pop(subagent_id) is retained
    try:
        attempt()
    finally:
        with registry._active_subagents_lock:
            registry._recent_subagents[subagent_id] = retained


def _run_delegations(cleanup, isolation, marker, requests, store, *, observe_outcomes):
    from agent.deadline import poll_until
    from agent.subagents import spawn
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from run_agent import AIAgent

    discover_plugins()
    host = get_plugin_manager()._running_plugin_host()
    if host is not None:
        cleanup.callback(host.shutdown)
    if isolation == "host":
        assert host is not None and host.pid != os.getpid(), "Expected a separate plugin host."
    else:
        assert host is None, "The in-process fixture unexpectedly started a plugin host."

    parent = AIAgent(model="unrouted-parent", api_key=uuid4().hex, base_url="https://parent.invalid/v1",
                     provider="custom", api_mode="chat_completions", max_iterations=5, platform="cli",
                     enabled_toolsets=[], quiet_mode=True, skip_context_files=True, skip_memory=True,
                     skip_background_review=True, session_id=PARENT_SESSION)
    cleanup.callback(parent.close)
    def snapshot():
        return store.overview(identify=_identify)

    def receipt_count():
        uri = store.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            return conn.execute("SELECT COUNT(*) FROM bound_start_receipts").fetchone()[0]

    assert _usage(snapshot()) == {"loopback": 0, "fallback": 0} and receipt_count() == 0
    # Hermes selects both routes before either worker requests a start. The
    # primary has one slot. The losing worker must not reselect the eligible fallback.
    result = json.loads(spawn.delegate_task(parent_agent=parent, tasks=[{"goal": GOAL}, {"goal": GOAL}]))
    rows = result.get("results", [])
    expected = [{"path_matches": True, "authorized": True, "model_matches": True, "goal_matches": True,
                 "streaming": True, "reasoning_effort": "high", "admission_count": 1}]
    assert requests == expected, f"Unexpected fixture request metadata: {requests}"
    assert sorted(row.get("status", "") for row in rows) == ["completed", "error"], result
    child, = (row for row in rows if row["status"] == "completed")
    assert child.get("summary") == marker, "Child summary did not return the endpoint's marker."
    if observe_outcomes:
        assert poll_until(lambda: any(row["detail"].get("child_outcome") == "completed"
                                      for row in snapshot()["events"]), 4, 0.05), snapshot()
    admitted = snapshot()
    assert [row["kind"] for row in admitted["events"]] == ["route_refused", "route_admitted", "policy_saved"], admitted["events"]
    assert admitted["events"][0]["detail"] == {
        "role": "scout", "revision": 1, "reason": "admission_limit",
        "skipped": [{"alias": "loopback", "reason": "admission_limit"}],
    }, admitted["events"][0]
    assert _usage(admitted) == {"loopback": 1, "fallback": 0} and receipt_count() == 1
    alternate = store.propose_bound_start({"goal": GOAL}, identify=_identify, require_cutover=True)
    assert (alternate.alias, alternate.model) == ("fallback", FALLBACK_MODEL)
    _check_continuation_refused(parent, child["subagent_id"])
    # Force the next observation across a clock tick. The timestamp is not
    # stored state; compare every other field as well as the request and ledger.
    with patch.object(store, "clock", return_value=admitted["admissions_as_of"] + 1):
        after_continuation = snapshot()
    assert after_continuation["admissions_as_of"] == admitted["admissions_as_of"] + 1

    def without_observation_time(overview):
        return {key: value for key, value in overview.items() if key != "admissions_as_of"}

    assert (requests == expected and without_observation_time(after_continuation) == without_observation_time(admitted)
            and receipt_count() == 1), (
        "A refused continuation must not send a request, change Orchestra state, or create a receipt.")

    refused = json.loads(spawn.delegate_task(parent_agent=parent, tasks=[{"goal": GOAL, "alias": "loopback"}]))
    assert not refused.get("results") and refused.get("error") == (
        "The delegation backend refused a bound start (admission_limit)."), "Expected the exhausted route to report admission_limit."
    after = snapshot()
    assert requests == expected and after["active"] == admitted["active"] and receipt_count() == 1, (
        "A refused route must not send a request, debit the ledger, or create a receipt.")
    assert after["events"][1:] == admitted["events"] and after["events"][0]["kind"] == "route_refused", after["events"]

    if observe_outcomes:
        from agent.subagents.bound_start import BoundChildStart

        gate = BoundChildStart.refusal

        def close_after_commit(self, worker):
            assert gate(self, worker) is None, "The fixture must commit before closing the child."
            return "Synthetic pre-entry closure."

        with patch.object(BoundChildStart, "refusal", close_after_commit):
            refused = json.loads(spawn.delegate_task(parent_agent=parent, tasks=[{"goal": GOAL, "alias": "fallback"}]))
        assert [row.get("status") for row in refused["results"]] == ["error"], refused
        assert poll_until(lambda: snapshot()["events"][0]["detail"].get("child_outcome") == "never_started",
                          4, 0.05), snapshot()
        assert requests == expected and receipt_count() == 2, "Observation must not launch, refund, or debit again."


def _dashboard_overview(home):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from hermes_cli.web_server_dashboard import _mount_one_plugin_api

    package = home / "plugins" / "orchestra"
    panel = {"_api_file": "plugin_api.py", "_dir": str(package / "dashboard"),
             "source": "user", "name": "orchestra", "_named_provider_identity": True}
    path = "/api/plugins/orchestra/overview"
    app = FastAPI()
    assert _mount_one_plugin_api(app, panel, {"orchestra"}, set())
    session = uuid4().hex
    with patch.object(web_server, "_SESSION_TOKEN", session), TestClient(app) as client:
        denied = client.get(path)
        assert denied.status_code == 401 and denied.headers.get("cache-control") == "no-store"
        response = client.get(path, headers={web_server._SESSION_HEADER_NAME: session})
        assert response.status_code == 200 and response.headers.get("cache-control") == "no-store"
        return response.json()


def _exercise(home, isolation, timeline_render, observe_outcomes=False):
    from engine.host import _supports_parallel_slots

    # These are deliberate quota tests, not legacy alias-table values.
    quota_schema = {"parallel": 0} if _supports_parallel_slots() else {}
    store = State(home / "plugin-data" / "orchestra" / "state.sqlite3")
    store.upgrade_admission_storage()
    store.upgrade_bound_start_storage()
    if observe_outcomes:
        assert store.upgrade_bound_outcome_storage()
    assert store.session_controls.read(PARENT_SESSION) == {
        "orchestration": False, "gates": True, "routing": True}
    store.session_controls.set(PARENT_SESSION, "orchestration", True)
    store.save_policy(0, {"enabled": True, "roles": {"scout": ["loopback", "fallback"]}, "aliases": {
        "loopback": {"provider": SELECTOR, "model": MODEL, "request_limit": 1, "reasoning_effort": "high", **quota_schema},
        "fallback": {"provider": SELECTOR, "model": FALLBACK_MODEL, "request_limit": 1, **quota_schema},
    }}, identify=_identify)
    assert store.get_policy()[1]["aliases"]["loopback"]["reasoning_effort"] == "high"

    def used():
        return sum(_usage(store.overview(identify=_identify)).values())

    credential, marker = uuid4().hex, f"orchestra-canary-{uuid4().hex}"
    requests, refused_connections = [], []
    with ExitStack() as cleanup:
        port = _start_endpoint(cleanup, credential, marker, requests, used)
        _restrict_test_process_sockets(cleanup, port, refused_connections)
        (home / "config.yaml").write_text(
            f"plugins:\n  enabled: [orchestra]\n  isolation: {isolation}\n"
            "delegation:\n  backend: orchestra\n  max_concurrent_children: 2\n  backends:\n    orchestra:\n"
            "      admission_protocol: bound-start-v1\n"
            f"      observe_bound_child_outcomes: {str(observe_outcomes).lower()}\n"
            f"providers:\n  loopback-fixture:\n    base_url: http://{LOOPBACK}:{port}/fixture/v1\n"
            f"    key_env: {CREDENTIAL_ENV}\n"
            f"    models:\n      {MODEL}:\n        reasoning_efforts: [low, medium, high]\n", encoding="utf-8")
        os.environ[CREDENTIAL_ENV] = credential
        cleanup.callback(os.environ.pop, CREDENTIAL_ENV, None)
        _disable_unrelated_network_probes(cleanup)
        _run_delegations(cleanup, isolation, marker, requests, store, observe_outcomes=observe_outcomes)
        overview = _dashboard_overview(home) if timeline_render or observe_outcomes else store.overview(identify=_identify)
    assert not refused_connections, f"Unexpected socket attempts in test process: {refused_connections}"
    events = overview["events"]
    if observe_outcomes:
        assert events[0]["kind"] == "route_admitted" and events[0]["detail"] == {
            "role": "model", "revision": 1, "alias": "fallback", "reason": "bound_start", "skipped": [],
            "child_outcome": "never_started",
        }, events[0]
        admissions = events[1:]
    else:
        admissions = events
    assert [row["kind"] for row in admissions] == ["route_refused", "route_refused", "route_admitted", "policy_saved"], events
    assert admissions[0]["detail"] == {
        "role": "model", "revision": 1, "reason": "no_eligible_route",
        "skipped": [{"alias": "loopback", "reason": "admission_limit"}],
    }, admissions[0]
    assert admissions[1]["detail"]["reason"] == "admission_limit", admissions[1]
    expected_admission = {
        "role": "scout", "revision": 1, "alias": "loopback", "reason": "bound_start", "skipped": [],
    }
    if observe_outcomes:
        expected_admission["child_outcome"] = "completed"
    assert admissions[2]["detail"] == expected_admission, admissions[2]
    assert marker not in json.dumps(events), "Child output leaked into the audit feed."
    assert _usage(overview) == {"loopback": 1, "fallback": int(observe_outcomes)}
    if timeline_render:
        _render_timeline(home, home / "plugins" / "orchestra" / "desktop" / "plugin.js", overview,
                         scenario="loopback-outcomes" if observe_outcomes else "loopback")
        print(f"PASS host-bound-loopback-timeline ({isolation}; authenticated snapshot, real React)", flush=True)
    print(json.dumps({"isolation": isolation, "request": requests[0], "refusal": "admission_limit",
                      "commit_refusal": "admission_limit",
                      "fallback_admissions": _usage(overview)["fallback"],
                      "continuation_refused": ["retained", "durable"],
                      "http_requests": len(requests), "admissions": used(), "unexpected_socket_attempts": 0,
                      "audit_events": [{"kind": row["kind"], "detail": row["detail"]} for row in events],
                      "real_provider_execution": "not_exercised"}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolation", required=True, choices=("in_process", "host"))
    parser.add_argument("--timeline-render", action="store_true", help="verify the authenticated audit snapshot in React")
    parser.add_argument("--observe-outcomes", action="store_true", help="exercise host-worker outcome publication")
    args = parser.parse_args()
    if (not __debug__ or os.environ.get("ORCHESTRA_HOST_SMOKE") != "1" or CREDENTIAL_ENV in os.environ
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error("Use scripts/verify.py --host-source CHECKOUT --bound-start-loopback to isolate the fixture.")
    # The verifier removes the outer home after this process releases Windows handles.
    home = Path(tempfile.mkdtemp(prefix="orchestra-bound-loopback-")).resolve()
    os.environ["HERMES_HOME"] = str(home)
    copy_runtime_fixture(home)
    os.chdir(home)
    _exercise(home, args.isolation, args.timeline_render, args.observe_outcomes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
