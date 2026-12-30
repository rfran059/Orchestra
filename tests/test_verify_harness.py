import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class VerifyHarnessTests(unittest.TestCase):
    def test_declared_suite_leaves_time_after_python_discovery(self):
        from scripts.project_workflow import plan_check_suite
        from scripts.verify import PORTABLE_PYTHON_TIMEOUT

        plan = plan_check_suite(ROOT / ".orchestra/check-suite.json")
        verifier, = (check for check in plan["checks"] if "scripts/verify.py" in check["argv"])
        self.assertIn("--require-react", verifier["argv"])
        self.assertIn("--require-api", verifier["argv"])
        self.assertGreaterEqual(verifier["timeout"], PORTABLE_PYTHON_TIMEOUT + 300)

    def test_workflow_overview_comparison_ignores_clock_but_not_policy_or_audit(self):
        from engine.state import Brief, State
        from scripts.workflow_lifecycle_smoke import _same_overview_state

        with tempfile.TemporaryDirectory() as directory:
            tick = 1700000000
            state = State(Path(directory) / "state.sqlite3", clock=lambda: tick)
            state.save_policy(0, {"enabled": False})
            before = state.overview()
            state.preview_route(Brief.parse_scenario({"brief_bytes": 512}))
            tick += 1
            after = state.overview()
            self.assertEqual(1700000001, after["admissions_as_of"])
            self.assertTrue(_same_overview_state(before, after))

            state.save_policy(after["revision"], {"enabled": False, "max_parallel": 3})
            changed = state.overview()
            self.assertFalse(_same_overview_state(after, changed))
            self.assertFalse(_same_overview_state(after, {**after, "events": changed["events"]}))

    @unittest.skipUnless(shutil.which("node"), "Node fixture unavailable")
    def test_required_react_fixture_errors_preserve_independent_failures(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name, content in {
                "react/index.js": "exports.useEffect = exports.useReducer = exports.useRef = () => {};",
                "react/jsx-runtime.js": "exports.jsx = (_, props) => props.children; exports.jsxs = exports.jsx;",
                "react-dom/server.node.js": "exports.renderToStaticMarkup = require('./renderer.cjs');",
            }.items():
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(content, encoding="utf-8")
            rendered_test = ("desktop-react-tests", ("node", "--test", "tests/desktop.real-react.test.mjs"))
            for independent_result, expected in ((0, 2), (1, 1)):
                checks = (("independent", (sys.executable, "-c", f"raise SystemExit({independent_result})")),
                          rendered_test)
                with (self.subTest(independent_result=independent_result),
                      patch.dict(os.environ, ORCHESTRA_REACT_ROOT=str(root)),
                      patch("scripts.verify.PORTABLE_CHECKS", checks), contextlib.redirect_stdout(io.StringIO()) as output):
                    self.assertEqual(expected, main(["--require-react"]), output.getvalue())
                self.assertIn("NOT VERIFIED desktop-react-tests", output.getvalue())
                self.assertNotIn("PASS desktop-react-tests", output.getvalue())
                self.assertIn(("FAIL" if independent_result else "PASS") + " independent", output.getvalue())

    def test_transport_check_rejects_empty_or_skipped_suite(self):
        from scripts.verify import host_checks, run_check

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for name in ("hermes_constants.py", "hermes_cli/plugins.py", "agent/subagents/bound_start.py",
                         "tests/__init__.py", "tests/hermes_cli/__init__.py", "tests/hermes_cli/test_bound_child_launch.py",
                         "tests/hermes_cli/test_bound_named_child_runtime.py"):
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            transport = source / "tests/hermes_cli/test_plugin_host_deadline.py"

            def isolate_transport(name, argv, env):
                return run_check(name, argv, env) if name == "host-bound-start-transport" else 0

            real_run = subprocess.run

            def capture_transport(*args, **kwargs):
                return real_run(*args, **kwargs, capture_output=True, text=True)

            for body, expected in (("", 2), ("self.skipTest('unavailable')", 2),
                                   ("pass\n def test_missing(self): self.skipTest('unavailable')", 2),
                                   ("self.fail('regression')", 1), ("pass", 0)):
                text = f"import unittest\nclass Fixture(unittest.TestCase):\n def test_check(self): {body}\n" if body else ""
                transport.write_text(text, encoding="utf-8")
                with (self.subTest(body=body), patch("scripts.verify.run_check", side_effect=isolate_transport),
                      patch("scripts.verify.subprocess.run", side_effect=capture_transport),
                      contextlib.redirect_stdout(io.StringIO()) as output):
                    actual = host_checks(source, os.environ, bound_start_ipc=True)
                    self.assertEqual(expected, actual, output.getvalue())
                    self.assertEqual(expected == 0, "PASS host-bound-start-transport" in output.getvalue())

    def test_host_timeline_renderer_reports_missing_react_as_incomplete(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            command = (sys.executable, "-B", "-c",
                       "from pathlib import Path; import sys; "
                       "from scripts.host_registration_smoke import _render_timeline; "
                       "home = Path(sys.argv[1]); _render_timeline(home, home / 'plugin.js', {})",
                       str(home))
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=35,
                                    env={**os.environ, "ORCHESTRA_REACT_ROOT": ""})
            self.assertEqual(2, result.returncode, result.stdout + result.stderr)
            self.assertIn("NOT VERIFIED host-timeline-render", result.stdout + result.stderr)
            self.assertFalse((home / "timeline-snapshot.json").exists())

    def test_host_home_cleanup_preserves_failures_and_never_passes(self):
        from scripts.verify import host_checks

        @contextlib.contextmanager
        def cleanup_fails(**_):
            yield "synthetic-host-home"
            raise OSError("cleanup failed")

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli/plugins.py").touch()
            for status, expected in ((0, 2), (1, 1), (2, 2)):
                with (self.subTest(status=status), patch("scripts.verify.tempfile.TemporaryDirectory", cleanup_fails),
                      patch("scripts.verify.run_checks", return_value=status), contextlib.redirect_stdout(io.StringIO()) as output):
                    self.assertEqual(expected, host_checks(source, os.environ))
                self.assertIn("host fixture home could not be cleaned up", output.getvalue())

    def test_portable_home_cleanup_preserves_failures_and_never_passes(self):
        from scripts.verify import main

        @contextlib.contextmanager
        def cleanup_fails(**_):
            yield "synthetic-portable-home"
            raise OSError("cleanup failed")

        for status, expected in ((0, 2), (1, 1), (2, 2)):
            with (self.subTest(status=status), patch("scripts.verify.tempfile.TemporaryDirectory", cleanup_fails),
                  patch("scripts.verify.run_checks", return_value=status), contextlib.redirect_stdout(io.StringIO()) as output):
                self.assertEqual(expected, main([]))
            self.assertIn("portable fixture home could not be cleaned up", output.getvalue())

    def test_explicit_host_scratch_owns_home_and_child_temp_paths(self):
        from scripts.verify import host_checks

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source, scratch, ambient = (root / name for name in ("host", "scratch", "ambient"))
            (source / "hermes_cli").mkdir(parents=True)
            (source / "hermes_cli/plugins.py").touch()
            (source / "hermes_constants.py").touch()
            scratch.mkdir()
            ambient.mkdir()
            sentinel = ambient / "keep"
            sentinel.touch()

            def check(_, env):
                home = Path(env["HERMES_HOME"])
                self.assertEqual(scratch, home.parent)
                self.assertTrue(home.is_dir())
                for name in ("HOME", "USERPROFILE", "HERMES_MANAGED_DIR", "TMPDIR", "TEMP", "TMP"):
                    self.assertEqual(home, Path(env[name]))
                return 0

            with (patch("scripts.verify.tempfile.gettempdir", return_value=str(ambient)),
                  patch("scripts.verify.run_checks", side_effect=check) as run):
                self.assertEqual(0, host_checks(source, os.environ, scratch=scratch))
            run.assert_called_once()
            self.assertEqual([], list(scratch.iterdir()))
            self.assertEqual([sentinel], list(ambient.iterdir()))

    def test_requested_bound_start_gate_requires_the_host_patch(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()) as output:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            self.assertEqual(2, main(["--host-source", str(source), "--bound-start-gate"]))
        self.assertIn("NOT VERIFIED host-bound-start-gate", output.getvalue())

    def test_requested_bound_start_ipc_requires_the_transport_fixture(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()) as output:
            source = Path(directory)
            for relative in ("hermes_constants.py", "hermes_cli/plugins.py", "agent/subagents/bound_start.py",
                             "tests/hermes_cli/test_bound_child_launch.py",
                             "tests/hermes_cli/test_bound_named_child_runtime.py"):
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.assertEqual(2, main(["--host-source", str(source), "--bound-start-ipc"]))
        self.assertIn("NOT VERIFIED host-bound-start-ipc", output.getvalue())

    def test_invalid_host_source_is_not_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts" / "verify.py"),
                 "--host-source", directory], cwd=ROOT, capture_output=True,
                text=True, timeout=60,
            )
        self.assertEqual(2, result.returncode)
        self.assertIn("NOT VERIFIED", result.stdout)
        self.assertIn("Hermes checkout", result.stdout)

    def test_missing_host_source_is_not_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "no-checkout"
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts" / "verify.py"),
                 "--host-source", str(missing)], cwd=ROOT, capture_output=True,
                text=True, timeout=60,
            )
            self.assertFalse(missing.exists())
        self.assertEqual(2, result.returncode)
        self.assertIn("NOT VERIFIED host checks", result.stdout)

    def test_unittest_driver_refuses_empty_and_all_skipped_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "test_example.py"
            for source, expected in (
                (None, 2),
                ("@unittest.skip('fixture')\nclass Probe(unittest.TestCase):\n def test_case(self): pass\n", 2),
                ("class Probe(unittest.TestCase):\n def test_case(self): self.skipTest('fixture')\n", 2),
                ("class Probe(unittest.TestCase):\n def test_case(self): self.assertEqual(1, 2)\n", 1),
                ("class Probe(unittest.TestCase):\n def test_case(self): self.assertEqual(1, 1)\n", 0),
            ):
                with self.subTest(source=source):
                    if source is not None:
                        fixture.write_text("import unittest\n" + source, encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, "-B", "-m", "scripts.run_unittest", directory],
                        cwd=ROOT, capture_output=True, text=True, timeout=60,
                    )
                    self.assertEqual(expected, result.returncode, result.stderr)
                    if expected == 2:
                        self.assertIn("no Python tests ran without skipping", result.stderr)

    def test_python_suite_timeout_allows_measured_local_run(self):
        from scripts.verify import run_check

        with patch("scripts.verify.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as launched, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, run_check("python-tests", ("python",), os.environ.copy()))
            self.assertEqual(0, run_check("dashboard-api", ("python",), os.environ.copy()))
            self.assertEqual(0, run_check("python-tests", ("python",), os.environ.copy(), timeout=12))
        self.assertEqual([1800, 300, 12], [call.kwargs["timeout"] for call in launched.call_args_list])

    def test_release_deadline_leaves_room_for_portable_companion_checks(self):
        from scripts.verify_candidate_release import run_lane

        with tempfile.TemporaryDirectory() as directory, \
                patch("scripts.verify_candidate_release.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as launched, \
                contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            for lane in ("portable", "host", "package"):
                self.assertEqual(f"{lane}.log", run_lane(root, root, lane, ("python",), os.environ.copy()))
        self.assertEqual([2100, 1200, 1200], [call.kwargs["timeout"] for call in launched.call_args_list])

    def test_only_incomplete_checks_leave_run_not_verified(self):
        from scripts.verify import run_checks, UNITTEST

        def capture_suite(*args, **kwargs):
            return real_run(*args, **kwargs, capture_output=True)

        real_run = subprocess.run
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()) as output, \
                patch("scripts.verify.subprocess.run", side_effect=capture_suite):
            checks = (("empty-suite", (*UNITTEST[:-1], directory)),)
            self.assertEqual(2, run_checks(checks, os.environ.copy()))
        self.assertIn("NOT VERIFIED empty-suite", output.getvalue())

    def test_project_smoke_exit_two_is_incomplete_not_failed(self):
        from scripts.verify import BOUND_START_CHECK, BOUND_START_IPC_CHECKS, PYTHON, REGISTRATION, run_checks

        checks = (BOUND_START_CHECK, BOUND_START_IPC_CHECKS[1],
                  ("host-context-budget", (*PYTHON, "-m", "scripts.context_request_smoke", "--require-budget")),
                  ("host-registration-ipc", (*REGISTRATION, "--isolation", "host", "--timeline-render")),
                  ("host-bound-start-loopback-host", (*PYTHON, "-m", "scripts.bound_start_loopback_smoke",
                                                     "--isolation", "host", "--timeline-render")),
                  ("host-workflow-lifecycle", (*PYTHON, "-m", "scripts.workflow_lifecycle_smoke")))
        with patch("scripts.verify.subprocess.run", return_value=subprocess.CompletedProcess([], 2)), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(2, run_checks(checks, os.environ))
        for name, _ in checks:
            self.assertIn(f"NOT VERIFIED {name}", output.getvalue())

    def test_failure_takes_priority_over_incomplete_but_external_exit_two_stays_failed(self):
        from scripts.verify import BOUND_START_CHECK, run_checks

        checks = (BOUND_START_CHECK, ("desktop-syntax", ("node", "--check", "desktop/plugin.js")))
        with patch("scripts.verify.subprocess.run", return_value=subprocess.CompletedProcess([], 2)), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(1, run_checks(checks, os.environ))
        self.assertIn("NOT VERIFIED host-bound-start-gate", output.getvalue())
        self.assertIn("FAIL desktop-syntax (exit 2)", output.getvalue())

    def test_required_suite_rejects_partial_coverage_even_when_other_tests_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "test_fixture.py").write_text(
                "import unittest\nclass Fixture(unittest.TestCase):\n"
                " def test_pass(self): self.assertEqual(1, 1)\n"
                " def test_skip(self): self.skipTest('dependency unavailable')\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", "-m", "scripts.run_unittest", directory, "--require-all"],
                cwd=ROOT, capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("NOT VERIFIED: not every required Python test passed", result.stderr)

    def test_required_api_suite_cannot_pass_when_dashboard_dependencies_are_missing(self):
        from scripts.verify import main, run_check

        real_run = subprocess.run

        def captured_child(*args, **kwargs):
            return real_run(*args, **kwargs, capture_output=True)

        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "fastapi.py").write_text(
                "raise ModuleNotFoundError('fixture: FastAPI unavailable', name='fastapi')\n", encoding="utf-8")

            def run_api_only(name, argv, env):
                if name not in {"dashboard-api", "dashboard-activity-api"}:
                    return 0  # only the dedicated gate is under test
                return run_check(name, argv, {**env, "PYTHONPATH": directory})

            with patch("scripts.verify.run_check", side_effect=run_api_only), \
                    patch("scripts.verify.subprocess.run", side_effect=captured_child), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(2, main(["--require-api"]))
        self.assertIn("NOT VERIFIED dashboard-api", output.getvalue())
        self.assertIn("NOT VERIFIED dashboard-activity-api", output.getvalue())

    def test_check_classifies_failed_commands_and_unavailable_executables(self):
        from scripts.verify import run_check

        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(output):
            env = os.environ.copy()
            self.assertEqual(0, run_check("green", [sys.executable, "-c", "pass"], env))
            self.assertEqual(1, run_check("red", [sys.executable, "-c", "raise SystemExit(7)"], env))
            self.assertEqual(2, run_check("missing", [str(Path(directory) / "missing-exe")], env))
            self.assertEqual(2, run_check("timeout", [sys.executable, "-c", "import time; time.sleep(10)"],
                                          env, timeout=0.05))
        for expected in ("PASS green", "FAIL red (exit 7)", "NOT VERIFIED missing", "NOT VERIFIED timeout"):
            self.assertIn(expected, output.getvalue())

    def test_project_brief_advisory_warns_above_5000_bytes_without_blocking_checks(self):
        from scripts.verify import main

        for size, warned in ((4999, False), (5000, False), (5001, True), (20001, True)):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                # Use multibyte text to distinguish the repository's byte target from Hermes's character limit.
                (root / "AGENTS.md").write_bytes("é".encode() * (size // 2) + b" " * (size % 2))
                output = io.StringIO()
                with patch("scripts.verify.ROOT", root), patch("scripts.verify.run_check", return_value=0) as run, \
                        contextlib.redirect_stdout(output):
                    self.assertEqual(0, main([]))
                self.assertIn("python-tests", [call.args[0] for call in run.call_args_list])
                self.assertEqual(warned, "ADVISORY AGENTS.md" in output.getvalue())
                if warned:
                    self.assertIn(f"{size} bytes exceeds the 5000-byte target", output.getvalue())

    def test_portable_always_runs_all_checks_and_ignores_inherited_host_toggle(self):
        from scripts.verify import main

        output = io.StringIO()
        with patch.dict(os.environ, {"ORCHESTRA_HOST_SMOKE": "1", "HERMES_HOME": "active-home",
                                     "PYTHONPATH": "old-source", "ORCHESTRA_TEST_SECRET": "fixture",
                                     "ORCHESTRA_REACT_ROOT": "explicit-react"}, clear=True), \
                patch("scripts.verify.run_check", side_effect=[1, 2, 0, 0, 0]) as run, \
                contextlib.redirect_stdout(output):
            self.assertEqual(1, main([]))
        self.assertEqual(["python-tests", "tool-schema-lint", "desktop-syntax", "desktop-tests", "desktop-react-tests"],
                         [call.args[0] for call in run.call_args_list])
        self.assertIn("-v", run.call_args_list[0].args[1], "portable evidence must name Python skips")
        self.assertEqual((sys.executable, "-B", "-m", "scripts.lint_tool_schema"), run.call_args_list[1].args[1])
        for call in run.call_args_list:
            env = call.args[2]
            for key in ("ORCHESTRA_HOST_SMOKE", "PYTHONPATH", "ORCHESTRA_TEST_SECRET"):
                self.assertTrue(key not in env, f"unexpected child environment key: {key}")
            self.assertNotEqual("active-home", env.get("HERMES_HOME"))
            self.assertEqual("explicit-react", env["ORCHESTRA_REACT_ROOT"])
        self.assertIn("Hermes host not verified", output.getvalue())

    def test_host_checks_use_explicit_source_and_disposable_home(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            homes = []

            def inspect(name, argv, env):
                home = Path(env["HERMES_HOME"])
                homes.append(home)
                self.assertTrue(home.is_dir())
                self.assertNotEqual(home, source)
                self.assertNotEqual(str(home), os.environ.get("HERMES_HOME"))
                self.assertEqual(str(source.resolve()), env["PYTHONPATH"])
                self.assertEqual("0", env["HERMES_ENABLE_PROJECT_PLUGINS"])
                self.assertEqual("1", env["ORCHESTRA_HOST_SMOKE"])
                self.assertEqual("1", env["HERMES_DISABLE_LAZY_INSTALLS"])
                self.assertEqual("1", env["UV_OFFLINE"])
                for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMPDIR"):
                    self.assertEqual(str(home), env[key])
                self.assertNotIn("ORCHESTRA_TEST_SECRET", env)
                self.assertNotIn("PYTHONOPTIMIZE", env)
                return 0

            with patch.dict(os.environ, {"ORCHESTRA_TEST_SECRET": "fixture", "PYTHONOPTIMIZE": "1"}), \
                    patch("scripts.verify.run_check", side_effect=inspect) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, main(["--host-source", str(source)]))
            self.assertEqual([
                "host-tests", "host-hermes-dependency-afk", "host-hermes-dependency-major-plan",
                "host-hermes-dependency-guard-policy", "host-hermes-dependency-workflow-judge-store",
                "host-hermes-dependency-workflow-store", "host-registration", "host-registration-ipc",
            ], [call.args[0] for call in run.call_args_list])
            self.assertEqual(("--isolation", "host"), run.call_args.args[1][-2:])
            self.assertTrue(all(home == homes[0] for home in homes))
            self.assertFalse(homes[0].exists())

    def test_timeline_render_is_opt_in_and_only_extends_the_registration_checks(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            with patch.dict(os.environ, {"ORCHESTRA_REACT_ROOT": "explicit-react",
                                         "ORCHESTRA_TIMELINE_SNAPSHOT": "not-a-fixture"}), \
                    patch("scripts.verify.run_check", return_value=0) as run:
                self.assertEqual(0, main(["--host-source", str(source), "--timeline-render"]))
            checks = {name: (argv, env) for name, argv, env in (call.args for call in run.call_args_list)}
            self.assertNotIn("--timeline-render", checks["host-tests"][0])
            for name in ("host-registration", "host-registration-ipc"):
                argv, env = checks[name]
                self.assertEqual("--timeline-render", argv[-1])
                self.assertEqual("explicit-react", env["ORCHESTRA_REACT_ROOT"])
                self.assertNotIn("ORCHESTRA_TIMELINE_SNAPSHOT", env)

    def test_rollback_rehearsal_requires_an_explicit_host(self):
        from scripts.verify import main

        with patch("scripts.verify.run_checks") as run, contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as error:
                main(["--rollback-rehearsal"])
        self.assertEqual(2, error.exception.code)
        self.assertIn("--rollback-rehearsal requires --host-source", output.getvalue())
        run.assert_not_called()

    def test_rollback_rehearsal_extends_both_baseline_registration_modes(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            with patch("scripts.verify.run_check", return_value=0) as run:
                self.assertEqual(0, main(["--host-source", str(source), "--classified-admission", "--rollback-rehearsal"]))
        enabled = {name for name, argv, _ in (call.args for call in run.call_args_list) if "--rollback-rehearsal" in argv}
        self.assertEqual({"host-registration", "host-registration-ipc"}, enabled)

    def test_bound_start_loopback_requires_an_explicit_host(self):
        from scripts.verify import main

        with patch("scripts.verify.run_checks") as run, contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as error:
                main(["--bound-start-loopback"])
        self.assertEqual(2, error.exception.code)
        self.assertIn("--bound-start-loopback requires --host-source", output.getvalue())
        run.assert_not_called()

    def test_bound_start_loopback_runs_each_isolation_mode_in_the_host_fixture(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            with patch.dict(os.environ, {"ORCHESTRA_LOOPBACK_CREDENTIAL": "caller-fixture"}), \
                    patch("scripts.verify.run_check", return_value=0) as run:
                self.assertEqual(0, main(["--host-source", str(source), "--bound-start-loopback"]))
        loopback = [(argv[-2:], env) for name, argv, env in (call.args for call in run.call_args_list)
                    if name.startswith("host-bound-start-loopback-")]
        self.assertEqual([("--isolation", "in_process"), ("--isolation", "host")], [argv for argv, _ in loopback])
        for _, env in loopback:
            self.assertEqual(str(source.resolve()), env["PYTHONPATH"])
            self.assertNotIn("ORCHESTRA_LOOPBACK_CREDENTIAL", env)

    def test_combined_loopback_and_timeline_flags_join_the_checks_in_both_modes(self):
        from scripts.verify import main

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "hermes_constants.py").touch()
            (source / "hermes_cli").mkdir()
            (source / "hermes_cli" / "plugins.py").touch()
            with patch("scripts.verify.run_check", return_value=0) as run:
                self.assertEqual(0, main(["--host-source", str(source), "--bound-start-loopback", "--timeline-render"]))
        loopback = [argv[-3:] for name, argv, _ in (call.args for call in run.call_args_list)
                    if name.startswith("host-bound-start-loopback-")]
        self.assertEqual([("--isolation", "in_process", "--timeline-render"),
                          ("--isolation", "host", "--timeline-render")], loopback)
