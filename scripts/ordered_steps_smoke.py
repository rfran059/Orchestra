"""Verify the pinned host's ordered assignment boundary without calling a model."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


def main():
    if (os.environ.get("ORCHESTRA_HOST_SMOKE") != "1"
            or Path(os.environ.get("HERMES_HOME", "")).resolve() != Path(tempfile.gettempdir()).resolve()):
        print("Run through the isolated pinned-host verification lane.")
        return 2

    from agent import delegation_provider
    from agent.subagents import config
    from tools.delegate_task_tool import _build_dynamic_schema_overrides
    from tools.delegate_tool_tasks import _normalize_task_list

    class OrderedStepsTests(unittest.TestCase):
        def test_order_and_scope_are_preserved_without_mutating_input(self):
            tasks = [{"goal": "Repair the report", "context": "Use CSV", "steps": ["Find café", "Patch\nThen verify"]},
                     {"goal": "Review the docs", "steps": ["Read the guide"]},
                     {"goal": "Review the tests"}]
            result, error = _normalize_task_list(None, None, tasks, None, "scout", 3, max_steps=2)
            self.assertIsNone(error)
            self.assertEqual(3, len(result))
            self.assertEqual({"goal": "Repair the report\n\nComplete these steps in order:\n1. Find café\n2. Patch\n   Then verify",
                              "context": "Use CSV"}, result[0])
            self.assertEqual("Review the docs\n\nComplete these steps in order:\n1. Read the guide", result[1]["goal"])
            self.assertEqual(tasks[2], result[2])
            self.assertEqual(["Find café", "Patch\nThen verify"], tasks[0]["steps"])

        def test_invalid_steps_get_no_partial_batch(self):
            for steps in (None, [], "test", [True], [" \r\n "], ["a", "b", "c"], ["é" * 513], ["\ud800"]):
                with self.subTest(steps=repr(steps)):
                    result, error = _normalize_task_list(None, None, [
                        {"goal": "Review the baseline"}, {"goal": "Repair the report", "steps": steps},
                    ], None, "scout", 3, max_steps=2)
                    self.assertIsNone(result)
                    self.assertIn("Task 1", error)
                    self.assertIn("steps", error)

        def test_default_disabled_and_legacy_goal_unchanged(self):
            result, error = _normalize_task_list("Fix it", "fixture", None, None, "scout", 1)
            self.assertIsNone(error)
            self.assertEqual([{"goal": "Fix it", "context": "fixture", "role": "scout"}], result)

        def test_disabled_preserves_the_backend_field_and_payload(self):
            from agent import delegation_registry
            from agent.subagents.routes import _declared_parameters, _route_one

            class FixtureProvider(delegation_provider.DelegationProvider):
                name = "fixture-legacy-steps"

                def task_parameters(self, config):
                    return {"steps": {"type": "integer", "enum": [2, 4]}}

                def route_task(self, task, config):
                    seen.append(task)
                    return {"model": "fixture/model"}

            seen = []
            provider = FixtureProvider()
            saved = delegation_registry.snapshot_registration(provider.name)
            delegation_registry.register_provider(provider)
            self.addCleanup(delegation_registry.restore_registration, provider.name, provider, saved)
            cfg = {"backend": provider.name, "max_steps_per_task": 0}
            task = {"goal": "Fix the report", "steps": 2}
            with patch.object(config, "_load_config", return_value=cfg):
                schema = _build_dynamic_schema_overrides()["parameters"]["properties"]["tasks"]["items"]["properties"]
            self.assertEqual({"type": "integer", "enum": [2, 4]}, schema["steps"])
            tasks, error = _normalize_task_list(None, None, [task], None, "scout", 1)
            self.assertIsNone(error)
            self.assertEqual([task], tasks)
            _route_one(provider, _declared_parameters(provider, cfg), 0, tasks[0], cfg)
            self.assertEqual([{"goal": "Fix the report", "context": None, "index": 0, "steps": 2}], seen)

        def test_schema_only_exposes_the_configured_host_owned_limit(self):
            for setting, expected in ((None, None), (0, None), (True, None), (13, None), (3, 3)):
                with (self.subTest(setting=setting), patch.object(config, "_load_config", return_value={"max_steps_per_task": setting})):
                    schema = _build_dynamic_schema_overrides()["parameters"]["properties"]["tasks"]["items"]["properties"]
                    if expected is None:
                        self.assertNotIn("steps", schema)
                    else:
                        self.assertEqual(expected, schema["steps"]["maxItems"])
                        self.assertEqual(1, schema["steps"]["minItems"])

        def test_schema_explains_the_utf8_entry_limit(self):
            with patch.object(config, "_load_config", return_value={"max_steps_per_task": 2}):
                schema = _build_dynamic_schema_overrides()["parameters"]["properties"]["tasks"]["items"]["properties"]
            items = schema["steps"]["items"]
            self.assertIn("1024 UTF-8 bytes", items.get("description", ""))
            self.assertEqual(1, items["minLength"])
            self.assertEqual(1024, items["maxLength"])

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(OrderedStepsTests)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
