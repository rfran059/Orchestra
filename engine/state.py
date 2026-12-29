"""Profile-scoped SQLite policy, admissions and bounded audit data."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from shutil import rmtree
import sqlite3
from stat import S_ISDIR
from tempfile import mkdtemp
import time

from .admission_identity import (
    has_admission_conflict, has_verified_conflict, provider_history_keys, provider_key, verified_identities,
)
from .policy import (
    ALIAS, EFFORTS, INTELLIGENCE, MAX_WINDOW, MODEL, PROVIDER, ROLES, SPEED_CLASSES, PolicyError, boolean, describe_changes,
    integer, parse_policy, valid_identifier, with_parallel_slots, worker_eligible,
)
from .private_backup import create_private_backup, sync_backup_name, verify_backup_directory
from .session_controls import SessionControls
from .storage import Conflict, Refused, stored_object
# Resolve this before the dashboard loader can retire this engine generation.
from .workflow_store import WorkflowStore

MAX_EVENTS = 1_000
_ACTIVITY_PAGE_SIZE = 30
_MAX_PREVIEW_BATCH = 12
MODEL_CHOICE = "model"  # pseudo-role used when the main model picks an alias directly
_SCOPE_FLOORS = {"bounded": "basic", "scoped": "standard", "cross_system": "advanced"}
_LEGACY_INTELLIGENCE = {"basic": 25, "standard": 60, "advanced": 90}
_LEGACY_SPEED = {"slow": 25, "balanced": 50, "fast": 90}
PROMPT_OVERHEAD_TOKENS = 512
MAX_TASK_IMAGES = 8
VISION_TOKENS_PER_IMAGE = 2_048
VISION_RESERVE_TOKENS = MAX_TASK_IMAGES * VISION_TOKENS_PER_IMAGE
TASK_KEYS = frozenset({"agent_role", "alias", "vision_required", "goal", "context", "index",
                       "min_context_tokens", "route_pin", "work_mode"})
_LITERAL_USAGE_VERSION = 1
_IDENTITY_USAGE_VERSION = 2
_BOUND_START_VERSION = 3
_BOUND_OUTCOME_VERSION = 4
_BOUND_VERSIONS = frozenset({_BOUND_START_VERSION, _BOUND_OUTCOME_VERSION})
_CLASSIFIED_VERSIONS = _BOUND_VERSIONS | {_IDENTITY_USAGE_VERSION}
_CHILD_OUTCOMES = ("completed", "failed", "interrupted", "never_started")
_ATTEMPT_ID = re.compile(r"[0-9a-f]{32}\Z")
_INVALID_USAGE_VALUES = "typeof(at)<>'integer' OR at<0 OR typeof(count)<>'integer' OR count<1"
_LEGACY_SCHEMA_OBJECTS = {
    "policy": ("table", "CREATE TABLE policy (id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL, body TEXT NOT NULL)"),
    "usage": ("table", "CREATE TABLE usage (provider TEXT NOT NULL, model TEXT NOT NULL, at INTEGER NOT NULL, "
                          "count INTEGER NOT NULL, PRIMARY KEY(provider, model, at))"),
    "usage_expiry": ("index", "CREATE INDEX usage_expiry ON usage(at)"),
    "events": ("table", "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, "
                           "kind TEXT NOT NULL, detail TEXT NOT NULL)"),
    "runs": ("table", "CREATE TABLE runs (id TEXT PRIMARY KEY, owner TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL)"),
}
_ADMISSION_SCHEMA_OBJECTS = {
    "admission_usage": ("table", "CREATE TABLE admission_usage ("
                        "identity TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, "
                        "at INTEGER NOT NULL CHECK(typeof(at)='integer' AND at>=0), "
                        "count INTEGER NOT NULL CHECK(typeof(count)='integer' AND count>0), "
                        "PRIMARY KEY(identity, model, at, provider))"),
    "admission_usage_expiry": ("index", "CREATE INDEX admission_usage_expiry ON admission_usage(at)"),
}
_RECEIPT_SCHEMA_OBJECTS = {
    "bound_start_receipts": ("table", "CREATE TABLE bound_start_receipts ("
                             "attempt_id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL, "
                             "role TEXT NOT NULL, alias TEXT NOT NULL, selector TEXT NOT NULL, "
                             "model TEXT NOT NULL, reasoning_effort TEXT, "
                             "at INTEGER NOT NULL CHECK(typeof(at)='integer' AND at>=0))"),
}
_OUTCOME_SCHEMA_OBJECTS = {
    "bound_child_outcomes": ("table", "CREATE TABLE bound_child_outcomes ("
                             "event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE, "
                             "attempt_id TEXT NOT NULL UNIQUE REFERENCES bound_start_receipts(attempt_id), "
                             f"outcome TEXT CHECK(outcome IN {_CHILD_OUTCOMES}))"),
}
_BOUND_SCHEMA_OBJECTS = {**_LEGACY_SCHEMA_OBJECTS, **_ADMISSION_SCHEMA_OBJECTS, **_RECEIPT_SCHEMA_OBJECTS}
_SCHEMA_VERSIONS = {
    _LITERAL_USAGE_VERSION: _LEGACY_SCHEMA_OBJECTS,
    _IDENTITY_USAGE_VERSION: {**_LEGACY_SCHEMA_OBJECTS, **_ADMISSION_SCHEMA_OBJECTS},
    _BOUND_START_VERSION: _BOUND_SCHEMA_OBJECTS,
    _BOUND_OUTCOME_VERSION: {**_BOUND_SCHEMA_OBJECTS, **_OUTCOME_SCHEMA_OBJECTS},
}
_MAX_REVISION = 2**53 - 1
_BACKUP_LOCK_TIMEOUT = 3.0
_SQLITE_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")
_PROVIDER_GUARD_UNSUPPORTED = "An active provider guard requires a Hermes host with provider guard support."
_PROVIDER_GUARD_UNSUPPORTED_REASON = "provider_guard_unsupported"


def _active_provider_guard(policy):
    guard = policy.get("provider_guard")
    return guard if guard and (guard["check_availability"] or guard["limit_enabled"]) else None


def _matching_provider_guard(policy, entry):
    guard = _active_provider_guard(policy)
    if guard is not None and provider_key(guard["provider"]) == provider_key(entry["provider"]):
        return guard
    return None


def _require_provider_guard_support(policy, entry):
    if _matching_provider_guard(policy, entry) is not None:
        raise HostCapabilityRefused(_PROVIDER_GUARD_UNSUPPORTED_REASON, _PROVIDER_GUARD_UNSUPPORTED)


def _sqlite_sidecars(path):
    return [path.with_name(path.name + suffix) for suffix in _SQLITE_SIDECAR_SUFFIXES]


def _backup_entry_exists(path):
    # A dangling link still occupies the name. Other lookup errors fail closed.
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _require_unused_backup_path(path):
    try:
        if _backup_entry_exists(path):
            raise Refused("Backup path already exists.")
        if any(map(_backup_entry_exists, _sqlite_sidecars(path))):
            raise Refused("Backup SQLite sidecar already exists.")
    except OSError:
        raise Refused("Could not check the backup path.") from None


def _ordinary_windows_path(path):
    # Device namespaces and Win32 component aliases do not share ordinary path equality.
    parts = path.parts[1:] if path.anchor else path.parts
    return not str(path).startswith(("\\\\?\\", "\\\\.\\")) and all(
        part == ".." or (not part.endswith((" ", ".")) and ":" not in part) for part in parts
    )


@dataclass(frozen=True, slots=True)
class RoutePin:
    revision: int
    provider: str
    model: str
    reasoning_effort: str | None

    @classmethod
    def parse(cls, raw):
        if type(raw) is not dict or raw.keys() != {"revision", "provider", "model", "reasoning_effort"}:
            raise PolicyError("route_pin requires revision, provider, model, and reasoning_effort.")
        provider, model, effort = raw["provider"], raw["model"], raw["reasoning_effort"]
        if not valid_identifier(provider, PROVIDER) or not valid_identifier(model, MODEL) or effort not in (*EFFORTS, None):
            raise PolicyError("route_pin requires valid provider, model, and reasoning effort identifiers.")
        return cls(integer(raw["revision"], "route_pin.revision", 0, _MAX_REVISION), provider, model, effort)

    def refusal(self, revision, entry):
        if revision != self.revision:
            return "route_pin_stale"
        if entry is None or (entry["provider"], entry["model"], entry["reasoning_effort"]) != (
                self.provider, self.model, self.reasoning_effort):
            return "route_pin_mismatch"
        return None


@dataclass(frozen=True)
class Brief:
    role: str
    alias: str | None
    index: int
    needs_vision: bool
    utf8_bytes: int
    token_hint: int
    route_pin: RoutePin | None = None
    model_chosen: bool = False

    @property
    def required_context_tokens(self):
        """Admission reserve for the plugin-visible brief; excludes host system/tool prompts."""
        image_reserve = VISION_RESERVE_TOKENS if self.needs_vision else 0
        return max(self.token_hint, self.utf8_bytes + PROMPT_OVERHEAD_TOKENS + image_reserve)

    @classmethod
    def parse(cls, task):
        if type(task) is not dict:
            raise PolicyError("Task must be an object.")
        if task.keys() - TASK_KEYS:
            raise PolicyError("Task contains unsupported fields.")
        role, alias, vision, chosen = cls._role_alias_vision(task)
        pin = None
        if "route_pin" in task:
            if "agent_role" not in task or not valid_identifier(alias, ALIAS):
                raise PolicyError("route_pin requires an explicit agent_role and alias.")
            pin = RoutePin.parse(task["route_pin"])
        goal, context = task.get("goal"), task.get("context")
        if type(goal) is not str or not goal.strip() or (context is not None and type(context) is not str):
            raise PolicyError("Provide a text goal and optional text context.")
        if len(goal) + len(context or "") > 64_000:
            raise PolicyError("The brief is too large.")
        try:
            size = len(goal.encode("utf-8")) + len((context or "").encode("utf-8"))
        except UnicodeEncodeError:
            raise PolicyError("The brief must be valid Unicode.") from None
        return cls(role, alias, integer(task.get("index", 0), "task index", 0, 100_000), vision, size,
                   integer(task.get("min_context_tokens", 0), "min_context_tokens", 0, 10_000_000), pin, chosen)

    def pin_refusal(self, revision, policy):
        if self.route_pin is None:
            return None
        return self.route_pin.refusal(revision, policy["aliases"].get(self.alias))

    @staticmethod
    def _role_alias_vision(task):
        alias = task.get("alias")
        chosen = "agent_role" not in task and alias is not None
        role = MODEL_CHOICE if chosen else task.get("agent_role", "scout")
        if ((not chosen and role not in ROLES)
                or (alias is not None and not valid_identifier(alias, ALIAS))):
            raise PolicyError("Choose a supported role and optional alias from its chain.")
        vision = task.get("vision_required", False)
        if type(vision) is not bool:
            raise PolicyError("vision_required must be a boolean.")
        return role, alias, vision, chosen

    @classmethod
    def parse_scenario(cls, scenario):
        """Build the route inputs from measurements, never from prompt text."""
        fields = {"agent_role", "alias", "index", "vision_required", "brief_bytes", "min_context_tokens"}
        if type(scenario) is not dict or scenario.keys() - fields:
            raise PolicyError("Supply a route scenario with measurements only.")
        role, alias, vision, chosen = cls._role_alias_vision(scenario)
        return cls(role, alias, integer(scenario.get("index", 0), "task index", 0, 100_000), vision,
                   integer(scenario.get("brief_bytes"), "brief_bytes", 1, 256_000),
                   integer(scenario.get("min_context_tokens", 0), "min_context_tokens", 0, 10_000_000),
                   model_chosen=chosen)


class AdmissionLimitRefused(Refused):
    """No permitted route has capacity, or the bound route reached its limit."""


class HostCapabilityRefused(Refused):
    """A route needs a Hermes host capability this process does not provide."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class BoundProviderGuard:
    check_availability: bool
    limit: int | None


@dataclass(frozen=True, slots=True)
class BoundStartProposal:
    """A candidate to bind, not a start grant or a durable intent."""

    revision: int
    role: str
    alias: str
    selector: str
    model: str
    reasoning_effort: str | None
    parallel: int | None = None
    provider_guard: BoundProviderGuard | None = None


@dataclass(frozen=True, slots=True)
class BoundStartReceipt:
    """Reports a recorded debit; a replay does not authorize a child launch."""

    attempt_id: str
    at: int
    newly_recorded: bool


class State:
    def __init__(self, path, *, clock=time.time, make_directory=None, parallel_slots=False, provider_guard=False):
        self.path = Path(path)
        self.clock = clock
        self._make_directory = make_directory
        self.session_controls = SessionControls(self.path, make_directory)
        self._parallel_slots = parallel_slots
        self._provider_guard = provider_guard is True

    def _bound_provider_guard(self, policy, entry, version):
        guard = _matching_provider_guard(policy, entry)
        if guard is None:
            return None
        if not self._provider_guard or version not in _BOUND_VERSIONS:
            raise HostCapabilityRefused(_PROVIDER_GUARD_UNSUPPORTED_REASON, _PROVIDER_GUARD_UNSUPPORTED)
        return BoundProviderGuard(guard["check_availability"], guard["limit"] if guard["limit_enabled"] else None)

    @contextmanager
    def transaction(self, *, write=False):
        """Read a committed snapshot or serialize schema initialization and writes."""
        if self._make_directory is not None:
            self._make_directory(self.path.parent)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=3.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                if not self._schema(conn, initialize=write):
                    # Release the read transaction before contending for the writer lock.
                    conn.execute("ROLLBACK")
                    conn.execute("BEGIN IMMEDIATE")
                    self._schema(conn)
                yield conn
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _schema(conn, *, initialize=True):
        version = State._schema_version(conn)
        if version in _SCHEMA_VERSIONS:
            State._verify_schema(conn, _SCHEMA_VERSIONS[version])
            return True
        if version != 0:
            raise Refused("This Orchestra state uses a different schema version.")
        State._require_unused_schema_names(conn, _SCHEMA_VERSIONS[_BOUND_OUTCOME_VERSION])
        if not initialize:
            return False
        for _kind, sql in _LEGACY_SCHEMA_OBJECTS.values():
            conn.execute(sql)
        State._set_schema_version(conn, _LITERAL_USAGE_VERSION)
        return True

    @staticmethod
    def _schema_version(conn):
        return conn.execute("PRAGMA user_version").fetchone()[0]

    @staticmethod
    def _set_schema_version(conn, version):
        objects = _SCHEMA_VERSIONS[version]
        conn.execute(f"PRAGMA user_version={version}")
        if State._schema_version(conn) != version:
            raise Refused("The Orchestra schema version could not be verified.")
        State._verify_schema(conn, objects)

    @staticmethod
    def _require_unused_schema_names(conn, names):
        bindings = ",".join("?" for _ in names)
        if conn.execute(f"SELECT 1 FROM sqlite_master WHERE name COLLATE NOCASE IN ({bindings}) LIMIT 1",
                        tuple(names)).fetchone():
            raise Refused("This Orchestra state has an incomplete or incompatible schema.")

    @staticmethod
    def _verify_schema(conn, objects):
        owned_tables = tuple(name for name, (kind, _) in objects.items() if kind == "table")
        bindings = ",".join("?" for _ in owned_tables)
        trigger = conn.execute(
            f"SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name COLLATE NOCASE IN ({bindings}) LIMIT 1",
            owned_tables,
        ).fetchone()
        if trigger is not None:
            raise Refused("Orchestra state schema is incompatible.")
        for name, (kind, expected) in objects.items():
            row = conn.execute("SELECT type,sql FROM sqlite_master WHERE name=?", (name,)).fetchone()
            actual = " ".join((row["sql"] or "").split()) if row else ""
            if row is None or row["type"] != kind or actual != " ".join(expected.split()):
                raise Refused("Orchestra state schema is incompatible.")

    def upgrade_admission_storage(self):
        """Cut over under the writer lock; retain literal usage without assigning any identity."""
        with self.transaction(write=True) as conn:
            return self._upgrade_admission_storage(conn)

    def _upgrade_admission_storage(self, conn):
        if self._schema_version(conn) in _CLASSIFIED_VERSIONS:
            return False
        self._require_unused_schema_names(conn, _ADMISSION_SCHEMA_OBJECTS)
        if conn.execute(f"SELECT 1 FROM usage WHERE {_INVALID_USAGE_VALUES} LIMIT 1").fetchone():
            raise Refused("Stored legacy admission history is invalid.")
        for _kind, sql in _ADMISSION_SCHEMA_OBJECTS.values():
            conn.execute(sql)
        self._set_schema_version(conn, _IDENTITY_USAGE_VERSION)
        return True

    def upgrade_bound_start_storage(self):
        """Add an empty attempt ledger to a verified v2 store, without backfilling it."""
        with self.transaction(write=True) as conn:
            return self._upgrade_bound_start_storage(conn)

    def _upgrade_bound_start_storage(self, conn):
        version = self._schema_version(conn)
        if version in _BOUND_VERSIONS:
            return False
        if version != _IDENTITY_USAGE_VERSION:
            raise Refused("Bound-start cutover requires classified admission storage.")
        self._require_unused_schema_names(conn, _RECEIPT_SCHEMA_OBJECTS)
        for _kind, sql in _RECEIPT_SCHEMA_OBJECTS.values():
            conn.execute(sql)
        self._set_schema_version(conn, _BOUND_START_VERSION)
        return True

    def upgrade_bound_outcome_storage(self):
        """Add empty outcome linkage to a verified v3 store; never classify older events."""
        with self.transaction(write=True) as conn:
            return self._upgrade_bound_outcome_storage(conn)

    def _upgrade_bound_outcome_storage(self, conn):
        version = self._schema_version(conn)
        if version == _BOUND_OUTCOME_VERSION:
            return False
        if version != _BOUND_START_VERSION:
            raise Refused("Outcome cutover requires bound-start storage.")
        self._require_unused_schema_names(conn, _OUTCOME_SCHEMA_OBJECTS)
        for _kind, sql in _OUTCOME_SCHEMA_OBJECTS.values():
            conn.execute(sql)
        self._set_schema_version(conn, _BOUND_OUTCOME_VERSION)
        return True

    @staticmethod
    def _valid_revision(value):
        return type(value) is int and 0 <= value <= _MAX_REVISION

    @staticmethod
    def _select_policy_row(conn):
        # Keep a readable revision available even if the stored TEXT isn't valid UTF-8.
        text_factory = conn.text_factory
        conn.text_factory = bytes
        try:
            return conn.execute("SELECT rev, body FROM policy WHERE id=1").fetchone()
        finally:
            conn.text_factory = text_factory

    def _policy(self, conn, *, saved=False):
        row = State._select_policy_row(conn)
        if row is None:
            return 0, parse_policy({})
        if not State._valid_revision(row["rev"]):
            raise Refused("Stored policy revision is invalid.")
        policy = self._decode_policy(row["body"])
        return row["rev"], with_parallel_slots(policy) if self._parallel_slots and not saved else policy

    @staticmethod
    def _decode_policy(raw):
        message = "Stored policy is invalid or unsupported."
        if not isinstance(raw, bytes):
            raise Refused(message)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused(message) from None
        return parse_policy(stored_object(text, message))

    def get_policy(self):
        with self.transaction() as conn:
            return self._policy(conn)

    def _connect_existing(self, *, writable=False):
        mode = "rw" if writable else "ro"
        conn = sqlite3.connect(self.path.absolute().as_uri() + f"?mode={mode}", uri=True, timeout=3.0)
        if writable:
            try:
                conn.execute("PRAGMA foreign_keys=ON")
            except BaseException:
                conn.close()
                raise
        return conn

    def _connect_read_only(self):
        return self._connect_existing()

    def _storage_snapshot(self, conn):
        """Return schema, policy revision and routing mode from one snapshot."""
        if not self._schema(conn, initialize=False):
            return 0, 0, False
        try:
            revision, policy = self._policy(conn)
        except (PolicyError, Refused):
            raise Refused("Stored policy is invalid or unsupported; run policy-preflight.") from None
        return self._schema_version(conn), revision, policy["enabled"]

    def storage_preflight(self):
        """Inspect only; don't create an Orchestra database or change its contents."""
        try:
            self.path.stat()
        except FileNotFoundError:
            version, revision, enabled = 0, 0, False
        else:
            with closing(self._connect_read_only()) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("BEGIN")
                version, revision, enabled = self._storage_snapshot(conn)
        return {"current_schema": version, "target_schema": _BOUND_OUTCOME_VERSION,
                "revision": revision, "routing_enabled": enabled,
                "ready": 0 < version < _BOUND_OUTCOME_VERSION and not enabled}

    def cutover_storage(self, source_version, target_version, revision, backup_to):
        """Publish a complete pre-cutover backup, then atomically apply the existing migrations."""
        if type(target_version) is not int or target_version != _BOUND_OUTCOME_VERSION:
            raise Refused("Confirm the target schema from storage-preflight.")
        revision = integer(revision, "revision", 0, _MAX_REVISION)
        initialize = "Initialize Orchestra with 'hermes orchestra status', then run storage-preflight again."
        if type(source_version) is not int or source_version not in _SCHEMA_VERSIONS:
            if type(source_version) is int and source_version == 0:
                raise Refused(initialize)
            raise Refused("Confirm the current initialized schema from storage-preflight.")
        try:
            self.path.stat()
        except FileNotFoundError:
            raise Refused(initialize) from None
        backup = self._validate_backup_path(backup_to, purpose="storage")
        with closing(self._connect_existing(writable=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            before = self._storage_snapshot(conn)
            if not before[0]:
                raise Refused(initialize)
            if before[0] != source_version:
                raise Conflict("Storage schema changed; run storage-preflight again.")
            if before[1] != revision:
                raise Conflict("Policy revision changed; run storage-preflight again.")
            if source_version == target_version:
                raise Refused("Storage is already at the target schema; no backup or change was made.")
            if before[2]:
                raise Refused("Turn off Orchestra routing before cutting over storage.")

            def verify_copy(copied):
                if self._storage_snapshot(copied) != before:
                    raise Refused("The staged backup does not match the confirmed storage snapshot.")

            # The separate backup reader sees committed state while this lock
            # prevents any intervening writer, including policy and audit writes.
            self._publish_state_backup(backup, verify_copy, purpose="storage")
            self._upgrade_admission_storage(conn)
            self._upgrade_bound_start_storage(conn)
            self._upgrade_bound_outcome_storage(conn)
            if self._storage_snapshot(conn) != (target_version, revision, False):
                raise Refused("Storage migration could not be verified; the backup was retained.")
            conn.commit()

        # Verify committed state on a fresh connection, not just pending DDL.
        readback_error = "Storage cutover committed, but readback could not be verified; the backup was retained."
        try:
            result = self.storage_preflight()
        except (OSError, sqlite3.Error, ValueError):
            raise Refused(readback_error) from None
        if (result["current_schema"], result["revision"], result["routing_enabled"]) != (target_version, revision, False):
            raise Refused(readback_error)
        return {**result, "previous_schema": source_version, "verified": True}

    def _read_policy_row(self):
        try:
            self.path.stat()
        except FileNotFoundError:
            return None
        with closing(self._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self._schema(conn, initialize=False):
                return None
            return self._select_policy_row(conn)

    def policy_preflight(self):
        """Read stored policy status without initializing or modifying the database."""
        row = self._read_policy_row()
        if row is None:
            return {"present": False, "revision": 0, "valid": True}
        revision = row["rev"] if self._valid_revision(row["rev"]) else None
        try:
            if revision is None:
                raise Refused("Stored policy revision is invalid.")
            self._decode_policy(row["body"])
        except (PolicyError, Refused):
            return {"present": True, "revision": revision, "valid": False,
                    "error": "Stored policy is invalid or unsupported."}
        return {"present": True, "revision": revision, "valid": True}

    def read_policy_snapshot(self):
        """Read the stored policy without creating or writing the database."""
        row = self._read_policy_row()
        if row is None:
            return 0, parse_policy({})
        if not self._valid_revision(row["rev"]):
            raise Refused("Stored policy revision is invalid.")
        policy = self._decode_policy(row["body"])
        return row["rev"], with_parallel_slots(policy) if self._parallel_slots else policy

    def _validate_backup_path(self, backup_to, *, purpose):
        """Require a new name in a separate trusted local directory with stable ancestry."""
        backup = Path(backup_to)
        if os.name == "nt":
            if not _ordinary_windows_path(self.path):
                raise Refused("State database path is invalid for recovery.")
            if not _ordinary_windows_path(backup):
                raise Refused("Backup path is invalid.")
        try:
            database = self.path.resolve()
            sidecars = _sqlite_sidecars(database)
            reserved = {database, *sidecars, *(path.resolve() for path in sidecars)}
            destination = backup.resolve()
        except (OSError, RuntimeError, ValueError):
            raise Refused("Backup path is invalid.") from None
        if os.name == "nt":
            if not all(map(_ordinary_windows_path, reserved)):
                raise Refused("State database path is invalid for recovery.")
            if not _ordinary_windows_path(destination):
                raise Refused("Backup path is invalid.")
        if destination in reserved:
            raise Refused("Backup path must differ from the state database and its SQLite sidecars.")

        # Even a read-only SQLite connection may create WAL sidecars. Reject
        # an unsafe destination before opening any database connection.
        try:
            backup_parent = backup.parent.stat()
        except FileNotFoundError:
            raise Refused("Backup directory does not exist.") from None
        except OSError:
            raise Refused(f"Could not verify the {purpose} backup directory.") from None
        if not S_ISDIR(backup_parent.st_mode):
            raise Refused("Backup directory does not exist.")
        # An absent sidecar has no inode. Compare parent identities on one
        # filesystem view: a different device may alias the same backing files.
        live_parents = {self.path.parent, database.parent}
        try:
            for parent in live_parents | {path.parent for path in reserved}:
                try:
                    state_parent = parent.stat()
                except FileNotFoundError:
                    if parent in live_parents:
                        raise
                    continue  # A resolved sidecar target may have a missing parent.
                if backup_parent.st_dev != state_parent.st_dev:
                    raise Refused(f"Choose a {purpose} backup directory on the same filesystem as the state.")
                if not (backup_parent.st_ino and state_parent.st_ino):
                    raise Refused(f"Could not verify the {purpose} backup directory identity.")
                if backup_parent.st_ino == state_parent.st_ino:
                    raise Refused(f"Choose a separate directory for the {purpose} backup.")
        except OSError:
            raise Refused(f"Could not verify the {purpose} backup directory.") from None
        _require_unused_backup_path(backup)
        try:
            verify_backup_directory(backup.parent)
        except OSError:
            raise Refused("Could not verify the Windows backup directory.") from None
        return backup

    def reset_policy(self, expected, backup_to):
        """Back up an unreadable policy, then replace it with safe defaults."""
        expected = integer(expected, "revision", 0, _MAX_REVISION)
        backup = self._validate_backup_path(backup_to, purpose="policy")

        def check_row(row):
            if row is None:
                raise Refused("No stored policy to reset.")
            revision = row["rev"]
            if not self._valid_revision(revision):
                raise Refused("Stored policy revision is invalid.")
            if revision != expected:
                raise Conflict("Policy revision changed; run preflight again.")
            if revision == _MAX_REVISION:
                raise Refused("Stored policy reached the revision limit and cannot be reset.")
            try:
                self._decode_policy(row["body"])
            except (PolicyError, Refused):
                return
            raise Refused("Stored policy is valid; save changes through the panel instead of resetting.")

        backup_version, backup_body = self._publish_policy_backup(backup, check_row)
        # A completed backup belongs to the operator. An exception from the
        # transaction boundary does not establish whether SQLite committed.
        with self.transaction(write=True) as conn:
            if self._schema_version(conn) != backup_version:
                raise Conflict("State schema changed after the backup; run preflight again.")
            live_row = self._select_policy_row(conn)
            check_row(live_row)
            if live_row["body"] != backup_body:
                raise Conflict("Policy body changed after the backup; run preflight again.")
            policy = parse_policy({})
            revision = expected + 1
            body = json.dumps(policy)
            conn.execute("UPDATE policy SET rev=?, body=? WHERE id=1", (revision, body))
            row = self._select_policy_row(conn)
            if row is None or (row["rev"], row["body"]) != (revision, body.encode("utf-8")):
                raise Refused("Policy reset could not be verified.")
            self._event(conn, int(self.clock()), "policy_reset", {"revision": revision})
            return revision, policy

    def _publish_policy_backup(self, backup, check_row):
        def verify_copy(conn):
            copied_row = self._select_policy_row(conn)
            check_row(copied_row)
            return self._schema_version(conn), copied_row["body"]

        return self._publish_state_backup(backup, verify_copy, purpose="policy",
                                          check_source=lambda: check_row(self._read_policy_row()))

    def _publish_state_backup(self, backup, verify_copy, *, purpose, check_source=None):
        """Use trusted ancestry; sidecar checks and publication cannot be atomic as a group.

        Other users must not be able to change directory entries or access staging files;
        on older Windows Python versions the staging directory can inherit ACLs.
        """
        # SQLite may open sibling files of its target. Only let it do so in a
        # fresh directory on the same filesystem, never at the final name.
        unchanged = "policy was not reset" if purpose == "policy" else "storage was not upgraded"
        try:
            staging = Path(mkdtemp(prefix=f".{purpose}-backup-", dir=backup.parent))
        except OSError:
            raise Refused(f"Could not create the {purpose} backup.") from None
        staged = staging / "backup.sqlite3"
        durable = False
        try:
            try:
                os.close(create_private_backup(staged))
            except OSError:
                raise Refused(f"Could not create the {purpose} backup.") from None
            if check_source is not None:
                check_source()
            try:
                with closing(self._connect_read_only()) as source, closing(sqlite3.connect(staged, timeout=0)) as target:
                    # backup() retries BUSY/LOCKED itself, beyond SQLite's connection timeout.
                    source.execute("PRAGMA busy_timeout=0")
                    deadline = time.monotonic() + _BACKUP_LOCK_TIMEOUT

                    def check_backup(status, _remaining, _total):
                        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() >= deadline:
                            raise Refused("The state database is busy. Stop other writers and run preflight again.")

                    source.backup(target, progress=check_backup, sleep=0.05)
                    # A source in WAL mode can leave the copied header in WAL mode.
                    # Make the published file readable without creating final sidecars.
                    if target.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                        raise Refused(f"The staged {purpose} backup is not a standalone database.")
                    target.row_factory = sqlite3.Row
                    if not self._schema(target, initialize=False):
                        raise Refused("The staged backup does not have a valid state schema.")
                    snapshot = verify_copy(target)
                if any(map(_backup_entry_exists, _sqlite_sidecars(staged))):
                    raise Refused(f"The staged {purpose} backup is not a standalone database.")
            except (OSError, sqlite3.Error):
                raise Refused(f"Could not write the {purpose} backup.") from None
            try:
                with staged.open("r+b") as backup_file:
                    os.fsync(backup_file.fileno())
            except OSError:
                raise Refused(f"Could not flush the {purpose} backup; {unchanged}.") from None
            _require_unused_backup_path(backup)
            try:
                if os.name == "nt":
                    os.rename(staged, backup)  # On Windows, rename refuses an existing target.
                else:
                    os.link(staged, backup)  # Publish the same private inode without replacing.
            except FileExistsError:
                raise Refused("Backup path already exists.") from None
            except OSError:
                raise Refused(f"Could not publish the {purpose} backup.") from None
            # Publishing the name and making it durable are separate steps.
            # Never unlink the final name, even if this synchronization fails.
            try:
                sync_backup_name(backup)
            except OSError:
                raise Refused(f"Could not persist the {purpose} backup name; {unchanged}.") from None
            durable = True
            return snapshot
        finally:
            try:
                rmtree(staging)
            except OSError:
                if durable:
                    raise Refused(f"{purpose.capitalize()} backup was published, but staging cleanup failed; {unchanged}.") from None

    @staticmethod
    def _event(conn, now, kind, details):
        previous = conn.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
        event = (now, kind, json.dumps(details))
        conn.execute("INSERT INTO events(at, kind, detail) VALUES(?,?,?)", event)
        inserted = conn.execute("SELECT id,at,kind,detail FROM events WHERE id > ?", (previous,)).fetchone()
        if inserted is None or tuple(inserted)[1:] != event:
            raise Refused("The audit event could not be recorded.")
        conn.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (MAX_EVENTS,))
        return inserted[0]

    @staticmethod
    def _active_aliases(aliases):
        return {name: entry for name, entry in aliases.items()
                if worker_eligible(entry)}

    def save_policy(self, expected, raw, *, identify=None):
        expected = integer(expected, "revision", 0, _MAX_REVISION)
        policy = with_parallel_slots(raw) if self._parallel_slots else parse_policy(raw)
        guard = _active_provider_guard(policy)
        if guard is not None and not self._provider_guard:
            raise PolicyError(_PROVIDER_GUARD_UNSUPPORTED)
        with self.transaction(write=True) as conn:
            current, before = self._policy(conn, saved=True)
            if current != expected:
                raise Conflict("Policy changed; refresh and reapply your changes.")
            aliases = policy["aliases"]
            version = self._schema_version(conn)
            if guard is not None:
                if version not in _BOUND_VERSIONS:
                    raise PolicyError("An active provider guard requires bound-start storage.")
                selector = guard["provider"]
                lookup = {"selected": {"provider": selector}}
                if (not selector.startswith("custom:") or selector != selector.lower() or not callable(identify)
                        or verified_identities(lookup, identify).get("selected") != selector):
                    raise PolicyError("The provider guard requires a canonical named provider configured in Hermes.")
            if version in _CLASSIFIED_VERSIONS:
                conflict = False
                if policy["enabled"]:
                    active = self._active_aliases(aliases)
                    if version in _BOUND_VERSIONS and any(
                            not entry["provider"].startswith("custom:")
                            or entry["provider"] != entry["provider"].lower()
                            for entry in active.values()):
                        raise PolicyError(
                            "Active aliases on a bound-start store require lowercase custom: provider identities.")
                    identities = verified_identities(active, identify)
                    if not callable(identify) or identities.keys() != active.keys():
                        raise PolicyError("Active aliases require verified provider identity before enabling policy.")
                    conflict = has_verified_conflict(active, identities)
            else:
                conflict = has_admission_conflict(aliases)
            if conflict:
                raise PolicyError("Two aliases cannot name the same provider and model, even with different provider spellings.")
            if before == policy and list(before["aliases"]) == list(policy["aliases"]):
                return current, before
            if current == _MAX_REVISION:
                raise Refused("Stored policy reached the revision limit and cannot be changed.")
            revision = current + 1
            conn.execute("INSERT OR REPLACE INTO policy(id, rev, body) VALUES(1, ?, ?)",
                         (revision, json.dumps(policy)))
            detail = {"revision": revision}
            changes = describe_changes(before, policy)
            if changes:
                detail["changes"] = changes
            self._event(conn, int(self.clock()), "policy_saved", detail)
            return revision, policy

    @staticmethod
    def _usage_scope(entry, identity=None):
        if identity is not None:
            return "FROM admission_usage WHERE identity=? AND model=?", (identity, entry["model"])
        providers = provider_history_keys(entry["provider"])
        bindings = ",".join("?" for _ in providers)
        return f"FROM usage WHERE provider IN ({bindings}) AND model=?", (*providers, entry["model"])

    @staticmethod
    def _usage_window(entry, now, identity=None):
        scope, keys = State._usage_scope(entry, identity)
        cutoff = now - entry["window_seconds"]
        if identity is None:
            return f"{scope} AND at>? AND at<=?", (*keys, cutoff, now + MAX_WINDOW)
        return f"{scope} AND at>?", (*keys, cutoff)

    @staticmethod
    def _usage(conn, entry, now):
        window, params = State._usage_window(entry, now)
        total, invalid = conn.execute(
            "SELECT COALESCE(SUM(count),0), "
            "MAX(CASE WHEN typeof(count) <> 'integer' OR count < 1 THEN 1 ELSE 0 END) "
            f"{window}", params,
        ).fetchone()
        if invalid:
            raise Refused("Stored admission count is invalid.")
        return total

    @staticmethod
    def _prune_usage(conn, now):
        conn.execute("DELETE FROM usage WHERE at <= ? OR at > ?", (now - MAX_WINDOW, now + MAX_WINDOW))

    @staticmethod
    def _verified_usage(conn, entry, now, identity):
        if identity is None:
            return None
        model = entry["model"]
        if conn.execute(f"SELECT 1 FROM usage WHERE model=? AND ({_INVALID_USAGE_VALUES}) LIMIT 1",
                        (model,)).fetchone():
            raise Refused("Stored legacy admission history is invalid.")
        if conn.execute(
            # A literal legacy provider can have been a named shadow for this model. Check the
            # maximum allowed window so editing the current window cannot sidestep quarantine.
            "SELECT 1 FROM usage WHERE model=? AND at>? LIMIT 1", (model, now - MAX_WINDOW),
        ).fetchone():
            return None
        # Check before applying the cutoff: a malformed timestamp can sort outside the window.
        if conn.execute(
            f"SELECT 1 FROM admission_usage WHERE identity=? AND model=? AND ({_INVALID_USAGE_VALUES}) LIMIT 1",
            (identity, model),
        ).fetchone():
            raise Refused("Stored classified admission history is invalid.")
        window, params = State._usage_window(entry, now, identity)
        try:
            return conn.execute(f"SELECT COALESCE(SUM(count),0) {window}", params).fetchone()[0]
        except sqlite3.Error:
            # Even individually valid counts can exceed SQLite's integer range in aggregate.
            raise Refused("Stored admission total is unavailable.") from None

    @staticmethod
    def _headroom_reopens_at(conn, entry, now, used, identity):
        limit = entry["request_limit"]
        if not limit or used is None or used < limit or now < 0:
            return None
        scope, keys = State._usage_scope(entry, identity)
        # Classified rows were validated by _verified_usage in this transaction. Probe only
        # the indexed future range; literal usage still needs its separate validity check.
        uncertain = "at>?" if identity is not None else f"({_INVALID_USAGE_VALUES} OR at>?)"
        if conn.execute(f"SELECT 1 {scope} AND {uncertain} LIMIT 1", (*keys, now)).fetchone():
            return None
        window, params = State._usage_window(entry, now, identity)
        expired_needed = used - limit + 1
        bucket = conn.execute(
            "SELECT at FROM (SELECT at, SUM(count) OVER (ORDER BY at RANGE UNBOUNDED PRECEDING) AS expired "
            f"{window}) WHERE expired>=? ORDER BY at LIMIT 1", (*params, expired_needed),
        ).fetchone()
        # The lower cutoff is exclusive: the bucket drops out exactly at at + window_seconds.
        return None if bucket is None else bucket["at"] + entry["window_seconds"]

    @staticmethod
    def _record_usage(conn, entry, now, identity):
        if identity is None:
            conn.execute(
                "INSERT INTO usage VALUES(?,?,?,1) ON CONFLICT(provider,model,at) DO UPDATE SET count=count+1",
                (entry["provider"].casefold(), entry["model"], now),
            )
            return
        key = (identity, entry["provider"], entry["model"], now)
        read_bucket = "SELECT count FROM admission_usage WHERE identity=? AND provider=? AND model=? AND at=?"
        before = conn.execute(read_bucket, key).fetchone()
        count = 0 if before is None else before[0]
        if type(count) is not int or (before is not None and count < 1):
            raise Refused("Stored admission count is invalid.")
        conn.execute(
            "INSERT INTO admission_usage(identity,provider,model,at,count) VALUES(?,?,?,?,1) "
            "ON CONFLICT(identity,model,at,provider) DO UPDATE SET count=count+1", key,
        )
        after = conn.execute(read_bucket, key).fetchone()
        if after is None or type(after[0]) is not int or after[0] != count + 1:
            raise Refused("The admission debit could not be verified.")

    def propose_bound_start(self, task, *, identify, require_cutover=False, audit_refusal=False,
                            session_routing=False) -> BoundStartProposal:
        """Select a named candidate. A host attempt can audit a refusal without charging usage."""
        brief = Brief.parse(task)
        if not callable(identify):
            raise Refused("A bound-start proposal requires provider identity.")
        try:
            self.path.stat()
        except FileNotFoundError:
            raise Refused("A bound-start proposal requires classified admission storage.") from None
        with closing(self._connect_existing(writable=audit_refusal)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            version = self._schema_version(conn) if self._schema(conn, initialize=False) else None
            if (require_cutover or audit_refusal) and version not in _BOUND_VERSIONS:
                raise Refused("Bound-start routing requires explicit storage cutover.")
            if version not in _CLASSIFIED_VERSIONS:
                raise Refused("A bound-start proposal requires classified admission storage.")
            revision, policy = self._policy(conn)
            if session_routing:
                policy = {**policy, "enabled": True}
            reason = brief.pin_refusal(revision, policy)
            identities = self._route_identities(policy, identify, named_only=True) if reason is None else None
            now = int(self.clock())
            capability, provider_guard = None, None
            if reason is not None:
                alias, entry, skipped = None, None, []
            else:
                alias, entry, reason, skipped = self._select(conn, brief, policy, now, identities)
                if alias is not None:
                    try:
                        provider_guard = self._bound_provider_guard(policy, entry, version)
                    except HostCapabilityRefused as exc:
                        capability = exc
                        reason = exc.reason
                        skipped = [*skipped, {"alias": alias, "reason": reason}]
                        alias, entry = None, None
            if alias is None and audit_refusal:
                # Use the selection snapshot. If a concurrent writer invalidates it,
                # fail closed rather than reopen a path that may now name a different store.
                self._event(conn, now, "route_refused", {"role": brief.role, "revision": revision,
                                                         "reason": reason, "skipped": skipped})
        if capability is not None:
            raise capability
        if alias is None:
            raise self._selection_refusal(reason, skipped)
        return BoundStartProposal(revision, brief.role, alias, identities[alias],
                                  entry["model"], entry["reasoning_effort"], entry.get("parallel"), provider_guard)

    @staticmethod
    def _bound_receipt_key(proposal, attempt_id, binding):
        if type(attempt_id) is not str or not _ATTEMPT_ID.fullmatch(attempt_id):
            raise Refused("Invalid bound-start attempt ID.")
        if (type(proposal) is not BoundStartProposal or type(binding) is not tuple
                or len(binding) != 3 or any(type(value) is not str for value in binding)
                or binding != (proposal.selector, proposal.model, "chat_completions")):
            raise Refused("The bound route does not match the proposed binding.")
        return (proposal.revision, proposal.role, proposal.alias, proposal.selector,
                proposal.model, proposal.reasoning_effort)

    @staticmethod
    def _bound_receipt_at(conn, attempt_id, key):
        row = conn.execute(
            "SELECT revision, role, alias, selector, model, reasoning_effort, at "
            "FROM bound_start_receipts WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        if row is None:
            return None
        at = row["at"]
        if tuple(row)[:-1] != key or type(at) is not int or at < 0:
            raise Refused("The attempt ID does not match a valid bound-start receipt.")
        return at

    def read_bound_start_receipt(self, proposal: BoundStartProposal, attempt_id: str,
                                 binding: tuple[str, str, str]) -> BoundStartReceipt | None:
        """Resolve an ambiguous commit reply without debiting or granting a start."""
        key = self._bound_receipt_key(proposal, attempt_id, binding)
        try:
            self.path.stat()
        except FileNotFoundError:
            raise Refused("Bound-start receipts require explicit storage cutover.") from None
        with closing(self._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self._schema(conn, initialize=False) or self._schema_version(conn) not in _BOUND_VERSIONS:
                raise Refused("Bound-start receipts require explicit storage cutover.")
            at = self._bound_receipt_at(conn, attempt_id, key)
            return None if at is None else BoundStartReceipt(attempt_id, at, False)

    def commit_bound_start(self, proposal: BoundStartProposal, attempt_id: str,
                           binding: tuple[str, str, str], *, track_outcome=False,
                           provider_guard_verified=False, session_routing=False) -> BoundStartReceipt:
        """Record a debit for the trusted host's exact binding and attempt ID."""
        key = self._bound_receipt_key(proposal, attempt_id, binding)
        with self.transaction(write=True) as conn:
            version = self._schema_version(conn)
            if version not in _BOUND_VERSIONS:
                raise Refused("Bound-start receipts require explicit storage cutover.")
            at = self._bound_receipt_at(conn, attempt_id, key)
            if at is not None:
                return BoundStartReceipt(attempt_id, at, False)
            now = int(self.clock())
            revision, policy = self._policy(conn)
            if session_routing:
                policy = {**policy, "enabled": True}
            try:
                if revision != proposal.revision:
                    raise Conflict("Policy changed after the route was proposed; preview again.")
                entry = self._check_bound_start_candidate(conn, proposal, policy, now, version, provider_guard_verified)
            except (Conflict, AdmissionLimitRefused, HostCapabilityRefused) as exc:
                # Publish the refusal from the writer's snapshot before returning the error.
                refusal = exc
                if isinstance(exc, Conflict):
                    reason, skipped = "bound_start_stale", []
                else:
                    reason = exc.reason if isinstance(exc, HostCapabilityRefused) else "admission_limit"
                    skipped = [{"alias": proposal.alias, "reason": reason}]
                self._event(conn, now, "route_refused", {
                    "role": proposal.role, "revision": revision,
                    "reason": reason, "skipped": skipped,
                })
            else:
                conn.execute("INSERT INTO bound_start_receipts VALUES (?,?,?,?,?,?,?,?)", (attempt_id, *key, now))
                if self._bound_receipt_at(conn, attempt_id, key) != now:
                    raise Refused("The bound-start receipt could not be recorded.")
                self._record_usage(conn, entry, now, proposal.selector)
                event = self._event(conn, now, "route_admitted", {"role": proposal.role, "revision": proposal.revision,
                                                                 "alias": proposal.alias, "reason": "bound_start", "skipped": []})
                if track_outcome and version == _BOUND_OUTCOME_VERSION:
                    conn.execute("INSERT INTO bound_child_outcomes (event_id,attempt_id) VALUES (?,?)", (event, attempt_id))
                    linked = conn.execute(
                        "SELECT 1 FROM bound_child_outcomes WHERE event_id=? AND attempt_id=? AND outcome IS NULL",
                        (event, attempt_id),
                    ).fetchone()
                    if linked is None:
                        raise Refused("The bound child outcome link could not be recorded.")
                return BoundStartReceipt(attempt_id, now, True)
        raise refusal

    def record_bound_child_outcome(self, attempt_id: str, outcome: str) -> bool:
        """Accept evidence from the trusted host adapter only; never grant an admission."""
        if (type(attempt_id) is not str or not _ATTEMPT_ID.fullmatch(attempt_id)
                or type(outcome) is not str or outcome not in _CHILD_OUTCOMES):
            raise Refused("Invalid bound child outcome evidence.")
        with self.transaction(write=True) as conn:
            if self._schema_version(conn) != _BOUND_OUTCOME_VERSION:
                raise Refused("Bound child outcomes require explicit storage cutover.")
            row = conn.execute(
                "SELECT o.outcome FROM bound_child_outcomes o JOIN events e ON o.event_id=e.id "
                "JOIN bound_start_receipts r ON o.attempt_id=r.attempt_id WHERE o.attempt_id=? AND e.kind='route_admitted'",
                (attempt_id,),
            ).fetchone()
            if row is None:
                raise Refused("No retained instrumented admission matches this outcome.")
            if row["outcome"] == outcome:
                return False
            if row["outcome"] is not None:
                raise Refused("A conflicting child outcome was already recorded.")
            conn.execute("UPDATE bound_child_outcomes SET outcome=? WHERE attempt_id=?", (outcome, attempt_id))
            recorded = conn.execute("SELECT outcome FROM bound_child_outcomes WHERE attempt_id=?",
                                    (attempt_id,)).fetchone()
            if recorded is None or recorded["outcome"] != outcome:
                raise Refused("The bound child outcome could not be recorded.")
            return True

    def _check_bound_start_candidate(self, conn, proposal, policy, now, version, provider_guard_verified):
        if proposal.role == MODEL_CHOICE:
            still_routed = proposal.alias in policy["aliases"]
        else:
            still_routed = proposal.alias in policy["roles"].get(proposal.role, [])
        if not policy["enabled"] or not still_routed:
            raise Refused("The proposed route is no longer eligible.")
        entry = policy["aliases"][proposal.alias]
        expected_guard = self._bound_provider_guard(policy, entry, version)
        if (proposal.provider_guard != expected_guard
                or (expected_guard is not None and provider_guard_verified is not True)):
            raise Refused("The provider guard did not verify the proposed launch.")
        provider = entry["provider"]
        if (not worker_eligible(entry)
                or not provider.startswith("custom:") or provider != provider.lower()
                or entry.get("parallel") != proposal.parallel
                or (provider, entry["model"], entry["reasoning_effort"]) !=
                (proposal.selector, proposal.model, proposal.reasoning_effort)):
            raise Refused("The proposed route is no longer eligible.")
        used = self._verified_usage(conn, entry, now, proposal.selector)
        if used is None:
            raise Refused("Orchestra refused the bound start (legacy_usage_unverified).")
        if entry["request_limit"] and used >= entry["request_limit"]:
            raise AdmissionLimitRefused("Orchestra refused the bound start (admission_limit).")
        return entry

    def admit(self, task, *, identify=None, refuse_unbound_basalt=False, refuse_unbound_parallel=False,
              session_routing=False):
        """Reserve a route and count its admission, using the authority required by this schema."""
        brief = Brief.parse(task)
        with self.transaction(write=True) as conn:
            version = self._schema_version(conn)
            if version in _BOUND_VERSIONS:
                raise Refused("This store requires the bound-start protocol.")
            verified = version == _IDENTITY_USAGE_VERSION
            if verified and not callable(identify):
                raise Refused("Admission requires authoritative provider identity after storage cutover.")
            if not verified and identify is not None:
                raise Refused("Verified admission requires explicit admission storage cutover.")
            now = int(self.clock())
            revision, policy = self._policy(conn)
            if session_routing:
                policy = {**policy, "enabled": True}
            capability = None
            if reason := brief.pin_refusal(revision, policy):
                alias, entry, skipped = None, None, []
            else:
                identities = self._route_identities(policy, identify) if verified else None
                if not verified:
                    self._prune_usage(conn, now)
                alias, entry, reason, skipped = self._select(conn, brief, policy, now, identities)
                if alias is not None:
                    try:
                        _require_provider_guard_support(policy, entry)
                    except HostCapabilityRefused as exc:
                        capability = exc
                        reason = exc.reason
                        skipped = [*skipped, {"alias": alias, "reason": reason}]
                        alias, entry = None, None
                if (refuse_unbound_basalt and alias is not None
                        and entry["provider"].lower() == "custom:basalt"):
                    raise Refused("Basalt requires the Hermes pre-launch residency guard. Choose a hosted alias on this host.")
                if refuse_unbound_parallel and alias is not None and "parallel" in entry:
                    raise Refused("Parallel slots require the Hermes bound-start session concurrency guard.")
            detail = {"role": brief.role, "revision": revision, "reason": reason, "skipped": skipped}
            if alias is not None:
                detail["alias"] = alias
                self._record_usage(conn, entry, now, identities[alias] if verified else None)
                self._event(conn, now, "route_admitted", detail)
            else:
                self._event(conn, now, "route_refused", detail)
        if capability is not None:
            raise capability
        if alias is None:
            raise self._selection_refusal(reason, skipped)
        return {"alias": alias, **entry}

    @staticmethod
    def _selection_refusal(reason, skipped):
        explanation = ", ".join(f"{row['alias']}: {row['reason']}" for row in skipped)
        refusal = AdmissionLimitRefused if skipped and all(row["reason"] == "admission_limit" for row in skipped) else Refused
        return refusal(f"Orchestra refused the route ({reason})." + (f" {explanation}." if explanation else ""))

    def _select(self, conn, brief, policy, now, identities, *, projected=None):
        chain = policy["roles"].get(brief.role, [])
        if not policy["enabled"]:
            return None, None, "policy_disabled", []
        aliases = policy["aliases"]
        conflict = (has_admission_conflict(aliases) if identities is None else has_verified_conflict(aliases, identities))
        if conflict:
            return None, None, "provider_identity_conflict", []
        # Version-compatible offline policy can still exercise the old batch
        # cap. A slot-policy has no position cap: Hermes owns the live total.
        if brief.index >= policy["max_parallel"] and not any("parallel" in entry for entry in aliases.values()):
            return None, None, "batch_limit", []
        if brief.utf8_bytes > policy["max_brief_bytes"]:
            return None, None, "brief_limit", []
        if not brief.model_chosen and brief.alias is not None and brief.alias not in chain:
            return None, None, "alias_not_in_role_chain", []
        if brief.model_chosen or brief.alias is not None:
            names = [brief.alias]
        else:
            names = chain
        skipped = []
        for alias in names:
            entry = aliases.get(alias)
            if entry is None:
                skipped.append({"alias": alias, "reason": "inactive"})
                continue
            reason = self._skip_reason(conn, entry, brief, now, identities, alias,
                                       extra_admissions=0 if projected is None else projected.get(alias, 0))
            if reason is None:
                return alias, entry, "configured" if not skipped else "fallback", skipped
            skipped.append({"alias": alias, "reason": reason})
        return None, None, "no_eligible_route", skipped

    def _skip_reason(self, conn, entry, brief, now, identities, alias, *, extra_admissions=0):
        if not worker_eligible(entry):
            return "judge_only" if entry.get("judge_only") else "inactive"
        if brief.needs_vision and not entry["vision"]:
            return "vision_required"
        if brief.required_context_tokens > entry["context_tokens"]:
            return "context_window"
        limit = entry["request_limit"]
        if identities is not None:
            if alias not in identities:
                return "provider_identity_unverified"
            used = self._verified_usage(conn, entry, now, identities[alias])
            if used is None:
                return "legacy_usage_unverified"
        else:
            used = self._usage(conn, entry, now) if limit else 0
        if limit and used + extra_admissions >= limit:
            return "admission_limit"
        return None

    @contextmanager
    def _route_preview_snapshot(self, draft, *, revision=None):
        expected = None if draft is None else integer(draft["revision"], "revision", 0, _MAX_REVISION)
        proposed = None if draft is None else parse_policy(draft["policy"])
        with closing(self._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self._schema(conn, initialize=False):
                raise Refused("Orchestra route state has not been initialized.")
            version = self._schema_version(conn)
            now = int(self.clock())
            try:
                committed, policy = self._policy(conn)
            except PolicyError:
                raise Refused("Stored policy is invalid or unsupported.") from None
            if revision is not None and revision != committed:
                raise Conflict("Policy changed; refresh before previewing routes.")
            if proposed is not None and expected != committed:
                raise Conflict("Policy changed; refresh before comparing this draft.")
            mode = {_LITERAL_USAGE_VERSION: "literal", _IDENTITY_USAGE_VERSION: "classified",
                    _BOUND_START_VERSION: "bound_start", _BOUND_OUTCOME_VERSION: "bound_start"}[version]
            yield conn, version, policy, proposed, {"revision": committed, "as_of": now,
                                                   "admission_mode": mode, "runtime_availability": "not_checked"}

    def preview_route(self, brief, *, draft=None, identify=None):
        """Evaluate policies against one usage snapshot without admitting work."""
        with self._route_preview_snapshot(draft) as (conn, version, policy, proposed, metadata):
            row, = self._preview_rows(conn, (brief,), policy, proposed, metadata["as_of"], version, identify)
            return {**metadata, **row}

    @staticmethod
    def _preview_briefs(scenarios):
        if type(scenarios) is not list or not 1 <= len(scenarios) <= _MAX_PREVIEW_BATCH:
            raise PolicyError("Supply between 1 and 12 route scenarios.")
        briefs = []
        for index, scenario in enumerate(scenarios):
            if type(scenario) is not dict or "index" in scenario:
                raise PolicyError("Supply route scenario measurements only; list order sets position.")
            briefs.append(Brief.parse_scenario({**scenario, "index": index}))
        return briefs

    @classmethod
    def rehearse_empty_ledger(cls, policy, batches):
        """Run ordered previews on literal identities with no persisted state or provider lookup."""
        policy = parse_policy(policy)
        planned = [cls._preview_briefs(scenarios) for scenarios in batches]
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            cls._schema(conn)
            conn.execute("PRAGMA query_only=ON")
            preview = cls(":memory:")
            return [preview._preview_rows(conn, briefs, policy, None, 0, _LITERAL_USAGE_VERSION, None)
                    for briefs in planned]

    def preview_route_batch(self, scenarios, *, revision, draft=None, identify=None):
        """Project admission in listed order without writing to the usage ledger."""
        revision = integer(revision, "revision", 0, _MAX_REVISION)
        briefs = self._preview_briefs(scenarios)
        with self._route_preview_snapshot(draft, revision=revision) as (conn, version, policy, proposed, metadata):
            rows = self._preview_rows(conn, briefs, policy, proposed, metadata["as_of"], version, identify)
            return {**metadata, "simulation": "ordered_admissions", "rows": rows}

    def plan_route(self, body, *, identify=None):
        """Rank a committed role's eligible aliases without admitting or reserving a task."""
        required = {"revision", "scenario", "scope", "prefer_speed"}
        if type(body) is not dict or not required <= body.keys() <= required | {"exclude_alias", "minimum_intelligence"}:
            raise PolicyError("Supply a revision, measured scenario, scope, and speed preference only, with optional tier floor and excluded alias.")
        revision = integer(body["revision"], "revision", 0, _MAX_REVISION)
        prefer_speed = boolean(body["prefer_speed"], "prefer_speed")
        scope = body["scope"]
        if type(scope) is not str or scope not in _SCOPE_FLOORS:
            raise PolicyError("Unsupported project scope.")
        scenario = body["scenario"]
        if type(scenario) is not dict or "index" in scenario:
            raise PolicyError("Supply measurements for a single route.")
        brief = Brief.parse_scenario(scenario)
        floor = _SCOPE_FLOORS[scope]
        if "minimum_intelligence" in body:
            requested = body["minimum_intelligence"]
            if requested not in INTELLIGENCE or INTELLIGENCE.index(requested) < INTELLIGENCE.index(floor):
                raise PolicyError("The requested intelligence floor must meet or exceed the scope floor.")
            floor = requested
        excluded = body.get("exclude_alias")
        if "exclude_alias" in body and not valid_identifier(excluded, ALIAS):
            raise PolicyError("Invalid excluded alias.")
        with self._route_preview_snapshot(None, revision=revision) as (conn, version, policy, _, meta):
            if excluded is not None and excluded not in policy["roles"].get(brief.role, []):
                raise PolicyError("The excluded alias must belong to the requested role.")
            row, = self._preview_rows(conn, (brief,), policy, None, meta["as_of"], version, identify)
            decision = self._rank_route_plan(row["current"], policy["aliases"], floor, excluded, prefer_speed)
            return {**meta, "required_context_tokens": row["required_context_tokens"],
                    "minimum_intelligence": floor, "decision": decision}

    @staticmethod
    def _rank_route_plan(preview, aliases, floor, excluded, prefer_speed):
        floor_score = _LEGACY_INTELLIGENCE.get(floor, floor)
        score = lambda value: value if type(value) is int else _LEGACY_INTELLIGENCE.get(value)
        pace = lambda value: value if type(value) is int else _LEGACY_SPEED.get(value, -1)
        candidates, eligible = [], []
        for row in preview["candidates"]:
            name, status, reason = row["alias"], row["status"], row["reason"]
            entry = aliases[name]
            tier, speed = entry.get("intelligence"), entry.get("speed")
            if status in {"selected", "eligible"}:
                if name == excluded:
                    reason = "excluded_for_redo"
                elif tier is None:
                    reason = "intelligence_unrated"
                elif (score(tier) if score(tier) is not None else -1) < floor_score:
                    reason = "intelligence_below_floor"
                status = "eligible" if reason is None else "ineligible"
                if reason is None:
                    eligible.append(name)
            candidates.append({"alias": name, "status": status, "reason": reason,
                               "intelligence": tier, "speed": speed})
        selected, reason = None, preview["reason"]
        if eligible:
            if prefer_speed:
                eligible.sort(key=lambda name: -pace(aliases[name].get("speed")))
            chosen = eligible[0]
            selected = {"alias": chosen, **{key: aliases[chosen][key] for key in ("provider", "model", "reasoning_effort")}}
            next(row for row in candidates if row["alias"] == chosen)["status"] = "selected"
            reason = "intake_recommended"
        elif reason in {"configured", "fallback"}:
            reason = "no_eligible_route"
        return {"selected": selected, "reason": reason, "candidates": candidates}

    def _preview_rows(self, conn, briefs, policy, proposed, now, version, identify):
        proofs = {}

        def proof_for(selector):
            if selector not in proofs:
                proofs[selector] = identify(selector)
            return proofs[selector]

        rows = [{"required_context_tokens": brief.required_context_tokens} for brief in briefs]
        for lane, candidate in (("current", policy), ("proposed", proposed)):
            if candidate is None:
                continue
            identities = (self._route_identities(candidate, proof_for if identify is not None else None,
                                                 named_only=version in _BOUND_VERSIONS)
                          if version in _CLASSIFIED_VERSIONS else None)
            # One alias represents one admission bucket: _select refuses a
            # policy whose aliases resolve to overlapping provider/model keys.
            projected = {}
            for row, brief in zip(rows, briefs):
                decision = self._preview_selection(conn, brief, candidate, now, identities, projected)
                row[lane] = decision
                if decision["selected"] is not None:
                    alias = decision["selected"]["alias"]
                    projected[alias] = projected.get(alias, 0) + 1
        return rows

    def _preview_selection(self, conn, brief, policy, now, identities, projected):
        alias, entry, reason, skipped = self._select(conn, brief, policy, now, identities, projected=projected)
        selected = None if alias is None else {"alias": alias, **{
            key: entry[key] for key in ("provider", "model", "reasoning_effort")}}
        skipped_by_alias = {row["alias"]: row["reason"] for row in skipped}
        if brief.model_chosen:
            candidates_names = [brief.alias] if brief.alias in policy["aliases"] else []
        else:
            candidates_names = policy["roles"].get(brief.role, [])
        candidates = []
        for name in candidates_names:
            rejection = None
            if reason not in {"configured", "fallback", "no_eligible_route"}:
                status, rejection = "not_evaluated", reason
            elif not brief.model_chosen and brief.alias is not None and name != brief.alias:
                status = "not_requested"
            elif name == alias:
                status = "selected"
            else:
                rejection = skipped_by_alias.get(name)
                if rejection is None:
                    rejection = self._skip_reason(conn, policy["aliases"][name], brief, now, identities, name,
                                                  extra_admissions=projected.get(name, 0))
                status = "ineligible" if rejection else "eligible"
            candidates.append({"alias": name, "status": status, "reason": rejection})
        return {"selected": selected, "reason": reason, "skipped": skipped, "candidates": candidates}

    def _route_identities(self, policy, identify, *, named_only=False):
        active = self._active_aliases(policy["aliases"]) if policy["enabled"] else {}
        if named_only:
            active = {alias: entry for alias, entry in active.items() if entry["provider"].startswith("custom:")}
        return verified_identities(active, identify)

    def run_activity(self, run_id, *, before=None):
        """Read one page of retained workflow audit metadata, even for an archived run."""
        try:
            self.path.stat()
        except FileNotFoundError:
            return [], None
        with closing(self._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self._schema(conn, initialize=False):
                return [], None
            rows = conn.execute(
                "SELECT id,at,detail FROM events WHERE (:before IS NULL OR id < :before) "
                "AND CASE WHEN kind='workflow' THEN json_extract(detail, '$.id') END = :run_id "
                "ORDER BY id DESC LIMIT :limit",
                {"before": before, "run_id": run_id, "limit": _ACTIVITY_PAGE_SIZE + 1},
            ).fetchall()
        events = []
        for row in rows[:_ACTIVITY_PAGE_SIZE]:
            message = "Stored workflow audit event is invalid."
            detail = stored_object(row["detail"], message)
            fields = {key: detail.get(key) for key in ("id", "workflow", "state", "action")}
            if (fields["id"] != run_id or any(type(value) is not str or not value for value in fields.values())
                    or type(row["at"]) is not int or not 1 <= row["id"] <= 2**53 - 1):
                raise Refused(message)
            events.append({"id": row["id"], "at": row["at"], "kind": "workflow", "detail": fields})
        next_before = events[-1]["id"] if len(rows) > _ACTIVITY_PAGE_SIZE else None
        return events, next_before

    ROUTE_ACTIVITY_KINDS = ("route_admitted", "route_refused")
    # Reasons emitted by route selection, pin checks and bound-start commit.
    _ADMITTED_REASONS = ("configured", "fallback", "bound_start")
    _REFUSED_REASONS = ("policy_disabled", "provider_identity_conflict", "batch_limit", "brief_limit",
                        "alias_not_in_role_chain", "no_eligible_route", "admission_limit", "route_pin_stale",
                        "route_pin_mismatch", "bound_start_stale", "provider_guard_unsupported")
    _SKIP_REASONS = ("inactive", "judge_only", "vision_required", "context_window", "provider_identity_unverified",
                     "legacy_usage_unverified", "admission_limit", "provider_guard_unsupported")

    @staticmethod
    def _route_activity_detail(row):
        try:
            raw = stored_object(row["detail"], "Stored route audit detail is invalid.")
        except Refused:
            # Retain the event envelope without guessing missing or unreadable detail.
            raw = {}

        detail = {}
        if State._valid_revision(raw.get("revision")):
            detail["revision"] = raw["revision"]
        if raw.get("role") in (*ROLES, MODEL_CHOICE):
            detail["role"] = raw["role"]
        admitted = row["kind"] == "route_admitted"
        if admitted and valid_identifier(raw.get("alias"), ALIAS):
            detail["alias"] = raw["alias"]
        if raw.get("reason") in (State._ADMITTED_REASONS if admitted else State._REFUSED_REASONS):
            detail["reason"] = raw["reason"]
        skipped = raw.get("skipped")
        # Policy allows at most four candidates per role. Never project extra entries.
        if type(skipped) is list:
            detail["skipped"] = [
                {"alias": item["alias"], "reason": item["reason"]} for item in skipped[:4]
                if type(item) is dict and valid_identifier(item.get("alias"), ALIAS)
                and item.get("reason") in State._SKIP_REASONS
            ]
        return detail

    def route_activity(self, *, kind=None, role=None, alias=None, before=None):
        """Read retained route decisions, matching aliases only where the event logged them."""
        try:
            self.path.stat()
        except FileNotFoundError:
            return [], None
        events = []
        with closing(self._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self._schema(conn, initialize=False):
                return [], None
            outcome = "NULL AS child_outcome"
            join = ""
            if self._schema_version(conn) == _BOUND_OUTCOME_VERSION:
                # Match Overview's exact event-ID join; JSON is never outcome evidence.
                outcome = ("CASE WHEN o.event_id IS NOT NULL "
                           f"THEN CASE WHEN o.outcome IN {_CHILD_OUTCOMES} THEN o.outcome "
                           "WHEN o.outcome IS NULL THEN 'unknown' END END AS child_outcome")
                join = "LEFT JOIN bound_child_outcomes o ON e.kind='route_admitted' AND e.id=o.event_id "
            # Writer detail fits well below 2 KiB (four 48-character aliases and fixed codes).
            # Bound the scan to the ring and filter on projected fields before counting a page.
            rows = conn.execute(
                "SELECT e.id,e.at,e.kind,CASE WHEN length(CAST(e.detail AS BLOB)) <= 2048 "
                f"THEN CAST(e.detail AS BLOB) END AS detail,{outcome} FROM events e {join}"
                "WHERE e.id > (SELECT MAX(id) FROM events) - :ring AND e.id BETWEEN 1 AND :safe_max "
                "AND e.id < :before AND typeof(e.at)='integer' AND e.at BETWEEN 0 AND :safe_max "
                "AND e.kind IN (:admitted,:refused) AND (:kind IS NULL OR e.kind=:kind) ORDER BY e.id DESC",
                {"ring": MAX_EVENTS, "safe_max": _MAX_REVISION,
                 "before": _MAX_REVISION + 1 if before is None else before, "kind": kind,
                 "admitted": self.ROUTE_ACTIVITY_KINDS[0], "refused": self.ROUTE_ACTIVITY_KINDS[1]},
            )
            for row in rows:
                detail = self._route_activity_detail(row)
                if role is not None and detail.get("role") != role:
                    continue
                if alias is not None:
                    aliases = ([detail.get("alias")] if row["kind"] == "route_admitted" else
                               [entry["alias"] for entry in detail.get("skipped", ())])
                    if alias not in aliases:
                        continue
                if len(events) == _ACTIVITY_PAGE_SIZE:
                    return events, events[-1]["id"]
                if row["child_outcome"] is not None:
                    detail["child_outcome"] = row["child_outcome"]
                events.append({"id": row["id"], "at": row["at"], "kind": row["kind"], "detail": detail})
        return events, None

    def overview(self, *, identify=None):
        with self.transaction() as conn:
            revision, policy = self._policy(conn)
            now = int(self.clock())
            aliases = policy["aliases"]
            version = self._schema_version(conn)
            classified = version in _CLASSIFIED_VERSIONS
            identities = verified_identities(aliases, identify) if classified else {}
            usage = []
            for alias, entry in sorted(aliases.items()):
                identity = identities.get(alias)
                used = self._verified_usage(conn, entry, now, identity) if classified else self._usage(conn, entry, now)
                result = {"alias": alias, "used": used, "limit": entry["request_limit"]}
                reopens_at = self._headroom_reopens_at(conn, entry, now, used, identity)
                if reopens_at is not None:
                    result["reopens_at"] = reopens_at
                usage.append(result)
            outcomes = []
            if version == _BOUND_OUTCOME_VERSION:
                collected = {}
                rows = conn.execute(
                    "SELECT e.detail, o.outcome FROM bound_child_outcomes o "
                    "JOIN events e ON e.id=o.event_id WHERE e.kind='route_admitted'"
                )
                for row in rows:
                    detail = stored_object(row["detail"], "Stored route audit event is invalid.")
                    alias = detail.get("alias")
                    outcome = row["outcome"]
                    if not valid_identifier(alias, ALIAS) or (outcome is not None and outcome not in _CHILD_OUTCOMES):
                        raise Refused("Stored route audit event is invalid.")
                    bucket = collected.get(alias)
                    if bucket is None:
                        bucket = {"alias": alias, "tracked": 0, "pending": 0,
                                  **{name: 0 for name in _CHILD_OUTCOMES}}
                        collected[alias] = bucket
                    bucket["tracked"] += 1
                    bucket["pending" if outcome is None else outcome] += 1
                outcomes = [collected[name] for name in sorted(collected)]
            events = []
            activity = "SELECT id,at,kind,detail,NULL AS child_outcome FROM events ORDER BY id DESC LIMIT 50"
            if version == _BOUND_OUTCOME_VERSION:
                activity = ("SELECT e.id,e.at,e.kind,e.detail,CASE WHEN o.event_id IS NOT NULL "
                            "THEN COALESCE(o.outcome,'unknown') END AS child_outcome FROM events e "
                            "LEFT JOIN bound_child_outcomes o ON e.id=o.event_id ORDER BY e.id DESC LIMIT 50")
            for row in conn.execute(activity):
                detail = stored_object(row["detail"], "Stored audit event is invalid.")
                detail.pop("child_outcome", None)  # Only the exact retained join is evidence.
                if row["kind"] == "workflow":
                    detail.pop("version", None)
                    detail.pop("artifact", None)
                if row["kind"] == "route_admitted" and row["child_outcome"] is not None:
                    detail["child_outcome"] = row["child_outcome"]
                events.append({"id": row["id"], "at": row["at"], "kind": row["kind"], "detail": detail})
            runs = []
            for row in conn.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 50"):
                try:
                    run = WorkflowStore._lookup(conn, row["id"])
                except ValueError:
                    raise Refused("A stored workflow run is invalid.") from None
                runs.append({**run, "policy_stale": run["revision"] != revision})
        result = {"revision": revision, "policy": policy, "active": usage, "admissions_as_of": now,
                  "events": events, "runs": runs}
        if outcomes:
            result["outcomes"] = outcomes
        return result