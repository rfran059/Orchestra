"""Versioned major plans and the owning chat's delegation hold."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from . import review_judge
from .projects import ProjectsDirectory, scaffold
from .session_controls import check_session_id
from .storage import Refused
from .workflow_store import _single_review


_MAX_PLAN_BYTES = 12_000
_ROUTING_OFF = "Orchestra routing is off in this session. Use /orchestra routing on to enable it."
_SCHEMA = """CREATE TABLE IF NOT EXISTS major_plan (
    session_id TEXT PRIMARY KEY, version TEXT, body TEXT, judge TEXT,
    approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN (0,1)))"""
_PROJECT_SCHEMA = """CREATE TABLE IF NOT EXISTS major_project (
    session_id TEXT PRIMARY KEY, directory TEXT NOT NULL,
    scaffolded INTEGER NOT NULL CHECK(scaffolded IN (0,1)))"""


def _project(conn, owner):
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='major_project'").fetchone():
        return None
    row = conn.execute("SELECT directory, scaffolded FROM major_project WHERE session_id=?", (owner,)).fetchone()
    return {"directory": row[0], "scaffolded": bool(row[1])} if row else None


def _review_text(plan):
    project = plan.get("project")
    return f"Projects directory target: {project['directory']}\n\n{plan['text']}" if project else plan["text"]


class MajorPlans:
    def __init__(self, state):
        self.state = state
        self.controls = state.session_controls

    def _get(self, conn, owner):
        if conn is None or not conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='major_plan'"
        ).fetchone():
            return None
        row = conn.execute("SELECT version, body, judge, approved FROM major_plan WHERE session_id=?",
                           (owner,)).fetchone()
        if row is None:
            return None
        version, text, judge, approved = row
        plan = {"version": version, "text": text, "judge": json.loads(judge) if judge else None,
                "approved": bool(approved), "judge_required": self.controls.enabled(conn, owner, "gates")}
        if project := _project(conn, owner):
            plan["project"] = project
        return {**plan, "ready": self._hold(plan) is None}

    @staticmethod
    def _hold(plan):
        if plan is None:
            return None
        if plan["version"] is None:
            return "Major-project intake is pending. Finish the task list and design questions, then freeze the draft."
        judge = plan["judge"]
        if plan["judge_required"] and (not judge or judge["decision"] != "pass"):
            return "The current plan needs a passing Workflow Judge review before chat approval."
        if not plan["approved"]:
            return "The current plan needs your approval in this chat before work starts. Use /orchestra plan to see it."
        return None

    @staticmethod
    def _match(plan, version):
        if plan is None:
            raise Refused("No active major-project plan in this session.")
        if not version or plan["version"] != version:
            raise Refused("The plan changed or is not yet drafted. Read the current plan version.")
        return plan

    @classmethod
    def _execution_hold(cls, plan):
        if reason := cls._hold(plan):
            return reason
        project = plan.get("project") if plan else None
        if project and not project["scaffolded"]:
            return "Run plan_scaffold for the approved version before work starts."
        return None

    def _require_enabled(self, conn, owner):
        if not self.controls.enabled(conn, owner, "orchestration"):
            raise Refused("Orchestra is off in this session. Use /orchestra on to continue planning.")

    def status(self, owner):
        owner = check_session_id(owner)
        with self.controls.transaction() as conn:
            return self._get(conn, owner)

    def work_hold(self, owner):
        owner = check_session_id(owner)
        with self.controls.transaction() as conn:
            return self._work_hold(conn, owner)

    def _work_hold(self, conn, owner):
        if not self.controls.enabled(conn, owner, "orchestration"):
            return "Orchestra is off in this session. Use /orchestra on to start new work."
        return self._execution_hold(self._get(conn, owner))

    def delegation_hold(self, owner):
        owner = check_session_id(owner)
        with self.controls.transaction() as conn:
            return self._delegation_hold(conn, owner)

    def _delegation_hold(self, conn, owner):
        # Routing alone does not need a plan. An existing approval or scaffold hold still applies.
        if hold := self._execution_hold(self._get(conn, owner)):
            return hold
        return None if self.controls.enabled(conn, owner, "routing") else _ROUTING_OFF

    @contextmanager
    def routing_admission(self, owner):
        """Pin the chat's settings while a new Orchestra admission is counted."""
        if not owner:
            raise Refused("Orchestra routing requires trusted session context from a compatible Hermes host.")
        owner = check_session_id(owner)
        with self.controls.transaction() as conn:
            if hold := self._delegation_hold(conn, owner):
                raise Refused(hold)
            yield

    def begin(self, owner):
        owner = check_session_id(owner)
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            conn.execute(_SCHEMA)
            conn.execute("INSERT INTO major_plan(session_id) VALUES (?) ON CONFLICT DO NOTHING", (owner,))

    @contextmanager
    def goal_intake(self, owner, text):
        """Keep the approved plan stable across the host's native goal creation."""
        owner = check_session_id(owner)
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            plan = self._get(conn, owner)
            hold = self._execution_hold(plan)
            if not hold and plan and text not in plan["text"]:
                hold = "The approved plan does not contain this exact goal contract. Revise the plan before creating it."
            yield hold

    def draft(self, owner, text, *, project_name=None):
        owner = check_session_id(owner)
        if (not isinstance(text, str) or len(text) > _MAX_PLAN_BYTES or not text.strip()
                or len(text.encode("utf-8")) > _MAX_PLAN_BYTES
                or any(not ch.isprintable() and ch not in "\n\t\r" for ch in text)):
            raise Refused("Supply the complete nonempty plan as text, up to 12,000 UTF-8 bytes.")
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            conn.execute(_SCHEMA)
            current = self._get(conn, owner)
            project = (current or {}).get("project")
            previous = project["directory"] if project else None
            directory = (str(ProjectsDirectory(self.state).destination(project_name, conn=conn))
                         if project_name is not None else previous)
            if current is not None and current["text"] == text and directory == previous:
                return current
            conn.execute("INSERT INTO major_plan VALUES (?, ?, ?, NULL, 0) "
                         "ON CONFLICT(session_id) DO UPDATE SET version=excluded.version, body=excluded.body, "
                         "judge=NULL, approved=0", (owner, uuid4().hex, text))
            if directory is not None:
                conn.execute(_PROJECT_SCHEMA)
                conn.execute("INSERT INTO major_project VALUES (?,?,0) ON CONFLICT(session_id) DO UPDATE SET "
                             "directory=excluded.directory, scaffolded=0", (owner, directory))
            return self._get(conn, owner)

    def scaffold(self, owner, version):
        owner = check_session_id(owner)
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            plan = self._match(self._get(conn, owner), version)
            if reason := self._hold(plan):
                raise Refused(reason)
            if not (project := plan.get("project")):
                raise Refused("This plan has no new project directory.")
            result = scaffold(Path(project["directory"]))
            conn.execute("UPDATE major_project SET scaffolded=1 WHERE session_id=?", (owner,))
            return result

    def _judge_input(self, conn, owner, version):
        self._require_enabled(conn, owner)
        plan = self._match(self._get(conn, owner), version)
        if not plan["judge_required"]:
            raise Refused("Judge gates are off in this session. Present the draft directly for chat approval.")
        if plan["judge"]:
            raise Refused("This version already has a Judge result. Revise the plan if it needs changes.")
        return plan

    def judge(self, owner, version, *, invoke, main, authorize):
        owner = check_session_id(owner)
        with _single_review(self.controls.path, "major-plan:" + owner):
            with self.controls.transaction() as conn:
                plan = self._judge_input(conn, owner, version)
                routing = self.controls.enabled(conn, owner, "routing")
            revision, policy = self.state.read_policy_snapshot()
            text = _review_text(plan)
            digest = sha256(text.encode("utf-8")).hexdigest()

            def require_current():
                with self.controls.transaction() as conn:
                    self._judge_input(conn, owner, version)
                if self.state.read_policy_snapshot()[0] != revision:
                    raise Refused("The Judge policy changed. Reopen the current plan review.")

            def confirm(bindings):
                require_current()
                return authorize(digest, bindings)

            def send(binding, messages, timeout):
                require_current()
                return invoke(binding, messages, timeout)

            report = review_judge.evaluate_plan(policy, text, routing=routing, invoke=send, main=main, authorize=confirm)
            require_current()
            with self.controls.transaction(write=True) as conn:
                self._judge_input(conn, owner, version)
                conn.execute("UPDATE major_plan SET judge=?, approved=0 WHERE session_id=?", (json.dumps(report), owner))
                return self._get(conn, owner)

    def approve(self, owner, version):
        """Only the host's in-chat command adapter calls this method."""
        owner = check_session_id(owner)
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            plan = self._match(self._get(conn, owner), version)
            was_approved = plan["approved"]
            plan["approved"] = True
            if reason := self._hold(plan):
                raise Refused(reason)
            conn.execute("UPDATE major_plan SET approved=1 WHERE session_id=?", (owner,))
            return not was_approved

    def finish(self, owner, version):
        """Close an approved plan only; planning cannot be cleared by the agent."""
        owner = check_session_id(owner)
        with self.controls.transaction(write=True) as conn:
            self._require_enabled(conn, owner)
            plan = self._match(self._get(conn, owner), version)
            if reason := self._execution_hold(plan):
                raise Refused(reason)
            conn.execute("DELETE FROM major_plan WHERE session_id=?", (owner,))
            if plan.get("project"):
                conn.execute("DELETE FROM major_project WHERE session_id=?", (owner,))


def display_plan(plan):
    if plan is None:
        return "No active major-project plan in this session."
    if plan["version"] is None:
        return "Major-project intake is open. Task list and design questions come before the draft."
    version = plan["version"]
    judge = plan["judge"]
    if not plan["judge_required"]:
        review = "Not required (Judge gates off)."
    elif judge:
        review = f"{judge['decision']} — {judge['reason']}"
    else:
        review = "Pending."
    hold = MajorPlans._hold(plan)
    if hold is None:
        next_step = MajorPlans._execution_hold(plan) or "Approved; continue within this chat's routing settings."
    elif not plan["judge_required"] or (judge and judge["decision"] == "pass"):
        next_step = f"To approve this exact version, enter `/orchestra plan approve {version}` in this chat."
    else:
        next_step = hold
    return f"**Major-project plan `{version}`**\n\n{_review_text(plan)}\n\n**Workflow Judge:** {review}\n{next_step}"
