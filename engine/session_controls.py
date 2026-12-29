"""Persistent chat switches, independent of the profile's policy revision."""

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import stat

from .storage import Refused

_DEFAULTS = {"orchestration": False, "gates": True, "routing": True}
_OVERRIDE_TABLES = {"orchestration": "orchestration_opt_in", "routing": "routing_opt_out"}


def check_session_id(session_id):
    if (not isinstance(session_id, str) or not 1 <= len(session_id) <= 256
            or session_id != session_id.strip() or not session_id.isprintable()):
        raise Refused("This command requires a Hermes chat session.")
    return session_id


class SessionControls:
    def __init__(self, state_path, make_directory=None):
        self.path = Path(state_path).with_name("session-controls.sqlite3")
        self._make_directory = make_directory

    def _check_files(self):
        exists = False
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                entry = Path(f"{self.path}{suffix}").lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(entry.st_mode) or getattr(entry, "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
                raise Refused("Orchestra session controls must use regular files inside the active profile.")
            exists |= not suffix
        return exists

    @contextmanager
    def transaction(self, *, write=False):
        exists = self._check_files()
        if not write:
            if not exists:
                yield None
                return
            with closing(sqlite3.connect(self.path.absolute().as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
                conn.execute("BEGIN")
                yield conn
            return
        if self._make_directory is not None:
            self._make_directory(self.path.parent)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, isolation_level="IMMEDIATE", timeout=3)) as conn, conn:
            # Serialize the first table creation with readers and other writers.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS disabled (session_id TEXT NOT NULL, feature TEXT NOT NULL "
                         "CHECK(feature IN ('orchestration','gates')), PRIMARY KEY(session_id, feature))")
            for table in _OVERRIDE_TABLES.values():
                conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (session_id TEXT PRIMARY KEY NOT NULL)")
            yield conn

    @staticmethod
    def enabled(conn, session_id, feature):
        if table := _OVERRIDE_TABLES.get(feature):
            overridden = (conn is not None and conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name=? AND type='table'", (table,),
            ).fetchone() is not None and conn.execute(
                f"SELECT 1 FROM {table} WHERE session_id=?", (session_id,),
            ).fetchone() is not None)
            return _DEFAULTS[feature] != overridden
        return conn is None or conn.execute(
            "SELECT 1 FROM disabled WHERE session_id=? AND feature=?", (session_id, feature),
        ).fetchone() is None

    def read(self, session_id):
        session_id = check_session_id(session_id)
        with self.transaction() as conn:
            return {feature: self.enabled(conn, session_id, feature) for feature in _DEFAULTS}

    def set(self, session_id, feature, enabled=None):
        session_id = check_session_id(session_id)
        if feature not in _DEFAULTS or (enabled is not None and type(enabled) is not bool):
            raise Refused("Invalid Orchestra session control.")
        default = _DEFAULTS[feature]
        if enabled is None:
            enabled = default
        if enabled is default and not self._check_files():
            return
        with self.transaction(write=True) as conn:
            if table := _OVERRIDE_TABLES.get(feature):
                if enabled != default:
                    conn.execute(f"INSERT INTO {table} VALUES (?) ON CONFLICT DO NOTHING", (session_id,))
                else:
                    conn.execute(f"DELETE FROM {table} WHERE session_id=?", (session_id,))
            elif enabled:
                conn.execute("DELETE FROM disabled WHERE session_id=? AND feature=?", (session_id, feature))
            else:
                conn.execute("INSERT INTO disabled VALUES (?,?) ON CONFLICT DO NOTHING", (session_id, feature))
