"""Profile-scoped SQLite policy, admissions and bounded audit data."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time

from .policy import MAX_WINDOW, ROLES, PolicyError, integer, parse_policy

MAX_EVENTS = 1_000
PROMPT_OVERHEAD_TOKENS = 512
SCHEMA_VERSION = 1
_MAX_REVISION = 2**53 - 1


class Conflict(ValueError):
    """The stored revision changed; reload before retrying."""


class Refused(ValueError):
    """An Orchestra policy denied an operation."""


@dataclass(frozen=True)
class Brief:
    role: str
    alias: str | None
    index: int
    needs_vision: bool
    utf8_bytes: int
    token_hint: int

    @property
    def required_context_tokens(self):
        """Conservative lower bound: one token per UTF-8 byte plus prompt overhead."""
        return max(self.token_hint, self.utf8_bytes + PROMPT_OVERHEAD_TOKENS)

    @classmethod
    def parse(cls, task):
        if type(task) is not dict:
            raise PolicyError("Task must be an object.")
        role, alias = task.get("agent_role", "scout"), task.get("alias")
        if role not in ROLES or (alias is not None and (type(alias) is not str or not 1 <= len(alias) <= 48)):
            raise PolicyError("Choose a supported role and optional alias from its chain.")
        vision = task.get("vision_required", False)
        if type(vision) is not bool:
            raise PolicyError("vision_required must be a boolean.")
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
                   integer(task.get("min_context_tokens", 0), "min_context_tokens", 0, 10_000_000))


class State:
    def __init__(self, path, *, clock=time.time, make_directory=None):
        self.path = Path(path)
        self.clock = clock
        self._make_directory = make_directory

    @contextmanager
    def transaction(self, *, write=False):
        if self._make_directory is not None:
            self._make_directory(self.path.parent)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=3.0)
        conn.row_factory = sqlite3.Row
        try:
            self._schema(conn)
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _schema(conn):
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            raise Refused("This Orchestra state uses a different schema version.")
        conn.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS usage (provider TEXT NOT NULL, model TEXT NOT NULL, at INTEGER NOT NULL,
                count INTEGER NOT NULL, PRIMARY KEY(provider, model, at));
            CREATE INDEX IF NOT EXISTS usage_expiry ON usage(at);
            CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, owner TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL);
            PRAGMA user_version=1;
            COMMIT;
        """)

    @staticmethod
    def _policy(conn):
        row = conn.execute("SELECT rev, body FROM policy WHERE id=1").fetchone()
        return (row["rev"], parse_policy(json.loads(row["body"]))) if row else (0, parse_policy({}))

    def get_policy(self):
        with self.transaction() as conn:
            return self._policy(conn)

    @staticmethod
    def _event(conn, now, kind, details):
        conn.execute("INSERT INTO events(at, kind, detail) VALUES(?,?,?)", (now, kind, json.dumps(details)))
        conn.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (MAX_EVENTS,))

    def save_policy(self, expected, raw):
        expected = integer(expected, "revision", 0, _MAX_REVISION - 1)
        policy = parse_policy(raw)
        with self.transaction(write=True) as conn:
            current, before = self._policy(conn)
            if current != expected:
                raise Conflict("Policy changed; refresh and reapply your changes.")
            if before == policy:
                return current, before
            revision = current + 1
            conn.execute("INSERT OR REPLACE INTO policy(id, rev, body) VALUES(1, ?, ?)",
                         (revision, json.dumps(policy, sort_keys=True)))
            self._event(conn, int(self.clock()), "policy_saved", {"revision": revision})
            return revision, policy

    @staticmethod
    def _usage(conn, entry, now):
        return conn.execute(
            "SELECT COALESCE(SUM(count),0) FROM usage WHERE provider=? AND model=? AND at>?",
            (entry["provider"].casefold(), entry["model"], now - entry["window_seconds"]),
        ).fetchone()[0]

    def admit(self, task):
        brief = Brief.parse(task)
        with self.transaction(write=True) as conn:
            now = int(self.clock())
            revision, policy = self._policy(conn)
            alias, entry, reason, skipped = self._select(conn, brief, policy, now)
            detail = {"role": brief.role, "revision": revision, "reason": reason, "skipped": skipped}
            if alias is not None:
                detail["alias"] = alias
                conn.execute("DELETE FROM usage WHERE at <= ?", (now - MAX_WINDOW,))
                conn.execute(
                    "INSERT INTO usage VALUES(?,?,?,1) ON CONFLICT(provider,model,at) DO UPDATE SET count=count+1",
                    (entry["provider"].casefold(), entry["model"], now),
                )
                self._event(conn, now, "route_admitted", detail)
            else:
                self._event(conn, now, "route_refused", detail)
        if alias is None:
            explanation = ", ".join(f"{row['alias']}: {row['reason']}" for row in skipped)
            raise Refused(f"Orchestra refused the route ({reason})." + (f" {explanation}." if explanation else ""))
        return {"alias": alias, **entry}

    def _select(self, conn, brief, policy, now):
        chain = policy["roles"].get(brief.role, [])
        if not policy["enabled"]:
            return None, None, "policy_disabled", []
        if brief.index >= policy["max_parallel"]:
            return None, None, "batch_limit", []
        if brief.utf8_bytes > policy["max_brief_bytes"]:
            return None, None, "brief_limit", []
        if brief.alias is not None and brief.alias not in chain:
            return None, None, "alias_not_in_role_chain", []
        skipped = []
        for alias in ([brief.alias] if brief.alias is not None else chain):
            entry = policy["aliases"][alias]
            reason = self._skip_reason(conn, entry, brief, now)
            if reason is None:
                return alias, entry, "fallback" if skipped else "configured", skipped
            skipped.append({"alias": alias, "reason": reason})
        return None, None, "no_eligible_route", skipped

    def _skip_reason(self, conn, entry, brief, now):
        if not entry["enabled"] or entry["availability"] != "configured":
            return "inactive"
        if brief.needs_vision and not entry["vision"]:
            return "vision_required"
        if brief.required_context_tokens > entry["context_tokens"]:
            return "context_window"
        limit = entry["request_limit"]
        if limit and self._usage(conn, entry, now) >= limit:
            return "admission_limit"
        return None

    def overview(self):
        with self.transaction() as conn:
            revision, policy = self._policy(conn)
            now = int(self.clock())
            usage = [{"alias": alias, "used": self._usage(conn, entry, now), "limit": entry["request_limit"]}
                     for alias, entry in sorted(policy["aliases"].items())]
            events = [{**dict(row), "detail": json.loads(row["detail"])} for row in conn.execute(
                "SELECT id,at,kind,detail FROM events ORDER BY id DESC LIMIT 50")]
            runs = []
            for row in conn.execute("SELECT id,version,body FROM runs ORDER BY rowid DESC LIMIT 50"):
                body = json.loads(row["body"])
                runs.append({**body, "id": row["id"], "version": row["version"],
                             "policy_stale": body["revision"] != revision})
        return {"revision": revision, "policy": policy, "active": usage, "events": events, "runs": runs}
