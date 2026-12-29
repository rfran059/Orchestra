"""Synthetic migration tests.

Every fixture here is fabricated; no live profile or config file is read. The cases cover
nested and flattened legacy inputs, the always-disabled draft, alias/role whitelists, manual
versus configured availability, bounded context/limit/window/effort values, ignored legacy
free caps and paid metadata, canary secrets/URLs/auth/state, and CLI JSON/YAML error paths.
"""

from contextlib import redirect_stderr, redirect_stdout
import copy
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "migrate_orchestrate.py"
sys.path.insert(0, str(ROOT / "scripts"))

import migrate_orchestrate as migrate_module  # noqa: E402
from engine.policy import PolicyError, parse_policy  # noqa: E402
from engine.state import State  # noqa: E402

# Composed at runtime so secret scanners scan tests rather than fixture literals.
FIXTURE_KEY = "CANARY" + "_KEY"
FIXTURE_API = "CANARY" + "_API"
FIXTURE_ALIAS_KEY = "CANARY" + "_ALIAS_KEY"
FIXTURE_FALLBACK = "CANARY" + "_FALLBACK"
FIXTURE_GOOGLE_SHAPE = "AI" + "za" + "z" * 35


def alias_keys():
    return {
        "provider", "model", "vision", "context_tokens", "reasoning_effort",
        "enabled", "availability", "request_limit", "window_seconds",
    }


def yaml_loader_available():
    """Probe optional YAML loaders without raising when a parent package is absent."""
    for name in ("yaml", "ruamel.yaml"):
        try:
            if importlib.util.find_spec(name) is not None:
                return True
        except (ImportError, ModuleNotFoundError, ValueError):
            continue
    return False


def _module_available(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def pyyaml_available():
    return _module_available("yaml")


def ruamel_available():
    # Import the submodule instead of find_spec("ruamel.yaml"): probing that spec
    # after importing the parent package leaves this ruamel release in a state where
    # a later pure safe load raises ParserError.
    if "ruamel.yaml" in sys.modules:
        return sys.modules["ruamel.yaml"] is not None
    try:
        importlib.import_module("ruamel.yaml")
        return True
    except Exception:
        return False


def load_yaml_via(backend, text):
    """Force one loader without relying on which package happens to be installed."""
    if backend == "ruamel":
        with mock.patch.dict(sys.modules, {"yaml": None}):
            return migrate_module._load_yaml(text)
    return migrate_module._load_yaml(text)


def legacy_role_fallback_fixture():
    return {
        "aliases": [
            {"name": "primary", "provider": "p", "model": "m/primary"},
            {"name": "offline", "provider": "p", "model": "m/offline"},
        ],
        "role_default_aliases": {"scout": "primary"},
        "offline_role_aliases": {"scout": "offline"},
    }


def nested_legacy():
    return {
        "model": {"default": "CANARY_MODEL_SECRET", "provider": "commandcode"},
        "delegation": {
            "backend": "orchestrate",
            "max_concurrent_children": 9,
            "backends": {
                "orchestrate": {
                    "max_parallel_subagents": 6,
                    "max_brief_bytes": 24000,
                    "local_context_window": 131072,
                    "free_tier_request_cap": 250,
                    "basalt_health_url": "http://127.0.0.1:9/v1/models?CANARY_URL",
                    "telemetry": {"loop_guard_enabled": True},
                    "edit_tools": ["patch"],
                    "enabled_by_default": True,
                    "tiers": [
                        {
                            "name": "local",
                            "provider": "custom:basalt",
                            "model": "tiny-local",
                            "base_url": "http://127.0.0.1:9/v1?CANARY_URL",
                            "api_key": FIXTURE_KEY,
                            "health_url": "http://127.0.0.1:9/v1/models?CANARY_URL",
                            "context_length": 65536,
                            "supports_vision": True,
                            "fallback_providers": [],
                        },
                        {
                            "name": "flint",
                            "provider": "commandcode",
                            "model": "acme/flint:free",
                            "context_length": 262144,
                            "supports_vision": False,
                        },
                        {
                            "name": "beam",
                            "provider": "commandcode",
                            "model": "acme/beam:free",
                            "context_length": 1000000,
                            "supports_vision": False,
                        },
                        {
                            "name": "deepseek",
                            "provider": "commandcode",
                            "model": "acme/deep",
                            "context_length": 2000000,
                            "supports_vision": True,
                            "reasoning_effort": "high",
                            "channels": 2,
                            "max_inflight": 3,
                        },
                    ],
                    "role_default_tiers": {
                        "scout": "local",
                        "coder": "flint",
                        "thinker": "beam",
                        "specialist": "deepseek",
                        "reviewer": "deepseek",
                        "worker": "local",
                    },
                    "offline_role_tiers": {"scout": "beam", "worker": "flint"},
                }
            },
        },
    }


class MigrationTests(unittest.TestCase):
    def test_nested_active_backend_maps_policy_without_secrets(self):
        legacy = nested_legacy()
        before = copy.deepcopy(legacy)

        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings)

        self.assertEqual(before, legacy)
        self.assertEqual({"enabled", "max_parallel", "max_brief_bytes", "aliases", "roles"}, set(policy))
        self.assertFalse(policy["enabled"])
        self.assertEqual(6, policy["max_parallel"])
        self.assertEqual(24000, policy["max_brief_bytes"])
        self.assertEqual(["local", "flint", "beam", "deepseek"], list(policy["aliases"]))

        local = policy["aliases"]["local"]
        self.assertEqual(
            {
                "provider": "custom:basalt", "model": "tiny-local", "vision": True,
                "context_tokens": 65536, "reasoning_effort": None, "enabled": False,
                "availability": "manual", "request_limit": 0, "window_seconds": 86400,
            },
            local,
        )
        self.assertEqual("manual", local["availability"])
        self.assertFalse(local["enabled"])

        for name in ("flint", "beam"):
            entry = policy["aliases"][name]
            self.assertEqual("configured", entry["availability"])
            self.assertTrue(entry["enabled"])
            self.assertEqual(0, entry["request_limit"])
            self.assertEqual(86400, entry["window_seconds"])
            self.assertFalse(entry["vision"])

        deepseek = policy["aliases"]["deepseek"]
        self.assertEqual("high", deepseek["reasoning_effort"])
        self.assertTrue(deepseek["vision"])
        self.assertEqual("configured", deepseek["availability"])
        self.assertTrue(deepseek["enabled"])
        self.assertEqual(0, deepseek["request_limit"])
        for entry in policy["aliases"].values():
            self.assertEqual(alias_keys(), set(entry))
            self.assertNotIn("max_inflight", entry)

        self.assertEqual({
            "scout": ["local", "beam"],
            "coder": ["flint"],
            "thinker": ["beam"],
            "specialist": ["deepseek"],
            "reviewer": ["deepseek"],
        }, policy["roles"])
        self.assertNotIn("worker", policy["roles"])

        self.assertEqual(policy, parse_policy(policy))
        for marker in (
            "telemetry", "edit_tools", "channels", "inflight", "worker", "manual",
            "free_tier_request_cap", "calendar",
        ):
            self.assertIn(marker, warning_text.lower())
        for canary in ("CANARY_MODEL_SECRET", "CANARY_KEY", "CANARY_URL"):
            self.assertNotIn(canary, warning_text)
            self.assertNotIn(canary, json.dumps(policy))

    def test_flattened_new_alias_shape_and_caps(self):
        legacy = {
            "aliases": [
                {
                    "name": "qwen4",
                    "provider": "custom:basalt",
                    "model": "qwen-local",
                    "category": "local",
                    "billing": "free",
                    "channels": 4,
                    "base_url": "http://127.0.0.1:8081/v1?CANARY_URL",
                    "api_key": FIXTURE_KEY,
                    "context_length": 262144,
                    "supports_vision": True,
                    "fallback_providers": [],
                },
                {
                    "name": "flint",
                    "provider": "commandcode",
                    "model": "acme/flint:free",
                    "request_cap": {"limit": 7, "window": "week"},
                    "billing": "request_cap",
                    "context_length": 262144,
                    "supports_vision": False,
                },
                {
                    "name": "beam",
                    "provider": "commandcode",
                    "model": "acme/beam:free",
                    "billing": "free",
                    "context_length": 1000000,
                    "supports_vision": False,
                },
                {
                    "name": "deepseek",
                    "provider": "commandcode",
                    "model": "acme/deep",
                    "billing": "metered",
                    "allowance_unit": "usd",
                    "monthly_allowance": 100,
                    "context_length": 1000000,
                    "supports_vision": True,
                    "reasoning_effort": "ultra",
                },
            ],
            "role_default_aliases": {
                "scout": "qwen4", "coder": "qwen4", "thinker": "beam",
                "specialist": "deepseek", "reviewer": "deepseek",
            },
            "offline_role_aliases": {
                "scout": "flint", "coder": "flint", "thinker": "beam",
                "specialist": "beam", "reviewer": "beam", "worker": "flint",
            },
            "free_alias_monthly_cap": {"flint": 1000, "beam": 100},
            "free_alias_cap_period": {"beam": "month"},
            "max_parallel_subagents": 16,
            "local_offline_alias": "flint",
            "default_alias": "qwen4",
            "disabled_aliases": ["deepseek"],
            "qwen4_channels": 4,
        }
        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings).lower()

        self.assertEqual(12, policy["max_parallel"])
        self.assertEqual("manual", policy["aliases"]["qwen4"]["availability"])
        self.assertFalse(policy["aliases"]["qwen4"]["enabled"])
        self.assertEqual(262144, policy["aliases"]["qwen4"]["context_tokens"])
        self.assertEqual(0, policy["aliases"]["flint"]["request_limit"])
        self.assertEqual(86400, policy["aliases"]["flint"]["window_seconds"])
        self.assertEqual(0, policy["aliases"]["beam"]["request_limit"])
        self.assertEqual(86400, policy["aliases"]["beam"]["window_seconds"])
        self.assertFalse(policy["aliases"]["deepseek"]["enabled"])
        self.assertEqual("configured", policy["aliases"]["deepseek"]["availability"])
        self.assertEqual("ultra", policy["aliases"]["deepseek"]["reasoning_effort"])
        self.assertEqual({
            "scout": ["qwen4", "flint"],
            "coder": ["qwen4", "flint"],
            "thinker": ["beam"],
            "specialist": ["deepseek", "beam"],
            "reviewer": ["deepseek", "beam"],
        }, policy["roles"])
        self.assertNotIn("worker", policy["roles"])
        self.assertEqual(policy, parse_policy(policy))
        for marker in (
            "channel", "inflight", "worker", "default_alias",
            "request_cap", "free_alias_monthly_cap", "calendar", "billing",
            "allowance", "paid limits",
        ):
            self.assertIn(marker, warning_text)
        for entry in policy["aliases"].values():
            self.assertNotIn("max_inflight", entry)
        self.assertNotIn("CANARY", json.dumps(policy) + "\n".join(warnings))

    def test_roles_and_alias_boundaries_drop_unknowns_and_warn(self):
        legacy = {
            "tiers": [
                {"name": "alpha", "provider": "p", "model": "m/a"},
                {"name": "beta", "provider": "p", "model": "m/b"},
                {"name": "gamma", "provider": "p", "model": "m/c"},
                {"name": "delta", "provider": "p", "model": "m/d"},
                {"name": "epsilon", "provider": "p", "model": "m/e"},
                {"name": "dup-one", "provider": "p", "model": "m/dup"},
                {"name": "dup-two", "provider": "p", "model": "m/dup"},
                {"name": "BadName", "provider": "p", "model": "m/bad"},
                {"name": "1bad", "provider": "p", "model": "m/bad2"},
                {"name": "urlalias", "provider": "https://example.com/CANARY_URL", "model": "m/x"},
                {"name": "urlmodel", "provider": "p", "model": "https://example.com/CANARY_URL"},
            ],
            "role_chain": {
                "scout": ["missing", "alpha", "alpha", "beta", "gamma", "delta", "epsilon"],
                "coder": ["missing"],
                "thinker": "beta",
                "worker": ["alpha"],
            },
        }
        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings).lower()

        self.assertEqual(["alpha", "beta", "gamma", "delta", "epsilon", "dup-one"], list(policy["aliases"]))
        self.assertEqual(["alpha", "beta", "gamma", "delta"], policy["roles"]["scout"])
        self.assertEqual(["beta"], policy["roles"]["thinker"])
        self.assertNotIn("coder", policy["roles"])
        self.assertNotIn("worker", policy["roles"])
        self.assertIn("truncated", warning_text)
        self.assertIn("duplicate", warning_text)
        self.assertIn("worker", warning_text)
        self.assertNotIn("CANARY_URL", warning_text)
        self.assertEqual(policy, parse_policy(policy))

    def test_numeric_clamps_defaults_and_manual_route(self):
        legacy = {
            "max_parallel": 0,
            "max_brief_bytes": 10,
            "aliases": [
                {
                    "name": "tiny", "provider": "p", "model": "m/tiny",
                    "context_tokens": 10, "request_limit": -5, "window_seconds": 1,
                    "reasoning_effort": "minimal", "availability": "manual", "enabled": True,
                },
                {
                    "name": "huge", "provider": "p", "model": "m/huge",
                    "context_tokens": 9999999, "request_limit": 9999999,
                    "window_seconds": 999999999, "reasoning_effort": "none",
                },
                {
                    "name": "defaulted", "provider": "p", "model": "m/default",
                    "reasoning_effort": "hgih",
                },
                {
                    "name": "blank", "provider": "p", "model": "m/blank",
                    "context_length": "4096", "window_seconds": "60",
                },
                {
                    "name": "marked", "provider": "custom:basalt", "model": "m/marked",
                    "availability": "configured", "enabled": True,
                },
            ],
        }
        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings).lower()

        self.assertEqual(1, policy["max_parallel"])
        self.assertEqual(1024, policy["max_brief_bytes"])
        tiny = policy["aliases"]["tiny"]
        self.assertEqual(1024, tiny["context_tokens"])
        self.assertEqual(0, tiny["request_limit"])
        self.assertEqual(60, tiny["window_seconds"])
        self.assertEqual("minimal", tiny["reasoning_effort"])
        self.assertEqual("manual", tiny["availability"])
        self.assertFalse(tiny["enabled"])

        huge = policy["aliases"]["huge"]
        self.assertEqual(9999999, huge["context_tokens"])
        self.assertEqual(1000000, huge["request_limit"])
        self.assertEqual(2678400, huge["window_seconds"])
        self.assertEqual("none", huge["reasoning_effort"])
        self.assertTrue(huge["enabled"])

        defaulted = policy["aliases"]["defaulted"]
        self.assertEqual(32768, defaulted["context_tokens"])
        self.assertEqual(0, defaulted["request_limit"])
        self.assertEqual(86400, defaulted["window_seconds"])
        self.assertIsNone(defaulted["reasoning_effort"])
        self.assertEqual(4096, policy["aliases"]["blank"]["context_tokens"])
        self.assertEqual(60, policy["aliases"]["blank"]["window_seconds"])
        marked = policy["aliases"]["marked"]
        self.assertEqual("configured", marked["availability"])
        self.assertTrue(marked["enabled"])
        self.assertEqual(policy, parse_policy(policy))
        for marker in ("clamped", "manual", "reasoning_effort"):
            self.assertIn(marker, warning_text)

        upper, _ = migrate_module.migrate({"max_brief_bytes": 999999, "aliases": []})
        self.assertEqual(64000, upper["max_brief_bytes"])

    def test_secret_url_auth_state_and_optional_checks_never_copied(self):
        legacy = {
            "max_parallel_subagents": 4,
            "api_key": FIXTURE_API,
            "base_url": "https://example.com/CANARY_URL",
            "authorization": "Bearer CANARY_AUTH",
            "state": {"last": "CANARY_STATE"},
            "checks": [{"name": "CANARY_CHECK"}],
            "enabled": True,
            "enabled_by_default": True,
            "tiers": [{
                "name": "safe", "provider": "p", "model": "m/safe",
                "api_key": FIXTURE_ALIAS_KEY, "base_url": "https://example.com/CANARY_URL",
                "health_url": "https://example.com/CANARY_URL/health",
                "headers": {"Authorization": "Bearer CANARY_HEADER"},
                "state": "CANARY_STATE",
                "fallback_providers": [{"provider": "q", "api_key": FIXTURE_FALLBACK}],
            }],
        }
        policy, warnings = migrate_module.migrate(legacy)
        combined = json.dumps(policy) + "\n".join(warnings)
        self.assertEqual({"enabled", "max_parallel", "max_brief_bytes", "aliases", "roles"}, set(policy))
        self.assertEqual({"provider", "model", "vision", "context_tokens", "reasoning_effort",
                          "enabled", "availability", "request_limit", "window_seconds"},
                         set(policy["aliases"]["safe"]))
        self.assertFalse(policy["enabled"])
        self.assertNotIn("checks", policy)
        self.assertNotIn("max_inflight", combined)
        for marker in ("CANARY", "http://", "https://", "Bearer "):
            self.assertNotIn(marker, combined)
        warning_text = "\n".join(warnings).lower()
        for marker in ("checks", "enabled_by_default", "api_key", "fallback_providers"):
            self.assertIn(marker, warning_text)
        self.assertEqual(policy, parse_policy(policy))

    def test_at_most_48_aliases_migrate(self):
        tiers = [
            {"name": f"a{i:02d}", "provider": "p", "model": f"m/model-{i}"}
            for i in range(50)
        ]
        policy, warnings = migrate_module.migrate({"tiers": tiers})
        self.assertEqual(48, len(policy["aliases"]))
        self.assertIn("48", "\n".join(warnings))
        self.assertEqual(policy, parse_policy(policy))

    def test_recursive_input_is_refused_not_hung(self):
        cycle = {"aliases": []}
        cycle["aliases"].append(cycle)
        with self.assertRaises(migrate_module.InputError):
            migrate_module.migrate(cycle)
        self.assertEqual({"aliases"}, migrate_module._all_keys(cycle))


class MigrationHardeningTests(unittest.TestCase):
    def test_identifier_boundaries_match_policy(self):
        bad_values = [
            "https://example.invalid/v1", "file://model", "http://example", "C:/models", "/tmp/model",
            chr(92) + "server" + chr(92) + "share", "«redacted:sk-…»", "ghp_" + "a" * 24,
            "org/sk-proj-abc", "skills/deep/ghp_" + "a" * 24,
            "a" * 193, "auto", "DEFAULT",
        ]
        for bad in bad_values:
            for field in ("provider", "model"):
                entry = {"name": "bad", "provider": "p", "model": "m/ok"}
                entry[field] = bad
                policy, warnings = migrate_module.migrate({"tiers": [entry]})
                self.assertEqual({}, policy["aliases"], f"{field}={bad[:24]}")
                self.assertIn("skipped alias", "\n".join(warnings).lower())
                combined = json.dumps(policy) + "\n".join(warnings)
                for marker in ("sk-proj-abc123", "ghp_", "https://", chr(92) + "server"):
                    self.assertNotIn(marker, combined)

        valid = {"tiers": [
            {"name": "local", "provider": "custom:local", "model": "org/model:tag"},
            {"name": "qwen", "provider": "p", "model": "qwen:latest"},
            {"name": "data", "provider": "file:x", "model": "data:tag"},
            {"name": "task", "provider": "p", "model": "org/task-model"},
        ]}
        policy, _ = migrate_module.migrate(valid)
        self.assertEqual({"local", "qwen", "data", "task"}, set(policy["aliases"]))
        self.assertEqual(policy, parse_policy(policy))

    def test_invalid_enabled_duplicates_and_vision_are_refused_or_disabled(self):
        legacy = {"aliases": [
            {"name": "fast", "provider": "p", "model": "m/a", "enabled": "false"},
            {"name": "fast", "provider": "p", "model": "m/b", "enabled": True},
            {"name": "smart", "provider": "p", "model": "m/c", "enabled": True, "supports_vision": "yes"},
            {"name": "off", "provider": "p", "model": "m/d", "enabled": False},
            {"name": "zero", "provider": "p", "model": "m/e", "enabled": 0},
        ]}
        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings).lower()
        self.assertEqual("m/a", policy["aliases"]["fast"]["model"], "duplicate name must not overwrite")
        self.assertFalse(policy["aliases"]["fast"]["enabled"])
        self.assertTrue(policy["aliases"]["smart"]["enabled"])
        self.assertFalse(policy["aliases"]["smart"]["vision"])
        self.assertFalse(policy["aliases"]["off"]["enabled"])
        self.assertFalse(policy["aliases"]["zero"]["enabled"])
        self.assertNotIn("m/b", json.dumps(policy))
        for marker in ("duplicate alias name", "invalid enabled", "invalid vision"):
            self.assertIn(marker, warning_text)
        self.assertEqual(policy, parse_policy(policy))

    def test_active_nested_backend_ignores_shadowed_outer_fields(self):
        legacy = {
            "max_parallel_subagents": 9,
            "aliases": [{"name": "outer", "provider": "p", "model": "m/outer"}],
            "delegation": {
                "backend": "orchestrate",
                "max_parallel_subagents": 7,
                "backends": {"orchestrate": {
                    "max_parallel_subagents": 2,
                    "aliases": [{"name": "inner", "provider": "p", "model": "m/inner"}],
                    "tiers": [{"name": "ignoredtier", "provider": "p", "model": "m/t"}],
                }},
            },
        }
        policy, warnings = migrate_module.migrate(legacy)
        warning_text = "\n".join(warnings).lower()
        self.assertEqual(2, policy["max_parallel"])
        self.assertEqual({"inner"}, set(policy["aliases"]))
        self.assertIn("shadowed", warning_text)
        self.assertIn("aliases", warning_text)
        self.assertIn("both aliases and tiers", warning_text)
        self.assertNotIn("outer", policy["aliases"])
        self.assertNotIn("ignoredtier", policy["aliases"])
        self.assertEqual(policy, parse_policy(policy))

    def test_huge_and_nonfinite_numbers_clamp_or_default_with_warnings(self):
        for raw in ("9" * 6000, float("nan"), float("inf"), {"bad": 1}, "not-a-number"):
            policy, warnings = migrate_module.migrate({"max_parallel_subagents": raw})
            self.assertEqual(4, policy["max_parallel"])
            self.assertIn("max_parallel", "\n".join(warnings))
        huge, warnings = migrate_module.migrate({"max_parallel_subagents": 10 ** 100})
        self.assertEqual(12, huge["max_parallel"])
        self.assertIn("max_parallel", "\n".join(warnings))
        alias_policy, alias_warnings = migrate_module.migrate({"tiers": [{
            "name": "a", "provider": "p", "model": "m/a",
            "context_length": "9" * 6000, "request_limit": 10 ** 100, "window_seconds": float("nan"),
        }]})
        alias = alias_policy["aliases"]["a"]
        self.assertEqual(32768, alias["context_tokens"])
        self.assertEqual(1_000_000, alias["request_limit"])
        self.assertEqual(86400, alias["window_seconds"])
        self.assertIn("clamped", "\n".join(alias_warnings).lower())

    def test_yaml_loader_refuses_duplicates_and_matches_yaml12_scalars(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        text = ("enabled: no\nother: false\nnum: 012\noct: 0o17\n"
                "max_parallel_subagents: 1_000\nsigned_hex: -0xF_F\nsigned_oct: +0o1_7\n"
                "binary: 0b10_10\nquoted: '1_000'\n")
        data = migrate_module._load_yaml(text)
        self.assertEqual("no", data["enabled"])
        self.assertIs(False, data["other"])
        self.assertEqual(12, data["num"])
        self.assertEqual(15, data["oct"])
        self.assertEqual(1000, data["max_parallel_subagents"])
        self.assertEqual(-255, data["signed_hex"])
        self.assertEqual(15, data["signed_oct"])
        self.assertEqual(10, data["binary"])
        self.assertEqual("1_000", data["quoted"])
        self.assertEqual(12, migrate_module.migrate(data)[0]["max_parallel"])
        with self.assertRaises(migrate_module.InputError):
            migrate_module._load_yaml("a: 1\na: 2\n")
        recursive = migrate_module._load_yaml("root: &loop\n  self: *loop\n")
        self.assertIs(recursive["root"]["self"], recursive["root"])
        with self.assertRaises(migrate_module.InputError):
            migrate_module.migrate(recursive)
        with self.assertRaises(migrate_module.InputError):
            migrate_module._load_yaml("max_parallel: " + "9" * 6000 + "\n")

        try:
            import ruamel.yaml  # noqa: F401
        except Exception:
            return
        with mock.patch.dict(sys.modules, {"yaml": None}):
            ruamel_data = migrate_module._load_yaml(text)
            self.assertEqual(data, ruamel_data)
            with self.assertRaises(migrate_module.InputError):
                migrate_module._load_yaml("a: 1\na: 2\n")
            with self.assertRaises(migrate_module.InputError):
                migrate_module._load_yaml("max_parallel: " + "9" * 6000 + "\n")


    def test_each_yaml_loader_bounds_64_digit_integers_without_mutating_base(self):
        backends = []
        if pyyaml_available():
            backends.append("pyyaml")
        if ruamel_available():
            backends.append("ruamel")
        if not backends:
            self.skipTest("No safe YAML library installed")
        for backend in backends:
            for literal64, literal65 in (
                ("9" * 64, "9" * 65),
                ("0x" + "f" * 64, "0x" + "f" * 65),
            ):
                with self.subTest(backend=backend, literal=literal64[:4], length=len(literal64)):
                    parsed = load_yaml_via(backend, "n: " + literal64 + "\n")
                    self.assertEqual(int(literal64, 0), parsed["n"])
                    with self.assertRaises(migrate_module.InputError):
                        load_yaml_via(backend, "n: " + literal65 + "\n")
        if pyyaml_available():
            import yaml
            self.assertIsNot(
                yaml.SafeLoader.yaml_constructors.get("tag:yaml.org,2002:int"),
                getattr(migrate_module, "_yaml_construct_int", None),
            )
        if ruamel_available():
            from ruamel.yaml.constructor import SafeConstructor
            self.assertIsNot(
                SafeConstructor.yaml_constructors.get("tag:yaml.org,2002:int"),
                getattr(migrate_module, "_yaml_construct_int", None),
            )

    def test_yaml_loaders_refuse_merge_directives_and_invalid_boolean_tags(self):
        backends = [name for name, available in (
            ("pyyaml", pyyaml_available()), ("ruamel", ruamel_available()),
        ) if available]
        if not backends:
            self.skipTest("No safe YAML library installed")
        for backend in backends:
            for text in (
                "defaults: &defaults {flag: true}\nsettings: {<<: *defaults}\n",
                "flag: !!bool placeholder\n",
            ):
                with self.subTest(backend=backend, text=text):
                    with self.assertRaisesRegex(migrate_module.InputError, r"^invalid or unsafe YAML input\.$"):
                        load_yaml_via(backend, text)
            self.assertEqual({"<<": True, "flag": False}, load_yaml_via(
                backend, "'<<': !!bool TRUE\nflag: !!bool False\n",
            ))

    def test_yaml_loaders_refuse_non_json_collection_tags(self):
        backends = [name for name, available in (
            ("pyyaml", pyyaml_available()), ("ruamel", ruamel_available()),
        ) if available]
        if not backends:
            self.skipTest("No safe YAML library installed")
        for backend in backends:
            for value in ("!!set {apple: null}", "!!omap [{apple: 1}]", "!!pairs [{apple: 1}]"):
                with self.subTest(backend=backend, value=value):
                    with self.assertRaisesRegex(migrate_module.InputError, r"^invalid or unsafe YAML input\.$"):
                        load_yaml_via(backend, "settings: " + value + "\n")
            self.assertEqual({"settings": [{"apple": 1}]}, load_yaml_via(
                backend, "settings: [{apple: 1}]\n",
            ))

    def test_runtime_policy_requires_rename_for_legacy_credential_shaped_ids(self):
        # These are legitimate-looking synthetic labels, not credentials. The
        # strict runtime contract deliberately treats the whole pattern alike.
        for name, provider, model in (
            ("sk-local", "p", "org/task-model"),
            ("local", "sk-local", "org/task-model"),
            ("local", "p", "org/sk-local"),
            (FIXTURE_GOOGLE_SHAPE.lower(), "p", "org/task-model"),
            ("local", FIXTURE_GOOGLE_SHAPE, "org/task-model"),
            ("local", "p", "org/" + FIXTURE_GOOGLE_SHAPE),
        ):
            with self.subTest(name=name, provider=provider, model=model):
                with self.assertRaises(PolicyError) as refused:
                    parse_policy({"aliases": {name: {"provider": provider, "model": model}}})
                self.assertNotIn("sk-local", str(refused.exception))
                self.assertNotIn(FIXTURE_GOOGLE_SHAPE.lower(), str(refused.exception).lower())
        renamed = parse_policy({
            "aliases": {"local": {"provider": "p", "model": "org/task-model"}},
            "roles": {"scout": ["local"]},
        })
        self.assertEqual(["local"], renamed["roles"]["scout"])

    def test_yaml_loaders_treat_equals_as_an_ordinary_mapping_key(self):
        if not (pyyaml_available() and ruamel_available()):
            self.skipTest("Both safe YAML loaders are required for parity")
        for backend in ("pyyaml", "ruamel"):
            with self.subTest(backend=backend):
                data = load_yaml_via(backend, "=: note\nnote: =\nmax_parallel: 2\n")
                self.assertEqual({"=": "note", "note": "=", "max_parallel": 2}, data)
                policy, _ = migrate_module.migrate(data)
                self.assertFalse(policy["enabled"])
                self.assertEqual(2, policy["max_parallel"])
                with self.assertRaises(migrate_module.InputError):
                    load_yaml_via(backend, "=: one\n'=': two\n")

    def test_yaml_loaders_share_numeric_grammar_and_migration_output(self):
        if not (pyyaml_available() and ruamel_available()):
            self.skipTest("Both safe YAML loaders are required for parity")
        scalars = (
            "a: 1e1\nb: 1.0e1\nc: 1.5\nd: .5\ne: 012\nf: 0o17\n"
            "g: 0x1f\nh: 0b10\ni: 1_000\nj: .inf\nk: .nan\nl: '1e1'\n"
        )
        pyyaml_data = load_yaml_via("pyyaml", scalars)
        ruamel_data = load_yaml_via("ruamel", scalars)
        self.assertEqual(pyyaml_data, ruamel_data)
        self.assertEqual(10.0, pyyaml_data["a"])
        self.assertEqual(10.0, pyyaml_data["b"])
        self.assertEqual(1.5, pyyaml_data["c"])
        self.assertEqual(0.5, pyyaml_data["d"])
        self.assertEqual(12, pyyaml_data["e"])
        self.assertEqual(15, pyyaml_data["f"])
        self.assertEqual(31, pyyaml_data["g"])
        self.assertEqual(2, pyyaml_data["h"])
        self.assertEqual(1000, pyyaml_data["i"])
        self.assertEqual("1e1", pyyaml_data["l"])
        self.assertIsInstance(pyyaml_data["j"], str)
        self.assertIsInstance(pyyaml_data["k"], str)

        text = (
            "max_parallel_subagents: 1e1\n"
            "max_brief_bytes: 1.5e4\n"
            "aliases:\n"
            "  - name: alpha\n"
            "    provider: p\n"
            "    model: m/a\n"
            "    context_length: 1.2e5\n"
            "    window_seconds: 6e1\n"
        )
        drafts, warning_sets = [], []
        for backend in ("pyyaml", "ruamel"):
            policy, warnings = migrate_module.migrate(load_yaml_via(backend, text))
            drafts.append(policy)
            warning_sets.append(warnings)
        self.assertEqual(drafts[0], drafts[1])
        self.assertEqual(warning_sets[0], warning_sets[1])
        self.assertEqual(10, drafts[0]["max_parallel"])
        self.assertEqual(15000, drafts[0]["max_brief_bytes"])
        self.assertEqual(120000, drafts[0]["aliases"]["alpha"]["context_tokens"])
        self.assertEqual(60, drafts[0]["aliases"]["alpha"]["window_seconds"])

    def test_alias_names_are_screened_before_warnings_and_draft(self):
        map_canary = "sk-" + "can" + "arymapping"
        warn_canary = "ghp_" + "can" + "arywarning"
        legacy = {
            "aliases": {
                map_canary: {"provider": "p", "model": "m/map"},
                warn_canary: {"provider": "https://example.invalid/CANARY_URL", "model": "m/bad"},
            },
            "role_chain": {"scout": [map_canary, warn_canary]},
        }
        policy, warnings = migrate_module.migrate(legacy)
        combined = json.dumps(policy) + "\n" + "\n".join(warnings)
        self.assertEqual({}, policy["aliases"])
        self.assertNotIn("scout", policy["roles"])
        self.assertNotIn(map_canary, combined)
        self.assertNotIn(warn_canary, combined)
        self.assertIn("invalid or missing name", "\n".join(warnings).lower())

        list_canary = "xoxb-" + "can" + "arylisting"
        legacy_list = {
            "aliases": [
                {"name": list_canary, "provider": "p", "model": "m/a"},
                {"name": list_canary, "provider": "p", "model": "m/b"},
                {"name": "safe", "provider": "p", "model": "m/safe"},
            ],
            "role_default_aliases": {"coder": [list_canary, "safe"]},
        }
        policy_list, warnings_list = migrate_module.migrate(legacy_list)
        combined_list = json.dumps(policy_list) + "\n" + "\n".join(warnings_list)
        self.assertNotIn(list_canary, combined_list)
        self.assertEqual({"safe"}, set(policy_list["aliases"]))
        self.assertEqual(["safe"], policy_list["roles"]["coder"])
        self.assertIn("invalid or missing name", "\n".join(warnings_list).lower())
        self.assertEqual(policy_list, parse_policy(policy_list))

    def test_partial_nested_backend_overlays_outer_values_field_by_field(self):
        legacy = {
            "max_parallel_subagents": 9,
            "max_brief_bytes": 20000,
            "aliases": [{"name": "outer", "provider": "p", "model": "m/outer"}],
            "role_default_aliases": {"scout": "outer"},
            "delegation": {
                "backend": "orchestrate",
                "max_brief_bytes": 24000,
                "backends": {"orchestrate": {"max_parallel_subagents": 2}},
            },
        }
        policy, warnings = migrate_module.migrate(legacy)
        self.assertEqual(2, policy["max_parallel"])
        self.assertEqual(24000, policy["max_brief_bytes"])
        self.assertEqual({"outer"}, set(policy["aliases"]))
        self.assertEqual(["outer"], policy["roles"]["scout"])
        shadowed = [warning for warning in warnings if "shadowed" in warning]
        self.assertEqual(1, len(shadowed))
        self.assertIn("max_parallel_subagents", shadowed[0])
        self.assertNotIn("max_brief_bytes", shadowed[0])
        self.assertNotIn("aliases", shadowed[0])
        self.assertEqual(policy, parse_policy(policy))

    def test_explicit_null_backend_values_override_outer_defaults(self):
        legacy = {
            "max_brief_bytes": 20000,
            "max_parallel_subagents": 9,
            "delegation": {
                "backend": "orchestrate",
                "max_brief_bytes": None,
                "backends": {"orchestrate": {"max_parallel_subagents": None}},
            },
        }
        policy, _ = migrate_module.migrate(legacy)
        self.assertEqual(12000, policy["max_brief_bytes"])
        self.assertEqual(4, policy["max_parallel"])

    def test_null_canonical_parallel_uses_same_layer_legacy_value_in_flat_input(self):
        policy, _ = migrate_module.migrate({"max_parallel": None, "max_parallel_subagents": 1})
        self.assertEqual(1, policy["max_parallel"])

    def test_parallel_field_spellings_use_layer_precedence(self):
        for outer_key, backend_fields, expected in (
            ("max_parallel_subagents", {"max_parallel": None}, 4),
            ("max_parallel_subagents", {"max_parallel": None, "max_parallel_subagents": 2}, 2),
            ("max_parallel", {"max_parallel": None, "max_parallel_subagents": None}, 4),
            ("max_parallel", {"max_parallel_subagents": 2}, 2),
            ("max_parallel_subagents", {"max_parallel": 3, "max_parallel_subagents": 2}, 3),
        ):
            with self.subTest(outer_key=outer_key, backend_fields=backend_fields):
                policy, warnings = migrate_module.migrate({
                    outer_key: 9,
                    "delegation": {"backend": "orchestrate", "backends": {"orchestrate": backend_fields}},
                })
                self.assertEqual(expected, policy["max_parallel"])
                self.assertTrue(any("shadowed" in warning and outer_key in warning for warning in warnings))

    def test_route_source_spellings_use_layer_precedence(self):
        outer = [{"name": "outer", "provider": "p", "model": "m/outer"}]
        inner = [{"name": "inner", "provider": "p", "model": "m/inner"}]
        for outer_key, inner_key in (("aliases", "tiers"), ("tiers", "aliases")):
            for supplied, expected in ((inner, {"inner"}), (None, set()), ([], set()), ({}, set())):
                with self.subTest(outer_key=outer_key, inner_key=inner_key, supplied=supplied):
                    policy, warnings = migrate_module.migrate({
                        outer_key: outer,
                        "delegation": {"backend": "orchestrate", "backends": {
                            "orchestrate": {inner_key: supplied},
                        }},
                    })
                    self.assertEqual(expected, set(policy["aliases"]))
                    self.assertTrue(any("shadowed" in w and outer_key in w for w in warnings))
                    self.assertEqual(policy, parse_policy(policy))

    def test_explicit_role_chain_is_exclusive_and_drops_invalid_without_hidden_hops(self):
        legacy = {
            "aliases": [
                {"name": "alpha", "provider": "p", "model": "m/a"},
                {"name": "beta", "provider": "p", "model": "m/b"},
                {"name": "gamma", "provider": "p", "model": "m/g"},
            ],
            "role_default_aliases": {"scout": "beta", "coder": "beta", "thinker": "beta"},
            "offline_role_aliases": {"scout": "gamma", "coder": "gamma", "thinker": "gamma"},
            "role_chain": {
                "scout": ["alpha"],
                "coder": ["missing"],
                "thinker": [],
            },
        }
        policy, warnings = migrate_module.migrate(legacy)
        self.assertEqual(["alpha"], policy["roles"]["scout"])
        self.assertNotIn("coder", policy["roles"])
        self.assertEqual(["beta", "gamma"], policy["roles"]["thinker"])
        warning_text = "\n".join(warnings).lower()
        self.assertIn("role_chain", warning_text)
        self.assertIn("ignored", warning_text)
        self.assertIn("unavailable or invalid alias", warning_text)
        self.assertEqual(policy, parse_policy(policy))

    def test_malformed_explicit_chains_never_inherit_legacy_routes(self):
        legacy = {
            "aliases": [
                {"name": "safe", "provider": "p", "model": "m/safe"},
                {"name": "fallback", "provider": "p", "model": "m/fallback"},
            ],
            "role_default_aliases": {"scout": "fallback"},
        }
        for value, expected in (
            ([42], {}),
            ([" ", None], {}),
            (" ", {}),
            (None, {}),
            ({"nested": "safe"}, {}),
            ([42, "safe", " ", "missing"], {"scout": ["safe"]}),
            ([], {"scout": ["fallback"]}),
        ):
            with self.subTest(value=value):
                policy, warnings = migrate_module.migrate({**legacy, "role_chain": {"scout": value}})
                self.assertEqual(expected, policy["roles"])
                if value != []:
                    self.assertTrue(any("were ignored" in warning for warning in warnings))
                    self.assertTrue(any("role 'scout'" in warning and (
                        "unavailable or invalid alias" in warning or "expected a string or list" in warning
                    ) for warning in warnings))

    def test_yaml_refuses_non_mapping_role_containers_in_each_loader(self):
        backends = [name for name, available in (("pyyaml", pyyaml_available()), ("ruamel", ruamel_available()))
                    if available]
        if not backends:
            self.skipTest("No safe YAML library installed")
        legacy = legacy_role_fallback_fixture()
        for backend in backends:
            for key in ("role_chain", "roles"):
                for value in (None, [], False, "fixture-private-value"):
                    with self.subTest(backend=backend, key=key, value=value):
                        raw = load_yaml_via(backend, json.dumps({**legacy, key: value}))
                        with self.assertRaisesRegex(migrate_module.InputError, f"{key} must be a mapping"):
                            migrate_module.migrate(raw)
            for chain in ({}, {"scout": []}):
                with self.subTest(backend=backend, chain=chain):
                    raw = load_yaml_via(backend, json.dumps({**legacy, "role_chain": chain}))
                    draft, _ = migrate_module.migrate(raw)
                    self.assertEqual({"scout": ["primary", "offline"]}, draft["roles"])

    def test_canonical_roles_preferred_over_legacy_sources_and_drops_invalid(self):
        legacy = {
            "aliases": [
                {"name": "alpha", "provider": "p", "model": "m/a"},
                {"name": "beta", "provider": "p", "model": "m/b"},
                {"name": "gamma", "provider": "p", "model": "m/g"},
            ],
            "role_default_aliases": {"scout": "beta"},
            "offline_role_aliases": {"scout": "gamma"},
            "role_chain": {"scout": ["gamma", "missing"]},
            "roles": {
                "scout": ["alpha", "missing"],
                "coder": ["beta"],
                "worker": ["alpha"],
            },
        }
        policy, warnings = migrate_module.migrate(legacy)
        self.assertEqual(["alpha"], policy["roles"]["scout"])
        self.assertEqual(["beta"], policy["roles"]["coder"])
        self.assertNotIn("worker", policy["roles"])
        warning_text = "\n".join(warnings).lower()
        self.assertIn("canonical roles", warning_text)
        self.assertIn("ignored", warning_text)
        self.assertIn("worker", warning_text)
        self.assertEqual(policy, parse_policy(policy))

    def test_unsupported_legacy_fields_warn_without_echoing_values(self):
        canary = "CAN" + "ARY_UNSUPPORTED"
        legacy = {
            "aux_chain": {"scout": [canary]},
            "default_tier": canary,
            "free_tier_cap_period": canary,
            "free_tier_cap_overflow": canary,
            "aliases": [{"name": "safe", "provider": "p", "model": "m/safe"}],
        }
        policy, warnings = migrate_module.migrate(legacy)
        combined = json.dumps(policy) + "\n" + "\n".join(warnings)
        self.assertNotIn(canary, combined)
        warning_text = "\n".join(warnings).lower()
        for marker in ("aux_chain", "default_tier", "free_tier_cap_period", "free_tier_cap_overflow"):
            self.assertIn(marker, warning_text)
        self.assertEqual(policy, parse_policy(policy))


class CliTests(unittest.TestCase):
    def run_cli(self, *args, stdin=None, redirected=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            cwd=str(ROOT), capture_output=True, text=True, input=stdin, stdin=redirected, timeout=60,
        )

    def run_fixture(self, source):
        format_name = "yaml" if source.suffix == ".yaml" else "json"
        with source.open("rb") as handle:
            return self.run_cli("--stdin", format_name, redirected=handle)

    def test_report_carries_only_portable_diagnostic_categories(self):
        value = "SYNTHETIC_OMITTED_VALUE_3481"
        source = json.dumps({"api_key": value, "base_url": f"https://example.invalid/{value}",
                             "max_parallel": 999,
                             "aliases": {"fast": {"provider": "custom:local", "model": "small"}},
                             "roles": {"scout": [value, "fast"]}})
        plain = self.run_cli("--stdin", "json", stdin=source)
        report = self.run_cli("--stdin", "json", "--report", stdin=source)
        self.assertEqual(0, plain.returncode, plain.stderr)
        self.assertEqual(0, report.returncode, report.stderr)
        self.assertEqual(plain.stderr, report.stderr)
        policy = json.loads(plain.stdout)
        self.assertFalse(policy["enabled"])
        self.assertEqual(["fast"], policy["roles"]["scout"])
        self.assertEqual({"schema": "orchestra.migration-report.v1", "policy": policy,
                          "diagnostics": ["legacy_fields", "limits", "aliases", "roles"]}, json.loads(report.stdout))
        self.assertNotIn(value, report.stdout)
        self.assertNotIn("example.invalid", report.stdout)

    def test_v1_conflict_warning_preserves_spellings_and_role_chain(self):
        for left, right, right_model, warns in (
            ("z-ai", "zai", "Exact", True),
            ("z-ai", "zai", "exact", False),
            ("custom:kimi", "custom:kimi-coding", "Exact", False),
        ):
            with self.subTest(left=left, right=right, right_model=right_model):
                source = {"aliases": {
                    "first": {"provider": left, "model": "Exact"},
                    "second": {"provider": right, "model": right_model},
                }, "roles": {"scout": ["second", "first"]}}
                result = self.run_cli("--stdin", "json", stdin=json.dumps(source))
                self.assertEqual(0, result.returncode, result.stderr)
                policy = json.loads(result.stdout)
                self.assertFalse(policy["enabled"])
                self.assertEqual(["second", "first"], policy["roles"]["scout"])
                self.assertEqual({"first": (left, "Exact"), "second": (right, right_model)},
                                 {name: (entry["provider"], entry["model"]) for name, entry in policy["aliases"].items()})
                with tempfile.TemporaryDirectory() as directory:
                    store = State(Path(directory) / "state.sqlite3")
                    if warns:
                        before = store.get_policy()
                        with self.assertRaisesRegex(PolicyError, "same provider and model"):
                            store.save_policy(before[0], policy)
                        self.assertEqual(before, store.get_policy())
                    else:
                        self.assertEqual((1, policy), store.save_policy(0, policy))
                self.assertEqual(warns, "v1 stores refuse this draft" in result.stderr, result.stderr)

    def test_stdin_would_block_is_not_treated_as_end_of_stream(self):
        for chunks in ([None], [b'{}', None], [b'{}', BlockingIOError()]):
            with self.subTest(chunks=chunks):
                stdin = mock.Mock()
                stdin.isatty.return_value = False
                stdin.buffer.read.side_effect = chunks
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
                    result = migrate_module.main(["--stdin", "json"])
                self.assertEqual((2, "", "error: standard input is not ready; use a blocking stream.\n"),
                                 (result, out.getvalue(), err.getvalue()))

        stdin = mock.Mock()
        stdin.isatty.return_value = False
        stdin.buffer.read.side_effect = [b'{"max_', b'parallel":3}', b'']
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
            result = migrate_module.main(["--stdin", "json"])
        self.assertEqual(0, result, err.getvalue())
        self.assertEqual(3, json.loads(out.getvalue())["max_parallel"])

    def test_explicit_selector_must_resolve_in_supplied_backend_registry(self):
        aliases = {"outer": {"provider": "p", "model": "m/outer"}}
        for form in ("json", "yaml"):
            if form == "yaml" and not yaml_loader_available():
                continue
            for backends in ({}, {"different": {}}):
                with self.subTest(form=form, backends=backends):
                    source = {"aliases": aliases, "delegation": {"backend": "orchestrate", "backends": backends}}
                    result = self.run_cli("--stdin", form, stdin=json.dumps(source))
                    self.assertEqual((2, "", "error: delegation.backends must contain orchestrate.\n"),
                                     (result.returncode, result.stdout, result.stderr))
            for delegation in ({"backend": "orchestrate"}, {"backends": {"different": {}}}):
                with self.subTest(form=form, delegation=delegation):
                    source = {"aliases": aliases, "delegation": delegation}
                    result = self.run_cli("--stdin", form, stdin=json.dumps(source))
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual({"outer"}, set(json.loads(result.stdout)["aliases"]))

    def test_help_discloses_required_operator_review_and_screening_limits(self):
        result = self.run_cli("--help", stdin="invalid fixture input")
        self.assertEqual((0, ""), (result.returncode, result.stderr))
        help_text = " ".join(result.stdout.lower().split())
        self.assertIn("sanitize stdin", help_text)
        self.assertIn("not a general url or secret detector", help_text)
        self.assertIn("inspect stdout and stderr before using or sharing the draft", help_text)

    def test_filename_operands_are_refused_without_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "private-fixture.json"
            source.write_text('{"max_parallel":3}', encoding="utf-8")
            for operands in ((source,), ("--input", source), ("--stdin", "json", source)):
                with self.subTest(operands=operands):
                    result = self.run_cli(*operands, stdin="{}")
                    self.assertEqual(2, result.returncode)
                    self.assertEqual("", result.stdout)
                    self.assertIn("--stdin", result.stderr)
                    self.assertNotIn(source.name, result.stderr)

    def test_explicit_json_stdin_outputs_a_disabled_draft(self):
        result = self.run_cli("--stdin", "json", stdin='{"max_parallel":3}')
        self.assertEqual(0, result.returncode, result.stderr)
        policy = json.loads(result.stdout)
        self.assertEqual(3, policy["max_parallel"])
        self.assertFalse(policy["enabled"])
        self.assertEqual(policy, parse_policy(policy))

    def test_alias_names_do_not_inherit_provider_model_placeholder_rules(self):
        names = ("default", "auto", "inherit")
        result = self.run_cli("--stdin", "json", stdin=json.dumps({
            "aliases": {name: {"provider": "p", "model": f"m/{name}"} for name in names},
            "roles": {"scout": list(names)},
        }))
        self.assertEqual(0, result.returncode, result.stderr)
        policy = json.loads(result.stdout)
        self.assertEqual(set(names), set(policy["aliases"]))
        self.assertEqual(list(names), policy["roles"]["scout"])

    def test_nested_input_refuses_explicit_non_orchestrate_backend(self):
        other = "other-backend-marker"
        backends = {
            "orchestrate": {"aliases": [{"name": "legacy", "provider": "p", "model": "m/legacy"}]},
            other: {"aliases": [{"name": "foreign", "provider": "p", "model": "m/foreign"}],
                    "roles": {"scout": ["foreign"]}},
        }
        for selector in (other, None, []):
            with self.subTest(selector=selector):
                source = json.dumps({"delegation": {"backend": selector, "backends": backends}})
                result = self.run_cli("--stdin", "json", stdin=source)
                self.assertEqual((2, "", "error: delegation.backend must select orchestrate.\n"),
                                 (result.returncode, result.stdout, result.stderr))
        for selector in ({}, {"backend": "orchestrate"}):
            source = json.dumps({"delegation": {**selector, "backends": backends}})
            result = self.run_cli("--stdin", "json", stdin=source)
            self.assertEqual(0, result.returncode)
            self.assertEqual({"legacy"}, set(json.loads(result.stdout)["aliases"]))

    def test_malformed_delegation_containers_refuse_outer_routes(self):
        aliases = {"outer": {"provider": "p", "model": "m/outer"}}
        for form in ("json", "yaml"):
            if form == "yaml" and not yaml_loader_available():
                continue
            for invalid in (None, [], 7, "invalid-block-marker"):
                for delegation, label in (
                    (invalid, "delegation"),
                    ({"backends": invalid}, "delegation.backends"),
                    ({"backend": "orchestrate", "backends": invalid}, "delegation.backends"),
                ):
                    with self.subTest(form=form, label=label, invalid=invalid):
                        source = {"aliases": aliases, "delegation": delegation}
                        result = self.run_cli("--stdin", form, stdin=json.dumps(source))
                        self.assertEqual((2, "", f"error: {label} must be a mapping.\n"),
                                         (result.returncode, result.stdout, result.stderr))
            for source in ({"aliases": aliases}, {"aliases": aliases, "delegation": {
                "backend": "orchestrate",
            }}):
                result = self.run_cli("--stdin", form, stdin=json.dumps(source))
                self.assertEqual(0, result.returncode)
                self.assertEqual({"outer"}, set(json.loads(result.stdout)["aliases"]))

    def test_recognizable_endpoints_are_not_route_labels(self):
        endpoints = ("file:/tmp/private-fixture", "FiLe:/tmp/second-fixture", "file:///C:/fixtures/model",
                "file://fixture-host/models/local", "file:C:/fixtures/model", "FiLe:z:/fixtures/model",
                "file:C:\\fixtures\\model", "https:/example.invalid/models",
                "hTtPs:example.invalid/models", "HTTP:fixture-host", "https://example.invalid/models",
                "127.0.0.1:8080/v1", "192.0.2.1:80", "LOCALHOST:3000/v1", "dev.example.invalid:8443/v1",
                "mailto:ops@example.invalid", "MaIlTo:ops@example.invalid", "Wss:example.invalid/socket",
                "ftp:example.invalid/files", "ws:/example.invalid/socket")
        for model in endpoints:
            with self.subTest(model=model):
                with self.assertRaises(PolicyError) as refused:
                    parse_policy({"aliases": {"local": {"provider": "p", "model": model}}})
                self.assertNotIn(model, str(refused.exception))
        safe_models = ("file:x", "org/model:tag", "file:vendor/model", "file:cpu/model", "custom:local",
                       "llama:7", "registry.example:local", "namespaced:8080tag", "custom:person@revision")
        aliases = {f"sample-{index}": {"provider": "p", "model": model}
                   for index, model in enumerate((*endpoints, *safe_models))}
        result = self.run_cli("--stdin", "json", stdin=json.dumps({"aliases": aliases}))
        self.assertEqual(0, result.returncode)
        for model in endpoints:
            with self.subTest(emission=model):
                self.assertNotIn(model, result.stdout + result.stderr)
        draft = json.loads(result.stdout)
        self.assertEqual(set(safe_models), {alias["model"] for alias in draft["aliases"].values()})
        self.assertFalse(draft["enabled"])

    def test_route_tables_validate_types_before_choosing_same_layer_source(self):
        choices = {"tier": {"provider": "p", "model": "m/tier"}}
        for form in ("json", "yaml"):
            if form == "yaml" and not yaml_loader_available():
                continue
            for key, alternate in (("aliases", "tiers"), ("tiers", "aliases")):
                for bad in (False, 0, "", 7, "fixture-marker"):
                    with self.subTest(form=form, key=key, bad=bad):
                        source = json.dumps({key: bad, alternate: choices})
                        result = self.run_cli("--stdin", form, stdin=source)
                        self.assertEqual((2, "", f"error: {key} must be a mapping, list, or null.\n"),
                                         (result.returncode, result.stdout, result.stderr))
            for item in ({}, {"aliases": None}, {"aliases": {}}, {"aliases": []}):
                with self.subTest(form=form, aliases=item):
                    result = self.run_cli("--stdin", form, stdin=json.dumps({**item, "tiers": choices}))
                    self.assertEqual(0, result.returncode)
                    self.assertEqual({"tier"}, set(json.loads(result.stdout)["aliases"]))

    def test_malformed_legacy_role_tables_do_not_emit_a_draft(self):
        legacy = legacy_role_fallback_fixture()
        for form in ("json", "yaml"):
            if form == "yaml" and not yaml_loader_available():
                continue
            for key in ("role_default_aliases", "role_default_tiers",
                        "offline_role_aliases", "offline_role_tiers"):
                for bad in (False, None, [], "private-value"):
                    with self.subTest(form=form, key=key, bad=bad):
                        source = {**legacy, key: bad}
                        text = json.dumps(source) if form == "json" else "\n".join(
                            f"{name}: {json.dumps(value)}" for name, value in source.items()
                        )
                        result = self.run_cli("--stdin", form, stdin=text)
                        self.assertEqual((2, "", f"error: {key} must be a mapping.\n"),
                                         (result.returncode, result.stdout, result.stderr))

    def test_missing_legacy_primary_table_preserves_offline_fallback(self):
        legacy = legacy_role_fallback_fixture()
        del legacy["role_default_aliases"]
        for form in ("json", "yaml"):
            if form == "yaml" and not yaml_loader_available():
                continue
            with self.subTest(form=form):
                result = self.run_cli("--stdin", form, stdin=json.dumps(legacy))
                self.assertEqual(0, result.returncode, result.stderr)
                draft = json.loads(result.stdout)
                self.assertEqual({"scout": ["offline"]}, draft["roles"])
                self.assertFalse(draft["enabled"])

    def test_malformed_selected_backend_does_not_fall_back_to_outer_routes(self):
        alias = {"outer": {"provider": "p", "model": "m/outer"}}
        for selector in ({}, {"backend": "orchestrate"}):
            for block in (None, [], 7, "invalid-block-marker"):
                with self.subTest(selector=selector, block=block):
                    source = {"aliases": alias, "delegation": {
                        **selector, "backends": {"orchestrate": block},
                    }}
                    result = self.run_cli("--stdin", "json", stdin=json.dumps(source))
                    self.assertEqual((2, "", "error: delegation.backends.orchestrate must be a mapping.\n"),
                                     (result.returncode, result.stdout, result.stderr))
        source = {"aliases": alias, "delegation": {"backend": "orchestrate", "backends": {
            "orchestrate": {"max_parallel": 3},
        }}}
        result = self.run_cli("--stdin", "json", stdin=json.dumps(source))
        self.assertEqual(0, result.returncode)
        policy = json.loads(result.stdout)
        self.assertEqual(3, policy["max_parallel"])
        self.assertEqual({"outer"}, set(policy["aliases"]))

    def test_yaml_cli_rejects_collection_keys_in_both_loaders(self):
        if not (pyyaml_available() and ruamel_available()):
            self.skipTest("Both safe YAML loaders are required for parity")
        for backend in ("pyyaml", "ruamel"):
            for key in ("[private-marker]", "{private-marker: 1}"):
                with self.subTest(backend=backend, key=key):
                    stdout, stderr = io.StringIO(), io.StringIO()
                    modules = {"yaml": None} if backend == "ruamel" else {}
                    fixture = (f"max_parallel: 2\n? {key}\n: ignored\n").encode()
                    fake_stdin = io.TextIOWrapper(io.BytesIO(fixture))
                    with fake_stdin, mock.patch("sys.stdin", fake_stdin), mock.patch.dict(sys.modules, modules), redirect_stdout(stdout), redirect_stderr(stderr):
                        status = migrate_module.main(["--stdin", "yaml"])
                    self.assertEqual((2, "", "error: invalid or unsafe YAML input.\n"),
                                     (status, stdout.getvalue(), stderr.getvalue()))

    def test_json_integer_literal_limit_in_ignored_fields(self):
        digits = "9" * 64
        for sign in ("", "-"):
            with self.subTest(sign=sign):
                accepted = self.run_cli("--stdin", "json", stdin='{"note":' + sign + digits + '}')
                self.assertEqual(0, accepted.returncode)
                refused = self.run_cli("--stdin", "json", stdin='{"note":' + sign + digits + '9}')
                self.assertEqual((2, "", "error: invalid JSON input.\n"),
                                 (refused.returncode, refused.stdout, refused.stderr))

    def test_quoted_integer_limit_defaults_with_warning(self):
        digits = "9" * 64
        for sign in ("+", "-"):
            with self.subTest(sign=sign):
                accepted = self.run_cli("--stdin", "json", stdin=json.dumps({
                    "max_parallel": " " + sign + digits + " ",
                }))
                self.assertEqual(0, accepted.returncode)
                self.assertEqual(12 if sign == "+" else 1, json.loads(accepted.stdout)["max_parallel"])
                quoted = self.run_cli("--stdin", "json", stdin=json.dumps({
                    "max_parallel": " " + sign + digits + "9 ",
                }))
                self.assertEqual(0, quoted.returncode)
                self.assertEqual(4, json.loads(quoted.stdout)["max_parallel"])
                self.assertIn("max_parallel", quoted.stderr)

    def test_json_rejects_overflowing_floats_even_in_ignored_fields(self):
        for literal in ("1e400", "-1e400"):
            with self.subTest(literal=literal):
                result = self.run_cli("--stdin", "json", stdin='{"note":' + literal + '}')
                self.assertEqual((2, "", "error: invalid JSON input.\n"),
                                 (result.returncode, result.stdout, result.stderr))

    def test_unknown_role_keys_are_not_echoed(self):
        canary = "private-fixture-role"
        for table in ("roles", "role_chain", "role_default_aliases", "offline_role_tiers"):
            with self.subTest(table=table):
                data = legacy_role_fallback_fixture()
                data[table] = {canary: ["primary"]}
                result = self.run_cli("--stdin", "json", stdin=json.dumps(data))
                self.assertEqual(0, result.returncode)
                self.assertIn("unsupported role mapping key ignored.", result.stderr)
                self.assertTrue(canary not in result.stdout and canary not in result.stderr,
                                "unknown role key was echoed")

    def run_yaml_main(self, data):
        stdout, stderr = io.StringIO(), io.StringIO()
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8") as stream:
            with mock.patch.object(sys, "stdin", stream), redirect_stdout(stdout), redirect_stderr(stderr):
                result = migrate_module.main(["--stdin", "yaml"])
        return result, stdout.getvalue(), stderr.getvalue()

    def check_duplicate_anchor_refusal(self):
        result, stdout, stderr = self.run_yaml_main(b"first: &label north\nsecond: &label south\n")
        self.assertEqual(2, result)
        self.assertEqual("", stdout)
        self.assertTrue(stderr == "error: invalid or unsafe YAML input.\n",
                        "expected only the fixed YAML diagnostic")
        result, stdout, _ = self.run_yaml_main(b"first: &label 2\nmax_parallel: *label\n")
        self.assertEqual(0, result)
        self.assertEqual(2, json.loads(stdout)["max_parallel"])

    def test_pyyaml_cli_refuses_duplicate_anchors_with_fixed_diagnostic(self):
        if not pyyaml_available():
            self.skipTest("PyYAML unavailable")
        self.check_duplicate_anchor_refusal()

    def test_ruamel_cli_refuses_duplicate_anchors_with_fixed_diagnostic(self):
        if not ruamel_available():
            self.skipTest("ruamel.yaml unavailable")
        with mock.patch.dict(sys.modules, {"yaml": None}):
            self.check_duplicate_anchor_refusal()

    def test_json_stdin_rejects_non_mapping_role_containers_before_emitting_draft(self):
        legacy = legacy_role_fallback_fixture()
        for key in ("role_chain", "roles"):
            for value in (None, [], "fixture-private-value"):
                with self.subTest(key=key, value=value):
                    result = self.run_cli("--stdin", "json", stdin=json.dumps({**legacy, key: value}))
                    self.assertEqual(2, result.returncode)
                    self.assertEqual("", result.stdout)
                    self.assertIn(f"{key} must be a mapping", result.stderr)
                    self.assertNotIn("fixture-private-value", result.stderr)
        for optional in ({}, {"role_chain": {}}, {"role_chain": {"scout": []}}):
            with self.subTest(optional=optional):
                result = self.run_cli("--stdin", "json", stdin=json.dumps({**legacy, **optional}))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual({"scout": ["primary", "offline"]}, json.loads(result.stdout)["roles"])

    def test_explicit_yaml_stdin_outputs_a_disabled_draft(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        result = self.run_cli("--stdin", "yaml", stdin="max_parallel: 3\n")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(3, json.loads(result.stdout)["max_parallel"])
        self.assertFalse(json.loads(result.stdout)["enabled"])

    def test_stdin_refuses_invalid_oversize_or_ambiguous_input(self):
        for args, text, expected in (
            (("--stdin", "json"), "{discard-this-text", "invalid JSON input"),
            (("--stdin", "json"), " " * (migrate_module.MAX_INPUT_BYTES + 1), "too large"),
            (("--stdin", "json", "config.json"), "{}", "filenames are not accepted"),
        ):
            with self.subTest(args=args, expected=expected):
                result = self.run_cli(*args, stdin=text)
                self.assertEqual(2, result.returncode)
                self.assertEqual("", result.stdout)
                self.assertIn(expected, result.stderr)
                self.assertNotIn("discard-this-text", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_json_input_outputs_policy_only_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "input.json"
            synthetic = {"max_parallel_subagents": 5, "enabled_by_default": True, "tiers": [
                {"name": "alpha", "provider": "p", "model": "m/a"},
            ]}
            source.write_text(json.dumps(synthetic), encoding="utf-8")
            before = sorted(p.name for p in directory.iterdir())

            result = self.run_fixture(source)

            self.assertEqual(0, result.returncode, result.stderr)
            policy = json.loads(result.stdout)
            self.assertEqual(policy, parse_policy(policy))
            self.assertFalse(policy["enabled"])
            self.assertIn("warning:", result.stderr.lower())
            self.assertEqual(before, sorted(p.name for p in directory.iterdir()))
            self.assertEqual(synthetic, json.loads(source.read_text(encoding="utf-8")))

    def test_yaml_input_uses_safe_loader(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "input.yaml"
            source.write_text(
                "max_parallel_subagents: 3\n"
                "aliases:\n"
                "  - name: alpha\n"
                "    provider: p\n"
                "    model: m/a\n"
                "    supports_vision: true\n"
                "    context_length: 4096\n",
                encoding="utf-8",
            )
            result = self.run_fixture(source)
            self.assertEqual(0, result.returncode, result.stderr)
            policy = json.loads(result.stdout)
            self.assertEqual(3, policy["max_parallel"])
            self.assertTrue(policy["aliases"]["alpha"]["vision"])
            self.assertEqual(4096, policy["aliases"]["alpha"]["context_tokens"])
            self.assertEqual(policy, parse_policy(policy))

    def test_yaml_recursive_alias_is_refused_without_writing(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "loop.yaml"
            source.write_text("root: &loop\n  self: *loop\n", encoding="utf-8")
            before = sorted(p.name for p in source.parent.iterdir())
            result = self.run_fixture(source)
            self.assertEqual(2, result.returncode)
            self.assertEqual("", result.stdout)
            self.assertIn("recursive", result.stderr.lower())
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(before, sorted(p.name for p in source.parent.iterdir()))

    def test_yaml_unsafe_tag_is_a_controlled_error_without_echo(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "unsafe.yaml"
            source.write_text(
                'aliases:\n  x: !!python/object/apply:os.system ["echo CANARY_SECRET"]\n',
                encoding="utf-8",
            )
            result = self.run_fixture(source)
            self.assertEqual(2, result.returncode)
            self.assertEqual("", result.stdout)
            self.assertIn("error:", result.stderr.lower())
            self.assertNotIn("CANARY_SECRET", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_stdin_format_must_be_explicit(self):
        for args in ((), ("-",), ("--stdin", "invalid-format-fixture"), ("--std", "json")):
            with self.subTest(args=args):
                result = self.run_cli(*args, stdin="{}")
                self.assertEqual(2, result.returncode)
                self.assertEqual("", result.stdout)
                self.assertIn("--stdin", result.stderr)
                self.assertNotIn("invalid-format-fixture", result.stderr)

    def test_stdin_rejects_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "invalid.json"
            source.write_bytes(b"\xff\xfe{}")
            result = self.run_fixture(source)
        self.assertEqual(2, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertIn("UTF-8", result.stderr)

    def test_yaml_scalars_and_duplicate_keys(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            scalars = directory / "scalars.yaml"
            scalars.write_text(
                "max_parallel_subagents: 012\n"
                "aliases:\n  - name: alpha\n    provider: p\n    model: m/a\n    enabled: no\n",
                encoding="utf-8",
            )
            result = self.run_fixture(scalars)
            self.assertEqual(0, result.returncode, result.stderr)
            policy = json.loads(result.stdout)
            self.assertEqual(12, policy["max_parallel"])
            self.assertFalse(policy["aliases"]["alpha"]["enabled"])
            self.assertIn("invalid enabled", result.stderr.lower())

            duplicate = directory / "duplicate.yaml"
            duplicate.write_text("aliases: []\naliases: []\n", encoding="utf-8")
            dup = self.run_fixture(duplicate)
            self.assertEqual(2, dup.returncode)
            self.assertEqual("", dup.stdout)
            self.assertIn("error:", dup.stderr.lower())
            self.assertNotIn("Traceback", dup.stderr)

    def test_stdin_rejects_strict_json_errors(self):
        for text in (
            '{"aliases": [], "aliases": []}',
            '{"max_parallel_subagents": NaN}',
            '{"max_parallel_subagents": ' + "9" * 6000 + "}",
        ):
            with self.subTest(prefix=text[:40]):
                result = self.run_cli("--stdin", "json", stdin=text)
                self.assertEqual(2, result.returncode)
                self.assertEqual("", result.stdout)
                self.assertIn("invalid JSON input", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_huge_yaml_integer_is_refused_consistently(self):
        if not yaml_loader_available():
            self.skipTest("No safe YAML library installed")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "huge.yaml"
            source.write_text("max_parallel_subagents: " + "9" * 6000 + "\n", encoding="utf-8")
            result = self.run_fixture(source)
            self.assertEqual(2, result.returncode, result.stderr)
            self.assertEqual("", result.stdout)
            self.assertIn("error:", result.stderr.lower())
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("9" * 100, result.stderr)

    def test_cli_screens_alias_name_canaries_from_stdout_and_stderr(self):
        mapping_canary = "sk-" + "can" + "arymapping"
        listing_canary = "ghp_" + "can" + "arylisting"
        fixtures = (
            ("mapping.json", {
                "aliases": {
                    mapping_canary: {"provider": "https://example.invalid/CANARY_URL", "model": "m/a"},
                    "safe": {"provider": "p", "model": "m/safe"},
                },
                "role_chain": {"scout": [mapping_canary, "safe"]},
            }),
            ("listing.json", {
                "aliases": [
                    {"name": listing_canary, "provider": "p", "model": "m/l"},
                    {"name": listing_canary, "provider": "p", "model": "m/l2"},
                    {"name": "safe", "provider": "p", "model": "m/safe"},
                ],
                "role_default_aliases": {"coder": [listing_canary, "safe"]},
            }),
        )
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for filename, fixture in fixtures:
                source = directory / filename
                source.write_text(json.dumps(fixture), encoding="utf-8")
                result = self.run_fixture(source)
                self.assertEqual(0, result.returncode, result.stderr)
                combined = result.stdout + "\n" + result.stderr
                self.assertNotIn(mapping_canary, combined)
                self.assertNotIn(listing_canary, combined)
                policy = json.loads(result.stdout)
                self.assertEqual({"safe"}, set(policy["aliases"]))
                self.assertIn("warning:", result.stderr.lower())

    def test_cli_omits_additional_credential_families_in_all_identifier_fields(self):
        prefixes = ("sk_test_", "ghs_", "ghu_", "ghr_", "glpat-")
        canaries = [prefix + "fixture" for prefix in prefixes] + [FIXTURE_GOOGLE_SHAPE.lower()]
        aliases = {"safe": {"provider": "p", "model": "org/test-model"}}
        for index, value in enumerate(canaries):
            aliases[value] = {"provider": "p", "model": f"m/name-{index}"}
            aliases[f"provider-{index}"] = {"provider": f"custom:{value}", "model": "m/provider"}
            aliases[f"model-{index}"] = {"provider": "p", "model": f"org/nested/{value.upper()}"}
        fixture = {"aliases": aliases, "role_chain": {"scout": [*canaries, "safe"]}}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fixture.json"
            source.write_text(json.dumps(fixture), encoding="utf-8")
            completed = self.run_fixture(source)
        self.assertEqual(0, completed.returncode)
        output = (completed.stdout + completed.stderr).casefold()
        self.assertFalse(any(value in output for value in canaries), "fixture identifier was echoed")
        draft = json.loads(completed.stdout)
        self.assertEqual({"safe"}, set(draft["aliases"]))
        self.assertEqual({"scout": ["safe"]}, draft["roles"])
        self.assertFalse(draft["enabled"])

    def test_cli_does_not_create_bytecode(self):
        def cache_dirs():
            return {path for root in (ROOT / "scripts", ROOT / "engine")
                    for path in root.rglob("__pycache__") if path.is_dir()}

        before_cache = cache_dirs()
        result = self.run_cli("--stdin", "json", stdin='{"max_parallel_subagents":3}')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(3, json.loads(result.stdout)["max_parallel"])
        self.assertEqual(before_cache, cache_dirs())


if __name__ == "__main__":
    unittest.main()
