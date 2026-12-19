"""Synthetic migration tests.

Every fixture here is fabricated; no live profile or config file is read. The cases cover
nested and flattened legacy inputs, the always-disabled draft, alias/role whitelists, manual
versus configured availability, bounded context/limit/window/effort values, ignored legacy
free caps and paid metadata, canary secrets/URLs/auth/state, and CLI JSON/YAML error paths.
"""

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "migrate_orchestrate.py"
sys.path.insert(0, str(ROOT / "scripts"))

import migrate_orchestrate as migrate_module  # noqa: E402
from engine.policy import parse_policy  # noqa: E402

# Composed at runtime so secret scanners scan tests rather than fixture literals.
FIXTURE_KEY = "CANARY" + "_KEY"
FIXTURE_API = "CANARY" + "_API"
FIXTURE_ALIAS_KEY = "CANARY" + "_ALIAS_KEY"
FIXTURE_FALLBACK = "CANARY" + "_FALLBACK"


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


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30,
        )

    def test_json_positional_path_outputs_policy_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "input.json"
            synthetic = {"max_parallel_subagents": 5, "enabled_by_default": True, "tiers": [
                {"name": "alpha", "provider": "p", "model": "m/a"},
            ]}
            source.write_text(json.dumps(synthetic), encoding="utf-8")
            before = sorted(p.name for p in directory.iterdir())

            result = self.run_cli(source)

            self.assertEqual(0, result.returncode, result.stderr)
            policy = json.loads(result.stdout)
            self.assertEqual(policy, parse_policy(policy))
            self.assertFalse(policy["enabled"])
            self.assertIn("warning:", result.stderr.lower())
            self.assertEqual(before, sorted(p.name for p in directory.iterdir()))
            self.assertEqual(synthetic, json.loads(source.read_text(encoding="utf-8")))

    def test_yaml_input_flag_uses_safe_loader(self):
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
            result = self.run_cli("--input", source)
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
            result = self.run_cli("--input", source)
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
            result = self.run_cli("--input", source)
            self.assertEqual(2, result.returncode)
            self.assertEqual("", result.stdout)
            self.assertIn("error:", result.stderr.lower())
            self.assertNotIn("CANARY_SECRET", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_invalid_json_and_missing_or_remote_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            broken = directory / "broken.json"
            broken.write_text('{"tiers": [', encoding="utf-8")
            before = sorted(p.name for p in directory.iterdir())

            invalid = self.run_cli(broken)
            self.assertEqual(2, invalid.returncode)
            self.assertEqual("", invalid.stdout)
            self.assertIn("error:", invalid.stderr.lower())
            self.assertNotIn("Traceback", invalid.stderr)

            missing = self.run_cli()
            self.assertEqual(2, missing.returncode)
            self.assertEqual("", missing.stdout)
            self.assertTrue(missing.stderr.strip())

            for remote_path in ("https://example.com/config.yaml", "//server/share/config.json",
                                "\\\\server\\share\\config.json", "\\\\?\\C:\\config.json"):
                remote = self.run_cli(remote_path)
                self.assertEqual(2, remote.returncode, remote_path)
                self.assertEqual("", remote.stdout)
                self.assertIn("error:", remote.stderr.lower())
                self.assertNotIn("Traceback", remote.stderr)

            stdin = self.run_cli("-")
            self.assertEqual(2, stdin.returncode)
            self.assertEqual("", stdin.stdout)
            self.assertIn("error:", stdin.stderr.lower())
            self.assertEqual(before, sorted(p.name for p in directory.iterdir()))


if __name__ == "__main__":
    unittest.main()
