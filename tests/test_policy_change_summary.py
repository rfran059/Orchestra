"""Bounded policy-change summaries carried by saved-policy audit events."""
import unittest

from engine.policy import describe_changes, parse_policy


def alias(model, **extra):
    return {"provider": "custom:fixture", "model": model, **extra}


class PolicyChangeSummaryTests(unittest.TestCase):
    def test_unchanged_policy_has_no_summary(self):
        policy = parse_policy({})
        self.assertEqual({}, describe_changes(policy, parse_policy({})))

    def test_controls_added_removed_changed_aliases_and_roles_are_named_without_values(self):
        before = parse_policy({"roles": {"scout": ["beta"]}, "aliases": {"beta": alias("Beta")}})
        after = parse_policy({
            "enabled": True, "max_parallel": 5, "max_brief_bytes": 13_000,
            "roles": {"scout": ["beta", "fast"], "reviewer": ["fast"]},
            "aliases": {
                "beta": alias("Beta", intelligence=50, speed="fast", description="private note"),
                "fast": alias("Fast", description="a long private description"),
            },
        })
        changes = describe_changes(before, after)
        self.assertEqual([False, True], changes["enabled"])
        self.assertEqual([4, 5], changes["max_parallel"])
        self.assertEqual([12_000, 13_000], changes["max_brief_bytes"])
        self.assertEqual({
            "added": ["fast"], "added_total": 1,
            "removed": [], "removed_total": 0,
            "changed": [{"name": "beta", "fields": ["description", "intelligence", "speed"]}],
            "changed_total": 1,
        }, changes["aliases"])
        self.assertEqual({"scout": {"from": ["beta"], "to": ["beta", "fast"]},
                          "reviewer": {"from": [], "to": ["fast"]}}, changes["roles"])
        self.assertNotIn("private", repr(changes))
        self.assertNotIn("long", repr(changes))

    def test_reorder_only_save_records_bounded_alias_order_without_descriptions(self):
        names = [f"alias{i:02d}" for i in range(10)]
        before = parse_policy({"aliases": {name: alias(f"Model{i}", description=f"private {i}")
                                            for i, name in enumerate(names)}})
        reversed_names = list(reversed(names))
        after = parse_policy({"aliases": {name: alias(f"Model{names.index(name)}", description=f"private {names.index(name)}")
                                          for name in reversed_names}})
        changes = describe_changes(before, after)
        self.assertEqual({"alias_order"}, set(changes))
        order = changes["alias_order"]
        self.assertEqual(names[:8], order["from"])
        self.assertEqual(reversed_names[:8], order["to"])
        self.assertEqual(10, order["total"])
        self.assertNotIn("private", repr(changes))

    def test_provider_guard_changes_are_bounded_without_provider_identity(self):
        plain = parse_policy({"aliases": {"beta": alias("Beta")}})
        guarded = parse_policy({"aliases": {"beta": alias("Beta")}, "provider_guard": {
            "provider": "custom:private-provider", "check_availability": True,
            "limit_enabled": True, "limit": 2,
        }})
        expected = {"provider_guard": {
            "provider_changed": True, "check_availability": [False, True],
            "limit_enabled": [False, True], "limit": [1, 2],
        }}
        self.assertEqual(expected, describe_changes(plain, guarded))
        self.assertNotIn("private-provider", repr(describe_changes(plain, guarded)))

        same_guard = parse_policy({"aliases": {"beta": alias("Beta")}, "provider_guard": {
            "provider": "custom:private-provider", "limit_enabled": True,
        }})
        raised_limit = parse_policy({"aliases": {"beta": alias("Beta")}, "provider_guard": {
            "provider": "custom:private-provider", "limit_enabled": True, "limit": 3,
        }})
        self.assertEqual({"provider_guard": {"limit": [1, 3]}}, describe_changes(same_guard, raised_limit))

        moved = parse_policy({"aliases": {"beta": alias("Beta")}, "provider_guard": {
            "provider": "custom:other-provider", "limit_enabled": True,
        }})
        changed_provider = describe_changes(same_guard, moved)
        self.assertEqual({"provider_guard": {"provider_changed": True}}, changed_provider)
        self.assertNotIn("other-provider", repr(changed_provider))

        self.assertEqual({"provider_guard": {
            "provider_changed": True, "check_availability": [True, False],
            "limit_enabled": [True, False], "limit": [2, 1],
        }}, describe_changes(guarded, plain))

    def test_alias_changes_are_capped_but_totals_remain_exact(self):
        aliases = {f"a{i:02d}": alias(f"Model{i}") for i in range(12)}
        before = parse_policy({})
        after = parse_policy({"aliases": aliases})
        changes = describe_changes(before, after)
        self.assertEqual(8, len(changes["aliases"]["added"]))
        self.assertEqual(12, changes["aliases"]["added_total"])
        self.assertEqual([], changes["aliases"]["removed"])
        self.assertEqual(0, changes["aliases"]["removed_total"])
        self.assertEqual([], changes["aliases"]["changed"])

        old = parse_policy({"aliases": {f"b{i:02d}": alias(f"Old{i}") for i in range(14)}})
        new = parse_policy({"aliases": {f"b{i:02d}": alias(f"Old{i}", intelligence=i) for i in range(14)}})
        changed = describe_changes(old, new)
        self.assertEqual(14, changed["aliases"]["changed_total"])
        self.assertEqual(12, len(changed["aliases"]["changed"]))


if __name__ == "__main__":
    unittest.main()
