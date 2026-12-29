"""Authenticated route history over a disposable SQLite profile."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engine import policy, state, workflow


HEADERS = {"x-test-admitted": "1"}
ADMITTED = {"revision": 1, "role": "scout", "alias": "worker", "reason": "configured", "skipped": []}
REFUSED = {"revision": 1, "role": "scout", "reason": "no_eligible_route",
           "skipped": [{"alias": "worker", "reason": "inactive"}]}


class RouteActivityTests(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi import FastAPI, Request
            from fastapi.testclient import TestClient
        except ModuleNotFoundError as exc:
            if exc.name not in {"fastapi", "httpx", "httpx2"}:
                raise
            self.skipTest(f"FastAPI test dependencies unavailable: {exc}")
        from dashboard import plugin_api

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "state" / "state.sqlite3"
        self.store = state.State(self.path, clock=lambda: 100)
        host = SimpleNamespace(profile_state=lambda: self.store)
        self.enterContext(patch.object(plugin_api, "_modules", return_value=(host, state, policy, workflow)))
        app = FastAPI()

        @app.middleware("http")
        async def hosted_admission(request: Request, call_next):
            request.state.hosted_http_authenticated = request.headers.get("x-test-admitted") == "1"
            return await call_next(request)

        app.include_router(plugin_api.router)
        self.client = self.enterContext(TestClient(app))

    def get(self, params=(), *, headers=HEADERS):
        response = self.client.get("/route-activity", params=params, headers=headers)
        self.assertEqual("no-store", response.headers.get("cache-control"))
        return response

    def page(self, params=()):
        response = self.get(params)
        self.assertEqual(200, response.status_code, response.text)
        result = response.json()
        self.assertEqual({"ok", "events", "next_before"}, result.keys())
        self.assertIs(result["ok"], True)
        return result

    def test_auth_precedes_validation_and_state_read(self):
        self.assertEqual(401, self.get({"before": "bad", "profile": "default"}, headers={}).status_code)
        self.assertFalse(self.path.parent.exists())

    def test_rejects_invalid_or_repeated_filters(self):
        invalid = [("kind", "policy_saved"), ("role", "Scout"), ("alias", "Worker"),
                   ("alias", "sk-fixture"), ("alias", "a" * 49), ("alias", " worker")]
        invalid += [("before", cursor) for cursor in ("", "0", "01", "-1", "1.0", "9007199254740992")]
        invalid += [("aliass", "worker")]
        for item in invalid:
            with self.subTest(item=item):
                self.assertEqual(422, self.get([item]).status_code)
        for item in (("kind", "route_admitted"), ("role", "scout"), ("alias", "worker"),
                     ("before", "4"), ("profile", "default")):
            with self.subTest(repeated=item):
                self.assertEqual(422, self.get([item, item]).status_code)
        self.assertFalse(self.path.parent.exists())

    def test_missing_and_empty_state_are_not_initialized(self):
        self.assertEqual({"ok": True, "events": [], "next_before": None}, self.page())
        self.assertFalse(self.path.parent.exists())
        self.path.parent.mkdir()
        self.path.touch()
        self.assertEqual([], self.page()["events"])
        self.assertEqual(b"", self.path.read_bytes())
        self.assertEqual([self.path], list(self.path.parent.iterdir()))

    def test_filters_before_paging_and_reads_beyond_overview(self):
        with self.store.transaction(write=True) as conn:
            for _ in range(31):
                self.store._event(conn, 100, "route_refused", REFUSED)
                self.store._event(conn, 100, "route_admitted", ADMITTED)
                self.store._event(conn, 100, "route_refused", {**REFUSED, "role": "coder"})
                self.store._event(conn, 100, "route_refused", {**REFUSED, "alias": "worker", "skipped": []})
                self.store._event(conn, 100, "policy_saved", {})
        self.assertNotIn(1, [row["id"] for row in self.store.overview()["events"]])
        before = self.path.read_bytes()
        filters = {"kind": "route_refused", "role": "scout", "alias": "worker"}
        first = self.page(filters)
        self.assertEqual(list(range(151, 1, -5)), [row["id"] for row in first["events"]])
        self.assertEqual(6, first["next_before"])
        self.assertEqual(first, self.page(filters))
        self.assertEqual(first, self.page({**filters, "profile": "default"}))
        self.assertEqual({"ok": True, "next_before": None,
                          "events": [{"id": 1, "at": 100, "kind": "route_refused", "detail": REFUSED}]},
                         self.page({**filters, "before": first["next_before"], "profile": "default"}))
        self.assertEqual([], self.page({**filters, "before": 1})["events"])
        self.assertIsNone(self.page({**filters, "before": 151})["next_before"])
        admitted = self.page({"alias": "worker", "kind": "route_admitted"})
        self.assertEqual(list(range(152, 2, -5)), [row["id"] for row in admitted["events"]])
        self.assertEqual([], self.page({"alias": "work"})["events"])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual([self.path], list(self.path.parent.iterdir()))

    def test_cursor_cannot_resurrect_evicted_ring_rows(self):
        with self.store.transaction(write=True) as conn:
            for _ in range(1001):
                self.store._event(conn, 100, "route_admitted", ADMITTED)
        page = self.page({"before": 3})
        self.assertEqual([2], [row["id"] for row in page["events"]])
        self.assertIsNone(page["next_before"])

    def test_projection_drops_unsafe_stored_detail_and_ignores_forged_outcome(self):
        with self.store.transaction(write=True) as conn:
            self.store._event(conn, 100, "route_admitted", {**ADMITTED, "attempt_id": "a" * 32,
                              "child_outcome": "completed", "model": "secret", "notes": "private"})
            self.store._event(conn, 100, "route_refused", {"revision": True, "role": ["scout"],
                              "alias": "worker", "reason": "private", "skipped": [
                                  {"alias": "sk-fixture", "reason": "inactive"},
                                  {"alias": "worker", "reason": "private"},
                                  {"alias": "secondary", "reason": "context_window", "notes": "private"},
                              ]})
        self.assertEqual([
            {"id": 2, "at": 100, "kind": "route_refused",
             "detail": {"skipped": [{"alias": "secondary", "reason": "context_window"}]}},
            {"id": 1, "at": 100, "kind": "route_admitted", "detail": ADMITTED},
        ], self.page()["events"])
        self.assertEqual([], self.page({"kind": "route_refused", "alias": "worker"})["events"])

    def test_alias_does_not_match_admission_fallbacks(self):
        skipped = [{"alias": "primary", "reason": "inactive"}]
        with self.store.transaction(write=True) as conn:
            self.store._event(conn, 100, "route_admitted", {**ADMITTED, "reason": "fallback", "skipped": skipped})
        self.assertEqual([], self.page({"alias": "primary"})["events"])
        self.assertEqual(skipped, self.page({"alias": "worker"})["events"][0]["detail"]["skipped"])

    def test_malformed_detail_keeps_only_envelope_and_cannot_match_alias(self):
        with self.store.transaction(write=True) as conn:
            for detail in (b"\xff", '{"alias":"worker","alias":"other"}'):
                conn.execute("INSERT INTO events (at,kind,detail) VALUES (100,'route_admitted',?)", (detail,))
        self.assertEqual([{"id": n, "at": 100, "kind": "route_admitted", "detail": {}} for n in (2, 1)],
                         self.page()["events"])
        self.assertEqual([], self.page({"alias": "worker"})["events"])

    def test_only_exact_bound_outcome_is_exposed_and_is_enum_checked(self):
        selector = "custom:fixture"
        identify = lambda name: {"status": "named", "selector": name} if name == selector else None
        self.store.upgrade_admission_storage()
        self.store.upgrade_bound_start_storage()
        self.store.upgrade_bound_outcome_storage()
        self.store.save_policy(0, {"enabled": True, "roles": {"scout": ["worker"]}, "aliases": {
            "worker": {"provider": selector, "model": "Exact"},
        }}, identify=identify)
        proposal = self.store.propose_bound_start({"goal": "Test retained history"}, identify=identify)
        binding = (selector, "Exact", "chat_completions")
        for attempt, track in (("a" * 32, False), ("b" * 32, True), ("c" * 32, True), ("d" * 32, True)):
            self.store.commit_bound_start(proposal, attempt, binding, track_outcome=track)
        self.store.record_bound_child_outcome("b" * 32, "completed")
        with self.store.transaction(write=True) as conn:
            conn.execute("PRAGMA ignore_check_constraints=ON")
            conn.execute("UPDATE bound_child_outcomes SET outcome=? WHERE attempt_id=?", ("private", "d" * 32))
        base = {**ADMITTED, "reason": "bound_start"}
        self.assertEqual([
            {"id": 5, "at": 100, "kind": "route_admitted", "detail": base},
            {"id": 4, "at": 100, "kind": "route_admitted", "detail": {**base, "child_outcome": "unknown"}},
            {"id": 3, "at": 100, "kind": "route_admitted", "detail": {**base, "child_outcome": "completed"}},
            {"id": 2, "at": 100, "kind": "route_admitted", "detail": base},
        ], self.page()["events"])
