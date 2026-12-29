"""Strict policy at the state-store boundary; no I/O or implicit model routes."""

import re

from .workflow import catalog

ROLES = ("scout", "coder", "thinker", "specialist", "reviewer")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
INTELLIGENCE = ("basic", "standard", "advanced")
SPEED_CLASSES = ("fast", "balanced", "slow")
MAX_WINDOW = 2_678_400  # 31 days, including when the operator lengthens a window
ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,47}")
PROVIDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,63})?")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+@-]*(?:/[A-Za-z0-9][A-Za-z0-9_.:+@-]*)*")
ALIAS_KEYS = frozenset({"provider", "model", "vision", "context_tokens", "reasoning_effort",
                        "enabled", "availability", "parallel", "request_limit", "window_seconds",
                        "description", "intelligence", "speed", "judge_only"})
POLICY_KEYS = frozenset({"enabled", "max_parallel", "max_brief_bytes", "aliases", "roles", "review", "provider_guard"})
_PROVIDER_GUARD_KEYS = frozenset({"provider", "check_availability", "limit_enabled", "limit"})
_REVIEW_KEYS = frozenset({"mode", "primary_alias", "fallback_alias", "required_workflows"})
_REVIEW_WORKFLOWS = frozenset(row["id"] for row in catalog())
_SECRET_PREFIX = re.compile(
    r"(?:^|[^A-Za-z0-9])(?:sk-|sk_(?:live|test)_|gh[oprsu]_|github_pat_|glpat-|xox[baprs]-"
    r"|akia[0-9a-z]{16}|aiza[0-9a-z_-]{35})", re.I | re.ASCII)
# Absolute path with optional file scheme and Windows drive (RFC 8089, E.2).
_ABSOLUTE_PATH_PREFIX = re.compile(r"(?:file:)?(?:[a-z]:)?[\\/]", re.I | re.ASCII)
_ENDPOINT_PREFIX = re.compile(
    r"(?:https?|wss?|ftp|mailto):|(?:localhost|(?:[a-z0-9-]+\.)+[a-z0-9-]+):[0-9]+(?:/|\Z)",
    re.I | re.ASCII,
)


class PolicyError(ValueError):
    """An unrecognized or out-of-range setting."""


def object_fields(raw, label, keys=None):
    if type(raw) is not dict or (keys is not None and raw.keys() - keys):
        raise PolicyError(f"{label} must be an object with supported fields only.")
    return raw


def boolean(raw, label):
    if type(raw) is not bool:
        raise PolicyError(f"{label} must be a boolean.")
    return raw


def integer(raw, label, minimum, maximum):
    if type(raw) is not int or not minimum <= raw <= maximum:
        raise PolicyError(f"{label} must be an integer from {minimum} to {maximum}.")
    return raw


def valid_identifier(raw, pattern):
    """Check a route label without echoing untrusted input."""
    return (isinstance(raw, str) and len(raw) <= 192 and pattern.fullmatch(raw) is not None
            and not ("://" in raw or _ENDPOINT_PREFIX.match(raw) or _ABSOLUTE_PATH_PREFIX.match(raw)
                     or _SECRET_PREFIX.search(raw)))


def _identifier(raw, pattern, label):
    if not valid_identifier(raw, pattern):
        raise PolicyError(f"Invalid {label} identifier; provide an ID, not a URL or credential.")
    return raw


def _alias(raw):
    obj = object_fields(raw, "Alias", ALIAS_KEYS)
    effort = obj.get("reasoning_effort")
    if effort is not None and effort not in EFFORTS:
        raise PolicyError("Unsupported reasoning_effort.")
    availability = obj.get("availability", "configured")
    if availability not in ("configured", "manual"):
        raise PolicyError("availability must be configured or manual.")
    provider = _identifier(obj.get("provider"), PROVIDER, "provider")
    model = _identifier(obj.get("model"), MODEL, "model")
    if provider.lower() in {"auto", "inherit", "default"} or model.lower() in {"auto", "inherit", "default"}:
        raise PolicyError("Routes must pin a provider and model.")
    entry = {
        "provider": provider, "model": model,
        "vision": boolean(obj.get("vision", False), "vision"),
        "context_tokens": integer(obj.get("context_tokens", 32_768), "context_tokens", 1_024, 10_000_000),
        "reasoning_effort": effort,
        "enabled": boolean(obj.get("enabled", True), "alias enabled"),
        "availability": availability,
        "request_limit": integer(obj.get("request_limit", 0), "request_limit", 0, 1_000_000),
        "window_seconds": integer(obj.get("window_seconds", 86_400), "window_seconds", 60, MAX_WINDOW),
    }
    if "parallel" in obj:
        entry["parallel"] = integer(obj["parallel"], "parallel", 0, 1_000_000)
    if boolean(obj.get("judge_only", False), "judge_only"):
        entry["judge_only"] = True
    description = obj.get("description")
    if description is not None:
        if type(description) is not str or len(description) > 400 or "\x00" in description:
            raise PolicyError("Alias description must be text of at most 400 characters.")
        try:
            description.encode("utf-8")
        except UnicodeEncodeError:
            raise PolicyError("Alias description must contain valid Unicode text.") from None
        entry["description"] = description.strip()
    for name, legacy in (("intelligence", INTELLIGENCE), ("speed", SPEED_CLASSES)):
        if name in obj:
            value = obj[name]
            if type(value) is int:
                if not 0 <= value <= 999:
                    raise PolicyError(f"Alias {name} must be a whole number from 0 to 999.")
            elif value not in legacy:
                raise PolicyError(f"Unsupported alias {name}.")
            entry[name] = value
    return entry


def worker_eligible(entry):
    return entry["enabled"] and entry["availability"] == "configured" and not entry.get("judge_only", False)


def alias_catalog(policy):
    """Ready-to-pick lines for the main model: only aliases it may actually run."""
    if not policy.get("enabled", False):
        return []
    lines = []
    for name, entry in policy["aliases"].items():
        if not worker_eligible(entry):
            continue
        description = " ".join((entry.get("description") or "").split()) or "No description."
        intelligence, speed = entry.get("intelligence"), entry.get("speed")
        intel = str(intelligence) if type(intelligence) is int else (intelligence or "unrated")
        pace = str(speed) if type(speed) is int else (speed or "unrated")
        lines.append(f"{name} · intelligence {intel} · speed {pace}: {description}")
    return lines


def _routes(raw, aliases):
    roles = object_fields(raw, "Role routes", set(ROLES))
    result = {}
    for role, chain in roles.items():
        if (type(chain) is not list or not 1 <= len(chain) <= 4
                or any(type(name) is not str or name not in aliases for name in chain)
                or len(set(chain)) != len(chain)):
            raise PolicyError(f"{role} must name one to four distinct configured aliases.")
        result[role] = list(chain)
    return result


def _review(raw):
    obj = object_fields(raw, "Workflow Judge settings", _REVIEW_KEYS)
    mode = obj.get("mode", "off")
    if mode not in ("off", "on_demand", "required"):
        raise PolicyError("Workflow Judge mode must be off, on_demand, or required.")
    primary, fallback = (obj.get(key) for key in ("primary_alias", "fallback_alias"))
    for name in (primary, fallback):
        if name is not None:
            _identifier(name, ALIAS, "Workflow Judge alias")
    if primary is not None and primary == fallback:
        raise PolicyError("Workflow Judge aliases must be distinct.")
    workflows = obj.get("required_workflows", [])
    if (type(workflows) is not list or len(workflows) > len(_REVIEW_WORKFLOWS)
            or any(type(name) is not str or name not in _REVIEW_WORKFLOWS for name in workflows)
            or len(set(workflows)) != len(workflows) or (mode == "required" and not workflows)):
        raise PolicyError("Select distinct supported workflows; required mode needs at least one.")
    if mode == "off" and primary is None and fallback is None and not workflows:
        return {}
    return {"review": {"mode": mode, "primary_alias": primary, "fallback_alias": fallback,
                       "required_workflows": list(workflows)}}


def _provider_guard(raw):
    doc = object_fields(raw, "Provider guard", _PROVIDER_GUARD_KEYS)
    return {
        "provider": _identifier(doc.get("provider"), PROVIDER, "provider"),
        "check_availability": boolean(doc.get("check_availability", False), "Check availability"),
        "limit_enabled": boolean(doc.get("limit_enabled", False), "Limit distinct models"),
        "limit": integer(doc.get("limit", 1), "Provider model limit", 1, 1_000_000),
    }


def parse_policy(raw):
    obj = object_fields(raw, "Policy", POLICY_KEYS)
    aliases = object_fields(obj.get("aliases", {}), "Aliases")
    if len(aliases) > 48:
        raise PolicyError("Configure at most 48 aliases.")
    validated = {_identifier(name, ALIAS, "alias"): _alias(entry) for name, entry in aliases.items()}
    identities = {(entry["provider"].casefold(), entry["model"]) for entry in validated.values()}
    if len(identities) != len(validated):
        raise PolicyError("Two aliases cannot name the same provider and model.")
    return {
        "enabled": boolean(obj.get("enabled", False), "enabled"),
        "max_parallel": integer(obj.get("max_parallel", 4), "max_parallel", 1, 12),
        "max_brief_bytes": integer(obj.get("max_brief_bytes", 12_000), "max_brief_bytes", 1_024, 64_000),
        "aliases": validated,
        "roles": _routes(obj.get("roles", {}), validated),
        **_review(obj.get("review", {})),
        **({"provider_guard": _provider_guard(obj["provider_guard"])} if "provider_guard" in obj else {}),
    }


def with_parallel_slots(raw):
    """Convert old table values on a revision-checked policy write, not on read."""
    policy = parse_policy(raw)
    for entry in policy["aliases"].values():
        if "parallel" not in entry:
            entry["parallel"] = entry["request_limit"]
            entry["request_limit"] = 0
    return policy


_CHANGE_ALIAS_LIMIT = 8
_CHANGE_CHANGED_LIMIT = 12
_CHANGE_ALIAS_FIELDS = (
    "provider", "model", "vision", "context_tokens", "reasoning_effort", "enabled",
    "availability", "parallel", "request_limit", "window_seconds", "description", "intelligence", "speed", "judge_only",
)


def describe_changes(before, after):
    """Return a bounded, value-free summary of a validated policy change.

    Only changed controls, alias names and field names, and role chains are kept
    so a saved-policy audit event stays small and never repeats descriptions or
    other free text. Alias changes are capped; totals preserve the full count.
    """
    if before == after and list(before["aliases"]) == list(after["aliases"]):
        return {}
    changes = {}
    for field in ("enabled", "max_parallel", "max_brief_bytes"):
        if before[field] != after[field]:
            changes[field] = [before[field], after[field]]
    review = {}
    for field, default in (("mode", "off"), ("primary_alias", None), ("fallback_alias", None), ("required_workflows", [])):
        old = before.get("review", {}).get(field, default)
        new = after.get("review", {}).get(field, default)
        if old != new:
            review[field] = [old, new]
    if review:
        changes["review"] = review
    old_guard, new_guard = before.get("provider_guard"), after.get("provider_guard")
    if old_guard != new_guard:
        guard = {}
        if (old_guard and old_guard["provider"]) != (new_guard and new_guard["provider"]):
            guard["provider_changed"] = True
        for field, default in (("check_availability", False), ("limit_enabled", False), ("limit", 1)):
            old = old_guard.get(field, default) if old_guard else default
            new = new_guard.get(field, default) if new_guard else default
            if old != new:
                guard[field] = [old, new]
        if guard:
            changes["provider_guard"] = guard
    old_aliases, new_aliases = before["aliases"], after["aliases"]
    added = [name for name in new_aliases if name not in old_aliases]
    removed = [name for name in old_aliases if name not in new_aliases]
    changed = [
        {"name": name, "fields": [field for field in _CHANGE_ALIAS_FIELDS
                                  if old_aliases[name].get(field) != new_aliases[name].get(field)]}
        for name in sorted(old_aliases) if name in new_aliases and old_aliases[name] != new_aliases[name]
    ]
    if added or removed or changed:
        changes["aliases"] = {
            "added": sorted(added)[:_CHANGE_ALIAS_LIMIT],
            "added_total": len(added),
            "removed": sorted(removed)[:_CHANGE_ALIAS_LIMIT],
            "removed_total": len(removed),
            "changed": changed[:_CHANGE_CHANGED_LIMIT],
            "changed_total": len(changed),
        }
    old_roles, new_roles = before["roles"], after["roles"]
    roles = {
        role: {"from": old_roles.get(role, []), "to": new_roles.get(role, [])}
        for role in sorted(set(old_roles) | set(new_roles)) if old_roles.get(role, []) != new_roles.get(role, [])
    }
    if roles:
        changes["roles"] = roles
    old_order, new_order = list(old_aliases), list(new_aliases)
    if old_order and old_order != new_order and set(old_order) == set(new_order):
        changes["alias_order"] = {
            "from": old_order[:_CHANGE_ALIAS_LIMIT],
            "to": new_order[:_CHANGE_ALIAS_LIMIT],
            "total": len(old_order),
        }
    return changes
