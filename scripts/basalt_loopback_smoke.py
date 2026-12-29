"""Prove Orchestra's Basalt preflight and exact worker launch without real inference."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, Thread
from uuid import uuid4

from engine.state import State
from scripts.bound_start_loopback_smoke import (
    CREDENTIAL_ENV, LOOPBACK, _disable_unrelated_network_probes, _restrict_test_process_sockets,
)
from scripts.host_registration_smoke import copy_runtime_fixture

SELECTOR = "custom:basalt"
FALLBACK_SELECTOR = "custom:hostedfixture"
FALLBACK_MODEL = "HostedCanary"
PARENT_SESSION = "basalt-fixture-parent"
OUTSIDE_SESSION = "basalt-fixture-outside"
MODELS = {"qwen": "Qwen4", "glimmer": "Glimmer", "nemo": "Nemo"}
MARKER = "BASALT_LOOPBACK_OK"
HOLD = "Hold the synthetic Qwen worker until the fixture releases it."


def _endpoint(cleanup, credential, online, wire, *, before_reply=None):
    class Endpoint(BaseHTTPRequestHandler):
        def authorized(self):
            return self.headers.get("Authorization") == f"Bearer {credential}"

        def send_body(self, status, media, body):
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            authorized = self.authorized()
            wire.append(("GET", self.path, authorized))
            document = {"service": "basalt", "model": "Qwen4", "loaded": True, "activity": {"in_flight": 0},
                        "models": [{"id": m, "status": {"value": "unloaded"}} for m in MODELS.values()]}
            status = 401 if not authorized else 404 if self.path != "/v1/status" else 200 if online[0] else 503
            self.send_body(status, "application/json", json.dumps(document).encode())

        def do_POST(self):
            self.connection.settimeout(5)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 262144:
                self.send_error(400)
                return
            request = json.loads(self.rfile.read(length))
            model = request.get("model")
            authorized = self.authorized()
            wire.append(("POST", self.path, authorized, model))
            if (not online[0] or not authorized or self.path != "/v1/chat/completions"
                    or model not in (*MODELS.values(), FALLBACK_MODEL)):
                self.send_error(400)
                return
            if before_reply is not None and not before_reply(request):
                self.send_error(408)
                return
            base = {"id": "basalt-fixture", "object": "chat.completion.chunk", "created": 1, "model": model}
            chunks = [
                {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": MARKER}, "finish_reason": None}]},
                {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            ]
            body = ("".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
            self.send_body(200, "text/event-stream", body)

        def log_message(self, *_):
            pass

    server = cleanup.enter_context(ThreadingHTTPServer((LOOPBACK, 0), Endpoint))
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
    thread.start()
    cleanup.callback(thread.join, 5)
    cleanup.callback(server.shutdown)
    return server.server_port


def _exercise(home, isolation, unsupported, *, resident_identity=False):
    selector = "custom:renamed-resident" if resident_identity else SELECTOR
    fallback_selector = SELECTOR if resident_identity else FALLBACK_SELECTOR
    store = State(home / "plugin-data" / "orchestra" / "state.sqlite3")
    store.upgrade_admission_storage()
    store.upgrade_bound_start_storage()
    store.upgrade_bound_outcome_storage()
    for session in (PARENT_SESSION, OUTSIDE_SESSION):
        assert store.session_controls.read(session) == {"orchestration": False, "gates": True, "routing": True}
        store.session_controls.set(session, "orchestration", True)
    def identify(name):
        return {"status": "named", "selector": name} if name in (selector, fallback_selector) else None

    aliases = {alias: {"provider": selector, "model": model, "request_limit": 10} for alias, model in MODELS.items()}
    aliases["fallback"] = {"provider": fallback_selector, "model": FALLBACK_MODEL, "request_limit": 10}
    store.save_policy(0, {"enabled": True, "aliases": aliases, "roles": {"scout": [*MODELS, "fallback"]}},
                      identify=identify)

    def receipts():
        with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute("SELECT model FROM bound_start_receipts ORDER BY rowid").fetchall()

    wire, forbidden, online = [], [], [False]
    credential = uuid4().hex
    entered, release = Event(), Event()

    def hold_qwen(request):
        if HOLD in json.dumps(request.get("messages", [])):
            assert request.get("model") == "Qwen4", request.get("model")
            entered.set()
            return release.wait(20)
        return True

    with ExitStack() as cleanup:
        port = _endpoint(cleanup, credential, online, wire, before_reply=hold_qwen)
        fallback_port = _endpoint(cleanup, credential, online, wire) if resident_identity else port
        _restrict_test_process_sockets(cleanup, port, forbidden, other_ports=(fallback_port,))
        _disable_unrelated_network_probes(cleanup)
        registry_config = (f"      resident_engines:\n        'http://{LOOPBACK}:{port}': basalt\n"
                           if resident_identity else "")
        (home / "config.yaml").write_text(
            f"plugins:\n  enabled: [orchestra]\n  isolation: {isolation}\n"
            "delegation:\n  backend: orchestra\n  max_concurrent_children: 2\n  max_spawn_depth: 3\n"
            "  backends:\n    orchestra:\n"
            "      admission_protocol: bound-start-v1\n      observe_bound_child_outcomes: true\n"
            f"{registry_config}providers:\n  {selector.split(':', 1)[1]}:\n"
            f"    base_url: http://{LOOPBACK}:{port}/v1\n    key_env: {CREDENTIAL_ENV}\n"
            f"  {fallback_selector.split(':', 1)[1]}:\n"
            f"    base_url: http://{LOOPBACK}:{fallback_port}/v1\n    key_env: {CREDENTIAL_ENV}\n",
            encoding="utf-8",
        )
        os.environ[CREDENTIAL_ENV] = credential
        cleanup.callback(os.environ.pop, CREDENTIAL_ENV, None)
        from agent.subagents import registry, spawn
        from hermes_cli.plugins import discover_plugins, get_plugin_manager
        from run_agent import AIAgent

        discover_plugins()
        plugin_host = get_plugin_manager()._running_plugin_host()
        if plugin_host is not None:
            cleanup.callback(plugin_host.shutdown)
        assert (plugin_host is not None and plugin_host.pid != os.getpid()) == (isolation == "host")
        def build_parent(session, endpoint, name):
            agent = AIAgent(model="Qwen4", api_key=credential, base_url=f"http://{LOOPBACK}:{endpoint}/v1",
                            provider="custom", api_mode="chat_completions", max_iterations=5, platform="cli",
                            enabled_toolsets=[], quiet_mode=True, skip_context_files=True, skip_memory=True,
                            skip_background_review=True, session_id=session)
            agent.requested_provider = name
            cleanup.callback(agent.close)
            return agent

        parent = build_parent(PARENT_SESSION, port, selector)
        other = build_parent(OUTSIDE_SESSION, fallback_port, fallback_selector)

        def delegate(alias, caller=parent, goal="Return the synthetic fixture marker."):
            result = json.loads(spawn.delegate_task(parent_agent=caller, tasks=[{"goal": goal, "alias": alias}]))
            if "results" not in result:
                return result
            row, = result["results"]
            return row

        def usage():
            return {row["alias"]: row["used"] for row in store.overview(identify=identify)["active"]}

        empty = dict.fromkeys(aliases, 0)

        if unsupported:
            online[0] = True  # Refusal must be caused by the missing guard, not a dead service.
            rejected = delegate("qwen")
            assert rejected.get("error") and not wire and not receipts() and not forbidden, (rejected, wire, receipts())
            assert usage() == empty, usage()
            print(f"PASS host-orchestra-basalt-unsupported ({isolation}): no HTTP, receipt, or admission debit")
            return

        get = ("GET", "/v1/status", True)
        offline = delegate("qwen")
        assert offline["status"] == "error" and "unavailable" in offline["error"], offline
        assert wire == [get] and not receipts(), (wire, receipts())
        assert usage() == empty, usage()
        online[0] = True
        assert delegate("qwen")["summary"] == MARKER
        assert wire == [get, get, ("POST", "/v1/chat/completions", True, "Qwen4")]
        for alias in ("glimmer", "nemo"):
            blocked = delegate(alias)
            assert blocked["status"] == "error" and "another model" in blocked["error"], blocked
        assert len(wire) == 3 and receipts() == [("Qwen4",)]
        with ThreadPoolExecutor(max_workers=1) as workers:
            held = workers.submit(delegate, "qwen", other, HOLD)
            try:
                assert entered.wait(15), held.result(timeout=1) if held.done() else "Qwen4 did not reach HTTP"
                with registry._active_subagents_lock:
                    child, = [row["agent"] for row in registry._active_subagents.values() if row.get("goal") == HOLD]
                child_session = getattr(child, "session_id", None)
                assert isinstance(child_session, str) and child_session, child_session
                assert store.session_controls.read(child_session)["routing"] is True
                store.session_controls.set(child_session, "orchestration", True)
                assert wire[3:] == [get, ("POST", "/v1/chat/completions", True, "Qwen4")], wire
                for caller in (other, child):
                    for alias in ("glimmer", "nemo"):
                        blocked = delegate(alias, caller)
                        assert blocked.get("status") == "error" and "another model" in blocked.get("error", ""), blocked
                assert len(wire) == 5 and receipts() == [("Qwen4",), ("Qwen4",)], (wire, receipts())
                assert usage() == {**empty, "qwen": 2}, usage()
            finally:
                release.set()
            assert held.result(timeout=15)["summary"] == MARKER
            assert delegate("glimmer", other)["summary"] == MARKER
        assert wire[5:] == [get, ("POST", "/v1/chat/completions", True, "Glimmer")], wire
        assert receipts() == [("Qwen4",), ("Qwen4",), ("Glimmer",)] and not forbidden, (receipts(), forbidden)
        # The fallback was a runnable route throughout, but explicit alias refusal never selected it.
        assert delegate("fallback")["summary"] == MARKER
        assert wire[7:] == [("POST", "/v1/chat/completions", True, FALLBACK_MODEL)], wire
        assert usage() == {**empty, "qwen": 2, "glimmer": 1, "fallback": 1}, usage()
    print(f"PASS host-orchestra-basalt ({isolation}, renamed={resident_identity}): offline=no POST/debit; exact recovery; "
          "live Qwen4 sibling/nested Glimmer and Nemo refused; no fallback; release verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolation", choices=("in_process", "host"), required=True)
    parser.add_argument("--unsupported", action="store_true", help="use the pinned host without the guard overlay")
    parser.add_argument("--resident-identity", action="store_true", help="exercise a renamed, registered endpoint")
    args = parser.parse_args()
    if (not __debug__ or os.environ.get("ORCHESTRA_HOST_SMOKE") != "1" or CREDENTIAL_ENV in os.environ
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error("Use scripts/verify.py --host-source CHECKOUT --basalt to isolate the fixture.")
    home = Path(tempfile.mkdtemp(prefix="orchestra-basalt-")).resolve()
    os.environ["HERMES_HOME"] = str(home)
    copy_runtime_fixture(home)
    os.chdir(home)
    _exercise(home, args.isolation, args.unsupported, resident_identity=args.resident_identity)


if __name__ == "__main__":
    main()
