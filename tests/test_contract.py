"""Keep the Desktop panel's client-side schema mirrors in step with the engine.

The panel rejects unknown or missing fields before it offers a save, and it
renders labels for every state and outcome. These tests make silent drift
between the two halves a test failure instead of a runtime surprise. The
shared `contract_cases.json` fixture covers the complete-form subset both sides
validate; the client is deliberately stricter than the server, which accepts
omitted optional fields and applies defaults.
"""

import json
from pathlib import Path
import re
import unittest

from engine import policy, workflow

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "desktop" / "plugin.js").read_text(encoding="utf-8")


def js_array(name):
    match = re.search(rf"(?:export )?const {name} = Object\.freeze\(\[(.*?)\]\)", SOURCE, re.S)
    if match is None:
        raise AssertionError(f"desktop/plugin.js no longer defines {name} as a frozen array")
    return tuple(re.findall(r"'([^']*)'", match.group(1)))


def js_label_keys(name):
    match = re.search(rf"const {name} = Object\.freeze\(\{{([^}}]*)\}}\)", SOURCE)
    if match is None:
        raise AssertionError(f"desktop/plugin.js no longer defines {name} as a frozen label map")
    entries = [re.fullmatch(r"\s*([a-z_]+): '[^']+'\s*", part) for part in match.group(1).split(",")]
    if not all(entries):
        raise AssertionError(f"desktop/plugin.js has an unreadable entry in {name}")
    return tuple(entry.group(1) for entry in entries)


class DesktopContractTests(unittest.TestCase):
    def test_roles_and_efforts_match_policy_engine(self):
        self.assertEqual(js_array("ROLES"), policy.ROLES)
        self.assertEqual(js_array("EFFORTS"), policy.EFFORTS)
        self.assertEqual(js_array("INTELLIGENCE_TIERS"), policy.INTELLIGENCE)
        self.assertEqual(js_array("SPEED_CLASSES"), policy.SPEED_CLASSES)

    def test_policy_and_alias_keys_match_engine(self):
        self.assertEqual(set(js_array("TOP_KEYS")), policy.POLICY_KEYS)
        match = re.search(r"const INTAKE_RATINGS = Object\.freeze\(\{([^}]*)\}\)", SOURCE)
        self.assertIsNotNone(match)
        optional_alias_keys = set(re.findall(r"([a-z_]+):", match[1]))
        self.assertEqual(set(js_array("ALIAS_KEYS")) | optional_alias_keys, policy.ALIAS_KEYS)

    def test_workflow_states_outcomes_and_actors_match_engine(self):
        self.assertEqual(set(js_array("WORKFLOW_STATES")), set(workflow.STATES))
        self.assertCountEqual(js_label_keys("OUTCOMES"), workflow.OUTCOMES)
        self.assertCountEqual(js_label_keys("CHECK_ACTORS"), workflow.ACTORS)

    def test_workflow_record_fields_match_engine(self):
        self.assertCountEqual(js_array("EVIDENCE_FIELDS"), workflow._EVIDENCE_KEYS)
        self.assertCountEqual(js_array("CHECK_FIELDS"), workflow._CELL_KEYS)
        self.assertCountEqual(js_array("APPROVAL_FIELDS"), workflow._APPROVAL_KEYS)
        self.assertCountEqual(js_array("JUDGE_FIELDS"), workflow._JUDGE_KEYS)
        self.assertCountEqual(js_label_keys("JUDGE_LABELS"), workflow.JUDGE_DECISIONS)

    def test_panel_contract_covers_every_workflow_check(self):
        match = re.search(r"const WORKFLOW_CHECKS = Object\.freeze\((\{.*?\})\)", SOURCE, re.S)
        self.assertIsNotNone(match, "Desktop workflow check contract is missing")
        self.assertEqual(json.loads(match.group(1)), {entry["id"]: entry["checks"] for entry in workflow.catalog()})
        for entry in workflow.catalog():
            self.assertTrue(entry["checks"])
            self.assertEqual(len(set(entry["checks"])), len(entry["checks"]))
            self.assertTrue(all(re.fullmatch(r"[a-z][a-z_]+", name) for name in entry["checks"]))
        self.assertEqual({"pass", "fail", "not_verified", "blocked"}, set(workflow.OUTCOMES))

    def test_manifest_identity_is_aligned(self):
        manifest = json.loads((ROOT / "dashboard" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "orchestra")
        self.assertEqual(manifest["api"], "plugin_api.py")
        self.assertEqual(manifest["tab"]["path"], "/plugins/orchestra")
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertTrue((ROOT / "skills" / "workflow" / "SKILL.md").is_file())

    def test_shared_policy_cases_match_engine(self):
        fixture = json.loads((ROOT / "tests" / "contract_cases.json").read_text(encoding="utf-8"))
        cases = fixture["policy_cases"]
        self.assertGreaterEqual(len(cases), 50)
        names = [case["name"] for case in cases]
        self.assertEqual(len(names), len(set(names)))
        for case in cases:
            with self.subTest(case=case["name"]):
                if case["valid"]:
                    parsed = policy.parse_policy(case["policy"])
                    self.assertEqual(case["policy"], parsed)
                else:
                    with self.assertRaises(policy.PolicyError):
                        policy.parse_policy(case["policy"])


if __name__ == "__main__":
    unittest.main()
