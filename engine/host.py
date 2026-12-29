"""Minimal Hermes adapter; provider credentials and execution stay with the host."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import stat

from agent.delegation_provider import DelegationProvider, DelegationRouteError
from hermes_constants import get_hermes_home, mkdir_under_hermes_home

from .arguments import attachment_directive
from .major_plan import MajorPlans
from .policy import ALIAS, EFFORTS, MODEL, PROVIDER, ROLES, PolicyError, alias_catalog, valid_identifier
from .projects import ProjectsDirectory, _directory as _project_directory, _root as _project_root
from .state import AdmissionLimitRefused, BoundProviderGuard, BoundStartProposal, Conflict, MODEL_CHOICE, Refused, State

_PROPOSAL_FIELDS = ("revision", "role", "alias", "selector", "model", "reasoning_effort")
_PROPOSAL_KEYS = frozenset(_PROPOSAL_FIELDS)
_PROPOSAL_OPTIONAL = frozenset({"parallel", "provider_guard", "execution_profile", "execution_root"})
_WORK_MODES = {"web_scout": "web", "repo_scout": "repo_read"}
_TEXT_ONLY_PROFILE = "no_tools"
_BOUND_PROFILES = frozenset((*_WORK_MODES.values(), _TEXT_ONLY_PROFILE))
_BASALT_PROOF = "orchestra-basalt-residency-v1"
_GENERIC_ENGINE_PROOF = "orchestra-resident-engine-generic-v1"
_PROVIDER_GUARD_PROOF = "orchestra-provider-guard-distinct-models-v1"
_SESSION_SCOPE = "_orchestra_session_id"


def _split_scope(document):
    if type(document) is not dict:
        return None, document
    return document.get(_SESSION_SCOPE), {key: value for key, value in document.items() if key != _SESSION_SCOPE}


def _bound_provider_guard(raw):
    if type(raw) is dict and raw.keys() == {"check_availability", "limit"}:
        availability, limit = raw["check_availability"], raw["limit"]
        if (type(availability) is bool and (availability or limit is not None)
                and (limit is None or (type(limit) is int and 1 <= limit <= 1_000_000))):
            return BoundProviderGuard(availability, limit)
    raise DelegationRouteError("Invalid bound-start provider guard.")


def _bound_execution(proposal):
    """Accept host-returned execution scope without changing the bound proposal key."""
    root = proposal.get("execution_root")
    if "execution_profile" not in proposal:
        if root is not None:
            raise DelegationRouteError("Invalid bound-start proposal.")
        if _worker_authority_supported():
            raise DelegationRouteError("Orchestra requires a scoped worker execution profile on this Hermes host.")
        return
    if not _worker_authority_supported():
        raise DelegationRouteError("This Hermes host does not support worker work modes; no worker was started and parent tools were not inherited.")
    profile = proposal["execution_profile"]
    if type(profile) is not str or profile not in _BOUND_PROFILES:
        raise DelegationRouteError("Invalid bound-start proposal.")
    if profile == _TEXT_ONLY_PROFILE:
        if "execution_root" in proposal or not _worker_no_tools_supported():
            raise DelegationRouteError("Invalid text-only worker proposal or unsupported Hermes host.")
    elif profile == "web":
        if root is not None:
            raise DelegationRouteError("Invalid bound-start proposal.")
    elif (type(root) is not str or not 1 <= len(root) <= 2048 or root != root.strip()
          or not root.isprintable()):
        raise DelegationRouteError("Invalid bound-start proposal.")


def _bound_proposal(proposal):
    if type(proposal) is not dict or not _PROPOSAL_KEYS <= proposal.keys() <= (_PROPOSAL_KEYS | _PROPOSAL_OPTIONAL):
        raise DelegationRouteError("Invalid bound-start proposal.")
    revision, role, alias, selector, model, effort = (proposal[field] for field in _PROPOSAL_FIELDS)
    parallel = proposal.get("parallel")
    if (type(revision) is not int or not 0 <= revision < 2**63
            or type(role) is not str or (role not in ROLES and role != MODEL_CHOICE)
            or type(alias) is not str or not valid_identifier(alias, ALIAS)
            or type(selector) is not str or not valid_identifier(selector, PROVIDER)
            or not selector.startswith("custom:") or selector != selector.lower()
            or type(model) is not str or not valid_identifier(model, MODEL)
            or (effort is not None and (type(effort) is not str or effort not in EFFORTS))
            or ("parallel" in proposal and (type(parallel) is not int or not 0 <= parallel <= 1_000_000))):
        raise DelegationRouteError("Invalid bound-start proposal.")
    _bound_execution(proposal)
    guard = _bound_provider_guard(proposal["provider_guard"]) if "provider_guard" in proposal else None
    return BoundStartProposal(revision, role, alias, selector, model, effort, parallel, guard)


def _worker_authority_supported():
    try:
        from agent.subagents.worker_authority import WORKER_AUTHORITY_V1
    except ImportError:
        return False
    return WORKER_AUTHORITY_V1 is True


def _worker_no_tools_supported():
    try:
        from agent.subagents.worker_authority import WORKER_AUTHORITY_NO_TOOLS_V1
    except ImportError:
        return False
    return WORKER_AUTHORITY_NO_TOOLS_V1 is True


def _requested_work_mode(task):
    if type(task) is not dict or "work_mode" not in task:
        return None
    mode = task["work_mode"]
    if type(mode) is not str or mode not in _WORK_MODES:
        raise DelegationRouteError("Choose work_mode web_scout or repo_scout; no worker was started.")
    return mode


def _approved_project_root(store, session):
    plan = MajorPlans(store).status(session) if session else None
    project = (plan or {}).get("project") or {}
    raw = project.get("directory")
    if not plan or not plan["approved"] or not project.get("scaffolded") or not raw:
        raise DelegationRouteError(
            "repo_scout requires this chat's approved and scaffolded project directory; no worker was started.")
    try:
        root = _project_root(raw)
        _project_directory(root)
        ProjectsDirectory(store)._protect(root)
        home = Path(get_hermes_home())
        if root.resolve().is_relative_to(home.resolve()):
            raise Refused("repo_scout project root must remain outside the Hermes profile.")
    except Refused as exc:
        raise DelegationRouteError(str(exc)) from None
    return str(root)


def _scoped_execution(store, session, work_mode):
    if work_mode is None:
        if not _worker_authority_supported():
            return None  # Pre-authority hosts retain the existing non-scoped protocol.
        if not _worker_no_tools_supported():
            raise DelegationRouteError(
                "This Hermes host lacks the text-only worker profile. Select an explicit work_mode or work in the parent chat.")
        return {"execution_profile": _TEXT_ONLY_PROFILE}
    if not _worker_authority_supported():
        raise DelegationRouteError(
            "This Hermes host does not support worker work modes; no worker was started and parent tools were not inherited.")
    profile = _WORK_MODES[work_mode]
    if profile == "repo_read":
        return {"execution_profile": profile, "execution_root": _approved_project_root(store, session)}
    return {"execution_profile": profile}


def _bound_attestation(attestation):
    if type(attestation) is not list or len(attestation) != 3 or any(type(value) is not str for value in attestation):
        raise DelegationRouteError("Invalid bound-start attestation.")
    return tuple(attestation)


def _receipt_document(receipt):
    return {"attempt_id": receipt.attempt_id, "at": receipt.at, "newly_recorded": receipt.newly_recorded}


def _is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _supports_parallel_slots():
    try:
        from agent.subagents.session_slots import PARALLEL_SLOTS_V1
    except ImportError:
        return False
    return PARALLEL_SLOTS_V1 is True


def delegation_settings():
    """Publish the same Hermes resolver used at launch; never a policy default."""
    try:
        from agent.subagents.config import _get_max_concurrent_children
    except ImportError:
        cap = None
    else:
        cap = _get_max_concurrent_children()
    return {"max_concurrent_children": cap, "session_slots": _supports_parallel_slots()}


def _bound_start_enabled():
    from agent.subagents.config import _load_config
    from agent.subagents.routes import bound_start_required

    return bound_start_required(_load_config(), "orchestra")


def _parallel_policy_enabled():
    return _supports_parallel_slots() and _bound_start_enabled()


def _provider_policy_enabled():
    try:
        from agent.subagents.bound_start import PROVIDER_GUARD_DISTINCT_MODELS_V1, PROVIDER_GUARD_V1
    except ImportError:
        return False
    return PROVIDER_GUARD_V1 is True and PROVIDER_GUARD_DISTINCT_MODELS_V1 is True and _bound_start_enabled()


def provider_guard_supported():
    return _provider_policy_enabled()


def observe_provider(selector):
    """Read only the named provider inventory; expose neither binding nor models."""
    if not provider_guard_supported():
        return "unknown"
    from agent.subagents.orchestra_provider_readiness import get_model_inventory
    from hermes_cli.config import load_config_readonly
    from hermes_cli.runtime_provider_custom import bind_direct_named_child

    try:
        # Binding needs an exact-model-shaped value, but an inventory GET does not send it.
        binding = bind_direct_named_child(load_config_readonly(), selector, "provider-health")
        status, _ = get_model_inventory(binding)
    except (OSError, ValueError):
        return "unknown"
    return status


def profile_state():
    home = get_hermes_home()
    data_root = home / "plugin-data"
    directory = data_root / "orchestra"
    for component in (data_root, directory):
        if _is_link(component):
            raise Refused("Orchestra's data directory must not use links, junctions, or reparse points.")
    try:
        within_profile = directory.resolve().is_relative_to(home.resolve())
    except (OSError, RuntimeError):
        raise Refused("Orchestra's data directory could not be resolved.") from None
    if not within_profile:
        raise Refused("Orchestra's data directory must remain inside its Hermes profile.")
    path = directory / "state.sqlite3"
    for candidate in (path, Path(f"{path}-journal"), Path(f"{path}-wal"), Path(f"{path}-shm")):
        if _is_link(candidate):
            raise Refused("Orchestra's database and sidecar files must not use links, junctions, or reparse points.")
    return State(path, make_directory=mkdir_under_hermes_home, parallel_slots=_parallel_policy_enabled(),
                 provider_guard=_provider_policy_enabled())


def profile_projects():
    return ProjectsDirectory(profile_state())


class OrchestraProvider(DelegationProvider):
    name = "orchestra"
    summary = "Orchestra: main model picks a rated alias under worker-slot limits."

    def __init__(self, store=None):
        self._store = store

    def _catalog(self):
        """Only active, configured aliases; state reads never initialize or write."""
        try:
            with self._admission_state() as store:
                _, policy = store.read_policy_snapshot()
        except (DelegationRouteError, PolicyError, Refused, sqlite3.Error, OSError, json.JSONDecodeError):
            return []
        # Tool definitions describe eligible aliases; chat activation is checked on admission.
        return alias_catalog({**policy, "enabled": True})

    def session_routing_v1(self):
        """Marker detected by Hermes's routing adapter; not a tool parameter."""

    def worker_authority_v1(self):
        """Keep bound proposals scoped on an authority-capable Hermes host."""

    def task_parameters(self, config):
        lines = self._catalog()
        names = [line.split(" · ", 1)[0] for line in lines]
        choice = {"type": "string", "description": (
            "Choose one alias by description, intelligence, speed (0-999; higher is stronger/faster). "
            "No fallback; unknown, disabled, held, or over-limit refuses.")}
        if names:
            choice["enum"] = names
            choice["description"] += "\n" + "\n".join(lines)
        else:
            choice["description"] += " No routable alias is listed now."
        default_mode = "Default: text only. " if _worker_no_tools_supported() else "Choose a mode. "
        return {
            "alias": choice,
            "min_context_tokens": {"type": "integer", "description": "Context window, if known."},
            "vision_required": {"type": "boolean", "description": "True for image tasks; required in host mode."},
        } | ({"work_mode": {"type": "string", "enum": ["web_scout", "repo_scout"], "description": (
            f"{default_mode}web_scout: public web; repo_scout: approved project reads. "
            "No shell, writes, skills, or connectors.")}}
            if _worker_authority_supported() else {})

    def description(self, config):
        return "Pick `alias` by fit; no fallback."

    def route_task(self, task, config):
        return self._route(task)

    def route_task_with_named_provider_lookup(self, task, lookup):
        """Use Hermes's short-lived, credential-free ownership proof for v2 admissions."""
        if not callable(lookup):
            raise DelegationRouteError("Orchestra did not receive a provider identity lookup.")
        return self._route(task, identify=lookup)

    @contextmanager
    def _admission_state(self):
        try:
            yield self._store if self._store is not None else profile_state()
        except (PolicyError, Refused, Conflict) as exc:
            raise DelegationRouteError(str(exc)) from None
        except (sqlite3.Error, OSError, json.JSONDecodeError):
            raise DelegationRouteError("Orchestra state is unavailable; no route was issued.") from None

    def propose_bound_start(self, task, lookup):
        """Internal host-only protocol; never includes runtime or credential fields."""
        session, task = _split_scope(task)
        work_mode = _requested_work_mode(task)
        with self._admission_state() as store, MajorPlans(store).routing_admission(session):
            execution = _scoped_execution(store, session, work_mode)
            try:
                proposal = store.propose_bound_start(task, identify=lookup, audit_refusal=True, session_routing=True)
            except AdmissionLimitRefused:
                return {"refusal": "admission_limit"}
        document = {field: getattr(proposal, field) for field in _PROPOSAL_FIELDS}
        if proposal.parallel is not None:
            document["parallel"] = proposal.parallel
        if proposal.provider_guard is not None:
            guard = proposal.provider_guard
            document["provider_guard"] = {"check_availability": guard.check_availability, "limit": guard.limit}
        if execution is not None:
            document.update(execution)
        return document

    def commit_bound_start(self, proposal, attempt_id, attestation):
        return self._commit_bound_start(proposal, attempt_id, attestation, observe=False)

    def commit_bound_start_observed_v1(self, proposal, attempt_id, attestation):
        return self._commit_bound_start(proposal, attempt_id, attestation, observe=True)

    def _commit_bound_start(self, proposal, attempt_id, attestation, *, observe):
        session, proposal = _split_scope(proposal)
        candidate = _bound_proposal(proposal)
        guarded = candidate.provider_guard is not None
        if guarded:
            if type(attestation) is not list or not attestation or attestation[-1] != _PROVIDER_GUARD_PROOF:
                raise DelegationRouteError("Orchestra requires Hermes provider guard proof before admission.")
            attestation = attestation[:-1]
        # A host with the endpoint registry classifies every bound route. Older hosts
        # omit the tag on generic routes; keep the legacy name fail-closed there.
        if type(attestation) is list and len(attestation) == 4 and attestation[3] in (_BASALT_PROOF, _GENERIC_ENGINE_PROOF):
            attestation = attestation[:3]
        elif candidate.selector == "custom:basalt":
            raise DelegationRouteError("Basalt requires the Hermes pre-launch residency guard. Choose a hosted alias on this host.")
        binding = _bound_attestation(attestation)
        with self._admission_state() as store, MajorPlans(store).routing_admission(session):
            receipt = store.commit_bound_start(candidate, attempt_id, binding, track_outcome=observe,
                                               provider_guard_verified=guarded, session_routing=True)
        return _receipt_document(receipt)

    def record_bound_child_outcome_v1(self, attempt_id, disposition):
        with self._admission_state() as store:
            return store.record_bound_child_outcome(attempt_id, disposition)

    def read_bound_start_receipt(self, proposal, attempt_id, attestation):
        candidate, binding = _bound_proposal(proposal), _bound_attestation(attestation)
        with self._admission_state() as store:
            receipt = store.read_bound_start_receipt(candidate, attempt_id, binding)
        return None if receipt is None else _receipt_document(receipt)

    def _route(self, task, *, identify=None):
        session, task = _split_scope(task)
        work_mode = _requested_work_mode(task)
        with self._admission_state() as store, MajorPlans(store).routing_admission(session):
            execution = _scoped_execution(store, session, work_mode)
            selected = store.admit(task, identify=identify, refuse_unbound_basalt=True, refuse_unbound_parallel=True,
                                   session_routing=True)
        route = {"provider": selected["provider"], "model": selected["model"],
                 "label": selected["alias"], "fallback_providers": []}
        if selected["reasoning_effort"] is not None:
            route["reasoning_effort"] = selected["reasoning_effort"]
        if execution is not None:
            route.update(execution)
        return route


def flag_attachments(*, tool_name=None, args=None, session_id=None, **_):
    """Apply the chat opt-out before starting workers, then flag image tasks.

    The host passes the session ID separately from model arguments, including
    across plugin-host IPC. Don't select an alternate backend to evade an opt-out.
    Only flag images if the in-process host also exposes the pinned backend.
    """
    if tool_name != "delegate_task" or not isinstance(args, dict):
        return None
    if session_id and args.get("action") not in ("list", "stop", "steer"):
        try:
            hold = MajorPlans(profile_state()).delegation_hold(session_id)
        except (OSError, sqlite3.Error, ValueError):
            return {"action": "block", "message": "Orchestra could not verify delegation for this session."}
        if hold:
            return {"action": "block", "message": hold}
    from agent.delegation_backends import pinned_backend
    from agent.subagent_lifecycle import get_active_subagent_parent
    parent = get_active_subagent_parent()
    if parent is None:
        return None
    return attachment_directive(args) if pinned_backend(parent) == "orchestra" else None


SKILL_PATH = Path(__file__).resolve().parents[1] / "skills" / "workflow" / "SKILL.md"
