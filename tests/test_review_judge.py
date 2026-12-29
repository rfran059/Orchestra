"""Deterministic Workflow Judge routing and exact artifact review tests."""
from hashlib import sha256
import unittest

from engine import review_judge
from engine.policy import parse_policy
from engine.storage import Refused


class ReviewJudgeTests(unittest.TestCase):
    def setUp(self):
        self.artifact = "diff --git a/example.txt b/example.txt\n+new line\n"
        self.digest = sha256(self.artifact.encode()).hexdigest()
        self.policy = parse_policy({"aliases": {
            "worker": {"provider": "custom:free", "model": "demo-contributor:free", "reasoning_effort": "low"},
            "reviewer": {"provider": "custom:free", "model": "demo-judge:free", "judge_only": True},
        }, "review": {"mode": "on_demand", "primary_alias": "worker", "fallback_alias": "reviewer"}})
        self.run = {"artifact": self.digest, "workflow": "feature", "state": "review",
                    "evidence": {"checks": {"tests_pass": {"outcome": "pass", "actor": "host"}}}}
        self.main = review_judge.Binding("custom:free", "main:free", None)

    def test_records_actual_fallback_and_never_routes_again_after_a_negative_verdict(self):
        calls = []
        main = lambda: self.fail("Main is not needed after the fallback returns a verdict")
        def invoke(binding, messages, timeout):
            calls.append(binding)
            self.assertGreater(timeout, 0)
            self.assertIn(self.artifact.splitlines()[0], messages[1]["content"])
            self.assertIn("tests_pass", messages[1]["content"])
            if len(calls) == 1:
                raise review_judge.JudgeUnavailable()
            return '{"decision":"rework","reason":"Missing a negative check"}'
        evidence = review_judge.evaluate(self.policy, self.run, self.artifact, invoke=invoke, main=main)
        self.assertEqual([review_judge.Binding("custom:free", "demo-contributor:free", "low"),
                          review_judge.Binding("custom:free", "demo-judge:free", None)], calls)
        self.assertEqual("rework", evidence["decision"])
        self.assertEqual({"source": "fallback", "alias": "reviewer", "provider": "custom:free",
                          "model": "demo-judge:free", "reasoning_effort": None}, evidence["judge"])
        self.assertEqual(64, len(evidence["report_digest"]))

    def test_auto_uses_actual_main_only_after_unavailable_configured_routes(self):
        calls = []
        self.policy["aliases"]["worker"]["enabled"] = False
        def invoke(binding, messages, timeout):
            calls.append(binding.model)
            if binding.model != "main:free":
                raise review_judge.JudgeUnavailable()
            return '{"decision":"pass","reason":"Meets the rubric"}'
        evidence = review_judge.evaluate(self.policy, self.run, self.artifact, invoke=invoke, main=lambda: self.main)
        self.assertEqual(["demo-judge:free", "main:free"], calls)
        self.assertEqual("main", evidence["judge"]["source"])
        self.assertIsNone(evidence["judge"]["alias"])

    def test_bad_artifact_and_off_mode_do_not_send_a_request(self):
        def never(*args):
            self.fail("An invalid review must not reach a model")
        for policy, artifact in ((self.policy, "different bytes"), (self.policy, "a" * 40000),
                                 ({**self.policy, "review": {"mode": "off"}}, self.artifact)):
            with self.subTest(policy=policy.get("review", {}).get("mode")), self.assertRaises(Refused):
                review_judge.evaluate(policy, self.run, artifact, invoke=never, main=never)

    def test_invalid_result_is_not_a_pass_or_an_excuse_to_shop_for_one(self):
        calls = []
        def malformed(binding, messages, timeout):
            calls.append(binding.model)
            return '{"decision":"pass","actor":"owner"}'
        with self.assertRaisesRegex(review_judge.JudgeNotVerified, "not verified"):
            review_judge.evaluate(self.policy, self.run, self.artifact, invoke=malformed, main=lambda: self.main)
        self.assertEqual(["demo-contributor:free"], calls)

    def test_if_no_route_works_result_is_not_verified(self):
        def unavailable(*args):
            raise review_judge.JudgeUnavailable()
        with self.assertRaisesRegex(review_judge.JudgeNotVerified, "not verified"):
            review_judge.evaluate(self.policy, self.run, self.artifact, invoke=unavailable, main=lambda: None)
