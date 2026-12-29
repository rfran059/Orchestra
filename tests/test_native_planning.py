"""SC2/SC3 native goal and task-list bridge tests (no parallel state store)."""
import unittest

from engine import native_planning as np


class FakeHost:
    """Exercises the adapter contract with the same semantics as native Hermes."""

    def __init__(self, goal=None, todos=None):
        self.goal = goal
        self.todos = [dict(item) for item in (todos or [])]
        self.goal_writes = []
        self.todo_writes = []
        self.goal_reads = 0
        self.todo_reads = 0

    def goal_read(self):
        self.goal_reads += 1
        return self.goal

    def goal_write(self, text):
        self.goal_writes.append(text)
        self.goal = text
        return {"goal": self.goal}

    def todo_read(self):
        self.todo_reads += 1
        return [dict(item) for item in self.todos]

    def todo_write(self, todos, merge=True):
        self.todo_writes.append(([dict(item) for item in todos], merge))
        if merge:
            by_id = {item["id"]: item for item in self.todos}
            for item in todos:
                if item["id"] in by_id:
                    by_id[item["id"]].update(item)
                else:
                    self.todos.append(dict(item))
        else:
            self.todos = [dict(item) for item in todos]
        return [dict(item) for item in self.todos]


GOAL_FIELDS = {
    "outcome": "Ship the routing audit",
    "acceptance": ["portable suite passes", "host lane passes"],
    "scope": "archive/worktrees/session-controls and scratch fixtures",
    "stop_conditions": ["blocked by a missing credential", "operator cancels"],
}


class ClassificationTests(unittest.TestCase):
    def test_goal_is_explicit_or_iterative_and_one_shot_is_neither(self):
        self.assertEqual(np.classify(["goal"])["goal_required"], True)
        self.assertEqual(np.classify(["iterate"])["goal_reason"], "iterative")
        one = np.classify(["project", "quick"])
        self.assertFalse(one["goal_required"])
        self.assertIsNone(one["goal_reason"])
        self.assertFalse(one["task_list_required"])

    def test_three_step_threshold_is_independent_of_goal(self):
        for count, expected in ((0, False), (1, False), (2, False), (3, True), (4, True)):
            with self.subTest(count=count):
                steps = [f"step {i}" for i in range(count)]
                result = np.classify([], steps=steps)
                self.assertEqual(result["task_list_required"], expected)
                self.assertEqual(result["step_count"], count)
                self.assertEqual(result["task_list_threshold"], 3)
                self.assertFalse(result["goal_required"])

    def test_step_count_alone_and_both_inputs(self):
        self.assertTrue(np.classify([], step_count=3)["task_list_required"])
        self.assertFalse(np.classify([], step_count=2)["task_list_required"])
        with self.assertRaises(ValueError):
            np.classify([], steps=["one", "two"], step_count=3)

    def test_legacy_multi_step_signal_does_not_silently_decide_three_steps(self):
        legacy = np.classify(["project", "multi_step"])
        self.assertIsNone(legacy["task_list_required"])
        self.assertEqual(legacy["task_list_basis"], "legacy_multi_step_ambiguous")
        self.assertIn("two", legacy["conflict"])
        two = np.classify(["multi_step"], steps=["one", "two"])
        self.assertFalse(two["task_list_required"])
        self.assertIn("two", two["conflict"])
        three = np.classify(["multi_step"], steps=["one", "two", "three"])
        self.assertTrue(three["task_list_required"])
        self.assertNotIn("conflict", three)

    def test_signals_match_existing_work_setup_validation(self):
        for signals in (None, "project", ["other"], [True], ["quick"], ["project", "project"]):
            with self.subTest(signals=signals):
                with self.assertRaises(ValueError):
                    np.classify(signals)


class GoalTests(unittest.TestCase):
    def test_goal_statement_requires_acceptance_and_stop_rules(self):
        text = np.goal_statement(**GOAL_FIELDS)
        self.assertIn("Outcome: Ship the routing audit.", text)
        self.assertIn("Acceptance evidence: portable suite passes; host lane passes.", text)
        self.assertIn("Authorized scope: archive/worktrees/session-controls and scratch fixtures.", text)
        self.assertIn("Stop conditions: blocked by a missing credential; operator cancels.", text)
        self.assertEqual(np.goal_command(text), "/goal -- " + text)
        for field in ("outcome", "acceptance", "scope", "stop_conditions"):
            with self.subTest(field=field):
                bad = {**GOAL_FIELDS, field: "" if field == "outcome" else []}
                with self.assertRaises(ValueError):
                    np.goal_statement(**bad)

    def test_one_shot_does_not_create_or_replace_a_goal(self):
        host = FakeHost(goal="Existing unrelated goal")
        result = np.goal_decision(False, None, host=host)
        self.assertEqual(result["status"], "not_required")
        self.assertFalse(result["changed"])
        self.assertEqual(host.goal_writes, [])
        self.assertEqual(host.goal, "Existing unrelated goal")

    def test_unsupported_host_reports_exact_operator_command_without_false_success(self):
        result = np.goal_decision(True, "iterative", goal_text=np.goal_statement(**GOAL_FIELDS))
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(result["native"], "hermes_goal")
        self.assertFalse(result["changed"])
        self.assertIsNone(result["readback"])
        self.assertIn("/goal -- Outcome: Ship the routing audit.", result["command"])
        self.assertIn("did not create", result["limitation"].lower())

    def test_matching_active_goal_is_reused_and_unrelated_is_not_overwritten(self):
        text = np.goal_statement(**GOAL_FIELDS)
        same = FakeHost(goal="  " + text.replace(": ", ":  "))
        reused = np.goal_decision(True, "iterative", goal_text=text, host=same)
        self.assertEqual(reused["status"], "reused")
        self.assertFalse(reused["changed"])
        self.assertEqual(same.goal_writes, [])
        self.assertEqual(reused["readback"], same.goal)

        other = FakeHost(goal="A different active goal")
        blocked = np.goal_decision(True, "goal", goal_text=text, host=other)
        self.assertEqual(blocked["status"], "conflict")
        self.assertFalse(blocked["changed"])
        self.assertEqual(other.goal_writes, [])
        self.assertEqual(other.goal, "A different active goal")
        self.assertIsNone(blocked["command"])

    def test_create_only_when_host_reads_none_and_verifies_readback(self):
        text = np.goal_statement(**GOAL_FIELDS)
        host = FakeHost(goal=None)
        created = np.goal_decision(True, "iterative", goal_text=text, host=host)
        self.assertEqual(created["status"], "created")
        self.assertTrue(created["changed"])
        self.assertEqual(host.goal_writes, [text])
        self.assertEqual(host.goal, text)
        self.assertEqual(created["readback"], text)

        class BadHost(FakeHost):
            def goal_write(self, value):
                self.goal_writes.append(value)
                return {"goal": "Something else"}

        bad = BadHost(goal=None)
        result = np.goal_decision(True, "goal", goal_text=text, host=bad)
        self.assertEqual(result["status"], "not_verified")
        self.assertFalse(result["changed"])
        self.assertIn("readback", result["limitation"].lower())

    def test_write_without_safe_read_is_refused(self):
        text = np.goal_statement(**GOAL_FIELDS)

        class WriteOnly(FakeHost):
            goal_read = None

        host = WriteOnly(goal=None)
        result = np.goal_decision(True, "goal", goal_text=text, host=host)
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(host.goal_writes, [])
        self.assertIn("/goal --", result["command"])


class TaskListTests(unittest.TestCase):
    def test_one_and_two_steps_do_not_require_a_list(self):
        for steps in ([], ["edit"], ["edit", "verify"]):
            result = np.task_decision(required=len(steps) >= 3, tasks=steps or None)
            self.assertEqual(result["status"], "not_required")
            self.assertIsNone(result["call"])

    def test_three_steps_without_host_returns_native_tool_call_not_claimed_state(self):
        steps = ["edit", "run focused tests", "report"]
        result = np.task_decision(required=True, tasks=steps)
        self.assertEqual(result["status"], "native_tool_call")
        self.assertFalse(result["changed"])
        self.assertIsNone(result["readback"])
        call = result["call"]
        self.assertEqual("todo_list", call["name"])
        self.assertTrue(call["arguments"]["merge"])
        self.assertEqual(steps, [item["content"] for item in call["arguments"]["todos"]])
        self.assertTrue(all(item["status"] == "pending" for item in call["arguments"]["todos"]))
        self.assertIn("todo_list", result["limitation"])

    def test_generated_ids_preserve_unrelated_tasks_on_merge_and_survive_reordering(self):
        def ids(steps):
            return {item["content"]: item["id"] for item in np.normalize_tasks(steps)}

        first = ["Inspect normalization fixtures", "Fix imports", "Run import tests"]
        second = ["Read styling guide", "Adjust contrast", "Inspect rendered controls"]
        self.assertTrue(set(ids(first).values()).isdisjoint(ids(second).values()))
        self.assertEqual(ids(first), ids(list(reversed(first))))
        with self.assertRaisesRegex(ValueError, "unique"):
            np.normalize_tasks([first[0], first[0]])

    def test_required_without_steps_is_a_refusal(self):
        with self.assertRaises(ValueError):
            np.task_decision(required=True, tasks=None)

    def test_task_payload_validation(self):
        valid = [
            {"id": "a", "content": "read", "status": "in_progress"},
            {"id": "b", "content": "edit", "status": "pending", "parent": "a"},
        ]
        self.assertEqual(np.normalize_tasks(valid), valid)
        invalid = [
            [{"id": "a", "content": "x", "status": "unknown"}],
            [{"id": "a", "content": "  ", "status": "pending"}],
            [{"id": "a", "content": "x", "status": "pending"}, {"id": "a", "content": "y", "status": "pending"}],
            [{"content": "missing id", "status": "pending"}],
            [{"id": "a", "content": "x" * 4001, "status": "pending"}],
            ["   "],
        ]
        for tasks in invalid:
            with self.subTest(tasks=tasks):
                with self.assertRaises(ValueError):
                    np.normalize_tasks(tasks)

    def test_native_host_merge_keeps_incomplete_step_and_verifies_readback(self):
        existing = [
            {"id": "done", "content": "old completed", "status": "completed"},
            {"id": "keep", "content": "still open", "status": "pending"},
        ]
        host = FakeHost(todos=existing)
        result = np.task_decision(
            required=True,
            tasks=[{"id": "new", "content": "next", "status": "in_progress"}],
            host=host,
        )
        self.assertEqual(result["status"], "written")
        self.assertTrue(result["changed"])
        self.assertEqual(host.todo_writes[-1][1], True)
        ids = {item["id"]: item for item in result["readback"]}
        self.assertEqual(ids["keep"]["status"], "pending")
        self.assertEqual(ids["keep"]["content"], "still open")
        self.assertEqual(ids["new"]["status"], "in_progress")
        self.assertIn("keep", result["retained_incomplete"])

    def test_host_that_loses_an_incomplete_step_is_not_verified(self):
        class Lossy(FakeHost):
            def todo_write(self, todos, merge=True):
                self.todo_writes.append(([dict(item) for item in todos], merge))
                self.todos = [dict(item) for item in todos]
                return [dict(item) for item in self.todos]

        host = Lossy(todos=[{"id": "keep", "content": "still open", "status": "pending"}])
        result = np.task_decision(
            required=True,
            tasks=["a", "b", "c"],
            host=host,
        )
        self.assertEqual(result["status"], "not_verified")
        self.assertFalse(result["changed"])
        self.assertIn("keep", result["limitation"])

    def test_merge_false_is_refused(self):
        with self.assertRaises(ValueError):
            np.task_decision(required=True, tasks=["a", "b", "c"], merge=False)


class PlanWorkTests(unittest.TestCase):
    def test_controls_are_independent_in_combined_plan(self):
        goal_only = np.plan_work(["goal"], goal_fields=GOAL_FIELDS)
        self.assertEqual(goal_only["classification"]["goal_required"], True)
        self.assertEqual(goal_only["classification"]["task_list_required"], False)
        self.assertEqual(goal_only["goal"]["status"], "unsupported")
        self.assertEqual(goal_only["task_list"]["status"], "not_required")

        tasks_only = np.plan_work(["project"], steps=["a", "b", "c"])
        self.assertEqual(tasks_only["classification"]["goal_required"], False)
        self.assertEqual(tasks_only["goal"]["status"], "not_required")
        self.assertEqual(tasks_only["task_list"]["required"], True)
        self.assertEqual(tasks_only["task_list"]["status"], "native_tool_call")

    def test_combined_plan_uses_native_host_for_both(self):
        host = FakeHost()
        result = np.plan_work(
            ["goal", "iterate"],
            steps=["a", "b", "c"],
            goal_fields=GOAL_FIELDS,
            host=host,
        )
        self.assertEqual(result["goal"]["status"], "created")
        self.assertEqual(result["task_list"]["status"], "written")
        self.assertEqual(len(host.goal_writes), 1)
        self.assertEqual(len(host.todo_writes), 1)
        self.assertTrue(result["goal"]["command"].startswith("/goal -- "))
        self.assertEqual(result["task_list"]["call"]["name"], "todo_list")

    def test_missing_goal_contract_is_reported_not_claimed(self):
        result = np.plan_work(["goal"], steps=["a"])
        self.assertEqual(result["goal"]["status"], "needs_contract")
        self.assertIsNone(result["goal"]["command"])
        self.assertIn("no goal was", result["goal"]["limitation"])

    def test_plan_work_accepts_exact_goal_text(self):
        text = np.goal_statement(**GOAL_FIELDS)
        result = np.plan_work(["goal"], goal_text=text)
        self.assertEqual(result["goal"]["command"], "/goal -- " + text)
        self.assertIn("Outcome:", result["goal"]["command"])

    def test_conflict_is_reported_not_silently_resolved(self):
        result = np.plan_work(["project", "multi_step"], steps=["one", "two"])
        self.assertIn("two", result["classification"]["conflict"])
        self.assertEqual(result["classification"]["task_list_required"], False)
        self.assertEqual(np.TASK_LIST_MIN_STEPS, 3)


if __name__ == "__main__":
    unittest.main()
