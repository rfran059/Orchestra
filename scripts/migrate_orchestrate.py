#!/usr/bin/env python3
"""Offline, read-only migration preview from a legacy Orchestrate config.

Input is one caller-opened blocking stream, supplied as --stdin json or --stdin yaml.
The converter does not accept filenames or establish the stream's origin.
YAML requires a safe loader from PyYAML or ruamel.
Accepted legacy shapes are a nested delegation.backends.orchestrate block
(no other explicit backend selector) or a flattened backend dict. An explicit
selector with a supplied backend registry must resolve to its Orchestrate entry.
Output is always a disabled draft (enabled: false) on stdout; warnings go to stderr.

Only allowlisted routing fields and explicit role/alias mappings are copied.
Endpoint and authentication fields, legacy caps, and runtime state are not copied.
Route labels matching recognized endpoint or credential shapes are dropped. This
is not a general URL or secret detector. Sanitize stdin by removing endpoints and
credentials, including from routing fields. Inspect stdout and stderr before
using or sharing the draft. The script does not open a profile config, contact an
endpoint, resolve a model, or write a file.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

# Never write bytecode into the plugin/engine tree when this CLI imports it.
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.admission_identity import has_admission_conflict  # noqa: E402
from engine.policy import ALIAS, EFFORTS, MAX_WINDOW, MODEL, PROVIDER, parse_policy, valid_identifier  # noqa: E402

ROLES = ("scout", "coder", "thinker", "specialist", "reviewer")

MAX_INT_DIGITS = 64
MAX_INPUT_BYTES = 2_000_000

# One shared YAML scalar subset is used by both loaders: booleans are only
# true/false (either case), integers are decimal or 0o/0x/0b with optional
# sign/underscores, and floats require a decimal point or exponent. Non-finite
# spellings such as .inf/.nan stay strings rather than becoming float values.
YAML_BOOL_TAG = "tag:yaml.org,2002:bool"
YAML_INT_TAG = "tag:yaml.org,2002:int"
YAML_FLOAT_TAG = "tag:yaml.org,2002:float"
YAML_MERGE_TAG = "tag:yaml.org,2002:merge"
YAML_VALUE_TAG = "tag:yaml.org,2002:value"
YAML_BOOL_PATTERN = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
YAML_INT_PATTERN = re.compile(r"^[-+]?(?:[0-9_]+|0o[0-7_]+|0x[0-9a-fA-F_]+|0b[01_]+)$")
YAML_FLOAT_PATTERN = re.compile(
    r"^[-+]?(?:(?:[0-9][0-9_]*\.[0-9_]*|\.[0-9_]+)(?:[eE][-+]?[0-9]+)?|[0-9][0-9_]*[eE][-+]?[0-9]+)$"
)
_YAML_SHARED_SCALARS = (
    (YAML_BOOL_TAG, YAML_BOOL_PATTERN, "tTfF"),
    (YAML_INT_TAG, YAML_INT_PATTERN, "-+0123456789"),
    (YAML_FLOAT_TAG, YAML_FLOAT_PATTERN, "-+.0123456789"),
)
# The legacy implicit value tag makes bare '=' fail outside a mapping key.
_YAML_OVERRIDDEN_TAGS = frozenset(tag for tag, _, _ in _YAML_SHARED_SCALARS) | {YAML_VALUE_TAG}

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


def _bounded_int(value, base=10):
    digits = value.lstrip("+-")
    if base == 0:
        digits = digits[2:]  # Caller has recognized a YAML radix prefix.
    if len(digits) > MAX_INT_DIGITS:
        raise ValueError("integer literal is too large")
    return int(value, base)


def _int_value(raw):
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str):
        value = raw.strip()
        if re.fullmatch(r"[+-]?\d+", value):
            try:
                return _bounded_int(value)
            except ValueError:
                return None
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


def _select_nested_backend(legacy):
    if "delegation" not in legacy:
        return None, None
    delegation = legacy["delegation"]
    if not isinstance(delegation, dict):
        raise InputError("delegation must be a mapping.")
    if delegation.get("backend", "orchestrate") != "orchestrate":
        raise InputError("delegation.backend must select orchestrate.")
    backends = delegation.get("backends", {})
    if not isinstance(backends, dict):
        raise InputError("delegation.backends must be a mapping.")
    if "orchestrate" not in backends:
        if "backend" in delegation and "backends" in delegation:
            raise InputError("delegation.backends must contain orchestrate.")
        return delegation, None
    selected = backends["orchestrate"]
    if not isinstance(selected, dict):
        raise InputError("delegation.backends.orchestrate must be a mapping.")
    return delegation, selected


_ROUTE_SOURCE_KEYS = ("aliases", "tiers")


def _resolve_config(legacy):
    """Overlay active backend fields over delegation over legacy, field by field."""
    if not isinstance(legacy, dict):
        raise ValueError("input must be a mapping")

    delegation, selected = _select_nested_backend(legacy)
    sources = [legacy]
    if isinstance(delegation, dict):
        sources.append(delegation)
        if isinstance(selected, dict):
            sources.append(selected)
    merged = {}
    for source in sources:
        fields = {key: source[key] for key in POLICY_INPUT_KEYS if key in source}
        if "max_parallel_subagents" in fields:
            legacy_parallel = fields.pop("max_parallel_subagents")
            if fields.get("max_parallel") is None:
                fields["max_parallel"] = legacy_parallel
        # An explicit route source replaces the entire less-specific source,
        # even when this layer supplies null or an empty table.
        if any(key in fields for key in _ROUTE_SOURCE_KEYS):
            for key in _ROUTE_SOURCE_KEYS:
                merged.pop(key, None)
        merged.update(fields)
    return merged


def _shadowed_policy_keys(legacy):
    delegation, selected = _select_nested_backend(legacy)
    if not isinstance(selected, dict):
        return []
    outer = set()
    for source in (legacy, delegation):
        if isinstance(source, dict):
            outer.update(key for key in POLICY_INPUT_KEYS if key in source)
    selected_keys = {key for key in POLICY_INPUT_KEYS if key in selected}
    for spellings in (("max_parallel", "max_parallel_subagents"), _ROUTE_SOURCE_KEYS):
        if not selected_keys.isdisjoint(spellings):
            selected_keys.update(spellings)
    return sorted(outer & selected_keys)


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
            "free_alias_monthly_cap", "free_alias_cap_period", "free_tier_cap_period",
            "free_tier_cap_overflow", "free_tier_monthly_cap",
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
        key.casefold() in {"channels", "max_inflight"} or key.casefold().endswith("_channels")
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
    if "default_tier" in folded:
        _warn(
            warnings,
            "ignored unsupported legacy field default_tier; roles come only from explicitly "
            "supplied role mappings.",
        )
    if "aux_chain" in folded:
        _warn(
            warnings,
            "ignored unsupported legacy field aux_chain; no auxiliary routing chain is synthesized.",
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


def _alias_entries(cfg, warnings=None):
    for key in _ROUTE_SOURCE_KEYS:
        table = cfg.get(key)
        if table is not None and not isinstance(table, (dict, list)):
            raise InputError(f"{key} must be a mapping, list, or null.")

    raw_aliases = cfg.get("aliases")
    raw_tiers = cfg.get("tiers")
    if warnings is not None and raw_aliases and raw_tiers:
        _warn(warnings, "both aliases and tiers are configured; aliases are used and tiers are ignored.")

    source = raw_aliases or raw_tiers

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


def _valid_provider_or_model(value, pattern):
    return valid_identifier(value, pattern) and value.casefold() not in {"auto", "inherit", "default"}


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
    seen_names = set()

    for name, entry in _alias_entries(cfg, warnings):
        if not isinstance(entry, dict):
            invalid_names += 1
            continue
        if not valid_identifier(name, ALIAS):
            invalid_names += 1
            continue
        if name in seen_names:
            _warn(warnings, f"duplicate alias name '{name}' skipped.")
            continue
        seen_names.add(name)

        provider = entry.get("provider")
        model = entry.get("model")
        if not _valid_provider_or_model(provider, PROVIDER) or not _valid_provider_or_model(model, MODEL):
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
        if raw_vision is not None and not isinstance(raw_vision, bool):
            _warn(warnings, f"invalid vision flag for alias '{name}'; using false.")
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
        if isinstance(raw_enabled, bool):
            enabled = raw_enabled
        else:
            enabled = False
            _warn(warnings, f"invalid enabled value for alias '{name}'; route disabled.")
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


def _role_mapping(cfg, map_name):
    mapping = cfg.get(map_name)
    return mapping if isinstance(mapping, dict) else None


_PAIR_ROLE_MAPS = (
    "role_default_aliases",
    "role_default_tiers",
    "offline_role_aliases",
    "offline_role_tiers",
)
_LEGACY_ROLE_MAPS = _PAIR_ROLE_MAPS + ("role_chain",)


def _role_key_present(cfg, map_name, role):
    mapping = _role_mapping(cfg, map_name)
    return mapping is not None and role in mapping


def _migrate_roles(cfg, aliases, warnings):
    # Validate effective tables before fallback can treat a malformed value as absent.
    for map_name in ROLE_MAP_KEYS:
        if map_name in cfg and not isinstance(cfg[map_name], dict):
            raise InputError(f"{map_name} must be a mapping.")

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

    def append_items(role, items, chain):
        for item in items:
            if valid_identifier(item, ALIAS) and item in alias_names:
                if item not in chain:
                    chain.append(item)
            else:
                _warn(
                    warnings,
                    f"role '{role}' referenced an unavailable or invalid alias; "
                    "entry dropped.",
                )

    def pair_chain(role):
        chain = []
        for map_name in _PAIR_ROLE_MAPS:
            mapping = _role_mapping(cfg, map_name)
            if mapping is None or role not in mapping:
                continue
            items = _chain_items(mapping.get(role))
            if items is None:
                _warn(
                    warnings,
                    f"role '{role}' setting ignored; expected a string or list.",
                )
                continue
            append_items(role, items, chain)
        return chain

    for role in ROLES:
        roles_mapping = _role_mapping(cfg, "roles")
        canonical_present = roles_mapping is not None and role in roles_mapping
        role_chain_mapping = _role_mapping(cfg, "role_chain")
        # Only an absent role or an explicitly empty list inherits the legacy pair.
        has_role_chain = role_chain_mapping is not None and role in role_chain_mapping
        role_chain_items = _chain_items(role_chain_mapping[role]) if has_role_chain else []

        if canonical_present:
            if any(_role_key_present(cfg, map_name, role) for map_name in _LEGACY_ROLE_MAPS):
                _warn(
                    warnings,
                    f"role '{role}' uses canonical roles; legacy role_chain/default/offline "
                    "settings were ignored.",
                )
            items = _chain_items(roles_mapping.get(role))
            if items is None:
                _warn(
                    warnings,
                    f"role '{role}' setting ignored; expected a string or list.",
                )
                items = []
            chain = []
            append_items(role, items, chain)
        elif role_chain_items != []:
            if any(_role_key_present(cfg, map_name, role) for map_name in _PAIR_ROLE_MAPS):
                _warn(
                    warnings,
                    f"role '{role}' uses role_chain; default/offline fallback settings "
                    "were ignored.",
                )
            chain = []
            if role_chain_items is None:
                _warn(
                    warnings,
                    f"role '{role}' setting ignored; expected a string or list.",
                )
            else:
                append_items(role, role_chain_items, chain)
        else:
            chain = pair_chain(role)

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
    policy, warnings, _ = _migrate(legacy)
    return policy, warnings


def _migrate(legacy):
    if not isinstance(legacy, dict):
        raise InputError("input must be a mapping.")
    _reject_cycles(legacy)
    warnings = []
    diagnostics = []
    shadowed = _shadowed_policy_keys(legacy)
    if shadowed:
        _warn(
            warnings,
            "ignored outer policy fields shadowed by the active nested backend "
            f"({', '.join(shadowed)}).",
        )
    cfg = _resolve_config(legacy)
    _add_ignored_field_warnings(legacy, warnings)
    if warnings:
        diagnostics.append("legacy_fields")

    clamped = []
    max_parallel = _clamp(
        cfg.get("max_parallel"),
        DEFAULT_MAX_PARALLEL, 1, MAX_PARALLEL, "max_parallel", clamped,
    )
    max_brief_bytes = _clamp(
        cfg.get("max_brief_bytes"), DEFAULT_MAX_BRIEF, MIN_BRIEF, MAX_BRIEF,
        "max_brief_bytes", clamped,
    )
    if clamped:
        fields = ", ".join(dict.fromkeys(clamped))
        _warn(warnings, f"clamped out-of-range values ({fields}).")
        diagnostics.append("limits")

    before_aliases = len(warnings)
    aliases = _migrate_aliases(cfg, warnings)
    if len(warnings) != before_aliases:
        diagnostics.append("aliases")
    before_roles = len(warnings)
    roles = _migrate_roles(cfg, aliases, warnings)
    if len(warnings) != before_roles:
        diagnostics.append("roles")

    if has_admission_conflict(aliases):
        _warn(warnings, "v1 stores refuse this draft even while disabled: different provider spellings share an "
                        "admission budget for the same model. Review the conflicting aliases before saving.")
        diagnostics.append("admission_conflict")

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
    return parse_policy(draft), warnings, diagnostics


def _shared_yaml_resolvers(base_resolvers):
    resolvers = {}
    for first, items in base_resolvers.items():
        kept = [
            (tag, regex) for tag, regex in items
            if tag not in _YAML_OVERRIDDEN_TAGS
        ]
        if kept:
            resolvers[first] = kept
    for tag, pattern, first_chars in _YAML_SHARED_SCALARS:
        for ch in first_chars:
            resolvers.setdefault(ch, []).append((tag, pattern))
    return resolvers


def _yaml_construct_bool(loader, node):
    value = loader.construct_scalar(node)
    if not YAML_BOOL_PATTERN.fullmatch(value):
        raise ValueError("invalid boolean literal")
    return value.lower() == "true"


def _validate_yaml_keys(node, scalar_node):
    for key, _ in node.value:
        if key.tag == YAML_MERGE_TAG:
            raise ValueError("YAML merge directives are not supported")
        if not isinstance(key, scalar_node):
            raise ValueError("YAML mapping keys must be scalars")


def _yaml_construct_int(loader, node):
    value = str(loader.construct_scalar(node)).replace("_", "")
    prefixed = value.lstrip("+-")[:2].lower() in ("0o", "0x", "0b")
    return _bounded_int(value, 0 if prefixed else 10)


def _finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("non-finite number")
    return result


def _yaml_construct_float(loader, node):
    return _finite_float(str(loader.construct_scalar(node)).replace("_", ""))


def _reject_yaml_collection(_loader, _node):
    raise ValueError("use ordinary YAML mappings and sequences")


def _register_yaml_constructors(constructor):
    constructor.add_constructor(YAML_BOOL_TAG, _yaml_construct_bool)
    constructor.add_constructor(YAML_INT_TAG, _yaml_construct_int)
    constructor.add_constructor(YAML_FLOAT_TAG, _yaml_construct_float)
    # These tags use separate mapping constructors and aren't needed by the config schema.
    for name in ("set", "omap", "pairs"):
        constructor.add_constructor(f"tag:yaml.org,2002:{name}", _reject_yaml_collection)


def _yaml12_loader(yaml):
    """PyYAML loader with duplicate-key refusal and the shared scalar grammar."""
    class UniqueLoader(yaml.SafeLoader):
        pass

    # Assign a fresh map so the base SafeLoader resolver never changes.
    UniqueLoader.yaml_implicit_resolvers = _shared_yaml_resolvers(
        yaml.SafeLoader.yaml_implicit_resolvers
    )

    def construct_mapping(loader, node):
        data = {}
        yield data
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark, "expected a mapping", node.start_mark,
            )
        _validate_yaml_keys(node, yaml.ScalarNode)
        # Normalize explicitly tagged value keys only after refusing merges.
        loader.flatten_mapping(node)
        seen = set()
        for key_node, _ in node.value:
            key = loader.construct_object(key_node)
            try:
                hash(key)
            except TypeError:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    "found an unhashable key", key_node.start_mark,
                ) from None
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    f"found duplicate key {key!r}", key_node.start_mark,
                )
            seen.add(key)
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node)
            data[key] = loader.construct_object(value_node)

    UniqueLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping
    )
    _register_yaml_constructors(UniqueLoader)
    return UniqueLoader


def _load_yaml(text):
    try:
        import yaml  # type: ignore
    except Exception:
        yaml = None
    if yaml is not None:
        try:
            loader = _yaml12_loader(yaml)(text)
            try:
                return loader.get_single_data()
            finally:
                loader.dispose()
        except Exception:
            raise InputError("invalid or unsafe YAML input.") from None
    try:
        from ruamel.yaml import YAML  # type: ignore
        from ruamel.yaml.composer import Composer  # type: ignore
        from ruamel.yaml.constructor import SafeConstructor  # type: ignore
        from ruamel.yaml.events import AliasEvent  # type: ignore
        from ruamel.yaml.nodes import ScalarNode  # type: ignore
        from ruamel.yaml.resolver import Resolver as RuamelResolver  # type: ignore
        from ruamel.yaml.resolver import VersionedResolver  # type: ignore
    except Exception:
        raise InputError("YAML input requires a safe loader (PyYAML or ruamel.yaml).") from None

    shared_resolvers = _shared_yaml_resolvers(RuamelResolver.yaml_implicit_resolvers)

    # Derived classes only: the ruamel safe constructor and base resolver stay untouched.
    class SharedResolver(VersionedResolver):
        @property
        def versioned_resolver(self):
            return {key: list(items) for key, items in shared_resolvers.items()}

    class BoundedConstructor(SafeConstructor):
        def flatten_mapping(self, node):
            _validate_yaml_keys(node, ScalarNode)
            return super().flatten_mapping(node)

    class UniqueAnchorComposer(Composer):
        def compose_node(self, parent, index):
            event = self.parser.peek_event()
            if not isinstance(event, AliasEvent) and event.anchor in self.anchors:
                # Refuse before ruamel emits a warning with source locations.
                raise InputError("duplicate YAML anchor")
            return super().compose_node(parent, index)

    _register_yaml_constructors(BoundedConstructor)
    try:
        # pure=True keeps the Python parser so resolver overrides are honored.
        parser = YAML(typ="safe", pure=True)
        parser.Composer = UniqueAnchorComposer
        parser.Constructor = BoundedConstructor
        parser.Resolver = SharedResolver
        return parser.load(text)
    except Exception:
        raise InputError("invalid or unsafe YAML input.") from None


def _unique_json_pairs(pairs):
    mapping = {}
    for key, value in pairs:
        if key in mapping:
            raise ValueError("duplicate JSON key")
        mapping[key] = value
    return mapping


def _reject_json_constant(value):
    raise ValueError("non-finite JSON number")


def _load_stdin(format_name):
    if sys.stdin is None or sys.stdin.isatty():
        raise InputError("redirect or pipe the configuration into standard input.")
    raw = bytearray()
    try:
        read = sys.stdin.buffer.read
        while len(raw) <= MAX_INPUT_BYTES:
            chunk = read(min(65_536, MAX_INPUT_BYTES + 1 - len(raw)))
            if chunk is None:
                raise BlockingIOError
            if not chunk:
                break
            raw.extend(chunk)
    except BlockingIOError:
        raise InputError("standard input is not ready; use a blocking stream.") from None
    except (AttributeError, OSError, ValueError):
        raise InputError("could not read standard input.") from None
    return _decode_input(raw, format_name)


def _decode_input(raw, format_name):
    if len(raw) > MAX_INPUT_BYTES:
        raise InputError("input is too large (limit 2 MB).")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError("input must be UTF-8 text.") from None

    if format_name == "yaml":
        return _load_yaml(text)
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_constant,
            parse_int=_bounded_int,
            parse_float=_finite_float,
        )
    except Exception:
        raise InputError("invalid JSON input.") from None


class _MigrationArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, "error: use --stdin json or --stdin yaml; filenames are not accepted.\n")


def main(argv=None):
    parser = _MigrationArgumentParser(
        prog="migrate_orchestrate.py",
        description=(
            "Offline migration preview: read one JSON/YAML stream "
            "and print a disabled Orchestra draft policy to stdout."
        ),
        epilog=(
            "Sanitize stdin: remove endpoints and credentials, including from routing fields. "
            "The converter drops recognized endpoint and credential shapes in route labels; "
            "it is not a general URL or secret detector. "
            "Inspect stdout and stderr before using or sharing the draft."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("--stdin", choices=("json", "yaml"), required=True,
                        help="read a redirected blocking JSON or YAML stream through EOF")
    parser.add_argument("--report", action="store_true",
                        help="wrap the disabled policy and diagnostic categories in a Desktop review document")
    args = parser.parse_args(argv)

    try:
        policy, warnings, diagnostics = _migrate(_load_stdin(args.stdin))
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
    if args.report:
        print(json.dumps({"schema": "orchestra.migration-report.v1", "policy": policy,
                          "diagnostics": diagnostics}, indent=2))
    else:
        print(json.dumps(policy, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
