"""Upgrade compatibility, administrative recovery, and structural schema refusal."""

from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from engine.policy import PolicyError, parse_policy
from engine.state import Conflict, Refused, State
from engine.workflow_store import WorkflowStore


HEAD_SCHEMA = """
BEGIN;
CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage (provider TEXT NOT NULL, model TEXT NOT NULL, at INTEGER NOT NULL,
    count INTEGER NOT NULL, PRIMARY KEY(provider, model, at));
CREATE INDEX IF NOT EXISTS usage_expiry ON usage(at);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL,
    kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, owner TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL);
PRAGMA user_version=1;
COMMIT;
"""


class UpgradeRecoveryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)
        self.path = self.directory / "profile" / "state.sqlite3"
        self.path.parent.mkdir()

    def _legacy_database(self, body, revision=3, schema=HEAD_SCHEMA):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript(schema)
            conn.execute("INSERT OR REPLACE INTO policy(id,rev,body) VALUES(1,?,?)", (revision, json.dumps(body)))
            conn.commit()

    def test_admission_storage_cutover_keeps_unclassified_rows_and_policy_repair(self):
        self._legacy_database({"enabled": True, "aliases": {
            "route": {"provider": "custom:kimi-coding", "model": "fixture", "request_limit": 1},
        }, "roles": {"scout": ["route"]}})
        rows = [("kimi", "fixture", 10_000, 2), ("KIMI", "fixture", 10_000, 1),
                ("custom:kimi-coding", "fixture", 10_000, 4)]
        state = State(self.path, clock=lambda: 10_000)
        original_run_id = WorkflowStore(state).begin("owner", "feature", "a" * 64)["id"]
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executemany("INSERT INTO usage VALUES(?,?,?,?)", rows)
            conn.execute("INSERT INTO events(id,at,kind,detail) VALUES(8,10000,'fixture','{}')")
            original_runs = conn.execute("SELECT * FROM runs").fetchall()
        self.assertEqual(3, state.policy_preflight()["revision"])
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(1, conn.execute("PRAGMA user_version").fetchone()[0])
        self.assertTrue(state.upgrade_admission_storage())
        self.assertFalse(state.upgrade_admission_storage())
        with self.assertRaisesRegex(Refused, "authoritative provider identity"):
            state.admit({"goal": "Refuse the unclassified route"})
        overview = state.overview()
        self.assertEqual([{"alias": "route", "used": None, "limit": 1}], overview["active"])
        self.assertEqual(original_run_id, overview["runs"][0]["id"])
        self.assertEqual(4, state.save_policy(3, {"enabled": False})[0])
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(2, conn.execute("PRAGMA user_version").fetchone()[0])
            self.assertCountEqual(rows, conn.execute("SELECT * FROM usage").fetchall())
            self.assertEqual([], conn.execute("SELECT * FROM admission_usage").fetchall())
            self.assertEqual([(8, "fixture")], conn.execute("SELECT id,kind FROM events WHERE id=8").fetchall())
            self.assertEqual(original_runs, conn.execute("SELECT * FROM runs").fetchall())

    def test_admission_storage_cutover_rolls_back_ddl_on_version_write_failure(self):
        self._legacy_database({"enabled": False})
        original_connect = sqlite3.connect

        def connect(*args, **kwargs):
            conn = original_connect(*args, **kwargs)

            def authorize(action, name, value, *_):
                if action == sqlite3.SQLITE_PRAGMA and name == "user_version" and value == "2":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorize)
            return conn

        state = State(self.path)
        with patch("engine.state.sqlite3.connect", side_effect=connect):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "not authorized"):
                state.upgrade_admission_storage()
        with closing(original_connect(self.path)) as conn:
            self.assertEqual(1, conn.execute("PRAGMA user_version").fetchone()[0])
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='admission_usage'").fetchone())
        self.assertEqual(3, state.get_policy()[0])

    def test_admission_storage_cutover_refuses_foreign_object(self):
        self._legacy_database({"enabled": False})
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE VIEW ADMISSION_USAGE AS SELECT * FROM usage")
        state = State(self.path)
        with self.assertRaisesRegex(Refused, "incompatible"):
            state.upgrade_admission_storage()
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(1, conn.execute("PRAGMA user_version").fetchone()[0])
            self.assertEqual(("view",), conn.execute("SELECT type FROM sqlite_master WHERE name='ADMISSION_USAGE'").fetchone())

    def test_concurrent_admission_storage_cutover_runs_once(self):
        self._legacy_database({"enabled": False})
        with ThreadPoolExecutor(max_workers=2) as workers:
            upgrades = [workers.submit(State(self.path).upgrade_admission_storage) for _ in range(2)]
            self.assertCountEqual([True, False], [result.result(timeout=5) for result in upgrades])
        self.assertEqual(3, State(self.path).get_policy()[0])

    def test_policy_preflight_does_not_initialize_missing_or_empty_state(self):
        absent = {"present": False, "revision": 0, "valid": True}
        missing = self.directory / "missing" / "state.sqlite3"
        self.assertEqual(absent, State(missing).policy_preflight())
        self.assertFalse(missing.parent.exists())
        self.path.touch()
        self.assertEqual(absent, State(self.path).policy_preflight())
        self.assertEqual(0, self.path.stat().st_size)
        self.assertEqual([self.path], list(self.path.parent.iterdir()))

    def test_policy_preflight_reads_committed_policy_while_writer_is_pending(self):
        self._legacy_database({"enabled": False}, revision=1)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE policy SET rev=2 WHERE id=1")
            self.assertEqual({"present": True, "revision": 1, "valid": True},
                             State(self.path).policy_preflight())

    def test_last_safe_revision_is_valid_but_cannot_advance(self):
        last = 2**53 - 1
        self._legacy_database({}, revision=last - 1)
        state = State(self.path)
        self.assertEqual(last, state.save_policy(last - 1, {"max_parallel": 3})[0])
        self.assertEqual({"present": True, "revision": last, "valid": True}, state.policy_preflight())
        self.assertEqual(last, state.save_policy(last, {"max_parallel": 3})[0])
        with self.assertRaisesRegex(Refused, "revision limit"):
            state.save_policy(last, {"max_parallel": 4})
        self._legacy_database({"max_parallel": 0}, revision=last)
        backup = self.directory / "backup.sqlite3"
        self.assertFalse(state.policy_preflight()["valid"])
        with self.assertRaisesRegex(Refused, "revision limit"):
            state.reset_policy(last, backup)
        self.assertFalse(backup.exists())

    def test_out_of_range_policy_revision_is_unreadable(self):
        for revision in (-1, 2**53):
            self._legacy_database({"enabled": True}, revision=revision)
            state = State(self.path)
            with self.subTest(revision=revision):
                self.assertIsNone(state.policy_preflight()["revision"])
                with self.assertRaisesRegex(Refused, "revision is invalid"):
                    state.get_policy()

    def test_v1_database_written_by_head_keeps_valid_namespaced_policy_readable(self):
        legacy_body = parse_policy({
            "enabled": True,
            "aliases": {
                "local": {"provider": "file:x", "model": "data:tag"},
                "named": {"provider": "custom:local", "model": "org/model:tag"},
                "word": {"provider": "p", "model": "org/task-model"},
            },
            "roles": {"scout": ["local", "named", "word"]},
        })
        self._legacy_database(legacy_body)
        state = State(self.path)
        revision, policy = state.get_policy()
        self.assertEqual(3, revision)
        self.assertEqual(legacy_body, policy)
        overview = state.overview()
        self.assertEqual(3, overview["revision"])
        self.assertEqual({"local", "named", "word"}, set(overview["policy"]["aliases"]))
        self.assertTrue(state.policy_preflight()["valid"])
        updated, saved = state.save_policy(3, {**legacy_body, "max_parallel": 2})
        self.assertEqual(4, updated)
        self.assertEqual(2, saved["max_parallel"])

    def test_duplicate_policy_fields_fail_preflight_and_recover_to_disabled_defaults(self):
        self._legacy_database({}, revision=3)
        state = State(self.path)
        raw = '{"enabled": false, "enabled": true}'
        with state.transaction(write=True) as conn:
            conn.execute("UPDATE policy SET body=? WHERE id=1", (raw,))
        self.assertFalse(state.policy_preflight()["valid"])
        with self.assertRaisesRegex(Refused, "Stored policy is invalid"):
            state.get_policy()
        backup = self.directory / "duplicate-policy.sqlite3"
        revision, policy = state.reset_policy(3, backup)
        self.assertEqual(4, revision)
        self.assertFalse(policy["enabled"])
        with closing(sqlite3.connect(backup)) as conn:
            self.assertEqual(raw, conn.execute("SELECT body FROM policy WHERE id=1").fetchone()[0])

    def test_reset_rejects_reserved_database_paths_without_changing_policy(self):
        original = {"max_parallel": 0}
        state = State(self.path)
        names = [self.path.name, *(self.path.name + suffix for suffix in ("-journal", "-wal", "-shm"))]
        for name in names:
            with self.subTest(backup=name):
                self._legacy_database(original, revision=7)
                backup = self.path.parent / name
                if backup != self.path:
                    self.assertFalse(backup.exists())
                with self.assertRaisesRegex(Refused, "Backup path must differ"):
                    state.reset_policy(7, backup)
                if backup != self.path:
                    self.assertFalse(backup.exists())
                with closing(sqlite3.connect(self.path)) as conn:
                    self.assertEqual((7, json.dumps(original)), conn.execute(
                        "SELECT rev, body FROM policy WHERE id=1").fetchone())

        self._legacy_database(original, revision=7)
        backup = self.directory / "before-reset.sqlite3"
        self.assertEqual((8, parse_policy({})), state.reset_policy(7, backup))
        self.assertEqual((8, parse_policy({})), state.get_policy())
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual((7, json.dumps(original)), conn.execute(
                "SELECT rev, body FROM policy WHERE id=1").fetchone())

    def test_invalid_utf8_policy_text_preserves_revision_and_backup_bytes(self):
        self._legacy_database({}, revision=7)
        corrupt = b'{"label":"\xff"}'
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("UPDATE policy SET body=CAST(? AS TEXT) WHERE id=1", (corrupt,))
            conn.commit()

        state = State(self.path)
        self.assertEqual({"present": True, "revision": 7, "valid": False,
                          "error": "Stored policy is invalid or unsupported."}, state.policy_preflight())
        with self.assertRaisesRegex(Refused, "Stored policy is invalid or unsupported"):
            state.get_policy()

        backup = self.directory / "before-reset.sqlite3"
        self.assertEqual((8, parse_policy({})), state.reset_policy(7, backup))
        self.assertEqual((8, parse_policy({})), state.get_policy())
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual((7, "text", corrupt), conn.execute(
                "SELECT rev, typeof(body), CAST(body AS BLOB) FROM policy WHERE id=1").fetchone())

    @unittest.skipUnless(os.name == "nt", "Win32 DACLs")
    def test_reset_creates_owner_only_backup_before_copying(self):
        import ctypes as c
        from ctypes import wintypes as w

        advapi = c.WinDLL("advapi32", use_last_error=True)
        kernel = c.WinDLL("kernel32", use_last_error=True)
        ptr = c.c_void_p

        def bind(dll, name, result, *args):
            fn = getattr(dll, name)
            fn.restype, fn.argtypes = result, args
            return fn

        def checked(ok):
            if not ok:
                raise c.WinError(c.get_last_error())

        from_sddl = bind(advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                         w.BOOL, w.LPCWSTR, w.DWORD, c.POINTER(ptr), c.POINTER(w.DWORD))
        to_sddl = bind(advapi, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                       w.BOOL, ptr, w.DWORD, w.DWORD, c.POINTER(ptr), c.POINTER(w.DWORD))
        set_security = bind(advapi, "SetFileSecurityW", w.BOOL, w.LPCWSTR, w.DWORD, ptr)
        get_security = bind(advapi, "GetFileSecurityW", w.BOOL, w.LPCWSTR, w.DWORD,
                            ptr, w.DWORD, c.POINTER(w.DWORD))
        free = bind(kernel, "LocalFree", ptr, ptr)
        dacl_info = 0x4
        owner_and_dacl_info = 0x1 | dacl_info

        def file_sddl(path):
            needed = w.DWORD()
            get_security(str(path), owner_and_dacl_info, None, 0, c.byref(needed))
            self.assertEqual(122, c.get_last_error())  # ERROR_INSUFFICIENT_BUFFER
            sd = c.create_string_buffer(needed.value)
            checked(get_security(str(path), owner_and_dacl_info, sd, len(sd), c.byref(needed)))
            text = ptr()
            checked(to_sddl(sd, 1, owner_and_dacl_info, c.byref(text), None))
            try:
                return c.wstring_at(text)
            finally:
                free(text)

        folder = self.directory / "backup-dir"
        folder.mkdir()
        sd = ptr()
        # Only the throwaway fixture directory grants inheritable Everyone read.
        checked(from_sddl("D:P(A;OICI;FA;;;OW)(A;OICI;FR;;;WD)", 1, c.byref(sd), None))
        try:
            checked(set_security(str(folder), 0x80000000 | dacl_info, sd))
        finally:
            free(sd)
        inherited = folder / "ordinary-file"
        inherited.touch()
        self.assertIn(";;;WD)", file_sddl(inherited))

        self._legacy_database({"max_parallel": 0}, revision=7)
        state = State(self.path)
        backup = folder / "récovery.sqlite3"
        connect = state._connect_read_only
        before_copy = []

        def connect_after_reservation():
            self.assertFalse(backup.exists())
            for stage in folder.glob(".policy-backup-*/backup.sqlite3"):
                with stage.open("r+b") as empty:
                    self.assertEqual(b"", empty.read())
                before_copy.append(file_sddl(stage))
            return connect()

        with patch.object(state, "_connect_read_only", connect_after_reservation):
            self.assertEqual(8, state.reset_policy(7, backup)[0])
        self.assertEqual(2, len(before_copy))  # Validation snapshot and backup reader.
        # Exactly one non-inherited allow ACE, full file access for the owner.
        self.assertRegex(before_copy[0], r"^O:([^:]+)D:P(?:AI|AR)*\(A;;FA;;;\1\)$")
        self.assertEqual(before_copy[0], file_sddl(backup))

    @unittest.skipUnless(os.name == "nt", "Win32 volume capabilities")
    def test_reset_checks_directory_and_file_capabilities_before_opening_sqlite(self):
        import ctypes as c
        from ctypes import wintypes as w

        self._legacy_database({"max_parallel": 0}, revision=7)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(("wal",), conn.execute("PRAGMA journal_mode=WAL").fetchone())
        self.assertEqual({self.path}, set(self.path.parent.iterdir()))
        state = State(self.path)
        before = self.path.read_bytes()
        backup = self.directory / "unverified.sqlite3"
        win_dll = c.WinDLL
        for failure in ("remote", "non-ntfs", "directory-query", "directory-acl", "file-query", "file-acl"):
            with self.subTest(failure=failure):
                kernel = win_dll("kernel32", use_last_error=True)
                volume = kernel.GetVolumeInformationByHandleW
                dword_p = c.POINTER(w.DWORD)
                volume.argtypes = (w.HANDLE, w.LPWSTR, w.DWORD, dword_p, dword_p, dword_p, w.LPWSTR, w.DWORD)
                volume.restype = w.BOOL
                file_failure = failure.startswith("file-")

                def volume_fixture(*args):
                    if (args[6] is None) != file_failure:
                        return volume(*args)
                    self.assertFalse(backup.exists())
                    staged = list(self.directory.glob(".policy-backup-*/backup.sqlite3"))
                    self.assertEqual([0] if file_failure else [], [p.stat().st_size for p in staged])
                    if failure.endswith("query"):
                        c.set_last_error(5)  # ERROR_ACCESS_DENIED
                        return 0
                    if failure == "non-ntfs":
                        args[6].value = "ReFS"
                        c.cast(args[5], dword_p)[0] = 0x8
                    else:
                        if args[6] is not None:
                            args[6].value = "NTFS"
                        c.cast(args[5], dword_p)[0] = 0
                    return 1

                if failure == "remote":
                    kernel.GetFinalPathNameByHandleW = lambda *_: 0
                else:
                    kernel.GetVolumeInformationByHandleW = volume_fixture
                with (patch.object(c, "WinDLL", side_effect=lambda name, **kw: (
                        kernel if name == "kernel32" else win_dll(name, **kw))),
                      patch("sqlite3.connect", side_effect=AssertionError("opened SQLite")),
                      patch.object(state, "transaction", side_effect=AssertionError("entered live transaction"))):
                    message = "create the policy backup" if file_failure else "verify the Windows backup directory"
                    with self.assertRaisesRegex(Refused, message):
                        state.reset_policy(7, backup)
                self.assertEqual({self.path.parent}, set(self.directory.iterdir()))
                self.assertEqual({self.path}, set(self.path.parent.iterdir()))
                self.assertEqual(before, self.path.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Win32 handle conversion")
    def test_reset_removes_empty_reservation_if_win32_handle_conversion_fails(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        state = State(self.path)
        backup = self.directory / "unused.sqlite3"
        with patch("msvcrt.open_osfhandle", side_effect=OSError("fixture: fd allocation failed")):
            with self.assertRaisesRegex(Refused, "Could not create the policy backup"):
                state.reset_policy(7, backup)
        self.assertFalse(backup.exists())
        self.assertEqual(7, state.policy_preflight()["revision"])

    @unittest.skipUnless(os.name == "nt", "Win32 path aliases")
    def test_reset_rejects_win32_sidecar_aliases(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        state = State(self.path)
        for name in ("STATE.SQLITE3-JOURNAL", "state.sqlite3-wal.", "state.sqlite3-shm ",
                     "state.sqlite3-journal::$DATA"):
            with self.subTest(backup=name), self.assertRaisesRegex(Refused, "Backup path"):
                state.reset_policy(7, self.path.parent / name)
        self.assertEqual([self.path], list(self.path.parent.iterdir()))
        self.assertEqual(7, state.policy_preflight()["revision"])

    @unittest.skipUnless(os.name == "nt", "Win32 path namespaces")
    def test_reset_refuses_nonordinary_windows_paths_before_opening_state(self):
        ordinary = self.directory / "new-backup.sqlite3"
        for prefix in ("\\\\?\\", "\\\\.\\", "//?/"):
            for database, backup in ((self.path, prefix + str(ordinary)), (prefix + str(self.path), ordinary)):
                state = State(database)
                with self.subTest(database=database, backup=backup), patch.object(state, "_read_policy_row") as read:
                    with self.assertRaisesRegex(Refused, "path is invalid"):
                        state.reset_policy(7, backup)
                    read.assert_not_called()

        for database, backup in ((self.path, self.directory / "parent " / ordinary.name),
                                 (self.directory / "parent." / self.path.name, ordinary)):
            state = State(database)
            with self.subTest(database=database, backup=backup), patch.object(state, "_read_policy_row") as read:
                with self.assertRaisesRegex(Refused, "path is invalid"):
                    state.reset_policy(7, backup)
                read.assert_not_called()
        self.assertEqual([], list(self.path.parent.iterdir()))

    def test_policy_readback_accepts_text_from_utf16_database(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA encoding='UTF-16le'")
            conn.executescript(HEAD_SCHEMA)
            conn.execute("INSERT INTO policy(id, rev, body) VALUES(1, 7, '{\"max_parallel\":3}')")
            conn.commit()
            self.assertEqual(("UTF-16le",), conn.execute("PRAGMA encoding").fetchone())
        state = State(self.path)
        self.assertEqual({"present": True, "revision": 7, "valid": True}, state.policy_preflight())
        self.assertEqual((7, parse_policy({"max_parallel": 3})), state.get_policy())

    def test_legacy_credential_shaped_policy_has_preflight_backup_and_reset_path(self):
        insecure = {
            "enabled": True,
            "aliases": {
                "leaked": {"provider": "p", "model": "org/ghp_" + "a" * 24},
            },
            "roles": {"scout": ["leaked"]},
        }
        self._legacy_database(insecure, revision=7)
        state = State(self.path)
        with self.assertRaises(PolicyError):
            state.get_policy()
        with self.assertRaises(ValueError):
            state.overview()
        preflight = state.policy_preflight()
        self.assertEqual({"present": True, "revision": 7, "valid": False,
                          "error": "Stored policy is invalid or unsupported."}, preflight)
        self.assertNotIn("ghp_", json.dumps(preflight))

        backup = self.directory / "before-reset.sqlite3"
        with self.assertRaises(Conflict):
            state.reset_policy(6, backup)
        with self.assertRaises(Refused):
            state.reset_policy(7, str(self.path))
        with self.assertRaises(Refused):
            state.reset_policy(7, self.directory / "missing" / "backup.sqlite3")
        self.assertFalse(backup.exists())

        revision, policy = state.reset_policy(7, backup)
        self.assertEqual(8, revision)
        self.assertEqual(parse_policy({}), policy)
        self.assertTrue(backup.is_file())
        with closing(sqlite3.connect(backup)) as conn:
            raw = conn.execute("SELECT body FROM policy WHERE id=1").fetchone()[0]
            self.assertIn("ghp_", raw)
        live_rev, live_policy = state.get_policy()
        self.assertEqual(8, live_rev)
        self.assertEqual(parse_policy({}), live_policy)
        overview = state.overview()
        self.assertEqual(8, overview["revision"])
        self.assertEqual([], overview["runs"])
        self.assertEqual("policy_reset", overview["events"][0]["kind"])
        self.assertEqual({"revision": 8}, overview["events"][0]["detail"])
        self.assertTrue(state.policy_preflight()["valid"])

        with self.assertRaises(Refused):
            state.reset_policy(8, self.directory / "second.sqlite3")
        with self.assertRaises(ValueError):
            state.reset_policy(7, backup)
        self.assertEqual(8, state.get_policy()[0])

    def test_reset_times_out_on_backup_lock_without_replacing_policy(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        before = self.path.read_bytes()
        state = State(self.path)
        backup = self.directory / "before-reset.sqlite3"
        connect = state._connect_read_only
        acquired, release = Event(), Event()

        def hold_exclusive_lock():
            with closing(sqlite3.connect(self.path, isolation_level=None)) as writer:
                writer.execute("BEGIN EXCLUSIVE")
                acquired.set()
                release.wait(2)  # Fixture watchdog: the unbounded implementation must still exit.

        with ThreadPoolExecutor(max_workers=1) as pool:
            lock = None
            opens = 0

            def connect_after_preflight():
                nonlocal opens, lock
                opens += 1
                if opens == 2:
                    lock = pool.submit(hold_exclusive_lock)
                    self.assertTrue(acquired.wait(2), "failed to obtain fixture lock")
                return connect()

            try:
                with patch.object(state, "_connect_read_only", connect_after_preflight), patch(
                    "engine.state._BACKUP_LOCK_TIMEOUT", 0.05
                ):
                    with self.assertRaisesRegex(Refused, "state database is busy"):
                        state.reset_policy(7, backup)
            finally:
                release.set()
                if lock is not None:
                    lock.result(timeout=3)

        self.assertFalse(backup.exists())
        self.assertEqual(before, self.path.read_bytes())

    def test_reset_refuses_schema_with_a_trigger_on_an_owned_table(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("CREATE TRIGGER fixture AFTER UPDATE ON policy BEGIN SELECT 1; END")
            conn.commit()
        before = self.path.read_bytes()
        backup = self.directory / "before-reset.sqlite3"
        with self.assertRaisesRegex(Refused, "schema is incompatible"):
            State(self.path).reset_policy(7, backup)
        self.assertFalse(backup.exists())
        self.assertEqual(before, self.path.read_bytes())

    def test_reset_requires_readback_before_reporting_success_or_recording_event(self):
        from contextlib import contextmanager

        self._legacy_database({"max_parallel": 0}, revision=7)
        state = State(self.path)
        before = self.path.read_bytes()
        transaction = state.transaction
        backup = self.directory / "before-reset.sqlite3"

        def ignore_policy_writes(action, table, *_):
            return sqlite3.SQLITE_IGNORE if action == sqlite3.SQLITE_UPDATE and table == "policy" else sqlite3.SQLITE_OK

        @contextmanager
        def simulated_no_op_write(*, write=False):
            with transaction(write=write) as conn:
                conn.set_authorizer(ignore_policy_writes)
                yield conn

        with patch.object(state, "transaction", simulated_no_op_write):
            with self.assertRaisesRegex(Refused, "Policy reset could not be verified"):
                state.reset_policy(7, backup)
        self.assertEqual(before, self.path.read_bytes())
        self.assertTrue(backup.is_file())
        self.assertEqual(7, State(backup).policy_preflight()["revision"])

    def test_reset_keeps_completed_backup_if_transaction_reports_failure_after_commit(self):
        from contextlib import contextmanager
        from unittest.mock import patch

        old_policy = {"max_parallel": 0}
        self._legacy_database(old_policy, revision=7)
        state = State(self.path)
        backup = self.directory / "before-reset.sqlite3"
        transaction = state.transaction

        @contextmanager
        def report_cleanup_failure(*, write=False):
            with transaction(write=write) as conn:
                yield conn
            raise OSError("fixture: failure reported after commit")

        with patch.object(state, "transaction", report_cleanup_failure):
            with self.assertRaisesRegex(OSError, "failure reported after commit"):
                state.reset_policy(7, backup)
        self.assertEqual((8, parse_policy({})), state.get_policy())
        self.assertTrue(backup.is_file())
        self.assertFalse(State(backup).policy_preflight()["valid"])
        self.assertEqual(7, State(backup).policy_preflight()["revision"])

    def test_reset_does_not_remove_a_backup_path_claimed_by_another_writer(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        backup = self.directory / "claimed.sqlite3"

        publish_name = "rename" if os.name == "nt" else "link"
        publish = getattr(os, publish_name)

        def raced_publish(staged, final):
            self.assertEqual(backup, final)
            self.assertFalse(final.exists())
            final.write_bytes(b"another writer's file")
            return publish(staged, final)

        with patch.object(os, publish_name, side_effect=raced_publish):
            with self.assertRaisesRegex(Refused, "Backup path already exists"):
                State(self.path).reset_policy(7, backup)
        self.assertEqual(b"another writer's file", backup.read_bytes())
        self.assertEqual(7, State(self.path).policy_preflight()["revision"])

    def test_reset_keeps_published_backup_but_does_not_reset_on_staging_cleanup_failure(self):
        old_policy = {"max_parallel": 0}
        self._legacy_database(old_policy, revision=7)
        before = self.path.read_bytes()
        backup = self.directory / "before-reset.sqlite3"

        with patch("engine.state.rmtree", side_effect=OSError("fixture: cleanup failed")):
            with self.assertRaisesRegex(Refused, "published, but staging cleanup failed; policy was not reset"):
                State(self.path).reset_policy(7, backup)
        self.assertEqual(before, self.path.read_bytes())
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual((7, json.dumps(old_policy)), conn.execute("SELECT rev, body FROM policy").fetchone())

    def test_reset_refuses_a_backup_that_cannot_be_flushed_before_publication(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        before = self.path.read_bytes()
        backup = self.directory / "before-reset.sqlite3"

        def fail_data_flush(fd):
            self.assertTrue(stat.S_ISREG(os.fstat(fd).st_mode))
            self.assertFalse(backup.exists())
            raise OSError("fixture: backup data flush failed")

        with patch.object(os, "fsync", side_effect=fail_data_flush):
            with self.assertRaisesRegex(Refused, "Could not flush the policy backup"):
                State(self.path).reset_policy(7, backup)
        self.assertEqual({self.path.parent}, set(self.directory.iterdir()))
        self.assertEqual(before, self.path.read_bytes())

    def test_reset_retains_published_backup_but_refuses_if_name_cannot_be_flushed(self):
        old_policy = {"max_parallel": 0}
        self._legacy_database(old_policy, revision=7)
        before = self.path.read_bytes()
        destination = self.directory / "backups"
        destination.mkdir()
        backup = destination / "before-reset.sqlite3"

        def check_publication():
            self.assertTrue(backup.is_file())
            self.assertEqual(before, self.path.read_bytes())

        if os.name == "nt":
            import ctypes as c
            from unittest.mock import Mock

            def fail_directory_flush(_handle):
                check_publication()
                c.set_last_error(5)  # ERROR_ACCESS_DENIED
                return 0

            kernel = c.WinDLL("kernel32", use_last_error=True)
            kernel.FlushFileBuffers = Mock(side_effect=fail_directory_flush)
            original_dll = c.WinDLL

            def load_dll(name, **kwargs):
                return kernel if name == "kernel32" else original_dll(name, **kwargs)

            failure = patch.object(c, "WinDLL", side_effect=load_dll)
        else:
            sync = os.fsync

            def fail_directory_flush(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    self.assertTrue(os.path.samestat(os.fstat(fd), destination.stat()))
                    check_publication()
                    raise OSError("fixture: backup directory flush failed")
                sync(fd)

            failure = patch.object(os, "fsync", side_effect=fail_directory_flush)

        state = State(self.path)
        with failure, patch.object(state, "transaction", side_effect=AssertionError("entered live transaction")):
            with self.assertRaisesRegex(Refused, "Could not persist the policy backup name"):
                state.reset_policy(7, backup)
        self.assertEqual({backup}, set(destination.iterdir()))
        self.assertEqual(before, self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual((0,), conn.execute("SELECT count(*) FROM events").fetchone())
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual((7, json.dumps(old_policy)), conn.execute("SELECT rev, body FROM policy").fetchone())

    def test_reset_refuses_destination_sidecars_appearing_during_staged_backup(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        before = self.path.read_bytes()
        state = State(self.path)
        connect = sqlite3.connect
        backup = self.directory / "before-reset.sqlite3"
        for suffix in ("-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                sidecar = backup.with_name(backup.name + suffix)

                def connect_with_new_sidecar(database, *args, **kwargs):
                    if isinstance(database, Path):
                        self.assertFalse(backup.exists())
                        self.assertEqual(self.directory, database.parent.parent)
                        self.assertEqual(b"", database.read_bytes())
                        sidecar.write_bytes(b"placeholder")
                    return connect(database, *args, **kwargs)

                try:
                    with patch("sqlite3.connect", side_effect=connect_with_new_sidecar):
                        with self.assertRaisesRegex(Refused, "Backup SQLite sidecar already exists"):
                            state.reset_policy(7, backup)
                    self.assertEqual({self.path.parent, sidecar}, set(self.directory.iterdir()))
                    self.assertEqual(b"placeholder", sidecar.read_bytes())
                    self.assertEqual(before, self.path.read_bytes())
                finally:
                    sidecar.unlink(missing_ok=True)

    def test_reset_refuses_existing_or_dangling_destination_sidecars_before_copying(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        before = self.path.read_bytes()
        state = State(self.path)
        backup = self.directory / "before-reset.sqlite3"
        for suffix in ("-journal", "-wal", "-shm"):
            for dangling in (False, True):
                with self.subTest(suffix=suffix, dangling=dangling):
                    sidecar = backup.with_name(backup.name + suffix)
                    missing = self.directory / "missing-target"
                    if dangling:
                        try:
                            sidecar.symlink_to(missing)
                        except OSError as error:
                            if os.name == "nt" and error.winerror == 1314:
                                self.skipTest("Windows symlink creation requires Developer Mode or privilege")
                            raise
                    else:
                        sidecar.write_bytes(b"placeholder")
                    try:
                        with patch("sqlite3.connect", wraps=sqlite3.connect) as sql:
                            with self.assertRaisesRegex(Refused, "Backup SQLite sidecar already exists"):
                                state.reset_policy(7, backup)
                        sql.assert_not_called()
                        self.assertEqual({self.path.parent, sidecar}, set(self.directory.iterdir()))
                        if dangling:
                            link_target = sidecar.readlink()
                            if os.name == "nt" and str(link_target).startswith("\\\\?\\"):
                                link_target = Path(str(link_target)[4:])
                            self.assertEqual(missing.resolve(strict=False), link_target.resolve(strict=False))
                            self.assertFalse(missing.exists())
                        else:
                            self.assertEqual(b"placeholder", sidecar.read_bytes())
                        self.assertEqual(before, self.path.read_bytes())
                    finally:
                        sidecar.unlink()

    def test_reset_publishes_standalone_backup_of_committed_wal_data(self):
        old_policy = {"max_parallel": 0}
        self._legacy_database({}, revision=6)
        destination = self.directory / "backups"
        destination.mkdir()
        backup = destination / "before-reset.sqlite3"
        with closing(sqlite3.connect(self.path)) as writer:
            self.assertEqual("wal", writer.execute("PRAGMA journal_mode=WAL").fetchone()[0])
            writer.execute("UPDATE policy SET rev=7, body=? WHERE id=1", (json.dumps(old_policy),))
            writer.commit()
            self.assertTrue(self.path.with_name(self.path.name + "-wal").is_file())
            self.assertEqual(8, State(self.path).reset_policy(7, backup)[0])
        self.assertEqual({self.path.parent, destination}, set(self.directory.iterdir()))
        if os.name != "nt":
            self.assertEqual(0o600, backup.stat().st_mode & 0o777)
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as conn:
            self.assertEqual(("ok",), conn.execute("PRAGMA integrity_check").fetchone())
            self.assertEqual((7, json.dumps(old_policy)), conn.execute("SELECT rev, body FROM policy").fetchone())
        self.assertEqual({backup}, set(destination.iterdir()))

    def test_reset_refuses_backup_in_the_live_database_directory(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        original = self.path.read_bytes()
        state = State(self.path)
        backup = self.path.with_name("otherwise-unused.sqlite3")
        with patch.object(state, "_publish_policy_backup", side_effect=AssertionError("started publication")):
            with self.assertRaisesRegex(Refused, "separate directory"):
                state.reset_policy(7, backup)
        self.assertEqual({self.path}, set(self.path.parent.iterdir()))
        self.assertEqual(original, self.path.read_bytes())

    @unittest.skipIf(os.name == "nt", "exercise POSIX paths on a case-insensitive filesystem")
    def test_reset_refuses_a_case_equivalent_absent_live_sidecar(self):
        root = os.environ.get("ORCHESTRA_CASE_INSENSITIVE_TEST_ROOT")
        with tempfile.TemporaryDirectory(dir=root) as work:
            original = Path(work) / "State"
            original.mkdir()
            alternate = Path(work) / "STATE"
            if not alternate.exists():
                if root is not None:
                    self.fail("ORCHESTRA_CASE_INSENSITIVE_TEST_ROOT must be case-insensitive")
                self.skipTest("requires a case-insensitive POSIX test directory")
            self.assertTrue(original.samefile(alternate))
            self.path = original / "state.sqlite3"
            backup = alternate / "STATE.SQLITE3-JOURNAL"
            self._legacy_database({"max_parallel": 0}, revision=7)
            before = self.path.read_bytes()
            state = State(self.path)
            with (patch.object(state, "_publish_policy_backup", side_effect=AssertionError("started publication")),
                  patch.object(state, "transaction", side_effect=AssertionError("entered live transaction"))):
                with self.assertRaisesRegex(Refused, "separate directory"):
                    state.reset_policy(7, backup)
            self.assertEqual({self.path}, set(original.iterdir()))
            self.assertEqual(before, self.path.read_bytes())

    def test_reset_refuses_cross_mount_view_of_live_directory(self):
        alternate_root = os.environ.get("ORCHESTRA_MOUNT_ALIAS_TEST_ROOT")
        if alternate_root is None:
            self.skipTest("requires an independent mount of the case-insensitive test root")
        root = os.environ["ORCHESTRA_CASE_INSENSITIVE_TEST_ROOT"]
        with tempfile.TemporaryDirectory(dir=root) as work:
            original = Path(work)
            alternate = Path(alternate_root) / original.name
            self.assertNotEqual(original.stat().st_dev, alternate.stat().st_dev)
            self.path = original / "state.sqlite3"
            self._legacy_database({"max_parallel": 0}, revision=7)
            with closing(sqlite3.connect(self.path)) as conn:
                self.assertEqual(("wal",), conn.execute("PRAGMA journal_mode=WAL").fetchone())
            self.assertEqual({self.path}, set(original.iterdir()), "WAL database must start without sidecars")
            before = self.path.read_bytes()
            self.assertEqual(before, (alternate / self.path.name).read_bytes())
            state = State(self.path)
            with (patch("sqlite3.connect", side_effect=AssertionError("opened SQLite")),
                  patch.object(state, "_publish_policy_backup", side_effect=AssertionError("started publication")),
                  patch.object(state, "transaction", side_effect=AssertionError("entered live transaction"))):
                with self.assertRaisesRegex(Refused, "same filesystem"):
                    state.reset_policy(7, alternate / "STATE.SQLITE3-JOURNAL")
            self.assertEqual({self.path}, set(original.iterdir()))
            self.assertEqual(before, self.path.read_bytes())

    def test_reset_refuses_an_existing_backup_without_overwriting_it(self):
        self._legacy_database({"max_parallel": 0}, revision=7)
        backup = self.directory / "existing.sqlite3"
        backup.write_bytes(b"existing backup")
        state = State(self.path)
        with self.assertRaisesRegex(Refused, "Backup path already exists"):
            state.reset_policy(7, backup)
        self.assertEqual(b"existing backup", backup.read_bytes())
        self.assertEqual(7, state.policy_preflight()["revision"])

    def test_structurally_incompatible_v1_schema_is_refused_without_mutation(self):
        incomplete = HEAD_SCHEMA.replace(", PRIMARY KEY(provider, model, at)", "")
        self.assertNotEqual(HEAD_SCHEMA, incomplete)
        self._legacy_database({}, revision=1, schema=incomplete)
        before = self._schema_rows()
        state = State(self.path)
        for operation in (state.get_policy, state.overview, state.policy_preflight):
            with self.subTest(operation=operation.__name__):
                with self.assertRaisesRegex(Refused, "schema is incompatible"):
                    operation()
        self.assertEqual(before, self._schema_rows())
        with self.assertRaisesRegex(Refused, "schema is incompatible"):
            state.save_policy(0, {})
        self.assertEqual(before, self._schema_rows())

        for mutation in (
            "CREATE TABLE policy (id INTEGER, rev INTEGER NOT NULL, body TEXT NOT NULL)",
            "CREATE TABLE policy (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, body TEXT NOT NULL)",
        ):
            bad = self.directory / f"bad-{abs(hash(mutation))}.sqlite3"
            with closing(sqlite3.connect(bad)) as conn:
                conn.executescript(incomplete)
                conn.execute("DROP TABLE policy")
                conn.execute(mutation)
                conn.commit()
            with self.subTest(mutation=mutation), self.assertRaisesRegex(Refused, "schema is incompatible"):
                State(bad).get_policy()

    def _schema_rows(self):
        with closing(sqlite3.connect(self.path)) as conn:
            return list(conn.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name"))


if __name__ == "__main__":
    unittest.main()
