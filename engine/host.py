"""Minimal Hermes adapter; provider credentials and execution stay with the host."""

import json
from pathlib import Path
import sqlite3

from agent.delegation_provider import DelegationProvider, DelegationRouteError
from hermes_constants import get_hermes_home, mkdir_under_hermes_home

from .arguments import attachment_directive
from .policy import ROLES, PolicyError
from .state import Refused, State


def profile_state():
    home = get_hermes_home()
    directory = home / "plugin-data" / "orchestra"
    if not directory.resolve().is_relative_to(home.resolve()):
        raise Refused("Orchestra's data directory must remain inside its Hermes profile.")
    path = directory / "state.sqlite3"
    if path.is_symlink():
        raise Refused("Orchestra's database must not be a symbolic link.")
    return State(path, make_directory=mkdir_under_hermes_home)


class OrchestraProvider(DelegationProvider):
    name = "orchestra"
    summary = "Orchestra policy: bounded role chains and rolling admission limits."

    def __init__(self, store=None):
        self._store = store

    def task_parameters(self, config):
        return {
            "agent_role": {"type": "string", "enum": list(ROLES), "description": "Orchestra routing role."},
            "alias": {"type": "string", "description": "Optional alias in the role chain; never falls back."},
            "min_context_tokens": {"type": "integer", "description": "Required configured context window, if known."},
            "vision_required": {"type": "boolean", "description": "Set true when the child receives images; required explicitly under plugins.isolation: host."},
        }

    def description(self, config):
        return "Use a short scoped brief. Missing or ineligible routes are refused."

    def route_task(self, task, config):
        try:
            selected = (self._store or profile_state()).admit(task)
        except (PolicyError, Refused) as exc:
            raise DelegationRouteError(str(exc)) from None
        except (sqlite3.Error, OSError, json.JSONDecodeError):
            raise DelegationRouteError("Orchestra state is unavailable; no route was issued.") from None
        route = {"provider": selected["provider"], "model": selected["model"],
                 "label": selected["alias"], "fallback_providers": []}
        if selected["reasoning_effort"] is not None:
            route["reasoning_effort"] = selected["reasoning_effort"]
        return route


def flag_attachments(*, tool_name=None, args=None, **_):
    """Flag image tasks only for an in-process session pinned to Orchestra.

    Hermes binds the active parent agent in the process running the turn. Under
    ``plugins.isolation: host`` this callback runs in a child process where that
    binding and the session's pinned backend are absent; guessing from saved
    config could inject this parameter into another backend's task. In that mode
    the caller must set ``vision_required: true`` explicitly.
    """
    if tool_name != "delegate_task" or not isinstance(args, dict):
        return None
    from agent.delegation_backends import pinned_backend
    from agent.subagent_lifecycle import get_active_subagent_parent
    parent = get_active_subagent_parent()
    if parent is None:
        return None
    return attachment_directive(args) if pinned_backend(parent) == "orchestra" else None


SKILL_PATH = Path(__file__).resolve().parents[1] / "skills" / "workflow" / "SKILL.md"
