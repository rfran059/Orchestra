"""The authenticated Timeline reads only exact-run retained audit rows."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engine import policy, state, workflow


RUN_ID = "a" * 32
OTHER_RUN_ID = "b" * 32
DETAIL = {"id": RUN_ID, "workflow": "feature", "state": "blocked", "action": "block"}
HEADERS = {"x-test-admitted": "1"}
POLICY = {"enabled": True, "aliases": {"worker": {"provider": "custom:fixture", "model": "fixture-model"}},
          "roles": {"scout": ["worker"]}}


class ActivityReadbackTests(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi import FastAPI, Request
            from fastapi.testclient import TestClient
        except ModuleNotFoundError as exc:
            if exc.name not in {"fastapi", "httpx", "httpx2"}:
                raise
            self.skipTest(f"FastAPI test dependencies unavailable: {exc}")
        from dashboard import plugin_api

        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temporary) / "state.sqlite3"
        self.state = state.State(self.path)
        host = SimpleNamespace(profile_state=lambda: self.state)
        self.enterContext(patch.object(plugin_api, "_modules", return_value=(host, state, policy, workflow)))
        self.enterContext(patch.object(plugin_api, "_identify_from_request", return_value=None))

        app = FastAPI()

        @app.middleware("http")
        async def hosted_admission(request: Request, call_next):
            request.state.hosted_http_authenticated = request.headers.get("x-test-admitted") == "1"
            return await call_next(request)

        app.include_router(plugin_api.router)
        self.client = self.enterContext(TestClient(app))

    def _get(self, **params):
        return self.client.get("/activity", headers=HEADERS, params={"run_id": RUN_ID, **params})

    def _event(self, conn, kind="workflow", **detail):
        self.state._event(conn, 100, kind, {**DETAIL, "version": 7, "artifact": "c" * 64,
                                          "extra": "not part of the Timeline", **detail})

    def _assert_page(self, response, event_ids, *, cursor=None):
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("no-store", response.headers.get("cache-control"))
        self.assertEqual({
            "ok": True, "run_id": RUN_ID, "next_before": cursor,
            "events": [{"id": event_id, "at": 100, "kind": "workflow", "detail": DETAIL}
                       for event_id in event_ids],
        }, response.json())

    def test_pages_exact_run_before_limit_even_when_older_than_overview(self):
        with self.state.transaction(write=True) as conn:
            self._event(conn)  # ID 1, older than the newest 50 global rows.
            for _ in range(30):
                self._event(conn, id=OTHER_RUN_ID)
                self._event(conn, kind="route_admitted")  # Same detail.id, wrong kind.
                self._event(conn)
        overview = self.client.get("/overview", headers=HEADERS)
        self.assertEqual(200, overview.status_code, overview.text)
        self.assertNotIn(1, [event["id"] for event in overview.json()["events"]])
        expected = list(range(91, 3, -3))
        self._assert_page(self._get(), expected, cursor=4)
        self._assert_page(self._get(before=4), [1])
        self._assert_page(self._get(before=1), [])
        self._assert_page(self._get(before=91), expected[1:] + [1])  # Exactly 30 remain.

    def test_refuses_unauthenticated_requests_before_validating_queries(self):
        for params in ({}, {"run_id": RUN_ID}):
            with self.subTest(params=params):
                response = self.client.get("/activity", params=params)
                self.assertEqual(401, response.status_code)
                self.assertEqual("no-store", response.headers.get("cache-control"))
        self.assertFalse(self.path.exists())

    def test_refuses_invalid_or_ambiguous_parameters(self):
        invalid = [[], [("run_id", "")], [("run_id", "a" * 31)], [("run_id", RUN_ID.upper())],
                   [("run_id", "g" * 32)], [("run_id", RUN_ID), ("run_id", OTHER_RUN_ID)],
                   [("run_id", RUN_ID), ("before", "1"), ("before", "2")]]
        invalid += [[("run_id", RUN_ID), ("before", cursor)] for cursor in
                    ("", "0", "01", "-1", "+1", "1.0", "1e3", " 1", "١", "9007199254740992", "1" * 5000)]
        for params in invalid:
            with self.subTest(params=str(params)[:120]):
                response = self.client.get("/activity", headers=HEADERS, params=params)
                self.assertEqual(422, response.status_code, response.text)
                self.assertEqual("no-store", response.headers.get("cache-control"))
        self.assertFalse(self.path.exists())

    def test_missing_state_returns_empty_without_creating_directory_or_schema(self):
        self.state = state.State(self.path.parent / "not-created" / self.path.name)
        self._assert_page(self._get(), [])
        self.assertFalse(self.state.path.parent.exists())
        self.state = state.State(self.path)
        self.path.touch()
        self._assert_page(self._get(), [])
        self.assertEqual(b"", self.path.read_bytes())

    def test_read_does_not_write_existing_policy_or_audit(self):
        self.state.save_policy(0, POLICY)
        with self.state.transaction(write=True) as conn:
            self._event(conn)
        before = self.path.read_bytes()
        self._assert_page(self._get(before=9007199254740991), [2])
        response = self._get(run_id=OTHER_RUN_ID)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({"ok": True, "run_id": OTHER_RUN_ID, "events": [], "next_before": None}, response.json())
        self.assertEqual(before, self.path.read_bytes())

    def test_unexpected_state_errors_are_no_store_503(self):
        self.path.write_text("not a SQLite database", encoding="utf-8")
        response = self._get()
        self.assertEqual(503, response.status_code, response.text)
        self.assertEqual("no-store", response.headers.get("cache-control"))
        self.assertEqual("not a SQLite database", self.path.read_text(encoding="utf-8"))

    def test_unreadable_matching_event_is_not_reported_as_empty(self):
        with self.state.transaction(write=True) as conn:
            self.state._event(conn, 100, "workflow", {"id": RUN_ID})
        response = self._get()
        self.assertEqual(503, response.status_code, response.text)
        self.assertEqual("no-store", response.headers.get("cache-control"))

    def test_unreadable_policy_and_unrelated_event_kind_do_not_block_audit_read(self):
        self.state.save_policy(0, POLICY)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertEqual(1, conn.execute("UPDATE policy SET body='not JSON'").rowcount)
            conn.execute("INSERT INTO events (at,kind,detail) VALUES (100,'route_admitted','not JSON')")
            conn.execute("INSERT INTO events (at,kind,detail) VALUES (100,'workflow',?)", (json.dumps(DETAIL),))
        self._assert_page(self._get(), [3])
