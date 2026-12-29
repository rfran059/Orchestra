"""Exhaustive state/action matrix and invariant hardening for pure workflow rules."""

import copy
import unittest

from engine.workflow import STATES, WorkflowError, catalog, create, transition


def checks_for(workflow_id):
    return list(next(item["checks"] for item in catalog() if item["id"] == workflow_id))


def pass_all(run, actor="host"):
    for check_id in checks_for(run["workflow"]):
        run = transition(run, "record_check", actor=actor, check=check_id, outcome="pass")
    return run


def verifying(workflow_id="feature"):
    run = create(workflow_id, "artifact-a", 1)
    return transition(transition(run, "start"), "submit")


def to_review():
    return transition(pass_all(verifying()), "request_review")


def to_ready():
    return transition(to_review(), "approve", actor="operator")


class RunShapeInvariantTests(unittest.TestCase):
    def test_extra_top_level_run_key_is_rejected(self):
        for state in ("planned", "ready"):
            run = create("feature", "a", 1) if state == "planned" else to_ready()
            tampered = copy.deepcopy(run)
            tampered["extra"] = "smuggled"
            before = copy.deepcopy(tampered)
            with self.subTest(state=state), self.assertRaises(WorkflowError):
                transition(tampered, "revise", updated_artifact="b")
            self.assertEqual(before, tampered)

    def test_planned_and_building_cannot_carry_revoked_or_foreign_not_verified_evidence(self):
        planned = create("feature", "a", 1)
        for actor in ("host", "agent", "operator", "unknown", 7):
            run = copy.deepcopy(planned)
            run["evidence"]["checks"][checks_for("feature")[0]]["actor"] = actor
            with self.subTest(actor=actor), self.assertRaises(WorkflowError):
                transition(run, "start")
        built = transition(planned, "start")
        for actor in ("host", "agent", "operator"):
            run = copy.deepcopy(built)
            run["evidence"]["checks"][checks_for("feature")[0]]["actor"] = actor
            with self.subTest(state="building", actor=actor), self.assertRaises(WorkflowError):
                transition(run, "submit")
        blocked = transition(planned, "block")
        blocked["evidence"]["checks"][checks_for("feature")[0]]["actor"] = "host"
        with self.assertRaises(WorkflowError):
            transition(blocked, "resume")

    def test_evidence_cell_and_approval_shapes_are_exact(self):
        partial = verifying()
        check_id = checks_for("feature")[0]
        cells = [
            {"outcome": "not_verified"},
            {"outcome": "not_verified", "actor": None, "extra": 1},
            {"outcome": "pass", "actor": "agent"},
            {"outcome": "pass", "actor": "host", "extra": 1},
            {"outcome": None, "actor": None},
            {"outcome": ["pass"], "actor": "host"},
            {"outcome": "pass", "actor": ["host"]},
            {"outcome": "pass"},
        ]
        for cell in cells:
            run = copy.deepcopy(partial)
            run["evidence"]["checks"][check_id] = cell
            with self.subTest(cell=cell), self.assertRaises(WorkflowError):
                transition(run, "request_review")
        ready = to_ready()
        invalid_approvals = [
            None, [], "approved",
            {"actor": "operator", "artifact": ready["artifact"], "revision": 1},
            {"actor": "operator", "artifact": ready["artifact"], "revision": 1, "decision": "approved", "extra": 1},
            {"actor": "host", "artifact": ready["artifact"], "revision": 1, "decision": "approved"},
            {"actor": "operator", "artifact": "other", "revision": 1, "decision": "approved"},
            {"actor": "operator", "artifact": ready["artifact"], "revision": 2, "decision": "approved"},
            {"actor": "operator", "artifact": ready["artifact"], "revision": True, "decision": "approved"},
            {"actor": "operator", "artifact": ready["artifact"], "revision": 1, "decision": "rejected"},
            {"actor": "operator", "artifact": ready["artifact"], "revision": 1, "decision": "approved "},
        ]
        for approval in invalid_approvals:
            tampered = copy.deepcopy(ready)
            tampered["evidence"]["approval"] = approval
            with self.subTest(approval=approval), self.assertRaises(WorkflowError):
                transition(tampered, "revise", updated_artifact="b")

    def test_evidence_and_run_containers_require_exact_shapes(self):
        base = verifying()
        variants = []
        for key in ("artifact", "revision", "checks", "approval"):
            run = copy.deepcopy(base)
            del run["evidence"][key]
            variants.append(run)
        run = copy.deepcopy(base)
        run["evidence"]["extra"] = None
        variants.append(run)
        for value in (None, [], "checks"):
            run = copy.deepcopy(base)
            run["evidence"]["checks"] = value
            variants.append(run)
        for key in ("workflow", "artifact", "revision", "state", "evidence", "blocked_from"):
            run = copy.deepcopy(base)
            del run[key]
            variants.append(run)
        for value in (None, [], "bugfix", 1):
            run = copy.deepcopy(base)
            run["workflow"] = value
            variants.append(run)
        for value in ("", "   ", 1, None, ["a"]):
            run = copy.deepcopy(base)
            run["artifact"] = value
            variants.append(run)
        for value in (-1, True, 1.0, "1", None):
            run = copy.deepcopy(base)
            run["revision"] = value
            variants.append(run)
        for value in ("done", None, ["planned"]):
            run = copy.deepcopy(base)
            run["state"] = value
            variants.append(run)
        for value in (False, [], "x"):
            run = copy.deepcopy(base)
            run["evidence"] = value
            variants.append(run)
        for run in variants:
            before = copy.deepcopy(run)
            with self.subTest(run=repr(run)[:90]), self.assertRaises(WorkflowError):
                transition(run, "block")
            self.assertEqual(before, run)

    def test_state_specific_evidence_couplings(self):
        ready = to_ready()
        review = to_review()
        blocked_from_review = transition(review, "block")
        blocked_from_review["evidence"]["checks"][checks_for("feature")[0]]["outcome"] = "not_verified"
        with self.assertRaises(WorkflowError):
            transition(blocked_from_review, "resume")
        ready_without_pass = copy.deepcopy(ready)
        ready_without_pass["evidence"]["checks"][checks_for("feature")[1]]["outcome"] = "fail"
        with self.assertRaises(WorkflowError):
            transition(ready_without_pass, "revise", updated_artifact="b")
        review_with_fail = copy.deepcopy(review)
        review_with_fail["evidence"]["checks"][checks_for("feature")[1]]["outcome"] = "fail"
        with self.assertRaises(WorkflowError):
            transition(review_with_fail, "approve", actor="operator")
        blocked_invalid = transition(create("feature", "a", 1), "block")
        blocked_invalid["blocked_from"] = "blocked"
        with self.assertRaises(WorkflowError):
            transition(blocked_invalid, "resume")
        ready_with_flag = copy.deepcopy(ready)
        ready_with_flag["blocked_from"] = "review"
        with self.assertRaises(WorkflowError):
            transition(ready_with_flag, "revise", updated_artifact="b")


class TransitionMatrixTests(unittest.TestCase):
    def _runs(self):
        planned = create("feature", "a", 1)
        building = transition(planned, "start")
        verifying_partial = transition(building, "submit")
        verifying_full = pass_all(verifying_partial)
        review = transition(verifying_full, "request_review")
        ready = transition(review, "approve", actor="operator")
        blocked_planned = transition(planned, "block")
        blocked_building = transition(building, "block")
        blocked_verifying = transition(verifying_partial, "block")
        blocked_review = transition(review, "block")
        return {
            "planned": (planned, {"start", "block", "revise"}),
            "building": (building, {"submit", "block", "revise"}),
            "verifying": (verifying_partial, {"record_check", "complete", "block", "revise"}),
            "verifying_full": (verifying_full, {"record_check", "request_review", "complete", "block", "revise"}),
            "review": (review, {"approve", "complete", "block", "revise"}),
            "ready": (ready, {"revise"}),
            "complete": (transition(verifying_partial, "complete"), {"revise"}),
            "blocked_planned": (blocked_planned, {"resume", "revise"}),
            "blocked_building": (blocked_building, {"resume", "revise"}),
            "blocked_verifying": (blocked_verifying, {"resume", "revise"}),
            "blocked_review": (blocked_review, {"resume", "revise"}),
        }

    def test_complete_state_action_allow_matrix(self):
        actions = {
            "start": {}, "submit": {}, "block": {}, "resume": {},
            "request_review": {}, "complete": {}, "revise": {"updated_artifact": "b"},
            "record_check": {"actor": "host", "check": checks_for("feature")[0], "outcome": "pass"},
            "approve": {"actor": "operator"},
        }
        for label, (run, allowed) in self._runs().items():
            for action, kwargs in actions.items():
                with self.subTest(state=label, action=action):
                    before = copy.deepcopy(run)
                    if action in allowed:
                        result = transition(run, action, **kwargs)
                        self.assertIsNot(result, run)
                        self.assertIn(result["state"], STATES)
                    else:
                        with self.assertRaises(WorkflowError):
                            transition(run, action, **kwargs)
                    self.assertEqual(before, run)

    def test_all_actions_reject_bad_argument_types_without_mutation(self):
        run = verifying()
        check_id = checks_for("feature")[0]
        cases = [
            (None, {}), ([], {}), (1, {}), ("unknown", {}),
            ("block", {"actor": None}), ("block", {"actor": []}),
            ("block", {"check": "x"}), ("block", {"outcome": "pass"}), ("block", {"updated_artifact": "b"}),
            ("start", {"actor": "agent"}), ("record_check", {"actor": "agent", "check": check_id, "outcome": "pass"}),
            ("record_check", {"actor": "agent", "check": check_id, "outcome": "fail"}),
            ("record_check", {"actor": "agent", "check": check_id, "outcome": "ok"}),
            ("record_check", {"actor": "agent", "check": check_id, "outcome": ["pass"]}),
            ("record_check", {"actor": "host", "check": [], "outcome": "pass"}),
            ("record_check", {"actor": "host", "check": "missing", "outcome": "pass"}),
            ("record_check", {"actor": "host", "check": check_id, "outcome": None}),
            ("record_check", {"actor": "host", "check": check_id, "outcome": "pass", "updated_artifact": "b"}),
            ("revise", {"updated_artifact": ""}), ("revise", {"updated_artifact": "   "}),
            ("revise", {"updated_artifact": "artifact-a"}),
            ("revise", {"updated_artifact": 1}), ("revise", {"updated_artifact": None}),
            ("request_review", {"check": check_id}), ("approve", {"actor": "operator", "outcome": "pass"}),
        ]
        for action, kwargs in cases:
            before = copy.deepcopy(run)
            with self.subTest(action=action, kwargs=kwargs), self.assertRaises(WorkflowError):
                transition(run, action, **kwargs)  # type: ignore[arg-type]
            self.assertEqual(before, run)

    def test_agent_block_resume_and_revise_preserve_or_clear_evidence_by_source(self):
        planned = create("feature", "a", 1)
        blocked_planned = transition(planned, "block", actor="agent")
        self.assertEqual("planned", blocked_planned["blocked_from"])
        revised = transition(blocked_planned, "revise", actor="agent", updated_artifact="b")
        self.assertEqual(("planned", None, "b", "b"),
                         (revised["state"], revised["blocked_from"], revised["artifact"],
                          revised["evidence"]["artifact"]))
        partial = verifying()
        blocked_verify = transition(partial, "block", actor="agent")
        self.assertEqual("verifying", blocked_verify["blocked_from"])
        resumed = transition(blocked_verify, "resume", actor="agent")
        self.assertEqual(("verifying", None, partial["evidence"]),
                         (resumed["state"], resumed["blocked_from"], resumed["evidence"]))
        failed = transition(partial, "record_check", actor="host", check=checks_for("feature")[0], outcome="fail")
        self.assertEqual("blocked", failed["state"])
        resumed_failed = transition(failed, "resume", actor="operator")
        self.assertEqual("verifying", resumed_failed["state"])
        self.assertEqual("fail", resumed_failed["evidence"]["checks"][checks_for("feature")[0]]["outcome"])
        with self.assertRaises(WorkflowError):
            transition(resumed_failed, "request_review")

    def test_ready_and_review_can_revise_but_never_block_ready(self):
        ready = to_ready()
        revised = transition(ready, "revise", updated_artifact="new")
        self.assertEqual(("building", None, "new", None),
                         (revised["state"], revised["blocked_from"], revised["artifact"],
                          revised["evidence"]["approval"]))
        with self.assertRaises(WorkflowError):
            transition(ready, "block")
        review = to_review()
        blocked = transition(review, "block")
        self.assertEqual(("blocked", "review"), (blocked["state"], blocked["blocked_from"]))
        resumed = transition(blocked, "resume")
        self.assertEqual("review", resumed["state"])
        approved = transition(resumed, "approve", actor="operator")
        self.assertEqual("ready", approved["state"])

    def test_agent_cannot_overwrite_or_downgrade_trusted_check_evidence(self):
        from engine import workflow as wf
        spec = next(entry for entry in wf.catalog() if entry["id"] == "feature")
        check_id = spec["checks"][0]
        run = wf.create("feature", "a" * 64, 1)
        run = wf.transition(run, "start")
        run = wf.transition(run, "submit")
        passed = wf.transition(run, "record_check", actor="operator", check=check_id, outcome="pass")
        for outcome in ("not_verified", "blocked"):
            with self.subTest(outcome=outcome), self.assertRaises(WorkflowError):
                wf.transition(passed, "record_check", actor="agent", check=check_id, outcome=outcome)
        with self.assertRaises(WorkflowError):
            wf.transition(passed, "record_check", actor="agent", check=check_id, outcome="fail")
        with self.assertRaises(WorkflowError):
            wf.transition(passed, "record_check", actor="agent", check=check_id, outcome="pass")
        blocked = wf.transition(passed, "block")
        self.assertEqual("blocked", blocked["state"])
        self.assertEqual("verifying", passed["state"])
        self.assertEqual("pass", passed["evidence"]["checks"][check_id]["outcome"])

    def test_same_artifact_revision_is_never_replaced_or_rebound(self):
        for state in ("planned", "building", "verifying", "review", "ready", "blocked"):
            run = {"planned": self._runs()["planned"][0], "building": self._runs()["building"][0],
                   "verifying": self._runs()["verifying"][0], "review": self._runs()["review"][0],
                   "ready": self._runs()["ready"][0], "blocked": self._runs()["blocked_verifying"][0]}[state]
            before = copy.deepcopy(run)
            with self.assertRaises(WorkflowError):
                transition(run, "revise", updated_artifact=run["artifact"])
            self.assertEqual(before, run)
            self.assertEqual(run["revision"], transition(run, "revise", updated_artifact="changed")["revision"])


if __name__ == "__main__":
    unittest.main()
