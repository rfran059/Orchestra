"""Contract for the checkout-only acceptance entry point."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.hermes = self.scratch / "hermes"
        self.hermes.mkdir()
        self.overlay = self.scratch / "reviewed overlay.patch"
        self.react = self.scratch / "react dependencies"

    def args(self, scratch=None):
        return ["--hermes-repo", str(self.hermes), "--admission-overlay", str(self.overlay),
                "--react-root", str(self.react), "--scratch", str(scratch or self.scratch)]

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", "scripts.verify_acceptance", *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def test_cli_help_describes_inputs_and_exclusions(self):
        result = self.cli("--help")
        self.assertEqual(0, result.returncode, result.stderr)
        for text in ("--hermes-repo", "--admission-overlay", "--scratch", "--react-root", "--host-python",
                     "native"):
            self.assertIn(text, result.stdout)

    def test_missing_scratch_has_explicit_unverified_verdicts(self):
        result = self.cli(*self.args(self.scratch / "missing"))
        self.assertEqual(2, result.returncode, result.stderr)
        data = json.loads(result.stdout.splitlines()[-1])
        self.assertEqual("not_verified", data["verdict"])
        self.assertEqual({"portable_api_react": "not_verified", "pinned_host": "not_verified"}, data["lanes"])

    def test_refuses_scratch_inside_hermes_checkout(self):
        result = self.cli(*self.args(self.hermes))
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("outside both source checkouts", result.stdout)
        self.assertEqual([], list(self.hermes.iterdir()))

    def test_delegates_both_required_lanes_without_inheriting_profile_or_provider_state(self):
        from scripts import verify_acceptance

        host_python = Path(sys.executable).resolve()
        homes = []

        def observe(command, *, cwd, env):
            self.assertEqual(ROOT, cwd)
            self.assertEqual(0, len({"OPENAI_API_KEY", "PYTHONPATH", "HTTP_PROXY"} & env.keys()))
            self.assertEqual(str(self.react), env["ORCHESTRA_REACT_ROOT"])
            home = Path(env["HERMES_HOME"])
            self.assertTrue(home.is_dir())
            self.assertTrue(home.is_relative_to(self.scratch))
            self.assertEqual(str(home), env["TMP"])
            homes.append(home)
            if len(homes) == 1:
                self.assertEqual((sys.executable, "-B", "-E", "-s", "scripts/verify.py", "--require-react",
                                  "--require-api"), command)
            else:
                self.assertEqual((str(host_python), "-B", "-E", "-s", "-m", "scripts.verify_pinned_host",
                                  "--hermes-repo", str(self.hermes), "--admission-overlay", str(self.overlay),
                                  "--scratch", str(self.scratch), "--parallel-slots"), command)
            return subprocess.CompletedProcess(command, 0)

        output = io.StringIO()
        with (patch.dict(os.environ, OPENAI_API_KEY="unused", PYTHONPATH="foreign", HTTP_PROXY="foreign",
                         HERMES_HOME=str(self.hermes)),
              patch.object(verify_acceptance.subprocess, "run", side_effect=observe), redirect_stdout(output)):
            self.assertEqual(0, verify_acceptance.main(self.args() + ["--host-python", str(host_python)]))
        self.assertEqual(2, len(set(homes)))
        self.assertFalse(any(home.exists() for home in homes))
        report = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(1, report["schema"])
        self.assertEqual("pass", report["verdict"])
        self.assertEqual({"portable_api_react": "pass", "pinned_host": "pass"}, report["lanes"])
        self.assertEqual({"native_desktop": "not_exercised", "real_providers": "not_exercised"},
                         report["coverage_exclusions"])

    def test_candidate_receipt_rejects_a_missing_or_wrong_parallel_overlay(self):
        from scripts.verify_candidate_release import NotVerified, host_identity

        log = self.scratch / "host.log"
        digests = {key: "a" * 64 for key in ("admission", "refusal", "deadline", "ordered_steps")}
        digests.update(bound_outcomes="b" * 64, basalt="c" * 64)
        record = {"hermes_commit": "d" * 40, "hermes_tree": "e" * 40, "archive_sha256": "f" * 64,
                  "overlay_sha256": digests}
        record["host_source"] = "guarded-source"
        unguarded = {**record, "host_source": "unguarded-source", "overlay_sha256": {
            name: digest for name, digest in digests.items() if name != "basalt"}}
        kwargs = {"outcome_digest": "b" * 64, "basalt_digest": "c" * 64, "parallel_digest": "1" * 64}

        def read(negative, lanes=("in_process", "host")):
            lines = ["PREPARED pinned-host " + json.dumps(record)]
            if negative is not None:
                lines.append("PREPARED Basalt-unguarded " + json.dumps(negative))
            lines.extend(f"PASS host-orchestra-basalt-unsupported-{mode}" for mode in lanes)
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return host_identity(log, **kwargs)

        with self.assertRaises(NotVerified):
            read(unguarded)
        digests["parallel_slots"] = "2" * 64
        with self.assertRaises(NotVerified):
            read(unguarded)
        digests["parallel_slots"] = "1" * 64
        for negative, lanes in ((None, ("in_process", "host")),
                                ({**unguarded, "overlay_sha256": digests}, ("in_process", "host")),
                                ({**unguarded, "host_source": record["host_source"]}, ("in_process", "host")),
                                ({**unguarded, "archive_sha256": "0" * 64}, ("in_process", "host")),
                                (unguarded, ("in_process",))):
            with self.subTest(negative=negative, lanes=lanes), self.assertRaises(NotVerified):
                read(negative, lanes)
        self.assertEqual({key: value for key, value in record.items() if key != "host_source"}, read(unguarded))

    def test_failed_lane_beats_missing_coverage_without_short_circuit(self):
        from scripts import verify_acceptance

        for statuses in ((1, 2), (2, 1), (2, 0), (0, 9)):
            with (self.subTest(statuses=statuses),
                  patch.object(verify_acceptance.subprocess, "run", side_effect=[
                      subprocess.CompletedProcess([], status) for status in statuses]) as run,
                  redirect_stdout(io.StringIO()) as output):
                self.assertEqual(1 if 1 in statuses else 2, verify_acceptance.main(self.args()))
                self.assertEqual(2, run.call_count)
                report = json.loads(output.getvalue().splitlines()[-1])
                self.assertNotEqual("pass", report["verdict"])
                self.assertEqual([{0: "pass", 1: "fail"}.get(code, "not_verified") for code in statuses],
                                 [report["lanes"][name] for name in ("portable_api_react", "pinned_host")])

    def test_cannot_start_host_does_not_erase_portable_pass(self):
        from scripts import verify_acceptance

        with (patch.object(verify_acceptance.subprocess, "run",
                           side_effect=[subprocess.CompletedProcess([], 0), FileNotFoundError()]),
              redirect_stdout(io.StringIO()) as output):
            self.assertEqual(2, verify_acceptance.main(self.args()))
        report = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual({"portable_api_react": "pass", "pinned_host": "not_verified"}, report["lanes"])
