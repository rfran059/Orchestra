"""Workflow Judge settings: defaults, strict normalization and independent alias use."""
import unittest

from engine.policy import PolicyError, describe_changes, parse_policy


class ReviewPolicyTests(unittest.TestCase):
    def setUp(self):
        self.raw = {"aliases": {
            "worker": {"provider": "custom:fixture", "model": "demo-contributor:free"},
            "reserved": {"provider": "custom:fixture", "model": "demo-judge:free", "judge_only": True},
        }}

    def test_existing_policies_stay_off_without_new_fields(self):
        self.assertNotIn("review", parse_policy(self.raw))
        self.assertNotIn("judge_only", parse_policy(self.raw)["aliases"]["worker"])
        self.assertNotIn("review", parse_policy({**self.raw, "review": {}}))

    def test_worker_and_judge_only_aliases_are_both_valid_reviewer_choices(self):
        review = {"mode": "required", "primary_alias": "worker", "fallback_alias": "reserved",
                  "required_workflows": ["feature"]}
        self.assertEqual(review, parse_policy({**self.raw, "review": review})["review"])

    def test_saved_unavailable_aliases_survive_for_explicit_fallback(self):
        self.raw["aliases"]["reserved"]["enabled"] = False
        review = {"mode": "on_demand", "primary_alias": "missing", "fallback_alias": "reserved"}
        self.assertEqual({**review, "required_workflows": []}, parse_policy({**self.raw, "review": review})["review"])

    def test_review_only_save_has_a_bounded_audit_summary(self):
        before = parse_policy(self.raw)
        after = parse_policy({**self.raw, "review": {"mode": "on_demand", "primary_alias": "worker"}})
        self.assertEqual({"review": {"mode": ["off", "on_demand"], "primary_alias": [None, "worker"]}},
                         describe_changes(before, after))

    def test_invalid_review_settings_refuse_the_whole_write(self):
        for review in ({"mode": "automatic"}, {"mode": []}, {"mode": "required"},
                       {"required_workflows": ["made-up"]}, {"required_workflows": [[]]},
                       {"required_workflows": ["feature", "feature"]},
                       {"primary_alias": "worker", "fallback_alias": "worker"},
                       {"primary_alias": "https://example.test"}, {"goal_model": "worker"}, None):
            with self.subTest(review=review), self.assertRaises(PolicyError):
                parse_policy({**self.raw, "review": review})
