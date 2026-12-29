"""The host alias selector carries the same catalog as the policy readback."""

import importlib
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class TaskParameterTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        from engine.state import State
        self.store = State(self.path, clock=lambda: 10_000_000)
        self.policy = {
            "enabled": True,
            "aliases": {
                "fast": {"provider": "custom:fixture", "model": "Fast-Model", "vision": True,
                         "intelligence": 45, "speed": 95, "description": "Quick edits."},
                "held": {"provider": "custom:fixture", "model": "Held-Model",
                         "availability": "manual", "description": "Held route."},
                "off": {"provider": "custom:fixture", "model": "Off-Model", "enabled": False,
                        "description": "Disabled route."},
            },
        }
        self.store.save_policy(0, self.policy)

    def host(self):
        agent = types.ModuleType("agent")
        provider = types.ModuleType("agent.delegation_provider")
        provider.DelegationProvider = type("DelegationProvider", (), {})
        provider.DelegationRouteError = type("DelegationRouteError", (Exception,), {})
        agent.delegation_provider = provider
        constants = types.ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: self.fail("the supplied store must not read the host profile")
        constants.mkdir_under_hermes_home = lambda *args: self.fail("the supplied store must not create directories")
        stubs = {"agent": agent, "agent.delegation_provider": provider, "hermes_constants": constants}
        with patch.dict(sys.modules, stubs):
            sys.modules.pop("engine.host", None)
            try:
                module = importlib.import_module("engine.host")
            finally:
                sys.modules.pop("engine.host", None)
        return module.OrchestraProvider(self.store)

    def test_task_parameters_expose_only_routable_aliases_and_never_write_state(self):
        provider = self.host()
        before = self.path.read_bytes()
        parameters = provider.task_parameters({})
        self.assertEqual(before, self.path.read_bytes())
        choice = parameters["alias"]
        self.assertEqual("string", choice["type"])
        self.assertEqual(["fast"], choice["enum"])
        self.assertIn("fast · intelligence 45 · speed 95: Quick edits.", choice["description"])
        for absent in ("Held-Model", "Off-Model", "held ·", "off ·"):
            self.assertNotIn(absent, choice["description"])

        self.store.save_policy(1, {**self.policy, "enabled": False})
        disabled_before = self.path.read_bytes()
        self.assertEqual(choice, provider.task_parameters({})["alias"])
        self.assertEqual(disabled_before, self.path.read_bytes())

        self.store.save_policy(2, {**self.policy, "aliases": {
            name: {**entry, "enabled": False} for name, entry in self.policy["aliases"].items()
        }})
        no_alias_before = self.path.read_bytes()
        choice = provider.task_parameters({})["alias"]
        self.assertEqual(no_alias_before, self.path.read_bytes())
        self.assertNotIn("enum", choice)
        self.assertIn("No routable alias is listed now.", choice["description"])
        self.assertNotIn("Quick edits.", choice["description"])

    def test_task_parameters_use_legacy_numbers_in_the_description(self):
        self.store.save_policy(1, {"enabled": True, "aliases": {
            "old": {"provider": "custom:fixture", "model": "Old-Model", "intelligence": "advanced",
                    "speed": "slow", "description": "Legacy route."}}})
        parameters = self.host().task_parameters({})
        self.assertEqual(["old"], parameters["alias"]["enum"])
        self.assertIn("old · intelligence advanced · speed slow: Legacy route.",
                      parameters["alias"]["description"])
