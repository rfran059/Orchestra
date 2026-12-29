"""Owning-chat away mode; deferral never grants execution or changes policy."""

import json

from .session_controls import check_session_id
from .storage import Refused

_SCHEMA = "CREATE TABLE IF NOT EXISTS away_mode (session_id TEXT PRIMARY KEY NOT NULL, pending TEXT NOT NULL)"
_MAX_ITEMS = 8
_MAX_ITEM_BYTES = 384


def _item(text):
    if not isinstance(text, str) or not text or not text.isprintable():
        raise Refused("Supply one nonempty line for each deferred item.")
    text = " ".join(text.split())
    if not text or len(text.encode("utf-8")) > _MAX_ITEM_BYTES:
        raise Refused(f"Deferred items must be 1–{_MAX_ITEM_BYTES} UTF-8 bytes each.")
    return text


class AwayMode:
    def __init__(self, controls, owner):
        self._controls = controls
        self._owner = check_session_id(owner)

    def _read(self, conn):
        if conn is None or not conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='away_mode'"
        ).fetchone():
            return None
        row = conn.execute("SELECT pending FROM away_mode WHERE session_id=?", (self._owner,)).fetchone()
        return json.loads(row[0]) if row is not None else None

    def _enabled(self, conn):
        return self._controls.enabled(conn, self._owner, "orchestration")

    def start(self):
        with self._controls.transaction(write=True) as conn:
            if not self._enabled(conn):
                raise Refused("Orchestra is off in this session. Use /orchestra on first.")
            conn.execute(_SCHEMA)
            conn.execute("INSERT OR IGNORE INTO away_mode VALUES (?, '[]')", (self._owner,))
            return len(self._read(conn))

    def status(self):
        with self._controls.transaction() as conn:
            items = self._read(conn)
            active = items is not None and self._enabled(conn)
            return {"active": active, "pending": len(items or ()),
                    **({"paused": True} if items is not None and not active else {})}

    def defer(self, pending, *, only_if_active=False):
        with self._controls.transaction(write=True) as conn:
            items = self._read(conn)
            if items is None or not self._enabled(conn):
                if only_if_active:
                    return None
                raise Refused("Away mode isn't active in this chat.")
            items = list(dict.fromkeys([*items, *(_item(text) for text in pending)]))
            if len(items) > _MAX_ITEMS:
                raise Refused("The deferred queue is full. No items from this call were added.")
            conn.execute("UPDATE away_mode SET pending=? WHERE session_id=?", (json.dumps(items), self._owner))
            return {"active": True, "pending": len(items)}

    def finish(self, reason):
        # An idempotent manual off does not need to create any tables.
        if reason == "off":
            with self._controls.transaction() as conn:
                if self._read(conn) is None:
                    return []
        with self._controls.transaction(write=True) as conn:
            items = self._read(conn)
            if reason != "off" and (items is None or not self._enabled(conn)):
                raise Refused("Away mode isn't active in this chat.")
            if reason == "blocked" and not items:
                raise Refused("Record the owner decision blocking further work before ending away mode.")
            if items is not None:
                conn.execute("DELETE FROM away_mode WHERE session_id=?", (self._owner,))
            return items or []


def workflow(mode, text):
    if text is None:
        return mode.status()
    if isinstance(text, str) and text.startswith("defer:"):
        return mode.defer([text.removeprefix("defer:").lstrip(" ")])
    if text in ("complete", "blocked"):
        return {"active": False, "reason": text, "deferred": mode.finish(text)}
    raise Refused("Use afk with no text, 'defer: ITEM', 'complete', or 'blocked'.")


def clarify_items(args):
    questions = args.get("questions") if isinstance(args, dict) else None
    if not isinstance(questions, list) or not 1 <= len(questions) <= 5:
        raise Refused("Supply one to five clarification questions.")
    for entry in questions:
        if not isinstance(entry, dict) or entry.keys() - {"question", "choices", "multi_select"}:
            raise Refused("Invalid clarification question.")
        question = _item(entry.get("question"))
        choices, multiple = entry.get("choices", []), entry.get("multi_select", False)
        if not isinstance(choices, list) or len(choices) > 4 or type(multiple) is not bool:
            raise Refused("Invalid clarification options.")
        if choices:
            label = "Select multiple" if multiple else "Options"
            question += f" ({label}: {'; '.join(_item(choice) for choice in choices)})"
        yield question


def command(mode, verb):
    if verb == "":
        count = mode.start()
        return (f"AFK: on · {count} deferred. Keep working on authorized tasks. "
                "Required approvals and consent still apply.")
    if verb == "status":
        status = mode.status()
        label = "on" if status["active"] else "off"
        if status.get("paused"):
            label += " (paused while Orchestra is off)"
        return f"AFK: {label} · {status['pending']} deferred."
    if verb == "off":
        items = mode.finish("off")
        return "AFK: off." + ("\n\nDeferred items:\n" + "\n".join(f"- {item}" for item in items) if items else "")
    return "Use `/orchestra afk`, `/orchestra afk status`, or `/orchestra afk off`."
