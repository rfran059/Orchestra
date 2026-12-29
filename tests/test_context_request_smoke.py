"""Protect isolation and verdicts of the offline request-context gate."""

from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import context_request_smoke as smoke, verify


class ContextSmokeIsolationTests(unittest.TestCase):
    def test_failed_run_preserves_existing_temp_home_and_cleans_only_its_own_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            host = root / "host"
            (host / "hermes_cli").mkdir(parents=True)
            (host / "hermes_constants.py").touch()
            (host / "hermes_cli" / "plugins.py").touch()
            existing = root / "orchestra-context-request-smoke"
            existing.mkdir()
            sentinel = existing / "another-run.txt"
            sentinel.write_text("keep", encoding="utf-8")

            def fail_child(argv, *, cwd, **_):
                self.assertTrue(sentinel.is_file(), "The verifier removed someone else's temp home.")
                self.assertEqual("keep", sentinel.read_text(encoding="utf-8"))
                self.assertNotEqual(existing, Path(cwd))
                self.assertTrue(Path(cwd).is_relative_to(root))
                return subprocess.CompletedProcess(argv, 1, stderr="fixture failed")

            with (patch.object(smoke.tempfile, "gettempdir", return_value=str(root)),
                  patch.object(smoke.subprocess, "run", side_effect=fail_child) as child,
                  redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO())):
                self.assertEqual(1, smoke.main(["--host-source", str(host)]))
            child.assert_called_once()
            self.assertIn("FAIL context-request-smoke disabled", output.getvalue())
            self.assertEqual({host, existing}, set(root.iterdir()))
            self.assertEqual("keep", sentinel.read_text(encoding="utf-8"))

    def test_next_scenario_does_not_reuse_or_remove_the_previous_home(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            host = root / "host"
            (host / "hermes_cli").mkdir(parents=True)
            (host / "hermes_constants.py").touch()
            (host / "hermes_cli" / "plugins.py").touch()
            homes = []

            def execute_scenario(argv, *, cwd, env, **_):
                home = Path(cwd)
                self.assertEqual(str(home), env["HERMES_HOME"])
                self.assertTrue(home.is_relative_to(root))
                self.assertFalse(list(home.iterdir()))
                if homes:
                    self.assertNotEqual(homes[0], home)
                    self.assertEqual("keep", (homes[0] / "in-use").read_text(encoding="utf-8"))
                    return subprocess.CompletedProcess(argv, 1, stderr="fixture stop")
                homes.append(home)
                (home / "in-use").write_text("keep", encoding="utf-8")
                Path(argv[argv.index("--result") + 1]).write_text('{"requests": []}', encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0)

            with (patch.object(smoke.tempfile, "gettempdir", return_value=str(root)),
                  patch.object(smoke.subprocess, "run", side_effect=execute_scenario),
                  redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO())):
                self.assertEqual(1, smoke.main(["--host-source", str(host)]))
            self.assertIn("FAIL context-request-smoke enabled", output.getvalue())
            self.assertEqual({host}, set(root.iterdir()))

    def test_child_refuses_to_prepare_a_nonempty_home(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            config = home / "config.yaml"
            config.write_bytes(b"existing config\n")
            with self.assertRaisesRegex(ValueError, "empty"):
                smoke.prepare_home("disabled", home)
            self.assertEqual(b"existing config\n", config.read_bytes())


class ContextBudgetTests(unittest.TestCase):
    def setUp(self):
        self.delta = {"messages_plus_tools_bytes": 2048, "tools_bytes": 768}
        self.names = {"disabled": ["tool_call"], "enabled": ["tool_call"]}
        self.catalog = {"route": "tool_call", "content_bytes": 896}
        self.report = {"comparisons": {
            "disabled_to_enabled": {"sizes": {"delta": self.delta}, "tool_names": self.names},
            "invocation_request_1_to_request_2": {"catalog": self.catalog},
        }}

    def test_limits_are_inclusive_and_overages_fail_independently(self):
        self.assertTrue(all(smoke.validate_budget(self.report).values()))
        for metrics, key, check in (
            (self.delta, "messages_plus_tools_bytes", "initial request growth within budget"),
            (self.delta, "tools_bytes", "top-level tool schema growth within budget"),
            (self.catalog, "content_bytes", "workflow catalog result within budget"),
        ):
            with self.subTest(key=key):
                metrics[key] += 1
                checks = smoke.validate_budget(self.report)
                self.assertEqual([check], [name for name, passed in checks.items() if not passed])
                metrics[key] -= 1

    def test_catalog_must_stay_deferred_even_if_it_fits_the_budget(self):
        self.catalog["route"] = "direct"
        self.assertIs(smoke.validate_budget(self.report)["workflow tool remains deferred"], False)
        self.catalog["route"] = "tool_call"
        self.names["enabled"].append("unexpected_resident_tool")
        self.assertIs(smoke.validate_budget(self.report)["workflow tool remains deferred"], False)

    def test_verifier_requires_host_and_does_not_enable_the_budget_by_default(self):
        with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as exit_code:
            verify.main(["--context-budget"])
        self.assertEqual(2, exit_code.exception.code)
        self.assertIn("--context-budget requires --host-source", error.getvalue())

        with tempfile.TemporaryDirectory() as temp:
            host = Path(temp).resolve()
            (host / "hermes_cli").mkdir()
            (host / "hermes_constants.py").touch()
            (host / "hermes_cli" / "plugins.py").touch()
            args = ["--host-source", str(host)]
            with patch.object(verify, "run_check", return_value=0) as run:
                self.assertEqual(0, verify.main(args))
                self.assertNotIn("host-context-budget", [call.args[0] for call in run.call_args_list])
                run.reset_mock()
                self.assertEqual(0, verify.main([*args, "--context-budget"]))
        [(name, argv, env)] = [call.args for call in run.call_args_list if call.args[0] == "host-context-budget"]
        self.assertEqual("host-context-budget", name)
        self.assertEqual(("-m", "scripts.context_request_smoke", "--host-source", str(host), "--require-budget"),
                         argv[-5:])
        self.assertEqual(str(host), env["PYTHONPATH"])
