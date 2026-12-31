"""Authenticated Hermes REST surface for live policy and bounded activity."""

from contextlib import closing
from functools import partial
import hashlib
from http.client import HTTPConnection, HTTPException as HTTPClientError, HTTPSConnection
from importlib import import_module
from importlib.abc import MetaPathFinder
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import sys
import threading
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

# Hermes loads this file as a standalone module, including in hosted isolation.

_ENGINE_PREFIX = "hermes_dashboard_plugin_orchestra_engine_"
# Old and new route handlers can coexist during a Hermes API remount. Keep the
# lock and finder registry with the process state they protect, not the API module.
_ENGINE_LOAD_LOCK, _ENGINE_FINDERS = vars(sys).setdefault(
    "_hermes_orchestra_engine_runtime", (threading.RLock(), {}),
)


class _FreshSourceLoader(SourceFileLoader):
    """Compile Python source directly; never trust a timestamp/size .pyc cache."""

    def get_code(self, fullname):
        source = self.get_source(fullname)
        if source is None:
            raise ImportError("Orchestra engine source is missing.")
        return compile(source, self.path, "exec", dont_inherit=True)


class _EngineFinder(MetaPathFinder):
    """Resolve engine submodules with the fresh loader, avoiding stale bytecode."""

    def __init__(self, package_name, directory):
        self.package_name = package_name
        self.directory = directory

    def find_spec(self, fullname, path=None, target=None):
        prefix = self.package_name + "."
        if not fullname.startswith(prefix):
            return None
        parts = fullname[len(prefix):].split(".")
        if not parts or not all(part.isidentifier() for part in parts):
            return None
        base = self.directory.joinpath(*parts)
        candidate = base / "__init__.py"
        if candidate.is_file():
            return spec_from_file_location(
                fullname, candidate, loader=_FreshSourceLoader(fullname, str(candidate)),
                submodule_search_locations=[str(base)])
        candidate = base.with_suffix(".py")
        if candidate.is_file():
            return spec_from_file_location(fullname, candidate, loader=_FreshSourceLoader(fullname, str(candidate)))
        return None


def _evict_engine(name):
    for key in list(sys.modules):
        if key == name or key.startswith(name + "."):
            sys.modules.pop(key, None)
    finder = _ENGINE_FINDERS.pop(name, None)
    if finder in sys.meta_path:
        sys.meta_path.remove(finder)


def _directory_key(directory):
    normalized = os.path.normcase(str(directory.resolve()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _engine_digest(directory):
    digest = hashlib.sha256()
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix == ".py")
    if not files:
        raise ImportError("Orchestra's engine source is missing.")
    for path in files:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()[:20]


def _load_engine():
    """Load the engine keyed by its full source digest; evict older generations.

    A source-only reload (no dashboard file changed) is not seen by Hermes's API
    remount, so every request resolves this digest before using engine code.
    Modules carry the dashboard prefix but live outside the dashboard directory,
    so Hermes's own eviction does not reach them; this loader retires them.
    """
    directory = Path(__file__).resolve().parents[1] / "engine"
    with _ENGINE_LOAD_LOCK:
        digest = _engine_digest(directory)
        namespace = f"{_ENGINE_PREFIX}{_directory_key(directory)}_"
        name = f"{namespace}{digest}"
        if name not in sys.modules:
            root = directory / "__init__.py"
            if not root.is_file():
                raise ImportError("Cannot load Orchestra's engine.")
            spec = spec_from_file_location(
                name, root, loader=_FreshSourceLoader(name, str(root)), submodule_search_locations=[str(directory)])
            if spec is None or spec.loader is None:
                raise ImportError("Cannot load Orchestra's engine.")
            module = module_from_spec(spec)
            sys.modules[name] = module
            finder = _EngineFinder(name, directory)
            sys.meta_path.insert(0, finder)
            _ENGINE_FINDERS[name] = finder
            try:
                spec.loader.exec_module(module)
            except BaseException:
                _evict_engine(name)
                raise
        for key, module in list(sys.modules.items()):
            if (key == name or key.startswith(name + ".") or not key.startswith(_ENGINE_PREFIX)):
                continue
            origin = getattr(module, "__file__", None)
            try:
                stale = bool(origin) and Path(str(origin)).resolve().is_relative_to(directory.resolve())
            except (OSError, RuntimeError, ValueError):
                stale = False
            if stale:
                sys.modules.pop(key, None)
        for old_name in list(_ENGINE_FINDERS):
            if old_name.startswith(namespace) and old_name != name:
                _evict_engine(old_name)
    return name


def _modules():
    with _ENGINE_LOAD_LOCK:
        name = _load_engine()
        try:
            return (import_module(f"{name}.host"), import_module(f"{name}.state"),
                    import_module(f"{name}.policy"), import_module(f"{name}.workflow"))
        except BaseException:
            _evict_engine(name)
            raise


MAX_BODY_BYTES = 65_536
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_MAX_SAFE_INTEGER = 2**53 - 1


def _authorized(request: Request):
    if getattr(request.state, "hosted_http_authenticated", None) is False:
        raise HTTPException(status_code=401, detail="Unauthorized", headers=_NO_STORE)
    if getattr(request.state, "hosted_http_authenticated", None) is True:
        return
    from hermes_cli.plugin_host_http_auth import admitted_for_sensitive_route
    if not admitted_for_sensitive_route(request):
        raise HTTPException(status_code=401, detail="Unauthorized", headers=_NO_STORE)


router = APIRouter(dependencies=[Depends(_authorized)])


_NO_STORE = {"Cache-Control": "no-store"}


def _native_operator(request: Request) -> bool:
    # Hosted admission carries no owner identity. Never infer it from authentication alone.
    principal = getattr(request.state, "native_http_principal", None)
    return (getattr(request.state, "hosted_http_authenticated", None) is None
            and isinstance(principal, dict) and principal.get("purpose") == "native-http"
            and principal.get("capabilities") == frozenset({"http:owner"}))


def _ok(payload):
    return JSONResponse(content=payload, headers=_NO_STORE)


def _error(status, message):
    return JSONResponse(status_code=status, content={"ok": False, "error": message}, headers=_NO_STORE)


def _policy_not_written(status, message):
    """Mark only PUT refusals for which no policy write can have committed."""
    return JSONResponse(status_code=status, content={
        "ok": False, "code": "orchestra_policy_not_written", "error": message,
    }, headers=_NO_STORE)


def _identify_from_request(request):
    from hermes_cli import plugin_host_http_auth

    read = getattr(plugin_host_http_auth, "dashboard_named_provider_selectors", None)
    selectors = read(request) if read is not None else None
    if selectors is None:
        return None
    proven = frozenset(selectors)

    def identify(provider):
        return {"status": "named", "selector": provider} if provider in proven else None

    return identify


_MODEL_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


def _context_window(value):
    return value if type(value) is int and 1024 <= value <= 10_000_000 else None


def _named_custom_entry(config, name):
    if not isinstance(config, dict):
        return None
    providers = config.get("providers")
    entry = providers.get(name) if isinstance(providers, dict) else None
    if isinstance(entry, dict):
        return entry
    legacy = config.get("custom_providers")
    if isinstance(legacy, list):
        matches = [item for item in legacy if isinstance(item, dict) and item.get("name") == name]
        if len(matches) == 1:
            return matches[0]
    return None


def _configured_model_settings(config, provider, model):
    if not provider.startswith("custom:"):
        return {}
    entry = _named_custom_entry(config, provider.removeprefix("custom:"))
    models = entry.get("models") if entry else None
    settings = models.get(model) if isinstance(models, dict) else None
    return settings if isinstance(settings, dict) else {}


def _configured_context_window(config, provider, model, settings):
    """Read Hermes' exact model setting without guessing by model name or shared URL."""
    if not isinstance(config, dict):
        return None
    primary = config.get("model")
    if isinstance(primary, dict) and (primary.get("provider"), primary.get("default")) == (provider, model):
        if window := _context_window(primary.get("context_length")):
            return window
    return _context_window(settings.get("context_length"))


def _loopback_models_route(config, provider):
    """Get an exact configured loopback models URL, never one supplied by the caller."""
    if not isinstance(config, dict) or not isinstance(provider, str) or not provider.startswith("custom:"):
        return None
    providers = config.get("providers")
    if not isinstance(providers, dict):
        return None
    # Only unambiguous keyed declarations are eligible for a live read.
    matches = [providers[key] for key in (provider, provider.removeprefix("custom:")) if key in providers]
    if len(matches) != 1 or not isinstance(matches[0], dict) or matches[0].get("enabled", True) is not True:
        return None
    entry = matches[0]
    endpoint = entry.get("base_url") or entry.get("url") or entry.get("api")
    if not isinstance(endpoint, str) or any(ch in "?#\\" or ord(ch) <= 32 or ord(ch) == 127 for ch in endpoint):
        return None
    try:
        url = urlsplit(endpoint)
        if (url.scheme in ("http", "https") and url.hostname in ("127.0.0.1", "localhost", "::1")
                and url.username is None and url.port != 0):
            return url.scheme, url.hostname, url.port, url.path.rstrip("/") + "/models"
    except ValueError:
        pass
    return None


class _LocalCatalogRead:
    """Read at most once per local endpoint per panel load, including failures."""

    def __init__(self, *, budget=1.25, io_timeout=0.5):
        self.deadline = monotonic() + budget
        self.io_timeout = io_timeout
        self.endpoints = {}

    def model(self, config, provider, model):
        _, models = self.inventory(config, provider)
        return models.get(model, {})

    def inventory(self, config, provider):
        route = _loopback_models_route(config, provider)
        if route is None:
            return "unknown", {}
        if route not in self.endpoints:
            self.endpoints[route] = self._read(route)
        return self.endpoints[route]

    def _read(self, route):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            return "unknown", {}
        scheme, host, port, path = route
        connect = HTTPSConnection if scheme == "https" else HTTPConnection
        try:
            limit = 512 * 1024
            with closing(connect(host, port, timeout=min(remaining, self.io_timeout))) as client:
                try:
                    client.connect()
                except ConnectionRefusedError:
                    return "offline", {}
                # No credential, proxy or redirect; this only reads a models list.
                client.request("GET", path, headers={"Accept": "application/json"})
                with client.getresponse() as response:
                    raw = response.read(limit + 1) if response.status == 200 else b""
            if not raw or len(raw) > limit:
                return "unknown", {}
            rows = json.loads(raw)["data"]
            models, seen = {}, set()
            for row in rows:
                model = row.get("id") if isinstance(row, dict) else None
                if not isinstance(model, str):
                    continue
                if model in seen:
                    models.pop(model, None)
                else:
                    models[model] = row
                seen.add(model)
            return ("online" if models else "unknown"), models
        except (OSError, HTTPClientError, KeyError, TypeError, ValueError, RecursionError):
            return "unknown", {}


def _local_provider_health(provider):
    # Dashboard observation only. An open catalog cannot authorize a bound worker.
    try:
        from hermes_cli.config import load_config_readonly
        config = load_config_readonly()
    except (ImportError, OSError, ValueError):
        return "unknown"
    # Windows loopback may take about two seconds to report connection refusal.
    status, _ = _LocalCatalogRead(budget=2.5, io_timeout=2.5).inventory(config, provider)
    return status


def _local_reasoning_efforts(model):
    reasoning = model.get("reasoning")
    advertised = reasoning.get("supported_efforts") if isinstance(reasoning, dict) else None
    if not isinstance(advertised, list):
        return None
    # Preserve the server's order and exact supported values; never synthesize a tier.
    known = list(dict.fromkeys(level for level in advertised if isinstance(level, str) and level in _MODEL_EFFORTS))
    return known if known or not advertised else None


def _profile_metadata(provider, model, config):
    """Read exact model metadata from the host's registered provider, not an effort ladder."""
    from providers import get_provider_profile

    profile = get_provider_profile(provider)
    if provider.startswith("custom:") and (profile is None or profile.name == "custom"):
        name = provider.removeprefix("custom:")
        profile = get_provider_profile(name)
        if profile is None or profile.name != name:
            return {}, None
        # A custom route with the same name but a different endpoint is not this profile.
        entry = _named_custom_entry(config, name)
        if entry is not None:
            endpoint = entry.get("base_url") or entry.get("url")
            if not isinstance(endpoint, str) or endpoint.rstrip("/") != (profile.base_url or "").rstrip("/"):
                return {}, None
    if profile is None:
        return {}, None
    capabilities = getattr(profile, "model_capabilities", None)
    caps = capabilities.get(model) if isinstance(capabilities, dict) else None
    get_efforts = getattr(profile, "supported_reasoning_efforts", None)
    try:
        levels = get_efforts(model) if callable(get_efforts) else None
    except Exception:
        levels = None
    return caps if isinstance(caps, dict) else {}, levels


def _model_metadata(provider, model, *, local_catalog=None):
    """Best-effort model facts; live local reads are only enabled on panel reads."""
    result = {"provider": provider, "model": model, "context_tokens": None, "vision": None,
              "reasoning": None, "reasoning_efforts": None}
    if not isinstance(provider, str) or not isinstance(model, str) or not provider or not model:
        return result
    config = None
    try:
        from hermes_cli.config import load_config
        config = load_config()
    except Exception:
        pass
    settings = _configured_model_settings(config, provider, model)
    result["context_tokens"] = _configured_context_window(config, provider, model, settings)
    declared, levels = {}, None
    try:
        declared, levels = _profile_metadata(provider, model, config)
    except Exception:
        pass
    if result["context_tokens"] is None:
        result["context_tokens"] = _context_window(declared.get("context_window"))
    local = local_catalog.model(config, provider, model) if local_catalog is not None else {}
    if result["context_tokens"] is None:
        result["context_tokens"] = _context_window(local.get("context_length"))
    caps = None
    try:
        from agent import models_dev
        caps = models_dev.get_model_capabilities(provider, model, config=config)
        if result["context_tokens"] is None:
            lookup = getattr(models_dev, "lookup_models_dev_context", None)
            # The capability summary can synthesize 200K for unrelated overrides.
            # Prefer the host's context-only lookup where the host exposes it.
            window = lookup(provider, model, allow_network=False) if lookup else getattr(caps, "context_window", None)
            result["context_tokens"] = _context_window(window)
    except Exception:
        pass
    for key, field in (("vision", "supports_vision"), ("reasoning", "supports_reasoning")):
        value = declared.get(field, getattr(caps, field, None))
        if isinstance(value, bool):
            result[key] = value
    local_levels = _local_reasoning_efforts(local)
    if local_levels is not None:
        result["reasoning"] = any(level != "none" for level in local_levels)
        levels = local_levels
    if levels is None and provider != "custom":
        try:
            from agent.reasoning_effort import declared_reasoning_efforts
            levels = declared_reasoning_efforts(provider, model, config=config) or None
        except Exception:
            pass
    if levels is None:
        # Hermes' route resolver requires an endpoint; a disabled draft can carry
        # an exact model declaration without provisioning a routable endpoint.
        configured = settings.get("reasoning_efforts")
        if isinstance(configured, list):
            levels = [level for item in configured if isinstance(item, str)
                      and (level := item.strip().lower()) in _MODEL_EFFORTS and level != "ultra"] or None
    if isinstance(levels, (tuple, list)):
        result["reasoning_efforts"] = list(dict.fromkeys(
            level for level in levels if isinstance(level, str) and level in _MODEL_EFFORTS
        ))
    if result["reasoning"] is False:
        result["reasoning_efforts"] = []
    return result


def _model_catalog_for_policy(policy):
    if not isinstance(policy, dict) or not isinstance(policy.get("aliases"), dict):
        return []
    entries = []
    seen = set()
    local_catalog = _LocalCatalogRead()
    for alias in policy["aliases"].values():
        if not isinstance(alias, dict):
            continue
        provider, model = alias.get("provider"), alias.get("model")
        key = (provider, model)
        if key in seen or not isinstance(provider, str) or not isinstance(model, str):
            continue
        seen.add(key)
        entries.append(_model_metadata(provider, model, local_catalog=local_catalog))
    return entries


def _policy_with_catalog(policy, previous):
    """Overlay capabilities and initialize effort only on new model bindings."""
    if not isinstance(policy, dict) or not isinstance(policy.get("aliases"), dict):
        return policy
    previous_aliases = previous["aliases"]
    removed_bindings = {(alias["provider"], alias["model"]) for name, alias in previous_aliases.items()
                        if name not in policy["aliases"]}
    aliases = {}
    changed = False
    for name, alias in policy["aliases"].items():
        if not isinstance(alias, dict):
            aliases[name] = alias
            continue
        provider, model = alias.get("provider"), alias.get("model")
        meta = _model_metadata(provider, model) if isinstance(provider, str) and isinstance(model, str) else None
        updated = dict(alias)
        if meta is not None:
            if isinstance(meta.get("vision"), bool):
                updated["vision"] = meta["vision"]
            if isinstance(meta.get("context_tokens"), int):
                updated["context_tokens"] = meta["context_tokens"]
            efforts = meta.get("reasoning_efforts")
            if (updated.get("reasoning_effort") is None and meta.get("reasoning") is not False
                    and isinstance(efforts, list) and efforts):
                prior = previous_aliases.get(name)
                binding = (provider, model)
                is_new_binding = ((prior["provider"], prior["model"]) != binding if prior is not None
                                  else binding not in removed_bindings)
                if is_new_binding:
                    updated["reasoning_effort"] = next((effort for effort in efforts if effort != "none"), efforts[0])
        if updated != alias:
            changed = True
        aliases[name] = updated
    return {**policy, "aliases": aliases} if changed else policy


@router.get("/model-catalog")
def model_catalog(provider: str = "", model: str = ""):
    try:
        _, _, policy_module, _ = _modules()
    except Exception:
        return _error(503, "Orchestra state is unavailable.")
    if not policy_module.valid_identifier(provider, policy_module.PROVIDER) or not policy_module.valid_identifier(model, policy_module.MODEL):
        return _error(422, "Supply a valid provider and model ID.")
    return _ok({"ok": True, **_model_metadata(provider, model, local_catalog=_LocalCatalogRead())})


def _delegation_readback(host):
    read = getattr(host, "delegation_settings", None)
    return {"delegation": read()} if callable(read) else {}


def _routing_check(store, result, identify):
    policy, revision = result["policy"], result["revision"]
    eligible = [name for name, alias in policy["aliases"].items()
                if alias["enabled"] and alias["availability"] == "configured" and not alias.get("judge_only")]
    if not eligible:
        return {"status": "no_routes", "sampled": 0, "selected": 0}
    scenarios = [{"alias": name, "brief_bytes": 1, "vision_required": False} for name in eligible[:12]]
    try:
        preview = store.preview_route_batch(scenarios, revision=revision,
            draft={"revision": revision, "policy": {**policy, "enabled": True}}, identify=identify)
    except Exception:
        return {"status": "unverified", "sampled": 0, "selected": 0}
    selected = sum(row["proposed"]["selected"] is not None for row in preview["rows"])
    return {"status": "simulated", "sampled": len(scenarios), "selected": selected}


@router.get("/overview")
def overview(request: Request):
    try:
        host, _, _, workflow = _modules()
        identify = _identify_from_request(request)
        # Construct the response here too: corrupt stored text can fail UTF-8 encoding.
        store = host.profile_state()
        result = store.overview(identify=identify)
        return _ok({"ok": True, **result, **_delegation_readback(host), "workflows": workflow.catalog(),
                    "workflow_engine_passed": workflow.check_lifecycle(),
                    "routing_check": _routing_check(store, result, identify),
                    "model_catalog": _model_catalog_for_policy(result.get("policy"))})
    except Exception:
        return _error(503, "Orchestra state is unavailable.")


@router.get("/activity")
def read_activity(request: Request):
    params = request.query_params
    run_ids = params.getlist("run_id")
    if len(run_ids) != 1 or not _RUN_ID.fullmatch(run_ids[0]):
        return _error(422, "Supply one lowercase 32-character hexadecimal run_id.")
    run_id = run_ids[0]
    before = None
    cursors = params.getlist("before")
    if cursors:
        cursor = cursors[0]
        if len(cursors) != 1 or not re.fullmatch(r"[1-9][0-9]{0,15}", cursor) or int(cursor) > _MAX_SAFE_INTEGER:
            return _error(422, "Supply one positive safe integer before cursor.")
        before = int(cursor)
    try:
        host, _, _, _ = _modules()
        events, next_before = host.profile_state().run_activity(run_id, before=before)
        return _ok({"ok": True, "run_id": run_id, "events": events, "next_before": next_before})
    except Exception:
        return _error(503, "Orchestra activity is unavailable.")


def _dashboard_filters(request, fields):
    """Parse unique local filters; Hermes already owns profile selection."""
    params = request.query_params
    if len(params.getlist("profile")) > 1:
        return None
    filters = {}
    for name, value in params.multi_items():
        if name == "profile":
            continue
        if name not in fields or name in filters:
            return None
        filters[name] = value
    return filters


@router.get("/route-activity")
def read_route_activity(request: Request):
    """Read up to 30 route decisions before an exclusive event ID, newest first.

    An exact alias matches the selected route on an admission, or a validated
    alias explicitly listed in the refusal's logged skipped candidates. It does
    not match skipped fallbacks on admissions or infer aliases for early refusals.
    """
    filters = _dashboard_filters(request, {"kind", "role", "alias", "before"})
    if filters is None:
        return _error(422, "Supply kind, role, alias or before at most once each.")
    if "before" in filters:
        cursor = filters["before"]
        if not re.fullmatch(r"[1-9][0-9]{0,15}", cursor) or int(cursor) > _MAX_SAFE_INTEGER:
            return _error(422, "Supply one positive safe integer before cursor.")
        filters["before"] = int(cursor)
    try:
        host, state, policy, _ = _modules()
        if "kind" in filters and filters["kind"] not in state.State.ROUTE_ACTIVITY_KINDS:
            return _error(422, "Kind must be route_admitted or route_refused.")
        if "role" in filters and filters["role"] not in (*policy.ROLES, "model"):
            return _error(422, "Supply a valid role.")
        if "alias" in filters and not policy.valid_identifier(filters["alias"], policy.ALIAS):
            return _error(422, "Supply a valid route alias.")
        events, next_before = host.profile_state().route_activity(**filters)
        return _ok({"ok": True, "events": events, "next_before": next_before})
    except Exception:
        return _error(503, "Orchestra route activity is unavailable.")


@router.get("/policy")
def read_policy():
    """Return policy and host controls, never activity or workflow data."""
    try:
        host, _, _, _ = _modules()
    except Exception:
        return _error(503, "Orchestra state is unavailable.")
    try:
        revision, policy = host.profile_state().get_policy()
        return _ok({"ok": True, "revision": revision, "policy": policy, **_delegation_readback(host)})
    except Exception:
        return _error(503, "Orchestra policy is unavailable.")


@router.get("/provider-health")
def read_provider_health(request: Request):
    """Expose sanitized health for the committed guard, not a caller's target."""
    if _dashboard_filters(request, set()) is None:
        return _error(422, "Provider health uses the saved Orchestra settings.")
    try:
        host, _, _, _ = _modules()
        store = host.profile_state()
        revision, policy = store.read_policy_snapshot()
        guard = policy.get("provider_guard") or {}
        provider = guard.get("provider")
        probe = getattr(host, "observe_provider", None)
        supported = callable(probe) and host.provider_guard_supported() is True
        status = "unknown"
        if supported and guard.get("check_availability") is True:
            observation = probe(provider)
            if observation == "unknown":
                observation = _local_provider_health(provider)
            if observation in ("online", "offline") and store.read_policy_snapshot()[0] == revision:
                status = observation
        return _ok({"supported": supported, "revision": revision,
                    "provider": provider, "status": status})
    except Exception:
        return _error(503, "Orchestra provider health is unavailable.")


@router.get("/workflow-runs")
def read_workflow_queue(request: Request):
    """List retained workflow summaries by descending run ID, without evidence or authority."""
    fields = {"state": "state", "workflow": "workflow_name", "run_id": "run_id", "cursor": "cursor", "needs": "needs"}
    query = _dashboard_filters(request, fields)
    if query is None:
        return _error(422, "Supply state, workflow, run ID, needs or cursor at most once each.")
    for name in {"run_id", "cursor"} & query.keys():
        if not re.fullmatch(r"[0-9a-f]{32}", query[name]):
            return _error(422, "Supply lowercase 32-character hexadecimal run IDs and cursors.")
    filters = {fields[name]: value for name, value in query.items()}
    try:
        host, state, _, workflow = _modules()
        if "state" in filters and filters["state"] not in workflow.STATES:
            return _error(422, "Choose a known workflow state.")
        if "workflow_name" in filters and not any(row["id"] == filters["workflow_name"] for row in workflow.catalog()):
            return _error(422, "Choose a known workflow name.")
        if "needs" in filters and filters["needs"] not in state.WorkflowStore.NEEDS_CODES:
            return _error(422, "Choose a known operator need.")
        page = state.WorkflowStore(host.profile_state()).operator_queue(**filters)
        return _ok({"ok": True, "runs": page["runs"], "next_cursor": page.get("next_cursor")})
    except Exception:
        return _error(503, "Orchestra workflow queue is unavailable.")


@router.get("/workflow-runs/{run_id}")
def read_workflow_run(run_id: str, request: Request):
    try:
        host, state, _, _ = _modules()
        detail = state.WorkflowStore(host.profile_state()).operator_detail(run_id)
    except Exception:
        return _error(503, "Orchestra workflow state is unavailable.")
    if detail is None:
        return _error(404, "Workflow run not found.")
    return _ok({"ok": True, **detail, "operator_writes": _native_operator(request)})


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Non-finite JSON number.")


async def _read_json(request, *, limit, label, limit_label):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return None, (415, "Send application/json.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            return None, (413, f"{label} request exceeds {limit_label}.")
        data.extend(chunk)
    try:
        body = json.loads(data, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None, (422, f"{label} request must be valid JSON with unique keys.")
    return body, None


async def _read_policy(request):
    body, error = await _read_json(request, limit=MAX_BODY_BYTES, label="Policy", limit_label="64 KiB")
    if error is not None:
        return None, _policy_not_written(*error)
    if type(body) is not dict or set(body) != {"revision", "policy"}:
        return None, _policy_not_written(422, "Supply revision and policy only.")
    return body, None


@router.get("/projects")
def read_projects():
    try:
        host, _, _, _ = _modules()
        return _ok({"ok": True, "projects_directory": host.profile_projects().read()})
    except (OSError, sqlite3.Error, ValueError):
        return _error(503, "Orchestra could not read the Projects directory setting.")


def _save_projects(raw):
    host, state, _, _ = _modules()
    try:
        directory = host.profile_projects().save(raw)
    except state.Refused as exc:
        return _error(422, str(exc))
    return _ok({"ok": True, "projects_directory": directory})


@router.put("/projects")
async def save_projects(request: Request):
    body, error = await _read_json(request, limit=8192, label="Projects directory", limit_label="8 KiB")
    if error is not None:
        return _error(*error)
    if type(body) is not dict or body.keys() != {"projects_directory"}:
        return _error(422, "Supply projects_directory only.")
    try:
        return await run_in_threadpool(_save_projects, body["projects_directory"])
    except (OSError, sqlite3.Error, ValueError):
        return _error(503, "The Hermes host could not access the Projects directory or save the setting.")


@router.post("/route-preview")
async def route_preview(request: Request):
    body, error = await _read_json(request, limit=MAX_BODY_BYTES, label="Route preview", limit_label="64 KiB")
    if error is not None:
        return _error(*error)
    if type(body) is not dict or body.keys() not in ({"scenario"}, {"scenario", "draft"}):
        return _error(422, "Supply a route scenario and optional policy draft.")
    draft = body.get("draft")
    if "draft" in body and (type(draft) is not dict or draft.keys() != {"revision", "policy"}):
        return _error(422, "Supply revision and policy only in a route preview draft.")
    try:
        host, state, _, _ = await run_in_threadpool(_modules)
        identify = _identify_from_request(request)
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    try:
        brief = state.Brief.parse_scenario(body["scenario"])
        preview = await run_in_threadpool(lambda: host.profile_state().preview_route(brief, draft=draft, identify=identify))
    except state.PolicyError as exc:
        return _error(422, str(exc))
    except state.Conflict as exc:
        return _error(409, str(exc))
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    return _ok({"ok": True, **preview})


@router.post("/route-intake")
async def route_intake(request: Request):
    body, error = await _read_json(request, limit=4096, label="Route intake", limit_label="4 KiB")
    if error is not None:
        return _error(*error)
    try:
        host, state, _, _ = await run_in_threadpool(_modules)
        identify = _identify_from_request(request)
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    try:
        preview = await run_in_threadpool(lambda: host.profile_state().plan_route(body, identify=identify))
    except state.PolicyError as exc:
        return _error(422, str(exc))
    except state.Conflict as exc:
        return _error(409, str(exc))
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    return _ok({"ok": True, **preview})


@router.post("/route-batch-preview")
async def route_batch_preview(request: Request):
    body, error = await _read_json(request, limit=MAX_BODY_BYTES, label="Batch preview", limit_label="64 KiB")
    if error is not None:
        return _error(*error)
    if type(body) is not dict or body.keys() not in ({"revision", "scenarios"}, {"revision", "scenarios", "draft"}):
        return _error(422, "Supply revision, ordered route scenarios, and optional policy draft.")
    draft = body.get("draft")
    if "draft" in body and (type(draft) is not dict or draft.keys() != {"revision", "policy"}):
        return _error(422, "Supply revision and policy only in a batch preview draft.")
    try:
        host, state, _, _ = await run_in_threadpool(_modules)
        identify = _identify_from_request(request)
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    try:
        preview = await run_in_threadpool(lambda: host.profile_state().preview_route_batch(
            body["scenarios"], revision=body["revision"], draft=draft, identify=identify))
    except state.PolicyError as exc:
        return _error(422, str(exc))
    except state.Conflict as exc:
        return _error(409, str(exc))
    except Exception:
        return _error(503, "Orchestra route state is unavailable.")
    return _ok({"ok": True, **preview})


def _operator_step(host, state, run_id, action, body):
    store = state.WorkflowStore(host.profile_state())
    if action == "record_judge_verdict":
        verdict = {key: body[key] for key in ("decision", "report_digest")}
        return store.operator_step(run_id, body["version"], action, artifact=body["artifact"], verdict=verdict)
    return store.operator_step(run_id, body["version"], action, artifact=body["artifact"],
                               check=body.get("check"), outcome=body.get("outcome"))


async def _write_workflow_evidence(run_id, request, *, action, label, fields):
    if not _native_operator(request):
        return _error(403, "Workflow evidence writes require a Hermes native owner connection.")
    body, error = await _read_json(request, limit=1024, label=label, limit_label="1 KiB")
    if error is not None:
        return _error(*error)
    if type(body) is not dict or body.keys() != fields:
        return _error(422, f"Supply exactly these fields: {', '.join(sorted(fields))}.")
    try:
        host, state, _, workflow = await run_in_threadpool(_modules)
    except Exception:
        return _error(503, "Orchestra workflow state is unavailable.")
    try:
        run = await run_in_threadpool(_operator_step, host, state, run_id, action, body)
    except state.Conflict as exc:
        return _error(409, str(exc))
    except (state.PolicyError, workflow.WorkflowError) as exc:
        return _error(422, str(exc))
    except state.Refused:
        return _error(422, "The requested workflow run or artifact could not be accepted.")
    except Exception:
        return _error(503, f"{label} write outcome could not be confirmed.")
    receipt = {key: run[key] for key in ("id", "version", "revision", "artifact")}
    if action == "approve":
        receipt["approval"] = run["evidence"]["approval"]
    elif action == "record_judge_verdict":
        receipt["judge_verdict"] = run["evidence"]["judge_verdict"]
    else:
        receipt.update(check=body["check"], outcome=body["outcome"])
    return _ok({"ok": True, **receipt})


@router.post("/workflow-runs/{run_id}/checks")
async def record_workflow_check(run_id: str, request: Request):
    return await _write_workflow_evidence(run_id, request, action="record_check", label="Workflow check",
                                          fields={"version", "artifact", "check", "outcome"})


@router.post("/workflow-runs/{run_id}/judge-verdict")
async def record_judge_verdict(run_id: str, request: Request):
    return await _write_workflow_evidence(run_id, request, action="record_judge_verdict", label="Judge verdict",
                                          fields={"version", "artifact", "decision", "report_digest"})


def _judge_adapter(host):
    return import_module(f"{host.__package__}.review_host")


@router.post("/workflow-runs/{run_id}/workflow-judge")
async def run_workflow_judge(run_id: str, request: Request):
    if not _native_operator(request):
        return _error(403, "Running the Orchestra Workflow Judge requires a Hermes native owner connection.")
    body, error = await _read_json(request, limit=MAX_BODY_BYTES, label="Workflow Judge", limit_label="64 KiB")
    if error is not None:
        return _error(*error)
    if (type(body) is not dict or body.keys() != {"version", "artifact", "artifact_text", "confirm"}
            or body["confirm"] is not True):
        return _error(422, "Supply version, artifact, artifact_text and explicit confirmation to send the artifact.")
    try:
        host, state, _, workflow = await run_in_threadpool(_modules)
        adapter = _judge_adapter(host)
    except Exception:
        return _error(503, "Orchestra Workflow Judge is unavailable on this host.")
    try:
        run = await run_in_threadpool(
            state.WorkflowStore(host.profile_state()).run_judge,
            run_id, body["version"], body["artifact"], body["artifact_text"],
            invoke=adapter.invoke, main=adapter.main_binding,
        )
    except state.Conflict as exc:
        return _error(409, str(exc))
    except (state.PolicyError, workflow.WorkflowError, state.Refused) as exc:
        return _error(422, str(exc))
    except Exception:
        return _error(503, "Workflow Judge outcome could not be confirmed. Refresh the run before retrying.")
    receipt = {key: run[key] for key in ("id", "version", "revision", "artifact")}
    return _ok({"ok": True, **receipt, "judge_verdict": run["evidence"]["judge_verdict"]})


@router.post("/workflow-runs/{run_id}/approval")
async def approve_workflow_run(run_id: str, request: Request):
    return await _write_workflow_evidence(run_id, request, action="approve", label="Workflow approval",
                                          fields={"version", "artifact"})


@router.get("/workflow-runs/{run_id}/archive")
def read_archive_marker(run_id: str):
    try:
        host, state, _, _ = _modules()
        marker = state.WorkflowStore(host.profile_state()).archive_marker(run_id)
    except Exception:
        return _error(503, "Orchestra workflow archive state is unavailable.")
    if marker is None:
        return _error(404, "No retained archive event for this run.")
    return _ok({"ok": True, "archive": marker})


def _archive(host, state, run_id, version, artifact):
    return state.WorkflowStore(host.profile_state()).archive(run_id, version, artifact=artifact)


@router.post("/workflow-runs/{run_id}/archive")
async def archive_workflow_run(run_id: str, request: Request):
    if not _native_operator(request):
        return _error(403, "Archiving workflow runs requires a Hermes native owner connection.")
    body, error = await _read_json(request, limit=1024, label="Workflow archive", limit_label="1 KiB")
    if error is not None:
        return _error(*error)
    if type(body) is not dict or body.keys() != {"version", "artifact"} or not isinstance(body["artifact"], str):
        return _error(422, "Supply version and artifact only.")
    try:
        host, state, _, _ = await run_in_threadpool(_modules)
    except Exception:
        return _error(503, "Orchestra workflow state is unavailable.")
    try:
        run = await run_in_threadpool(_archive, host, state, run_id, body["version"], body["artifact"])
    except state.Conflict as exc:
        return _error(409, str(exc))
    except state.PolicyError as exc:
        return _error(422, str(exc))
    except state.Refused as exc:
        return _error(422, str(exc))
    except Exception:
        return _error(503, "Workflow archive outcome could not be confirmed.")
    receipt = {key: run[key] for key in ("id", "version", "revision", "artifact", "state", "policy_stale")}
    return _ok({"ok": True, "receipt": receipt})


def _save(host, errors, policy_module, body, identify):
    expected = policy_module.integer(body["revision"], "revision", 0, _MAX_SAFE_INTEGER)
    state = host.profile_state()
    revision, previous = state.read_policy_snapshot()
    if revision != expected:
        raise errors.Conflict("Policy changed; refresh and reapply your changes.")
    # A second revision check in the write transaction covers intervening saves.
    return state.save_policy(expected, _policy_with_catalog(body["policy"], previous), identify=identify)


@router.put("/policy")
async def save_policy(request: Request):
    body, error = await _read_policy(request)
    if error is not None:
        return error
    try:
        host, errors, policy_module, _ = await run_in_threadpool(_modules)
    except Exception:
        return _error(503, "Orchestra state is unavailable.")
    try:
        revision, policy = await run_in_threadpool(
            partial(_save, host, errors, policy_module, body, _identify_from_request(request)))
    except errors.Conflict as exc:
        return _policy_not_written(409, str(exc))
    except errors.PolicyError as exc:
        return _policy_not_written(422, str(exc))
    except Exception:
        return _error(503, "The policy write outcome could not be confirmed.")
    return _ok({"ok": True, "revision": revision, "policy": policy})
