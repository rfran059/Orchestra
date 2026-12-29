"""The offline brief preflight measures what admission actually sees."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "orchestra.brief-preview.v1"
CANARY = "do-not-echo-fixture"


class BriefPreviewTests(unittest.TestCase):
    def invoke(self, raw, code):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base / "draft.json"
            path.write_bytes(raw)
            result = subprocess.run(
                [sys.executable, "-B", "-m", "scripts.project_workflow", "brief-preview", "--input", str(path)],
                cwd=ROOT, env={**os.environ, "HERMES_HOME": str(base / "unavailable-profile")},
                capture_output=True, timeout=60,
            )
            self.assertEqual(code, result.returncode, result.stdout + result.stderr)
            self.assertEqual(b"", result.stderr)
            self.assertNotIn(CANARY.encode(), result.stdout)
            self.assertNotIn(str(path).encode(), result.stdout)
            self.assertEqual({path}, set(base.iterdir()))
            self.assertEqual(raw, path.read_bytes())
            return json.loads(result.stdout)

    def invoke_tasks(self, tasks, code):
        return self.invoke(json.dumps({"tasks": tasks}, ensure_ascii=False).encode(), code)

    def test_reports_only_positions_bytes_required_window_and_vision(self):
        data = self.invoke_tasks([
            {"goal": "é", "context": "🚗", "alias": CANARY},
            {"goal": "x", "vision_required": True},
            {"goal": "x", "min_context_tokens": 2000},
        ], 0)
        self.assertEqual({"schema": SCHEMA, "status": "measured", "tasks": [
            {"row": 1, "brief_bytes": 6, "required_context_tokens": 518, "vision_required": False},
            {"row": 2, "brief_bytes": 1, "required_context_tokens": 16897, "vision_required": True},
            {"row": 3, "brief_bytes": 1, "required_context_tokens": 2000, "vision_required": False},
        ]}, data)

    def test_invalid_task_has_no_partial_measurement(self):
        for task in ({"goal": CANARY, "index": 4}, {"goal": CANARY, "vision_required": 1},
                     {"goal": CANARY, "route_pin": {}}, {"goal": CANARY, "extra": {}}, None):
            with self.subTest(task=task):
                self.assertEqual({"schema": SCHEMA, "status": "not_verified", "reason": "invalid_task", "row": 2},
                                 self.invoke_tasks([{"goal": CANARY}, task], 2))

    def test_bad_or_unbounded_input_refuses_without_echo(self):
        for raw, reason in (
            (b'{"tasks":[{"goal":"x","goal":"y"}]}', "input_unreadable"),
            (b'{"tasks":[{"goal":"x","min_context_tokens":NaN}]}', "input_unreadable"),
            (b'{"tasks":[]}', "invalid_tasks_envelope"),
            (b'{"tasks":[{"goal":"x"}],"metadata":{}}', "invalid_tasks_envelope"),
            (json.dumps({"tasks": [{"goal": "x"}] * 13}).encode(), "invalid_tasks_envelope"),
            (b' ' * (256 * 1024 + 1), "input_too_large"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual({"schema": SCHEMA, "status": "not_verified", "reason": reason}, self.invoke(raw, 2))
