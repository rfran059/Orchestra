"""Authenticated policy-only readback stays independent of corrupt activity.

The policy endpoint is the only read path the panel may use to reconcile a
pending save. Stored audit events or workflow runs can be corrupt and make
``/overview`` fail; ``GET /policy`` must still return the exact stored policy
and revision, and anonymous callers must still be refused. The real Hermes
hosted-admission middleware is covered by the pinned-host smoke; this trial
drives the same ``request.state.hosted_http_authenticated`` contract directly.
"""

import importlib.util
import json
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import socket
import sys
import tempfile
from types import ModuleType, SimpleNamespace
from threading import Thread
import unittest
from unittest.mock import patch

from engine import policy as policy_module
from engine import state as state_module
from engine import workflow as workflow_module
from engine.state import State
from engine.workflow_store import WorkflowStore

ROOT = Path(__file__).resolve().parents[1]


class PolicyReadbackTests(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi import FastAPI, Request
            from fastapi.testclient import TestClient
        except ModuleNotFoundError as exc:
            if exc.name not in {"fastapi", "httpx", "httpx2"}:
                raise
            self.skipTest(f"FastAPI test dependencies unavailable: {exc}")

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = Path(self.temp.name) / "state.sqlite3"
        self.state = State(self.state_path)
        self.revision, self.policy = self.state.save_policy(0, {
            "enabled": True,
            "aliases": {"worker": {"provider": "custom:isolated", "model": "fixture-model"}},
            "roles": {"scout": ["worker"]},
        })

        module_name = "orchestra_policy_readback_probe"
        spec = importlib.util.spec_from_file_location(module_name, ROOT / "dashboard" / "plugin_api.py")
        if spec is None or spec.loader is None:
            self.fail("Could not build dashboard probe spec")
        self.api = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = self.api
        self.addCleanup(sys.modules.pop, module_name, None)
        spec.loader.exec_module(self.api)

        host = self.host = SimpleNamespace(profile_state=lambda: self.state)
        original_modules = self.api._modules
        self.api._modules = lambda: (host, state_module, policy_module, workflow_module)
        self.addCleanup(setattr, self.api, "_modules", original_modules)

        # Exercise the legacy hosted contract without importing an installed
        # Hermes. The real host and its authority reader have separate smokes.
        legacy_host = ModuleType("hermes_cli")
        legacy_host.plugin_host_http_auth = ModuleType("hermes_cli.plugin_host_http_auth")
        legacy_host.plugin_host_http_auth.admitted_for_sensitive_route = (
            lambda request: bool(getattr(request.state, "native_http_principal", None))
        )
        self.enterContext(patch.dict(sys.modules, {
            "hermes_cli": legacy_host, "hermes_cli.plugin_host_http_auth": legacy_host.plugin_host_http_auth,
        }))

        app = FastAPI()

        @app.middleware("http")
        async def hosted_admission(request: Request, call_next):
            if request.headers.get("x-test-owner") == "1":
                request.state.native_http_principal = {
                    "purpose": "native-http", "capabilities": frozenset({"http:owner"}),
                    "profile_id": str(self.state_path.parent),
                }
            else:
                request.state.hosted_http_authenticated = request.headers.get("x-test-admitted") == "1"
            return await call_next(request)

        app.include_router(self.api.router)
        self.client = TestClient(app)

    def _corrupt(self, sql, params=()):
        conn = sqlite3.connect(str(self.state_path))
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def test_provider_health_requires_auth_and_reports_unsupported_without_a_write(self):
        denied = self.client.get("/provider-health")
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(denied.headers["cache-control"], "no-store")

        headers = {"x-test-admitted": "1"}
        health = self.client.get("/provider-health", headers=headers)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.headers["cache-control"], "no-store")
        self.assertEqual(health.json(), {"supported": False, "revision": self.revision,
                                        "provider": None, "status": "unknown"})
        override = self.client.get("/provider-health", params={"provider": "custom:elsewhere"}, headers=headers)
        self.assertEqual(override.status_code, 422)
        self.assertEqual(self.state.get_policy(), (self.revision, self.policy))

    def test_provider_health_does_not_initialize_fresh_profile_storage(self):
        empty = self.state_path.with_name("missing") / "state.sqlite3"
        self.state = State(empty)
        result = self.client.get("/provider-health", headers={"x-test-admitted": "1"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"supported": False, "revision": 0,
                                        "provider": None, "status": "unknown"})
        self.assertFalse(empty.parent.exists())

    def test_provider_health_only_publishes_observation_for_the_current_saved_revision(self):
        provider = "custom:isolated"
        self.state = State(self.state_path, provider_guard=True)
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        guard = {"provider": provider, "check_availability": True}
        identify = lambda name: {"status": "named", "selector": name}
        saved, policy = self.state.save_policy(self.revision, {**self.policy, "provider_guard": guard}, identify=identify)
        self.host.provider_guard_supported = lambda: True
        headers = {"x-test-admitted": "1"}
        calls = []

        def observe(requested):
            calls.append(requested)
            return next(observations)

        observations = iter(("offline", "online", {"secret_fixture": "not public"}))
        self.host.observe_provider = observe
        for status in ("offline", "online", "unknown"):
            reply = self.client.get("/provider-health", headers=headers)
            self.assertEqual(reply.json(), {"supported": True, "revision": saved,
                                            "provider": provider, "status": status})
        self.assertEqual(calls, [provider] * 3)
        self.assertEqual(self.state.read_policy_snapshot(), (saved, policy))

        def change_policy(_):
            self.state.save_policy(saved, {**policy, "provider_guard": {**guard, "check_availability": False,
                                                                       "limit_enabled": True}}, identify=identify)
            return "offline"

        self.host.observe_provider = change_policy
        self.assertEqual(self.client.get("/provider-health", headers=headers).json(),
                         {"supported": True, "revision": saved, "provider": provider, "status": "unknown"})
        self.host.observe_provider = lambda _: self.fail("Readiness must not be probed for a cap-only rule")
        self.assertEqual(self.client.get("/provider-health", headers=headers).json(),
                         {"supported": True, "revision": saved + 1, "provider": provider, "status": "unknown"})

    def test_overview_checks_exercise_routes_and_workflows_without_recording_evidence(self):
        snapshot = self.state.read_policy_snapshot()
        response = self.client.get("/overview", headers={"x-test-admitted": "1"})
        self.assertEqual(200, response.status_code)
        body = response.json()
        self.assertTrue(body["workflow_engine_passed"])
        self.assertEqual({"status": "simulated", "sampled": 1, "selected": 1}, body["routing_check"])
        self.assertIn("artifact", {item["id"] for item in body["workflows"]})
        self.assertEqual(snapshot, self.state.read_policy_snapshot())
        self.assertEqual([0], [row["used"] for row in self.state.overview()["active"]])

    def test_provider_health_observes_keyless_loopback_without_relaxing_guard_or_saving(self):
        class Catalog(BaseHTTPRequestHandler):
            status = 200

            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path != "/v1/models" or "Authorization" in self.headers:
                    self.send_error(400)
                    return
                self.send_response(self.status)
                self.end_headers()
                if self.status == 200:
                    self.wfile.write(b'{"object":"list","data":[{"id":"fixture-model"}]}')

        provider = "custom:isolated"
        self.state = State(self.state_path, provider_guard=True)
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        saved = self.state.save_policy(self.revision, {**self.policy, "provider_guard": {
            "provider": provider, "check_availability": True,
        }}, identify=lambda name: {"status": "named", "selector": name})
        self.host.provider_guard_supported = lambda: True
        self.host.observe_provider = lambda _: "unknown"  # Admission binder cannot use a keyless provider.
        host_config = ModuleType("hermes_cli.config")
        entry = {}
        host_config.load_config_readonly = lambda: {"providers": {"isolated": entry}}

        def status():
            response = self.client.get("/provider-health", headers={"x-test-admitted": "1"})
            self.assertEqual(200, response.status_code)
            body = response.json()
            self.assertEqual((True, saved[0], provider), (body["supported"], body["revision"], body["provider"]))
            return body["status"]

        with patch.dict(sys.modules, {"hermes_cli.config": host_config}):
            # A reserved but non-listening TCP port gives a real connection refusal.
            with closing(socket.socket()) as closed_port:
                closed_port.bind(("127.0.0.1", 0))
                entry["base_url"] = f"http://127.0.0.1:{closed_port.getsockname()[1]}/v1"
                self.assertEqual("offline", status())

            with ThreadingHTTPServer(("127.0.0.1", 0), Catalog) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
                thread.start()
                try:
                    entry["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
                    self.assertEqual("online", status())
                    Catalog.status = 401
                    self.assertEqual("unknown", status())
                finally:
                    server.shutdown()
                    thread.join(timeout=2)

        self.assertEqual(saved, self.state.read_policy_snapshot())

    def test_policy_read_requires_auth_and_returns_exact_policy_with_no_store(self):
        denied = self.client.get("/policy")
        self.assertEqual(401, denied.status_code)
        self.assertEqual("no-store", denied.headers.get("cache-control"))

        headers = {"x-test-admitted": "1"}
        read = self.client.get("/policy", headers=headers)
        self.assertEqual(200, read.status_code)
        self.assertEqual("no-store", read.headers.get("cache-control"))
        body = read.json()
        self.assertEqual(True, body["ok"])
        self.assertEqual(self.revision, body["revision"])
        self.assertEqual(self.policy, body["policy"])

        conflict = self.client.put("/policy", headers=headers, json={"revision": 0, "policy": {}})
        self.assertEqual(409, conflict.status_code)
        self.assertEqual("no-store", conflict.headers.get("cache-control"))
        self.assertEqual({
            "ok": False,
            "code": "orchestra_policy_not_written",
            "error": "Policy changed; refresh and reapply your changes.",
        }, conflict.json())

    def test_policy_and_overview_read_the_hermes_session_total_not_the_policy_cap(self):
        readback = {"max_concurrent_children": 27, "session_slots": True}
        host, *_ = self.api._modules()
        host.delegation_settings = lambda: readback.copy()
        headers = {"x-test-admitted": "1"}
        for cap in (27, 3):
            readback["max_concurrent_children"] = cap
            for route in ("/policy", "/overview"):
                with self.subTest(route=route, cap=cap):
                    response = self.client.get(route, headers=headers)
                    self.assertEqual(200, response.status_code, response.text)
                    result = response.json()
                    self.assertEqual({"max_concurrent_children": cap, "session_slots": True}, result["delegation"])
                    self.assertEqual(self.revision, result["revision"])
        self.assertEqual((self.revision, self.policy), self.state.get_policy())

    def test_overview_authenticates_worker_outcomes_and_does_not_export_attempt_ids(self):
        selector = "custom:isolated"
        attempt = "c" * 32

        def identify(candidate):
            return {"status": "named", "selector": selector} if candidate == selector else None

        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        self.state.upgrade_bound_outcome_storage()
        proposal = self.state.propose_bound_start({"goal": "Finite fixture"}, identify=identify)
        self.state.commit_bound_start(proposal, attempt, (selector, "fixture-model", "chat_completions"),
                                      track_outcome=True)
        self.state.record_bound_child_outcome(attempt, "completed")

        self.assertEqual(401, self.client.get("/overview").status_code)
        observed = self.client.get("/overview", headers={"x-test-admitted": "1"})
        self.assertEqual(200, observed.status_code, observed.text)
        self.assertEqual("no-store", observed.headers["cache-control"])
        event = observed.json()["events"][0]
        self.assertEqual("route_admitted", event["kind"])
        self.assertEqual("completed", event["detail"]["child_outcome"])
        self.assertNotIn(attempt, observed.text)

    def test_route_preview_respects_capacity_without_debit_or_audit(self):
        revision, _ = self.state.save_policy(self.revision, {
            "enabled": True,
            "aliases": {
                "first": {"provider": "custom:isolated", "model": "fixture-model", "request_limit": 1},
                "second": {"provider": "custom:isolated", "model": "other-model"},
                "third": {"provider": "custom:isolated", "model": "alternate-model"},
            },
            "roles": {"scout": ["first", "second", "third"]},
        })
        self.state.admit({"goal": "fixture declaration"})
        headers = {"x-test-admitted": "1"}
        scenario = {"agent_role": "scout", "brief_bytes": 20}
        original = self.state_path.read_bytes()
        entries = sorted(item.name for item in self.state_path.parent.iterdir())
        denied = self.client.post("/route-preview", json={"scenario": scenario})
        self.assertEqual(401, denied.status_code)
        for _ in range(2):
            reply = self.client.post("/route-preview", headers=headers, json={"scenario": scenario})
            self.assertEqual(200, reply.status_code, reply.text)
            self.assertEqual("no-store", reply.headers["cache-control"])
            preview = reply.json()
            self.assertEqual((revision, "literal", "not_checked"),
                             (preview["revision"], preview["admission_mode"], preview["runtime_availability"]))
            self.assertEqual("second", preview["current"]["selected"]["alias"])
            self.assertEqual("fallback", preview["current"]["reason"])
            self.assertEqual([{"alias": "first", "reason": "admission_limit"}], preview["current"]["skipped"])
            self.assertEqual([
                {"alias": "first", "status": "ineligible", "reason": "admission_limit"},
                {"alias": "second", "status": "selected", "reason": None},
                {"alias": "third", "status": "eligible", "reason": None},
            ], preview["current"]["candidates"])
        pin = self.client.post("/route-preview", headers=headers, json={"scenario": {**scenario, "alias": "first"}})
        self.assertEqual(200, pin.status_code, pin.text)
        self.assertIsNone(pin.json()["current"]["selected"])
        self.assertEqual(["ineligible", "not_requested", "not_requested"],
                         [row["status"] for row in pin.json()["current"]["candidates"]])
        vision = self.client.post("/route-preview", headers=headers, json={"scenario": {
            **scenario, "vision_required": True, "min_context_tokens": 100_000,
        }})
        self.assertEqual(200, vision.status_code, vision.text)
        self.assertEqual(100_000, vision.json()["required_context_tokens"])
        self.assertEqual(["vision_required"] * 3,
                         [row["reason"] for row in vision.json()["current"]["skipped"]])
        self.assertEqual(original, self.state_path.read_bytes())
        self.assertEqual(entries, sorted(item.name for item in self.state_path.parent.iterdir()))

    def test_route_preview_never_infers_authoritative_identity_or_initializes_state(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        headers = {"x-test-admitted": "1"}
        scenario = {"agent_role": "scout", "brief_bytes": 20}
        result = self.client.post("/route-preview", headers=headers, json={"scenario": scenario})
        self.assertEqual(200, result.status_code, result.text)
        self.assertEqual("bound_start", result.json()["admission_mode"])
        self.assertEqual([{"alias": "worker", "reason": "provider_identity_unverified"}],
                         result.json()["current"]["skipped"])
        with patch.object(self.api, "_identify_from_request", return_value=lambda selector: {
                "status": "named", "selector": selector}):
            proven = self.client.post("/route-preview", headers=headers, json={"scenario": scenario})
        self.assertEqual(200, proven.status_code, proven.text)
        self.assertEqual("worker", proven.json()["current"]["selected"]["alias"])
        self.assertEqual("not_checked", proven.json()["runtime_availability"])
        invalid = self.client.post("/route-preview", headers=headers,
                                   json={"scenario": {**scenario, "goal": "text must not go into simulation"}})
        self.assertEqual(422, invalid.status_code)
        self.assertNotIn("text must not go into simulation", invalid.text)
        missing = self.state_path.parent / "missing" / "state.sqlite3"
        host = SimpleNamespace(profile_state=lambda: State(missing))
        with patch.object(self.api, "_modules", return_value=(host, state_module, policy_module, workflow_module)):
            unavailable = self.client.post("/route-preview", headers=headers, json={"scenario": scenario})
        self.assertEqual(503, unavailable.status_code)
        self.assertFalse(missing.parent.exists())

    def test_tier_intake_uses_committed_scope_capability_speed_and_exact_pin(self):
        rev, saved = self.state.save_policy(self.revision, {
            "enabled": True,
            "aliases": {name: {"provider": "custom:isolated", "model": name,
                               "intelligence": tier, "speed": speed, "vision": vision}
                        for name, tier, speed, vision in (
                            ("quick", "basic", "fast", True), ("careful", "advanced", "slow", True),
                            ("swift", "advanced", "fast", True), ("text", "advanced", "fast", False))},
            "roles": {"scout": ["quick", "careful", "text", "swift"]},
        })
        self.assertEqual("advanced", saved["aliases"]["swift"]["intelligence"])
        body = {"revision": rev, "scope": "cross_system", "prefer_speed": True,
                "scenario": {"agent_role": "scout", "brief_bytes": 200, "vision_required": True}}
        headers = {"x-test-admitted": "1"}
        before = self.state_path.read_bytes()

        def plan(**changes):
            reply = self.client.post("/route-intake", headers=headers, json={**body, **changes})
            self.assertEqual(200, reply.status_code, reply.text)
            return reply.json()

        self.assertEqual(401, self.client.post("/route-intake", json=body).status_code)
        result = plan()
        self.assertEqual("advanced", result["minimum_intelligence"])
        self.assertEqual("swift", result["decision"]["selected"]["alias"])
        self.assertEqual({"quick": "intelligence_below_floor", "text": "vision_required"}, {
            row["alias"]: row["reason"] for row in result["decision"]["candidates"] if row["reason"]})
        self.assertEqual("careful", plan(prefer_speed=False)["decision"]["selected"]["alias"])
        self.assertEqual("careful", plan(exclude_alias="swift")["decision"]["selected"]["alias"])
        self.assertIsNone(plan(scenario={**body["scenario"], "alias": "text"})["decision"]["selected"])
        self.assertEqual("quick", plan(scope="bounded")["decision"]["selected"]["alias"])
        self.assertEqual(409, self.client.post("/route-intake", headers=headers, json={**body, "revision": rev - 1}).status_code)
        self.assertEqual(before, self.state_path.read_bytes())
        self.assertEqual(rev, self.client.get("/policy", headers=headers).json()["revision"])

    def test_what_if_preview_does_not_enable_the_disabled_saved_policy(self):
        revision, saved = self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        headers = {"x-test-admitted": "1"}
        original = self.state_path.read_bytes()
        response = self.client.post("/route-preview", headers=headers, json={
            "scenario": {"agent_role": "scout", "brief_bytes": 32},
            "draft": {"revision": revision, "policy": {**saved, "enabled": True}},
        })
        self.assertEqual(200, response.status_code, response.text)
        reply = response.json()
        self.assertEqual(revision, reply["revision"])
        self.assertEqual("policy_disabled", reply["current"]["reason"])
        self.assertEqual("worker", reply["proposed"]["selected"]["alias"])
        self.assertEqual(original, self.state_path.read_bytes())
        self.assertFalse(self.client.get("/policy", headers=headers).json()["policy"]["enabled"])

    def test_route_preview_compares_draft_against_exact_committed_revision(self):
        headers = {"x-test-admitted": "1"}
        scenario = {"agent_role": "scout", "brief_bytes": 32, "vision_required": True}
        draft = {"revision": self.revision, "policy": {
            **self.policy,
            "aliases": {"worker": {**self.policy["aliases"]["worker"], "vision": True}},
        }}
        original = self.state_path.read_bytes()
        reply = self.client.post("/route-preview", headers=headers, json={"scenario": scenario, "draft": draft})
        self.assertEqual(200, reply.status_code, reply.text)
        self.assertEqual("no-store", reply.headers["cache-control"])
        preview = reply.json()
        self.assertEqual(self.revision, preview["revision"])
        self.assertIsNone(preview["current"]["selected"])
        self.assertEqual("vision_required", preview["current"]["skipped"][0]["reason"])
        self.assertEqual("worker", preview["proposed"]["selected"]["alias"])
        for revised, status in [({**draft, "revision": 0}, 409), ({**draft, "revision": True}, 422),
                                ({**draft, "policy": {"enabled": "not-a-boolean"}}, 422)]:
            refusal = self.client.post("/route-preview", headers=headers, json={"scenario": scenario, "draft": revised})
            self.assertEqual(status, refusal.status_code, refusal.text)
            self.assertEqual("no-store", refusal.headers["cache-control"])
            self.assertNotIn("proposed", refusal.json())
        self.assertEqual(original, self.state_path.read_bytes())

    def test_batch_preview_simulates_ordered_admissions_independently_per_policy(self):
        revision, policy = self.state.save_policy(self.revision, {
            "enabled": True, "max_parallel": 4,
            "aliases": {
                "first": {"provider": "custom:isolated", "model": "fixture-model", "request_limit": 2},
                "second": {"provider": "custom:isolated", "model": "other-model", "vision": True},
            },
            "roles": {"scout": ["first", "second"], "reviewer": ["first", "second"]},
        })
        self.state.admit({"goal": "fixture declaration"})
        original = self.state_path.read_bytes()
        entries = sorted(p.name for p in self.state_path.parent.iterdir())
        brief = {"brief_bytes": 20}
        body = {"revision": revision, "scenarios": [brief, {**brief, "agent_role": "reviewer", "alias": "first"},
                {**brief, "vision_required": True}, brief, brief], "draft": {"revision": revision, "policy": {
                    **policy, "aliases": {**policy["aliases"],
                                          "first": {**policy["aliases"]["first"], "request_limit": 3}},
                }}}
        headers = {"x-test-admitted": "1"}
        self.assertEqual(401, self.client.post("/route-batch-preview", json=body).status_code)
        for _ in range(2):
            reply = self.client.post("/route-batch-preview", headers=headers, json=body)
            self.assertEqual(200, reply.status_code, reply.text)
            self.assertEqual("no-store", reply.headers["cache-control"])
            preview = reply.json()
            self.assertEqual((revision, "literal", "not_checked", "ordered_admissions"), (
                preview["revision"], preview["admission_mode"], preview["runtime_availability"], preview["simulation"],
            ))
            rows = preview["rows"]
            for lane, expected in (("current", ["first", None, "second", "second", None]),
                                   ("proposed", ["first", "first", "second", "second", None])):
                self.assertEqual(expected, [(row[lane]["selected"] or {}).get("alias") for row in rows])
                self.assertEqual("admission_limit", rows[3][lane]["candidates"][0]["reason"])
                self.assertEqual("batch_limit", rows[4][lane]["reason"])
            self.assertEqual("admission_limit", rows[1]["current"]["candidates"][0]["reason"])
            self.assertEqual("vision_required", rows[2]["current"]["candidates"][0]["reason"])
            self.assertGreater(rows[2]["required_context_tokens"], rows[0]["required_context_tokens"])
        self.assertEqual(original, self.state_path.read_bytes())
        self.assertEqual(entries, sorted(p.name for p in self.state_path.parent.iterdir()))

    def test_batch_preview_validates_count_measurements_and_committed_revision(self):
        headers = {"x-test-admitted": "1"}
        scenario = {"brief_bytes": 20}
        body = {"revision": self.revision, "scenarios": [scenario]}
        for edit, status in (({"revision": 0}, 409), ({"revision": True}, 422), ({"scenarios": []}, 422),
                             ({"scenarios": [scenario] * 13}, 422),
                             ({"scenarios": [{**scenario, "index": 0}]}, 422),
                             ({"scenarios": [{**scenario, "goal": "private fixture marker"}]}, 422),
                             ({"draft": {"revision": 0, "policy": self.policy}}, 409)):
            with self.subTest(edit=edit):
                reply = self.client.post("/route-batch-preview", headers=headers, json={**body, **edit})
                self.assertEqual(status, reply.status_code, reply.text)
                self.assertEqual("no-store", reply.headers["cache-control"])
                self.assertNotIn("private fixture marker", reply.text)
                self.assertNotIn("rows", reply.json())

    def test_batch_preview_uses_verified_identity_where_storage_requires_it(self):
        revision, _ = self.state.save_policy(self.revision, {**self.policy, "max_parallel": 2, "aliases": {
            "worker": {**self.policy["aliases"]["worker"], "request_limit": 1},
        }})
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        headers = {"x-test-admitted": "1"}
        body = {"revision": revision, "scenarios": [{"brief_bytes": 20}] * 2}
        original = self.state_path.read_bytes()
        unknown = self.client.post("/route-batch-preview", headers=headers, json=body)
        self.assertEqual(200, unknown.status_code, unknown.text)
        self.assertEqual("bound_start", unknown.json()["admission_mode"])
        self.assertEqual(["provider_identity_unverified"] * 2, [
            row["current"]["candidates"][0]["reason"] for row in unknown.json()["rows"]])
        with patch.object(self.api, "_identify_from_request", return_value=lambda selector: {
                "status": "named", "selector": selector}):
            proven = self.client.post("/route-batch-preview", headers=headers, json=body)
        self.assertEqual(200, proven.status_code, proven.text)
        first, second = proven.json()["rows"]
        self.assertEqual("worker", first["current"]["selected"]["alias"])
        self.assertIsNone(second["current"]["selected"])
        self.assertEqual("admission_limit", second["current"]["candidates"][0]["reason"])
        self.assertNotIn("proposed", first)
        self.assertEqual(original, self.state_path.read_bytes())

    def test_policy_read_returns_committed_snapshot_during_reserved_writer(self):
        with closing(sqlite3.connect(self.state_path, isolation_level=None)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE policy SET rev=rev+1 WHERE id=1")
            read = self.client.get("/policy", headers={"x-test-admitted": "1"})
            self.assertEqual(200, read.status_code, read.text)
            self.assertEqual("no-store", read.headers.get("cache-control"))
            self.assertEqual({"ok": True, "revision": self.revision, "policy": self.policy}, read.json())

    def test_workflow_judge_requires_owner_confirmation_and_reads_back_host_verdict(self):
        from hashlib import sha256
        content = "Small fixture change.\n"
        digest = sha256(content.encode()).hexdigest()
        self.state.save_policy(self.revision, {**self.policy, "review": {
            "mode": "required", "primary_alias": "worker", "required_workflows": ["feature"],
        }})
        store = WorkflowStore(self.state)
        owner = "test-owner"
        run = store.begin(owner, "feature", digest)
        run_id = run["id"]
        for action in ("start", "submit"):
            run = store.agent_step(owner, run_id, run["version"], action)
        for check in next(row["checks"] for row in workflow_module.catalog() if row["id"] == "feature"):
            run = store.operator_step(run_id, run["version"], "record_check", artifact=digest, check=check, outcome="pass")
        run = store.agent_step(owner, run_id, run["version"], "request_review")
        url = f"/workflow-runs/{run_id}/workflow-judge"
        body = {"artifact": digest, "artifact_text": content, "version": run["version"], "confirm": True}
        headers = {"x-test-owner": "1"}
        calls = []
        def invoke(binding, messages, timeout):
            calls.append(binding.model)
            self.assertTrue(messages[1]["content"].endswith(content))
            return '{"decision":"pass","reason":"The artifact matches"}'
        with patch.object(self.api, "_judge_adapter", return_value=SimpleNamespace(invoke=invoke, main_binding=lambda _owner: None), create=True):
            self.assertEqual(401, self.client.post(url, json=body).status_code)
            self.assertEqual(403, self.client.post(url, headers={"x-test-admitted": "1"}, json=body).status_code)
            self.assertEqual(422, self.client.post(url, headers=headers, json={**body, "confirm": 1}).status_code)
            self.assertEqual(422, self.client.post(url, headers=headers, json={**body, "provider": "other"}).status_code)
            self.assertEqual(409, self.client.post(url, headers=headers, json={**body, "version": run["version"] - 1}).status_code)
            self.assertEqual([], calls)
            result = self.client.post(url, headers=headers, json=body)
            self.assertEqual(200, result.status_code, result.text)
            self.assertEqual("no-store", result.headers["cache-control"])
            self.assertEqual(409, self.client.post(url, headers=headers, json=body).status_code)
        self.assertEqual(["fixture-model"], calls)
        run = store.get(run_id)
        self.assertEqual(run["evidence"]["judge_verdict"], result.json()["judge_verdict"])
        self.assertEqual("workflow_judge", result.json()["judge_verdict"]["recorded_by"])
        self.assertIsNone(run["evidence"]["approval"])
        self.assertNotIn(content.strip(), result.text)

    def test_workflow_detail_reports_evidence_and_operator_actions(self):
        store = WorkflowStore(self.state)
        owner, artifact = "fixture-session-owner", "f" * 64
        run = store.begin(owner, "feature", artifact)
        path = f"/workflow-runs/{run['id']}"
        headers = {"x-test-admitted": "1"}
        self.assertEqual(401, self.client.get(path).status_code)

        def detail(actions):
            response = self.client.get(path, headers=headers)
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual("no-store", response.headers["cache-control"])
            body = response.json()["run"]
            self.assertEqual(store.get(run["id"]), {
                key: value for key, value in body.items() if key != "allowed_actions"
            })
            self.assertNotIn(owner, response.text)
            self.assertEqual(actions, body["allowed_actions"])
            return body

        self.assertEqual("planned", detail([])["state"])
        for action in ("start", "submit"):
            run = store.agent_step(owner, run["id"], run["version"], action)
        self.assertEqual("verifying", detail(["record_check"])["state"])
        for check in run["evidence"]["checks"]:
            run = store.operator_step(run["id"], run["version"], "record_check",
                                      artifact=artifact, check=check, outcome="pass")
        run = store.agent_step(owner, run["id"], run["version"], "request_review")
        self.assertEqual("review", detail(["record_judge_verdict", "approve"])["state"])
        run = store.operator_step(run["id"], run["version"], "approve", artifact=artifact)
        self.assertEqual(artifact, detail(["archive"])["evidence"]["approval"]["artifact"])

    def test_history_projects_ordered_artifact_replacements_for_only_the_selected_run(self):
        store = WorkflowStore(self.state)
        owner = "history-session"
        original, submitted, revised = "a" * 64, "b" * 64, "c" * 64
        run = store.begin(owner, "feature", original)
        first, second = run["id"], store.begin("other-session", "feature", "d" * 64)["id"]
        for action, artifact in (("start", None), ("submit", submitted), ("revise", revised)):
            run = store.agent_step(owner, first, run["version"], action, artifact=artifact)
        path = f"/workflow-runs/{first}"
        self.assertEqual(401, self.client.get(path).status_code)
        headers = {"x-test-admitted": "1"}
        response = self.client.get(path, headers=headers)
        self.assertEqual(200, response.status_code, response.text)
        history = response.json()["history"]
        self.assertFalse(history["partial"])
        entries = history["entries"]
        self.assertEqual([(4, "revise", revised), (3, "submit", submitted), (2, "start", None), (1, "create", original)],
                         [(item["version"], item["action"], item["artifact"]) for item in entries])
        self.assertTrue(all(set(item) == {"id", "at", "action", "state", "version", "artifact"} for item in entries))
        self.assertNotIn(second, response.text)
        self.assertNotIn(owner, response.text)
        self.assertNotIn("history", store.get(first, owner=owner))
        self.assertNotIn(original, self.client.get("/overview", headers=headers).text)

    def test_archiving_removes_version_and_artifact_history_but_keeps_audit_markers(self):
        store = WorkflowStore(self.state)
        first = store.begin("history-session", "feature", "a" * 64)
        second = store.begin("other-session", "feature", "b" * 64)
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        store.archive(first["id"], first["version"])
        self.assertIsNone(store.operator_detail(first["id"]))
        self.assertEqual("archive", store.archive_marker(first["id"])["action"])
        self.assertEqual(second["artifact"], store.operator_detail(second["id"])["history"]["entries"][0]["artifact"])
        with self.state.transaction() as conn:
            rows = conn.execute("SELECT detail FROM events WHERE kind='workflow' AND json_extract(detail, '$.id')=? ORDER BY id",
                                (first["id"],)).fetchall()
            self.assertEqual(2, len(rows))
            for row, action in zip(rows, ("create", "archive")):
                self.assertEqual({"id": first["id"], "workflow": "feature", "state": "planned", "action": action},
                                 json.loads(row["detail"]))

    def test_history_is_bounded_and_does_not_invent_a_legacy_version(self):
        store = WorkflowStore(self.state)
        owner, artifact = "legacy-history", "e" * 64
        run = store.begin(owner, "feature", artifact)
        with self.state.transaction(write=True) as conn:
            conn.execute("UPDATE events SET detail=json_remove(detail, '$.version', '$.artifact') WHERE kind='workflow'")
        path = f"/workflow-runs/{run['id']}"
        headers = {"x-test-admitted": "1"}
        legacy = self.client.get(path, headers=headers).json()["history"]
        self.assertEqual("create", legacy["entries"][0]["action"])
        self.assertIsNone(legacy["entries"][0]["artifact"])
        self.assertIsNone(legacy["entries"][0]["version"])
        for action in ("start", "submit"):
            run = store.agent_step(owner, run["id"], run["version"], action)
        for _ in range(21):
            run = store.operator_step(run["id"], run["version"], "record_check", artifact=artifact,
                                      check="tests_pass", outcome="pass")
        history = self.client.get(path, headers=headers).json()["history"]
        self.assertTrue(history["partial"])
        self.assertEqual(list(range(24, 4, -1)), [item["version"] for item in history["entries"]])

    def test_record_check_updates_only_the_named_check_for_the_exact_artifact(self):
        store = WorkflowStore(self.state)
        owner, artifact = "check-session", "f" * 64
        run = store.begin(owner, "feature", artifact)
        for action in ("start", "submit"):
            run = store.agent_step(owner, run["id"], run["version"], action)
        details = f"/workflow-runs/{run['id']}"
        path = f"{details}/checks"
        dashboard = {"x-test-admitted": "1"}
        headers = {"x-test-owner": "1"}
        payload = {"version": run["version"], "artifact": artifact, "check": "tests_pass", "outcome": "pass"}
        self.assertEqual(401, self.client.post(path, json=payload).status_code)
        self.assertEqual(403, self.client.post(path, json=payload, headers=dashboard).status_code)
        self.assertFalse(self.client.get(details, headers=dashboard).json()["operator_writes"])
        self.assertTrue(self.client.get(details, headers=headers).json()["operator_writes"])
        for fields, status in (({"artifact": "a" * 64}, 409), ({"version": 1}, 409),
                               ({"actor": "host"}, 422), ({"check": "unknown_check"}, 422)):
            response = self.client.post(path, json={**payload, **fields}, headers=headers)
            self.assertEqual(status, response.status_code, response.text)
        self.assertEqual({**run, "policy_stale": False}, store.get(run["id"]))
        response = self.client.post(path, json=payload, headers=headers)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("no-store", response.headers["cache-control"])
        readback = self.client.get(details, headers=headers).json()["run"]
        self.assertEqual(run["version"] + 1, readback["version"])
        self.assertEqual({**payload, "ok": True, "id": run["id"], "version": readback["version"],
                          "revision": readback["revision"]}, response.json())
        expected_checks = {**run["evidence"]["checks"], "tests_pass": {"outcome": "pass", "actor": "operator"}}
        self.assertEqual(expected_checks, readback["evidence"]["checks"])
        self.assertEqual(409, self.client.post(path, json=payload, headers=headers).status_code)

    def test_judge_report_requires_exact_review_and_never_grants_approval(self):
        store = WorkflowStore(self.state)
        owner, artifact, report = "judge-session", "f" * 64, "a" * 64
        native, reader = {"x-test-owner": "1"}, {"x-test-admitted": "1"}

        def review(run):
            for action in (("start", "submit") if run["state"] == "planned" else ("submit",)):
                run = store.agent_step(owner, run["id"], run["version"], action)
            for check in run["evidence"]["checks"]:
                run = store.operator_step(run["id"], run["version"], "record_check",
                                          artifact=run["artifact"], check=check, outcome="pass")
            return store.agent_step(owner, run["id"], run["version"], "request_review")

        def payload(run, decision):
            return {"version": run["version"], "artifact": run["artifact"], "decision": decision,
                    "report_digest": report}

        run = review(store.begin(owner, "feature", artifact))
        path = f"/workflow-runs/{run['id']}"
        body = payload(run, "rework")
        self.assertEqual(403, self.client.post(f"{path}/judge-verdict", headers=reader, json=body).status_code)
        self.assertEqual(409, self.client.post(f"{path}/judge-verdict", headers=native,
                                              json={**body, "artifact": "b" * 64}).status_code)
        written = self.client.post(f"{path}/judge-verdict", headers=native, json=body)
        self.assertEqual(200, written.status_code, written.text)
        blocked = self.client.get(path, headers=reader).json()["run"]
        self.assertEqual("blocked", blocked["state"])
        self.assertIsNone(blocked["evidence"]["approval"])
        self.assertEqual(written.json()["judge_verdict"], blocked["evidence"]["judge_verdict"])
        self.assertEqual(422, self.client.post(f"{path}/approval", headers=native,
                                             json={"version": blocked["version"], "artifact": artifact}).status_code)
        with self.assertRaises(workflow_module.WorkflowError):
            store.agent_step(owner, run["id"], blocked["version"], "resume")
        revised = store.agent_step(owner, run["id"], blocked["version"], "revise", artifact="c" * 64)
        self.assertNotIn("judge_verdict", revised["evidence"])
        self.assertTrue(all(check["outcome"] == "not_verified" for check in revised["evidence"]["checks"].values()))
        run = review(revised)
        receipt = self.client.post(f"{path}/judge-verdict", headers=native, json=payload(run, "pass"))
        self.assertEqual(200, receipt.status_code, receipt.text)
        reviewed = self.client.get(path, headers=reader).json()["run"]
        self.assertEqual("review", reviewed["state"])
        self.assertIsNone(reviewed["evidence"]["approval"])
        approved = self.client.post(f"{path}/approval", headers=native,
                                    json={"version": reviewed["version"], "artifact": reviewed["artifact"]})
        self.assertEqual(200, approved.status_code, approved.text)
        ready = self.client.get(path, headers=reader).json()["run"]
        self.assertEqual("ready", ready["state"])
        self.assertEqual("pass", ready["evidence"]["judge_verdict"]["decision"])
        self.assertEqual("operator", ready["evidence"]["approval"]["actor"])

        second = review(store.begin(owner, "feature", artifact))
        stopped = self.client.post(f"/workflow-runs/{second['id']}/judge-verdict", headers=native, json=payload(second, "stop"))
        self.assertEqual(200, stopped.status_code, stopped.text)
        stopped = store.operator_detail(second["id"])["run"]
        self.assertEqual(["archive"], stopped["allowed_actions"])
        with self.assertRaises(workflow_module.WorkflowError):
            store.agent_step(owner, second["id"], stopped["version"], "revise", artifact="d" * 64)

    def test_approval_requires_owner_and_exact_reviewed_artifact(self):
        store = WorkflowStore(self.state)
        owner, artifact = "approval-session", "f" * 64
        run = store.begin(owner, "feature", artifact)
        path = f"/workflow-runs/{run['id']}"
        headers = {"x-test-owner": "1"}
        post = lambda body: self.client.post(f"{path}/approval", json=body, headers=headers)
        self.assertEqual(422, post({"version": run["version"], "artifact": artifact}).status_code)
        for action in ("start", "submit"):
            run = store.agent_step(owner, run["id"], run["version"], action)
        for check in run["evidence"]["checks"]:
            run = store.operator_step(run["id"], run["version"], "record_check",
                                      artifact=artifact, check=check, outcome="pass")
        run = store.agent_step(owner, run["id"], run["version"], "request_review")
        payload = {"version": run["version"], "artifact": artifact}
        self.assertEqual(401, self.client.post(f"{path}/approval", json=payload).status_code)
        dashboard = {"x-test-admitted": "1"}
        self.assertEqual(403, self.client.post(f"{path}/approval", json=payload, headers=dashboard).status_code)
        for fields, status in (({"version": 1}, 409), ({"artifact": "a" * 64}, 409), ({"actor": "operator"}, 422)):
            response = post({**payload, **fields})
            self.assertEqual(status, response.status_code, response.text)
        self.assertEqual({**run, "policy_stale": False}, store.get(run["id"]))
        response = post(payload)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("no-store", response.headers["cache-control"])
        approval = {"actor": "operator", "decision": "approved", "artifact": artifact, "revision": self.revision}
        self.assertEqual({"ok": True, "id": run["id"], "version": run["version"] + 1,
                          "artifact": artifact, "revision": self.revision, "approval": approval}, response.json())
        stored = self.client.get(path, headers=dashboard).json()["run"]
        self.assertEqual("ready", stored["state"])
        self.assertEqual(approval, stored["evidence"]["approval"])
        self.assertEqual(run["evidence"]["checks"], stored["evidence"]["checks"])
        self.assertEqual(409, post(payload).status_code)

    def test_workflow_queue_reads_summaries_without_granting_owner_actions(self):
        store = WorkflowStore(self.state)
        feature = store.begin("fixture-team-a", "feature", "a" * 64)
        store.begin("fixture-team-b", "bugfix", "b" * 64)
        payload = {"workflow": "feature", "state": "planned", "run_id": feature["id"]}
        before = self.state_path.read_bytes()
        self.assertEqual(401, self.client.get("/workflow-runs", params=payload).status_code)
        headers = {"x-test-admitted": "1"}
        response = self.client.get("/workflow-runs", params=payload, headers=headers)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("no-store", response.headers["cache-control"])
        self.assertEqual({"ok": True, "runs": [{"id": feature["id"], "version": 1, "workflow": "feature",
                          "state": "planned", "revision": self.revision, "blocked_from": None, "policy_stale": False,
                          "needs_operator": []}], "next_cursor": None}, response.json())
        scoped = self.client.get("/workflow-runs", params={**payload, "profile": "default"}, headers=headers)
        self.assertEqual(200, scoped.status_code, scoped.text)
        self.assertEqual(response.json(), scoped.json())
        self.assertEqual(before, self.state_path.read_bytes())
        for query in ("state=wrong", "workflow=wrong", "run_id=abc", "cursor=abc", "needs=wrong",
                      "needs=Pending", "state=planned&state=ready",
                      "profile=default&profile=default", "unexpected=1"):
            with self.subTest(query=query):
                self.assertEqual(422, self.client.get(f"/workflow-runs?{query}", headers=headers).status_code)

        owner, artifact = "fixture-team-a", feature["artifact"]
        for action in ("start", "submit"):
            feature = store.agent_step(owner, feature["id"], feature["version"], action)
        pending = self.client.get("/workflow-runs", params={"state": "verifying", "run_id": feature["id"]}, headers=headers)
        self.assertEqual(["pending_checks"], pending.json()["runs"][0]["needs_operator"])
        filtered = self.client.get("/workflow-runs", params={"needs": "pending_checks"}, headers=headers)
        self.assertEqual(200, filtered.status_code, filtered.text)
        self.assertEqual(pending.json(), filtered.json())
        self.assertEqual({"ok": True, "runs": [], "next_cursor": None}, self.client.get(
            "/workflow-runs", params={"needs": "approval"}, headers=headers).json())
        for check in feature["evidence"]["checks"]:
            feature = store.operator_step(feature["id"], feature["version"], "record_check",
                                          artifact=artifact, check=check, outcome="pass")
        feature = store.agent_step(owner, feature["id"], feature["version"], "request_review")
        review = self.client.get("/workflow-runs", params={"run_id": feature["id"]}, headers=headers)
        self.assertEqual(["approval"], review.json()["runs"][0]["needs_operator"])
        feature = store.operator_step(feature["id"], feature["version"], "record_judge_verdict", artifact=artifact,
                                      verdict={"decision": "pass", "report_digest": "e" * 64})
        judged = self.client.get("/workflow-runs", params={"run_id": feature["id"]}, headers=headers)
        self.assertEqual(["approval"], judged.json()["runs"][0]["needs_operator"])
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        stale = self.client.get("/workflow-runs", params={"run_id": feature["id"]}, headers=headers)
        self.assertEqual(["stale_policy"], stale.json()["runs"][0]["needs_operator"])

    def test_archive_requires_owner_and_confirms_removal_of_the_exact_run(self):
        store = WorkflowStore(self.state)
        owner, artifact = "archive-session", "d" * 64
        run = store.begin(owner, "feature", artifact)
        path = f"/workflow-runs/{run['id']}"
        archive = f"{path}/archive"
        native = {"x-test-owner": "1"}
        dashboard = {"x-test-admitted": "1"}
        payload = {"version": run["version"], "artifact": artifact}
        self.assertEqual(422, self.client.post(archive, json=payload, headers=native).status_code)
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        self.assertEqual(401, self.client.post(archive, json=payload).status_code)
        self.assertEqual(403, self.client.post(archive, json=payload, headers=dashboard).status_code)
        self.assertEqual(404, self.client.get(archive, headers=dashboard).status_code)
        for bad in ({"version": 2}, {"artifact": "c" * 64}):
            refused = self.client.post(archive, json={**payload, **bad}, headers=native)
            self.assertEqual(409, refused.status_code, refused.text)
        self.assertEqual({**run, "policy_stale": True}, store.get(run["id"]))
        response = self.client.post(archive, json=payload, headers=native)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("no-store", response.headers["cache-control"])
        self.assertEqual({"ok": True, "receipt": {**payload, "id": run["id"], "revision": self.revision,
                                                   "state": "planned", "policy_stale": True}}, response.json())
        self.assertEqual(404, self.client.get(path, headers=dashboard).status_code)
        self.assertEqual(401, self.client.get(archive).status_code)
        confirmation = self.client.get(archive, headers=dashboard)
        self.assertEqual(200, confirmation.status_code, confirmation.text)
        self.assertEqual("no-store", confirmation.headers["cache-control"])
        self.assertEqual({"ok": True, "archive": {"id": run["id"], "workflow": "feature",
                                                   "state": "planned", "action": "archive"}}, confirmation.json())
        absent = f"/workflow-runs/{'0' * 32}/archive"
        self.assertEqual(404, self.client.get(absent, headers=dashboard).status_code)

    def test_workflow_detail_distinguishes_a_stale_run_from_a_missing_one(self):
        store = WorkflowStore(self.state)
        run = store.begin("fixture-session", "feature", "a" * 64)
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        headers = {"x-test-admitted": "1"}
        response = self.client.get(f"/workflow-runs/{run['id']}", headers=headers)
        self.assertEqual(200, response.status_code, response.text)
        self.assertTrue(response.json()["run"]["policy_stale"])
        self.assertEqual(["archive"], response.json()["run"]["allowed_actions"])
        store.archive(run["id"], run["version"])
        response = self.client.get(f"/workflow-runs/{run['id']}", headers=headers)
        self.assertEqual(404, response.status_code)
        self.assertEqual("no-store", response.headers["cache-control"])

    def test_authenticated_v1_policy_save_and_overview_work_without_provider_authority(self):
        headers = {"x-test-admitted": "1"}
        saved = self.client.put("/policy", headers=headers, json={
            "revision": self.revision, "policy": {**self.policy, "max_parallel": 2},
        })
        self.assertEqual(200, saved.status_code, saved.text)
        self.assertEqual(self.revision + 1, saved.json()["revision"])
        self.assertEqual(2, saved.json()["policy"]["max_parallel"])
        self.assertEqual(saved.json(), self.client.get("/policy", headers=headers).json())
        overview = self.client.get("/overview", headers=headers)
        self.assertEqual(200, overview.status_code, overview.text)
        self.assertEqual([0], [row["used"] for row in overview.json()["active"]])

    def test_overview_projects_literal_recovery_after_lowering_the_limit(self):
        headers = {"x-test-admitted": "1"}
        now = 1_766_200_000
        self.state.clock = lambda: now
        worker = {**self.policy["aliases"]["worker"], "provider": "zai",
                  "request_limit": 9, "window_seconds": 120}
        revision, _ = self.state.save_policy(self.revision, {**self.policy, "aliases": {"worker": worker}})
        for provider, model, offset, count in (
            ("zai", "fixture-model", -120, 50), ("z-ai", "fixture-model", -119, 2),
            ("zai", "fixture-model", -80, 2), ("zai", "fixture-model", -40, 3),
            ("zai", "fixture-model", 0, 1), ("unrelated", "fixture-model", -10, 90),
            ("zai", "Fixture-Model", -10, 90),
        ):
            self._corrupt("INSERT INTO usage VALUES(?,?,?,?)", (provider, model, now + offset, count))

        def snapshot():
            result = self.client.get("/overview", headers=headers)
            self.assertEqual(200, result.status_code, result.text)
            return result.json()

        self.assertIsNone(snapshot()["active"][0].get("reopens_at"))
        self.state.save_policy(revision, {**self.policy, "aliases": {"worker": {**worker, "request_limit": 5}}})
        observed = snapshot()
        self.assertEqual(now, observed.get("admissions_as_of"))
        self.assertEqual({"alias": "worker", "used": 8, "limit": 5, "reopens_at": now + 40}, observed["active"][0])
        initial = now
        now = initial + 39
        self.assertEqual((6, initial + 40), tuple(snapshot()["active"][0][k] for k in ("used", "reopens_at")))
        now = initial + 40
        row = snapshot()["active"][0]
        self.assertEqual(4, row["used"])
        self.assertIsNone(row.get("reopens_at"))

    def test_overview_projects_classified_recovery_only_with_authoritative_counts(self):
        headers = {"x-test-admitted": "1"}
        now = 1_766_200_000
        selector, model = "custom:isolated", "fixture-model"
        self.state.clock = lambda: now
        self.state.save_policy(self.revision, {**self.policy, "aliases": {
            "worker": {**self.policy["aliases"]["worker"], "request_limit": 3, "window_seconds": 60},
            "uncapped": {**self.policy["aliases"]["worker"], "model": "uncapped", "request_limit": 0},
        }})
        self.state.upgrade_admission_storage()
        for identity, provider, name, offset, count in (
            (selector, selector, model, -60, 50), (selector, selector, model, -55, 1),
            (selector, "custom:renamed", model, -55, 2), (selector, selector, model, -10, 1),
            ("custom:other", selector, model, -40, 50), (selector, selector, "uncapped", -10, 99),
        ):
            self._corrupt("INSERT INTO admission_usage VALUES(?,?,?,?,?)",
                          (identity, provider, name, now + offset, count))

        def active():
            response = self.client.get("/overview", headers=headers)
            self.assertEqual(200, response.status_code, response.text)
            self.assertNotIn("custom:renamed", response.text)
            return {row["alias"]: row for row in response.json()["active"]}

        self.assertIsNone(active()["worker"]["used"])
        self.assertIsNone(active()["worker"].get("reopens_at"))
        authority = sys.modules["hermes_cli.plugin_host_http_auth"]
        with patch.object(authority, "dashboard_named_provider_selectors", lambda request: (selector,), create=True):
            rows = active()
            self.assertEqual({"alias": "worker", "used": 4, "limit": 3, "reopens_at": now + 5}, rows["worker"])
            self.assertEqual(99, rows["uncapped"]["used"])
            self.assertIsNone(rows["uncapped"].get("reopens_at"))
            # Classified counts still include future buckets, but cannot project their expiry.
            self._corrupt("INSERT INTO admission_usage VALUES(?,?,?,?,?)", (selector, selector, model, now + 1, 1))
            self.assertEqual(5, active()["worker"]["used"])
            self.assertIsNone(active()["worker"].get("reopens_at"))
            # A retained literal row for this model quarantines even otherwise classified usage.
            self._corrupt("INSERT INTO usage VALUES(?,?,?,?)", ("possible-shadow", model, now - 100, 1))
            self.assertIsNone(active()["worker"]["used"])
            self.assertIsNone(active()["worker"].get("reopens_at"))

    def test_classified_headroom_projection_does_not_rescan_expired_buckets(self):
        now = 10_000
        entry = {"model": "worker", "request_limit": 2, "window_seconds": 60}
        identity = "custom:fixture"
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            for _, statement in state_module._ADMISSION_SCHEMA_OBJECTS.values():
                conn.execute(statement)
            conn.execute("INSERT INTO admission_usage VALUES(?, ?, ?, ?, 2)", (identity, identity, "worker", now - 10))

            def projection(used):
                callbacks = []
                conn.set_progress_handler(lambda: callbacks.append(None) or 0, 100)
                try:
                    return State._headroom_reopens_at(conn, entry, now, used, identity), len(callbacks)
                finally:
                    conn.set_progress_handler(None, 0)

            expected, baseline = projection(2)
            self.assertEqual(now + 50, expected)
            conn.executemany("INSERT INTO admission_usage VALUES(?, ?, ?, ?, 1)",
                             ((identity, identity, "worker", at) for at in range(5_000)))
            actual, callbacks = projection(2)
            self.assertEqual(expected, actual)
            self.assertLessEqual(callbacks, baseline + 3, "projection rescanned expired buckets")
            conn.execute("INSERT INTO admission_usage VALUES(?, ?, ?, ?, 1)", (identity, identity, "worker", now + 1))
            self.assertIsNone(projection(3)[0])

    def test_overview_suppresses_literal_recovery_on_future_or_invalid_timestamps(self):
        now = 1_766_200_000
        self.state.clock = lambda: now
        self.state.save_policy(self.revision, {**self.policy, "aliases": {
            "worker": {**self.policy["aliases"]["worker"], "request_limit": 1, "window_seconds": 60},
        }})
        self._corrupt("INSERT INTO usage VALUES(?,?,?,?)", ("custom:isolated", "fixture-model", now - 1, 1))
        for at, used in ((now + 1, 3), (now + state_module.MAX_WINDOW + 1, 1), ("invalid-time", 1)):
            with self.subTest(at=at):
                self._corrupt("INSERT INTO usage VALUES(?,?,?,?)", ("custom:isolated", "fixture-model", at, 2))
                response = self.client.get("/overview", headers={"x-test-admitted": "1"})
                self.assertEqual(200, response.status_code, response.text)
                row = response.json()["active"][0]
                self.assertEqual(used, row["used"])
                self.assertIsNone(row.get("reopens_at"))
                self._corrupt("DELETE FROM usage WHERE at=?", (at,))

    def test_policy_read_survives_corrupt_audit_event_when_overview_fails(self):
        self._corrupt("INSERT INTO events(at, kind, detail) VALUES(?, ?, ?)", (1, "fixture", "not-json"))
        headers = {"x-test-admitted": "1"}
        broken = self.client.get("/overview", headers=headers)
        self.assertEqual(503, broken.status_code)
        self.assertEqual("no-store", broken.headers.get("cache-control"))
        read = self.client.get("/policy", headers=headers)
        self.assertEqual(200, read.status_code)
        self.assertEqual("no-store", read.headers.get("cache-control"))
        self.assertEqual(self.revision, read.json()["revision"])
        self.assertEqual(self.policy, read.json()["policy"])

    def test_policy_read_survives_audit_text_that_cannot_be_serialized_as_utf8(self):
        self._corrupt("INSERT INTO events(at, kind, detail) VALUES(?, ?, ?)",
                      (1, "fixture", r'{"text":"\ud800"}'))
        headers = {"x-test-admitted": "1"}
        broken = self.client.get("/overview", headers=headers)
        self.assertEqual(503, broken.status_code)
        self.assertEqual("no-store", broken.headers.get("cache-control"))
        self.assertEqual({"ok": False, "error": "Orchestra state is unavailable."}, broken.json())
        read = self.client.get("/policy", headers=headers)
        self.assertEqual(200, read.status_code)
        self.assertEqual({"ok": True, "revision": self.revision, "policy": self.policy}, read.json())

    def test_policy_read_survives_corrupt_workflow_run_when_overview_fails(self):
        self._corrupt(
            "INSERT INTO runs(id, owner, version, body) VALUES(?, ?, ?, ?)",
            ("a" * 32, "fixture-owner", 1, "not-json"),
        )
        headers = {"x-test-admitted": "1"}
        broken = self.client.get("/overview", headers=headers)
        self.assertEqual(503, broken.status_code)
        self.assertEqual("no-store", broken.headers.get("cache-control"))
        read = self.client.get("/policy", headers=headers)
        self.assertEqual(200, read.status_code)
        self.assertEqual("no-store", read.headers.get("cache-control"))
        self.assertEqual(self.revision, read.json()["revision"])
        self.assertEqual(self.policy, read.json()["policy"])

    def test_v2_without_host_authority_refuses_enabled_save_but_allows_disable(self):
        self.state.upgrade_admission_storage()
        headers = {"x-test-admitted": "1", "named-provider-identity": "custom:isolated"}
        url = "/policy?named_provider_identity=custom:isolated"
        rejected = self.client.put(url, headers=headers, json={"revision": self.revision, "policy": self.policy})
        self.assertEqual(422, rejected.status_code, rejected.text)
        self.assertIn("verified provider identity", rejected.json()["error"])
        read = self.client.get("/policy", headers=headers)
        self.assertEqual({"ok": True, "revision": self.revision, "policy": self.policy}, read.json())
        observed = self.client.get("/overview", headers=headers)
        self.assertEqual(200, observed.status_code, observed.text)
        self.assertIsNone(observed.json()["active"][0]["used"])
        disabled = self.client.put(url, headers=headers, json={
            "revision": self.revision, "policy": {**self.policy, "enabled": False},
        })
        self.assertEqual(200, disabled.status_code, disabled.text)
        self.assertFalse(disabled.json()["policy"]["enabled"])
        self.assertEqual(disabled.json(), self.client.get("/policy", headers=headers).json())

    def test_legacy_synonyms_are_refused_in_v1_but_editable_while_disabled_in_v2(self):
        headers = {"x-test-admitted": "1"}
        draft = {
            "enabled": False,
            "aliases": {
                "first": {"provider": "z-ai", "model": "Exact"},
                "second": {"provider": "zai", "model": "Exact"},
            },
            "roles": {"scout": ["second", "first"]},
        }
        request = {"revision": self.revision, "policy": draft}
        rejected = self.client.put("/policy", headers=headers, json=request)
        self.assertEqual(422, rejected.status_code, rejected.text)
        self.assertEqual("orchestra_policy_not_written", rejected.json()["code"])
        self.assertIn("same provider and model", rejected.json()["error"])
        self.assertEqual({"ok": True, "revision": self.revision, "policy": self.policy},
                         self.client.get("/policy", headers=headers).json())

        self.state.upgrade_admission_storage()
        saved = self.client.put("/policy", headers=headers, json=request)
        self.assertEqual(200, saved.status_code, saved.text)
        self.assertEqual({"ok": True, "revision": self.revision + 1, "policy": policy_module.parse_policy(draft)},
                         saved.json())
        refused_enable = self.client.put("/policy", headers=headers, json={
            "revision": self.revision + 1, "policy": {**draft, "enabled": True},
        })
        self.assertEqual(422, refused_enable.status_code, refused_enable.text)
        self.assertIn("verified provider identity", refused_enable.json()["error"])
        self.assertEqual(saved.json(), self.client.get("/policy", headers=headers).json())

    def test_model_catalog_route_and_overview_surface_upstream_metadata(self):
        headers = {"x-test-admitted": "1"}
        provider, model = "custom:isolated", "fixture-model"

        def metadata(provider_id, model_id, **_):
            base = {"provider": provider_id, "model": model_id, "context_tokens": None,
                    "vision": None, "reasoning": None, "reasoning_efforts": None}
            if (provider_id, model_id) == (provider, model):
                base.update({"context_tokens": 128000, "vision": True, "reasoning": True,
                             "reasoning_efforts": ["none", "low", "high"]})
            return base

        with patch.object(self.api, "_model_metadata", side_effect=metadata):
            query = f"/model-catalog?provider={provider}&model={model}"
            self.assertEqual(401, self.client.get(query).status_code)
            invalid = self.client.get("/model-catalog?provider=http://bad&model=fixture-model", headers=headers)
            self.assertEqual(422, invalid.status_code)
            self.assertEqual({"ok": False, "error": "Supply a valid provider and model ID."}, invalid.json())
            catalog = self.client.get(query, headers=headers)
            self.assertEqual(200, catalog.status_code, catalog.text)
            self.assertEqual("no-store", catalog.headers["cache-control"])
            self.assertEqual({
                "ok": True, "provider": provider, "model": model,
                "context_tokens": 128000, "vision": True, "reasoning": True,
                "reasoning_efforts": ["none", "low", "high"],
            }, catalog.json())

            overview = self.client.get("/overview", headers=headers)
            self.assertEqual(200, overview.status_code, overview.text)
            self.assertEqual([metadata(provider, model)], overview.json()["model_catalog"])

    def test_context_catalog_reads_exact_named_route_config_without_provider_calls(self):
        agent = ModuleType("agent")
        models_dev = ModuleType("agent.models_dev")
        models_dev.get_model_capabilities = lambda *args, **kwargs: SimpleNamespace(context_window=200000)
        models_dev.lookup_models_dev_context = lambda provider, model, *, allow_network: 128000 if (provider, model) == ("known", "catalog-model") else None
        agent.models_dev = models_dev
        host_config = ModuleType("hermes_cli.config")
        config = {"providers": {
            "isolated": {"base_url": "https://unused.invalid/v1", "models": {"fixture-model": {"context_length": 131072}}},
            "other": {"base_url": "https://unused.invalid/v1", "models": {"fixture-model": {"context_length": 64000}}},
        }}
        host_config.load_config = lambda: config
        headers = {"x-test-admitted": "1"}
        with patch.dict(sys.modules, {"hermes_cli.config": host_config, "agent": agent, "agent.models_dev": models_dev}):
            def context(provider, model):
                reply = self.client.get("/model-catalog", params={"provider": provider, "model": model}, headers=headers)
                self.assertEqual(200, reply.status_code, reply.text)
                return reply.json()["context_tokens"]

            self.assertEqual(131072, context("custom:isolated", "fixture-model"))
            self.assertEqual(64000, context("custom:other", "fixture-model"))
            self.assertIsNone(context("custom:isolated", "another-model"))
            self.assertIsNone(context("custom:unknown", "fixture-model"))
            self.assertEqual(128000, context("known", "catalog-model"))

    def test_overview_recovers_local_model_metadata_after_service_starts_without_saving_policy(self):
        class Catalog(BaseHTTPRequestHandler):
            online = False
            requests = []

            def log_message(self, *_):
                pass

            def do_GET(self):
                self.requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(200 if self.online else 503)
                self.end_headers()
                if self.online:
                    self.wfile.write(b'{"data":[{"id":"fixture-model","context_length":262144,'
                                     b'"reasoning":{"supported_efforts":["xhigh","high","low","none","future"],'
                                     b'"default_effort":"high"}},'
                                     b'{"id":"another-model-v2","context_length":131072,'
                                     b'"reasoning":{"supported_efforts":["max","high","low"]}}]}')

        headers = {"x-test-admitted": "1"}
        aliases = self.policy["aliases"]
        revision, _ = self.state.save_policy(self.revision, {**self.policy, "aliases": {
            **aliases, "another": {**aliases["worker"], "model": "another-model"},
        }})
        host_config = ModuleType("hermes_cli.config")
        with ThreadingHTTPServer(("127.0.0.1", 0), Catalog) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            host_config.load_config = lambda: {"providers": {"isolated": {
                "base_url": f"http://127.0.0.1:{server.server_port}/v1",
            }}}
            try:
                with patch.dict(sys.modules, {"hermes_cli.config": host_config}):
                    before = self.client.get("/policy", headers=headers).json()
                    self.assertEqual(revision, before["revision"])

                    def metadata():
                        response = self.client.get("/overview", headers=headers)
                        self.assertEqual(200, response.status_code, response.text)
                        return {row["model"]: (row["context_tokens"], row["reasoning_efforts"])
                                for row in response.json()["model_catalog"]}

                    self.assertEqual({"fixture-model": (None, None), "another-model": (None, None)}, metadata())
                    Catalog.online = True
                    self.assertEqual({"fixture-model": (262144, ["xhigh", "high", "low", "none"]),
                                      "another-model": (None, None)}, metadata())
                    self.assertEqual([("/v1/models", None)] * 2, Catalog.requests)
                    isolated = host_config.load_config()
                    isolated["providers"]["isolated"]["models"] = {"fixture-model": {
                        "context_length": 131072, "reasoning_efforts": ["medium"],
                    }}
                    host_config.load_config = lambda: isolated
                    direct = self.client.get("/model-catalog", params={"provider": "custom:isolated",
                        "model": "fixture-model"}, headers=headers).json()
                    self.assertEqual((131072, True, ["xhigh", "high", "low", "none"]),
                                     (direct["context_tokens"], direct["reasoning"], direct["reasoning_efforts"]))
                    self.assertEqual(before, self.client.get("/policy", headers=headers).json())
            finally:
                server.shutdown()
                thread.join(timeout=2)

    def test_disabled_alias_lab_reads_declared_model_effort_without_a_routable_endpoint(self):
        host_config = ModuleType("hermes_cli.config")
        model = "fixture-model"
        host_config.load_config = lambda: {"providers": {
            "isolated": {"models": {model: {"context_length": 131072,
                                           "reasoning_efforts": ["xhigh", "high", "low", "none"]}}},
            "other": {"models": {model: {"reasoning_efforts": ["low", "medium"]}}},
        }}
        with patch.dict(sys.modules, {"hermes_cli.config": host_config}):
            response = self.client.get("/model-catalog", params={"provider": "custom:isolated", "model": model},
                                       headers={"x-test-admitted": "1"})
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual(["xhigh", "high", "low", "none"], response.json()["reasoning_efforts"])
            self.assertIsNone(self.api._model_metadata("custom:unknown", model)["reasoning_efforts"])
            self.assertIsNone(self.api._model_metadata("custom:isolated", "another-model")["reasoning_efforts"])

    def test_named_provider_profile_supplies_exact_metadata_without_a_generic_effort_ladder(self):
        catalog = {"demo-contributor:free": ("low", "medium", "high", "xhigh", "max"),
                   "demo-judge:free": ("low", "medium", "high")}
        provider = SimpleNamespace(name="fixture-main", base_url="http://127.0.0.1:9/v1",
                                   model_capabilities={model: {"context_window": 1048576, "supports_reasoning": True}
                                                       for model in catalog},
                                   supported_reasoning_efforts=catalog.get)
        providers = ModuleType("providers")
        custom = SimpleNamespace(name="custom", model_capabilities={}, supported_reasoning_efforts=lambda model: None)
        providers.get_provider_profile = lambda name: provider if name == "fixture-main" else custom
        host_config = ModuleType("hermes_cli.config")
        config = {"providers": {"fixture-main": {"base_url": provider.base_url}}}
        host_config.load_config = lambda: config
        with patch.dict(sys.modules, {"providers": providers, "hermes_cli.config": host_config}):
            for model, levels in catalog.items():
                with self.subTest(model=model):
                    for selector in ("custom:fixture-main", "fixture-main"):
                        entry = self.api._model_metadata(selector, model)
                        self.assertEqual(1048576, entry["context_tokens"])
                        self.assertEqual(list(levels), entry["reasoning_efforts"])
            result = self.api._model_metadata("custom:fixture-main", "unknown")
            self.assertIsNone(result["context_tokens"])
            self.assertIsNone(result["reasoning_efforts"])
            config["providers"]["fixture-main"]["base_url"] = "https://different.invalid/v1"
            result = self.api._model_metadata("custom:fixture-main", "demo-contributor:free")
            self.assertIsNone(result["context_tokens"])
            self.assertIsNone(result["reasoning_efforts"])

    def test_policy_save_preserves_saved_effort_and_order_when_catalog_changes(self):
        headers = {"x-test-admitted": "1"}
        worker = {**self.policy["aliases"]["worker"], "reasoning_effort": "xhigh"}
        legacy = {**worker, "model": "legacy-model", "reasoning_effort": None}
        revision, saved_policy = self.state.save_policy(self.revision, {
            **self.policy, "aliases": {"legacy": legacy, "worker": worker},
        })
        metadata = {"context_tokens": 128000, "vision": True, "reasoning": True,
                    "reasoning_efforts": ["none", "low", "high"]}
        draft = {**saved_policy, "max_parallel": 3, "aliases": {
            "worker": worker, "renamed-legacy": legacy,
        }}
        with patch.object(self.api, "_model_metadata", return_value=metadata):
            saved = self.client.put("/policy", headers=headers, json={"revision": revision, "policy": draft})
        self.assertEqual(200, saved.status_code, saved.text)
        body = saved.json()
        self.assertEqual(revision + 1, body["revision"])
        readback = self.client.get("/policy", headers=headers).json()
        self.assertEqual(body, readback)
        aliases = readback["policy"]["aliases"]
        self.assertEqual([("worker", "xhigh"), ("renamed-legacy", None)],
                         [(name, alias["reasoning_effort"]) for name, alias in aliases.items()])
        self.assertEqual((True, 128000), (aliases["worker"]["vision"], aliases["worker"]["context_tokens"]))

    def test_policy_save_initializes_new_or_rebound_unset_effort_from_catalog(self):
        headers = {"x-test-admitted": "1"}
        worker = self.policy["aliases"]["worker"]
        draft = {**self.policy, "aliases": {
            "worker": {**worker, "model": "new-worker-model"},
            "fresh": {**worker, "model": "fresh-model"},
            "explicit": {**worker, "model": "explicit-model", "reasoning_effort": "none"},
        }}
        metadata = {"context_tokens": None, "vision": None, "reasoning": True,
                    "reasoning_efforts": ["none", "low", "high"]}
        with patch.object(self.api, "_model_metadata", return_value=metadata):
            saved = self.client.put("/policy", headers=headers, json={"revision": self.revision, "policy": draft})
        self.assertEqual(200, saved.status_code, saved.text)
        aliases = self.client.get("/policy", headers=headers).json()["policy"]["aliases"]
        self.assertEqual([("worker", "low"), ("fresh", "low"), ("explicit", "none")],
                         [(name, alias["reasoning_effort"]) for name, alias in aliases.items()])

    def test_policy_save_uses_catalog_defaults_only_against_the_expected_revision(self):
        headers = {"x-test-admitted": "1"}
        snapshot = self.state.read_policy_snapshot

        def concurrent_save():
            previous = snapshot()
            self.state.save_policy(self.revision, {**self.policy, "max_parallel": 3})
            return previous

        with patch.object(self.state, "read_policy_snapshot", side_effect=concurrent_save):
            result = self.client.put("/policy", headers=headers, json={
                "revision": self.revision + 1, "policy": {**self.policy, "max_parallel": 4},
            })
        self.assertEqual(409, result.status_code, result.text)
        self.assertEqual(self.revision + 1, snapshot()[0])
        self.assertEqual(3, snapshot()[1]["max_parallel"])


if __name__ == "__main__":
    unittest.main()
