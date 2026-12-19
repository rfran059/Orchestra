"""Translate native Hermes attachment presence to a route capability flag."""

import json

_MAX_LEGACY_TASK_BYTES = 600_000 * 2


def _legacy_tasks(value):
    if not isinstance(value, str):
        return value
    if len(value) > _MAX_LEGACY_TASK_BYTES:
        raise ValueError("Use the tasks array; the encoded batch is too large.")
    try:
        return json.loads(value)
    except (ValueError, RecursionError):
        raise ValueError("Use the tasks array, not malformed JSON text.") from None


def attachment_directive(args):
    """Return a Hermes modifier or refusal. Core still validates the native attachments."""
    try:
        tasks = _legacy_tasks(args.get("tasks"))
    except ValueError as exc:
        return {"action": "block", "message": str(exc)}
    top_images = args.get("images")
    if tasks is None or tasks == []:
        if not top_images:
            return None
        task = {key: args[key] for key in ("goal", "context", "role", "output_schema") if key in args}
        return {"action": "modify", "args": {"tasks": [{**task, "vision_required": True}]}}
    if not isinstance(tasks, list) or any(not isinstance(task, dict) for task in tasks):
        return {"action": "block", "message": "Provide a tasks array of objects."}
    revised = []
    for task in tasks:
        attached = task.get("images")
        if attached is None and len(tasks) == 1:
            attached = top_images
        revised.append({**task, "vision_required": True} if attached else task)
    return {"action": "modify", "args": {"tasks": revised}} if revised != args.get("tasks") else None
