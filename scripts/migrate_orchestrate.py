#!/usr/bin/env python3
"""Offline, read-only migration preview from a legacy Orchestrate config.

Input is one explicitly supplied local path (positional or --input): JSON via the
standard library, or YAML only when a safe loader from PyYAML/ruamel is available.
Accepted legacy shapes are the active nested delegation.backends.orchestrate block
or a flattened backend dict. Output is always a reviewable disabled draft
(enabled: false) printed as JSON on stdout; warnings go to stderr.

Only non-sensitive routing fields and explicit role/alias mappings are copied.
Unsupported workflow features, legacy free/paid request caps and calendar periods,
live concurrency controls, credentials, URLs, auth and runtime state are not
interpreted or copied; warnings flag them without echoing values. This script never
reads a live profile config, contacts an endpoint, resolves a model, or writes a file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.policy import ALIAS, EFFORTS, MAX_WINDOW, MODEL, PROVIDER, parse_policy  # noqa: E402

ROLES = ("scout", "coder", "thinker", "specialist", "reviewer")

DEFAULT_MAX_PARALLEL = 4
MAX_PARALLEL = 12
DEFAULT_MAX_BRIEF = 12_000
MIN_BRIEF = 1_024
MAX_BRIEF = 64_000

DEFAULT_CONTEXT = 32_768
MIN_CONTEXT = 1_024
MAX_CONTEXT = 10_000_000

DEFAULT_REQUEST_LIMIT = 0
MAX_REQUEST_LIMIT = 1_000_000
DEFAULT_WINDOW = 86_400
MIN_WINDOW = 60
MAX_ALIASES = 48
MAX_CHAIN = 4

# Only these keys are allowed to cross from the legacy document into the
# selected config mapping. Everything else is ignored (and, where recognized,
# warned about) rather than copied.
POLICY_INPUT_KEYS = (
    "aliases",
    "tiers",
    "max_parallel",
    "max_parallel_subagents",
    "max_brief_bytes",
    "disabled_aliases",
    "role_default_aliases",
    "role_default_tiers",
    "offline_role_aliases",
    "offline_role_tiers",
    "role_chain",
    "roles",
)

ROLE_MAP_KEYS = (
    "role_default_aliases",
    "role_default_tiers",
    "role_chain",
    "roles",
    "offline_role_aliases",
    "offline_role_tiers",
)


class InputError(Exception):
    """A controlled input/read error safe to show without raw values."""


def _warn(warnings, message):
    text = message if message.startswith("warning:") else f"warning: {message}"
    if text not in warnings:
        warnings.append(text)


def _all_keys(obj):
    """Collect dictionary keys without inspecting or retaining values."""
    keys = set()
    seen = set()
    stack = [obj]
    while stack:
        current = stack.pop()
        if not isinstance(current, (dict, list)):
            continue
        identity = id(current)
        if identity in seen:
            continue
        seen.add(identity)
        if isinstance(current, dict):
            for key, value in current.items():
                if isinstance(key, str):
                    keys.add(key)
                stack.append(value)
        else:
            stack.extend(current)
    return keys


def _reject_cycles(root):
    """Refuse recursive YAML aliases; shared non-cyclic aliases are fine."""
    on_path, finished = set(), set()
    stack = [(root, False)]
    while stack:
        node, leaving = stack.pop()
        if not isinstance(node, (dict, list)):
            continue
        identity = id(node)
        if leaving:
            on_path.discard(identity)
            finished.add(identity)
            continue
        if identity in on_path:
            raise InputError("input contains a recursive alias; cycles are refused.")
        if identity in finished:
            continue
        on_path.add(identity)
        stack.append((node, True))
        children = node.values() if isinstance(node, dict) else node
        for child in children:
            if isinstance(child, (dict, list)):
                stack.append((child, False))


def _int_value(raw):
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str) and re.fullmatch(r"[+-]?\d+", raw.strip()):
        return int(raw.strip())
    return None


def _clamp(raw, default, minimum, maximum, label=None, clamped=None):
    value = _int_value(raw)
    if raw is None:
        return default
    if value is None:
        if clamped is not None and label:
            clamped.append(label)
        return default
    if value < minimum:
        if clamped is not None and label:
            clamped.append(label)
        return minimum
    if value > maximum:
        if clamped is not None and label:
            clamped.append(label)
        return maximum
    return value


def _resolve_config(legacy):
    """Select the active nested backend when present; never probe anything."""
    if not isinstance(legacy, dict):
        raise ValueError("input must be a mapping")

    merged = {}

    delegation = legacy.get("delegation")
    if isinstance(delegation, dict):
        for key in POLICY_INPUT_KEYS:
            if key in legacy:
                merged[key] = legacy[key]
            if key in delegation:
                merged[key] = delegation[key]

        selected = None
        backends = delegation.get("backends")
        if isinstance(backends, dict):
            backend_name = delegation.get("backend")
            if isinstance(backend_name, str):
                candidate = backends.get(backend_name)
                if isinstance(candidate, dict):
                    selected = candidate
            elif isinstance(backends.get("orchestrate"), dict):
                selected = backends["orchestrate"]
        if isinstance(selected, dict):
            for key in POLICY_INPUT_KEYS:
                if key in selected:
                    merged[key] = selected[key]
        return merged

    for key in POLICY_INPUT_KEYS:
        if key in legacy:
            merged[key] = legacy[key]
    return merged


def _add_ignored_field_warnings(legacy, warnings):
    keys = _all_keys(legacy)
    folded = {key.casefold() for key in keys}

    if "telemetry" in folded:
        _warn(warnings, "ignored telemetry settings; not copied.")
    if "edit_tools" in folded:
        _warn(warnings, "ignored edit_tools settings; not copied.")
    cap_keys = sorted({
        key for key in keys
        if key.casefold() in {
            "request_cap", "free_tier_request_cap", "free_alias_request_cap",
            "free_alias_monthly_cap", "free_alias_cap_period", "free_tier_monthly_cap",
        }
    })
    if cap_keys:
        _warn(
            warnings,
            f"ignored legacy request caps/calendar periods ({', '.join(cap_keys)}); "
            "set request_limit and window_seconds explicitly.",
        )
    paid_keys = sorted({
        key for key in keys
        if key.casefold() in {"billing", "allowance_unit", "monthly_allowance", "billing_class"}
    })
    if paid_keys:
        _warn(
            warnings,
            f"ignored billing/allowance metadata ({', '.join(paid_keys)}); "
            "paid limits are not interpreted.",
        )
    if any(
        key == "channels"
        or key == "max_inflight"
        or key.casefold().endswith("_channels")
        for key in keys
    ):
        _warn(
            warnings,
            "ignored legacy channels/max_inflight concurrency settings; "
            "concurrency is bounded by max_parallel only.",
        )
    if "checks" in folded:
        _warn(warnings, "ignored checks; no endpoint or model checks are performed or copied.")
    if "enabled_by_default" in folded:
        _warn(warnings, "ignored enabled_by_default; the migrated draft policy is disabled.")
    if "api_key" in folded:
        _warn(warnings, "ignored api_key fields; credentials are never copied.")
    if "fallback_providers" in folded:
        _warn(warnings, "ignored fallback_providers; no fallback chain is synthesized.")
    if any(
        key in folded
        for key in ("base_url", "health_url", "basalt_health_url", "headers", "authorization")
    ) or any(key.casefold().endswith("_url") for key in keys):
        _warn(
            warnings,
            "ignored endpoint, header, and authorization fields; "
            "no URLs or credentials are copied.",
        )
    if "state" in folded:
        _warn(warnings, "ignored runtime state fields; not copied.")
    if "default_alias" in folded:
        _warn(
            warnings,
            "ignored default_alias; roles come only from explicitly supplied role mappings.",
        )
    if "local_offline_alias" in folded:
        _warn(
            warnings,
            "ignored local_offline_alias; no fallback chain is synthesized.",
        )
    if "local_context_window" in folded:
        _warn(warnings, "ignored local_context_window; alias context_length is used.")
    if "max_concurrent_children" in folded:
        _warn(warnings, "ignored max_concurrent_children; policy uses max_parallel.")


def _alias_entries(cfg):
    raw_aliases = cfg.get("aliases")
    raw_tiers = cfg.get("tiers")

    source = raw_aliases
    if not source and raw_tiers:
        source = raw_tiers

    entries = []
    if isinstance(source, dict):
        for name, entry in source.items():
            entries.append((name, entry))
    elif isinstance(source, list):
        for item in source:
            if isinstance(item, dict):
                entries.append((item.get("name"), item))
            else:
                entries.append((None, item))
    return entries


def _valid_identifier(value, pattern):
    return (
        isinstance(value, str)
        and pattern.fullmatch(value) is not None
        and value.casefold() not in {"auto", "inherit", "default"}
    )


def _migrate_aliases(cfg, warnings):
    aliases = {}
    identities = set()
    disabled = set()
    raw_disabled = cfg.get("disabled_aliases")
    if isinstance(raw_disabled, list):
        disabled = {item for item in raw_disabled if isinstance(item, str)}
    elif isinstance(raw_disabled, str):
        disabled = {raw_disabled}

    invalid_names = 0
    truncated = False

    for name, entry in _alias_entries(cfg):
        if not isinstance(entry, dict):
            invalid_names += 1
            continue
        if not isinstance(name, str) or ALIAS.fullmatch(name) is None:
            invalid_names += 1
            continue

        provider = entry.get("provider")
        model = entry.get("model")
        if not _valid_identifier(provider, PROVIDER) or not _valid_identifier(model, MODEL):
            _warn(
                warnings,
                f"skipped alias '{name}': provider or model is not an allowed "
                "identifier; no URL or credential is copied.",
            )
            continue

        identity = (provider.casefold(), model)
        if identity in identities:
            _warn(warnings, f"duplicate provider/model for alias '{name}' skipped.")
            continue
        if len(aliases) >= MAX_ALIASES:
            truncated = True
            continue

        clamped = []

        raw_context = entry.get("context_tokens")
        if raw_context is None:
            raw_context = entry.get("context_length")
        context_tokens = _clamp(
            raw_context, DEFAULT_CONTEXT, MIN_CONTEXT, MAX_CONTEXT,
            "context_tokens", clamped,
        )

        raw_vision = entry.get("vision") if "vision" in entry else entry.get("supports_vision")
        vision = raw_vision if isinstance(raw_vision, bool) else False

        raw_effort = entry.get("reasoning_effort")
        if raw_effort is None:
            reasoning_effort = None
        elif isinstance(raw_effort, str) and raw_effort in EFFORTS:
            reasoning_effort = raw_effort
        else:
            reasoning_effort = None
            _warn(
                warnings,
                f"unsupported reasoning_effort for alias '{name}'; reset to null.",
            )

        raw_availability = entry.get("availability")
        if raw_availability == "configured":
            manual = False
        elif raw_availability == "manual":
            manual = True
        else:
            if raw_availability is not None:
                _warn(
                    warnings,
                    f"invalid availability for alias '{name}'; using default manual detection.",
                )
            manual = (
                name == "local"
                or provider.casefold().startswith("custom:")
                or entry.get("category") == "local"
                or bool(entry.get("base_url"))
                or bool(entry.get("health_url"))
                or bool(entry.get("api_key"))
                or bool(entry.get("headers"))
            )
        availability = "manual" if manual else "configured"
        if manual:
            _warn(
                warnings,
                f"manual availability for alias '{name}'; "
                "the route stays disabled until an operator confirms it.",
            )

        raw_enabled = entry.get("enabled", True)
        enabled = raw_enabled if isinstance(raw_enabled, bool) else True
        if manual or name in disabled:
            enabled = False

        request_limit = _clamp(
            entry.get("request_limit"), DEFAULT_REQUEST_LIMIT, 0, MAX_REQUEST_LIMIT,
            "request_limit", clamped,
        )
        window_seconds = _clamp(
            entry.get("window_seconds"), DEFAULT_WINDOW, MIN_WINDOW, MAX_WINDOW,
            "window_seconds", clamped,
        )

        if clamped:
            fields = ", ".join(dict.fromkeys(clamped))
            _warn(warnings, f"clamped out-of-range values for alias '{name}' ({fields}).")

        aliases[name] = {
            "provider": provider,
            "model": model,
            "vision": vision,
            "context_tokens": context_tokens,
            "reasoning_effort": reasoning_effort,
            "enabled": enabled,
            "availability": availability,
            "request_limit": request_limit,
            "window_seconds": window_seconds,
        }
        identities.add(identity)

    if invalid_names:
        noun = "entry" if invalid_names == 1 else "entries"
        _warn(
            warnings,
            f"skipped {invalid_names} alias {noun} with an invalid or missing name.",
        )
    if truncated:
        _warn(warnings, f"truncated alias list to at most {MAX_ALIASES} aliases.")
    return aliases


def _chain_items(raw):
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return raw
    return None


def _migrate_roles(cfg, aliases, warnings):
    for map_name in ROLE_MAP_KEYS:
        mapping = cfg.get(map_name)
        if not isinstance(mapping, dict):
            continue
        for role_name in mapping:
            if isinstance(role_name, str) and role_name.casefold() == "worker":
                _warn(
                    warnings,
                    "worker role is not part of the policy and was dropped.",
                )
            elif isinstance(role_name, str) and role_name not in ROLES:
                _warn(warnings, "unsupported role mapping key ignored.")

    roles = {}
    alias_names = set(aliases)
    for role in ROLES:
        chain = []
        for map_name in ROLE_MAP_KEYS:
            mapping = cfg.get(map_name)
            if not isinstance(mapping, dict) or role not in mapping:
                continue
            items = _chain_items(mapping.get(role))
            if items is None:
                _warn(
                    warnings,
                    f"role '{role}' setting ignored; expected a string or list.",
                )
                continue
            for item in items:
                if isinstance(item, str) and item in alias_names:
                    if item not in chain:
                        chain.append(item)
                else:
                    _warn(
                        warnings,
                        f"role '{role}' referenced an unavailable or invalid alias; "
                        "entry dropped.",
                    )
        if len(chain) > MAX_CHAIN:
            _warn(
                warnings,
                f"role '{role}' chain truncated to {MAX_CHAIN} aliases.",
            )
            chain = chain[:MAX_CHAIN]
        if chain:
            roles[role] = chain
    return roles


def migrate(legacy):
    """Return (disabled draft policy, warnings) without modifying the input."""
    if not isinstance(legacy, dict):
        raise InputError("input must be a mapping.")
    _reject_cycles(legacy)
    warnings = []
    cfg = _resolve_config(legacy)
    _add_ignored_field_warnings(legacy, warnings)

    clamped = []
    max_parallel = _clamp(
        cfg.get("max_parallel") if cfg.get("max_parallel") is not None
        else cfg.get("max_parallel_subagents"),
        DEFAULT_MAX_PARALLEL, 1, MAX_PARALLEL, "max_parallel", clamped,
    )
    max_brief_bytes = _clamp(
        cfg.get("max_brief_bytes"), DEFAULT_MAX_BRIEF, MIN_BRIEF, MAX_BRIEF,
        "max_brief_bytes", clamped,
    )
    if clamped:
        fields = ", ".join(dict.fromkeys(clamped))
        _warn(warnings, f"clamped out-of-range values ({fields}).")

    aliases = _migrate_aliases(cfg, warnings)
    roles = _migrate_roles(cfg, aliases, warnings)

    _warn(
        warnings,
        "draft policy is disabled (enabled=false); review it before enabling.",
    )

    draft = {
        "enabled": False,
        "max_parallel": max_parallel,
        "max_brief_bytes": max_brief_bytes,
        "aliases": aliases,
        "roles": roles,
    }
    return parse_policy(draft), warnings


def _looks_remote(value):
    if not isinstance(value, str):
        return True
    stripped = value.strip()
    if "://" in stripped or stripped.startswith("//") or stripped.startswith("\\\\"):
        return True
    return re.match(r"^(?:https?|ftp|sftp|data|file):", stripped, re.IGNORECASE) is not None


def _load_yaml(text):
    try:
        import yaml  # type: ignore
    except Exception:
        yaml = None
    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except Exception:
            raise InputError("invalid or unsafe YAML input.") from None
    try:
        from ruamel.yaml import YAML  # type: ignore
    except Exception:
        raise InputError("YAML input requires a safe loader (PyYAML or ruamel.yaml).") from None
    try:
        return YAML(typ="safe").load(text)
    except Exception:
        raise InputError("invalid or unsafe YAML input.") from None


def _load_input(path_text):
    if not isinstance(path_text, str) or not path_text.strip():
        raise InputError("provide an explicit local input path.")
    if _looks_remote(path_text):
        raise InputError("input must be an explicit local file path, not a URL or UNC path.")
    path = Path(path_text.strip())
    try:
        if not path.exists() or not path.is_file():
            raise InputError("input must be an existing local file.")
        if path.stat().st_size > 2_000_000:
            raise InputError("input file is too large (limit 2 MB).")
        text = path.read_text(encoding="utf-8-sig")
    except InputError:
        raise
    except Exception:
        raise InputError("could not read the local input file.") from None

    if path.suffix.lower() in {".yaml", ".yml"}:
        return _load_yaml(text)
    try:
        return json.loads(text)
    except Exception:
        raise InputError("invalid JSON input.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="migrate_orchestrate.py",
        description=(
            "Offline migration preview: read one explicit local JSON/YAML file "
            "and print a disabled Orchestra draft policy to stdout."
        ),
    )
    parser.add_argument("input", nargs="?", help="explicit local JSON config path")
    parser.add_argument(
        "--input", dest="input_option", help="explicit local JSON or YAML config path"
    )
    args = parser.parse_args(argv)

    if args.input and args.input_option:
        print("error: provide exactly one input path.", file=sys.stderr)
        return 2
    source = args.input_option if args.input_option is not None else args.input
    if not source:
        print("error: provide an explicit local input path.", file=sys.stderr)
        return 2

    try:
        data = _load_input(source)
        policy, warnings = migrate(data)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print(
            "error: migration failed for the supplied input; no output was written.",
            file=sys.stderr,
        )
        return 2

    for warning in warnings:
        if not warning.startswith("warning:"):
            warning = f"warning: {warning}"
        print(warning, file=sys.stderr)
    print(json.dumps(policy, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
