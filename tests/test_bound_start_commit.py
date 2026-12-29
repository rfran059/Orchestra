"""The v3 store records the exact bound start once, without starting a child."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import multiprocessing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from engine.state import Conflict, Refused, State


TASK = {"goal": "fixture"}
SELECTOR = "custom:alpha"
BINDING = (SELECTOR, "Exact", "chat_completions")
ATTEMPT = "1" * 32


def identify(selector):
    if selector == SELECTOR:
        return {"status": "named", "selector": selector}
    return None


def contend_for_bound_start(path, attempt_id, proposals_ready, results):
    store = State(path, clock=lambda: 100_000)
    proposal = store.propose_bound_start(TASK, identify=identify, require_cutover=True)
    proposals_ready.wait(timeout=60)
    try:
        receipt = store.commit_bound_start(proposal, attempt_id, BINDING)
        results.put((attempt_id, "admitted" if receipt.newly_recorded else "replayed"))
    except Refused as exc:
        results.put((attempt_id, str(exc)))


def rename_alias_after_staging(path, revision, policy, staged, renaming):
    store = State(path, clock=lambda: 100_000)
    transaction = store.transaction

    def announce_rename(*, write):
        if not staged.wait(10):
            raise TimeoutError("bound start did not stage its audit event")
        renaming.set()  # At transaction entry, before BEGIN IMMEDIATE.
        return transaction(write=write)

    with patch.object(store, "transaction", announce_rename):
        store.save_policy(revision, policy, identify=identify)


class BoundStartCommitTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.sqlite3"
        self.state = State(self.path, clock=lambda: 100_000)
        self.state.upgrade_admission_storage()
        self.revision, self.policy = self.state.save_policy(0, {
            "enabled": True,
            "roles": {"scout": ["primary"]},
            "aliases": {"primary": {"provider": SELECTOR, "model": "Exact", "request_limit": 1}},
        }, identify=identify)

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as conn:
            return conn.execute(sql).fetchall()

    def used(self):
        return self.state.overview(identify=identify)["active"][0]["used"]

    def propose(self):
        return self.state.propose_bound_start(TASK, identify=identify)

    def test_cutover_preserves_v2_usage_and_blocks_prebind_debit(self):
        self.state.admit(TASK, identify=identify)
        before = self.state.overview(identify=identify)
        self.assertTrue(self.state.upgrade_bound_start_storage())
        self.assertFalse(self.state.upgrade_bound_start_storage())
        self.assertFalse(self.state.upgrade_admission_storage())
        self.assertEqual([(3,)], self.rows("PRAGMA user_version"))
        self.assertEqual(before, self.state.overview(identify=identify))
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))
        with self.assertRaisesRegex(Refused, "bound-start"):
            self.state.admit(TASK, identify=identify)
        self.assertEqual(before, self.state.overview(identify=identify))

    def test_reserving_alias_for_judging_refuses_pending_and_new_worker_starts(self):
        self.state.upgrade_bound_start_storage()
        proposed = self.propose()
        entry = {**self.policy["aliases"]["primary"], "judge_only": True}
        self.state.save_policy(self.revision, {**self.policy, "aliases": {"primary": entry}}, identify=identify)
        with self.assertRaises((Refused, Conflict)):
            self.state.commit_bound_start(proposed, ATTEMPT, BINDING)
        with self.assertRaisesRegex(Refused, "judge_only"):
            self.propose()
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))
        self.assertEqual([], self.rows("SELECT * FROM admission_usage"))

    def test_receipt_requires_explicit_cutover(self):
        with self.assertRaisesRegex(Refused, "cutover"):
            self.state.commit_bound_start(self.propose(), ATTEMPT, BINDING)
        self.assertEqual([(2,)], self.rows("PRAGMA user_version"))
        self.assertEqual(0, self.used())

    def test_atomic_debit_and_reopen_replay(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        first = self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
        self.assertTrue(first.newly_recorded)
        restarted = State(self.path, clock=lambda: 100_010)
        replay = restarted.commit_bound_start(proposal, ATTEMPT, BINDING)
        self.assertFalse(replay.newly_recorded)
        self.assertEqual((ATTEMPT, 100_000), (replay.attempt_id, replay.at))
        self.assertEqual(first.at, replay.at)
        self.assertEqual(1, self.used())
        self.assertEqual([(1,)], self.rows("SELECT COUNT(*) FROM bound_start_receipts"))
        self.assertEqual([(1,)], self.rows("SELECT COUNT(*) FROM events WHERE kind='route_admitted'"))

    def test_lost_reply_recovery_can_only_read_an_existing_receipt(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        snapshot = self.backup_path()
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(snapshot)) as copy:
            source.backup(copy)

        self.state.commit_bound_start(proposal, ATTEMPT, BINDING)  # treat the reply as lost
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        restarted = State(self.path)
        recovered = restarted.read_bound_start_receipt(proposal, ATTEMPT, BINDING)
        self.assertEqual((ATTEMPT, 100_000, False), (recovered.attempt_id, recovered.at, recovered.newly_recorded))
        self.assertEqual([(1,)], self.rows("SELECT COUNT(*) FROM events WHERE kind='route_admitted'"))
        self.assertEqual(1, self.used())

        restored = State(snapshot, clock=lambda: 100_000)
        before = restored.overview(identify=identify)
        self.assertIsNone(restored.read_bound_start_receipt(proposal, ATTEMPT, BINDING))
        self.assertEqual(before, restored.overview(identify=identify))
        with closing(sqlite3.connect(snapshot)) as copy:
            self.assertEqual((0,), copy.execute("SELECT COUNT(*) FROM bound_start_receipts").fetchone())

    def test_receipt_lookup_refuses_wrong_binding_or_reused_id(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
        with self.assertRaisesRegex(Refused, "binding"):
            self.state.read_bound_start_receipt(proposal, ATTEMPT, (SELECTOR, "exact", "chat_completions"))
        entry = {**self.policy["aliases"]["primary"], "model": "Other"}
        self.state.save_policy(self.revision, {**self.policy, "aliases": {"primary": entry}}, identify=identify)
        with self.assertRaisesRegex(Refused, "attempt ID"):
            self.state.read_bound_start_receipt(self.propose(), ATTEMPT, (SELECTOR, "Other", "chat_completions"))

    def test_receipt_lookup_never_initializes_or_upgrades_storage(self):
        proposal = self.propose()
        with self.assertRaisesRegex(Refused, "cutover"):
            self.state.read_bound_start_receipt(proposal, ATTEMPT, BINDING)
        self.assertEqual([(2,)], self.rows("PRAGMA user_version"))
        missing = self.path.with_name("missing.sqlite3")
        with self.assertRaisesRegex(Refused, "cutover"):
            State(missing).read_bound_start_receipt(proposal, ATTEMPT, BINDING)
        self.assertFalse(missing.exists())

    def test_save_winning_writer_lock_invalidates_a_waiting_commit(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        saved, submitted = Event(), Event()
        writer = State(self.path, clock=lambda: 100_000)
        original_event = writer._event

        def pause_save(*args):
            original_event(*args)
            saved.set()
            self.assertTrue(submitted.wait(5), "commit did not reach its transaction")

        original_transaction = self.state.transaction

        @contextmanager
        def announce_commit(**kwargs):
            submitted.set()
            with original_transaction(**kwargs) as conn:
                yield conn

        with patch.object(writer, "_event", side_effect=pause_save), \
                patch.object(self.state, "transaction", announce_commit), ThreadPoolExecutor(max_workers=2) as pool:
            save = pool.submit(writer.save_policy, self.revision, {**self.policy, "enabled": False})
            self.assertTrue(saved.wait(5), "save did not obtain its write lock")
            commit = pool.submit(self.state.commit_bound_start, proposal, ATTEMPT, BINDING)
            self.assertEqual(self.revision + 1, save.result(timeout=60)[0])
            with self.assertRaises(Conflict):
                commit.result(timeout=60)
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))
        self.assertEqual(0, self.used())
        refused, _ = self.state.route_activity(kind="route_refused")
        self.assertEqual([{"role": "scout", "revision": self.revision + 1,
                           "reason": "bound_start_stale", "skipped": []}],
                         [row["detail"] for row in refused])

    def test_bound_start_winning_writer_lock_preserves_debit_and_receipt_after_alias_rename(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        renamed = {**self.policy, "roles": {"scout": ["renamed"]},
                   "aliases": {"renamed": self.policy["aliases"]["primary"]}}
        context = multiprocessing.get_context("spawn")
        staged, renaming = context.Event(), context.Event()
        child = context.Process(target=rename_alias_after_staging,
                                args=(self.path, self.revision, renamed, staged, renaming))
        original_event = self.state._event

        def pause_admission(conn, at, kind, detail):
            original_event(conn, at, kind, detail)
            if kind == "route_admitted":
                staged.set()
                self.assertTrue(renaming.wait(10), "rename did not reach its transaction")

        child.start()
        try:
            with patch.object(self.state, "_event", side_effect=pause_admission):
                receipt = self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
            child.join(10)
            self.assertEqual(0, child.exitcode)
        finally:
            if child.is_alive():
                child.terminate()
                child.join(5)

        revision = self.revision + 1
        reopened = State(self.path, clock=lambda: 100_000)
        self.assertEqual((revision, renamed), reopened.get_policy())
        self.assertTrue(receipt.newly_recorded)
        recovered = reopened.read_bound_start_receipt(proposal, ATTEMPT, BINDING)
        self.assertIsNotNone(recovered)
        self.assertEqual((ATTEMPT, receipt.at, False), (recovered.attempt_id, recovered.at, recovered.newly_recorded))
        with self.assertRaisesRegex(Refused, "renamed: admission_limit"):
            reopened.propose_bound_start({**TASK, "alias": "renamed"}, identify=identify, audit_refusal=True)

        self.assertEqual([(SELECTOR, SELECTOR, "Exact", 100_000, 1)],
                         self.rows("SELECT identity, provider, model, at, count FROM admission_usage"))
        self.assertEqual([(ATTEMPT, self.revision, "scout", "primary", SELECTOR, "Exact", None, 100_000)],
                         self.rows("SELECT * FROM bound_start_receipts"))
        self.assertEqual([
            ("policy_saved", {
                "revision": self.revision,
                "changes": {"enabled": [False, True],
                            "aliases": {"added": ["primary"], "added_total": 1, "removed": [], "removed_total": 0,
                                        "changed": [], "changed_total": 0},
                            "roles": {"scout": {"from": [], "to": ["primary"]}}},
            }),
            ("route_admitted", {"revision": self.revision, "role": "scout", "alias": "primary",
                                "reason": "bound_start", "skipped": []}),
            ("policy_saved", {
                "revision": revision,
                "changes": {"aliases": {"added": ["renamed"], "added_total": 1, "removed": ["primary"], "removed_total": 1,
                                        "changed": [], "changed_total": 0},
                            "roles": {"scout": {"from": ["primary"], "to": ["renamed"]}}},
            }),
            ("route_refused", {"revision": revision, "role": "model", "reason": "no_eligible_route",
                               "skipped": [{"alias": "renamed", "reason": "admission_limit"}]}),
        ], [(kind, json.loads(detail)) for kind, detail in self.rows("SELECT kind, detail FROM events ORDER BY id")])

    def test_binding_mismatch_and_stale_revision_do_not_debit(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        for binding in ((SELECTOR, "exact", "chat_completions"),
                        ("custom:other", "Exact", "chat_completions"),
                        (SELECTOR, "Exact", "subprocess")):
            with self.subTest(binding=binding), self.assertRaisesRegex(Refused, "binding"):
                self.state.commit_bound_start(proposal, ATTEMPT, binding)
        self.state.save_policy(self.revision, {**self.policy, "enabled": False})
        with self.assertRaises(Conflict):
            self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
        self.assertEqual(0, self.used())
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))

    def test_competing_attempts_for_last_slot_do_not_reselect(self):
        self.state.upgrade_bound_start_storage()
        proposals = [self.propose(), self.propose()]

        def commit(i):
            try:
                return self.state.commit_bound_start(proposals[i], str(i) * 32, BINDING).newly_recorded
            except Refused as exc:
                self.assertIn("admission_limit", str(exc))
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            observed = list(pool.map(commit, range(2)))
        self.assertEqual([False, True], sorted(observed))
        self.assertEqual(1, self.used())
        self.assertEqual([(1,)], self.rows("SELECT COUNT(*) FROM bound_start_receipts"))

    def test_processes_record_one_debit_and_a_refusal_for_the_last_slot(self):
        self.state.upgrade_bound_start_storage()
        context = multiprocessing.get_context("spawn")
        proposals_ready, results = context.Barrier(2), context.Queue()
        attempts = ("a" * 32, "b" * 32)
        workers = []
        try:
            for attempt in attempts:
                child = context.Process(target=contend_for_bound_start,
                                        args=(self.path, attempt, proposals_ready, results))
                child.start()
                workers.append(child)
            outcomes = dict(results.get(timeout=60) for _ in workers)
        finally:
            for child in workers:
                child.join(5)
                if child.is_alive():
                    child.terminate()
                    child.join(5)
            results.close()
        self.assertEqual([0, 0], [child.exitcode for child in workers])
        self.assertCountEqual(attempts, outcomes)
        self.assertCountEqual(["admitted", "Orchestra refused the bound start (admission_limit)."], outcomes.values())
        winner, = (attempt for attempt, outcome in outcomes.items() if outcome == "admitted")
        self.assertEqual([(winner,)], self.rows("SELECT attempt_id FROM bound_start_receipts"))
        self.assertEqual(1, self.used())
        routes = [event for event in self.state.overview(identify=identify)["events"] if event["kind"].startswith("route_")]
        self.assertEqual(["route_refused", "route_admitted"], [event["kind"] for event in routes])
        self.assertEqual({"role": "scout", "revision": self.revision, "reason": "admission_limit",
                          "skipped": [{"alias": "primary", "reason": "admission_limit"}]}, routes[0]["detail"])

    def test_audit_write_failure_rolls_back_receipt_and_debit(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        with patch.object(self.state, "_event", side_effect=sqlite3.OperationalError("test failure")):
            with self.assertRaises(sqlite3.OperationalError):
                self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
        self.assertEqual(0, self.used())
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))
        self.assertTrue(self.state.commit_bound_start(proposal, ATTEMPT, BINDING).newly_recorded)

    def test_refusal_audit_failure_does_not_grant_or_debit_the_loser(self):
        self.state.upgrade_bound_start_storage()
        winner, loser = self.propose(), self.propose()
        self.state.commit_bound_start(winner, ATTEMPT, BINDING)
        before = self.state.overview(identify=identify)
        loser_id = "2" * 32
        with patch.object(self.state, "_event", side_effect=sqlite3.OperationalError("fixture audit unavailable")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "fixture audit unavailable"):
                self.state.commit_bound_start(loser, loser_id, BINDING)
        self.assertEqual(before, self.state.overview(identify=identify))
        self.assertIsNone(self.state.read_bound_start_receipt(loser, loser_id, BINDING))
        with self.assertRaisesRegex(Refused, "admission_limit"):
            self.state.commit_bound_start(loser, loser_id, BINDING)
        self.assertEqual(1, self.used())

    @contextmanager
    def ignore_sql(self, operation, name, argument):
        original = self.state.transaction

        @contextmanager
        def ignoring_transaction(**kwargs):
            with original(**kwargs) as conn:
                def authorize(action, key, value, _db, _source):
                    if (action, key, value) == (operation, name, argument):
                        return sqlite3.SQLITE_IGNORE
                    return sqlite3.SQLITE_OK
                conn.set_authorizer(authorize)
                yield conn

        with patch.object(self.state, "transaction", ignoring_transaction):
            yield

    def test_ignored_version_write_rolls_back_receipt_ddl(self):
        with self.ignore_sql(sqlite3.SQLITE_PRAGMA, "user_version", "3"):
            with self.assertRaisesRegex(Refused, "version"):
                self.state.upgrade_bound_start_storage()
        self.assertEqual([(2,)], self.rows("PRAGMA user_version"))
        self.assertEqual([], self.rows("SELECT name FROM sqlite_schema WHERE name='bound_start_receipts'"))

    def test_ignored_v2_version_write_leaves_a_retryable_v1_store(self):
        self.state = State(self.path.with_name("v1.sqlite3"))
        self.path = self.state.path
        self.state.get_policy()
        with self.ignore_sql(sqlite3.SQLITE_PRAGMA, "user_version", "2"):
            with self.assertRaisesRegex(Refused, "version"):
                self.state.upgrade_admission_storage()
        self.assertEqual([(1,)], self.rows("PRAGMA user_version"))
        self.assertEqual([], self.rows("SELECT name FROM sqlite_schema WHERE name LIKE 'admission_usage%'"))
        self.assertTrue(self.state.upgrade_admission_storage())

    def test_ignored_bucket_update_rolls_back_receipt_debit_and_audit(self):
        entry = {**self.policy["aliases"]["primary"], "request_limit": 5}
        self.state.save_policy(self.revision, {**self.policy, "aliases": {"primary": entry}}, identify=identify)
        self.state.admit(TASK, identify=identify)
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        before = self.state.overview(identify=identify)
        with self.ignore_sql(sqlite3.SQLITE_UPDATE, "admission_usage", "count"):
            with self.assertRaisesRegex(Refused, "debit"):
                self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
        self.assertEqual(before, self.state.overview(identify=identify))
        self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))
        self.assertTrue(self.state.commit_bound_start(proposal, ATTEMPT, BINDING).newly_recorded)
        self.assertEqual(2, self.used())

    def test_ignored_receipt_or_audit_insert_cannot_leave_a_debit(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        before = self.state.overview(identify=identify)
        for table in ("bound_start_receipts", "events"):
            with self.subTest(table=table), self.ignore_sql(sqlite3.SQLITE_INSERT, table, None):
                with self.assertRaises(Refused):
                    self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
            self.assertEqual(before, self.state.overview(identify=identify))
            self.assertEqual([], self.rows("SELECT * FROM bound_start_receipts"))

    def test_ignored_outcome_link_rolls_back_the_tracked_start(self):
        self.state.upgrade_bound_start_storage()
        self.state.upgrade_bound_outcome_storage()
        proposal = self.propose()
        before = self.state.overview(identify=identify)
        with self.ignore_sql(sqlite3.SQLITE_INSERT, "bound_child_outcomes", None):
            with self.assertRaises(Refused):
                self.state.commit_bound_start(proposal, ATTEMPT, BINDING, track_outcome=True)
        self.assertEqual(before, self.state.overview(identify=identify))
        self.assertIsNone(self.state.read_bound_start_receipt(proposal, ATTEMPT, BINDING))
        self.assertEqual([], self.rows("SELECT * FROM bound_child_outcomes"))

        receipt = self.state.commit_bound_start(proposal, ATTEMPT, BINDING, track_outcome=True)
        self.assertTrue(receipt.newly_recorded)
        admitted = self.state.overview(identify=identify)
        event, = (event for event in admitted["events"] if event["kind"] == "route_admitted")
        self.assertEqual("unknown", event["detail"]["child_outcome"])
        self.assertEqual(1, self.used())
        replay = self.state.commit_bound_start(proposal, ATTEMPT, BINDING, track_outcome=True)
        self.assertFalse(replay.newly_recorded)
        self.assertEqual(receipt.at, replay.at)
        self.assertEqual(admitted, self.state.overview(identify=identify))

    def test_ignored_outcome_update_cannot_report_delivery(self):
        self.state.upgrade_bound_start_storage()
        self.state.upgrade_bound_outcome_storage()
        proposal = self.propose()
        self.state.commit_bound_start(proposal, ATTEMPT, BINDING, track_outcome=True)
        before = self.state.overview(identify=identify)

        with self.ignore_sql(sqlite3.SQLITE_UPDATE, "bound_child_outcomes", "outcome"):
            with self.assertRaises(Refused):
                self.state.record_bound_child_outcome(ATTEMPT, "completed")
        self.assertEqual(before, self.state.overview(identify=identify))

        self.assertTrue(self.state.record_bound_child_outcome(ATTEMPT, "completed"))
        self.assertFalse(self.state.record_bound_child_outcome(ATTEMPT, "completed"))
        with self.assertRaises(Refused):
            self.state.record_bound_child_outcome(ATTEMPT, "failed")
        self.assertEqual(1, self.used())
        events, _ = self.state.route_activity()
        admitted, = (event for event in events if event["kind"] == "route_admitted")
        self.assertEqual("completed", admitted["detail"]["child_outcome"])

    def test_concurrent_same_id_records_one_debit_and_one_replay(self):
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = [pool.submit(State(self.path, clock=lambda: 100_000).commit_bound_start,
                                    proposal, ATTEMPT, BINDING) for _ in range(2)]
            outcomes = sorted(receipt.result().newly_recorded for receipt in receipts)
        self.assertEqual([False, True], outcomes)
        self.assertEqual(1, self.used())

    def test_attempt_id_cannot_be_reused_for_another_proposal(self):
        self.state.upgrade_bound_start_storage()
        first = self.propose()
        self.state.commit_bound_start(first, ATTEMPT, BINDING)
        entry = {**self.policy["aliases"]["primary"], "model": "Other"}
        self.state.save_policy(self.revision, {**self.policy, "aliases": {"primary": entry}}, identify=identify)
        with self.assertRaisesRegex(Refused, "attempt ID"):
            self.state.commit_bound_start(self.propose(), ATTEMPT, (SELECTOR, "Other", "chat_completions"))
        self.assertFalse(self.state.commit_bound_start(first, ATTEMPT, BINDING).newly_recorded)
        self.assertEqual(0, self.used())

    def test_cutover_refuses_reserved_name_collision(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE BOUND_START_RECEIPTS (fixture TEXT)")
            conn.execute("INSERT INTO BOUND_START_RECEIPTS VALUES ('preserve')")
        with self.assertRaisesRegex(Refused, "incompatible schema"):
            self.state.upgrade_bound_start_storage()
        self.assertEqual([(2,)], self.rows("PRAGMA user_version"))
        self.assertEqual([("preserve",)], self.rows("SELECT * FROM BOUND_START_RECEIPTS"))

    def backup_path(self):
        target = self.path.parent / "backup" / "snapshot.sqlite3"
        target.parent.mkdir()
        return target

    def test_policy_reset_refuses_cutover_after_backup_publication(self):
        backup = self.backup_path()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE policy SET body='{}invalid' WHERE id=1")
        original = self.state._publish_policy_backup

        def cut_over_after_copy(*args):
            snapshot = original(*args)
            self.state.upgrade_bound_start_storage()
            return snapshot

        with patch.object(self.state, "_publish_policy_backup", side_effect=cut_over_after_copy):
            with self.assertRaisesRegex(Conflict, "schema changed"):
                self.state.reset_policy(self.revision, backup)
        self.assertEqual([(3,)], self.rows("PRAGMA user_version"))
        self.assertEqual([(self.revision, "{}invalid")], self.rows("SELECT rev, body FROM policy"))
        self.assertTrue(backup.is_file())
        with closing(sqlite3.connect(backup)) as copy:
            self.assertEqual((2,), copy.execute("PRAGMA user_version").fetchone())
            self.assertEqual((self.revision, "{}invalid"), copy.execute("SELECT rev, body FROM policy").fetchone())

    def test_v3_policy_reset_backup_retains_committed_wal_receipt(self):
        backup = self.backup_path()
        self.state.upgrade_bound_start_storage()
        proposal = self.propose()
        with closing(sqlite3.connect(self.path)) as writer:
            self.assertEqual(("wal",), writer.execute("PRAGMA journal_mode=WAL").fetchone())
            self.state.commit_bound_start(proposal, ATTEMPT, BINDING)
            writer.execute("UPDATE policy SET body='{}invalid' WHERE id=1")
            writer.commit()
            self.assertEqual(self.revision + 1, self.state.reset_policy(self.revision, backup)[0])
        self.assertTrue(backup.is_file())
        with closing(sqlite3.connect(backup)) as copy:
            self.assertEqual((3,), copy.execute("PRAGMA user_version").fetchone())
            self.assertEqual((ATTEMPT, 100_000), copy.execute("SELECT attempt_id, at FROM bound_start_receipts").fetchone())
        self.assertFalse(self.state.commit_bound_start(proposal, ATTEMPT, BINDING).newly_recorded)
