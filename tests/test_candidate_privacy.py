"""Exercise the privacy preflight through its local CLI with generated tar files."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOKEN = b"ghp_" + b"Aa1" * 12  # Deliberately fake; assembled only in the test.
PROJECT_KEY = b"sk-proj-" + b"Aa_3" * 20
KEY_HEADER = b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----"
WIN_HOME = b"C:/" + b"Users/Local Reviewer/work"
UNIX_HOME = b"/" + b"home/local-reviewer/work"


class CandidatePrivacyTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.home() / "AppData/Local/hermes/cache/scratch" if sys.platform == "win32" else None
        tmp = tempfile.TemporaryDirectory(dir=scratch if scratch and scratch.is_dir() else None)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "candidate.tar"

    def archive(self, *files, pax_headers=None):
        with tarfile.open(self.path, "w", format=tarfile.PAX_FORMAT, pax_headers=pax_headers) as tar:
            for name, value in files:
                member = tarfile.TarInfo(name)
                if isinstance(value, tuple):
                    member.type, = value
                    if member.type in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                        member.linkname = UNIX_HOME.decode()
                    tar.addfile(member)
                else:
                    member.size = len(value)
                    tar.addfile(member, io.BytesIO(value))

    def check_scan(self, returncode, *findings, digest=True):
        command = (sys.executable, "-B", "-m", "scripts.candidate_privacy", str(self.path))
        result = subprocess.run(command, cwd=ROOT, capture_output=True, check=False)
        self.assertEqual(result.returncode, returncode, result.stderr.decode(errors="replace"))
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual(report, {
            "status": ("pass", "fail", "not-verified")[returncode],
            "archive_sha256": hashlib.sha256(self.path.read_bytes()).hexdigest() if digest else None,
            "findings": [{"member": member, "code": code} for member, code in findings],
        })
        for literal in (TOKEN, PROJECT_KEY, KEY_HEADER, WIN_HOME, UNIX_HOME, b"secret-looking"):
            self.assertNotIn(literal, result.stdout)
        return result.stdout

    def test_clean_samples_public_keys_and_portable_placeholders(self):
        self.archive(
            ("docs/", (tarfile.DIRTYPE,)), ("docs/notes.txt", b"$HOME/.config and ~/.ssh"),
            ("config/.env.example", b"API_TOKEN=your_token_here"),
            ("config/.env.production.sample", b"API_TOKEN="),
            ("keys/id_ed25519.pub", b"ssh-ed25519 public-key-only"),
            ("keys/cert.pem", b"-----BEGIN CERTIFICATE-----"),
            pax_headers={"comment": "a" * 40},
        )
        self.check_scan(0)

    def test_shipped_scanner_and_fixture_source_do_not_trigger_their_own_rules(self):
        names = ("scripts/candidate_privacy.py", "tests/test_candidate_privacy.py")
        self.archive(*((name, (ROOT / name).read_bytes()) for name in names))
        self.check_scan(0)

    def test_credential_basenames_are_flagged_without_printing_the_path(self):
        self.archive(
            ("config/secret-looking/.env", b"X=none"), ("config/.env.local", b""),
            ("fixture/AUTH.JSON", b"{}"), ("keys/id_rsa", b""), ("keys/service.key", b""),
            ("keys/private-key.pem", b""),
        )
        self.check_scan(1, (1, "env-file"), (2, "env-file"), (3, "auth-file"),
                        (4, "private-key-file"), (5, "private-key-file"), (6, "private-key-file"))

    def test_no_exemption_for_test_dirs_or_sample_contents(self):
        self.archive(
            ("tests/fixtures/.env.example", TOKEN + b"\n" + TOKEN),
            ("docs/reference.md", KEY_HEADER), ("image.dat", b"\x00" + PROJECT_KEY),
        )
        expected = ((1, "github-token"), (2, "private-key-literal"), (3, "openai-token"))
        self.assertEqual(self.check_scan(1, *expected), self.check_scan(1, *expected))

    def test_home_variants_including_json_windows_and_home_at_end(self):
        self.archive(
            ("win.json", WIN_HOME.replace(b"/", b"\\\\")), ("unix.txt", UNIX_HOME),
            ("mac.txt", b"/" + b"Users/local reviewer"),
        )
        self.check_scan(1, (1, "personal-home"), (2, "personal-home"), (3, "personal-home"))

    def test_pax_long_name_is_scanned_and_not_printed(self):
        self.archive((("docs/" * 24) + "backup-" + TOKEN.decode() + "-copy.txt", b""))
        self.check_scan(1, (1, "github-token"))

    def test_malformed_header_after_valid_member_is_not_silent_eof(self):
        self.archive(("clean", b"x"))
        data = bytearray(self.path.read_bytes())
        data[1024] = 33
        self.path.write_bytes(data)
        self.check_scan(2, (2, "malformed-tar"))

    def test_truncated_payload_and_missing_footer_are_not_clean(self):
        self.archive(("clean", b"x" * 700))
        data = self.path.read_bytes()
        for size, ordinal in ((600, 1), (1536, 2), (2048, 2)):
            with self.subTest(size=size):
                self.path.write_bytes(data[:size])
                self.check_scan(2, (ordinal, "malformed-tar"))

    def test_nonzero_bytes_after_terminal_blocks_are_rejected(self):
        self.archive(("clean", b""))
        with self.path.open("ab") as stream:
            stream.write(TOKEN)
        self.check_scan(2, (None, "invalid-tar-trailer"))

    def test_unsupported_entry_types_are_rejected_without_reading_targets(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, b"Z"):
            with self.subTest(kind=kind):
                self.archive(("secret-looking", (kind,)))
                self.check_scan(2, (1, "unsupported-member"))

    def test_unsupported_pax_metadata_is_not_ignored(self):
        self.archive(("clean", b""), pax_headers={"unknown": TOKEN.decode()})
        self.check_scan(2, (1, "unsupported-metadata"))

    def test_duplicate_paths_are_unsupported(self):
        self.archive(("same", b""), ("same", b""))
        self.check_scan(2, (2, "unsafe-member-path"))

    def test_member_over_byte_limit_is_not_scanned_partially(self):
        self.archive(("big", b"x" * (8 * 1024 * 1024 + 1)))
        self.check_scan(2, (1, "member-too-large"))

    def test_missing_archive_has_no_digest_or_untrusted_path(self):
        self.path = self.path.with_name("secret-looking.tar")
        self.check_scan(2, (None, "unreadable-archive"), digest=False)

    def test_explicit_synthetic_home_does_not_exempt_other_values_in_member(self):
        synthetic = b"/" + b"home/orchestra-synthetic-user/work"
        self.archive(("tests/demo.txt", synthetic))
        self.check_scan(0)
        self.archive(("tests/demo.txt", synthetic + b"\n" + UNIX_HOME))
        self.check_scan(1, (1, "personal-home"))

    def test_supported_provider_prefixes_are_checked_as_literal_tokens(self):
        self.archive(
            ("api", b"sk-ant-" + b"api03-" + b"a3Z_" * 24),
            ("chat", b"xoxb-" + b"1234567890-" + b"A3dZ" * 6),
            ("cloud", b"\x00" + b"AKIA" + b"ABCD2345" * 2),
        )
        self.check_scan(1, (1, "anthropic-token"), (2, "slack-token"), (3, "aws-access-key-id"))

    def test_msys_and_wsl_home_spellings(self):
        self.archive(("msys.txt", b"/c/" + b"Users/local-reviewer/work"),
                     ("wsl.txt", b"/mnt/c/" + b"Users/local-reviewer/work"))
        self.check_scan(1, (1, "personal-home"), (2, "personal-home"))

    def test_oversized_archive_does_not_claim_a_digest(self):
        self.archive(("clean", b""))
        with self.path.open("r+b") as stream:
            stream.truncate(64 * 1024 * 1024 + 1)
        self.check_scan(2, (None, "archive-too-large"), digest=False)

    def test_unsafe_paths_are_not_printed(self):
        self.archive(("../secret-looking", b""))
        self.check_scan(2, (1, "unsafe-member-path"))


if __name__ == "__main__":
    unittest.main()
