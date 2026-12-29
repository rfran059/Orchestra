"""Compare a local Orchestra candidate receipt with its archive and lane logs."""
import argparse
import hashlib
from pathlib import Path
import stat
import tarfile
import zipfile
import zlib

from .verify_candidate_package import Mismatch, NotVerified, checked_mode, read_object, read_object_stream
from .verify_candidate_release import COMMIT_ID, SHA256


FILES = ("candidate.tar", "package.log", "portable.log", "host.log")
RECEIPT = "receipt.json"
ZIP_LIMIT = 64 * 1024 * 1024
ZIP_READ_ERRORS = (zipfile.BadZipFile, EOFError, RuntimeError, zlib.error)


def valid_id(value):
    return isinstance(value, str) and COMMIT_ID.fullmatch(value) is not None


def open_evidence_file(root, name):
    path = root / name
    if not stat.S_ISREG(checked_mode(path, "candidate evidence", name)):
        raise NotVerified(f"{name}: expected a regular file.")
    return path.open("rb")


def verify_file(open_member, name, digest, commit):
    try:
        with open_member(name) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise Mismatch(f"{name}: digest differs from the receipt.")
            if name == "candidate.tar":
                stream.seek(0)
                with tarfile.open(fileobj=stream, mode="r:") as archive:
                    if archive.pax_headers.get("comment") != commit:
                        raise Mismatch("archive commit differs from the nominated commit or is absent.")
    except (OSError, tarfile.TarError, ValueError, *ZIP_READ_ERRORS) as exc:
        raise NotVerified(f"{name}: could not read evidence ({type(exc).__name__}).") from exc


def verify_receipt(root, commit, tree):
    if not valid_id(commit) or not valid_id(tree) or len(commit) != len(tree):
        raise NotVerified("Provide the full lowercase commit and tree IDs from the same Git repository.")
    mode = checked_mode(root, "candidate evidence", ".")
    if stat.S_ISDIR(mode):
        receipt = read_object(root / RECEIPT, "candidate receipt")
        return verify_members(receipt, lambda name: open_evidence_file(root, name), commit, tree)
    elif stat.S_ISREG(mode):
        return verify_zip(root, commit, tree)
    else:
        raise NotVerified("Bundle must be a regular ZIP file or an extracted evidence directory.")


def verify_zip(path, commit, tree):
    try:
        with path.open("rb") as stream:
            if stream.seek(0, 2) > ZIP_LIMIT:
                raise NotVerified("ZIP bundle is too large.")
            with zipfile.ZipFile(stream) as archive:
                members = {}
                for member in archive.infolist():
                    if member.filename in (RECEIPT, *FILES):
                        if member.filename in members:
                            raise NotVerified(f"{member.filename}: duplicate ZIP member.")
                        members[member.filename] = member
                for name in (RECEIPT, *FILES):
                    if name not in members:
                        raise NotVerified(f"{name}: missing from the ZIP.")
                if sum(member.file_size for member in members.values()) > ZIP_LIMIT:
                    raise NotVerified("Required ZIP evidence is too large.")
                with archive.open(members[RECEIPT]) as receipt_stream:
                    receipt = read_object_stream(receipt_stream, "candidate receipt")
                return verify_members(receipt, lambda name: archive.open(members[name]), commit, tree)
    except ZIP_READ_ERRORS as exc:
        raise NotVerified(f"Could not read ZIP evidence ({type(exc).__name__}).") from exc


def verify_members(receipt, open_member, commit, tree):
    recorded_commit, recorded_tree = receipt.get("commit"), receipt.get("tree")
    schema = receipt.get("schema")
    if (type(schema) is not int or schema not in (1, 2)
            or receipt.get("status") != "pass" or not valid_id(recorded_commit)
            or not valid_id(recorded_tree) or len(recorded_commit) != len(recorded_tree)):
        raise NotVerified("Expected a passing schema-1 or schema-2 receipt with valid candidate IDs.")
    if recorded_commit != commit or recorded_tree != tree:
        raise Mismatch("receipt commit or tree differs from the nominated IDs.")
    digests = receipt.get("sha256")
    if (not isinstance(digests, dict) or digests.keys() != set(FILES)
            or not all(isinstance(value, str) and SHA256.fullmatch(value) for value in digests.values())):
        raise NotVerified("Expected exactly the four candidate archive and lane log digests.")
    if schema == 2:
        privacy = receipt.get("privacy")
        if (not isinstance(privacy, dict) or privacy.keys() != {"status", "archive_sha256", "findings"}
                or privacy["status"] != "pass" or privacy["findings"] != []
                or not isinstance(privacy["archive_sha256"], str) or not SHA256.fullmatch(privacy["archive_sha256"])):
            raise NotVerified("Expected a clean candidate privacy report.")
        if privacy["archive_sha256"] != digests["candidate.tar"]:
            raise Mismatch("Privacy report identifies a different candidate archive.")
    for name in FILES:
        verify_file(open_member, name, digests[name], commit)
    return schema


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--bundle", type=Path, required=True, help="candidate ZIP or extracted evidence directory")
    parser.add_argument("--commit", required=True, help="independently nominated full Orchestra commit ID")
    parser.add_argument("--tree", required=True, help="independently nominated full Orchestra tree ID")
    args = parser.parse_args(argv)
    try:
        schema = verify_receipt(args.bundle, args.commit, args.tree)
    except Mismatch as exc:
        print(f"MISMATCH candidate-receipt ({exc})")
        return 1
    except NotVerified as exc:
        print(f"NOT VERIFIED candidate-receipt ({exc})")
        return 2
    except (OSError, ValueError) as exc:
        print(f"NOT VERIFIED candidate-receipt (cannot read bundle: {type(exc).__name__})")
        return 2
    print(f"MATCH candidate-receipt: {args.commit} tree {args.tree}; archive commit and four digests match.")
    if schema == 2:
        print("Recorded privacy preflight matches the archive digest.")
    else:
        print("Historical schema-1 receipt; no privacy preflight recorded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
