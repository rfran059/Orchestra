"""Exercise session slots through Hermes's real worker launch and exact local HTTP delivery."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from engine.state import State
from scripts.basalt_loopback_smoke import MARKER, MODELS, _endpoint
from scripts.bound_start_loopback_smoke import (
    CREDENTIAL_ENV, LOOPBACK, _disable_unrelated_network_probes, _restrict_test_process_sockets,
)
from scripts.host_registration_smoke import copy_runtime_fixture

SELECTOR = "custom:parallelfixture"
ROOT_SESSION = "parallel-fixture-root"
OTHER_SESSION = "parallel-fixture-other"
HOLD = "Hold this synthetic worker until the fixture releases it."
QUICK = "Return the synthetic fixture marker directly."
DETACH = "Return the synthetic marker, then hold worker exit until released."


def _exercise(home, isolation, *, unsupported):
    store = State(home / "plugin-data" / "orchestra" / "state.sqlite3")
    store.upgrade_admission_storage()
    store.upgrade_bound_start_storage()
    store.upgrade_bound_outcome_storage()
    for session in (ROOT_SESSION, OTHER_SESSION):
        assert store.session_controls.read(session) == {"orchestration": False, "gates": True, "routing": True}
        store.session_controls.set(session, "orchestration", True)
    store.save_policy(0, {"enabled": True, "max_parallel": 1, "aliases": {
        alias: {"provider": SELECTOR, "model": model, "parallel": 1 if alias == "qwen" else 0}
        for alias, model in MODELS.items()
    }}, identify=lambda name: {"status": "named", "selector": name} if name == SELECTOR else None)

    def receipts():
        with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as conn:
            return [row[0] for row in conn.execute("SELECT model FROM bound_start_receipts ORDER BY rowid")]

    wire, forbidden = [], []
    entered = {alias: Event() for alias in ("qwen", "glimmer")}
    release = Event()
    credential = uuid4().hex

    def hold_worker(request):
        if not any(HOLD in str(row.get("content", "")) for row in request.get("messages", [])
                   if isinstance(row, dict) and row.get("role") == "user"):
            return True
        alias = next(alias for alias, model in MODELS.items() if request.get("model") == model)
        entered[alias].set()
        return release.wait(30)

    with ExitStack() as cleanup:
        port = _endpoint(cleanup, credential, [True], wire, before_reply=hold_worker)
        _restrict_test_process_sockets(cleanup, port, forbidden)
        _disable_unrelated_network_probes(cleanup)
        (home / "config.yaml").write_text(
            f"plugins:\n  enabled: [orchestra]\n  isolation: {isolation}\n"
            "delegation:\n  backend: orchestra\n  max_concurrent_children: 2\n  max_spawn_depth: 3\n"
            "  backends:\n    orchestra:\n      admission_protocol: bound-start-v1\n"
            "      observe_bound_child_outcomes: true\n"
            f"providers:\n  parallelfixture:\n    base_url: http://{LOOPBACK}:{port}/v1\n    key_env: {CREDENTIAL_ENV}\n",
            encoding="utf-8",
        )
        os.environ[CREDENTIAL_ENV] = credential
        cleanup.callback(os.environ.pop, CREDENTIAL_ENV, None)
        from agent.subagents import registry, spawn
        from engine.host import delegation_settings
        from hermes_cli.plugins import discover_plugins, get_plugin_manager
        from run_agent import AIAgent

        discover_plugins()
        plugin_host = get_plugin_manager()._running_plugin_host()
        if plugin_host is not None:
            cleanup.callback(plugin_host.shutdown)
        assert (plugin_host is not None and plugin_host.pid != os.getpid()) == (isolation == "host")
        assert delegation_settings() == {"max_concurrent_children": 2, "session_slots": not unsupported}

        def parent(session):
            agent = AIAgent(model="Nemo", api_key=credential, base_url=f"http://{LOOPBACK}:{port}/v1",
                            provider="custom", api_mode="chat_completions", max_iterations=5, platform="cli",
                            enabled_toolsets=[], quiet_mode=True, skip_context_files=True, skip_memory=True,
                            skip_background_review=True, session_id=session)
            agent.requested_provider = SELECTOR
            cleanup.callback(agent.close)
            return agent

        def delegate(agent, alias, goal=QUICK):
            result = json.loads(spawn.delegate_task(parent_agent=agent, tasks=[{"goal": goal, "alias": alias}]))
            rows = result.get("results")
            if rows is None:
                return result
            row, = rows
            return row

        root = parent(ROOT_SESSION)
        if unsupported:
            rejected = delegate(root, "qwen")
            assert rejected.get("error") and not wire and not receipts() and not forbidden, (rejected, wire, receipts())
            print(f"PASS host-orchestra-parallel-unsupported ({isolation}): no request or receipt")
            return
        other = parent(OTHER_SESSION)
        workers = cleanup.enter_context(ThreadPoolExecutor(max_workers=2))
        cleanup.callback(release.set)
        first = workers.submit(delegate, root, "qwen", HOLD)
        assert entered["qwen"].wait(15), first.result(timeout=1) if first.done() else "Qwen worker never reached HTTP"
        with registry._active_subagents_lock:
            child, = [row["agent"] for row in registry._active_subagents.values() if row.get("goal") == HOLD]
        child_session = getattr(child, "session_id", None)
        assert isinstance(child_session, str) and child_session, child_session
        assert store.session_controls.read(child_session)["routing"] is True
        store.session_controls.set(child_session, "orchestration", True)

        refused = delegate(root, "qwen")
        assert refused.get("error") and "alias" in refused["error"].lower(), refused
        nested = delegate(child, "qwen")
        assert nested.get("error") and "alias" in nested["error"].lower(), nested
        assert receipts() == ["Qwen4"] and len(wire) == 1, (receipts(), wire)

        second = workers.submit(delegate, root, "glimmer", HOLD)
        assert entered["glimmer"].wait(15), second.result(timeout=1) if second.done() else "Glimmer worker never reached HTTP"
        for caller in (root, child):
            refused = delegate(caller, "nemo")
            assert refused.get("error") and "session" in refused["error"].lower(), refused
        assert receipts() == ["Qwen4", "Glimmer"] and len(wire) == 2, (receipts(), wire)
        assert delegate(other, "qwen")["summary"] == MARKER  # neither cap is process-wide

        release.set()
        assert first.result(timeout=15)["summary"] == MARKER
        assert second.result(timeout=15)["summary"] == MARKER
        for _ in range(3):  # more than the alias limit, with no time-window reset
            assert delegate(root, "qwen")["summary"] == MARKER
        observed = ["Qwen4", "Glimmer"] + ["Qwen4"] * 4
        assert receipts() == observed and not forbidden, (receipts(), forbidden)
        assert wire == [("POST", "/v1/chat/completions", True, model) for model in observed], wire

        # Force only the parent wait to time out while a real worker is inside
        # its conversation frame. A timeout response is not a worker exit.
        from agent.deadline import poll_until
        from agent.subagents.child_run import _ChildRun

        in_tail, release_tail = Event(), Event()
        conversation = AIAgent.run_conversation
        wait = _ChildRun.wait_liveness_aware

        def run_with_tail(agent, *args, **kwargs):
            result = conversation(agent, *args, **kwargs)
            if DETACH in str(kwargs.get("user_message", "")):
                in_tail.set()
                assert release_tail.wait(20), "Timed-out worker was never released"
            return result

        def abandon(run, settled, timeout):
            if run.goal == DETACH:
                assert in_tail.wait(12), "Worker did not reach its held exit"
            else:
                return wait(run, settled, timeout)

        with patch.object(AIAgent, "run_conversation", run_with_tail), patch.object(_ChildRun, "wait_liveness_aware", abandon):
            try:
                timed_out = delegate(root, "qwen", DETACH)
                assert timed_out["status"] == "timeout", timed_out
                refused = delegate(root, "qwen")
                assert refused.get("error") and "alias" in refused["error"].lower(), refused
                assert receipts() == [*observed, "Qwen4"] and len(wire) == len(observed) + 1, (receipts(), wire)
            finally:
                release_tail.set()

            def start_after_exit():
                result = delegate(root, "qwen")
                if result.get("summary") == MARKER:
                    return True
                assert result.get("error") and "alias" in result["error"].lower(), result
                return False

            assert poll_until(start_after_exit, 8.0, 0.1), "Slot was not returned after the abandoned worker exited"
        assert receipts() == [*observed, "Qwen4", "Qwen4"] and len(wire) == len(observed) + 2 and not forbidden
    print(f"PASS host-orchestra-parallel ({isolation}): alias/session limits, nested/independent sessions, timeout retained until exit, zero refusal debit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolation", choices=("in_process", "host"), required=True)
    parser.add_argument("--expect-unsupported", action="store_true")
    args = parser.parse_args()
    if (not __debug__ or os.environ.get("ORCHESTRA_HOST_SMOKE") != "1" or CREDENTIAL_ENV in os.environ
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error("Use scripts/verify.py with an isolated --host-source checkout.")
    home = Path(tempfile.mkdtemp(prefix="orchestra-parallel-")).resolve()
    os.environ["HERMES_HOME"] = str(home)
    copy_runtime_fixture(home)
    os.chdir(home)
    _exercise(home, args.isolation, unsupported=args.expect_unsupported)


if __name__ == "__main__":
    main()
