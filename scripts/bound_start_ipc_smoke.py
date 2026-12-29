"""Drive the real hosted Orchestra backend through delegate_task without inference."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch

from scripts.host_registration_smoke import PACKAGE, ROOT


class _PipeTap:
    def __init__(self, pipe, chunks):
        self.pipe, self.chunks = pipe, chunks

    def readline(self):
        data = self.pipe.readline()
        self.chunks.append(data)
        return data

    def write(self, data):
        written = self.pipe.write(data)
        self.chunks.append(data[:written])
        return written

    def __getattr__(self, name):
        return getattr(self.pipe, name)


def _exercise(home, cleanup):
    from hermes_cli.plugin_host_wire import Channel

    inbound, outbound = [], []
    start_channel = Channel.start

    def tap_channel(channel):
        channel._reader = _PipeTap(channel._reader, inbound)
        channel._writer = _PipeTap(channel._writer, outbound)
        return start_channel(channel)

    cleanup.enter_context(patch.object(Channel, "start", new=tap_channel))

    from agent.delegation_registry import get_active_provider
    from agent.subagents import config, routes, spawn
    from engine.host import _supports_parallel_slots
    from engine.state import State
    from hermes_cli.plugin_host import is_hosted_object
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from hermes_cli.runtime_provider import frozen_runtime_config
    from run_agent import AIAgent
    from tests.hermes_cli.test_bound_child_launch import BoundChildLaunchTests

    discover_plugins()
    manager = get_plugin_manager()
    host = manager._running_plugin_host()
    if host is None or not host.pid or host.pid == os.getpid():
        raise RuntimeError("Expected a separate Orchestra plugin process.")
    cleanup.callback(host.shutdown)

    class HostedTests(BoundChildLaunchTests):
        def test_real_hosted_delegate_checks_the_wire_and_recovers_a_lost_grant(self):
            delegation = config._load_config()
            self.assertTrue(routes.bound_start_required(delegation, "orchestra"))
            self.assertIn("fixture-local-only", json.dumps(delegation))
            provider = get_active_provider(delegation)
            self.assertTrue(is_hosted_object(provider), "expected a registered hosted provider proxy")
            channel = host._channel
            self.assertIsInstance(channel._reader, _PipeTap, "expected to capture the actual plugin pipe")
            send, result_of = channel._send, channel.result_of
            frames, starts, lock = [], [], Lock()
            drop_grant = False
            binding = self.binding
            store = State(home / "plugin-data" / "orchestra" / "state.sqlite3")
            store.upgrade_admission_storage()
            store.upgrade_bound_start_storage()
            session_id = self.parent.session_id
            self.assertEqual({"orchestration": False, "gates": True, "routing": True},
                             store.session_controls.read(session_id))
            store.session_controls.set(session_id, "orchestration", True)

            def identify(selector):
                return {"status": "named", "selector": selector} if selector == binding.selector else None

            quota_schema = {"parallel": 0} if _supports_parallel_slots() else {}
            store.save_policy(0, {"enabled": True, "roles": {"scout": ["primary"]}, "aliases": {"primary": {
                "provider": binding.selector, "model": binding.model, "request_limit": 3, **quota_schema,
            }}}, identify=identify)

            def used():
                return store.overview(identify=identify)["active"][0]["used"]

            def trace_send(message, **kwargs):
                with lock:
                    frames.append((json.dumps(message), kwargs.get("deadline") is not None))
                return send(message, **kwargs)

            def maybe_lose_result(message):
                result = result_of(message)
                if drop_grant and type(result) is dict and result.get("newly_recorded") is True:
                    raise TimeoutError("fixture withheld acknowledgment after the host answered")
                return result

            def conversation(child, *_args, **_kwargs):
                self.assertEqual(binding.model, child.model)
                self.assertTrue(child.client.api_key == binding.api_key)
                self.assertTrue(str(child.client.base_url).rstrip("/") == binding.base_url.rstrip("/"))
                resume = child._delegate_resume["route"]
                self.assertFalse(resume.allow_continuation)
                self.assertEqual({}, resume.creds)
                self.assertIsNone(resume.request)
                self.assertIsNone(resume.bound_start)
                with lock:
                    starts.append(child.session_id)
                    snapshot = store.overview(identify=identify)
                    admitted = [event for event in snapshot["events"] if event["kind"] == "route_admitted"]
                    self.assertGreaterEqual(len(admitted), len(starts))
                    self.assertEqual(snapshot["active"][0]["used"], len(admitted))
                    self.assertTrue(all(event["detail"]["reason"] == "bound_start" for event in admitted))
                return {"final_response": "fixture completed", "completed": True, "api_calls": 0}

            def messages_for(operation):
                return [(frame["params"], bounded) for body, bounded in frames if
                        (frame := json.loads(body)).get("method") == "obj_invoke"
                        and frame["params"].get("method") == operation]

            def delegate(**kwargs):
                return json.loads(spawn.delegate_task(parent_agent=self.parent, **kwargs))

            runtime = {"base_url": binding.base_url, "api_key": binding.api_key}
            with (patch.object(channel, "_send", side_effect=trace_send),
                  patch.object(channel, "result_of", side_effect=maybe_lose_result),
                  patch.object(AIAgent, "run_conversation", new=conversation)):
                with frozen_runtime_config({"providers": {"fixture-route": {**runtime, "extra_headers": {"x": "x"}}}}):
                    refused = delegate(goal="Return an ineligible fixture")
                self.assertIn("request overrides", refused["error"], refused)
                self.assertFalse(refused.get("results"))
                self.assertEqual(0, used())
                self.assertEqual([], messages_for("commit_bound_start"))
                with frozen_runtime_config({"providers": {"fixture-route": runtime}}):
                    result = delegate(tasks=[{"goal": "Return fixture A"}, {"goal": "Return fixture B"}])
                    self.assertEqual(["completed", "completed"], [row["status"] for row in result.get("results", [])], result)
                    self.assertEqual(2, used())
                    self.assertEqual(2, len(set(starts)))
                    drop_grant = True
                    lost = delegate(goal="Return a fixture with a lost acknowledgment")
                self.assertEqual(["error"], [row["status"] for row in lost.get("results", [])], lost)
                self.assertEqual(2, len(starts))
                self.assertEqual(3, used())
                commits = messages_for("commit_bound_start")
                self.assertEqual(3, len(commits))
                self.assertEqual(3, len({request["args"][1] for request, _ in commits}))
                scoped_proposal, attempt_id, attestation = commits[-1][0]["args"]
                proposal = dict(scoped_proposal)
                self.assertEqual(session_id, proposal.pop("_orchestra_session_id"))
                expected = {"revision": 1, "selector": binding.selector, "role": "scout", "alias": "primary",
                            "model": binding.model, "reasoning_effort": None, **quota_schema}
                if os.environ.get("ORCHESTRA_REQUIRE_WORKER_RUNTIME") == "1":
                    expected["execution_profile"] = "no_tools"
                self.assertEqual(expected, proposal)
                self.assertEqual(list(binding.attestation), attestation)
                recovered = routes._bound_operations(provider)("read_bound_start_receipt", proposal, attempt_id, attestation)
                self.assertIs(recovered["newly_recorded"], False)
                self.assertEqual(attempt_id, recovered["attempt_id"])
                self.assertEqual(3, used())
                with frozen_runtime_config({"providers": {"fixture-route": runtime}}):
                    exhausted = delegate(goal="The exhausted route must never start a child")
                self.assertIn("admission_limit", exhausted.get("error", ""), exhausted)
                self.assertFalse(exhausted.get("results"))
                self.assertEqual(2, len(starts))
                self.assertEqual(3, used())
                self.assertEqual(3, len(messages_for("commit_bound_start")))

            self.assertEqual([], messages_for("route_task_with_named_provider_lookup"))
            self.assertEqual([], messages_for("route_task"))
            proposals = messages_for("propose_bound_start")
            reads = messages_for("read_bound_start_receipt")
            self.assertEqual(5, len(proposals))
            self.assertEqual(1, len(reads))
            self.assertTrue(all(request["args"][0].get("_orchestra_session_id") == session_id
                                for request, _ in proposals + commits))
            self.assertTrue(all("_orchestra_session_id" not in request["args"][0] for request, _ in reads))
            self.assertTrue(all(bounded for _, bounded in proposals + commits + reads))
            self.assertTrue(all(request["args"] == [{}] for request, _ in messages_for("task_parameters")))
            def parse_pipe(chunks, direction):
                for line in b"".join(chunks).splitlines():
                    if line.strip():
                        if any(value.encode() in line for value in
                               (binding.base_url, binding.api_key, "fixture-local-only")):
                            self.fail(f"Synthetic runtime material appeared on the {direction} plugin pipe")
                        yield json.loads(line)

            sent, received = list(parse_pipe(outbound, "outbound")), list(parse_pipe(inbound, "inbound"))
            replies = {frame["id"]: frame["result"] for frame in received if "result" in frame}
            owner_replies = {frame["id"]: frame["result"] for frame in sent if "result" in frame}
            callbacks = [frame for frame in received if frame.get("method") == "host_invoke"]
            self.assertGreaterEqual(len(callbacks), len(proposals))
            for frame in callbacks:
                self.assertEqual({"status": "named", "selector": binding.selector}, owner_replies[frame["id"]])
            for operation, expected_count in (("propose_bound_start", 5), ("commit_bound_start", 3),
                                              ("read_bound_start_receipt", 1)):
                requests = [frame for frame in sent if frame.get("method") == "obj_invoke"
                            and frame["params"]["method"] == operation]
                self.assertEqual(expected_count, len(requests), operation)
                for index, request in enumerate(requests):
                    receipt = replies[request["id"]]
                    if operation == "propose_bound_start":
                        self.assertEqual({"refusal": "admission_limit"} if index == 4 else proposal, receipt)
                    else:
                        self.assertEqual({"attempt_id", "at", "newly_recorded"}, set(receipt))
                        self.assertEqual(request["params"]["args"][1], receipt["attempt_id"])
                        self.assertIs(receipt["newly_recorded"], operation == "commit_bound_start")
            self.assertEqual({}, host._host_callables)

            revision, document = store.get_policy()
            document["aliases"]["primary"]["request_limit"] = 4
            revision, _ = store.save_policy(revision, document, identify=identify)
            invalidated = []

            def invalidate_before_commit(message, **kwargs):
                if message.get("method") == "obj_invoke" and message["params"].get("method") == "commit_bound_start":
                    self.assertFalse(invalidated, "stale commit must not retry or fall back")
                    invalidated.append(store.save_policy(revision, {**document, "max_parallel": 1},
                                                         identify=identify)[0])
                return send(message, **kwargs)

            with (patch.object(channel, "_send", side_effect=invalidate_before_commit),
                  patch.object(AIAgent, "run_conversation", new=conversation),
                  frozen_runtime_config({"providers": {"fixture-route": runtime}})):
                stale = delegate(goal="Return the fixture only if the bound policy still matches")
            self.assertEqual([revision + 1], invalidated)
            self.assertEqual(["error"], [row["status"] for row in stale.get("results", [])], stale)
            self.assertEqual(2, len(starts))
            self.assertEqual(3, used())
            refused, _ = store.route_activity(kind="route_refused")
            self.assertEqual({"role": "scout", "revision": revision + 1,
                              "reason": "bound_start_stale", "skipped": []}, refused[0]["detail"])
            self.assertEqual({}, host._host_callables)

            commit_sessions = []

            def disable_routing_before_commit(message, **kwargs):
                if message.get("method") == "obj_invoke" and message["params"].get("method") == "commit_bound_start":
                    commit_sessions.append(message["params"]["args"][0].get("_orchestra_session_id"))
                    self.assertEqual([session_id], commit_sessions, "routing refusal must not retry or fall back")
                    store.session_controls.set(session_id, "routing", False)
                return send(message, **kwargs)

            with (patch.object(channel, "_send", side_effect=disable_routing_before_commit),
                  patch.object(AIAgent, "run_conversation", new=conversation),
                  frozen_runtime_config({"providers": {"fixture-route": runtime}})):
                disabled = delegate(goal="Refuse launch if the owning chat disables routing before debit")
            self.assertEqual([session_id], commit_sessions)
            self.assertEqual(["error"], [row["status"] for row in disabled.get("results", [])], disabled)
            self.assertEqual(2, len(starts))
            self.assertEqual(3, used())
            self.assertEqual(revision + 1, store.get_policy()[0])
            self.assertEqual({}, host._host_callables)
            store.session_controls.set(session_id, "routing")
            self.assertEqual({"orchestration": True, "gates": True, "routing": True},
                             store.session_controls.read(session_id))

    runner = unittest.TextTestRunner(verbosity=2)
    tests = unittest.TestSuite([HostedTests("test_real_hosted_delegate_checks_the_wire_and_recovers_a_lost_grant")])
    result = runner.run(tests)
    return 0 if result.wasSuccessful() and result.testsRun == 1 and not result.skipped else 1


def main():
    if (os.environ.get("ORCHESTRA_HOST_SMOKE") != "1"
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        print("Use scripts/verify.py --host-source CHECKOUT --bound-start-ipc to isolate the fixture.")
        return 2
    # verify.py owns the outer temp directory and removes it after this process
    # exits, when Windows has released any remaining profile handles.
    home = Path(tempfile.mkdtemp(prefix="orchestra-bound-ipc-")).resolve()
    os.environ["HERMES_HOME"] = str(home)
    plugin = home / "plugins" / "orchestra"
    plugin.mkdir(parents=True)
    for name in PACKAGE:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(source, plugin / name)
    (home / "config.yaml").write_text(
        "plugins:\n  enabled: [orchestra]\n  isolation: host\n"
        "delegation:\n  backend: orchestra\n  backends:\n    orchestra:\n"
        "      admission_protocol: bound-start-v1\n      local_setting: fixture-local-only\n", encoding="utf-8")
    with ExitStack() as cleanup:
        original = Path.cwd()
        os.chdir(home)
        cleanup.callback(os.chdir, original)
        return _exercise(home, cleanup)


if __name__ == "__main__":
    raise SystemExit(main())
