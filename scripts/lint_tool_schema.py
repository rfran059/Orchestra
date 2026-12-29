"""Lint Orchestra's registered tools and task parameter fragments offline.

Checks tool and fragment-field descriptions, not workflow argument descriptions.
Checks required lists at the parameter root and through properties and single
items schemas (maximum 16 levels below the root). No $ref, composition or
other JSON Schema semantics, and no Hermes registry or profile access.
"""

import argparse
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MAX_DEPTH = 16


def _has_text(value):
    return isinstance(value, str) and bool(value.strip())


def _check_description(schema, path, errors):
    if not _has_text(schema.get("description")):
        errors.append(f"{path}.description: expected a non-blank string")


def _check_required(required, properties, path, errors):
    if not isinstance(required, list):
        errors.append(f"{path}: expected an array")
        return
    seen = set()
    for index, name in enumerate(required):
        item = f"{path}[{index}]"
        if not _has_text(name):
            errors.append(f"{item}: expected a non-blank string")
            continue
        if name in seen:
            errors.append(f"{item}: duplicate name {name!r}")
        if name not in properties:
            errors.append(f"{item}: {name!r} is not declared in properties")
        seen.add(name)


def _check_schema(schema, path, errors, *, depth=0, describe_fields=False):
    if depth > MAX_DEPTH:
        errors.append(f"{path}: schema depth exceeds {MAX_DEPTH}")
        return
    if not isinstance(schema, dict):
        errors.append(f"{path}: expected a schema object")
        return
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        errors.append(f"{path}.properties: expected an object")
        properties = {}
    if "required" in schema:
        _check_required(schema["required"], properties, f"{path}.required", errors)
    for name, field in properties.items():
        field_path = f"{path}.properties[{name!r}]"
        if describe_fields and isinstance(field, dict):
            _check_description(field, field_path, errors)
        _check_schema(field, field_path, errors, depth=depth + 1)
    if "items" in schema:
        _check_schema(schema["items"], f"{path}.items", errors, depth=depth + 1)


def lint_registered_tools(registrations):
    errors = []
    first_registration = {}
    for index, (name, schema) in enumerate(registrations):
        path = f"registration[{index}] ({name!r})"
        if not _has_text(name):
            errors.append(f"{path}.name: expected a non-blank registered name")
        elif name in first_registration:
            errors.append(f"{path}: duplicate registered tool name {name!r} "
                          f"(first at registration[{first_registration[name]}])")
        else:
            first_registration[name] = index
        if not isinstance(schema, dict):
            errors.append(f"{path}: expected a tool schema object")
            continue
        if schema.get("name") != name:
            errors.append(f"{path}.name: expected registered name {name!r}")
        _check_description(schema, path, errors)
        _check_schema(schema.get("parameters"), f"{path}.parameters", errors)
    return errors


class _RecordingContext:
    def __init__(self):
        self.tools = []

    def register_tool(self, name, toolset, schema, handler):
        self.tools.append((name, schema))

    def register_delegation_provider(self, provider):
        self.provider_type = type(provider)

    @staticmethod
    def register_skill(*args, **kwargs):
        pass

    register_hook = register_command = register_cli_command = register_skill


class _PolicySnapshot:
    def __init__(self, enabled):
        self.enabled = enabled

    def read_policy_snapshot(self):
        return 0, {"enabled": self.enabled, "aliases": {
            "fixture": {"enabled": True, "availability": "configured", "description": "Offline example."},
        }}


def _deny_profile_access(*args, **kwargs):
    raise AssertionError("schema lint must not access a Hermes profile")


def _load_schemas():
    agent = ModuleType("agent")
    agent.__path__ = []
    delegation = ModuleType("agent.delegation_provider")
    delegation.DelegationProvider = type("DelegationProvider", (), {})
    delegation.DelegationRouteError = type("DelegationRouteError", (Exception,), {})
    constants = ModuleType("hermes_constants")
    constants.get_hermes_home = constants.mkdir_under_hermes_home = _deny_profile_access
    spec = importlib.util.spec_from_file_location(
        "_orchestra_tool_schema_lint", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)],
    )
    entry = importlib.util.module_from_spec(spec)
    modules = {mod.__name__: mod for mod in (agent, delegation, constants, entry)}
    ctx = _RecordingContext()
    # Import the actual entrypoint, but never load Hermes or write bytecode.
    with patch.dict(sys.modules, modules), patch.object(sys, "dont_write_bytecode", True):
        spec.loader.exec_module(entry)
        entry.register(ctx)
        fragments = [(label, ctx.provider_type(_PolicySnapshot(enabled)).task_parameters({}))
                     for label, enabled in (("empty", False), ("configured", True))]
    return ctx.tools, fragments


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        tools, fragments = _load_schemas()
    except Exception as exc:
        print(f"Could not load Orchestra schemas offline: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    errors = lint_registered_tools(tools) if tools else ["No Orchestra tools registered"]
    for label, properties in fragments:
        _check_schema({"properties": properties}, f"task_parameters[{label}]", errors, describe_fields=True)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Schema lint passed: {len(tools)} registered tool(s), {len(fragments)} task parameter fragments")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
