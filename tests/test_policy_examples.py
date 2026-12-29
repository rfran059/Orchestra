"""Bundled policy examples load through the same strict parser as stored policies."""

import json
from pathlib import Path
import unittest

from engine.policy import parse_policy

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class PolicyExampleTests(unittest.TestCase):
    def test_all_policy_examples_parse_and_are_explicitly_disabled(self):
        paths = sorted(EXAMPLES.glob("policy-*.json"))
        for path in [EXAMPLES / "policy.json", *paths]:
            with self.subTest(example=path.name):
                raw = json.loads(path.read_text(encoding="utf-8"))
                policy = parse_policy(raw)
                self.assertIs(raw.get("enabled"), False)
                self.assertIs(policy["enabled"], False)

    def test_examples_demonstrate_the_documented_route_shapes(self):
        cases = {
            "policy-single-route.json": {"primary": ("configured", True)},
            "policy-ordered-fallback.json": {
                "primary": ("configured", True),
                "fallback": ("manual", False),
            },
        }
        for filename, expected_aliases in cases.items():
            with self.subTest(example=filename):
                path = EXAMPLES / filename
                self.assertTrue(path.is_file(), f"Missing policy example: {filename}")
                raw = json.loads(path.read_text(encoding="utf-8"))
                policy = parse_policy(raw)
                self.assertEqual(raw, policy, "Desktop requires a complete normalized policy")
                self.assertEqual({"scout": list(expected_aliases)}, policy["roles"])
                self.assertEqual(set(expected_aliases), set(policy["aliases"]))
                for name, (availability, enabled) in expected_aliases.items():
                    alias = policy["aliases"][name]
                    self.assertEqual(availability, alias["availability"])
                    self.assertIs(alias["enabled"], enabled)
                    self.assertTrue(alias["provider"].startswith("example-"))
                    self.assertTrue(alias["model"].startswith("example-"))
