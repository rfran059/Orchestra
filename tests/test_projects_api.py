"""Authenticated projects-root setting, independent of policy state."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engine import policy, state, workflow
from engine.projects import ProjectsDirectory


class ProjectAPITests(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi import FastAPI, Request
            from fastapi.testclient import TestClient
        except ModuleNotFoundError as exc:
            if exc.name not in {"fastapi", "httpx", "httpx2"}:
                raise
            self.skipTest(f"FastAPI test dependencies unavailable: {exc}")
        from dashboard import plugin_api

        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = state.State(self.base / "profile" / "state.sqlite3")
        host = SimpleNamespace(profile_projects=lambda: ProjectsDirectory(self.store))
        self.enterContext(patch.object(plugin_api, "_modules", return_value=(host, state, policy, workflow)))
        app = FastAPI()

        @app.middleware("http")
        async def admission(request: Request, call_next):
            request.state.hosted_http_authenticated = request.headers.get("x-fixture") == "admitted"
            return await call_next(request)

        app.include_router(plugin_api.router)
        self.client = self.enterContext(TestClient(app))
        self.headers = {"x-fixture": "admitted"}

    def test_authenticated_save_readback_without_materializing_root(self):
        root = self.base / "project workspace"
        initial = self.client.get("/projects", headers=self.headers)
        self.assertEqual(200, initial.status_code, initial.text)
        self.assertEqual("no-store", initial.headers.get("cache-control"))
        self.assertFalse(self.store.session_controls.path.exists())
        response = self.client.put("/projects", headers=self.headers, json={"projects_directory": str(root)})
        self.assertEqual(200, response.status_code, response.text)
        expected = {"ok": True, "projects_directory": str(root)}
        self.assertEqual(expected, response.json())
        self.assertEqual(expected, self.client.get("/projects", headers=self.headers).json())
        self.assertFalse(root.exists())
        self.assertFalse(self.store.path.exists())

    def test_refused_auth_or_invalid_input_leaves_setting_unwritten(self):
        root = self.base / "not authorized"
        self.assertEqual(401, self.client.get("/projects").status_code)
        self.assertEqual(401, self.client.put("/projects", json={"projects_directory": str(root)}).status_code)
        for payload in ({}, {"projects_directory": "relative"}, {"projects_directory": str(root), "enabled": True}):
            response = self.client.put("/projects", headers=self.headers, json=payload)
            self.assertEqual(422, response.status_code, response.text)
        self.assertFalse(self.store.session_controls.path.exists())
        self.assertFalse(root.exists())
