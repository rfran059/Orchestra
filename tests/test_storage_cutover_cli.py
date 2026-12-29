"""In-process operator registration against a disposable profile and real SQLite."""

import argparse
from contextlib import closing, redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from engine import state as state_module
from engine.state import State


class StorageCutoverCLI(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "plugin-data" / "orchestra" / "state.sqlite3"
        self.backup = self.home / "before.sqlite3"
        self.state = State(self.path)
        # Only the Hermes API boundary is stubbed; keep Orchestra path checks,
        # CLI registration, dispatch, schema checks and backup code real.
        delegation = ModuleType("agent.delegation_provider")
        delegation.DelegationProvider = object
        delegation.DelegationRouteError = RuntimeError
        constants = ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: self.home
        constants.mkdir_under_hermes_home = lambda path: path.mkdir(parents=True, exist_ok=True)
        root = Path(__file__).resolve().parents[1] / "engine"
        host_spec = importlib.util.spec_from_file_location("engine.host", root / "host.py")
        spec = importlib.util.spec_from_file_location("engine.integration", root / "integration.py")
        integration = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {delegation.__name__: delegation, constants.__name__: constants}):
            host = importlib.util.module_from_spec(host_spec)
            host_spec.loader.exec_module(host)
            sys.modules[host_spec.name] = host
            spec.loader.exec_module(integration)
        commands = {}
        integration.register_operator(SimpleNamespace(register_cli_command=lambda name, *args: commands.update({name: args})))
        _, setup, self.operator = commands["orchestra"]
        self.parser = argparse.ArgumentParser(prog="hermes orchestra")
        setup(self.parser)

    def run_cli(self, *argv):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            try:
                self.operator(self.parser.parse_args(argv))
            except SystemExit as exc:
                raise SystemExit(errors.getvalue().strip() if exc.code == 2 else exc.code) from None
        return json.loads(output.getvalue())

    def cutover(self, *, start=1, target=4, revision=1, backup=None):
        return self.run_cli("storage-cutover", "--from-schema", str(start), "--target-schema", str(target),
                            "--revision", str(revision), "--backup", str(backup or self.backup))

    def sql(self, query, *, path=None):
        with closing(sqlite3.connect(path or self.path)) as conn, conn:
            return conn.execute(query).fetchall()

    def test_fresh_preflight_never_initializes_and_cutover_refuses_missing_store(self):
        info = self.run_cli("storage-preflight")
        self.assertEqual(0, info["current_schema"])
        self.assertEqual(4, info["target_schema"])
        self.assertFalse(info["ready"])
        with self.assertRaisesRegex(SystemExit, "Initialize.*status"):
            self.cutover(start=0, revision=0)
        self.assertEqual([], list(self.home.iterdir()))
        self.run_cli("status")
        self.assertTrue(self.run_cli("storage-preflight")["ready"])
        self.assertEqual(4, self.cutover(revision=0)["current_schema"])

    def test_confirmed_cutover_preserves_original_and_creates_empty_ledgers(self):
        self.state.save_policy(0, {"enabled": False, "max_parallel": 2})
        self.sql("INSERT INTO usage VALUES('custom:fixture','worker',50,3)")
        self.sql("INSERT INTO events(at,kind,detail) VALUES(51,'legacy','{}')")
        original = self.path.read_bytes()
        info = self.run_cli("storage-preflight")
        self.assertEqual((1, 4, 1, True), tuple(info[key] for key in
                         ("current_schema", "target_schema", "revision", "ready")))
        self.assertEqual(original, self.path.read_bytes())
        result = self.cutover()
        self.assertEqual((4, 1, True), tuple(result[key] for key in ("current_schema", "revision", "verified")))
        self.assertEqual(4, self.run_cli("storage-preflight")["current_schema"])
        self.assertEqual([(1,)], self.sql("PRAGMA user_version", path=self.backup))
        for table in ("policy", "usage", "events", "runs"):
            self.assertEqual(self.sql(f"SELECT * FROM {table}", path=self.backup), self.sql(f"SELECT * FROM {table}"))
        for table in ("admission_usage", "bound_start_receipts", "bound_child_outcomes"):
            self.assertEqual([], self.sql(f"SELECT * FROM {table}"))
        self.assertFalse(self.run_cli("storage-preflight")["ready"])
        repeat = self.backup.with_name("repeat.sqlite3")
        with self.assertRaisesRegex(SystemExit, "already"):
            self.cutover(start=4, backup=repeat)
        self.assertFalse(repeat.exists())

    def test_requires_explicit_current_target_revision_and_new_separate_backup(self):
        self.state.save_policy(0, {"enabled": False, "max_parallel": 2})
        original = self.path.read_bytes()
        with self.assertRaisesRegex(SystemExit, "required"):
            self.run_cli("storage-cutover")
        for kwargs, text in (({"revision": 0}, "revision changed"), ({"start": 2}, "schema changed"),
                             ({"target": 3}, "target schema"), ({"backup": self.path}, "must differ"),
                             ({"backup": self.path.with_name("sibling.sqlite3")}, "separate directory")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(SystemExit, text):
                self.cutover(**kwargs)
        self.assertFalse(self.backup.exists())
        self.backup.write_bytes(b"untouchable")
        with self.assertRaisesRegex(SystemExit, "already exists"):
            self.cutover()
        self.assertEqual(b"untouchable", self.backup.read_bytes())
        self.assertEqual(original, self.path.read_bytes())

    def test_refuses_enabled_policy_without_modifying_it(self):
        self.state.save_policy(0, {"enabled": True})
        info = self.run_cli("storage-preflight")
        self.assertTrue(info["routing_enabled"])
        self.assertFalse(info["ready"])
        with self.assertRaisesRegex(SystemExit, "Turn off Orchestra routing"):
            self.cutover()
        self.assertFalse(self.backup.exists())
        self.assertTrue(self.state.get_policy()[1]["enabled"])

    def test_incompatible_final_step_rolls_back_all_steps_and_retains_backup(self):
        self.state.save_policy(0, {"enabled": False, "max_parallel": 2})
        self.sql("CREATE TABLE bound_child_outcomes (unsupported INTEGER)")
        original = self.path.read_bytes()
        with self.assertRaisesRegex(SystemExit, "incomplete or incompatible"):
            self.cutover()
        self.assertEqual(original, self.path.read_bytes())
        self.assertEqual([(1,)], self.sql("PRAGMA user_version", path=self.backup))
        self.assertEqual([], self.sql("SELECT name FROM sqlite_master WHERE name='admission_usage'"))

    def test_wal_snapshot_contains_committed_rows_and_holds_writer_lock_until_publish(self):
        self.state.save_policy(0, {"enabled": False, "max_parallel": 2})
        sync_name = state_module.sync_backup_name

        def sync_with_contender(path):
            with closing(sqlite3.connect(self.path, timeout=0)) as conn:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    conn.execute("BEGIN IMMEDIATE")
            sync_name(path)

        with closing(sqlite3.connect(self.path)) as holder:
            self.assertEqual(("wal",), holder.execute("PRAGMA journal_mode=WAL").fetchone())
            holder.execute("PRAGMA wal_autocheckpoint=0")
            holder.execute("INSERT INTO usage VALUES('custom:fixture','worker',50,3)")
            holder.commit()
            with patch.object(state_module, "sync_backup_name", sync_with_contender):
                self.assertTrue(self.cutover()["verified"])
        self.assertEqual([("delete",)], self.sql("PRAGMA journal_mode", path=self.backup))
        self.assertEqual([("custom:fixture", "worker", 50, 3)], self.sql("SELECT * FROM usage", path=self.backup))

    def test_backup_sync_failure_never_changes_live_schema(self):
        self.state.save_policy(0, {"max_parallel": 2})
        with patch.object(state_module, "sync_backup_name", side_effect=OSError("fixture-only path")):
            with self.assertRaisesRegex(SystemExit, "backup name; storage was not upgraded"):
                self.cutover()
        self.assertEqual([(1,)], self.sql("PRAGMA user_version"))
        self.assertEqual([(1,)], self.sql("PRAGMA user_version", path=self.backup))

    def test_verification_failure_reports_committed_cutover_and_retains_backup(self):
        self.state.save_policy(0, {"max_parallel": 2})
        with patch.object(State, "storage_preflight", side_effect=sqlite3.OperationalError("fixture-only path")):
            with self.assertRaisesRegex(SystemExit, "committed, but readback could not be verified"):
                self.cutover()
        self.assertEqual(4, self.run_cli("storage-preflight")["current_schema"])
        self.assertEqual([(1,)], self.sql("PRAGMA user_version", path=self.backup))

    def test_intermediate_versions_preserve_existing_classified_history(self):
        for start in (2, 3):
            with self.subTest(start=start):
                self.path.unlink(missing_ok=True)
                self.backup.unlink(missing_ok=True)
                self.state.save_policy(0, {"max_parallel": 2})
                self.state.upgrade_admission_storage()
                self.sql("INSERT INTO admission_usage VALUES('fixture','custom:fixture','worker',50,3)")
                if start == 3:
                    self.state.upgrade_bound_start_storage()
                    self.sql("INSERT INTO bound_start_receipts VALUES('fixture-attempt',1,'model','test',"
                             "'custom:fixture','worker',NULL,51)")
                self.assertEqual(start, self.run_cli("storage-preflight")["current_schema"])
                self.assertEqual(4, self.cutover(start=start)["current_schema"])
                self.assertEqual([(start,)], self.sql("PRAGMA user_version", path=self.backup))
                self.assertEqual([("fixture", "custom:fixture", "worker", 50, 3)],
                                 self.sql("SELECT * FROM admission_usage"))
                self.assertEqual([("fixture-attempt",)] if start == 3 else [],
                                 self.sql("SELECT attempt_id FROM bound_start_receipts"))

    def test_invalid_policy_refusal_does_not_include_stored_payload(self):
        self.state.save_policy(0, {"enabled": False, "max_parallel": 2})
        self.sql("UPDATE policy SET body = '{\"fixture-only-marker\":1}'")
        for call in (lambda: self.run_cli("storage-preflight"), self.cutover):
            with self.assertRaises(SystemExit) as exc:
                call()
            self.assertIn("Stored policy is invalid", str(exc.exception))
            self.assertNotIn("fixture-only-marker", str(exc.exception))
        self.assertFalse(self.backup.exists())


if __name__ == "__main__":
    unittest.main()
