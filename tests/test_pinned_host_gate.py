"""Pin the release entry point to preparation and the full host check set."""

from contextlib import contextmanager, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import prepare_host_fixture, verify, verify_pinned_host


class PinnedHostGateTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.hermes = base / "hermes"
        self.orchestra = base / "orchestra"
        self.hermes.mkdir()
        self.orchestra.mkdir()
        self.enterContext(patch.object(verify_pinned_host, "ROOT", self.orchestra))
        self.git = self.enterContext(patch.object(verify_pinned_host, "git", return_value=os.fsencode(self.hermes) + b"\n"))

    def test_preparation_and_full_suite_share_only_the_disposable_source(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            existing = scratch / "another-fixture"
            existing.mkdir()
            evidence = io.StringIO()
            staged = None

            def prepare(repo, overlay, run_dir, *, bound_outcomes):
                nonlocal staged
                self.assertTrue(bound_outcomes)
                self.assertEqual((self.hermes, Path("reviewed.patch")), (repo, overlay))
                self.assertEqual(scratch.resolve(), run_dir.parent.resolve())
                staged = run_dir / "prepared"
                staged.mkdir()
                return {"host_source": str(staged), "hermes_commit": "fixture"}

            def verify(source, env, **options):
                self.assertEqual(staged, source)
                self.assertIs(os.environ, env)
                self.assertTrue(source.is_dir())
                self.assertEqual({
                    "classified": True, "bound_start_ipc": True, "bound_start_loopback": True,
                    "timeline_render": True, "rollback_rehearsal": True,
                    "workflow_lifecycle": True, "context_budget": True, "ordered_steps": True,
                    "bound_outcomes": True, "scratch": staged.parent,
                }, options)
                self.assertIn('"hermes_commit": "fixture"', evidence.getvalue())
                return 1

            with (patch.object(verify_pinned_host, "prepare", side_effect=prepare),
                  patch.object(verify_pinned_host, "host_checks", side_effect=verify) as run,
                  redirect_stdout(evidence)):
                self.assertEqual(1, verify_pinned_host.main([*self.args(scratch), "--bound-outcomes"]))
            run.assert_called_once()
            self.assertEqual({existing}, set(scratch.iterdir()))
            self.assertNotIn("PASS pinned-host", evidence.getvalue())

    def test_direct_basalt_lane_requires_the_outcome_overlay(self):
        for name in ("hermes_constants.py", "hermes_cli/plugins.py", "agent/subagents/orchestra_basalt.py",
                     "tests/hermes_cli/test_orchestra_basalt.py"):
            file = self.hermes / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        with (redirect_stdout(io.StringIO()) as evidence,
              patch.object(verify, "_run_fixture_checks", side_effect=AssertionError("incomplete host must not run"))):
            status = verify.host_checks(self.hermes, os.environ, basalt=True)
        self.assertEqual(2, status)
        self.assertIn("NOT VERIFIED host-bound-outcomes", evidence.getvalue())

    def test_basalt_release_lane_requires_distinct_unguarded_host_proof(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as evidence:
            scratch = Path(directory)
            with (patch.object(verify_pinned_host, "prepare", side_effect=[
                    {"host_source": "guarded"}, {"host_source": "unguarded"}]) as prepare,
                  patch.object(verify_pinned_host, "host_checks", return_value=0) as guarded,
                  patch.object(verify_pinned_host, "basalt_unsupported_checks", return_value=1) as unguarded):
                self.assertEqual(1, verify_pinned_host.main([*self.args(scratch), "--parallel-slots"]))
            self.assertEqual([{"bound_outcomes": True, "basalt": True, "parallel_slots": True},
                              {"bound_outcomes": True}], [call.kwargs for call in prepare.call_args_list])
            self.assertEqual((Path("guarded"), os.environ), guarded.call_args.args)
            self.assertEqual((Path("unguarded"), os.environ), unguarded.call_args.args)
            self.assertIn("PREPARED Basalt-unguarded", evidence.getvalue())
            self.assertTrue(evidence.getvalue().endswith("FAIL pinned-host\n"))

    def test_provider_guard_pinned_gate_retains_unguarded_basalt_check(self):
        with (redirect_stdout(io.StringIO()) as evidence,
              patch.object(verify_pinned_host, "prepare", side_effect=[
                  {"host_source": "guarded"}, {"host_source": "unguarded"}]) as prepare,
              patch.object(verify_pinned_host, "host_checks", return_value=0) as guarded,
              patch.object(verify_pinned_host, "basalt_unsupported_checks", return_value=2) as unguarded):
            status = verify_pinned_host.main([*self.args(self.hermes.parent), "--provider-guard"])
        self.assertEqual(2, status)
        self.assertEqual([{"bound_outcomes": True, "basalt": True, "parallel_slots": True, "provider_guard": True},
                          {"bound_outcomes": True}], [call.kwargs for call in prepare.call_args_list])
        self.assertTrue(guarded.call_args.kwargs["provider_guard"])
        self.assertEqual(Path("unguarded"), unguarded.call_args.args[0])
        self.assertTrue(evidence.getvalue().endswith("NOT VERIFIED pinned-host\n"))

    def test_provider_guard_requires_both_real_loopback_modes(self):
        for name in ("hermes_constants.py", "hermes_cli/plugins.py", "agent/subagents/bound_outcome.py",
                     "tests/hermes_cli/test_bound_child_outcome_observation.py", "agent/subagents/orchestra_basalt.py",
                     "tests/hermes_cli/test_orchestra_basalt.py", "agent/subagents/session_slots.py",
                     "tests/hermes_cli/test_orchestra_parallel.py", "agent/subagents/orchestra_provider_readiness.py",
                     "agent/subagents/orchestra_provider_slots.py", "tests/hermes_cli/test_orchestra_resident_identity.py"):
            file = self.hermes / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        seen = []
        residency = []

        def run_check(name, command, env):
            if "basalt-" in name and name != "host-orchestra-basalt-unit":
                residency.append((name, command[-1]))
            if "provider-guard" in name:
                seen.append((name, command[2:]))
                return 2 if name.endswith("-host") else 0
            return 0

        with patch.object(verify, "run_check", side_effect=run_check):
            self.assertEqual(2, verify.host_checks(self.hermes, os.environ, provider_guard=True,
                                                   scratch=self.hermes.parent))
        self.assertEqual([
            (f"host-orchestra-provider-guard-{mode}", ("-m", "scripts.provider_guard_loopback_smoke", "--isolation", mode))
            for mode in ("in_process", "host")
        ], seen)
        self.assertEqual([(f"host-orchestra-basalt-{mode}", "--resident-identity") for mode in ("in_process", "host")],
                         residency)

    def test_worker_runtime_is_required_only_for_the_guarded_host(self):
        with (redirect_stdout(io.StringIO()),
              patch.object(verify_pinned_host, "prepare", side_effect=[
                  {"host_source": "guarded"}, {"host_source": "unguarded"}]) as prepare,
              patch.object(verify_pinned_host, "host_checks", return_value=0) as guarded,
              patch.object(verify_pinned_host, "basalt_unsupported_checks", return_value=0) as unguarded):
            args = [*self.args(self.hermes.parent), "--provider-guard", "--session-routing", "--worker-runtime"]
            self.assertEqual(0, verify_pinned_host.main(args))
        self.assertTrue(prepare.call_args_list[0].kwargs["worker_runtime"])
        self.assertEqual({"bound_outcomes": True, "session_routing": True}, prepare.call_args_list[1].kwargs)
        self.assertTrue(guarded.call_args.kwargs["worker_runtime"])
        self.assertEqual(Path("unguarded"), unguarded.call_args.args[0])

    def test_preparation_failure_is_not_verified_and_does_not_start_checks(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as evidence:
            scratch = Path(directory)
            with (patch.object(verify_pinned_host, "prepare", side_effect=prepare_host_fixture.PreparationError("wrong patch")),
                  patch.object(verify_pinned_host, "host_checks") as run):
                self.assertEqual(2, verify_pinned_host.main(self.args(scratch)))
            run.assert_not_called()
            self.assertEqual([], list(scratch.iterdir()))
        self.assertIn("NOT VERIFIED pinned-host (wrong patch)", evidence.getvalue())

    def test_cleanup_failure_cannot_hide_a_failed_check_or_report_a_pass(self):
        @contextmanager
        def cleanup_fails(**_):
            yield "synthetic-fixture"
            raise OSError("cleanup failed")

        for completed_status, expected_status in ((0, 2), (1, 1), (2, 2)):
            with (self.subTest(status=completed_status), redirect_stdout(io.StringIO()) as evidence,
                  patch.object(verify_pinned_host.tempfile, "TemporaryDirectory", cleanup_fails),
                  patch.object(verify_pinned_host, "prepare", return_value={"host_source": "fixture"}),
                  patch.object(verify_pinned_host, "host_checks", return_value=completed_status)):
                self.assertEqual(expected_status, verify_pinned_host.main(self.args(self.hermes.parent)))
                self.assertEqual("FAIL pinned-host" if expected_status == 1 else "NOT VERIFIED pinned-host",
                                 evidence.getvalue().splitlines()[-1])

    def test_scratch_inside_either_checkout_is_rejected_before_creating_files(self):
        for checkout in (self.orchestra, self.hermes):
            scratch = checkout / "scratch"
            scratch.mkdir()
            with (self.subTest(checkout=checkout), patch.object(verify_pinned_host, "prepare") as prepare,
                  patch.object(verify_pinned_host.tempfile, "TemporaryDirectory",
                               side_effect=AssertionError("must not create a fixture inside a checkout")) as temporary,
                  redirect_stdout(io.StringIO()) as evidence):
                self.assertEqual(2, verify_pinned_host.main(self.args(scratch)))
            temporary.assert_not_called()
            prepare.assert_not_called()
            self.assertIn("outside the source checkouts", evidence.getvalue())

    def test_resolves_scratch_alias_before_checking_the_boundary(self):
        alias = self.hermes.parent / "scratch-alias"
        try:
            alias.symlink_to(self.hermes, target_is_directory=True)
        except (OSError, NotImplementedError):
            if os.name != "nt":
                self.skipTest("directory symlinks are not available")
            result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(self.hermes)],
                                    capture_output=True, timeout=60)
            if result.returncode != 0:
                self.skipTest("directory symlinks and junctions are not available")
            self.addCleanup(alias.rmdir)
        with patch.object(verify_pinned_host, "prepare") as prepare, redirect_stdout(io.StringIO()):
            self.assertEqual(2, verify_pinned_host.main(self.args(alias)))
        prepare.assert_not_called()

    def test_refuses_a_hermes_subdirectory_as_the_repo_boundary(self):
        self.git.return_value = os.fsencode(self.hermes.parent) + b"\n"
        with (patch.object(verify_pinned_host.tempfile, "TemporaryDirectory",
                           side_effect=AssertionError("must not create a fixture before validating repo root")),
              redirect_stdout(io.StringIO()) as evidence):
            self.assertEqual(2, verify_pinned_host.main(self.args(self.hermes.parent)))
        self.assertIn("Point --hermes-repo at the root", evidence.getvalue())

    def args(self, scratch):
        return ["--hermes-repo", str(self.hermes), "--admission-overlay", "reviewed.patch", "--scratch", str(scratch)]
