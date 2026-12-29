"""Exercise the standalone draft generator against real local Git repositories."""

import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py"


class ReleaseNotesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "test repo"
        self.repo.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "--quiet", "--object-format=sha1")
        self.git("config", "user.name", "Release Notes Test")
        self.git("config", "user.email", "notes@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.base = self.commit()

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, capture_output=True, check=True
        )
        return result.stdout.decode("utf-8").strip()

    def commit(self):
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", "Fixture commit")
        return self.git("rev-parse", "HEAD")

    def fragment(self, name, content):
        path = self.repo / ".orchestra" / "changes" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def notes(self, base=None, candidate=None):
        args = [sys.executable, "-B", str(SCRIPT), "--repo", str(self.repo)]
        if base is not None:
            args.extend(("--base", base))
        if candidate is not None:
            args.extend(("--candidate", candidate))
        return subprocess.run(args, env=self.env, capture_output=True, check=False)

    def test_draft_uses_only_candidate_additions_in_path_order(self):
        deleted = self.fragment("deleted.md", b"Deleted fragment\n")
        self.fragment("old.md", b"Unchanged fragment\n")
        self.fragment("edited.md", b"Old text\n")
        base = self.commit()
        deleted.unlink()
        self.fragment("edited.md", b"Edited text\n")
        self.fragment("z-last.md", b"Last item.\n")
        self.fragment("a-first.md", "Café fixes.\r\n".encode())
        transient = self.fragment("transient.md", b"Removed before candidate\n")
        self.commit()
        transient.unlink()
        candidate = self.commit()
        self.fragment("late.md", b"Later committed fragment\n")
        self.commit()
        self.fragment("a-first.md", b"Staged text instead\n")
        self.git("add", "--all")
        self.fragment("z-last.md", b"Dirty text instead\n")
        self.fragment("untracked.md", b"Untracked fragment\n")
        before = self.git("status", "--porcelain")

        result = self.notes(base, candidate)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        expected = (
            f"# Draft release notes\n\nBase: `{base}`\nCandidate: `{candidate}`\n\n"
            "- Café fixes.\n- Last item.\n"
        )
        self.assertEqual(result.stdout, expected.encode())
        self.assertEqual(self.notes(base, candidate).stdout, result.stdout)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def assert_not_verified(self, result, reason):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"not verified:", result.stderr)
        self.assertIn(reason, result.stderr)

    def test_empty_scope_is_reported_explicitly(self):
        result = self.notes(self.base, self.commit())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"No new release-note fragments in this scope.\n", result.stdout)

    def test_scope_arguments_must_be_explicit_full_commit_ids(self):
        candidate = self.commit()
        blob = self.fragment("has-blob.md", b"A fragment\n")
        blob_oid = self.git("hash-object", "-w", str(blob))
        cases = (
            (None, candidate, b"required"),
            (self.base, None, b"required"),
            (self.base[:12], candidate, b"full 40-digit"),
            ("HEAD", candidate, b"full 40-digit"),
            (self.base, "a" * 40, b"not a locally available commit"),
            (self.base, blob_oid, b"not a locally available commit"),
        )
        for base, tip, reason in cases:
            with self.subTest(base=base, candidate=tip):
                self.assert_not_verified(self.notes(base, tip), reason)

    def test_diverged_base_stays_unverified_even_with_a_replace_ref(self):
        candidate = self.commit()
        self.git("checkout", "--quiet", "--detach", self.base)
        self.fragment("other.md", b"Other branch\n")
        other_base = self.commit()
        self.git("replace", "--graft", candidate, other_base)
        self.assertEqual(self.git("merge-base", other_base, candidate), other_base)
        self.assert_not_verified(self.notes(other_base, candidate), b"ancestor of candidate")

    def test_shallow_history_is_not_verified(self):
        candidate = self.commit()
        (self.repo / ".git" / "shallow").write_text(f"{self.base}\n", encoding="ascii")
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository"), "true")
        self.assert_not_verified(self.notes(self.base, candidate), b"shallow repositories")

    def test_missing_committed_blob_does_not_fall_back_to_worktree(self):
        self.fragment("lost.md", b"I am still on disk\n")
        candidate = self.commit()
        oid = self.git("rev-parse", f"{candidate}:.orchestra/changes/lost.md")
        object_file = self.repo / ".git" / "objects" / oid[:2] / oid[2:]
        object_file.chmod(stat.S_IWRITE)
        object_file.unlink()
        self.assert_not_verified(self.notes(self.base, candidate), b"could not read local data")

    def test_invalid_fragment_rejects_entire_draft(self):
        self.fragment("a-valid.md", b"This must not appear in partial output\n")
        cases = (
            ("z-invalid.md", b"", b"one plain-text line"),
            ("z-invalid.md", b"line one\nline two\n", b"one plain-text line"),
            ("z-invalid.md", b"a" * 241, b"one plain-text line"),
            ("z-invalid.md", b"a" * 1025, b"exceeds 1024 bytes"),
            ("z-invalid.md", b"\xff", b"valid UTF-8"),
            ("z-invalid.md", "text\u2028text".encode(), b"one plain-text line"),
            ("z-invalid.txt", b"Wrong extension", b"invalid new fragment filename"),
            ("z-nested/fragment.md", b"Nested fragment", b"invalid new fragment filename"),
        )
        for filename, content, reason in cases:
            with self.subTest(filename=filename, reason=reason):
                path = self.fragment(filename, content)
                self.assert_not_verified(self.notes(self.base, self.commit()), reason)
                path.unlink()

    def test_symlink_fragment_is_not_read(self):
        path = self.fragment("link.md", b"../elsewhere\n")
        oid = self.git("hash-object", "-w", str(path))
        self.git("update-index", "--add", "--cacheinfo", f"120000,{oid},.orchestra/changes/link.md")
        self.git("commit", "--quiet", "-m", "Commit a symlink index entry")
        candidate = self.git("rev-parse", "HEAD")
        self.assert_not_verified(self.notes(self.base, candidate), b"not a regular file")

    def test_fragment_text_cannot_inject_markdown_structure_or_html(self):
        self.fragment("markdown.md", b"# [label](url) `code` <br> & text.")
        result = self.notes(self.base, self.commit())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.endswith(rb"- \# \[label\](url) \`code\` &lt;br&gt; &amp; text." + b"\n"))


if __name__ == "__main__":
    unittest.main()
