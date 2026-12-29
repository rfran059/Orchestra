"""Profile-local project root and exclusive project-context scaffold."""
from pathlib import Path
import re
import stat

from .storage import Refused


_SETTING = "CREATE TABLE IF NOT EXISTS projects_directory (id INTEGER PRIMARY KEY CHECK(id=1), path TEXT NOT NULL)"
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?", re.I)
_CONTEXT = """# {name}

Follow the approved scope and the active Hermes task list. Keep live progress out of this file.

## Purpose and layout

Record the project purpose and durable layout as they become known.

## Build and verification

Build and test commands are not established yet. Record only commands verified in this project.

## Working rules

- Keep changes and worker assignments inside the agreed workspace and authority.
- Keep at least one concrete parent-owned task running alongside every delegation batch.
- Record durable architecture decisions and evidence in project documents; link them here.
- Do not treat task completion as permission to publish, deploy, or expand access.
"""


def _entry(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        raise Refused(f"Projects paths must not use links or junctions: {path}")
    return info


def _directory(path, *, may_be_missing=False):
    for component in (*reversed(path.parents), path):
        info = _entry(component)
        if info is None and component == path and may_be_missing:
            return
        if info is None or not stat.S_ISDIR(info.st_mode):
            raise Refused(f"Projects directory or its parent is missing or not a directory: {component}")


def _root(raw):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= 2048 or raw != raw.strip()
            or not raw.isprintable()):
        raise Refused("Enter an absolute local Projects directory on the Hermes host.")
    path = Path(raw)
    if (not path.is_absolute() or path == path.parent or ".." in path.parts
            or path.drive.startswith(("\\", "/"))):
        raise Refused("Enter an absolute local Projects directory below a filesystem root, without '..'.")
    if any(part.endswith((".", " ")) or ":" in part or _DEVICE.fullmatch(part) for part in path.parts[1:]):
        raise Refused("The Projects directory contains a reserved path component.")
    return path


def _name(name):
    if (not isinstance(name, str) or not 1 <= len(name) <= 96 or name != name.strip()
            or not name[0].isalnum() or not (name[-1].isalnum() or name[-1] in "_-")
            or not all(ch.isalnum() or ch in " _-." for ch in name) or _DEVICE.fullmatch(name)):
        raise Refused("Supply one project folder name (letters, digits, spaces, dots, underscores or hyphens).")
    return name


class ProjectsDirectory:
    def __init__(self, state):
        self.controls = state.session_controls
        data = self.controls.path.parent
        self.protected = data.parent.parent if (data.name, data.parent.name) == ("orchestra", "plugin-data") else None

    def _read(self, conn):
        if conn is not None and conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='projects_directory'"
        ).fetchone():
            row = conn.execute("SELECT path FROM projects_directory WHERE id=1").fetchone()
            if row:
                return row[0]
        return str(Path.home() / "hermes workspace" / "projects")

    def read(self):
        with self.controls.transaction() as conn:
            return self._read(conn)

    def _protect(self, path):
        if self.protected is not None and path.resolve().is_relative_to(self.protected.resolve()):
            raise Refused("Projects must remain outside the active Hermes profile.")

    def save(self, raw):
        root = _root(raw)
        _directory(root, may_be_missing=True)
        self._protect(root)
        with self.controls.transaction(write=True) as conn:
            conn.execute(_SETTING)
            conn.execute("INSERT INTO projects_directory VALUES (1,?) ON CONFLICT(id) DO UPDATE SET path=excluded.path",
                         (str(root),))
        return str(root)

    def destination(self, name, *, conn=None):
        root = _root(self._read(conn) if conn is not None else self.read())
        target = root / _name(name)
        _directory(root, may_be_missing=True)
        self._protect(target)
        if _entry(root) is not None:
            _directory(target, may_be_missing=True)
        return target


def _existing_file(path):
    info = _entry(path)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise Refused(f"Project context must be a regular file: {path}")
    return info


def _higher_priority(folder):
    for directory in (folder, *folder.parents):
        for name in (".hermes.md", "HERMES.md"):
            candidate = directory / name
            if (info := _existing_file(candidate)) is not None and info.st_size:
                return candidate
        if (directory / ".git").exists():
            break
    override = folder / "AGENTS.override.md"
    if (info := _existing_file(override)) is not None and info.st_size:
        return override
    return None


def scaffold(folder):
    """Create only the pinned folder and a missing context file; never change cwd."""
    root = _root(str(folder.parent))
    folder = root / _name(folder.name)
    try:
        _directory(root, may_be_missing=True)
        root.mkdir(exist_ok=True)
        _directory(folder, may_be_missing=True)
        folder.mkdir(exist_ok=True)
        _directory(folder)
        priority = _higher_priority(folder)
        uppercase, lowercase = folder / "AGENTS.md", folder / "agents.md"
        # Enumerate real spelling before using case-insensitive Path lookup on Windows.
        names = {entry.name for entry in folder.iterdir()}
        path = lowercase if "agents.md" in names and "AGENTS.md" not in names else uppercase
        created = False
        if _existing_file(path) is None:
            try:
                with path.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(_CONTEXT.format(name=folder.name))
                created = True
            except FileExistsError:
                _existing_file(path)
    except OSError:
        raise Refused(f"The Hermes host could not create or read project context in {folder}. Check path and permissions.") from None
    return {"directory": str(folder), "agents_md": str(path), "created": created,
            "higher_priority_context": str(priority) if priority else None}
