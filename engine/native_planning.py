"""Native Hermes goal and task-list orchestration bridge (SC2/SC3).

This module never stores a goal or a task list. Native Hermes owns both:
its per-session ``/goal`` command and its ``todo_list`` tool. The bridge
classifies which native control is required, builds exact native payloads,
and reports an unsupported host truthfully instead of substituting an
Orchestra run, cron job, chat promise, or parallel task store.

Operator wording recovered from the owning session history (2026-12-29):
"tasklisk should also be mandatory if there is more than 2 steps."
So ``TASK_LIST_MIN_STEPS`` is three. Existing ``work_setup`` uses the
``multi_step`` signal for "at least two steps"; that legacy advisory is not
mutated here. Callers must pass explicit steps for the three-step decision,
and the conflicting legacy wording is reported in ``conflict``.

A host adapter is optional and must implement only native operations:
``goal_read()``, ``goal_write(text)``, ``todo_read()``, and
``todo_write(todos, merge=True)``. Stock Hermes exposes none of these goal
operations to plugins, so the bridge returns ``unsupported`` with the exact
``/goal -- ...`` command for the operator instead of claiming success.
"""

from collections.abc import Mapping
import hashlib

TASK_LIST_MIN_STEPS = 3
LEGACY_MULTI_STEP_MIN = 2
MAX_TODOS = 256
MAX_TODO_CONTENT_CHARS = 4000
VALID_TODO_STATUSES = frozenset({"pending", "in_progress", "completed", "cancelled"})
VALID_WORK_SIGNALS = ("project", "quick", "iterate", "goal", "multi_step")
INCOMPLETE_TODO_STATUSES = frozenset({"pending", "in_progress"})

TASK_LIST_CONFLICT = (
    "work_setup multi_step means at least two meaningful steps, while the latest "
    "operator wording requires a task list when there are more than two steps (3+). "
    "Existing work_setup behavior is unchanged; pass explicit steps for the "
    "three-step decision."
)


def _call(host, name):
    if host is None:
        return None
    target = host.get(name) if isinstance(host, Mapping) else getattr(host, name, None)
    return target if callable(target) else None


def _text(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be plain text.")
    if any(not ch.isprintable() and ch not in "\n\t\r" for ch in value):
        raise ValueError(f"{label} must be printable text.")
    text = " ".join(value.split())
    if not text:
        raise ValueError(f"{label} is required.")
    return text


def _goal_part(value, label):
    if isinstance(value, (list, tuple)):
        if not value:
            raise ValueError(f"{label} is required.")
        return "; ".join(_text(item, label) for item in value)
    return _text(value, label)


def validate_signals(signals):
    """Use the same work_setup signal rules without touching profile state."""
    if not isinstance(signals, list) or len(signals) > len(VALID_WORK_SIGNALS) or any(
        signal not in VALID_WORK_SIGNALS for signal in signals
    ) or len(set(signals)) != len(signals) or ("quick" in signals and "project" not in signals):
        raise ValueError("Use distinct work_setup signals from the schema; quick requires project.")
    return list(signals)


def normalize_tasks(tasks):
    """Validate and normalize native todo_list items without persisting them."""
    if not isinstance(tasks, list):
        raise ValueError("Provide the task list as a list.")
    if len(tasks) > MAX_TODOS:
        raise ValueError(f"The native task list holds at most {MAX_TODOS} items.")
    items = []
    for index, task in enumerate(tasks, start=1):
        synthesized = isinstance(task, str)
        if synthesized:
            task = {"content": task}
        if not isinstance(task, Mapping):
            raise ValueError(f"Task {index} must be text or a task object.")
        if set(task) - {"id", "content", "status", "parent"}:
            raise ValueError(f"Task {index} has unsupported fields.")
        content = _text(task.get("content"), f"Task {index} content")
        if len(content) > MAX_TODO_CONTENT_CHARS:
            raise ValueError(f"Task {index} content exceeds {MAX_TODO_CONTENT_CHARS} characters.")
        item_id = (f"orchestra-step-{hashlib.sha256(content.encode('utf-8')).hexdigest()[:24]}"
                   if synthesized else task.get("id"))
        if not isinstance(item_id, str) or not item_id.strip() or len(item_id) > 256:
            raise ValueError(f"Task {index} needs a nonempty id.")
        item_id = item_id.strip()
        status = task.get("status", "pending")
        if not isinstance(status, str) or status.strip().lower() not in VALID_TODO_STATUSES:
            raise ValueError(f"Task {index} has an invalid status.")
        item = {"id": item_id, "content": content, "status": status.strip().lower()}
        parent = task.get("parent")
        if parent is not None:
            if not isinstance(parent, str) or not parent.strip():
                raise ValueError(f"Task {index} has an invalid parent.")
            if parent.strip() != item_id:
                item["parent"] = parent.strip()
        items.append(item)
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError("Native task ids must be unique.")
    return items


def _step_count(step_count):
    if isinstance(step_count, bool) or not isinstance(step_count, int) or step_count < 0:
        raise ValueError("step_count must be a non-negative integer.")
    return step_count


def classify(signals, steps=None, step_count=None):
    """Classify native goal and task-list requirements from explicit inputs."""
    signals = validate_signals(signals)
    tasks = normalize_tasks(steps) if steps is not None else None
    if tasks is not None:
        count = len(tasks)
        if step_count is not None and _step_count(step_count) != count:
            raise ValueError("step_count does not match the supplied steps.")
    elif step_count is not None:
        count = _step_count(step_count)
    else:
        count = None
    goal_required = "goal" in signals or "iterate" in signals
    goal_reason = "explicit" if "goal" in signals else ("iterative" if "iterate" in signals else None)
    if count is not None:
        task_required = count >= TASK_LIST_MIN_STEPS
        basis = "steps"
    elif "multi_step" in signals:
        # The legacy signal proves only two or more steps, not the 3+ threshold.
        task_required = None
        basis = "legacy_multi_step_ambiguous"
    else:
        task_required = False
        basis = "signals"
    result = {
        "signals": signals,
        "goal_required": goal_required,
        "goal_reason": goal_reason,
        "task_list_required": task_required,
        "task_list_threshold": TASK_LIST_MIN_STEPS,
        "step_count": count,
        "task_list_basis": basis,
    }
    if "multi_step" in signals and (count is None or count < TASK_LIST_MIN_STEPS):
        result["conflict"] = TASK_LIST_CONFLICT
    return result


def goal_statement(*, outcome, acceptance, scope, stop_conditions):
    """Compose the native goal text with acceptance evidence and stop rules."""
    return (
        f"Outcome: {_goal_part(outcome, 'outcome')}. "
        f"Acceptance evidence: {_goal_part(acceptance, 'acceptance evidence')}. "
        f"Authorized scope: {_goal_part(scope, 'authorized scope')}. "
        f"Stop conditions: {_goal_part(stop_conditions, 'stop conditions')}."
    )


def goal_command(goal_text):
    """Exact operator command for a native Hermes goal (never a plugin flag)."""
    return "/goal -- " + _text(goal_text, "goal text")


def _active_goal_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        if "goal" not in value:
            raise ValueError("Native goal readback is missing its goal text.")
        return value["goal"]
    text = getattr(value, "goal", None)
    if text is None:
        raise ValueError("Native goal readback is missing its goal text.")
    return text


def _goal_match(left, right):
    return _text(left, "goal text") == _text(right, "goal text")


def _goal_result(*, required, reason, status, changed=False, command=None,
                 limitation=None, readback=None):
    return {
        "required": required,
        "reason": reason,
        "native": "hermes_goal",
        "status": status,
        "changed": changed,
        "command": command,
        "limitation": limitation,
        "readback": readback,
    }


def goal_decision(required, reason, goal_text=None, active_goal=None, host=None):
    """Decide create/reuse/conflict/unsupported for a native Hermes goal."""
    goal_read = _call(host, "goal_read")
    goal_write = _call(host, "goal_write")
    if not required:
        preserved = goal_read() if goal_read is not None else active_goal
        return _goal_result(required=False, reason=reason, status="not_required", readback=preserved)
    if goal_text is None:
        return _goal_result(required=True, reason=reason, status="needs_contract",
                            limitation=("Provide the goal outcome, acceptance evidence, "
                                        "authorized scope, and stop conditions; no goal was "
                                        "created or claimed."))
    text = _text(goal_text, "goal text")
    command = goal_command(text)

    source = None
    current = None
    if goal_read is not None:
        current = goal_read()
        source = "host"
    elif active_goal is not None:
        current = active_goal
        source = "provided"

    if source is not None and current is not None:
        existing = _active_goal_text(current)
        if _goal_match(existing, text):
            return _goal_result(required=True, reason=reason, status="reused", command=command,
                                readback=current)
        return _goal_result(required=True, reason=reason, status="conflict",
                            limitation=("An unrelated native goal is active in this session; "
                                        "Orchestra did not replace it. Resolve with the operator "
                                        "in the owning chat."),
                            readback=current)

    if goal_write is None:
        return _goal_result(required=True, reason=reason, status="unsupported", command=command,
                            limitation=("This Hermes host exposes no native goal write capability "
                                        "to plugins; Orchestra did not create or claim a goal. "
                                        "Enter the exact /goal command in the owning chat."))
    if source != "host":
        return _goal_result(required=True, reason=reason, status="unsupported", command=command,
                            limitation=("This Hermes host cannot safely read the active native "
                                        "goal before writing; Orchestra did not create or replace "
                                        "a goal. Enter the exact /goal command in the owning chat."))
    written = goal_write(text)
    readback = goal_read() if goal_read is not None else written
    if readback is None or not _goal_match(_active_goal_text(readback), text):
        return _goal_result(required=True, reason=reason, status="not_verified",
                            limitation=("The native goal readback did not match the requested "
                                        "goal; Orchestra is not claiming the goal is active."),
                            readback=readback)
    return _goal_result(required=True, reason=reason, status="created", changed=True,
                        command=command, readback=readback)


def ensure_host_goal(result, text, owner, ensure):
    """Project the owner host's readback result without claiming a kickoff."""
    statuses = {"created": None, "reused": None,
                "conflict": "An unrelated active or paused native goal was preserved. Resolve it in the owning chat.",
                "not_verified": "The host could not verify native goal readback. Check /goal status in the owning chat.",
                "invalid": "The host refused the goal contract. Revise it before retrying."}
    try:
        response = ensure(owner, text)
    except (OSError, RuntimeError, ValueError):
        response = None
    if isinstance(response, dict) and response.get("status") == "unsupported":
        return
    status = response.get("status") if isinstance(response, dict) else None
    if (not isinstance(status, str) or status not in statuses or response.get("kickoff_queued") is not False
            or response.get("changed") is not (status == "created")):
        status = "not_verified"
    result.update(status=status, changed=status == "created", kickoff_queued=False, limitation=statuses[status])


def task_decision(*, required, tasks=None, existing_todos=None, host=None, merge=True):
    """Validate and apply the native todo_list call, or return its exact payload."""
    if merge is not True:
        raise ValueError("The native bridge uses merge updates so incomplete steps cannot disappear.")
    normalized = normalize_tasks(tasks) if tasks is not None else None
    if not required:
        return {"required": False, "status": "not_required", "changed": False, "call": None,
                "readback": None, "retained_incomplete": [], "limitation": None}
    if normalized is None:
        raise ValueError("A native task list is required for three or more meaningful steps; "
                         "provide the steps.")
    call = {"name": "todo_list",
            "arguments": {"todos": [dict(item) for item in normalized], "merge": True}}
    todo_read = _call(host, "todo_read")
    todo_write = _call(host, "todo_write")
    if todo_read is None or todo_write is None:
        return {"required": True, "status": "native_tool_call", "changed": False, "call": call,
                "readback": None, "retained_incomplete": [],
                "limitation": ("Orchestra cannot write the native task list on this host; call the "
                               "native todo_list tool in the owning session. Read existing IDs first and "
                               "retain the status of matching tasks unless you are updating it. "
                               "No task list state was stored by Orchestra.")}
    existing = todo_read()
    prior = normalize_tasks(existing or [])
    todo_write(normalized, merge=True)
    readback = todo_read()
    after = normalize_tasks(readback or [])
    by_id = {item["id"]: item for item in after}
    for item in normalized:
        actual = by_id.get(item["id"])
        if actual is None or actual["content"] != item["content"] or actual["status"] != item["status"]:
            return {"required": True, "status": "not_verified", "changed": False, "call": call,
                    "readback": after, "retained_incomplete": [],
                    "limitation": (f"Native task readback did not preserve task {item['id']}; "
                                   "Orchestra is not claiming the update succeeded.")}
    new_ids = {item["id"] for item in normalized}
    prior_incomplete = [item["id"] for item in prior if item["status"] in INCOMPLETE_TODO_STATUSES]
    lost = [item_id for item_id in prior_incomplete
            if item_id not in new_ids and (item_id not in by_id or by_id[item_id]["status"] not in INCOMPLETE_TODO_STATUSES)]
    if lost:
        return {"required": True, "status": "not_verified", "changed": False, "call": call,
                "readback": after, "retained_incomplete": [],
                "limitation": ("Native task readback lost incomplete step(s): "
                               + ", ".join(sorted(lost)) + ". Orchestra is not claiming the update "
                               "succeeded.")}
    retained = sorted(item_id for item_id in prior_incomplete if item_id not in new_ids)
    return {"required": True, "status": "written", "changed": True, "call": call,
            "readback": after, "retained_incomplete": retained, "limitation": None}


def plan_work(signals, *, steps=None, step_count=None, goal_fields=None,
              goal_text=None, active_goal=None, host=None, existing_todos=None):
    """Return independent SC2/SC3 native decisions without mutating hidden state."""
    classification = classify(signals, steps=steps, step_count=step_count)
    if goal_fields is not None and goal_text is not None:
        raise ValueError("Supply goal_fields or goal_text, not both.")
    if goal_fields is not None:
        goal_text = goal_statement(**goal_fields)
    goal = goal_decision(
        classification["goal_required"],
        classification["goal_reason"],
        goal_text=goal_text,
        active_goal=active_goal,
        host=host,
    )
    tasks = task_decision(
        required=bool(classification["task_list_required"]),
        tasks=steps,
        existing_todos=existing_todos,
        host=host,
    )
    return {"classification": classification, "goal": goal, "task_list": tasks}
