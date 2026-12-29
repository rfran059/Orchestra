"""Arm-neutral executable rubric for a local two-query calibration."""
import json
import unittest

from scripts.local_coding_calibration import _SCHEMA, dispatch_adherence, grade_reply

BALANCE = """
SELECT p.sku, COALESCE(SUM(m.units), 0) AS on_hand
FROM products AS p
LEFT JOIN movements AS m ON m.sku = p.sku AND m.day <= '2025-06-15'
GROUP BY p.sku ORDER BY p.sku
"""
REORDER = """
SELECT p.sku, SUM(o.units) - p.available AS shortfall
FROM products AS p JOIN orders AS o ON o.sku = p.sku
WHERE p.active = 1 AND o.status = 'open' AND o.due_day <= '2025-06-18'
GROUP BY p.sku, p.available HAVING SUM(o.units) > p.available
ORDER BY shortfall DESC, p.sku
"""


class LocalCodingCalibrationTests(unittest.TestCase):
    def test_dispatch_requires_distinct_roles_and_correct_worker_artifacts(self):
        plan = [[{"agent_role": "coder", "alias": "pilot", "goal": "Implement stock_balance"},
                 {"agent_role": "reviewer", "alias": "pilot", "goal": "Implement reorder_queue"}]]
        results = [{"task_index": i, "status": "completed", "exit_reason": "completed", "api_calls": 1,
                    "tool_trace": [], "summary": json.dumps({key: sql})}
                   for i, (key, sql) in enumerate((("stock_balance", BALANCE), ("reorder_queue", REORDER)))]
        receipts = [{"alias": "pilot", "role": task["agent_role"], "child_outcome": "completed",
                     "attempt_id": attempt, "batch_id": "batch"}
                    for task, attempt in zip(plan[0], ("a", "b"))]
        batch = "batch"
        bind = [{**row, "attempt_id": attempt, "batch_id": batch}
                for row, attempt in zip(results, ("a", "b"))]
        self.assertTrue(dispatch_adherence(plan, bind, receipts, batch_id=batch)["adherent"])
        self.assertFalse(dispatch_adherence(plan + [[]], bind, receipts, batch_id=batch)["adherent"])
        self.assertFalse(dispatch_adherence(plan, bind, receipts[:-1], batch_id=batch)["adherent"])
        bind[1]["summary"] = bind[0]["summary"]
        self.assertFalse(dispatch_adherence(plan, bind, receipts, batch_id=batch)["adherent"])
        plan[0][0]["agent_role"] = []
        self.assertFalse(dispatch_adherence(plan, bind, receipts, batch_id=batch)["adherent"])

    def test_receipts_must_match_attempt_and_batch_and_result_must_report_tool_evidence(self):
        plan = [[{"agent_role": "coder", "alias": "pilot", "goal": "stock_balance"},
                 {"agent_role": "reviewer", "alias": "pilot", "goal": "reorder_queue"}]]
        bind = [{"task_index": i, "status": "completed", "exit_reason": "completed", "api_calls": 1,
                 "tool_trace": [], "summary": json.dumps({key: sql}),
                 "attempt_id": attempt, "batch_id": "batch"}
                for i, (key, sql, attempt) in enumerate((("stock_balance", BALANCE, "a"),
                                                         ("reorder_queue", REORDER, "b")))]
        receipts = [{"alias": "pilot", "role": task["agent_role"], "child_outcome": "completed",
                     "attempt_id": attempt, "batch_id": "batch"} for task, attempt in zip(plan[0], ("a", "b"))]
        for mutate in (lambda r: r.update(attempt_id="wrong"),
                       lambda r: r.update(attempt_id=""),
                       lambda r: r.update(batch_id="other"),
                       lambda r: r.update(child_outcome="failed"),
                       lambda r: r.update(role="reviewer"),
                       lambda r: r.update(role=["coder"])):
            with self.subTest(mutation=mutate):
                test = [dict(r) for r in receipts]
                mutate(test[0])
                self.assertFalse(dispatch_adherence(plan, bind, test, batch_id="batch")["adherent"])
        for copy in ({"attempt_id": "b"}, {"attempt_id": None}, {"batch_id": "other"}):
            with self.subTest(worker_matches="attempt_id" in copy):
                test = [dict(r) for r in bind]
                test[0] = {**test[0], **copy}
                report = dispatch_adherence(plan, test, receipts, batch_id="batch")
                self.assertFalse(report["linked_completions"])
                self.assertFalse(report["adherent"])
        test = [dict(r) for r in bind]
        test[0].pop("tool_trace")
        report = dispatch_adherence(plan, test, receipts, batch_id="batch")
        self.assertTrue(report["linked_completions"])
        self.assertFalse(report["workers"]["stock_balance"]["budget_met"])
        self.assertFalse(report["adherent"])
        self.assertFalse(dispatch_adherence(plan, bind, receipts, batch_id=None)["adherent"])

    def test_reorder_keeps_negative_availability_without_orders_out_of_queue(self):
        """A small active product without orders must not count as short of stock."""
        def rows(query):
            from contextlib import closing
            import sqlite3
            with closing(sqlite3.connect(":memory:")) as db:
                db.executescript(_SCHEMA)
                db.execute("INSERT INTO products VALUES ('N', 1, -1)")
                return db.execute(query).fetchall()
        self.assertEqual([], rows(REORDER))
        wrong = """
        SELECT p.sku, COALESCE(SUM(o.units), 0) - p.available AS shortfall
        FROM products AS p LEFT JOIN orders AS o ON o.sku = p.sku
        WHERE p.active = 1 AND (o.status IS NULL OR
            (o.status = 'open' AND o.due_day <= '2025-06-18'))
        GROUP BY p.sku, p.available HAVING COALESCE(SUM(o.units), 0) > p.available
        ORDER BY shortfall DESC, p.sku
        """
        grades = grade_reply(json.dumps({"stock_balance": BALANCE, "reorder_queue": wrong}))
        self.assertFalse(grades["reorder_queue"]["no_orders"])
        self.assertTrue(all(grades["stock_balance"].values()))

    def test_reference_queries_pass_all_scenarios(self):
        grades = grade_reply(json.dumps({"stock_balance": BALANCE, "reorder_queue": REORDER}))
        self.assertEqual({
            "stock_balance": {"empty": True, "mixed": True, "boundaries": True, "no_orders": True},
            "reorder_queue": {"empty": True, "mixed": True, "boundaries": True, "no_orders": True},
        }, grades)

    def test_known_wrong_query_loses_credit_without_penalizing_other_query(self):
        inaccurate = BALANCE.replace(" AND m.day <= '2025-06-15'", "")
        grades = grade_reply(json.dumps({"stock_balance": inaccurate, "reorder_queue": REORDER}))
        self.assertFalse(grades["stock_balance"]["mixed"])
        self.assertTrue(all(grades["reorder_queue"].values()))

    def test_inactive_orders_and_wrong_ordering_are_detected(self):
        inaccurate = REORDER.replace("p.active = 1 AND ", "").replace("shortfall DESC, ", "")
        grades = grade_reply(json.dumps({"stock_balance": BALANCE, "reorder_queue": inaccurate}))
        self.assertTrue(all(grades["stock_balance"].values()))
        self.assertFalse(grades["reorder_queue"]["mixed"])
        self.assertFalse(grades["reorder_queue"]["boundaries"])

    def test_effects_metadata_reads_and_multi_statement_are_denied(self):
        for invalid in ("UPDATE products SET available = 0 RETURNING sku, available AS on_hand",
                        "SELECT name AS sku, 0 AS on_hand FROM sqlite_schema",
                        BALANCE + "; SELECT 0",
                        BALANCE.replace("SUM(m.units)", "random()"),
                        "WITH RECURSIVE n(v) AS (SELECT 1 UNION ALL SELECT v+1 FROM n) SELECT v FROM n"):
            with self.subTest(invalid=invalid):
                grades = grade_reply(json.dumps({"stock_balance": invalid, "reorder_queue": REORDER}))
                self.assertFalse(any(grades["stock_balance"].values()))
                self.assertTrue(all(grades["reorder_queue"].values()))

    def test_extra_keys_duplicates_fences_and_excessive_size_are_invalid(self):
        valid = json.dumps({"stock_balance": BALANCE, "reorder_queue": REORDER})
        extra = json.dumps({"arm": "solo", "stock_balance": BALANCE, "reorder_queue": REORDER})
        dup = valid[:-1] + ',"stock_balance":"SELECT 1"}'
        for malformed in (extra, dup, f"```json\n{valid}\n```", " " * 20_000 + valid, "[1]", None):
            with self.subTest(value_type=type(malformed).__name__):
                grades = grade_reply(malformed)
                self.assertFalse(any(ok for scenarios in grades.values() for ok in scenarios.values()))
