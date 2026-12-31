"""Agent workflow surface and direct operator CLI. The agent surface has no approval actions."""

import json
import logging
import os
import re
import sqlite3

from . import afk, native_planning, review_judge, workflow
from .host import flag_attachments, profile_state
from .major_plan import MajorPlans, display_plan
from .state import Refused
from .workflow_store import AGENT_ACTIONS, WorkflowStore

logger = logging.getLogger(__name__)

_RUN_ID = re.compile(r"[0-9a-f]{32}")
_MAX_SAFE = 2**53 - 1

_ARTIFACT_ACTIONS = frozenset({"start", "submit", "revise"})
_PLAN_FIELDS = {"plan_status": (), "plan_draft": ("artifact_text", "project_name"),
                "plan_judge": ("plan_version",), "plan_scaffold": ("plan_version",), "plan_finish": ("plan_version",)}
_TOOL_ACTIONS = ("catalog", "work_setup", "afk", "get", "create", "judge", *_PLAN_FIELDS, *sorted(AGENT_ACTIONS))
_WORK_SIGNALS = ("project", "quick", "iterate", "goal", "multi_step")
_TOOL_PROPERTIES = {
    "action": {"type": "string", "enum": list(_TOOL_ACTIONS)},
    "signals": {"type": "array", "description": "Setup signals.",
                "items": {"type": "string", "enum": list(_WORK_SIGNALS)}},
    "steps": {"type": "array", "description": "Steps.", "items": {"type": "string"}},
    "goal_text": {"type": "string", "description": "Goal text."},
    "workflow": {"type": "string"},
    "artifact": {"type": "string", "description": "Lowercase SHA-256; required for create/revise/judge; optional replacement artifact on start/submit (must differ; resets evidence)."},
    "artifact_text": {"type": "string", "description": "Judge, plan, or AFK text."},
    "project_name": {"type": "string", "description": "Project folder name."},
    "plan_version": {"type": "string"},
    "run_id": {"type": "string"},
    "version": {"type": "integer"},
}
TOOL_SCHEMA = {
    "name": "orchestra_workflow",
    "description": "Choose work setup, read the playbook catalog, or track evidence.",
    "parameters": {"type": "object", "properties": _TOOL_PROPERTIES,
                   "required": ["action"], "additionalProperties": False},
}


def _work_setup(signals, steps=None, goal_text=None):
    if not isinstance(signals, list) or len(signals) > len(_WORK_SIGNALS) or any(
        signal not in _WORK_SIGNALS for signal in signals
    ) or len(set(signals)) != len(signals) or ("quick" in signals and "project" not in signals):
        raise Refused("Use distinct work_setup signals from the schema; quick requires project.")
    setup = {"advisory": True,
             "agents_md": "project" in signals and "quick" not in signals,
             "agents_md_scope": "durable_repository_guidance_only",
             "goal": "iterate" in signals or "goal" in signals,
             "task_list": "multi_step" in signals}
    if steps is not None or goal_text is not None:
        native = native_planning.plan_work(signals, steps=steps, goal_text=goal_text)
        if steps is not None:
            setup["task_list"] = native["classification"]["task_list_required"]
        setup["native_planning"] = native
    return setup


def _agent_action(args, session_id, ensure_goal=None):
    if not isinstance(args, dict):
        raise Refused("Unsupported workflow tool input.")
    action = args.get("action")
    if action not in _TOOL_ACTIONS:
        raise Refused("Choose an action from this tool's schema.")
    fields = {
        "catalog": (), "work_setup": ("signals", "steps", "goal_text"), "get": ("run_id",), "create": ("workflow", "artifact"),
        "judge": ("run_id", "version", "artifact", "artifact_text"), "afk": ("artifact_text",),
        **_PLAN_FIELDS,
    }.get(action, ("run_id", "version", "artifact") if action in _ARTIFACT_ACTIONS else ("run_id", "version"))
    if args.keys() - {"action", *fields}:
        raise Refused("Unsupported arguments for this workflow action.")
    state = profile_state() if session_id else None
    if state is not None and not state.session_controls.read(session_id)["orchestration"]:
        raise Refused("Orchestra is off in this session. Use /orchestra on.")
    if action == "catalog":
        return {"workflows": workflow.catalog()}
    if action == "work_setup" and state is None:
        return _work_setup(args.get("signals"), args.get("steps"), args.get("goal_text"))
    if state is None:
        raise Refused("A Hermes session is required to access a workflow run.")
    if action == "afk":
        return afk.workflow(afk.AwayMode(state.session_controls, session_id), args.get("artifact_text"))
    if action == "work_setup":
        setup = _work_setup(args.get("signals"), args.get("steps"), args.get("goal_text"))
        if afk.AwayMode(state.session_controls, session_id).status()["active"]:
            setup["afk"] = True
        plans = MajorPlans(state)
        if setup["agents_md"]:
            plans.begin(session_id)
        native_goal = setup.get("native_planning", {}).get("goal")
        if native_goal and native_goal["command"] is not None:
            text = args["goal_text"].strip()
            with plans.goal_intake(session_id, text) as hold:
                if hold:
                    native_goal.update(status="pending_plan", changed=False, command=None,
                                       kickoff_queued=False, limitation=hold)
                elif ensure_goal is not None:
                    native_planning.ensure_host_goal(native_goal, text, session_id, ensure_goal)
        return setup
    if action in _PLAN_FIELDS:
        plans = MajorPlans(state)
        version = args.get("plan_version")
        if action == "plan_status":
            return {"plan": plans.status(session_id)}
        if action == "plan_draft":
            return {"plan": plans.draft(session_id, args.get("artifact_text"), project_name=args.get("project_name"))}
        if action == "plan_scaffold":
            return {"project": plans.scaffold(session_id, version)}
        if action == "plan_finish":
            plans.finish(session_id, version)
            return {"plan": None}
        if os.environ.get("HERMES_PLUGIN_HOST_PROCESS") == "1":
            plan = plans.status(session_id)
            if plan and plan["judge_required"] and plan["version"] == version and version:
                raise Refused(f"Hosted plan review needs in-chat disclosure consent. Ask the user to run /orchestra plan review {version}.")
        from . import review_host

        return {"plan": plans.judge(session_id, version, invoke=review_host.invoke,
                                    main=lambda: review_host.main_binding(session_id),
                                    authorize=review_host.authorize_plan_disclosure)}
    store = WorkflowStore(state)
    if action in ("create", "start"):
        if hold := MajorPlans(state).work_hold(session_id):
            raise Refused(hold)
    if action == "get":
        return store.get(args.get("run_id"), owner=session_id)
    if action == "create":
        return store.begin(session_id, args.get("workflow"), args.get("artifact"))
    if action == "judge":
        from . import review_host

        artifact = args.get("artifact")
        return store.session_judge(session_id, args.get("run_id"), args.get("version"), artifact,
                                   args.get("artifact_text"), invoke=review_host.invoke,
                                   main=lambda: review_host.main_binding(session_id),
                                   authorize=lambda bindings: review_host.authorize_disclosure(artifact, bindings))
    return store.agent_step(session_id, args.get("run_id"), args.get("version"), action,
                            artifact=args.get("artifact"))


def workflow_tool(args, session_id=None, *, ensure_goal=None, **_):
    try:
        result = _agent_action(args, session_id, ensure_goal)
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return json.dumps({"ok": False, "error": "Orchestra state is unavailable."})
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})
    return json.dumps({"ok": True, **result}, separators=(",", ":"))


def session_tool_guard(*, tool_name=None, args=None, session_id=None, **context):
    if tool_name != "clarify":
        return flag_attachments(tool_name=tool_name, args=args, session_id=session_id, **context)
    if not session_id:
        return None
    try:
        mode = afk.AwayMode(profile_state().session_controls, session_id)
        if not mode.status()["active"]:
            return None
    except (OSError, sqlite3.Error, ValueError):
        # Without a confirmed away opt-in, leave native clarification alone.
        return None
    try:
        if mode.defer(afk.clarify_items(args), only_if_active=True) is None:
            return None  # The owner switched it off before the queue write.
        message = ("AFK: clarification deferred, not answered. Continue authorized ready work. "
                   "At a hard blocker or completion, use workflow action afk with artifact_text blocked or complete; "
                   "report the returned queue in this chat.")
    except (OSError, sqlite3.Error, ValueError):
        message = ("AFK: clarification was not saved. Keep the question and try a shorter afk defer item, "
                   "or report it with the queue at the next handoff. Do not assume an answer.")
    return {"action": "block", "message": message}


_COMMAND_HELP = (
    "**Orchestra chat commands**\n"
    "- `/orchestra on|off|status|reset`: control this chat's structured workflow (default off).\n"
    "- `/orchestra routing on|off|status|reset`: control delegation in this chat (default on). Routing can use the alias table with the workflow off.\n"
    "- `/orchestra gates on|off|status|reset`: control this chat's Workflow Judge gates.\n"
    "- `/orchestra afk [status|off]`: defer questions while authorized work continues.\n"
    "- `/orchestra plan`: show the current major plan. Use `plan review VERSION` for hosted Judge consent and `plan approve VERSION` for approval.\n"
    "- `/orchestra doctor`: check this chat, policy and workflow engine without starting a worker.\n"
    "- `/orchestra catalog`: list workflows and their saved Judge modes.\n"
    "- `/orchestra help`: show these commands.\n"
    "Routing off does not switch the backend or cancel active workers. Gates off skips all Workflow Judge reviews, not verification or human approvals."
)


def _session_command(verb, feature, session_id):
    if verb == "help":
        return _COMMAND_HELP
    if verb not in {"", "status", "on", "off", "reset"}:
        return "Unknown Orchestra command. Use `/orchestra help`."
    if not session_id and verb in {"on", "off", "reset"}:
        return "Changing Orchestra controls requires a Hermes chat session. No setting was changed."
    try:
        state = profile_state()
        revision, policy = state.read_policy_snapshot()
        summary = f"Policy revision {revision} · {len(policy['aliases'])} configured aliases."
        if not session_id:
            return "Session controls unavailable: no Hermes chat session.\n" + summary
        if verb in {"on", "off", "reset"}:
            state.session_controls.set(session_id, feature, enabled=None if verb == "reset" else verb == "on")
        controls = state.session_controls.read(session_id)
    except (OSError, sqlite3.Error, ValueError):
        return "Orchestra controls are unavailable. No defaults were substituted."
    return (f"Session orchestration: {'on' if controls['orchestration'] else 'off'}\n"
            f"Session routing: {'on' if controls['routing'] else 'off'}\n"
            f"Judge gates: {'on' if controls['gates'] else 'off'}\n{summary}\n"
            "Required verification, consent, and approvals are unchanged.")


def _read_only_command(action, session_id):
    if action == "doctor":
        from .host import delegation_settings

        chat = _session_command("status", "orchestration", session_id)
        workflow_result = "passed" if workflow.check_lifecycle() else "failed"
        try:
            slots = "supported" if delegation_settings()["session_slots"] else "unverified"
        except (ImportError, OSError, ValueError):
            slots = "unverified"
        return (f"{chat}\nHost routing slots: {slots}\nWorkflow engine: {workflow_result}\n"
                "Live worker and Judge calls: not run.")
    try:
        _, policy = profile_state().read_policy_snapshot()
    except (OSError, sqlite3.Error, ValueError):
        return "Orchestra policy is unavailable; Judge modes could not be verified."
    labels = {"off": "Off", "on_demand": "On demand", "required": "Required"}
    return "Saved Judge policy (chat gate may override):\n" + "\n".join(
        f"- {row['title']} ({row['id']}): {labels[review_judge.mode(policy, row['id'])]}"
        for row in workflow.catalog())


def command_handler(raw_args="", *, session_id=None, session_key=None, ask_choice=None, inject_message=None):
    args = raw_args.strip().lower().split()
    if args in (["doctor"], ["catalog"]):
        return _read_only_command(args[0], session_id)
    if args[:1] == ["afk"]:
        try:
            mode = afk.AwayMode(profile_state().session_controls, session_id)
            return afk.command(mode, " ".join(args[1:]))
        except (OSError, sqlite3.Error, json.JSONDecodeError):
            return "Orchestra away mode is unavailable."
        except ValueError as exc:
            return str(exc)
    if args and args[0] in {"gates", "routing"}:
        return _session_command(" ".join(args[1:]), args[0], session_id)
    if args[:1] == ["plan"]:
        return _plan_command(args[1:], session_id, session_key, ask_choice, inject_message)
    return _session_command(" ".join(args), "orchestration", session_id)


def _plan_command(args, session_id, session_key, ask_choice, inject_message):
    if not session_id:
        return "This command requires a Hermes chat session. No plan was changed."
    try:
        plans = MajorPlans(profile_state())
        if not args or args == ["status"]:
            return display_plan(plans.status(session_id))
        if len(args) == 2 and args[0] == "approve" and _RUN_ID.fullmatch(args[1]):
            version = args[1]
            if not plans.approve(session_id, version):
                return f"Approved already: major-project plan `{version}`. No duplicate continuation was queued."
            reply = f"Approved major-project plan `{version}` in this chat."
            if _resume_approved_plan(inject_message, session_key, version):
                return reply + " Continuation queued."
            return reply + " This host did not queue a turn. Say ‘continue’ in this chat to resume; no new approval is needed."
        if len(args) == 2 and args[0] == "review" and _RUN_ID.fullmatch(args[1]):
            from . import review_host

            plan = plans.judge(session_id, args[1], invoke=review_host.invoke,
                               main=lambda: review_host.main_binding(session_id),
                               authorize=lambda digest, bindings: review_host.authorize_plan_choice(ask_choice, digest, bindings))
            return display_plan(plan)
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return "Orchestra plan state is unavailable. No plan was approved."
    except ValueError as exc:
        return str(exc)
    return "Use `/orchestra plan`, `/orchestra plan review VERSION`, or `/orchestra plan approve VERSION`."


def _resume_approved_plan(inject_message, session_key, version):
    if not session_key or not callable(inject_message):
        return False
    try:
        return inject_message(
            f"Major plan {version} received chat approval. Read plan_status. If that version is still current and ready, "
            "run plan_scaffold first if it has an unprepared project directory, then continue through verification without another approval prompt.",
            role="orchestra", session_key=session_key,
        ) is True
    except Exception:
        logger.warning("Hermes did not queue the approved Orchestra plan's continuation")
        return False


def _setup(parser):
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="Show routing and workflow activity")
    sub.add_parser("policy-preflight", help="Read-only check of the stored policy")
    reset = sub.add_parser("policy-reset", help="Back up and reset an unreadable stored policy")
    reset.add_argument("--revision", required=True, type=int, help="Stored revision from policy-preflight")
    reset.add_argument("--backup", required=True, help="New file path for the SQLite backup")
    sub.add_parser(
        "storage-preflight", help="Read the profile's current storage schema and cutover target",
        description="Does not initialize the store or change its contents. SQLite may use WAL sidecars. "
                    "If the current schema is 0, run 'hermes orchestra status' to initialize it, then rerun preflight.",
    )
    cutover = sub.add_parser(
        "storage-cutover", help="Back up and explicitly upgrade Orchestra storage",
        description="Run storage-preflight first. Turn off Orchestra routing and quiesce other profile writers. "
                    "This upgrades storage only; bound starts and observed outcomes require compatible Hermes host support.",
    )
    cutover.add_argument("--from-schema", required=True, type=int, help="Current schema from storage-preflight")
    cutover.add_argument("--target-schema", required=True, type=int, help="Target schema from storage-preflight")
    cutover.add_argument("--revision", required=True, type=int, help="Policy revision from storage-preflight")
    cutover.add_argument("--backup", required=True,
                         help="New file in a separate trusted local directory on the state filesystem")
    history = sub.add_parser("history", help="Read retained audit history for a run, including an archived run")
    history.add_argument("run_id")
    history.add_argument("--before", type=int, default=None, help="Return events older than this event ID")
    for action, help_text in (("run", "Read an exact run"), ("attest", "Attest a named check"),
                              ("approve", "Approve readiness for the exact artifact"),
                              ("archive", "Remove a complete, ready, blocked, or stale run and print its record")):
        command = sub.add_parser(action, help=help_text)
        command.add_argument("run_id")
        if action != "run":
            # Keep Hermes' top-level version flag separate from the run version.
            command.add_argument("--version", dest="run_version", type=int, required=True)
        if action in {"attest", "approve"}:
            command.add_argument("--artifact", required=True)
        if action == "attest":
            command.add_argument("--check", required=True)
            command.add_argument("--outcome", required=True, choices=("pass", "fail", "not_verified", "blocked"))


def _operator(args):
    try:
        state = profile_state()
        store = WorkflowStore(state)
        if args.action == "status":
            result = state.overview()
        elif args.action == "policy-preflight":
            result = state.policy_preflight()
        elif args.action == "policy-reset":
            result = state.reset_policy(args.revision, args.backup)
        elif args.action == "storage-preflight":
            result = state.storage_preflight()
        elif args.action == "storage-cutover":
            result = state.cutover_storage(args.from_schema, args.target_schema, args.revision, args.backup)
        elif args.action == "run":
            result = store.get(args.run_id)
        elif args.action == "history":
            run_id = args.run_id
            before = getattr(args, "before", None)
            if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
                raise ValueError("Supply one lowercase 32-character hexadecimal run ID.")
            if before is not None and (type(before) is not int or not 1 <= before <= _MAX_SAFE):
                raise ValueError("Supply one positive safe integer before cursor.")
            events, next_before = state.run_activity(run_id, before=before)
            result = {"ok": True, "run_id": run_id, "events": events, "next_before": next_before}
        elif args.action == "archive":
            result = store.archive(args.run_id, args.run_version)
        else:
            result = store.operator_step(args.run_id, args.run_version, "approve" if args.action == "approve" else "record_check",
                                         artifact=args.artifact, check=getattr(args, "check", None),
                                         outcome=getattr(args, "outcome", None))
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        raise SystemExit("Orchestra state is unavailable.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(result, indent=2))


def register_operator(ctx):
    ctx.register_cli_command("orchestra", "Inspect Orchestra or record local operator evidence", _setup, _operator)
