"""Grade two SQL read models on synthetic data without knowing the trial arm."""
from contextlib import closing
import json
import re
import sqlite3

BRIEF = """Write two SQLite queries for a small inventory system. Return one JSON object
with exactly these keys: stock_balance and reorder_queue. Each value is a single
read-only SELECT query string. No Markdown or explanation.

Schema:
  products(sku TEXT PRIMARY KEY, active INTEGER, available INTEGER)
  movements(sku TEXT, day TEXT, units INTEGER)
  orders(sku TEXT, due_day TEXT, units INTEGER, status TEXT)
Dates are ISO YYYY-MM-DD strings. A product has zero or more movement and order
rows. All the fields shown are non-null; movements use signed units.

stock_balance: Return every product, even if inactive or with no movements.
Sum signed movement units up to and including 2025-06-15; use zero if there
are no matching movements. Columns: sku, on_hand. Sort by sku ascending.

reorder_queue: For active products only, sum outstanding units from orders
with status 'open' due on or before 2025-06-18, and subtract the product's
available units (a separate snapshot, not the movement sum). Keep only strictly
positive shortfalls. Columns: sku, shortfall. Sort largest shortfall first,
then sku ascending. Do not include products without a matching open order.
"""

_SCHEMA = """
CREATE TABLE products(sku TEXT PRIMARY KEY, active INTEGER NOT NULL, available INTEGER NOT NULL);
CREATE TABLE movements(sku TEXT NOT NULL, day TEXT NOT NULL, units INTEGER NOT NULL);
CREATE TABLE orders(sku TEXT NOT NULL, due_day TEXT NOT NULL, units INTEGER NOT NULL, status TEXT NOT NULL);
"""
_TABLE_FIELDS = {
    "products": frozenset(("sku", "active", "available")),
    "movements": frozenset(("sku", "day", "units")),
    "orders": frozenset(("sku", "due_day", "units", "status")),
}
_COLUMNS = {"stock_balance": ("sku", "on_hand"), "reorder_queue": ("sku", "shortfall")}
_SCENARIOS = {
    "empty": ((), (), (), (), ()),
    "mixed": (
        (("A", 1, 3), ("B", 1, 0), ("C", 0, 1), ("D", 1, 10)),
        (("A", "2025-06-14", 6), ("A", "2025-06-15", -1), ("A", "2025-06-16", 9),
         ("B", "2025-06-15", -2), ("D", "2025-06-15", 4)),
        (("A", "2025-06-17", 4, "open"), ("A", "2025-06-18", 5, "open"),
         ("B", "2025-06-12", 2, "open"), ("B", "2025-06-12", 9, "cancelled"),
         ("B", "2025-06-19", 8, "open"), ("C", "2025-06-18", 50, "open"), ("D", "2025-06-18", 10, "open")),
        (("A", 5), ("B", -2), ("C", 0), ("D", 4)),
        (("A", 6), ("B", 2)),
    ),
    "boundaries": (
        (("X", 1, 1), ("Y", 1, 0), ("Z", 1, 2), ("W", 1, 0)),
        (("X", "2025-06-15", 1), ("X", "2025-06-16", -9), ("Z", "2025-06-01", 7)),
        (("X", "2025-06-18", 3, "open"), ("Y", "2025-06-18", 4, "open"),
         ("Z", "2025-06-10", 4, "open"), ("W", "2025-06-19", 20, "open")),
        (("W", 0), ("X", 1), ("Y", 0), ("Z", 7)),
        (("Y", 4), ("X", 2), ("Z", 2)),
    ),
    "no_orders": (
        (("N", 1, -2),),
        (),
        (),
        (("N", 0),),
        (),
    ),
}
_FUNCTIONS = frozenset(("abs", "coalesce", "count", "ifnull", "iif", "max", "min", "nullif", "sum", "total"))


def _authorize(action, name, field, database, _trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database is not None and database.casefold() == "main":
        if name in _TABLE_FIELDS and (field == "" or field in _TABLE_FIELDS[name]):
            return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and field is not None and field.casefold() in _FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _matches(db, query, columns, expected):
    if not isinstance(query, str) or len(query) > 4096:
        return False
    remaining = 100

    def use_budget():
        nonlocal remaining
        remaining -= 1
        return remaining <= 0

    db.set_progress_handler(use_budget, 1000)
    try:
        with closing(db.execute(query)) as rows:
            if tuple(col[0] for col in rows.description or ()) != columns:
                return False
            actual = tuple(rows.fetchmany(len(expected) + 1))
            return len(actual) == len(expected) and all(
                type(sku) is str and type(units) is int and (sku, units) == pair
                for (sku, units), pair in zip(actual, expected)
            )
    except (sqlite3.Error, UnicodeError):
        return False
    finally:
        db.set_progress_handler(None, 0)


def _decode(reply, keys):
    def unique(items):
        doc = dict(items)
        if len(doc) != len(items):
            raise ValueError("Duplicate response keys")
        return doc

    if not isinstance(reply, str) or len(reply) > 16_384:
        return {}
    try:
        doc = json.loads(reply, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return {}
    return doc if isinstance(doc, dict) and doc.keys() == keys else {}


def grade_reply(reply: str | None) -> dict[str, dict[str, bool]]:
    """Apply the same exact row and type checks to any reply, regardless of arm."""
    queries = _decode(reply, _COLUMNS.keys())
    scores = {name: {} for name in _COLUMNS}
    for case, (products, moves, orders, balance, queue) in _SCENARIOS.items():
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(_SCHEMA)
            db.executemany("INSERT INTO products VALUES (?, ?, ?)", products)
            db.executemany("INSERT INTO movements VALUES (?, ?, ?)", moves)
            db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", orders)
            db.execute("PRAGMA query_only = ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 65_536)
            db.set_authorizer(_authorize)
            for (name, columns), expected in zip(_COLUMNS.items(), (balance, queue)):
                scores[name][case] = _matches(db, queries.get(name), columns, expected)
    return scores


# This rubric is separate from quality; never drop non-adherent turns from the latter.
ROLE_KEYS = {"coder": "stock_balance", "reviewer": "reorder_queue"}


def dispatch_adherence(calls, results, admissions, *, final_reply=None, batch_id=None):
    """Require independently attributable, correct joined results for both planned roles."""
    report = {"batch": False, "linked_completions": False, "workers": {}, "adherent": False}
    if len(calls) != 1 or not isinstance(calls[0], list) or len(calls[0]) != len(ROLE_KEYS):
        return report
    assigned = []
    for task in calls[0]:
        if not isinstance(task, dict):
            return report
        role, goal = task.get("agent_role"), task.get("goal")
        if not isinstance(role, str) or not isinstance(goal, str):
            return report
        key = ROLE_KEYS.get(role)
        mentioned = set(re.findall(r"\b\w+\b", goal)) & _COLUMNS.keys()
        if not key or mentioned != {key} or task.get("alias") != "pilot":
            return report
        assigned.append(key)
    if set(assigned) != set(_COLUMNS):
        return report
    report["batch"] = True
    receipts = {}
    if isinstance(batch_id, str) and batch_id:
        for event in admissions if isinstance(admissions, list) else ():
            if not isinstance(event, dict):
                continue
            role, attempt = event.get("role"), event.get("attempt_id")
            if not isinstance(role, str):
                continue
            key = ROLE_KEYS.get(role)
            if (key is not None and key not in receipts and event.get("alias") == "pilot"
                    and event.get("child_outcome") == "completed"
                    and event.get("batch_id") == batch_id and isinstance(attempt, str) and attempt):
                receipts[key] = attempt
    by_index = {row["task_index"]: row for row in results
                if isinstance(row, dict) and type(row.get("task_index")) is int}
    if len(results) != len(ROLE_KEYS) or by_index.keys() != set(range(len(ROLE_KEYS))):
        return report
    report["linked_completions"] = (
        len(admissions) == len(ROLE_KEYS) and receipts.keys() == _COLUMNS.keys()
        and len(set(receipts.values())) == len(ROLE_KEYS)
        and all(by_index[index].get("attempt_id") == receipts[key]
                and by_index[index].get("batch_id") == batch_id
                for index, key in enumerate(assigned))
    )
    parent_queries = _decode(final_reply, _COLUMNS.keys())
    for index, key in enumerate(assigned):
        row = by_index[index]
        query = _decode(row.get("summary"), {key}).get(key)
        api_calls = row.get("api_calls")
        budget_met = (type(api_calls) is int and 1 <= api_calls <= 3
                      and isinstance(row.get("tool_trace"), list) and not row.get("tool_trace"))
        valid = isinstance(query, str) and all(grade_reply(json.dumps(dict.fromkeys(_COLUMNS) | {key: query}))[key].values())
        report["workers"][key] = {"completed": row.get("status") == "completed" and row.get("exit_reason") == "completed",
                                  "budget_met": budget_met, "correct": valid, "exact_reuse": valid and query == parent_queries.get(key)}
    report["adherent"] = report["linked_completions"] and all(
        row["completed"] and row["budget_met"] and row["correct"] for row in report["workers"].values()
    )
    return report
