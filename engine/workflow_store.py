"""Atomic workflow transitions over the same policy revision shown in Desktop."""

import json
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from threading import Lock
from uuid import uuid4

from . import review_judge, workflow
from .policy import integer
from .storage import Conflict, Refused, stored_object

AGENT_ACTIONS = frozenset({"start", "submit", "request_review", "complete", "block", "resume", "revise"})
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_ARTIFACT = re.compile(r"[0-9a-f]{64}")
_MAX_RUNS = 1_000
_MAX_RUNS_PER_OWNER = 100
_MAX_VERSION = 2**53 - 1
_QUEUE_PAGE_SIZE = 30
_QUEUE_NEEDS = ("stale_policy", "pending_checks", "judge_verdict", "approval", "blocked")
_QUEUE_FIELDS = ("id", "version", "workflow", "state", "revision", "blocked_from")
_HISTORY_LIMIT = 20
_HISTORY_ACTIONS = AGENT_ACTIONS | {"create", "record_check", "record_judge_verdict", "approve"}
_GATES_OFF = "Judge gates are off in this session. Use /orchestra gates on to allow Workflow Judge reviews."
_REVIEW_LOCK, _REVIEWS = vars(sys).setdefault("_hermes_orchestra_active_reviews", (Lock(), set()))


class WorkflowRunNotFound(Refused):
    """A run is absent or not visible to the caller."""


@contextmanager
def _single_review(path, run_id):
    """Refuse a duplicate within the gateway, including during an API remount."""
    key = path.resolve(), run_id
    with _REVIEW_LOCK:
        if key in _REVIEWS:
            raise Conflict("The Orchestra Workflow Judge is already running for this run.")
        _REVIEWS.add(key)
    try:
        yield
    finally:
        with _REVIEW_LOCK:
            _REVIEWS.remove(key)


def _can_archive(run, stale):
    return stale or run["state"] in {"complete", "ready", "blocked"}


def _needs_operator(run, stale, mode):
    """Project operator-attention blockers without exposing evidence or authority."""
    if stale:
        return ["stale_policy"]
    state = run["state"]
    if state == "verifying":
        pending = any(cell["outcome"] != "pass" for cell in run["evidence"]["checks"].values())
        return ["pending_checks"] if pending else []
    if state == "review":
        if mode == "required" and not _judge_passed(run):
            return ["judge_verdict"]
        return ["approval"]
    if state == "blocked":
        return ["blocked"]
    return []


def _judge_passed(run):
    verdict = run["evidence"].get("judge_verdict", {})
    return verdict.get("recorded_by") == "workflow_judge" and verdict.get("decision") == "pass"


def _digest(value):
    if not isinstance(value, str) or not _ARTIFACT.fullmatch(value):
        raise Refused("Provide a lowercase 64-character SHA-256 digest for the artifact.")
    return value


class WorkflowStore:
    NEEDS_CODES = _QUEUE_NEEDS

    def __init__(self, state):
        self.state = state

    @staticmethod
    def _owner(owner):
        if (not isinstance(owner, str) or not 1 <= len(owner) <= 256 or owner != owner.strip()
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in owner)):
            raise Refused("A Hermes session is required for workflow updates.")
        return owner

    def _gates_enabled(self, owner):
        return self.state.session_controls.read(owner)["gates"]

    @classmethod
    def _lookup_row(cls, conn, run_id, owner=None):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise WorkflowRunNotFound("Workflow run not found.")
        if owner is not None and owner != cls._owner(owner):
            raise WorkflowRunNotFound("Workflow run not found.")
        row = conn.execute("SELECT owner,version,body FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None or (owner is not None and row["owner"] != owner):
            raise WorkflowRunNotFound("Workflow run not found.")
        return row

    @classmethod
    def _lookup(cls, conn, run_id, owner=None):
        return cls._stored_row(cls._lookup_row(conn, run_id, owner), run_id)

    @classmethod
    def _stored_row(cls, row, run_id):
        try:
            cls._owner(row["owner"])
            if type(row["version"]) is not int or not 1 <= row["version"] <= _MAX_VERSION:
                raise ValueError
            body = workflow.validate_run(stored_object(row["body"], "Stored workflow run is invalid."))
            _digest(body["artifact"])
            verdict = body["evidence"].get("judge_verdict")
            if verdict is not None and verdict["reviewed_version"] >= row["version"]:
                raise ValueError
        except (TypeError, ValueError):
            raise Refused("Stored workflow run is invalid.") from None
        return {**body, "id": run_id, "version": row["version"]}

    def operator_queue(self, *, state=None, workflow_name=None, run_id=None, cursor=None, needs=None):
        """Read live run summaries across the profile after caller admission.

        The unsigned cursor is an exclusive run ID bound in descending ID order,
        not a timestamp or a promise of a frozen snapshot across requests.
        Filtering by an operator need is applied before paging.
        """
        if state is not None and (not isinstance(state, str) or state not in workflow.STATES):
            raise Refused("Choose a known workflow state.")
        if workflow_name is not None and (not isinstance(workflow_name, str) or
                not any(item["id"] == workflow_name for item in workflow.catalog())):
            raise Refused("Choose a known workflow name.")
        if needs is not None and (not isinstance(needs, str) or needs not in _QUEUE_NEEDS):
            raise Refused("Choose a known operator need.")
        for label, value in (("run ID", run_id), ("queue cursor", cursor)):
            if value is not None and (not isinstance(value, str) or not _RUN_ID.fullmatch(value)):
                raise Refused(f"Supply a lowercase 32-character hexadecimal {label}.")

        page = {"runs": []}
        try:
            self.state.path.stat()
        except FileNotFoundError:
            return page
        with closing(self.state._connect_read_only()) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            if not self.state._schema(conn, initialize=False):
                return page
            revision, policy = self.state._policy(conn)
            rows = conn.execute(
                "SELECT id,owner,version,body FROM runs "
                "WHERE (:cursor IS NULL OR id < :cursor) "
                "AND (:run_id IS NULL OR id = :run_id) "
                "AND (:state IS NULL OR json_extract(body, '$.state') = :state) "
                "AND (:workflow IS NULL OR json_extract(body, '$.workflow') = :workflow) "
                "ORDER BY id DESC LIMIT :limit",
                {"cursor": cursor, "run_id": run_id, "state": state, "workflow": workflow_name,
                 "limit": _MAX_RUNS if needs is not None else _QUEUE_PAGE_SIZE + 1},
            ).fetchall()
            for row in rows:
                if not isinstance(row["id"], str) or not _RUN_ID.fullmatch(row["id"]):
                    raise Refused("Stored workflow run is invalid.")
                run = self._stored_row(row, row["id"])
                summary = {key: run[key] for key in _QUEUE_FIELDS}
                stale = run["revision"] != revision
                summary["policy_stale"] = stale
                mode = (review_judge.mode(policy, run["workflow"])
                        if not stale and run["state"] == "review" else "off")
                if mode == "required" and not self._gates_enabled(row["owner"]):
                    mode = "off"
                summary["needs_operator"] = _needs_operator(run, stale, mode)
                if needs is not None and needs not in summary["needs_operator"]:
                    continue
                if len(page["runs"]) == _QUEUE_PAGE_SIZE:
                    page["next_cursor"] = page["runs"][-1]["id"]
                    break
                page["runs"].append(summary)
        return page

    def get(self, run_id, *, owner=None):
        with self.state.transaction() as conn:
            result = self._lookup(conn, run_id, owner)
            revision, _ = self.state._policy(conn)
            return {**result, "policy_stale": result["revision"] != revision}

    def operator_detail(self, run_id):
        """Read the run, actions and recent history from one snapshot."""
        with self.state.transaction() as conn:
            try:
                row = self._lookup_row(conn, run_id)
                run = self._stored_row(row, run_id)
            except WorkflowRunNotFound:
                return None
            revision, policy = self.state._policy(conn)
            stale = run["revision"] != revision
            actions = workflow.operator_actions(run) if not stale and run["version"] < _MAX_VERSION else []
            if actions and run["state"] == "review":
                mode = review_judge.mode(policy, run["workflow"])
                enabled = self._gates_enabled(row["owner"])
                if not enabled:
                    actions = [action for action in actions if action != "record_judge_verdict"]
                elif "record_judge_verdict" in actions and mode != "off":
                    actions.insert(0, "run_workflow_judge")
                if enabled and mode == "required":
                    actions = [action for action in actions if action != "record_judge_verdict"
                               and (action != "approve" or _judge_passed(run))]
            if _can_archive(run, stale):
                actions.append("archive")
            return {"run": {**run, "policy_stale": stale, "allowed_actions": actions},
                    "history": self._history(conn, run)}

    @staticmethod
    def _history(conn, run):
        rows = conn.execute(
            "SELECT id,at,detail FROM events WHERE kind='workflow' "
            "AND (CASE WHEN json_valid(detail) THEN json_extract(detail, '$.id') END)=? "
            "ORDER BY id DESC LIMIT ?", (run["id"], _HISTORY_LIMIT),
        )
        entries = []
        try:
            for row in rows:
                detail = stored_object(row["detail"], "Stored workflow history is invalid.")
                action, state = detail["action"], detail["state"]
                version, artifact = detail.get("version"), detail.get("artifact")
                if action not in _HISTORY_ACTIONS or state not in workflow.STATES or detail["workflow"] != run["workflow"]:
                    return None
                if version is not None:
                    integer(version, "workflow history version", 1, run["version"])
                if artifact is not None:
                    _digest(artifact)
                entries.append({"id": row["id"], "at": row["at"], "action": action, "state": state,
                                "version": version, "artifact": artifact})
        except (KeyError, TypeError, ValueError):
            return None
        return {"entries": entries, "partial": not entries or entries[-1]["action"] != "create"}

    def begin(self, owner, name, artifact):
        owner = self._owner(owner)
        artifact = _digest(artifact)
        with self.state.transaction(write=True) as conn:
            if conn.execute("SELECT COUNT(*) FROM runs WHERE owner=?", (owner,)).fetchone()[0] >= _MAX_RUNS_PER_OWNER:
                raise Refused("This session has reached its workflow run quota. Archive a terminal run from the operator CLI.")
            if conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] >= _MAX_RUNS:
                raise Refused("Workflow store is full. Archive terminal runs from the operator CLI.")
            revision, _ = self.state._policy(conn)
            run = workflow.create(name, artifact, revision)
            run_id = uuid4().hex
            conn.execute("INSERT INTO runs VALUES(?,?,1,?)", (run_id, owner, json.dumps(run)))
            self._event(conn, run_id, run, "create", version=1, artifact=artifact)
        return {**run, "id": run_id, "version": 1}

    def agent_step(self, owner, run_id, version, action, *, artifact=None):
        if not isinstance(action, str) or action not in AGENT_ACTIONS:
            raise Refused("This action is reserved for the operator or is not supported.")
        if artifact is not None:
            _digest(artifact)
        return self._step(run_id, version, action, "agent", owner=self._owner(owner), artifact=artifact)

    def operator_step(self, run_id, version, action, *, artifact, check=None, outcome=None, verdict=None):
        if action not in ("record_check", "record_judge_verdict", "approve"):
            raise Refused("Choose an operator evidence or approval action.")
        artifact = _digest(artifact)
        return self._step(run_id, version, action, "operator", check=check, outcome=outcome, artifact=artifact, verdict=verdict)

    def run_judge(self, run_id, version, artifact, artifact_text, *, invoke, main):
        version = integer(version, "workflow version", 1, _MAX_VERSION - 1)
        artifact = _digest(artifact)
        if type(run_id) is not str or not _RUN_ID.fullmatch(run_id):
            raise WorkflowRunNotFound("No matching workflow run.")
        with _single_review(self.state.path, run_id):
            return self._review_and_record(run_id, version, artifact, artifact_text, invoke, main)

    def session_judge(self, owner, run_id, version, artifact, artifact_text, *, invoke, main, authorize):
        if not callable(authorize):
            raise Refused("Artifact disclosure requires active-session authorization.")
        owner = self._owner(owner)
        version = integer(version, "workflow version", 1, _MAX_VERSION - 1)
        artifact = _digest(artifact)
        self.get(run_id, owner=owner)
        with _single_review(self.state.path, run_id):
            return self._review_and_record(run_id, version, artifact, artifact_text, invoke, main,
                                           owner=owner, authorize=authorize)

    def _judge_input(self, run_id, version, artifact, owner):
        with self.state.transaction() as conn:
            row = self._lookup_row(conn, run_id, owner)
            run = self._stored_row(row, run_id)
            revision, policy = self.state._policy(conn)
            if revision != run["revision"] or version != run["version"] or artifact != run["artifact"]:
                raise Conflict("Workflow or policy changed; read the latest run before requesting review.")
            if "judge_verdict" in run["evidence"]:
                raise Refused("A judge report has already been recorded.")
            if not self._gates_enabled(row["owner"]):
                raise Refused(_GATES_OFF)
        return run, policy, row["owner"]

    def _review_and_record(self, run_id, version, artifact, artifact_text, invoke, main, *, owner=None, authorize=None):
        run, policy, workflow_owner = self._judge_input(run_id, version, artifact, owner)

        def confirm(bindings):
            self._judge_input(run_id, version, artifact, owner)
            if authorize(bindings) is not True:
                return False
            self._judge_input(run_id, version, artifact, owner)
            return True

        # The Dashboard request carries no session ID. Bind to the run's stored owner, not the focused tab.
        main_for_run = (lambda: main(workflow_owner)) if owner is None else main
        verdict = review_judge.evaluate(policy, run, artifact_text, invoke=invoke, main=main_for_run,
                                        authorize=confirm if owner is not None else None)
        return self._step(run_id, version, "record_judge_verdict", "host", owner=owner, artifact=artifact, verdict=verdict)

    def _step(self, run_id, version, action, actor, *, owner=None, check=None, outcome=None, artifact=None, verdict=None):
        version = integer(version, "workflow version", 1, 2**53 - 2)
        with self.state.transaction(write=True) as conn:
            row = self._lookup_row(conn, run_id, owner)
            run = self._stored_row(row, run_id)
            revision, policy = self.state._policy(conn)
            if run["version"] != version:
                raise Conflict("Workflow changed; read the latest version before retrying.")
            if run["revision"] != revision:
                raise Conflict("Workflow was created under an older policy. Start a new run with fresh evidence.")
            if actor in ("operator", "host") and artifact != run["artifact"]:
                source = "Operator" if actor == "operator" else "Workflow Judge"
                raise Conflict(f"{source} evidence is for a different artifact.")
            mode = review_judge.mode(policy, run["workflow"])
            if action in ("complete", "approve", "record_judge_verdict") and not self._gates_enabled(row["owner"]):
                if action == "record_judge_verdict":
                    raise Refused(_GATES_OFF)
                mode = "off"
            if action == "complete" and mode == "required" and not _judge_passed(run):
                raise Refused("This workflow requires a passing Orchestra Workflow Judge review before completion.")
            if mode == "required" and ((action == "approve" and not _judge_passed(run))
                                       or (action == "record_judge_verdict" and actor != "host")):
                raise Refused("This workflow requires a passing Orchestra Workflow Judge review before approval.")
            del run["id"], run["version"]
            judge_record = None
            if action == "record_judge_verdict":
                expected = {"decision", "report_digest", "judge"} if actor == "host" else {"decision", "report_digest"}
                if type(verdict) is not dict or verdict.keys() != expected:
                    raise Refused("Supply the exact report evidence for this review.")
                judge_record = {**verdict, "artifact": artifact, "revision": revision,
                                "reviewed_version": version,
                                "recorded_by": "workflow_judge" if actor == "host" else "operator"}
            updated = workflow.transition(run, action, actor=actor, check=check, outcome=outcome,
                                          updated_artifact=artifact if actor == "agent" else None, judge_verdict=judge_record)
            conn.execute("UPDATE runs SET version=?,body=? WHERE id=?", (version + 1, json.dumps(updated), run_id))
            changed_artifact = updated["artifact"] if updated["artifact"] != run["artifact"] else None
            self._event(conn, run_id, updated, action, version=version + 1, artifact=changed_artifact)
        return {**updated, "id": run_id, "version": version + 1}

    def archive(self, run_id, version, *, artifact=None):
        version = integer(version, "workflow version", 1, _MAX_VERSION)
        if artifact is not None:
            artifact = _digest(artifact)
        with self.state.transaction(write=True) as conn:
            run = self._lookup(conn, run_id)
            revision, _ = self.state._policy(conn)
            if run["version"] != version:
                raise Conflict("Workflow changed before archive.")
            if artifact is not None and artifact != run["artifact"]:
                raise Conflict("Archive is for a different artifact.")
            stale = run["revision"] != revision
            if not _can_archive(run, stale):
                raise Refused("Only complete, ready or blocked runs, or runs created under a stale policy, can be archived.")
            conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
            conn.execute(
                "UPDATE events SET detail=json_remove(detail, '$.version', '$.artifact') WHERE kind='workflow' "
                "AND (CASE WHEN json_valid(detail) THEN json_extract(detail, '$.id') END)=?", (run_id,),
            )
            self._event(conn, run_id, run, "archive")
            return {**run, "policy_stale": stale}

    def archive_marker(self, run_id):
        """Confirm absence and a retained archive event in the same read transaction."""
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            return None
        with self.state.transaction() as conn:
            if conn.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone() is not None:
                return None
            row = conn.execute(
                "SELECT detail FROM events WHERE kind='workflow' AND json_extract(detail, '$.id')=? "
                "AND json_extract(detail, '$.action')='archive' ORDER BY id DESC LIMIT 1", (run_id,),
            ).fetchone()
            if row is None:
                return None
            event = stored_object(row["detail"], "Stored workflow archive event is invalid.")
            return {key: event[key] for key in ("id", "workflow", "state", "action")}

    def _event(self, conn, run_id, run, action, *, version=None, artifact=None):
        detail = {"id": run_id, "workflow": run["workflow"], "state": run["state"], "action": action}
        if version is not None:
            detail["version"] = version
        if artifact is not None:
            detail["artifact"] = artifact
        self.state._event(conn, int(self.state.clock()), "workflow", detail)
