"""Master opt-in must never be inferred from the other switches or legacy state."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from engine.session_controls import SessionControls


class SessionControlsTests(unittest.TestCase):
    def test_legacy_session_requires_explicit_master_opt_in(self):
        with TemporaryDirectory() as temporary:
            state_path = Path(temporary) / "state.sqlite3"
            controls = SessionControls(state_path)
            conn = sqlite3.connect(controls.path)
            try:
                with conn:
                    conn.execute("CREATE TABLE disabled (session_id TEXT, feature TEXT, PRIMARY KEY(session_id, feature))")
                    conn.execute("CREATE TABLE routing_opt_in (session_id TEXT PRIMARY KEY)")
                    conn.execute("INSERT INTO disabled VALUES ('owner', 'gates')")
                    conn.execute("INSERT INTO routing_opt_in VALUES ('owner')")
            finally:
                conn.close()

            expected = {"orchestration": False, "gates": False, "routing": True}
            original = controls.path.read_bytes()
            self.assertEqual(expected, controls.read("owner"))
            self.assertEqual(original, controls.path.read_bytes())

            controls.set("owner", "orchestration", True)
            self.assertEqual({**expected, "orchestration": True}, SessionControls(state_path).read("owner"))
            self.assertEqual({"orchestration": False, "gates": True, "routing": True}, controls.read("other"))

            controls.set("owner", "orchestration")
            self.assertEqual(expected, controls.read("owner"))

            controls.set("owner", "routing", False)
            reopened = SessionControls(state_path)
            self.assertEqual({**expected, "routing": False}, reopened.read("owner"))
            self.assertTrue(reopened.read("other")["routing"])
            reopened.set("owner", "routing")
            self.assertEqual(expected, controls.read("owner"))
