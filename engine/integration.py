"""Agent workflow surface and direct operator CLI. The agent surface has no approval actions."""

import json
import sqlite3

from . import workflow
from .host import profile_state
from .state import Refused
from .workflow_store import AGENT_ACTIONS, WorkflowStore

_ARTIFACT_ACTIONS = frozenset({"start", "submit", "revise"})
_TOOL_ACTIONS = ("catalog", "get", "create", *sorted(AGENT_ACTIONS))
_TOOL_PROPERTIES = {
    "action": {"type": "string", "enum": list(_TOOL_ACTIONS)},
    "workflow": {"type": "string", "description": "Catalog ID for create."},
    "artifact": {"type": "string", "description": "Lowercase SHA-256 digest; required for create or revise."},
    "run_id": {"type": "string", "description": "Existing run ID."},
    "version": {"type": "integer", "description": "Latest run version for a transition."},
}
TOOL_SCHEMA = {
    "name": "orchestra_workflow",
    "description": "Read Orchestra's playbook catalog or track evidence-led work in this session.",
    "parameters": {"type": "object", "properties": _TOOL_PROPERTIES,
                   "required": ["action"], "additionalProperties": False},
}


def _agent_action(args, session_id):
    if not isinstance(args, dict):
        raise Refused("Unsupported workflow tool input.")
    action = args.get("action")
    if action not in _TOOL_ACTIONS:
        raise Refused("Choose an action from this tool's schema.")
    fields = {
        "catalog": (), "get": ("run_id",), "create": ("workflow", "artifact"),
    }.get(action, ("run_id", "version", "artifact") if action in _ARTIFACT_ACTIONS else ("run_id", "version"))
    if args.keys() - {"action", *fields}:
        raise Refused("Unsupported arguments for this workflow action.")
    if action == "catalog":
        return {"workflows": workflow.catalog()}
    if not session_id:
        raise Refused("A Hermes session is required to access a workflow run.")
    store = WorkflowStore(profile_state())
    if action == "get":
        return store.get(args.get("run_id"), owner=session_id)
    if action == "create":
        return store.begin(session_id, args.get("workflow"), args.get("artifact"))
    return store.agent_step(session_id, args.get("run_id"), args.get("version"), action,
                            artifact=args.get("artifact"))


def workflow_tool(args, session_id=None, **_):
    try:
        result = _agent_action(args, session_id)
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return json.dumps({"ok": False, "error": "Orchestra state is unavailable."})
    except ValueError as exc:
        return json.dumps({"ok": False, "error": str(exc)})
    return json.dumps({"ok": True, **result}, separators=(",", ":"))


def command_handler(raw_args="", **_):
    if raw_args.strip() not in ("", "status"):
        return "Use /orchestra status, or the Orchestra Desktop panel for policy editing."
    try:
        revision, policy = profile_state().get_policy()
    except (OSError, sqlite3.Error, ValueError):
        return "Orchestra state is unavailable. No defaults were substituted."
    mode = "on" if policy["enabled"] else "off"
    return f"Orchestra policy {mode} · revision {revision} · {len(policy['aliases'])} configured aliases."


def _setup(parser):
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="Show routing and workflow activity")
    for action, help_text in (("run", "Read an exact run"), ("attest", "Attest a named check"),
                              ("approve", "Approve readiness for the exact artifact"),
                              ("archive", "Remove a ready, blocked, or stale run and print its record")):
        command = sub.add_parser(action, help=help_text)
        command.add_argument("run_id")
        if action != "run":
            command.add_argument("--version", required=True, type=int)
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
        elif args.action == "run":
            result = store.get(args.run_id)
        elif args.action == "archive":
            result = store.archive(args.run_id, args.version)
        else:
            result = store.operator_step(args.run_id, args.version, "approve" if args.action == "approve" else "record_check",
                                         artifact=args.artifact, check=getattr(args, "check", None),
                                         outcome=getattr(args, "outcome", None))
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        raise SystemExit("Orchestra state is unavailable.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(result, indent=2))


def register_operator(ctx):
    ctx.register_cli_command("orchestra", "Inspect Orchestra or record local operator evidence", _setup, _operator)
