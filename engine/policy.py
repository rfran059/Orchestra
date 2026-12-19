"""Strict policy at the state-store boundary; no I/O or implicit model routes."""

import re

ROLES = ("scout", "coder", "thinker", "specialist", "reviewer")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
MAX_WINDOW = 2_678_400  # 31 days, including when the operator lengthens a window
ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,47}")
PROVIDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,63})?")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+@-]*(?:/[A-Za-z0-9][A-Za-z0-9_.:+@-]*)*")
ALIAS_KEYS = frozenset({"provider", "model", "vision", "context_tokens", "reasoning_effort",
                        "enabled", "availability", "request_limit", "window_seconds"})
POLICY_KEYS = frozenset({"enabled", "max_parallel", "max_brief_bytes", "aliases", "roles"})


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


def _identifier(raw, pattern, label, size=192):
    if not isinstance(raw, str) or len(raw) > size or not pattern.fullmatch(raw):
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
    return {
        "provider": provider, "model": model,
        "vision": boolean(obj.get("vision", False), "vision"),
        "context_tokens": integer(obj.get("context_tokens", 32_768), "context_tokens", 1_024, 10_000_000),
        "reasoning_effort": effort,
        "enabled": boolean(obj.get("enabled", True), "alias enabled"),
        "availability": availability,
        "request_limit": integer(obj.get("request_limit", 0), "request_limit", 0, 1_000_000),
        "window_seconds": integer(obj.get("window_seconds", 86_400), "window_seconds", 60, MAX_WINDOW),
    }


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
    }
