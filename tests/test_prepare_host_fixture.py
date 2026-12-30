"""Exercise host preparation with committed source and real Git patches."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import prepare_host_fixture as prep


def overlay(before, after, name="marker.txt"):
    return (f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n"
            f"@@ -1 +1 @@\n-{before}\n+{after}\n").encode()


class PrepareHostFixtureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo = self.root / "Hermes repo"
        self.repo.mkdir()
        self.git("init", "--quiet", "--template=")
        self.marker = self.repo / "marker.txt"
        self.marker.write_bytes(b"base\n")
        self.git("-c", "core.autocrlf=false", "add", "--", self.marker.name)
        self.commit_fixture("base")
        self.commit = self.git("rev-parse", "HEAD").strip()
        self.tree = self.git("rev-parse", "HEAD^{tree}").strip()
        self.marker.write_bytes(b"later revision\n")
        self.git("-c", "core.autocrlf=false", "add", "--", self.marker.name)
        self.commit_fixture("later revision")
        self.marker.write_bytes(b"uncommitted\n")
        self.scratch = self.repo / "scratch space"
        self.scratch.mkdir()
        self.first, self.second = self.root / "first patch", self.root / "second patch"
        self.third, self.fourth = self.root / "third patch", self.root / "fourth patch"
        self.first.write_bytes(overlay("base", "admission"))
        self.second.write_bytes(overlay("admission", "refusal"))
        self.third.write_bytes(overlay("refusal", "deadline"))
        self.fourth.write_bytes(overlay("deadline", "ordered steps"))
        self.pins = dict(HOST_COMMIT=self.commit, HOST_TREE=self.tree,
                         ADMISSION_SHA256=sha256(self.first.read_bytes()).hexdigest(),
                         REFUSAL_SHA256=sha256(self.second.read_bytes()).hexdigest(),
                         REFUSAL_PATCH=self.second, DEADLINE_PATCH=self.third,
                         DEADLINE_SHA256=sha256(self.third.read_bytes()).hexdigest(), ORDERED_STEPS_PATCH=self.fourth,
                         ORDERED_STEPS_SHA256=sha256(self.fourth.read_bytes()).hexdigest())

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], text=True,
                              check=True, capture_output=True, timeout=60).stdout

    def commit_fixture(self, message):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)

    def invoke(self, *flags, **overrides):
        output, errors = io.StringIO(), io.StringIO()
        with patch.multiple(prep, **(self.pins | overrides)), redirect_stdout(output), redirect_stderr(errors):
            code = prep.main(["--hermes-repo", str(self.repo), "--admission-overlay", str(self.first),
                              "--scratch", str(self.scratch), *flags])
        return code, output.getvalue(), errors.getvalue()

    def assert_refusal(self, result, reason, *, existing=()):
        code, output, errors = result
        self.assertNotEqual(code, 0, (output, errors))
        self.assertEqual(output, "")
        self.assertIn(reason, errors)
        self.assertEqual(list(self.scratch.iterdir()), list(existing))
        self.assertEqual(self.marker.read_bytes(), b"uncommitted\n")

    def test_pinned_commit_and_ordered_patches_ignore_checkout_and_git_env(self):
        with patch.dict(os.environ, {"GIT_DIR": str(self.root / "missing"), "GIT_WORK_TREE": str(self.root)}):
            code, output, errors = self.invoke()
        self.assertEqual(code, 0, errors)
        receipt = json.loads(output)
        self.assertEqual(receipt["hermes_commit"], self.commit)
        self.assertEqual(receipt["hermes_tree"], self.tree)
        self.assertEqual(receipt["overlay_sha256"], {"admission": self.pins["ADMISSION_SHA256"],
                                                      "refusal": self.pins["REFUSAL_SHA256"],
                                                      "deadline": self.pins["DEADLINE_SHA256"],
                                                      "ordered_steps": self.pins["ORDERED_STEPS_SHA256"]})
        archive = subprocess.run(["git", "-C", str(self.repo), "-c", "core.autocrlf=false", "-c", "core.eol=lf",
                                  "-c", "tar.umask=0002", "archive", "--format=tar", self.commit],
                                 check=True, capture_output=True, timeout=60).stdout
        self.assertEqual(receipt["archive_sha256"], sha256(archive).hexdigest())
        target = Path(receipt["host_source"])
        self.assertEqual(target.parent, self.scratch)
        self.assertEqual((target / "marker.txt").read_bytes(), b"ordered steps\n")
        self.assertEqual(self.marker.read_bytes(), b"uncommitted\n")
        self.assertFalse((target / ".git").exists())
        self.git("config", "core.autocrlf", "true")
        self.git("config", "tar.umask", "0077")
        code, output, errors = self.invoke()
        self.assertEqual(code, 0, errors)
        again = json.loads(output)
        self.assertNotEqual(again["host_source"], receipt["host_source"])
        self.assertEqual(again["archive_sha256"], receipt["archive_sha256"])

    def test_patch_application_does_not_discover_enclosing_repo(self):
        self.scratch = self.repo / f"scratch{os.pathsep}space"
        self.scratch.mkdir()
        code, output, errors = self.invoke()
        self.assertEqual(code, 0, errors)
        fixture = Path(json.loads(output)["host_source"])
        self.assertEqual((fixture / "marker.txt").read_bytes(), b"ordered steps\n")
        self.assertEqual(self.marker.read_bytes(), b"uncommitted\n")
        self.assertEqual(list(self.scratch.iterdir()), [fixture])

    def test_parallel_flag_applies_and_reports_all_required_overlays_in_order(self):
        extras = {}
        for before, after, name in (("ordered steps", "outcomes", "BOUND_OUTCOME"),
                                    ("outcomes", "basalt", "BASALT"),
                                    ("basalt", "session slots", "PARALLEL")):
            path = self.root / f"{name}.patch"
            path.write_bytes(overlay(before, after))
            extras.update({f"{name}_PATCH": path, f"{name}_SHA256": sha256(path.read_bytes()).hexdigest()})
        code, output, errors = self.invoke("--parallel-slots", **extras)
        self.assertEqual(code, 0, errors)
        receipt = json.loads(output)
        applied = receipt["overlay_sha256"]
        self.assertEqual(applied["bound_outcomes"], extras["BOUND_OUTCOME_SHA256"])
        self.assertEqual(applied["basalt"], extras["BASALT_SHA256"])
        self.assertEqual(applied["parallel_slots"], extras["PARALLEL_SHA256"])
        self.assertEqual((Path(receipt["host_source"]) / "marker.txt").read_bytes(), b"session slots\n")

    def test_wrong_commit_or_tree_refuses_without_output(self):
        self.assert_refusal(self.invoke(HOST_COMMIT="0" * 40), "pinned Hermes revision")
        self.assert_refusal(self.invoke(HOST_TREE="0" * 40), "pinned Hermes tree")

    def test_provider_guard_applies_last_and_binds_reviewed_bytes(self):
        extras = {}
        for before, after, name in (("ordered steps", "outcomes", "BOUND_OUTCOME"),
                                    ("outcomes", "basalt", "BASALT"),
                                    ("basalt", "session slots", "PARALLEL"),
                                    ("session slots", "provider guard", "PROVIDER_GUARD"),
                                    ("provider guard", "resident identity", "RESIDENT_IDENTITY")):
            path = self.root / f"{name}.patch"
            path.write_bytes(overlay(before, after))
            extras.update({f"{name}_PATCH": path, f"{name}_SHA256": sha256(path.read_bytes()).hexdigest()})
        code, output, errors = self.invoke("--provider-guard", **extras)
        self.assertEqual(code, 0, errors)
        receipt = json.loads(output)
        target = Path(receipt["host_source"])
        self.assertEqual((target / "marker.txt").read_bytes(), b"resident identity\n")
        self.assertEqual(receipt["overlay_sha256"]["provider_guard"], extras["PROVIDER_GUARD_SHA256"])
        self.assertEqual(receipt["overlay_sha256"]["resident_identity"], extras["RESIDENT_IDENTITY_SHA256"])
        extras["PROVIDER_GUARD_PATCH"].write_bytes(b"unexpected bytes")
        self.assert_refusal(self.invoke("--provider-guard", **extras), "provider guard overlay SHA-256", existing=(target,))

    def test_all_overlays_require_exact_bytes(self):
        self.third.write_bytes(self.third.read_bytes() + b"\n")
        self.assert_refusal(self.invoke(), "deadline overlay SHA-256")
        self.second.write_bytes(self.second.read_bytes() + b"\n")
        self.assert_refusal(self.invoke(), "refusal overlay SHA-256")
        self.first.write_bytes(self.first.read_bytes() + b"\n")
        self.assert_refusal(self.invoke(), "admission overlay SHA-256")

    def test_worker_runtime_requires_the_full_session_routing_stack(self):
        with self.assertRaisesRegex(prep.PreparationError, "Worker runtime requires session routing and provider guard"):
            prep.prepare(self.repo, self.first, self.scratch, worker_runtime=True)

    def test_worker_runtime_applies_after_native_goal_and_records_all_three_hashes(self):
        extras = {}
        steps = ("ORDERED_STEPS", "BOUND_OUTCOME", "BASALT", "PARALLEL", "PROVIDER_GUARD",
                 "RESIDENT_IDENTITY", "SESSION_ROUTING", "NATIVE_GOAL", "WORKER_AUTHORITY",
                 "WORKER_AUTHORITY_NO_TOOLS", "WORKER_SUPERVISION")
        def label(name):
            return name.lower().replace("_", " ")

        for before, after in zip(steps, steps[1:]):
            path = self.root / f"{after}.patch"
            data = overlay(label(before), label(after))
            path.write_bytes(data)
            extras.update({f"{after}_PATCH": path, f"{after}_SHA256": sha256(data).hexdigest()})
        flags = ("--worker-runtime", "--provider-guard", "--session-routing")
        code, output, errors = self.invoke(*flags, **extras)
        self.assertEqual(0, code, errors)
        receipt = json.loads(output)
        target = Path(receipt["host_source"])
        self.assertEqual(b"worker supervision\n", (target / "marker.txt").read_bytes())
        for name in steps[-3:]:
            self.assertEqual(extras[f"{name}_SHA256"], receipt["overlay_sha256"][name.lower()])
        extras["WORKER_SUPERVISION_PATCH"].write_bytes(b"unexpected bytes")
        self.assert_refusal(self.invoke(*flags, **extras), "worker supervision overlay SHA-256", existing=(target,))

    def test_failed_final_overlay_does_not_publish_partial_host(self):
        wrong = overlay("unrelated", "deadline")
        self.third.write_bytes(wrong)
        keep = self.scratch / "existing fixture"
        keep.mkdir()
        (keep / "sentinel").write_bytes(b"unchanged\n")
        self.assert_refusal(self.invoke(DEADLINE_SHA256=sha256(wrong).hexdigest()),
                            "deadline overlay apply check", existing=[keep])
        self.assertEqual((keep / "sentinel").read_bytes(), b"unchanged\n")

    def test_local_archive_attributes_cannot_change_fixture_contents(self):
        attributes = self.repo / ".git" / "info" / "attributes"
        attributes.parent.mkdir(exist_ok=True)
        attributes.write_bytes(b"marker.txt export-ignore\n")
        self.assert_refusal(self.invoke(), "info/attributes")
