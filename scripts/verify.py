"""Run Orchestra's checkout checks without loading a live Hermes profile."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PROJECT_BRIEF_ADVISORY_BYTES = 5000
# A complete Windows run took 880 s and a second hit the old 900 s ceiling.
# This is a suite deadline; individual test and host limits are unchanged.
PORTABLE_PYTHON_TIMEOUT = 1800
PYTHON = (sys.executable, "-B")
UNITTEST_DRIVER = (*PYTHON, "-m", "scripts.run_unittest")
UNITTEST = (*UNITTEST_DRIVER, "tests")
REACT_CHECK = "desktop-react-tests"
REACT_FILES = ("react/index.js", "react/jsx-runtime.js", "react-dom/server.node.js")
PORTABLE_CHECKS = (
    ("python-tests", (*UNITTEST, "-v")),
    ("tool-schema-lint", (*PYTHON, "-m", "scripts.lint_tool_schema")),
    ("desktop-syntax", ("node", "--check", "desktop/plugin.js")),
    ("desktop-tests", ("node", "--test", "tests/desktop.test.mjs")),
    (REACT_CHECK, ("node", "--test", "tests/desktop.real-react.test.mjs")),
)
API_CHECKS = (
    ("dashboard-api", (*UNITTEST, "-p", "test_policy_readback.py", "--require-all")),
    ("dashboard-activity-api", (*UNITTEST, "-p", "test_activity_readback.py", "--require-all")),
    ("dashboard-route-activity-api", (*UNITTEST, "-p", "test_activity_api.py", "--require-all")),
    ("dashboard-projects-api", (*UNITTEST, "-p", "test_projects_api.py", "--require-all")),
)
REGISTRATION = (*PYTHON, "scripts/host_registration_smoke.py")
HOST_HERMES_DEPENDENCY_TESTS = (
    ("afk", "test_afk.py"),
    ("major-plan", "test_major_plan.py"),
    ("guard-policy", "test_provider_guard_policy.py"),
    ("workflow-judge-store", "test_workflow_judge_store.py"),
    ("workflow-store", "test_workflow_store.py"),
)
HOST_HERMES_DEPENDENCY_CHECKS = tuple(
    (f"host-hermes-dependency-{label}", (*UNITTEST, "-p", pattern, "--require-all", "-v"))
    for label, pattern in HOST_HERMES_DEPENDENCY_TESTS
)
HOST_CHECKS = (
    ("host-tests", (*UNITTEST, "-p", "test_host_smoke.py", "-v")),
    *HOST_HERMES_DEPENDENCY_CHECKS,
    ("host-registration", REGISTRATION),
    ("host-registration-ipc", (*REGISTRATION, "--isolation", "host")),
)
CLASSIFIED_CHECKS = (
    ("host-classified-admission", (*REGISTRATION, "--classified-admission")),
    ("host-classified-admission-ipc", (*REGISTRATION, "--classified-admission", "--isolation", "host")),
)
BOUND_START_CHECK = ("host-bound-start-gate", (*PYTHON, "-m", "scripts.bound_start_gate_smoke"))
ORDERED_STEPS = (*PYTHON, "-m", "scripts.ordered_steps_smoke")
BOUND_START_IPC_CHECKS = (
    ("host-bound-start-transport", (*UNITTEST_DRIVER, "--module", "tests.hermes_cli.test_plugin_host_deadline",
                                   "--require-all", "-v")),
    ("host-bound-start-ipc", (*PYTHON, "-m", "scripts.bound_start_ipc_smoke")),
)
CONTEXT_SMOKE = (*PYTHON, "-m", "scripts.context_request_smoke")
BOUND_START_LOOPBACK = (*PYTHON, "-m", "scripts.bound_start_loopback_smoke")
WORKFLOW_LIFECYCLE = (*PYTHON, "-m", "scripts.workflow_lifecycle_smoke")
PROVIDER_GUARD_SMOKE = (*PYTHON, "-m", "scripts.provider_guard_loopback_smoke")
PROVIDER_GUARD_CHECKS = tuple(
    (f"host-orchestra-provider-guard-{mode}", (*PROVIDER_GUARD_SMOKE, "--isolation", mode))
    for mode in ("in_process", "host")
)
RESIDENT_IDENTITY_CHECK = ("host-orchestra-resident-identity-unit", (*UNITTEST_DRIVER, "--module",
                           "tests.hermes_cli.test_orchestra_resident_identity", "--require-all", "-v"))
SESSION_ROUTING_MODULE = "tests.agent.subagents.test_session_routing_host"
SESSION_ROUTING_CHECK = ("host-orchestra-session-routing-unit", (*UNITTEST_DRIVER, "--module",
                         SESSION_ROUTING_MODULE, "--require-all", "-v"))
PLAN_JUDGE_CHECKS = tuple(
    (f"host-orchestra-plan-judge-{mode}",
     (*PYTHON, "-m", "scripts.plan_judge_host_smoke", "--isolation", mode, "--require-native-auto-resume"))
    for mode in ("in_process", "host")
)
# Exit 2 means missing coverage only for these project-owned runners.
INCOMPLETE_COMMANDS = (UNITTEST_DRIVER, BOUND_START_CHECK[1], BOUND_START_IPC_CHECKS[1][1], CONTEXT_SMOKE,
                       REGISTRATION, BOUND_START_LOOPBACK, WORKFLOW_LIFECYCLE, ORDERED_STEPS, PROVIDER_GUARD_SMOKE)
BOUND_START_LOOPBACK_CHECKS = tuple(
    (f"host-bound-start-loopback-{isolation}", (*BOUND_START_LOOPBACK, "--isolation", isolation))
    for isolation in ("in_process", "host")
)
# Only OS process/navigation settings cross into the check subprocesses.
OS_ENV_KEYS = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PROGRAMDATA"}


def fixture_environment(env, home):
    result = {key: value for key, value in env.items() if key.upper() in OS_ENV_KEYS}
    result.update(dict.fromkeys(
        ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HERMES_HOME", "HERMES_MANAGED_DIR",
         "TMPDIR", "TMP", "TEMP"), home,
    ))
    return result


class ReactFixtureUnavailable(RuntimeError):
    """The required renderer dependency could not be exercised."""


def probe_react(react, env, *, cwd, output=None):
    """Load the renderer's dependency graph without running product code."""
    program = (
        "const [react, jsx, server] = process.argv.slice(1);"
        "require(react);"
        "const markup = require(server).renderToStaticMarkup(require(jsx).jsx('span', {children: 'ready'}));"
        "if (markup !== '<span>ready</span>' || typeof require('node:module').registerHooks !== 'function')"
        "  process.exit(1);"
    )
    try:
        result = subprocess.run(("node", "-e", program, *(str(react / name) for name in REACT_FILES)),
                                cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReactFixtureUnavailable(f"Could not load the React fixture ({type(exc).__name__})") from exc
    if result.returncode:
        raise ReactFixtureUnavailable("The React fixture could not render in this Node runtime")


def probe_checkout_react(env):
    explicit = env.get("ORCHESTRA_REACT_ROOT")
    if explicit == "":
        raise ReactFixtureUnavailable("ORCHESTRA_REACT_ROOT is empty")
    react = ROOT / (explicit if explicit is not None else "tests/react/node_modules")
    probe_react(react, env, cwd=ROOT)


def run_check(name, argv, env, *, timeout=None):
    print(f"RUN  {name}", flush=True)
    if timeout is None:
        # Full discovery includes hundreds of Git and interpreter subprocesses.
        timeout = PORTABLE_PYTHON_TIMEOUT if name == "python-tests" else 300
    if name == REACT_CHECK and env.get("ORCHESTRA_REQUIRE_REACT") == "1":
        try:
            probe_checkout_react(env)
        except ReactFixtureUnavailable as exc:
            print(f"NOT VERIFIED {name} ({exc})", flush=True)
            return 2
    try:
        result = subprocess.run(argv, cwd=ROOT, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"NOT VERIFIED {name} (timed out)", flush=True)
        return 2
    except OSError as error:
        print(f"NOT VERIFIED {name} (could not start: {type(error).__name__})", flush=True)
        return 2
    if result.returncode == 2 and any(tuple(argv[:len(prefix)]) == prefix for prefix in INCOMPLETE_COMMANDS):
        print(f"NOT VERIFIED {name} (required coverage did not run)", flush=True)
        return 2
    if result.returncode:
        print(f"FAIL {name} (exit {result.returncode})", flush=True)
        return 1
    print(f"PASS {name}", flush=True)
    return 0


def run_checks(checks, env):
    results = [run_check(name, argv, env) for name, argv in checks]
    if 1 in results:
        return 1
    return 2 if 2 in results else 0


def advise_project_brief():
    try:
        size = (ROOT / "AGENTS.md").stat().st_size
    except OSError:
        return
    if size > PROJECT_BRIEF_ADVISORY_BYTES:
        print(f"ADVISORY AGENTS.md: {size} bytes exceeds the {PROJECT_BRIEF_ADVISORY_BYTES}-byte target. "
              "Keep it concise where practical, but retain context agents need to work safely and correctly.",
              flush=True)


def _run_fixture_checks(lane, checks, env, overrides, *, scratch=None):
    result = None
    try:
        with tempfile.TemporaryDirectory(prefix="orchestra-verify-", dir=scratch) as home:
            fixture_env = fixture_environment(env, home)
            fixture_env.update(overrides)
            result = run_checks(checks, fixture_env)
    except OSError as error:
        reason = "used" if result is None else "cleaned up"
        print(f"NOT VERIFIED {lane} fixture home could not be {reason} ({type(error).__name__})", flush=True)
        return 1 if result == 1 else 2
    return result


def _host_fixture_environment(source):
    return dict(HERMES_ENABLE_PROJECT_PLUGINS="0", ORCHESTRA_HOST_SMOKE="1",
                HERMES_DISABLE_LAZY_INSTALLS="1", UV_OFFLINE="1", PYTHONPATH=str(source))


def worker_runtime_check(source, env, *, scratch=None):
    """Exercise sealed children and the check-in lifecycle without a pytest dependency."""
    try:
        with tempfile.TemporaryDirectory(prefix="orchestra-worker-runtime-", dir=scratch) as directory:
            home = Path(directory)
            persona, profile, tmp = (home / name for name in ("persona", "profile", "tmp"))
            for folder in (persona, profile, tmp):
                folder.mkdir()
            isolated = fixture_environment(env, str(persona))
            isolated.update(dict.fromkeys(("HERMES_HOME", "HERMES_MANAGED_DIR"), str(profile)))
            isolated.update(dict.fromkeys(("TMPDIR", "TMP", "TEMP"), str(tmp)))
            isolated.update(_host_fixture_environment(source))
            isolated["ORCHESTRA_REQUIRE_WORKER_RUNTIME"] = "1"
            return run_check("host-orchestra-worker-runtime",
                             (*UNITTEST, "-p", "test_work_mode_host.py", "--require-all", "-v"), isolated)
    except OSError as error:
        print(f"NOT VERIFIED host-orchestra-worker-runtime ({type(error).__name__})", flush=True)
        return 2


def basalt_unsupported_checks(source, env, *, scratch):
    """Prove that the pinned admission host without the guard cannot launch Basalt."""
    checks = tuple((f"host-orchestra-basalt-unsupported-{mode}", (*PYTHON, "-m", "scripts.basalt_loopback_smoke",
                                                                "--isolation", mode, "--unsupported"))
                   for mode in ("in_process", "host"))
    return _run_fixture_checks("Basalt-unguarded", checks, env, _host_fixture_environment(source), scratch=scratch)


def host_checks(source, env, *, classified=False, bound_start=False, bound_start_ipc=False,
                bound_start_loopback=False, timeline_render=False, rollback_rehearsal=False,
                workflow_lifecycle=False, context_budget=False, ordered_steps=False, bound_outcomes=False,
                basalt=False, parallel_slots=False, provider_guard=False, session_routing=False, worker_runtime=False,
                scratch=None):
    parallel_slots = parallel_slots or provider_guard
    basalt = basalt or parallel_slots
    bound_outcomes = bound_outcomes or basalt
    try:
        source = source.resolve(strict=True)
        valid = (source / "hermes_constants.py").is_file() and (source / "hermes_cli" / "plugins.py").is_file()
    except (OSError, RuntimeError):
        valid = False
    if not valid:
        print("NOT VERIFIED host checks (point --host-source at a Hermes checkout)", flush=True)
        return 2
    if (bound_start or bound_start_ipc or ordered_steps) and not all((source / path).is_file() for path in (
            "agent/subagents/bound_start.py", "tests/hermes_cli/test_bound_child_launch.py",
            "tests/hermes_cli/test_bound_named_child_runtime.py")):
        print("NOT VERIFIED host-bound-start-gate (the disposable Hermes gate patch and fixtures are required)",
              flush=True)
        return 2
    if bound_start_ipc and not (source / "tests/hermes_cli/test_plugin_host_deadline.py").is_file():
        print("NOT VERIFIED host-bound-start-ipc (the disposable Hermes transport fixture is required)",
              flush=True)
        return 2
    if bound_outcomes and not all((source / path).is_file() for path in (
            "agent/subagents/bound_outcome.py", "tests/hermes_cli/test_bound_child_outcome_observation.py")):
        print("NOT VERIFIED host-bound-outcomes (the disposable Hermes observation patch is required)", flush=True)
        return 2
    if basalt and not all((source / path).is_file() for path in (
            "agent/subagents/orchestra_basalt.py", "tests/hermes_cli/test_orchestra_basalt.py")):
        print("NOT VERIFIED host-orchestra-basalt (the disposable Hermes Basalt guard patch is required)", flush=True)
        return 2
    if parallel_slots and not all((source / path).is_file() for path in (
            "agent/subagents/session_slots.py", "tests/hermes_cli/test_orchestra_parallel.py")):
        print("NOT VERIFIED host-orchestra-parallel (the disposable Hermes session-slot guard is required)", flush=True)
        return 2
    if provider_guard and not all((source / path).is_file() for path in (
            "agent/subagents/orchestra_provider_readiness.py", "agent/subagents/orchestra_provider_slots.py",
            "tests/hermes_cli/test_orchestra_resident_identity.py")):
        print("NOT VERIFIED host-orchestra-provider-guard (the provider and resident identity overlays are required)", flush=True)
        return 2
    if session_routing and not (source / "tests" / "agent" / "subagents" / "test_session_routing_host.py").is_file():
        print("NOT VERIFIED host-orchestra-session-routing (the isolated session-routing overlay is required)", flush=True)
        return 2
    if worker_runtime:
        if not session_routing or not provider_guard:
            print("NOT VERIFIED host-orchestra-worker-runtime (session routing and provider guard are required)",
                  flush=True)
            return 2
        result = worker_runtime_check(source, env, scratch=scratch)
        if result != 0:
            return result
    classified_checks = tuple((name, (*argv, "--session-routing") if session_routing else argv)
                              for name, argv in CLASSIFIED_CHECKS)
    checks = (*HOST_CHECKS, *classified_checks) if classified or session_routing else HOST_CHECKS
    if timeline_render:
        checks = tuple((name, (*argv, "--timeline-render") if argv[:len(REGISTRATION)] == REGISTRATION else argv)
                       for name, argv in checks)
    if rollback_rehearsal:
        checks = tuple((name, (*argv, "--rollback-rehearsal")
                        if name in {"host-registration", "host-registration-ipc"} else argv)
                       for name, argv in checks)
    if bound_start or bound_start_ipc or ordered_steps:
        checks = (*checks, BOUND_START_CHECK)
    if bound_start_ipc:
        checks = (*checks, *BOUND_START_IPC_CHECKS)
    loopback_flags = ("--timeline-render",) if timeline_render else ()
    if bound_start_loopback:
        checks = (*checks, *((name, (*argv, *loopback_flags)) for name, argv in BOUND_START_LOOPBACK_CHECKS))
    if bound_outcomes:
        checks = (*checks, ("host-bound-outcome-observation", (*UNITTEST_DRIVER, "--module",
                   "tests.hermes_cli.test_bound_child_outcome_observation", "--require-all", "-v")),
                  ("host-bound-outcome-storage", (*UNITTEST, "-p", "test_bound_child_outcomes.py", "--require-all")),
                  *((f"host-bound-outcomes-{isolation}", (*BOUND_START_LOOPBACK, "--isolation", isolation,
                                                          "--observe-outcomes", *loopback_flags))
                    for isolation in ("in_process", "host")))
    if workflow_lifecycle:
        checks = (*checks, ("host-workflow-lifecycle", WORKFLOW_LIFECYCLE))
    if basalt:
        residency_flags = ("--resident-identity",) if provider_guard else ()
        checks = (*checks, ("host-orchestra-basalt-unit", (*UNITTEST_DRIVER, "--module",
                   "tests.hermes_cli.test_orchestra_basalt", "--require-all", "-v")),
                  *((f"host-orchestra-basalt-{mode}", (*PYTHON, "-m", "scripts.basalt_loopback_smoke", "--isolation", mode,
                                                       *residency_flags))
                    for mode in ("in_process", "host")))
    if parallel_slots:
        checks = (*checks, ("host-orchestra-parallel-unit", (*UNITTEST_DRIVER, "--module",
                   "tests.hermes_cli.test_orchestra_parallel", "--require-all", "-v")),
                  *((f"host-orchestra-parallel-{mode}", (*PYTHON, "-m", "scripts.parallel_loopback_smoke", "--isolation", mode))
                    for mode in ("in_process", "host")))
    if provider_guard:
        checks = (*checks, RESIDENT_IDENTITY_CHECK, *PROVIDER_GUARD_CHECKS)
    if session_routing:
        checks = (*checks, SESSION_ROUTING_CHECK,
                  ("host-orchestra-native-goal-unit", (*UNITTEST_DRIVER, "--module",
                   "tests.hermes_cli.test_plugin_native_goal", "--require-all", "-v")))
    if worker_runtime:
        checks = (*checks, *PLAN_JUDGE_CHECKS)
    if context_budget:
        checks = (*checks, ("host-context-budget", (*CONTEXT_SMOKE,
                                                   "--host-source", str(source), "--require-budget")))

    overrides = _host_fixture_environment(source)
    if worker_runtime:
        overrides["ORCHESTRA_REQUIRE_WORKER_RUNTIME"] = "1"
    if ordered_steps:
        checks = (*checks, ("host-ordered-steps", ORDERED_STEPS))
        overrides["ORCHESTRA_ORDERED_STEPS_SMOKE"] = "1"
    if (timeline_render or workflow_lifecycle) and "ORCHESTRA_REACT_ROOT" in env:
        overrides["ORCHESTRA_REACT_ROOT"] = env["ORCHESTRA_REACT_ROOT"]
    return _run_fixture_checks("host", checks, env, overrides, scratch=scratch)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--host-source", type=Path, metavar="CHECKOUT",
                      help="run isolated integration checks against an explicit Hermes checkout")
    mode.add_argument("--require-react", action="store_true",
                      help="require a working React fixture; unavailable coverage returns exit 2")
    parser.add_argument("--require-api", action="store_true",
                        help="require authenticated dashboard API tests in the portable run")
    parser.add_argument("--classified-admission", action="store_true",
                        help="also require isolated v2 admissions over the experimental host bridge")
    parser.add_argument("--bound-start-gate", action="store_true",
                        help="also require the experimental host launch gate with the real Orchestra ledger")
    parser.add_argument("--bound-start-ipc", action="store_true",
                        help="also require the experimental launch gate and separate plugin-host smoke")
    parser.add_argument("--bound-start-loopback", action="store_true",
                        help="require real child HTTP transport to a synthetic loopback endpoint in both isolation modes")
    parser.add_argument("--timeline-render", action="store_true",
                        help="render authenticated host audit snapshots using checkout React fixtures")
    parser.add_argument("--rollback-rehearsal", action="store_true",
                        help="verify restoring the previous backend in disposable host fixtures")
    parser.add_argument("--workflow-lifecycle", action="store_true",
                        help="verify workflow evidence through the Hermes tool, operator CLI, and React views")
    parser.add_argument("--context-budget", action="store_true",
                        help="require deferred workflow tools and bounded request growth on the host fixture")
    parser.add_argument("--bound-outcomes", action="store_true",
                        help="require scoped worker outcome observations against a patched Hermes checkout")
    parser.add_argument("--ordered-steps", action="store_true",
                        help="require ordered steps validation and bound admission against a patched Hermes checkout")
    parser.add_argument("--basalt", action="store_true", help="verify the Basalt launch guard against a patched host")
    parser.add_argument("--parallel-slots", action="store_true", help="verify live session slots and the Basalt guard")
    parser.add_argument("--provider-guard", action="store_true", help="verify the provider guard and prerequisite overlays")
    parser.add_argument("--session-routing", action="store_true", help="verify trusted per-chat routing in both isolation modes")
    parser.add_argument("--worker-runtime", action="store_true", help="verify sealed worker access and supervision")
    args = parser.parse_args(argv)
    if args.classified_admission and args.host_source is None:
        parser.error("--classified-admission requires --host-source")
    if args.bound_start_gate and args.host_source is None:
        parser.error("--bound-start-gate requires --host-source")
    if args.bound_start_ipc and args.host_source is None:
        parser.error("--bound-start-ipc requires --host-source")
    if args.bound_start_loopback and args.host_source is None:
        parser.error("--bound-start-loopback requires --host-source")
    if args.timeline_render and args.host_source is None:
        parser.error("--timeline-render requires --host-source")
    if args.rollback_rehearsal and args.host_source is None:
        parser.error("--rollback-rehearsal requires --host-source")
    if args.workflow_lifecycle and args.host_source is None:
        parser.error("--workflow-lifecycle requires --host-source")
    if args.context_budget and args.host_source is None:
        parser.error("--context-budget requires --host-source")
    if args.bound_outcomes and args.host_source is None:
        parser.error("--bound-outcomes requires --host-source")
    if args.ordered_steps and args.host_source is None:
        parser.error("--ordered-steps requires --host-source")
    if args.basalt and args.host_source is None:
        parser.error("--basalt requires --host-source")
    if args.parallel_slots and args.host_source is None:
        parser.error("--parallel-slots requires --host-source")
    if args.provider_guard and args.host_source is None:
        parser.error("--provider-guard requires --host-source")
    if args.session_routing and args.host_source is None:
        parser.error("--session-routing requires --host-source")
    if args.worker_runtime and not (args.host_source and args.session_routing and args.provider_guard):
        parser.error("--worker-runtime requires --host-source, --session-routing, and --provider-guard")
    if args.host_source is not None:
        if args.require_api:
            parser.error("--require-api is a portable check; it cannot be used with --host-source")
        return host_checks(args.host_source, os.environ, classified=args.classified_admission,
                           bound_start=args.bound_start_gate, bound_start_ipc=args.bound_start_ipc,
                           bound_start_loopback=args.bound_start_loopback,
                           timeline_render=args.timeline_render, rollback_rehearsal=args.rollback_rehearsal,
                           workflow_lifecycle=args.workflow_lifecycle, context_budget=args.context_budget,
                           bound_outcomes=args.bound_outcomes, ordered_steps=args.ordered_steps, basalt=args.basalt,
                           parallel_slots=args.parallel_slots, provider_guard=args.provider_guard,
                           session_routing=args.session_routing, worker_runtime=args.worker_runtime)
    print("Portable checks only; Hermes host not verified. Suite skips remain visible below.", flush=True)
    advise_project_brief()
    overrides = {}
    if "ORCHESTRA_REACT_ROOT" in os.environ:
        overrides["ORCHESTRA_REACT_ROOT"] = os.environ["ORCHESTRA_REACT_ROOT"]
    if args.require_react:
        overrides["ORCHESTRA_REQUIRE_REACT"] = "1"
    checks = (*PORTABLE_CHECKS, *API_CHECKS) if args.require_api else PORTABLE_CHECKS
    return _run_fixture_checks("portable", checks, os.environ, overrides)


if __name__ == "__main__":
    raise SystemExit(main())
