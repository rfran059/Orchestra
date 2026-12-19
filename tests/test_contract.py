"""Keep the Desktop panel's client-side schema mirrors in step with the engine.

The panel rejects unknown or missing fields before it offers a save, and it
renders labels for every state and outcome. These tests make silent drift
between the two halves a test failure instead of a runtime surprise.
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


class DesktopContractTests(unittest.TestCase):
    def test_roles_and_efforts_match_policy_engine(self):
        self.assertEqual(js_array("ROLES"), policy.ROLES)
        self.assertEqual(js_array("EFFORTS"), policy.EFFORTS)

    def test_policy_and_alias_keys_match_engine(self):
        self.assertEqual(set(js_array("TOP_KEYS")), policy.POLICY_KEYS)
        self.assertEqual(set(js_array("ALIAS_KEYS")), policy.ALIAS_KEYS)

    def test_workflow_states_and_outcomes_match_engine(self):
        self.assertEqual(set(js_array("WORKFLOW_STATES")), set(workflow.STATES))
        self.assertEqual(set(js_array("OUTCOMES")), set(workflow.OUTCOMES))

    def test_panel_contract_covers_every_workflow_check(self):
        self.assertEqual([entry["id"] for entry in workflow.catalog()],
                         ["investigate", "feature", "bugfix", "refactor", "ship"])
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


if __name__ == "__main__":
    unittest.main()
