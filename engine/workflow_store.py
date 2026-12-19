"""Atomic workflow transitions over the same policy revision shown in Desktop."""

import json
import re
from uuid import uuid4

from . import workflow
from .policy import integer
from .state import Conflict, Refused

AGENT_ACTIONS = frozenset({"start", "submit", "request_review", "block", "resume", "revise"})
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_ARTIFACT = re.compile(r"[0-9a-f]{64}")
_MAX_RUNS = 1_000


def _digest(value):
    if not isinstance(value, str) or not _ARTIFACT.fullmatch(value):
        raise Refused("Provide a lowercase 64-character SHA-256 digest for the artifact.")
    return value


class WorkflowStore:
    def __init__(self, state):
        self.state = state

    @staticmethod
    def _owner(owner):
        if not isinstance(owner, str) or not 1 <= len(owner) <= 256:
            raise Refused("A Hermes session is required for workflow updates.")
        return owner

    @staticmethod
    def _lookup(conn, run_id, owner=None):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise Refused("Workflow run not found.")
        row = conn.execute("SELECT owner,version,body FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None or (owner is not None and row["owner"] != owner):
            raise Refused("Workflow run not found.")
        return {**json.loads(row["body"]), "id": run_id, "version": row["version"]}

    def get(self, run_id, *, owner=None):
        with self.state.transaction() as conn:
            result = self._lookup(conn, run_id, owner)
            revision, _ = self.state._policy(conn)
            return {**result, "policy_stale": result["revision"] != revision}

    def begin(self, owner, name, artifact):
        owner = self._owner(owner)
        artifact = _digest(artifact)
        with self.state.transaction(write=True) as conn:
            if conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] >= _MAX_RUNS:
                raise Refused("Workflow store is full. Archive terminal runs from the operator CLI.")
            revision, _ = self.state._policy(conn)
            run = workflow.create(name, artifact, revision)
            run_id = uuid4().hex
            conn.execute("INSERT INTO runs VALUES(?,?,1,?)", (run_id, owner, json.dumps(run)))
            self._event(conn, run_id, run, "create")
        return {**run, "id": run_id, "version": 1}

    def agent_step(self, owner, run_id, version, action, *, artifact=None):
        if not isinstance(action, str) or action not in AGENT_ACTIONS:
            raise Refused("This action is reserved for the operator or is not supported.")
        if artifact is not None:
            _digest(artifact)
        return self._step(run_id, version, action, "agent", owner=self._owner(owner), artifact=artifact)

    def operator_step(self, run_id, version, action, *, artifact, check=None, outcome=None):
        if action not in ("record_check", "approve"):
            raise Refused("Choose an operator evidence or approval action.")
        return self._step(run_id, version, action, "operator", check=check, outcome=outcome, artifact=artifact)

    def _step(self, run_id, version, action, actor, *, owner=None, check=None, outcome=None, artifact=None):
        version = integer(version, "workflow version", 1, 2**53 - 2)
        with self.state.transaction(write=True) as conn:
            run = self._lookup(conn, run_id, owner)
            revision, _ = self.state._policy(conn)
            if run["version"] != version:
                raise Conflict("Workflow changed; read the latest version before retrying.")
            if run["revision"] != revision:
                raise Conflict("Workflow was created under an older policy. Start a new run with fresh evidence.")
            if actor == "operator" and artifact != run["artifact"]:
                raise Conflict("Operator evidence is for a different artifact.")
            del run["id"], run["version"]
            updated = workflow.transition(run, action, actor=actor, check=check, outcome=outcome,
                                          updated_artifact=artifact if actor == "agent" else None)
            conn.execute("UPDATE runs SET version=?,body=? WHERE id=?", (version + 1, json.dumps(updated), run_id))
            self._event(conn, run_id, updated, action)
        return {**updated, "id": run_id, "version": version + 1}

    def archive(self, run_id, version):
        version = integer(version, "workflow version", 1, 2**53 - 1)
        with self.state.transaction(write=True) as conn:
            run = self._lookup(conn, run_id)
            revision, _ = self.state._policy(conn)
            if run["version"] != version:
                raise Conflict("Workflow changed before archive.")
            if run["state"] not in {"ready", "blocked"} and run["revision"] == revision:
                raise Refused("Only ready or blocked runs, or runs created under a stale policy, can be archived.")
            conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
            self._event(conn, run_id, run, "archive")
            return run

    def _event(self, conn, run_id, run, action):
        self.state._event(conn, int(self.state.clock()), "workflow", {
            "id": run_id, "workflow": run["workflow"], "state": run["state"], "action": action,
        })
