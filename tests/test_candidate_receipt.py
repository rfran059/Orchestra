from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile


REPO = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40
TREE = "b" * 40
FILES = ("candidate.tar", "package.log", "portable.log", "host.log")


class CandidateReceiptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "original"
        self.root.mkdir()
        for name in FILES[1:]:
            (self.root / name).write_bytes(f"Synthetic lane: {name}\n".encode())
        self.write_archive(COMMIT)
        self.receipt = {"schema": 1, "status": "pass", "commit": COMMIT, "tree": TREE,
                        "run_id": "orchestra-candidate-original-name",
                        "roots": {"package": "source", "desktop": "desktop-copy"},
                        "sha256": {name: self.digest(name) for name in FILES}}
        self.write_receipt()

    def digest(self, name):
        return hashlib.sha256((self.root / name).read_bytes()).hexdigest()

    def write_archive(self, commit):
        with tarfile.open(self.root / "candidate.tar", "w", format=tarfile.PAX_FORMAT,
                          pax_headers={"comment": commit}) as archive:
            member = tarfile.TarInfo("sample.txt")
            member.size = 4
            archive.addfile(member, io.BytesIO(b"demo"))

    def write_receipt(self):
        (self.root / "receipt.json").write_text(json.dumps(self.receipt), encoding="utf-8")

    def write_zip(self, *, omit=()):
        path = self.root.with_name("evidence.zip")
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in ("receipt.json", *FILES):
                if name not in omit:
                    archive.write(self.root / name, name)
            archive.writestr("release-summary.md", "Informational only.")
        return path

    def assert_verdict(self, code, prefix, *, commit=COMMIT, tree=TREE, bundle=None):
        process = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.verify_candidate_receipt", "--bundle", str(bundle or self.root),
             "--commit", commit, "--tree", tree], cwd=REPO, capture_output=True, text=True,
            encoding="utf-8", check=False, timeout=60,
        )
        self.assertEqual(process.returncode, code, process.stdout + process.stderr)
        self.assertEqual(process.stderr, "")
        self.assertTrue(process.stdout.startswith(prefix), process.stdout)
        return process.stdout

    def test_matching_evidence_in_a_relocated_directory_is_read_only(self):
        before = {path.name: path.read_bytes() for path in self.root.iterdir()}
        self.root = self.root.rename(self.root.with_name("relocated"))
        output = self.assert_verdict(0, "MATCH candidate-receipt")
        self.assertIn(COMMIT, output)
        self.assertIn(TREE, output)
        self.assertEqual({path.name: path.read_bytes() for path in self.root.iterdir()}, before)

    def test_matching_zip_can_be_verified_in_place(self):
        bundle = self.write_zip()
        before = set(bundle.parent.rglob("*"))
        original = bundle.read_bytes()
        output = self.assert_verdict(0, "MATCH candidate-receipt", bundle=bundle)
        self.assertIn(COMMIT, output)
        self.assertIn(TREE, output)
        self.assertEqual(before, set(bundle.parent.rglob("*")))
        self.assertEqual(original, bundle.read_bytes())

    def test_schema_two_requires_a_clean_scan_bound_to_the_archive(self):
        self.receipt["schema"] = 2
        self.write_receipt()
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt")
        self.receipt["privacy"] = {"status": "pass", "archive_sha256": self.digest("candidate.tar"), "findings": []}
        self.write_receipt()
        matched = self.assert_verdict(0, "MATCH candidate-receipt", bundle=self.write_zip())
        self.assertIn("privacy", matched)
        self.receipt["privacy"]["archive_sha256"] = "e" * 64
        self.write_receipt()
        self.assert_verdict(1, "MISMATCH candidate-receipt")
        self.receipt["privacy"]["archive_sha256"] = self.digest("candidate.tar")
        self.receipt["privacy"]["findings"] = [{"code": "env-file", "member": 1}]
        self.write_receipt()
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt")

    def test_zip_preserves_mismatch_after_a_lane_log_changes(self):
        (self.root / "host.log").write_bytes(b"Different log text")
        output = self.assert_verdict(1, "MISMATCH candidate-receipt", bundle=self.write_zip())
        self.assertIn("host.log", output)

    def test_zip_checks_embedded_archive_commit_after_matching_digest(self):
        self.write_archive("c" * 40)
        self.receipt["sha256"]["candidate.tar"] = self.digest("candidate.tar")
        self.write_receipt()
        output = self.assert_verdict(1, "MISMATCH candidate-receipt", bundle=self.write_zip())
        self.assertIn("archive commit", output)

    def test_zip_without_a_required_log_is_not_verified(self):
        output = self.assert_verdict(2, "NOT VERIFIED candidate-receipt", bundle=self.write_zip(omit=("host.log",)))
        self.assertIn("host.log", output)

    def test_non_zip_file_is_not_verified(self):
        bundle = self.root.with_name("evidence.zip")
        bundle.write_bytes(b"not a ZIP")
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt", bundle=bundle)

    def test_every_fixed_file_must_match_its_receipt_digest(self):
        for name in FILES:
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                self.assertIn(name, self.assert_verdict(1, "MISMATCH candidate-receipt"))
                path.write_bytes(original)

    def test_swapped_lane_logs_do_not_match(self):
        package = self.root / "package.log"
        host = self.root / "host.log"
        first, second = package.read_bytes(), host.read_bytes()
        package.write_bytes(second)
        host.write_bytes(first)
        self.assertIn("package.log", self.assert_verdict(1, "MISMATCH candidate-receipt"))

    def test_mismatching_archive_commit_is_detected_even_with_matching_digest(self):
        self.write_archive("c" * 40)
        self.receipt["sha256"]["candidate.tar"] = self.digest("candidate.tar")
        self.write_receipt()
        self.assertIn("archive commit", self.assert_verdict(1, "MISMATCH candidate-receipt"))

    def test_independent_commit_and_tree_must_match(self):
        for kwargs in ({"commit": "c" * 40}, {"tree": "d" * 40}):
            with self.subTest(**kwargs):
                self.assert_verdict(1, "MISMATCH candidate-receipt", **kwargs)
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt", commit="aaaaaaa")

    def test_missing_evidence_or_malformed_receipt_does_not_pass(self):
        host_log = self.root / "host.log"
        original = host_log.read_bytes()
        host_log.unlink()
        self.assertIn("host.log", self.assert_verdict(2, "NOT VERIFIED candidate-receipt"))
        host_log.write_bytes(original)
        self.receipt["sha256"]["../other.log"] = self.receipt["sha256"].pop("host.log")
        self.write_receipt()
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt")

    def test_duplicate_keys_and_non_passing_status_are_not_evidence(self):
        path = self.root / "receipt.json"
        path.write_text(json.dumps(self.receipt)[:-1] + ',"status":"pass"}', encoding="utf-8")
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt")
        self.receipt["status"] = "fail"
        self.write_receipt()
        self.assert_verdict(2, "NOT VERIFIED candidate-receipt")

    def test_nonstandard_json_constants_are_invalid_even_in_unused_metadata(self):
        for literal in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(literal=literal):
                text = json.dumps(self.receipt)[:-1] + f',"extra":{literal}}}'
                (self.root / "receipt.json").write_text(text, encoding="utf-8")
                self.assert_verdict(2, "NOT VERIFIED candidate-receipt")

    def test_archive_parser_recursion_error_is_not_a_mismatch_or_traceback(self):
        from scripts.verify_candidate_receipt import main

        output = io.StringIO()
        with patch("scripts.verify_candidate_receipt.tarfile.open", side_effect=RecursionError), redirect_stdout(output):
            result = main(["--bundle", str(self.root), "--commit", COMMIT, "--tree", TREE])
        self.assertEqual(result, 2)
        self.assertTrue(output.getvalue().startswith("NOT VERIFIED candidate-receipt"), output.getvalue())
        self.assertIn("candidate.tar", output.getvalue())
