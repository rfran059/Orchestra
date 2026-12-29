"""Check an uncompressed Git export tar for specific publication disclosures.

Read-only, offline, and limited to filenames and literal byte patterns; a pass
is not a general secret audit. JSON exit statuses: pass (0), fail (1), and
not-verified (2). Findings contain only rule codes and 1-based member ordinals
(directories count; PAX headers do not). Archive-level findings use null.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import tarfile


BLOCK = tarfile.BLOCKSIZE
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBER = 8 * 1024 * 1024
MAX_METADATA = 16 * 1024
MAX_MEMBERS = 10_000
READ_CHUNK = 64 * 1024

KEY_NAMES = frozenset({"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk"})
KEY_SUFFIXES = (".key", ".ppk", ".p12", ".pfx", ".pkcs12")
PRIVATE_PEM = re.compile(r"(?:^|[._-])private(?:[._-]?key)?\.pem$")
TOKEN_RULES = (
    ("github-token", rb"gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{82}"),
    ("openai-token", rb"sk-(?:(?:proj|svcacct)-[A-Za-z0-9_-]{40,256}|[A-Za-z0-9]{48})"),
    ("anthropic-token", rb"sk-ant-api\d{2}-[A-Za-z0-9_-]{80,128}"),
    ("slack-token", rb"xox[baprs]-[0-9]{8,16}-[A-Za-z0-9-]{16,160}"),
    ("aws-access-key-id", rb"(?:AKIA|ASIA)[A-Z0-9]{16}"),
)
PRIVATE_KEY = re.compile(
    rb"-----BEGIN (?:(?:RSA|DSA|EC|OPENSSH|ENCRYPTED|PGP) )?PRIVATE KEY(?: BLOCK)?-----"
    rb"|PuTTY-User-Key-File-[23]:\s*ssh-"
)


def token_rules(boundary):
    return tuple((code, re.compile(rb"(?<!" + boundary + rb")(?:" + pattern + rb")(?!" + boundary + rb")"))
                 for code, pattern in TOKEN_RULES)


BODY_TOKENS = token_rules(rb"[A-Za-z0-9_-]")
NAME_TOKENS = token_rules(rb"[A-Za-z0-9]")
# Match a personal path component, not a placeholder such as /home/${USER}.
# Backslash repetition handles JSON-escaped Windows paths as well as raw paths.
HOME = re.compile(
    rb"(?i)(?:(?<![\w])(?:[a-z]:[/\\]{1,2}users|/(?:mnt/)?[a-z]/users)[/\\]{1,2}"
    rb"|(?<![\w/\\])/(?:home|users)/)([a-z0-9_][a-z0-9_.@ -]{0,95})"
)
SYNTHETIC_HOME = b"orchestra-synthetic-user"


class IncompleteScan(Exception):
    """Carry only a fixed redacted code and a member ordinal."""


class ArchiveReader:
    """Hash the same byte stream being parsed, including padding and trailers."""

    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()
        self.size = 0

    def read(self, count):
        data = self.stream.read(count)
        self.size += len(data)
        if self.size > MAX_ARCHIVE:
            raise IncompleteScan("archive-too-large", None)
        self.digest.update(data)
        return data

    def exact(self, count, ordinal):
        data = self.read(count)
        if len(data) != count:
            raise IncompleteScan("malformed-tar", ordinal)
        return data


def filename_rule(name):
    basename = name.rsplit("/", 1)[-1].lower()
    if basename == ".env" or (basename.startswith(".env.") and
                              not basename.endswith((".sample", ".example"))):
        return "env-file"
    if basename == "auth.json":
        return "auth-file"
    if basename in KEY_NAMES or basename.endswith(KEY_SUFFIXES) or PRIVATE_PEM.search(basename):
        return "private-key-file"
    return None


def literal_findings(data, rules):
    codes = {code for code, pattern in rules if pattern.search(data)}
    if PRIVATE_KEY.search(data):
        codes.add("private-key-literal")
    if any(match.group(1).lower() != SYNTHETIC_HOME for match in HOME.finditer(data)):
        codes.add("personal-home")
    return codes


def read_body(reader, size, ordinal):
    body = reader.exact(size, ordinal)
    if any(reader.exact(-size % BLOCK, ordinal)):
        raise IncompleteScan("malformed-tar", ordinal)
    return body


def pax_record(data, expected, ordinal):
    """Accept the one record Git writes in each supported PAX header."""
    length, space, record = data.partition(b" ")
    if not space or length != str(len(data)).encode("ascii") or not record.endswith(b"\n"):
        raise IncompleteScan("malformed-tar", ordinal)
    key, equals, value = record[:-1].partition(b"=")
    if not equals or key != expected or not value or b"\n" in value or b"\0" in value:
        raise IncompleteScan("unsupported-metadata", ordinal)
    return value


def tar_header(reader, ordinal):
    block = reader.exact(BLOCK, ordinal)
    if not any(block):
        return None
    if block[257:263] != b"ustar\0":
        raise IncompleteScan("malformed-tar", ordinal)
    try:
        member = tarfile.TarInfo.frombuf(block, "utf-8", "surrogateescape")
    except (tarfile.HeaderError, ValueError):
        raise IncompleteScan("malformed-tar", ordinal) from None
    if member.size < 0:
        raise IncompleteScan("malformed-tar", ordinal)
    return member


def member_name(member, override, seen, ordinal):
    name = member.name if override is None else override.decode("utf-8", "surrogateescape")
    if member.type == tarfile.DIRTYPE:
        name = name.removesuffix("/")
    if (set(name.split("/")) & {"", ".", ".."} or "\\" in name or ":" in name
            or any(ord(char) < 32 or ord(char) == 127 for char in name) or name in seen):
        raise IncompleteScan("unsafe-member-path", ordinal)
    seen.add(name)
    return name


def scan_members(reader, findings):
    seen = set()
    ordinal = 1
    override = None
    git_comment_seen = False
    while (member := tar_header(reader, ordinal)) is not None:
        if member.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
            if override is not None or member.size > MAX_METADATA:
                raise IncompleteScan("unsupported-metadata", ordinal)
            data = read_body(reader, member.size, ordinal)
            if member.type == tarfile.XGLTYPE:
                if ordinal != 1 or git_comment_seen or not re.fullmatch(
                    rb"[0-9a-f]{40}|[0-9a-f]{64}", pax_record(data, b"comment", ordinal)
                ):
                    raise IncompleteScan("unsupported-metadata", ordinal)
                git_comment_seen = True
            else:
                override = pax_record(data, b"path", ordinal)
            continue
        if ordinal > MAX_MEMBERS:
            raise IncompleteScan("too-many-members", ordinal)
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            raise IncompleteScan("unsupported-member", ordinal)
        if member.size > MAX_MEMBER:
            raise IncompleteScan("member-too-large", ordinal)
        if member.linkname or (member.type == tarfile.DIRTYPE and member.size):
            raise IncompleteScan("unsupported-member", ordinal)
        name = member_name(member, override, seen, ordinal)
        codes = literal_findings(name.encode("utf-8", "surrogateescape"), NAME_TOKENS)
        if override is not None:
            codes.update(literal_findings(member.name.encode("utf-8", "surrogateescape"), NAME_TOKENS))
        if member.type != tarfile.DIRTYPE:
            if rule := filename_rule(name):
                codes.add(rule)
            codes.update(literal_findings(read_body(reader, member.size, ordinal), BODY_TOKENS))
        findings.extend({"code": code, "member": ordinal} for code in sorted(codes))
        ordinal += 1
        override = None

    if override is not None or any(reader.exact(BLOCK, ordinal)):
        raise IncompleteScan("malformed-tar", ordinal)
    while data := reader.read(READ_CHUNK):
        if any(data) or len(data) % BLOCK:
            raise IncompleteScan("invalid-tar-trailer", None)


def scan_archive(path):
    """Return a redacted JSON-ready report for a local archive path."""
    findings = []
    archive_sha256 = None
    complete = False
    try:
        with open(path, "rb", opener=open_nonblocking) as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise IncompleteScan("unreadable-archive", None)
            if before.st_size > MAX_ARCHIVE:
                raise IncompleteScan("archive-too-large", None)
            reader = ArchiveReader(stream)
            try:
                scan_members(reader, findings)
                complete = True
            except IncompleteScan as exc:
                code, ordinal = exc.args
                if code == "archive-too-large":
                    raise
                findings.append({"code": code, "member": ordinal})
                # Even on a parse failure, bind the report to the whole artifact
                # when its bytes fit in the archive cap and can all be read.
                while reader.read(READ_CHUNK):
                    pass
            after = os.fstat(stream.fileno())
            if (before.st_size != reader.size or before.st_size != after.st_size
                    or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
                complete = False
                raise IncompleteScan("archive-changed", None)
            archive_sha256 = reader.digest.hexdigest()
    except IncompleteScan as exc:
        code, ordinal = exc.args
        findings.append({"code": code, "member": ordinal})
    except (OSError, ValueError):
        complete = False
        findings.append({"code": "unreadable-archive", "member": None})
    status = "not-verified" if not complete else "fail" if findings else "pass"
    return {"status": status, "archive_sha256": archive_sha256, "findings": findings}


def open_nonblocking(path, flags):
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("archive", help="exact local uncompressed Git export tar")
    report = scan_archive(parser.parse_args(argv).archive)
    print(json.dumps(report, sort_keys=True))
    return {"pass": 0, "fail": 1, "not-verified": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
