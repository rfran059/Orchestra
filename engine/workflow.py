"""Pure, deterministic workflow state rules for Orchestra.

This module owns only engineering workflow policy and evidence bookkeeping.
It performs no I/O, launches no processes, reads no clock or randomness, and
never commits, pushes, deploys, or merges anything.  ``ready`` means a reviewed
artifact is ready for a human/operator release handoff; it is never proof that
a release action happened.  There is no exploit workflow in the registry.

API
---
``catalog()``
    Return fresh metadata for the fixed playbooks:
    ``[{"id", "title", "checks": [required check IDs]}]``.
``create(workflow, artifact, revision)``
    Start a new run in ``planned`` with every required check explicitly
    ``not_verified``.  A proposal or model report is not verification.
``transition(run, action, *, actor="agent", check=None, outcome=None,
updated_artifact=None)``
    Return a new run dict; the input run and all nested values are never
    mutated.  Invalid or unauthorized operations raise ``WorkflowError``
    (a ``ValueError``) and leave the input untouched: failure is closed.

Run shape
---------
A run is JSON-compatible metadata::

    {
      "workflow": "feature",
      "artifact": "9f2c...64 lowercase hex…",
      "revision": 7,
      "state": "planned",
      "evidence": {
        "artifact": "9f2c...64 lowercase hex…",  # exact scope of this evidence
        "revision": 7,                          # exact scope of this evidence
        "checks": {
          "requirements_defined": {"outcome": "not_verified", "actor": None},
          ...                                 # one entry per required check
        },
        "approval": None                        # or an operator approval record
      },
      "blocked_from": None
    }

``artifact`` is matched by exact string equality and ``revision`` by exact
integer equality.  A new artifact or revision therefore cannot inherit old
evidence or approval.  This pure module accepts any non-empty artifact string;
the package adapter (``workflow_store``) restricts it to a lowercase
64-character SHA-256 digest.  That restriction is syntax and identity only:
it does not claim the adapter hashed any bytes or that a check ran.
``transition`` has no revision-changing action: create a new run for a new
revision.  A new ``artifact`` through ``updated_artifact`` (or ``revise``)
resets every check to ``not_verified``, clears ``approval``,
and returns to ``building`` (or stays ``planned`` before work began).  Evidence
is invalidated wholesale rather than marked stale.  No signature is invented
here; scope is bound by exact artifact digest and revision fields.

Trusted actor boundary
----------------------
The pure function cannot authenticate who is calling it.  ``actor`` is an
adapter-supplied role label controlled by a trusted boundary, never an API
token or a caller-asserted privilege:

* ``"agent"`` (default): model/worker lifecycle reports only.  It may start,
  submit, request review, block/resume, revise an artifact, and report a check
  as ``not_verified`` or ``blocked``.  It may not record ``pass``/``fail`` and
  may not approve.
* ``"host"``: trusted host-side check recorder.  It may record all four check
  outcomes and perform lifecycle actions, but may not approve.
* ``"operator"``: trusted human operator surface.  It may record checks and is
  the only actor allowed to perform human approval (``review -> ready``).

The adapter must hard-code ``actor="agent"`` on agent-facing tool calls and
must never forward an agent/user-supplied actor string.  A host check recorder
sets ``"host"`` from its own externally executed result.  The operator surface
sets ``"operator"`` only after host-authenticated operator access.  A wrapper
that passes arbitrary model-supplied actor strings to this module defeats the
policy even though this module's role checks are exact.

Check outcomes
--------------
``pass``       externally verified success, recorded only by host/operator.
``fail``       externally verified failure, recorded only by host/operator;
               moves the run to ``blocked`` (source ``verifying``).
``not_verified`` no accepted proof yet (initial value, or a host/operator
               revocation of an earlier pass); stays ``verifying``.
``blocked``    verification could not be completed; any actor may report it
               for a check while verifying, and it moves the run to ``blocked``.

Malformed outcomes, unknown checks, unknown actors, missing prerequisites,
wrong-state actions, and extra/inapplicable arguments all fail closed.

Explicit transitions
-------------------
From ``planned``:
    ``start`` [optional new artifact] -> ``building``.
From ``building``:
    ``submit`` [optional new artifact] -> ``verifying``.
From ``verifying``:
    ``record_check`` requires ``check`` (one of that workflow's fixed IDs) and
        ``outcome``; pass/not_verified stay ``verifying``; fail/blocked go to
        ``blocked`` with ``blocked_from="verifying"``.
    ``request_review`` -> ``review`` only when every required check is
        ``pass``.
From ``review``:
    ``approve`` (actor ``operator`` only) -> ``ready`` only when every check
        is ``pass``; records approval for the exact current artifact/revision.
From ``planned``, ``building``, ``verifying``, or ``review``:
    ``block`` -> ``blocked`` with ``blocked_from`` set to the source state.
From ``blocked``:
    ``resume`` -> the saved ``blocked_from`` state (failed check evidence
        remains until a host/operator replaces it).
From any valid state, including ``blocked`` and ``ready``:
    ``revise`` with a different, non-empty ``updated_artifact`` -> ``planned``
        if no work had begun (source ``planned`` or blocked-from-``planned``),
        otherwise ``building``; clears all checks and approval.

``ready`` has no completion/release action.  For ``ship`` it means only that
the operator approved this exact artifact and revision for release handoff;
no human approval is inferred from an agent call.  ``check`` and ``outcome``
are accepted only by ``record_check``; ``updated_artifact`` only by
``start``, ``submit``, and ``revise`` (with ``revise`` requiring it).

The registry is deliberately tiny: the five core engineering playbooks below.
A ``performance`` playbook is omitted because ``create`` has no baseline or
justification gate that would make "performance if justified" meaningful.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

__all__ = [
    "ACTORS",
    "OUTCOMES",
    "STATES",
    "WorkflowError",
    "catalog",
    "create",
    "transition",
]

STATES: Final[tuple[str, ...]] = (
    "planned",
    "building",
    "verifying",
    "review",
    "ready",
    "blocked",
)
ACTORS: Final[tuple[str, ...]] = ("agent", "host", "operator")
OUTCOMES: Final[tuple[str, ...]] = ("pass", "fail", "not_verified", "blocked")

_RUN_KEYS: Final[tuple[str, ...]] = (
    "workflow",
    "artifact",
    "revision",
    "state",
    "evidence",
    "blocked_from",
)
_EVIDENCE_KEYS: Final[tuple[str, ...]] = (
    "artifact",
    "revision",
    "checks",
    "approval",
)
_CELL_KEYS: Final[tuple[str, ...]] = ("outcome", "actor")
_APPROVAL_KEYS: Final[tuple[str, ...]] = (
    "actor",
    "artifact",
    "revision",
    "decision",
)
_RESUMABLE_STATES: Final[tuple[str, ...]] = (
    "planned",
    "building",
    "verifying",
    "review",
)
_ACTIONS: Final[tuple[str, ...]] = (
    "start",
    "submit",
    "record_check",
    "request_review",
    "approve",
    "block",
    "resume",
    "revise",
)
_ARTIFACT_ACTIONS: Final[tuple[str, ...]] = ("start", "submit", "revise")
_CHECK_RECORDERS: Final[tuple[str, ...]] = ("host", "operator")


class WorkflowError(ValueError):
    """Invalid, unauthorized, or out-of-order workflow operation."""


@dataclass(frozen=True, slots=True)
class _WorkflowSpec:
    id: str
    title: str
    checks: tuple[str, ...]


_WORKFLOW_SPECS: Final[tuple[_WorkflowSpec, ...]] = (
    _WorkflowSpec(
        id="investigate",
        title="Investigate",
        checks=(
            "question_scoped",
            "sources_collected",
            "findings_corroborated",
            "recommendation_recorded",
        ),
    ),
    _WorkflowSpec(
        id="feature",
        title="Feature",
        checks=(
            "requirements_defined",
            "implementation_complete",
            "tests_added",
            "tests_pass",
        ),
    ),
    _WorkflowSpec(
        id="bugfix",
        title="Bugfix",
        checks=(
            "defect_reproduced",
            "root_cause_identified",
            "regression_test_added",
            "fix_verified",
        ),
    ),
    _WorkflowSpec(
        id="refactor",
        title="Refactor",
        checks=(
            "baseline_captured",
            "scope_defined",
            "tests_pass",
            "behavior_preserved",
        ),
    ),
    _WorkflowSpec(
        id="ship",
        title="Ship readiness",
        checks=(
            "release_notes_ready",
            "release_checks_pass",
            "artifact_inventory_verified",
            "rollback_plan_ready",
        ),
    ),
)
_WORKFLOW_BY_ID: Final = MappingProxyType(
    {spec.id: spec for spec in _WORKFLOW_SPECS}
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WorkflowError(message)


def _is_nonblank_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_revision(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _fresh_evidence(
    spec: _WorkflowSpec, artifact: str, revision: int
) -> dict[str, Any]:
    return {
        "artifact": artifact,
        "revision": revision,
        "checks": {
            check_id: {"outcome": "not_verified", "actor": None}
            for check_id in spec.checks
        },
        "approval": None,
    }


def _all_passed(run: dict[str, Any]) -> bool:
    return all(
        cell["outcome"] == "pass"
        for cell in run["evidence"]["checks"].values()
    )


def _validate_cell(check_id: str, cell: Any) -> None:
    _require(
        isinstance(cell, dict) and set(cell) == set(_CELL_KEYS),
        f"check {check_id!r} evidence must contain exactly outcome and actor",
    )
    outcome = cell["outcome"]
    actor = cell["actor"]
    _require(
        isinstance(outcome, str) and outcome in OUTCOMES,
        f"check {check_id!r} has unknown outcome",
    )
    _require(
        actor is None or (isinstance(actor, str) and actor in ACTORS),
        f"check {check_id!r} has unknown actor",
    )
    if outcome == "not_verified":
        return
    _require(actor in ACTORS, f"check {check_id!r} outcome requires an actor")
    if outcome in ("pass", "fail"):
        _require(
            actor in _CHECK_RECORDERS,
            f"check {check_id!r} {outcome!r} requires host or operator",
        )


def _validate_approval(approval: Any, artifact: str, revision: int) -> None:
    if approval is None:
        return
    _require(
        isinstance(approval, dict) and set(approval) == set(_APPROVAL_KEYS),
        "approval record has an invalid shape",
    )
    _require(approval["actor"] == "operator", "approval actor must be operator")
    _require(
        approval["artifact"] == artifact and approval["revision"] == revision,
        "approval is scoped to a different artifact or revision",
    )
    _require(approval["decision"] == "approved", "approval decision is invalid")


def _validate_run(run: Any) -> _WorkflowSpec:
    """Validate every run invariant before applying another transition."""
    _require(isinstance(run, dict), "run must be a dict")
    missing = [key for key in _RUN_KEYS if key not in run]
    _require(not missing, f"run is missing required keys: {missing}")

    workflow_id = run["workflow"]
    _require(
        isinstance(workflow_id, str) and workflow_id in _WORKFLOW_BY_ID,
        "unknown workflow",
    )
    spec = _WORKFLOW_BY_ID[workflow_id]

    artifact = run["artifact"]
    _require(_is_nonblank_text(artifact), "artifact must be a non-empty string")
    revision = run["revision"]
    _require(_is_revision(revision), "revision must be a non-negative integer")

    state = run["state"]
    _require(
        isinstance(state, str) and state in STATES,
        f"unknown workflow state: {state!r}",
    )

    evidence = run["evidence"]
    _require(
        isinstance(evidence, dict) and set(evidence) == set(_EVIDENCE_KEYS),
        "evidence has an invalid shape",
    )
    _require(
        evidence["artifact"] == artifact and evidence["revision"] == revision,
        "evidence scope does not match the run artifact/revision",
    )
    checks = evidence["checks"]
    _require(isinstance(checks, dict), "evidence.checks must be a dict")
    _require(
        set(checks) == set(spec.checks),
        "evidence checks do not match the workflow's fixed check policy",
    )
    for check_id, cell in checks.items():
        _validate_cell(check_id, cell)

    approval = evidence["approval"]
    _validate_approval(approval, artifact, revision)

    blocked_from = run["blocked_from"]
    if state == "blocked":
        _require(
            blocked_from in _RESUMABLE_STATES,
            "blocked run needs a valid blocked_from state",
        )
    else:
        _require(
            blocked_from is None,
            "blocked_from is only valid while the run is blocked",
        )

    outcomes = tuple(cell["outcome"] for cell in checks.values())
    if state in ("planned", "building"):
        _require(
            all(outcome == "not_verified" for outcome in outcomes),
            "planned/building runs must not carry recorded evidence",
        )
    if state in ("review", "ready"):
        _require(
            all(outcome == "pass" for outcome in outcomes),
            "review/ready requires every required check to pass",
        )
    if state == "blocked" and blocked_from in ("planned", "building"):
        _require(
            all(outcome == "not_verified" for outcome in outcomes),
            "blocked planning/building run cannot carry recorded evidence",
        )
    if state == "blocked" and blocked_from == "review":
        _require(
            all(outcome == "pass" for outcome in outcomes),
            "blocked review run must retain all passing checks",
        )

    if state == "ready":
        _require(approval is not None, "ready requires operator approval")
    else:
        _require(approval is None, "approval is only valid in the ready state")

    return spec


def _replace_artifact(
    run: dict[str, Any], spec: _WorkflowSpec, updated_artifact: str
) -> None:
    """Replace the artifact and invalidate every piece of prior evidence."""
    run["artifact"] = updated_artifact
    run["evidence"] = _fresh_evidence(spec, updated_artifact, run["revision"])


def catalog() -> list[dict[str, Any]]:
    """Return fresh metadata for the five fixed workflow playbooks."""
    return [
        {
            "id": spec.id,
            "title": spec.title,
            "checks": list(spec.checks),
        }
        for spec in _WORKFLOW_SPECS
    ]


def create(workflow: str, artifact: str, revision: int) -> dict[str, Any]:
    """Create a planned run whose proposal is explicitly not verified."""
    _require(
        isinstance(workflow, str) and workflow in _WORKFLOW_BY_ID,
        "unknown workflow",
    )
    _require(_is_nonblank_text(artifact), "artifact must be a non-empty string")
    _require(_is_revision(revision), "revision must be a non-negative integer")
    spec = _WORKFLOW_BY_ID[workflow]
    return {
        "workflow": spec.id,
        "artifact": artifact,
        "revision": revision,
        "state": "planned",
        "evidence": _fresh_evidence(spec, artifact, revision),
        "blocked_from": None,
    }


def transition(
    run: dict[str, Any],
    action: str,
    *,
    actor: str = "agent",
    check: str | None = None,
    outcome: str | None = None,
    updated_artifact: str | None = None,
) -> dict[str, Any]:
    """Apply one explicit workflow action and return a new validated run.

    See the module docstring for the transition table, actor boundary, and
    evidence rules.  Invalid actions or arguments raise ``WorkflowError``
    without changing ``run``.
    """
    spec = _validate_run(run)
    _require(
        isinstance(action, str) and action in _ACTIONS,
        f"unknown action: {action!r}",
    )
    _require(
        isinstance(actor, str) and actor in ACTORS,
        f"unknown actor: {actor!r}",
    )

    if action == "record_check":
        _require(
            updated_artifact is None,
            "updated_artifact is only valid for start, submit, and revise",
        )
        _require(
            isinstance(check, str) and check in spec.checks,
            "check must be one of this workflow's fixed required check IDs",
        )
        _require(
            isinstance(outcome, str) and outcome in OUTCOMES,
            "outcome must be pass, fail, not_verified, or blocked",
        )
        if actor == "agent":
            _require(
                outcome in ("not_verified", "blocked"),
                "agent may only report not_verified or blocked for a check",
            )
    else:
        _require(
            check is None and outcome is None,
            "check and outcome are only valid for record_check",
        )
        if action in _ARTIFACT_ACTIONS:
            if action == "revise":
                _require(
                    updated_artifact is not None,
                    "revise requires a different updated_artifact",
                )
            if updated_artifact is not None:
                _require(
                    _is_nonblank_text(updated_artifact),
                    "updated_artifact must be a non-empty string",
                )
                _require(
                    updated_artifact != run["artifact"],
                    "updated_artifact must name a different artifact",
                )
        else:
            _require(
                updated_artifact is None,
                "updated_artifact is only valid for start, submit, and revise",
            )

    if action == "approve":
        _require(
            actor == "operator",
            "human approval requires actor='operator'",
        )

    state = run["state"]
    new_run = deepcopy(run)

    if action == "start":
        _require(state == "planned", f"cannot start from state {state!r}")
        if updated_artifact is not None:
            _replace_artifact(new_run, spec, updated_artifact)
        new_run["state"] = "building"

    elif action == "submit":
        _require(state == "building", f"cannot submit from state {state!r}")
        if updated_artifact is not None:
            _replace_artifact(new_run, spec, updated_artifact)
        new_run["state"] = "verifying"

    elif action == "record_check":
        _require(
            state == "verifying",
            f"cannot record checks from state {state!r}",
        )
        new_run["evidence"]["checks"][check] = {
            "outcome": outcome,
            "actor": actor,
        }
        if outcome in ("fail", "blocked"):
            new_run["state"] = "blocked"
            new_run["blocked_from"] = "verifying"

    elif action == "request_review":
        _require(
            state == "verifying",
            f"cannot request review from state {state!r}",
        )
        _require(
            _all_passed(new_run),
            "request_review requires every required check to pass",
        )
        new_run["state"] = "review"

    elif action == "approve":
        _require(
            state == "review",
            f"cannot approve from state {state!r}",
        )
        _require(
            _all_passed(new_run),
            "approval requires every required check to pass",
        )
        new_run["state"] = "ready"
        new_run["evidence"]["approval"] = {
            "actor": actor,
            "artifact": new_run["artifact"],
            "revision": new_run["revision"],
            "decision": "approved",
        }

    elif action == "block":
        _require(
            state in _RESUMABLE_STATES,
            f"cannot block from state {state!r}",
        )
        new_run["blocked_from"] = state
        new_run["state"] = "blocked"

    elif action == "resume":
        _require(state == "blocked", f"cannot resume from state {state!r}")
        new_run["state"] = new_run["blocked_from"]
        new_run["blocked_from"] = None

    elif action == "revise":
        # _validate_run plus the argument checks above guarantee a different
        # artifact.  Keep state after replacing evidence, using the source
        # state to decide whether work had already begun.
        revised_artifact = updated_artifact
        if revised_artifact is None:  # pragma: no cover - guarded above
            raise WorkflowError("revise requires a different updated_artifact")
        _replace_artifact(new_run, spec, revised_artifact)
        if state == "planned" or (
            state == "blocked" and run["blocked_from"] == "planned"
        ):
            new_run["state"] = "planned"
        else:
            new_run["state"] = "building"
        new_run["blocked_from"] = None

    else:  # pragma: no cover - guarded by _ACTIONS above
        raise WorkflowError(f"unknown action: {action!r}")

    _validate_run(new_run)
    return new_run
