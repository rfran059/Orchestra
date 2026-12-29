"""Provider names recognized as synonyms cannot reset a rolling admission budget."""

from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest

from engine.policy import PolicyError
from engine.state import Refused, State


def policy(*providers):
    aliases = {f"route-{index}": {"provider": provider, "model": "fixture", "request_limit": 1}
               for index, provider in enumerate(providers)}
    return {"enabled": True, "aliases": aliases, "roles": {"scout": list(aliases)}}


class ProviderAdmissionIdentityTests(unittest.TestCase):
    def setUp(self):
        sandbox = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(sandbox) / "state.sqlite3"
        self.store = State(self.path, clock=lambda: 10_000)

    def test_synonyms_cannot_define_different_aliases_for_one_route(self):
        with self.assertRaisesRegex(PolicyError, "same provider and model"):
            self.store.save_policy(0, policy("z-ai", "zai"))
        self.assertEqual(0, self.store.get_policy()[0])

    def test_budget_survives_changing_the_provider_spelling(self):
        self.store.save_policy(0, policy("Z-AI"))
        self.assertEqual("Z-AI", self.store.admit({"goal": "Initial task"})["provider"])
        self.store.save_policy(1, policy("zai"))
        self.assertEqual(1, self.store.overview()["active"][0]["used"])
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.store.admit({"goal": "Next task"})

    def test_counts_admissions_written_with_pre_upgrade_provider_keys(self):
        configured = policy("zai")
        configured["aliases"]["route-0"]["request_limit"] = 5
        self.store.save_policy(0, configured)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executemany("INSERT INTO usage VALUES(?,?,?,?)", [
                ("z-ai", "fixture", 10_000, 2), ("glm", "fixture", 10_000, 2),
            ])
        self.store.admit({"goal": "Count the fifth admission"})
        self.assertEqual(5, self.store.overview()["active"][0]["used"])
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.store.admit({"goal": "No sixth admission"})

    def test_usage_rows_keep_the_configured_provider_key_for_rollback(self):
        self.store.save_policy(0, policy("z-ai"))
        self.store.admit({"goal": "Count using the storage format an older reader expects"})
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual([(1,)], conn.execute("SELECT count FROM usage WHERE provider='z-ai'").fetchall())

    def test_named_custom_routes_remain_independent(self):
        self.store.save_policy(0, policy("custom:z-ai", "custom:zai"))
        first = self.store.admit({"goal": "First named route"})
        second = self.store.admit({"goal": "Second named route"})
        self.assertEqual(("custom:z-ai", "custom:zai"), (first["provider"], second["provider"]))

    def test_legacy_conflict_refuses_admission_but_remains_editable(self):
        self.store.save_policy(0, policy("zai"))
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE policy SET body=? WHERE id=1", (json.dumps(policy("z-ai", "zai")),))
        overview = self.store.overview()
        self.assertEqual({"route-0", "route-1"}, set(overview["policy"]["aliases"]))
        with self.assertRaisesRegex(Refused, "provider_identity_conflict"):
            self.store.admit({"goal": "Do not admit an ambiguous legacy policy"})
        self.assertEqual(2, self.store.save_policy(overview["revision"], policy("zai"))[0])
        self.assertEqual("zai", self.store.admit({"goal": "Configured route"})["provider"])