"""Alias descriptions, numeric ratings, and main-model alias selection."""

from pathlib import Path
import tempfile
import unittest

from engine.policy import PolicyError, alias_catalog, parse_policy
from engine.state import Brief, Conflict, MODEL_CHOICE, Refused, State


class AliasCatalogPolicyTests(unittest.TestCase):
    def test_numeric_ratings_and_descriptions_normalize(self):
        policy = parse_policy({"enabled": True, "aliases": {
            "wise": {"provider": "custom:fixture", "model": "wise-model",
                     "description": "  Deep review of tricky changes.  ", "intelligence": 92, "speed": 35},
            "fast": {"provider": "custom:fixture", "model": "fast-model",
                     "description": "Quick edits and searches.", "intelligence": 45, "speed": 95},
        }})
        self.assertEqual("Deep review of tricky changes.", policy["aliases"]["wise"]["description"])
        self.assertEqual(92, policy["aliases"]["wise"]["intelligence"])
        self.assertEqual(35, policy["aliases"]["wise"]["speed"])
        self.assertEqual([
            "wise · intelligence 92 · speed 35: Deep review of tricky changes.",
            "fast · intelligence 45 · speed 95: Quick edits and searches.",
        ], alias_catalog(policy))
        legacy = parse_policy({"enabled": True, "aliases": {"old": {
            "provider": "custom:fixture", "model": "old-model", "intelligence": "advanced", "speed": "slow"}}})
        self.assertEqual(["old · intelligence advanced · speed slow: No description."], alias_catalog(legacy))

    def test_iq_and_speed_are_whole_numbers_from_zero_to_999(self):
        accepted = parse_policy({"aliases": {"one": {
            "provider": "custom:fixture", "model": "one-model", "intelligence": 0, "speed": 999}}})
        self.assertEqual(999, accepted["aliases"]["one"]["speed"])
        for field in ("intelligence", "speed"):
            for bad in (-1, 1000, True, False, 1.0, "1", "best", [], None):
                with self.subTest(field=field, bad=bad), self.assertRaises(PolicyError):
                    parse_policy({"aliases": {"one": {
                        "provider": "custom:fixture", "model": "one-model", field: bad}}})

    def test_descriptions_are_bounded_text(self):
        for bad in ("x" * 401, "bad\x00text", "bad\ud800", 7):
            with self.subTest(bad=repr(bad)[:24]), self.assertRaises(PolicyError):
                parse_policy({"aliases": {"one": {
                    "provider": "custom:fixture", "model": "one-model", "description": bad}}})
        self.assertEqual("", parse_policy({"aliases": {"one": {
            "provider": "custom:fixture", "model": "one-model", "description": "   "}}})["aliases"]["one"]["description"])

    def test_catalog_lists_only_enabled_configured_aliases(self):
        policy = parse_policy({"enabled": True, "aliases": {
            "held": {"provider": "custom:fixture", "model": "held-model", "availability": "manual", "description": "Held."},
            "off": {"provider": "custom:fixture", "model": "off-model", "enabled": False, "description": "Off."},
            "ready": {"provider": "custom:fixture", "model": "ready-model", "description": "  Ready\n  now.  ",
                      "intelligence": 70, "speed": 80},
        }})
        self.assertEqual(["ready · intelligence 70 · speed 80: Ready now."], alias_catalog(policy))
        self.assertEqual([], alias_catalog({**policy, "enabled": False}))


class MainModelAliasChoiceTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.state = State(self.path, clock=lambda: 100_000)

    def policy(self):
        return {"enabled": True, "aliases": {
            "fast": {"provider": "custom:fixture", "model": "Fast-Model", "description": "Quick edits.",
                     "intelligence": 45, "speed": 95},
            "deep": {"provider": "custom:fixture", "model": "Deep-Model", "description": "Careful review.",
                     "intelligence": 92, "speed": 35},
        }, "roles": {}}

    def lookup(self, selector):
        return {"status": "named", "selector": selector} if selector == "custom:fixture" else None

    def test_direct_alias_admission_needs_no_role_chain(self):
        self.state.save_policy(0, self.policy())
        selected = self.state.admit({"goal": "Review the change", "alias": "deep", "vision_required": False})
        self.assertEqual(("custom:fixture", "Deep-Model", "deep"),
                         (selected["provider"], selected["model"], selected["alias"]))
        event = self.state.overview()["events"][0]
        self.assertEqual("route_admitted", event["kind"])
        self.assertEqual({"role": MODEL_CHOICE, "alias": "deep", "revision": 1, "reason": "configured",
                          "skipped": []}, event["detail"])
        events, next_before = self.state.route_activity(role=MODEL_CHOICE)
        self.assertIsNone(next_before)
        self.assertEqual([({"role": MODEL_CHOICE, "alias": "deep", "revision": 1, "reason": "configured",
                           "skipped": []})], [row["detail"] for row in events])

    def test_direct_alias_refuses_unknown_and_does_not_fall_back(self):
        self.state.save_policy(0, self.policy())
        with self.assertRaises(Refused) as caught:
            self.state.admit({"goal": "Review the change", "alias": "ghost"})
        self.assertIn("no_eligible_route", str(caught.exception))
        self.assertIn("ghost", str(caught.exception))
        self.assertEqual(0, sum(row["used"] for row in self.state.overview()["active"]))
        # A legacy role task keeps its old chain semantics when a role is named.
        with self.assertRaises(Refused) as legacy:
            self.state.admit({"goal": "Review the change", "agent_role": "scout"})
        self.assertIn("no_eligible_route", str(legacy.exception))

    def test_direct_alias_respects_enabled_and_availability(self):
        policy = self.policy()
        policy["aliases"]["deep"]["availability"] = "manual"
        self.state.save_policy(0, policy)
        with self.assertRaises(Refused) as held:
            self.state.admit({"goal": "Review the change", "alias": "deep"})
        self.assertIn("inactive", str(held.exception))
        policy["aliases"]["deep"]["availability"] = "configured"
        policy["aliases"]["deep"]["enabled"] = False
        self.state.save_policy(1, policy)
        with self.assertRaises(Refused) as off:
            self.state.admit({"goal": "Review the change", "alias": "deep"})
        self.assertIn("inactive", str(off.exception))

    def test_judge_only_alias_never_enters_worker_catalog_or_admission(self):
        policy = self.policy()
        policy["aliases"]["deep"]["judge_only"] = True
        policy["roles"]["scout"] = ["deep"]
        revision, saved = self.state.save_policy(0, policy)
        self.assertTrue(saved["aliases"]["deep"]["enabled"])
        self.assertTrue(self.state.get_policy()[1]["aliases"]["deep"]["judge_only"])
        self.assertEqual(["fast · intelligence 45 · speed 95: Quick edits."], alias_catalog(saved))
        pin = {"revision": revision, "provider": "custom:fixture", "model": "Deep-Model",
               "reasoning_effort": None}
        for route in ({"alias": "deep"}, {"agent_role": "scout"},
                      {"agent_role": "scout", "alias": "deep", "route_pin": pin}):
            with self.subTest(route=route), self.assertRaisesRegex(Refused, "judge_only"):
                self.state.admit({"goal": "Review the change", **route})
        self.assertEqual(0, sum(row["used"] for row in self.state.overview()["active"]))
        policy["aliases"]["deep"]["judge_only"] = False
        self.state.save_policy(revision, policy)
        self.assertEqual("deep", self.state.admit({"goal": "Review the change", "alias": "deep"})["alias"])

    def test_judge_only_requires_a_boolean(self):
        policy = self.policy()
        for invalid in (None, 0, 1, "true"):
            with self.subTest(value=invalid), self.assertRaisesRegex(PolicyError, "judge_only.*boolean"):
                policy["aliases"]["deep"]["judge_only"] = invalid
                parse_policy(policy)

    def test_direct_alias_rejects_malformed_or_credential_shaped_names(self):
        self.state.save_policy(0, self.policy())
        for alias in ("Ghost", "ghost\nx", "ghost x", "https://example.test/x", "sk-abcdefghijkl"):
            with self.subTest(alias=alias):
                with self.assertRaises(PolicyError):
                    self.state.admit({"goal": "Review the change", "alias": alias})
                with self.assertRaises(PolicyError):
                    self.state.preview_route(Brief.parse_scenario({"brief_bytes": 512, "alias": alias}))
        self.assertEqual(1, self.state.overview()["revision"])
        self.assertEqual([], [row for row in self.state.overview()["events"] if row["kind"].startswith("route_")])

    def test_alias_order_survives_save_readback_and_reorder_only_save(self):
        reordered = self.policy()
        reordered["aliases"] = {"deep": reordered["aliases"]["deep"], "fast": reordered["aliases"]["fast"]}
        revision, saved = self.state.save_policy(0, reordered)
        self.assertEqual(1, revision)
        self.assertEqual(["deep", "fast"], list(saved["aliases"]))
        current, stored = self.state.get_policy()
        self.assertEqual(["deep", "fast"], list(stored["aliases"]))
        second, changed = self.state.save_policy(current, self.policy())
        self.assertEqual(2, second)
        self.assertEqual(["fast", "deep"], list(changed["aliases"]))
        self.assertEqual(["fast", "deep"], list(self.state.get_policy()[1]["aliases"]))
        unchanged, same = self.state.save_policy(2, self.policy())
        self.assertEqual((2, 2), (unchanged, self.state.get_policy()[0]))
        self.assertEqual(["fast", "deep"], list(same["aliases"]))

    def test_bound_start_with_direct_alias_records_model_choice(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        self.state.save_policy(0, self.policy(), identify=self.lookup)
        proposal = self.state.propose_bound_start({"goal": "Review it", "alias": "deep"}, identify=self.lookup)
        self.assertEqual((MODEL_CHOICE, "deep", "custom:fixture", "Deep-Model"),
                         (proposal.role, proposal.alias, proposal.selector, proposal.model))
        receipt = self.state.commit_bound_start(proposal, "a" * 32, ("custom:fixture", "Deep-Model", "chat_completions"))
        self.assertTrue(receipt.newly_recorded)
        admitted = self.state.route_activity(role=MODEL_CHOICE)[0]
        self.assertEqual(("deep", "bound_start", MODEL_CHOICE),
                         (admitted[0]["detail"]["alias"], admitted[0]["detail"]["reason"], admitted[0]["detail"]["role"]))

    def test_bound_start_direct_alias_refuses_after_alias_removed(self):
        self.state.upgrade_admission_storage()
        self.state.upgrade_bound_start_storage()
        revision, policy = self.state.save_policy(0, self.policy(), identify=self.lookup)
        proposal = self.state.propose_bound_start({"goal": "Review it", "alias": "deep"}, identify=self.lookup)
        policy["aliases"].pop("deep")
        self.state.save_policy(revision, policy, identify=self.lookup)
        with self.assertRaises(Conflict):
            self.state.commit_bound_start(proposal, "b" * 32, ("custom:fixture", "Deep-Model", "chat_completions"))
