"""Behavior tests for the pure Orchestra workflow state machine.

These tests are written before the production module to pin the state
boundaries, the evidence trust boundary, and artifact/revision invalidation.
"""

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.workflow as workflow
from engine.workflow import WorkflowError, catalog, create, transition


def entry(workflow_id):
    for item in catalog():
        if item["id"] == workflow_id:
            return item
    raise AssertionError("workflow missing from catalog: %s" % workflow_id)


def checks_for(workflow_id):
    return list(entry(workflow_id)["checks"])


def to_verifying(run):
    run = transition(run, "start")
    return transition(run, "submit")


def pass_all_checks(run, actor="host"):
    for check_id in checks_for(run["workflow"]):
        run = transition(
            run,
            "record_check",
            actor=actor,
            check=check_id,
            outcome="pass",
        )
    return run


def to_review(workflow_id, artifact="src/example.py", revision=4):
    run = to_verifying(create(workflow_id, artifact, revision))
    run = pass_all_checks(run)
    return transition(run, "request_review")


def to_ready(workflow_id, artifact="src/example.py", revision=4):
    run = to_review(workflow_id, artifact, revision)
    return transition(run, "approve", actor="operator")


class CatalogTests(unittest.TestCase):
    def test_catalog_is_fixed_compact_and_fresh(self):
        self.assertEqual(
            ["investigate", "feature", "bugfix", "refactor", "ship", "artifact"],
            [item["id"] for item in catalog()],
        )
        entries = catalog()
        self.assertEqual(len(entries), len({item["id"] for item in entries}))
        for item in entries:
            self.assertEqual({"id", "title", "checks"}, set(item))
            self.assertIsInstance(item["title"], str)
            self.assertTrue(item["title"].strip())
            self.assertIsInstance(item["checks"], list)
            self.assertTrue(item["checks"])
            self.assertEqual(len(item["checks"]), len(set(item["checks"])))
            for check_id in item["checks"]:
                self.assertIsInstance(check_id, str)
                self.assertTrue(check_id.strip())

        entries[0]["title"] = "tampered"
        entries[0]["checks"].append("tampered_check")
        entries.append({"id": "extra", "title": "Extra", "checks": []})
        self.assertEqual(
            [item["id"] for item in catalog()],
            ["investigate", "feature", "bugfix", "refactor", "ship", "artifact"],
        )
        self.assertNotIn("tampered_check", catalog()[0]["checks"])
        self.assertNotIn("extra", [item["id"] for item in catalog()])

    def test_catalog_is_deterministic(self):
        self.assertEqual(catalog(), catalog())

    def test_module_documents_the_trusted_actor_boundary(self):
        doc = (workflow.__doc__ or "").lower()
        for phrase in ("agent", "host", "operator", "adapter", "trusted", "merge"):
            self.assertIn(phrase, doc)


class CreateTests(unittest.TestCase):
    def test_create_starts_planned_with_unverified_proposal(self):
        run = create("feature", "src/widget.py", 7)
        required = checks_for("feature")
        self.assertEqual(
            {"workflow", "artifact", "revision", "state", "evidence", "blocked_from"},
            set(run),
        )
        self.assertEqual("feature", run["workflow"])
        self.assertEqual("src/widget.py", run["artifact"])
        self.assertEqual(7, run["revision"])
        self.assertEqual("planned", run["state"])
        self.assertIsNone(run["blocked_from"])
        self.assertEqual(
            {
                "artifact": "src/widget.py",
                "revision": 7,
                "checks": {
                    check_id: {"outcome": "not_verified", "actor": None}
                    for check_id in required
                },
                "approval": None,
            },
            run["evidence"],
        )
        self.assertEqual(required, list(run["evidence"]["checks"]))
        self.assertNotIn("pass", [cell["outcome"] for cell in run["evidence"]["checks"].values()])
        self.assertEqual(run, create("feature", "src/widget.py", 7))

    def test_create_rejects_bad_arguments(self):
        bad = [
            ("unknown", "src/a.py", 1),
            ("Feature", "src/a.py", 1),
            ("", "src/a.py", 1),
            ("feature", "", 1),
            ("feature", "   ", 1),
            ("feature", None, 1),
            ("feature", "src/a.py", -1),
            ("feature", "src/a.py", True),
            ("feature", "src/a.py", "1"),
            ("feature", "src/a.py", 1.0),
        ]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(WorkflowError):
                create(*args)
        self.assertTrue(issubclass(WorkflowError, ValueError))


class TransitionBasicsTests(unittest.TestCase):
    def test_transition_returns_new_state_without_mutating_input(self):
        run = create("bugfix", "src/bug.py", 3)
        original = copy.deepcopy(run)

        started = transition(run, "start")

        self.assertEqual(original, run)
        self.assertEqual("building", started["state"])
        self.assertIsNot(started, run)
        self.assertIsNot(started["evidence"], run["evidence"])
        self.assertIsNot(started["evidence"]["checks"], run["evidence"]["checks"])
        started["evidence"]["checks"][checks_for("bugfix")[0]]["outcome"] = "fail"
        started["blocked_from"] = "review"
        self.assertEqual(original, run)

    def test_same_sequence_is_equal_and_revision_is_preserved(self):
        first = to_ready("ship", "release/pkg", 9)
        second = to_ready("ship", "release/pkg", 9)
        self.assertEqual(first, second)
        self.assertEqual(9, first["revision"])
        self.assertEqual("release/pkg", first["artifact"])

    def test_every_workflow_has_an_explicit_path_to_ready(self):
        for workflow_id in [item["id"] for item in catalog()]:
            with self.subTest(workflow=workflow_id):
                run = create(workflow_id, "artifacts/%s.bundle" % workflow_id, 2)
                run = transition(run, "start")
                self.assertEqual("building", run["state"])
                run = transition(run, "submit")
                self.assertEqual("verifying", run["state"])
                for index, check_id in enumerate(checks_for(workflow_id)):
                    actor = "host" if index % 2 else "operator"
                    run = transition(
                        run,
                        "record_check",
                        actor=actor,
                        check=check_id,
                        outcome="pass",
                    )
                    self.assertEqual("verifying", run["state"])
                run = transition(run, "request_review")
                self.assertEqual("review", run["state"])
                self.assertIsNone(run["evidence"]["approval"])

                before_approval = copy.deepcopy(run)
                for actor in (None, "agent", "host", "Operator", "admin"):
                    kwargs = {} if actor is None else {"actor": actor}
                    with self.subTest(actor=actor), self.assertRaises(WorkflowError):
                        transition(run, "approve", **kwargs)
                    self.assertEqual(before_approval, run)

                run = transition(run, "approve", actor="operator")
                self.assertEqual("ready", run["state"])
                self.assertEqual(
                    {
                        "actor": "operator",
                        "artifact": run["artifact"],
                        "revision": run["revision"],
                        "decision": "approved",
                    },
                    run["evidence"]["approval"],
                )
                self.assertTrue(
                    all(
                        cell["outcome"] == "pass"
                        for cell in run["evidence"]["checks"].values()
                    )
                )
                self.assertNotIn("merged", run)
                self.assertNotIn("deployed", run)
                self.assertNotIn("pushed", run)


class EvidenceAndActorTests(unittest.TestCase):
    def test_agent_cannot_record_pass_or_fail_but_can_report_status(self):
        run = to_verifying(create("feature", "src/a.py", 1))
        check_id = checks_for("feature")[0]
        before = copy.deepcopy(run)

        for outcome in ("pass", "fail"):
            for kwargs in ({}, {"actor": "agent"}):
                with self.subTest(outcome=outcome, kwargs=kwargs):
                    with self.assertRaises(WorkflowError):
                        transition(
                            run,
                            "record_check",
                            check=check_id,
                            outcome=outcome,
                            **kwargs,
                        )
                    self.assertEqual(before, run)

        reported = transition(
            run,
            "record_check",
            actor="agent",
            check=check_id,
            outcome="not_verified",
        )
        self.assertEqual("verifying", reported["state"])
        self.assertEqual(
            {"outcome": "not_verified", "actor": "agent"},
            reported["evidence"]["checks"][check_id],
        )

        reported = transition(
            reported,
            "record_check",
            actor="agent",
            check=check_id,
            outcome="blocked",
        )
        self.assertEqual("blocked", reported["state"])
        self.assertEqual("verifying", reported["blocked_from"])
        self.assertEqual(
            {"outcome": "blocked", "actor": "agent"},
            reported["evidence"]["checks"][check_id],
        )

    def test_host_and_operator_can_record_checks_and_agent_cannot_approve(self):
        run = to_verifying(create("refactor", "src/main.py", 1))
        check_ids = checks_for("refactor")

        run = transition(
            run,
            "record_check",
            actor="agent",
            check=check_ids[0],
            outcome="not_verified",
        )
        run = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[0],
            outcome="pass",
        )
        self.assertEqual("host", run["evidence"]["checks"][check_ids[0]]["actor"])
        run = transition(
            run,
            "record_check",
            actor="operator",
            check=check_ids[0],
            outcome="pass",
        )
        # The operator's later identical pass replaces the host record.
        self.assertEqual("operator", run["evidence"]["checks"][check_ids[0]]["actor"])

        for check_id in check_ids[1:]:
            run = transition(
                run,
                "record_check",
                actor="operator",
                check=check_id,
                outcome="pass",
            )
        review = transition(run, "request_review", actor="agent")
        with self.assertRaises(WorkflowError):
            transition(review, "approve", actor="agent")
        with self.assertRaises(WorkflowError):
            transition(review, "approve", actor="host")
        ready = transition(review, "approve", actor="operator")
        self.assertEqual("ready", ready["state"])
        self.assertEqual("operator", ready["evidence"]["approval"]["actor"])

    def test_fail_blocks_and_must_be_replaced_after_resume(self):
        run = to_verifying(create("bugfix", "src/bug.py", 1))
        check_ids = checks_for("bugfix")
        run = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[0],
            outcome="pass",
        )
        blocked = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[1],
            outcome="fail",
        )
        self.assertEqual("blocked", blocked["state"])
        self.assertEqual("verifying", blocked["blocked_from"])
        self.assertEqual(
            {"outcome": "fail", "actor": "host"},
            blocked["evidence"]["checks"][check_ids[1]],
        )
        with self.assertRaises(WorkflowError):
            transition(blocked, "request_review")

        resumed = transition(blocked, "resume")
        self.assertEqual("verifying", resumed["state"])
        self.assertIsNone(resumed["blocked_from"])
        with self.assertRaises(WorkflowError):
            transition(resumed, "request_review")

        resumed = transition(
            resumed,
            "record_check",
            actor="host",
            check=check_ids[1],
            outcome="pass",
        )
        for check_id in check_ids[2:]:
            resumed = transition(
                resumed,
                "record_check",
                actor="host",
                check=check_id,
                outcome="pass",
            )
        review = transition(resumed, "request_review")
        self.assertEqual("review", review["state"])

    def test_not_verified_revokes_a_previous_pass(self):
        run = pass_all_checks(to_verifying(create("investigate", "notes/findings.md", 1)))
        check_id = checks_for("investigate")[-1]
        revoked = transition(
            run,
            "record_check",
            actor="host",
            check=check_id,
            outcome="not_verified",
        )
        self.assertEqual("verifying", revoked["state"])
        self.assertEqual(
            {"outcome": "not_verified", "actor": "host"},
            revoked["evidence"]["checks"][check_id],
        )
        with self.assertRaises(WorkflowError):
            transition(revoked, "request_review")

        # A malformed or agent-authored outcome can never count as a pass.
        malformed = copy.deepcopy(revoked)
        malformed["evidence"]["checks"][check_id] = {
            "outcome": "pass",
            "actor": "agent",
        }
        with self.assertRaises(WorkflowError):
            transition(malformed, "request_review")

    def test_blocked_outcome_is_distinct_from_fail(self):
        run = to_verifying(create("feature", "src/a.py", 1))
        check_id = checks_for("feature")[0]
        blocked = transition(
            run,
            "record_check",
            actor="host",
            check=check_id,
            outcome="blocked",
        )
        self.assertEqual("blocked", blocked["state"])
        self.assertEqual(
            {"outcome": "blocked", "actor": "host"},
            blocked["evidence"]["checks"][check_id],
        )
        with self.assertRaises(WorkflowError):
            transition(blocked, "submit")


class PrerequisiteAndInvalidInputTests(unittest.TestCase):
    def test_request_review_requires_every_required_check_to_pass(self):
        run = to_verifying(create("feature", "src/a.py", 1))
        check_ids = checks_for("feature")
        with self.assertRaises(WorkflowError):
            transition(run, "request_review")

        run = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[0],
            outcome="pass",
        )
        with self.assertRaises(WorkflowError):
            transition(run, "request_review")

        run = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[1],
            outcome="not_verified",
        )
        for check_id in check_ids[2:]:
            run = transition(
                run,
                "record_check",
                actor="host",
                check=check_id,
                outcome="pass",
            )
        with self.assertRaises(WorkflowError):
            transition(run, "request_review")
        run = transition(
            run,
            "record_check",
            actor="host",
            check=check_ids[1],
            outcome="pass",
        )
        review = transition(run, "request_review")
        self.assertEqual("review", review["state"])
        self.assertIsNone(review["evidence"]["approval"])

    def test_wrong_state_or_unknown_actions_fail_closed(self):
        planned = create("feature", "src/a.py", 1)
        building = transition(planned, "start")
        verifying = transition(building, "submit")
        review = to_review("feature")
        ready = to_ready("feature")
        cases = [
            (planned, "submit", {}),
            (planned, "request_review", {}),
            (planned, "resume", {}),
            (planned, "approve", {"actor": "operator"}),
            (building, "start", {}),
            (building, "request_review", {}),
            (building, "record_check", {"actor": "host", "check": checks_for("feature")[0], "outcome": "pass"}),
            (verifying, "start", {}),
            (verifying, "submit", {}),
            (verifying, "approve", {"actor": "operator"}),
            (review, "request_review", {}),
            (ready, "approve", {"actor": "operator"}),
            (ready, "block", {}),
            (planned, "merge", {}),
            (ready, "release", {}),
            (ready, "deploy", {}),
            (planned, "unknown", {}),
        ]
        for run, action, kwargs in cases:
            before = copy.deepcopy(run)
            with self.subTest(state=run["state"], action=action):
                with self.assertRaises(WorkflowError):
                    transition(run, action, **kwargs)
                self.assertEqual(before, run)

    def test_bad_actor_check_and_outcome_are_rejected(self):
        run = to_verifying(create("feature", "src/a.py", 1))
        check_id = checks_for("feature")[0]
        other_check = next(
            c for item in catalog() if item["id"] != "feature" for c in item["checks"]
        )
        bad = [
            {"actor": "admin", "check": check_id, "outcome": "pass"},
            {"actor": None, "check": check_id, "outcome": "pass"},
            {"actor": "host"},
            {"actor": "host", "check": check_id},
            {"actor": "host", "outcome": "pass"},
            {"actor": "host", "check": None, "outcome": "pass"},
            {"actor": "host", "check": check_id, "outcome": None},
            {"actor": "host", "check": "not_a_real_check", "outcome": "pass"},
            {"actor": "host", "check": other_check, "outcome": "pass"},
            {"actor": "host", "check": check_id, "outcome": "ok"},
            {"actor": "host", "check": check_id, "outcome": "PASS"},
            {"actor": "host", "check": [check_id], "outcome": "pass"},
        ]
        for kwargs in bad:
            before = copy.deepcopy(run)
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WorkflowError):
                    transition(run, "record_check", **kwargs)
                self.assertEqual(before, run)

    def test_unused_arguments_are_rejected(self):
        planned = create("feature", "src/a.py", 1)
        building = transition(planned, "start")
        verifying = transition(building, "submit")
        review = to_review("feature")
        check_id = checks_for("feature")[0]
        cases = [
            (planned, "start", {"check": check_id}),
            (planned, "start", {"outcome": "pass"}),
            (building, "submit", {"check": check_id}),
            (building, "submit", {"updated_artifact": ""}),
            (building, "submit", {"updated_artifact": "src/a.py"}),
            (building, "submit", {"updated_artifact": 12}),
            (verifying, "record_check", {"actor": "host", "check": check_id, "outcome": "pass", "updated_artifact": "src/new.py"}),
            (verifying, "request_review", {"check": check_id}),
            (review, "approve", {"actor": "operator", "outcome": "pass"}),
            (review, "approve", {"actor": "operator", "updated_artifact": "src/new.py"}),
            (planned, "block", {"check": check_id}),
            (planned, "block", {"updated_artifact": "src/new.py"}),
            (planned, "revise", {}),
            (planned, "revise", {"updated_artifact": ""}),
            (planned, "revise", {"updated_artifact": "   "}),
            (planned, "revise", {"updated_artifact": "src/a.py"}),
            (planned, "revise", {"updated_artifact": 12}),
        ]
        for run, action, kwargs in cases:
            before = copy.deepcopy(run)
            with self.subTest(action=action, kwargs=kwargs):
                with self.assertRaises(WorkflowError):
                    transition(run, action, **kwargs)
                self.assertEqual(before, run)

    def test_malformed_runs_fail_closed_without_mutation(self):
        base = to_review("feature")
        cases = []
        run = copy.deepcopy(base)
        del run["evidence"]
        cases.append(run)
        run = copy.deepcopy(base)
        run["workflow"] = "unknown"
        cases.append(run)
        run = copy.deepcopy(base)
        run["state"] = "done"
        cases.append(run)
        run = copy.deepcopy(base)
        run["revision"] = True
        cases.append(run)
        run = copy.deepcopy(base)
        missing = checks_for("feature")[0]
        del run["evidence"]["checks"][missing]
        cases.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["checks"]["surprise"] = {"outcome": "pass", "actor": "host"}
        cases.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["checks"][checks_for("feature")[0]]["outcome"] = "ok"
        cases.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["checks"][checks_for("feature")[0]]["actor"] = "agent"
        cases.append(run)
        run = copy.deepcopy(base)
        run["blocked_from"] = "verifying"
        cases.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["approval"] = {
            "actor": "operator",
            "artifact": run["artifact"],
            "revision": run["revision"],
            "decision": "approved",
        }
        cases.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["artifact"] = "src/old.py"
        cases.append(run)
        ready = to_ready("feature")
        run = copy.deepcopy(ready)
        run["evidence"]["approval"] = None
        cases.append(run)
        run = copy.deepcopy(ready)
        run["evidence"]["approval"]["artifact"] = "src/other.py"
        cases.append(run)
        run = copy.deepcopy(ready)
        run["evidence"]["approval"]["actor"] = "agent"
        cases.append(run)
        run = copy.deepcopy(ready)
        run["evidence"]["checks"][checks_for("feature")[0]]["outcome"] = "not_verified"
        cases.append(run)

        for malformed in cases:
            before = copy.deepcopy(malformed)
            with self.subTest(malformed=malformed.get("state")):
                with self.assertRaises(WorkflowError):
                    transition(malformed, "revise", updated_artifact="src/fixed.py")
                self.assertEqual(before, malformed)


class ArtifactInvalidationTests(unittest.TestCase):
    def test_new_artifact_clears_checks_and_returns_to_building(self):
        run = pass_all_checks(to_verifying(create("feature", "src/old.py", 5)))
        revised = transition(run, "revise", actor="agent", updated_artifact="src/new.py")
        self.assertEqual("building", revised["state"])
        self.assertEqual("src/new.py", revised["artifact"])
        self.assertEqual(5, revised["revision"])
        self.assertIsNone(revised["blocked_from"])
        self.assertEqual("src/new.py", revised["evidence"]["artifact"])
        self.assertEqual(5, revised["evidence"]["revision"])
        self.assertIsNone(revised["evidence"]["approval"])
        for cell in revised["evidence"]["checks"].values():
            self.assertEqual({"outcome": "not_verified", "actor": None}, cell)
        with self.assertRaises(WorkflowError):
            transition(revised, "request_review")

        resubmitted = transition(revised, "submit")
        self.assertEqual("verifying", resubmitted["state"])
        self.assertEqual("src/new.py", resubmitted["artifact"])
        self.assertEqual(5, resubmitted["revision"])

    def test_update_can_be_atomic_with_start_and_submit(self):
        run = create("refactor", "src/old.py", 1)
        started = transition(run, "start", updated_artifact="src/new.py")
        self.assertEqual("building", started["state"])
        self.assertEqual("src/new.py", started["artifact"])
        self.assertEqual("src/old.py", run["artifact"])
        self.assertEqual(
            {"outcome": "not_verified", "actor": None},
            started["evidence"]["checks"][checks_for("refactor")[0]],
        )

        verifying = transition(started, "submit", updated_artifact="src/newer.py")
        self.assertEqual("verifying", verifying["state"])
        self.assertEqual("src/newer.py", verifying["artifact"])
        self.assertEqual("src/new.py", started["artifact"])
        self.assertEqual("src/newer.py", verifying["evidence"]["artifact"])
        self.assertEqual(1, verifying["revision"])

    def test_new_artifact_invalidates_old_review_and_ship_approval(self):
        review = to_review("ship", "dist/pkg", 8)
        revised = transition(review, "revise", updated_artifact="dist/pkg-rc2")
        self.assertEqual("building", revised["state"])
        self.assertIsNone(revised["evidence"]["approval"])
        for cell in revised["evidence"]["checks"].values():
            self.assertEqual("not_verified", cell["outcome"])

        ready = to_ready("ship", "dist/pkg", 8)
        self.assertEqual("ready", ready["state"])
        after = transition(ready, "revise", updated_artifact="dist/pkg-rebuilt")
        self.assertEqual("building", after["state"])
        self.assertEqual("dist/pkg-rebuilt", after["artifact"])
        self.assertEqual(8, after["revision"])
        self.assertIsNone(after["evidence"]["approval"])
        self.assertTrue(
            all(cell["outcome"] == "not_verified" for cell in after["evidence"]["checks"].values())
        )
        with self.assertRaises(WorkflowError):
            transition(after, "request_review")
        with self.assertRaises(WorkflowError):
            transition(after, "approve", actor="operator")

    def test_approval_is_scoped_to_exact_artifact_and_revision(self):
        ready = to_ready("ship", "dist/pkg", 8)
        approval = ready["evidence"]["approval"]
        self.assertEqual("dist/pkg", approval["artifact"])
        self.assertEqual(8, approval["revision"])

        # Editing a copy of the run cannot carry approval to another artifact.
        tampered = copy.deepcopy(ready)
        tampered["artifact"] = "dist/pkg-other"
        with self.assertRaises(WorkflowError):
            transition(tampered, "revise", updated_artifact="dist/pkg-third")
        tampered = copy.deepcopy(ready)
        tampered["revision"] = 9
        with self.assertRaises(WorkflowError):
            transition(tampered, "revise", updated_artifact="dist/pkg-third")


class BlockAndResumeTests(unittest.TestCase):
    def test_block_resume_round_trips_each_nonterminal_stage(self):
        planned = create("investigate", "notes/q.md", 2)
        building = transition(planned, "start")
        verifying = transition(building, "submit")
        review = to_review("investigate", "notes/q.md", 2)

        for stage, run in enumerate((planned, building, verifying, review)):
            with self.subTest(stage=stage):
                blocked = transition(run, "block", actor="agent")
                self.assertEqual("blocked", blocked["state"])
                self.assertEqual(run["state"], blocked["blocked_from"])
                self.assertEqual(run["evidence"], blocked["evidence"])
                with self.assertRaises(WorkflowError):
                    transition(blocked, "block")
                resumed = transition(blocked, "resume", actor="host")
                self.assertEqual(run["state"], resumed["state"])
                self.assertIsNone(resumed["blocked_from"])
                self.assertEqual(run["evidence"], resumed["evidence"])

    def test_revise_from_blocked_clears_block_and_evidence(self):
        from_planned = transition(create("feature", "a.py", 1), "block")
        revised = transition(from_planned, "revise", updated_artifact="b.py")
        self.assertEqual("planned", revised["state"])
        self.assertIsNone(revised["blocked_from"])

        blocked = transition(
            pass_all_checks(to_verifying(create("feature", "a.py", 1))),
            "block",
        )
        revised = transition(blocked, "revise", updated_artifact="b.py")
        self.assertEqual("building", revised["state"])
        self.assertIsNone(revised["blocked_from"])
        self.assertTrue(
            all(cell["outcome"] == "not_verified" for cell in revised["evidence"]["checks"].values())
        )


class JudgeVerdictTests(unittest.TestCase):
    def verdict(self, **overrides):
        record = {"artifact": "src/example.py", "revision": 4, "decision": "pass",
                  "report_digest": "a" * 64, "reviewed_version": 2, "recorded_by": "operator"}
        record.update(overrides)
        return record

    def test_judge_record_shape_and_scope_are_strict(self):
        self.assertEqual("pass", workflow._judge_decision(self.verdict(), "src/example.py", 4))
        bad_records = [
            None, [], "pass", {key: value for key, value in self.verdict().items() if key != "decision"},
            {**self.verdict(), "extra": True}, self.verdict(artifact="other.py"),
            self.verdict(revision=5), self.verdict(revision=True), self.verdict(recorded_by="agent"),
            self.verdict(recorded_by="host"), self.verdict(reviewed_version=0),
            self.verdict(reviewed_version=-1), self.verdict(reviewed_version=True),
            self.verdict(report_digest="A" * 64), self.verdict(report_digest="a" * 63),
            self.verdict(report_digest="g" * 64), self.verdict(report_digest=None),
            self.verdict(decision="approved"), self.verdict(decision=None),
        ]
        for record in bad_records:
            with self.subTest(record=record), self.assertRaises(WorkflowError):
                workflow._judge_decision(record, "src/example.py", 4)

    def test_operator_verdict_gates_approval_and_negative_verdicts_block_resume(self):
        review = to_review("feature")
        for actor in ("agent", "host"):
            with self.subTest(actor=actor), self.assertRaisesRegex(WorkflowError, "Only an operator"):
                transition(review, "record_judge_verdict", actor=actor, judge_verdict=self.verdict())
        with self.assertRaisesRegex(WorkflowError, "Invalid judge verdict record"):
            transition(review, "record_judge_verdict", actor="operator", judge_verdict=None)
        passed = transition(review, "record_judge_verdict", actor="operator", judge_verdict=self.verdict())
        self.assertEqual("review", passed["state"])
        self.assertEqual(self.verdict(), passed["evidence"]["judge_verdict"])
        self.assertIsNone(passed["evidence"]["approval"])
        self.assertEqual("ready", transition(passed, "approve", actor="operator")["state"])
        with self.assertRaisesRegex(WorkflowError, "only be recorded once"):
            transition(passed, "record_judge_verdict", actor="operator", judge_verdict=self.verdict())
        with self.assertRaisesRegex(WorkflowError, "Judge verdict data"):
            transition(passed, "approve", actor="operator", judge_verdict=self.verdict())

        for decision in ("rework", "stop"):
            with self.subTest(decision=decision):
                blocked = transition(review, "record_judge_verdict", actor="operator",
                                     judge_verdict=self.verdict(decision=decision))
                self.assertEqual(("blocked", "review"), (blocked["state"], blocked["blocked_from"]))
                self.assertEqual(decision, blocked["evidence"]["judge_verdict"]["decision"])
                with self.assertRaisesRegex(WorkflowError, "only be recorded once"):
                    transition(blocked, "record_judge_verdict", actor="operator",
                               judge_verdict=self.verdict(decision="pass"))
                with self.assertRaisesRegex(WorkflowError, "negative judge verdict"):
                    transition(blocked, "resume", actor="operator")
                with self.assertRaisesRegex(WorkflowError, "cannot approve"):
                    transition(blocked, "approve", actor="operator")
                if decision == "stop":
                    with self.assertRaisesRegex(WorkflowError, "archive it"):
                        transition(blocked, "revise", updated_artifact="other.py")
                else:
                    revised = transition(blocked, "revise", updated_artifact="other.py")
                    self.assertEqual("building", revised["state"])
                    self.assertNotIn("judge_verdict", revised["evidence"])


if __name__ == "__main__":
    unittest.main()