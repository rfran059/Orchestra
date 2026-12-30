"""Verify judge provider binding and transport without the live profile or external calls."""
from hashlib import sha256
import json
import importlib.util
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_urlsafe
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

from engine import review_host, review_judge
from engine.review_judge import Binding, JudgeNotVerified, JudgeUnavailable


@contextmanager
def loopback(status, response, headers=()):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            thread.join(timeout=2)


class ReviewHostTests(unittest.TestCase):
    def setUp(self):
        self.loopback_credential = token_urlsafe(12)
        self.config = {"model": {"provider": "custom:cpa-fixture", "default": "demo-contributor:free"},
                       "auxiliary": {"goal_judge": {"provider": "other", "model": "demo-judge:free"}}}
        self.selected = Binding("custom:cpa-fixture", "demo-judge:free", "low")
        self.stub = self.enterContext(patch.object(review_host, "_config", return_value=self.config, create=True))
        self.resolve = self.enterContext(
            patch.object(review_host, "_resolve_reasoning_config", return_value=None, create=True))
        self.owner = "owning-chat"
        self.route = {"provider": "custom:cpa-fixture", "model": "session-model",
                      "api_mode": "chat_completions", "base_url": "http://127.0.0.1:99/v1"}
        self.session = {**self.route}
        self.read_session = self.enterContext(patch.object(review_host, "_session_model_config", create=True,
            side_effect=lambda owner: self.session if owner == self.owner else None))

    def test_main_binding_uses_the_owning_chat_not_the_goal_or_profile_default(self):
        binding = review_host.main_binding(self.owner)
        self.assertEqual(("custom:cpa-fixture", "session-model", None),
                         (binding.provider, binding.model, binding.reasoning_effort))
        self.assertEqual(self.route["base_url"], binding.expected_base_url)
        self.resolve.assert_called_once_with(self.config, "session-model")
        self.assertIsNone(review_host.main_binding("unknown-chat"))
        self.assertIsNone(review_host.main_binding())

    def test_main_binding_uses_gateway_primary_route_not_a_turn_fallback(self):
        self.session.update(model="stale-top-level", gateway_runtime={**self.route, "fallback_active": True})
        self.assertEqual("session-model", review_host.main_binding(self.owner).model)

    def test_session_effort_override_wins_over_profile_effort(self):
        self.session["reasoning_config"] = {"enabled": True, "effort": "xhigh"}
        self.resolve.return_value = {"enabled": True, "effort": "low"}
        self.assertEqual("xhigh", review_host.main_binding(self.owner).reasoning_effort)
        self.resolve.assert_not_called()

    def test_main_binding_maps_disabled_reasoning_to_none_effort(self):
        self.resolve.return_value = {"enabled": False}
        self.assertEqual("none", review_host.main_binding(self.owner).reasoning_effort)

    def test_main_binding_fails_closed_for_an_unrepresentable_effort(self):
        for resolved in ({"enabled": True, "effort": "fast"}, {"enabled": True}, {"enabled": "yes", "effort": "high"},
                         "high"):
            with self.subTest(resolved=resolved):
                self.resolve.return_value = resolved
                self.assertIsNone(review_host.main_binding(self.owner))

    def test_main_binding_fails_closed_when_host_resolver_is_unavailable(self):
        self.resolve.side_effect = ImportError
        self.assertIsNone(review_host.main_binding(self.owner))

    def test_missing_or_unsupported_session_route_never_substitutes_the_profile(self):
        for field, value in (("provider", "auto"), ("base_url", None), ("api_mode", "responses"), ("model", None)):
            with self.subTest(field=field):
                self.session = {**self.route, field: value}
                self.assertIsNone(review_host.main_binding(self.owner))

    @unittest.skipUnless(importlib.util.find_spec("httpx") and importlib.util.find_spec("hermes_cli"),
                         "HTTP/Hermes host unavailable")
    def test_session_main_judge_uses_declared_responses_route(self):
        report = '{"decision":"pass","reason":"Bound session"}'
        event = {"type": "response.completed", "response": {"status": "completed", "output": [
            {"type": "message", "role": "assistant", "status": "completed",
             "content": [{"type": "output_text", "text": report}]},
        ]}}
        data = ("event: response.completed\ndata: " + json.dumps(event) + "\n\n").encode()
        with loopback(200, data, [("Content-Type", "text/event-stream")]) as (url, requests):
            self.session["gateway_runtime"] = {
                "provider": "responses-fixture", "model": "owner-model", "base_url": url,
                "api_mode": "codex_responses", "reasoning_config": {"enabled": True, "effort": "medium"},
            }
            self.config["providers"] = {"responses-fixture": {
                "base_url": url, "transport": "codex_responses", "api_key": self.loopback_credential,
            }}
            binding = review_host.main_binding(self.owner)
            self.assertIsNotNone(binding, "The owning chat’s exact Responses route must be eligible")
            messages = [{"role": "system", "content": "Judge rubric"}, {"role": "user", "content": "Fixture only"}]
            with patch("hermes_cli.config.load_config", return_value=self.config):
                self.assertEqual(report, review_host.invoke(binding, messages, 2))
                self.config["providers"]["responses-fixture"]["base_url"] = "https://changed.invalid/v1"
                with self.assertRaises(JudgeUnavailable):
                    review_host.invoke(binding, messages, 2)
            self.assertEqual(1, len(requests))
            path, payload = requests[0]
            self.assertEqual("/v1/responses", path)
            self.assertEqual("owner-model", payload["model"])
            self.assertEqual({"effort": "medium"}, payload["reasoning"])
            self.assertEqual("Judge rubric", payload["instructions"])
            self.assertEqual(messages[1:], payload["input"])
            self.assertFalse(payload["store"])
            self.assertTrue(payload["stream"])
            self.assertNotIn("tools", payload)

    def test_partial_responses_stream_never_counts_as_a_report(self):
        for kind in ("response.output_text.delta", "response.incomplete", "response.failed"):
            with self.subTest(kind=kind), self.assertRaises(JudgeNotVerified):
                frame = {"type": kind, "delta": '{"decision":"pass","reason":"partial"}'}
                review_host._responses_content(("data: " + json.dumps(frame) + "\n\n").encode())

    def test_changed_provider_endpoint_cannot_receive_session_fallback(self):
        binding = review_host.main_binding(self.owner)
        destination = SimpleNamespace(attestation=(binding.provider, binding.model, "chat_completions"),
                                      base_url="https://changed.invalid/v1", api_key=self.loopback_credential)
        with patch.object(review_host, "_bind_named", return_value=destination), patch.object(review_host, "_send") as send:
            with self.assertRaises(JudgeUnavailable):
                review_host.invoke(binding, [], 1)
            send.assert_not_called()

    def test_unverified_runtime_never_opens_transport(self):
        unverified = SimpleNamespace(attestation=("custom:other", self.selected.model, "chat_completions"))
        with patch.object(review_host, "_bind_named", return_value=unverified, create=True), \
                patch.object(review_host, "_send", create=True) as send:
            with self.assertRaises(JudgeUnavailable):
                review_host.invoke(self.selected, [], 1)
            send.assert_not_called()

    def test_named_binding_sends_exact_provider_model_effort_and_only_review_messages(self):
        destination = SimpleNamespace(attestation=(self.selected.provider, self.selected.model, "chat_completions"),
                                      base_url="http://127.0.0.1:99/v1", api_key=self.loopback_credential)
        report = '{"decision":"pass","reason":"Bound fixture"}'
        data = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": report}}]}).encode()
        messages = [{"role": "user", "content": "Small fixture"}]
        with patch.object(review_host, "_bind_named", return_value=destination, create=True) as bind, \
                patch.object(review_host, "_send", return_value=data, create=True) as send:
            self.assertEqual(report, review_host.invoke(self.selected, messages, 1))
            bind.assert_called_once_with(self.config, self.selected.provider, self.selected.model)
            endpoint, key, payload, time_left = send.call_args.args
        self.assertEqual("http://127.0.0.1:99/v1/chat/completions", endpoint)
        self.assertEqual(self.loopback_credential, key)
        self.assertEqual(self.selected.model, payload["model"])
        self.assertEqual("low", payload["reasoning_effort"])
        self.assertEqual(messages, payload["messages"])
        self.assertNotIn("tools", payload)
        self.assertGreater(time_left, 0)
        self.assertLessEqual(time_left, 1)

    def test_main_fallback_sends_resolved_effort_and_records_it_in_provenance(self):
        self.config["agent"] = {"reasoning_effort": "low",
                                "reasoning_overrides": {"session-model": "high"}}
        self.resolve.return_value = {"enabled": True, "effort": "high"}
        destination = SimpleNamespace(attestation=(self.selected.provider, "session-model",
                                                   "chat_completions"),
                                      base_url="http://127.0.0.1:99/v1", api_key=self.loopback_credential)
        report = '{"decision":"pass","reason":"Bound fixture"}'
        data = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": report}}]}).encode()
        policy = {"review": {"mode": "on_demand", "primary_alias": "a", "fallback_alias": "b"},
                  "aliases": {"a": {"enabled": False}, "b": {"enabled": False}}}
        artifact = "diff --git a/example.txt b/example.txt\n+new line\n"
        run = {"artifact": sha256(artifact.encode()).hexdigest(), "workflow": "feature", "state": "review",
               "evidence": {"checks": {"tests_pass": {"outcome": "pass"}}}}
        with patch.object(review_host, "_bind_named", return_value=destination, create=True), \
                patch.object(review_host, "_send", return_value=data, create=True) as send:
            evidence = review_judge.evaluate(policy, run, artifact, invoke=review_host.invoke,
                                            main=lambda: review_host.main_binding(self.owner))
        payload = send.call_args.args[2]
        self.assertEqual("session-model", payload["model"])
        self.assertEqual("high", payload["reasoning_effort"])
        self.assertEqual({"source": "main", "alias": None, "provider": "custom:cpa-fixture",
                          "model": "session-model", "reasoning_effort": "high"}, evidence["judge"])

    def test_malformed_success_response_is_not_a_provider_unavailability(self):
        destination = SimpleNamespace(attestation=(self.selected.provider, self.selected.model, "chat_completions"),
                                      base_url="http://127.0.0.1:99/v1", api_key=self.loopback_credential)
        with patch.object(review_host, "_bind_named", return_value=destination, create=True), \
                patch.object(review_host, "_send", return_value=b'{"choices":[]}', create=True):
            with self.assertRaises(JudgeNotVerified):
                review_host.invoke(self.selected, [], 1)

    @unittest.skipUnless(importlib.util.find_spec("httpx"), "httpx host transport unavailable")
    def test_loopback_does_not_follow_redirects_or_retry(self):
        with loopback(307, b"", (("Location", "/unintended"),)) as (endpoint, requests):
            with self.assertRaises(JudgeUnavailable):
                review_host._send(endpoint + "/chat/completions", self.loopback_credential, {"model": self.selected.model}, 10)
        self.assertEqual([("/v1/chat/completions", {"model": self.selected.model})], requests)

    @unittest.skipUnless(importlib.util.find_spec("httpx"), "httpx host transport unavailable")
    def test_loopback_rejects_oversized_success_payload(self):
        with loopback(200, b" " * 65_537) as (endpoint, requests):
            with self.assertRaisesRegex(JudgeNotVerified, "byte limit"):
                review_host._send(endpoint + "/chat/completions", self.loopback_credential, {"model": self.selected.model}, 10)
        self.assertEqual(1, len(requests))
