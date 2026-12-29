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

    def test_main_binding_reads_host_default_not_the_goal_judge(self):
        self.assertEqual(Binding("custom:cpa-fixture", "demo-contributor:free", None), review_host.main_binding())
        self.resolve.assert_called_once_with(self.config, "demo-contributor:free")
        self.config["model"]["provider"] = "auto"
        self.assertIsNone(review_host.main_binding())

    def test_main_binding_preserves_global_effort_from_host_resolver(self):
        self.config["agent"] = {"reasoning_effort": "high"}
        self.resolve.return_value = {"enabled": True, "effort": "high"}
        self.assertEqual(Binding("custom:cpa-fixture", "demo-contributor:free", "high"), review_host.main_binding())
        self.resolve.assert_called_once_with(self.config, "demo-contributor:free")

    def test_main_binding_uses_canonical_model_override_ahead_of_global(self):
        self.config["agent"] = {"reasoning_effort": "low",
                                "reasoning_overrides": {"demo-contributor:free": "xhigh"}}
        self.resolve.return_value = {"enabled": True, "effort": "xhigh"}
        self.assertEqual(Binding("custom:cpa-fixture", "demo-contributor:free", "xhigh"), review_host.main_binding())
        self.resolve.assert_called_once_with(self.config, "demo-contributor:free")

    def test_main_binding_maps_disabled_reasoning_to_none_effort(self):
        self.config["agent"] = {"reasoning_effort": "none"}
        self.resolve.return_value = {"enabled": False}
        self.assertEqual(Binding("custom:cpa-fixture", "demo-contributor:free", "none"), review_host.main_binding())

    def test_main_binding_fails_closed_for_an_unrepresentable_effort(self):
        for resolved in ({"enabled": True, "effort": "fast"}, {"enabled": True}, {"enabled": "yes", "effort": "high"},
                         "high"):
            with self.subTest(resolved=resolved):
                self.resolve.return_value = resolved
                self.assertIsNone(review_host.main_binding())

    def test_main_binding_fails_closed_when_host_resolver_is_unavailable(self):
        self.resolve.side_effect = ImportError
        self.assertIsNone(review_host.main_binding())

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
                                "reasoning_overrides": {"demo-contributor:free": "high"}}
        self.resolve.return_value = {"enabled": True, "effort": "high"}
        destination = SimpleNamespace(attestation=(self.selected.provider, "demo-contributor:free",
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
                                            main=review_host.main_binding)
        payload = send.call_args.args[2]
        self.assertEqual("demo-contributor:free", payload["model"])
        self.assertEqual("high", payload["reasoning_effort"])
        self.assertEqual({"source": "main", "alias": None, "provider": "custom:cpa-fixture",
                          "model": "demo-contributor:free", "reasoning_effort": "high"}, evidence["judge"])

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
