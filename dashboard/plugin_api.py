"""Authenticated Hermes REST surface for live policy and bounded activity."""

from functools import partial
import hashlib
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sqlite3
import sys

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

# Hermes loads this file as a standalone module, including in hosted isolation.

_ENGINE_PREFIX = "hermes_dashboard_plugin_orchestra_engine_"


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
    name = f"{_ENGINE_PREFIX}{_engine_digest(directory)}"
    if name not in sys.modules:
        spec = spec_from_file_location(name, directory / "__init__.py", submodule_search_locations=[str(directory)])
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load Orchestra's engine.")
        module = module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            for key in list(sys.modules):
                if key == name or key.startswith(name + "."):
                    sys.modules.pop(key, None)
            raise
    for key, module in list(sys.modules.items()):
        if key == name or not key.startswith(_ENGINE_PREFIX):
            continue
        origin = getattr(module, "__file__", None)
        try:
            stale = bool(origin) and Path(str(origin)).resolve().is_relative_to(directory.resolve())
        except (OSError, RuntimeError, ValueError):
            stale = False
        if stale:
            sys.modules.pop(key, None)
    return name


def _modules():
    name = _load_engine()
    return (import_module(f"{name}.host"), import_module(f"{name}.state"),
            import_module(f"{name}.workflow"))


MAX_BODY_BYTES = 65_536


def _authorized(request: Request):
    if getattr(request.state, "hosted_http_authenticated", None) is False:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if getattr(request.state, "hosted_http_authenticated", None) is True:
        return
    from hermes_cli.plugin_host_http_auth import admitted_for_sensitive_route
    if not admitted_for_sensitive_route(request):
        raise HTTPException(status_code=401, detail="Unauthorized")


router = APIRouter(dependencies=[Depends(_authorized)])


_NO_STORE = {"Cache-Control": "no-store"}


def _ok(payload):
    return JSONResponse(content=payload, headers=_NO_STORE)


def _error(status, message):
    return JSONResponse(status_code=status, content={"ok": False, "error": message}, headers=_NO_STORE)


@router.get("/overview")
def overview():
    try:
        host, errors, workflow = _modules()
    except (ImportError, OSError, sqlite3.Error, json.JSONDecodeError):
        return _error(503, "Orchestra state is unavailable.")
    try:
        return _ok({"ok": True, **host.profile_state().overview(), "workflows": workflow.catalog()})
    except (errors.PolicyError, errors.Refused, sqlite3.Error, OSError, json.JSONDecodeError):
        return _error(503, "Orchestra state is unavailable.")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


async def _read_policy(request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return None, _error(415, "Send application/json.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            return None, _error(413, "Policy request exceeds 64 KiB.")
        data.extend(chunk)
    try:
        body = json.loads(data, object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError):
        return None, _error(422, "Policy request must be valid JSON with unique keys.")
    if type(body) is not dict or set(body) != {"revision", "policy"}:
        return None, _error(422, "Supply revision and policy only.")
    return body, None


def _save(host, body):
    return host.profile_state().save_policy(body["revision"], body["policy"])


@router.put("/policy")
async def save_policy(request: Request):
    body, error = await _read_policy(request)
    if error is not None:
        return error
    try:
        host, errors, _ = _modules()
    except (ImportError, OSError, sqlite3.Error, json.JSONDecodeError):
        return _error(503, "Orchestra state is unavailable; no change was committed.")
    try:
        revision, policy = await run_in_threadpool(partial(_save, host, body))
    except errors.Conflict as exc:
        return _error(409, str(exc))
    except errors.PolicyError as exc:
        return _error(422, str(exc))
    except (errors.Refused, OSError, sqlite3.Error, json.JSONDecodeError):
        return _error(503, "Orchestra state is unavailable; no change was committed.")
    return _ok({"ok": True, "revision": revision, "policy": policy})
