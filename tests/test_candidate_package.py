"""Exercise the candidate gate against committed blobs and two independent copies."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_candidate_package.py"
PAYLOAD = {
    "__init__.py": b"from .engine import register\n",
    "plugin.yaml": b"name: orchestra\n",
    "engine/__init__.py": b"def register(ctx): pass\n",
    "dashboard/manifest.json": b"{}\n",
    "desktop/plugin.js": b"export default { id: 'orchestra' }\n",
    "desktop/assets/icon.bin": b"\x00\xff",
    "skills/workflow/SKILL.md": b"# Workflow\n",
}


class CandidatePackageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo, self.installed, self.desktop = (root / name for name in ("repo", "installed", "desktop-copy"))
        self.repo.mkdir()
        self.git("init", "--quiet")
        for name, data in PAYLOAD.items():
            self.write(self.repo / name, data)
            self.write(self.installed / name, data)
            if name.startswith("desktop/"):
                self.write(self.desktop / name.removeprefix("desktop/"), data)
        self.write(self.desktop / ".hermes-package.json", b"{}\n")
        self.git("-c", "core.autocrlf=false", "add", "--", *PAYLOAD)
        self.commit = self.commit_fixture("first reviewed candidate")

    def commit_fixture(self, subject):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                 "commit", "--quiet", "-m", subject)
        return self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True, timeout=60).stdout

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def verify(self, commit=None, *, env=None, readback=None):
        extra = [] if readback is None else ["--loader-readback", str(readback)]
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--repo", str(self.repo),
                               "--commit", self.commit if commit is None else commit,
                               "--installed-package", str(self.installed), "--desktop-copy", str(self.desktop), *extra],
                              capture_output=True, text=True, timeout=60, env=env)

    def assert_refused(self, result, message):
        self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertNotIn("PASS", result.stdout)
        self.assertIn(message, result.stderr)

    def test_explicit_commit_not_dirty_worktree_is_the_reference(self):
        self.write(self.repo / "desktop/plugin.js", b"different dirty checkout\n")
        result = self.verify()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn(self.commit, result.stdout)

    def test_local_git_environment_does_not_override_explicit_repo(self):
        result = self.verify(env={**os.environ, "GIT_DIR": str(self.repo / "missing-metadata")})
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn(self.commit, result.stdout)

    def test_refuses_abbreviated_revision_or_ref_name(self):
        for revision in (self.commit[:12], "HEAD"):
            with self.subTest(revision=revision):
                self.assert_refused(self.verify(commit=revision), "full commit ID")

    def test_installed_runtime_and_the_actual_desktop_copy_are_independent(self):
        self.write(self.desktop / "plugin.js", b"stale renderer copy\n")
        self.assert_refused(self.verify(), "Desktop copy: differs: plugin.js")
        self.write(self.desktop / "plugin.js", PAYLOAD["desktop/plugin.js"])
        self.write(self.installed / "engine/__init__.py", b"stale runtime\n")
        self.assert_refused(self.verify(), "installed package: differs: engine/__init__.py")

    def test_refuses_extra_runtime_bytes_and_root_desktop_shadow(self):
        for name in ("engine/__pycache__/cached.pyc", "plugin.js"):
            with self.subTest(name=name):
                path = self.installed / name
                self.write(path, b"unexpected executable bytes")
                self.assert_refused(self.verify(), f"installed package: unexpected: {name}")
                path.unlink()
                if path.parent.name == "__pycache__":
                    path.parent.rmdir()

    def test_refuses_missing_entrypoint_and_desktop_asset_mismatch(self):
        path = self.installed / "__init__.py"
        path.unlink()
        self.assert_refused(self.verify(), "installed package: missing: __init__.py")
        self.write(path, PAYLOAD["__init__.py"])
        self.write(self.desktop / "assets/icon.bin", b"\x00\x01")
        self.assert_refused(self.verify(), "Desktop copy: differs: assets/icon.bin")

    def test_refuses_matching_file_reached_through_a_link(self):
        path = self.desktop / "plugin.js"
        path.unlink()
        try:
            path.symlink_to(self.installed / "desktop/plugin.js")
        except (NotImplementedError, PermissionError, OSError) as exc:
            if sys.platform == "win32" and getattr(exc, "winerror", None) in {5, 1314}:
                self.skipTest("Windows symlink privilege unavailable")
            raise
        self.assert_refused(self.verify(), "Desktop copy: link or reparse point: plugin.js")

    def test_refuses_symlink_mode_in_reviewed_git_tree_on_any_platform(self):
        oid = self.git("hash-object", "-w", "--", "desktop/plugin.js").strip()
        self.git("update-index", "--cacheinfo", f"120000,{oid},desktop/plugin.js")
        commit = self.commit_fixture("commit a symlink-mode entry")
        self.assert_refused(self.verify(commit=commit), "contains a nonstandard entry")

    def test_refuses_two_arguments_that_point_at_the_same_desktop_copy(self):
        shutil.rmtree(self.desktop)
        self.desktop = self.installed / "desktop"
        self.assert_refused(self.verify(), "separate Desktop copy")

    def readback(self, *, agent=None, desktop=None, source=None):
        record = {
            "schema": 1,
            "agent": {
                "isolation": "in_process", "manifest_root": str(self.installed),
                "module_file": str(self.installed / "__init__.py"), "enabled": True,
                "load_error": None, "tool_registered": True, "hook_registered": True,
                **(agent or {}),
            },
            "desktop": {"file": str(self.desktop / "plugin.js"), "status": "loaded", **(desktop or {})},
        }
        path = self.repo.parent / "readback.json"
        self.write(path, json.dumps(record).encode())
        self.write(self.desktop / ".hermes-package.json", json.dumps({
            "package": self.installed.name, "source": str(source or self.installed / "desktop"),
        }).encode())
        return path

    def test_observed_paths_and_registration_match_the_reviewed_package(self):
        result = self.verify(readback=self.readback())
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("supplied loader readback", result.stdout)

    def test_byte_equality_does_not_override_wrong_origins_or_registration(self):
        for changes, diagnostic in (
            ({"agent": {"manifest_root": str(self.repo)}}, "agent manifest root"),
            ({"agent": {"module_file": str(self.repo / "__init__.py")}}, "agent module file"),
            ({"agent": {"hook_registered": False}}, "agent registration"),
            ({"agent": {"load_error": "error"}}, "agent registration"),
            ({"desktop": {"file": str(self.installed / "desktop/plugin.js")}}, "Desktop loader file"),
            ({"desktop": {"status": "disabled"}}, "Desktop registration"),
            ({"source": self.repo / "desktop"}, "Desktop marker source"),
        ):
            with self.subTest(changes=changes):
                result = self.verify(readback=self.readback(**changes))
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assert_refused(result, diagnostic)

    def test_hosted_acknowledgment_and_missing_marker_are_not_readback(self):
        result = self.verify(readback=self.readback(agent={"isolation": "host", "module_file": None}))
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        self.assert_refused(result, "in-process")
        path = self.readback()
        (self.desktop / ".hermes-package.json").unlink()
        result = self.verify(readback=path)
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        self.assert_refused(result, "Desktop marker")

    def test_ambiguous_readback_is_not_verified(self):
        path = self.readback()
        self.write(path, b'{"schema":2,' + path.read_bytes()[1:])
        result = self.verify(readback=path)
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        self.assert_refused(result, "loader readback")
