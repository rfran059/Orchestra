"""Draft release notes from additions between two local Git commits."""

import argparse
import html
import os
import re
import subprocess
import sys
import unicodedata


FRAGMENT_DIR = ".orchestra/changes"
MAX_BYTES = 1024
MAX_CHARS = 240
FRAGMENT_NAME = re.compile(rb"[a-z0-9][a-z0-9-]{0,63}\.md")
FORMAT = f"""Fragment format: {FRAGMENT_DIR}/<slug>.md, where the slug is 1–64 ASCII
lowercase letters, digits or hyphens, starting with a letter or digit.
Each fragment is a regular file containing one nonempty UTF-8 plain-text
line (at most {MAX_CHARS} characters and {MAX_BYTES} bytes total), with no leading or
trailing whitespace, control/format characters or Unicode line separators.
One final LF or CRLF is optional. Example: Improve offline checkout errors.

Only paths absent from the base and present at the candidate are included,
sorted by filename. Edits, deletions and files removed before the candidate
are not included. A move to a new path is an addition by this rule. Neither
HEAD, the working tree nor the index supplies fragments. An empty verified
scope produces an explicit empty draft. Invalid or incomplete scope produces
'not verified' on stderr, a nonzero exit, and no draft. No release is authorized."""


class NotVerified(Exception):
    """The requested draft could not be verified from local Git objects."""


class Git:
    def __init__(self, repo):
        self.repo = repo
        # Do not let ambient Git overrides substitute the repo, objects or history.
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_GRAFT_FILE=os.devnull,
            GIT_NO_LAZY_FETCH="1",
            GIT_ALLOW_PROTOCOL="",
            GIT_OPTIONAL_LOCKS="0",
        )

    def read(self, *args, failure=None):
        result = subprocess.run(
            ["git", "--no-pager", "-c", "core.commitGraph=false", *args],
            cwd=self.repo,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise NotVerified(failure or f"Git could not read local data ({args[0]})")
        return result.stdout


def verify_scope(git, base, candidate):
    object_format = git.read("rev-parse", "--show-object-format=storage").strip()
    length = {b"sha1": 40, b"sha256": 64}.get(object_format)
    if length is None:
        raise NotVerified("unsupported Git object format")
    for label, oid in (("base", base), ("candidate", candidate)):
        if not re.fullmatch(rf"[0-9a-fA-F]{{{length}}}", oid):
            raise NotVerified(f"{label} must be a full {length}-digit Git commit ID")
        failure = f"{label} is not a locally available commit"
        if git.read("cat-file", "-t", oid, failure=failure).strip() != b"commit":
            raise NotVerified(failure)
    if git.read("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise NotVerified("complete Git history is required; shallow repositories are not supported")
    git.read("merge-base", "--is-ancestor", base, candidate,
             failure="could not verify that base is an ancestor of candidate")
    git.read("rev-list", "--quiet", f"^{base}", candidate,
             failure="could not read the complete commit range locally")


def tree_entries(git, oid, *paths):
    entries = {}
    data = git.read("ls-tree", "--full-tree", "-z", oid, "--", *paths)
    for record in data.split(b"\0")[:-1]:
        metadata, path = record.split(b"\t", 1)
        mode, kind, object_id = metadata.split(b" ")
        entries[path] = (mode, kind, object_id.decode("ascii"))
    return entries


def fragment_entries(git, commit):
    oid = commit
    for component in FRAGMENT_DIR.split("/"):
        entry = tree_entries(git, oid, component).get(component.encode("ascii"))
        if entry is None:
            return {}
        _, kind, oid = entry
        if kind != b"tree":
            raise NotVerified(f"{component} is not a directory at {commit}")
    return tree_entries(git, oid)


def fragment_text(git, name, entry):
    if not FRAGMENT_NAME.fullmatch(name):
        raise NotVerified(f"invalid new fragment filename under {FRAGMENT_DIR}: {name!r}")
    path = f"{FRAGMENT_DIR}/{name.decode('ascii')}"
    mode, kind, oid = entry
    if kind != b"blob" or mode not in (b"100644", b"100755"):
        raise NotVerified(f"{path} is not a regular file")
    if int(git.read("cat-file", "-s", oid)) > MAX_BYTES:
        raise NotVerified(f"{path} exceeds {MAX_BYTES} bytes")
    try:
        line = git.read("cat-file", "blob", oid).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotVerified(f"{path} is not valid UTF-8") from exc
    line = line[:-2] if line.endswith("\r\n") else line.removesuffix("\n")
    if not 1 <= len(line) <= MAX_CHARS or line != line.strip() or any(
        unicodedata.category(char).startswith("C") or char in "\u2028\u2029" for char in line
    ):
        raise NotVerified(f"{path} must contain one plain-text line of 1–{MAX_CHARS} characters")
    return line


def markdown_text(line):
    escaped = html.escape(line, quote=False)
    escaped = re.sub(r"([\\`*_\[\]~!|])", r"\\\1", escaped)
    return re.sub(r"^(\d*)([.)#+-])", r"\1\\\2", escaped)


def draft(git, base, candidate):
    verify_scope(git, base, candidate)
    previous = fragment_entries(git, base)
    current = fragment_entries(git, candidate)
    for name in sorted(previous.keys() & current.keys()):
        if current[name] != previous[name] and (
            current[name][1] == b"tree" or previous[name][1] == b"tree"
        ):
            raise NotVerified(f"nested fragments are not supported under {FRAGMENT_DIR}: {name!r}")
    items = [
        f"- {markdown_text(fragment_text(git, name, current[name]))}"
        for name in sorted(current.keys() - previous.keys())
    ]
    lines = items or ["No new release-note fragments in this scope."]
    return "\n".join(["# Draft release notes", "", f"Base: `{base}`", f"Candidate: `{candidate}`", "", *lines, ""])


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(f"not verified: {message}")


def main(argv=None):
    parser = ArgumentParser(
        description=__doc__, epilog=FORMAT, formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("--repo", default=".", help="local Git repository (default: current directory)")
    parser.add_argument("--base", required=True, help="full base commit ID (must be an ancestor)")
    parser.add_argument("--candidate", required=True, help="full candidate commit ID")
    args = parser.parse_args(argv)
    try:
        output = draft(Git(args.repo), args.base, args.candidate)
    except (NotVerified, OSError) as exc:
        print(f"not verified: {exc}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(output.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
