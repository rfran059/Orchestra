"""A bounded, no-fallback transport for a Hermes-proven judge binding."""

import asyncio
import json
from time import monotonic
from urllib.parse import urlsplit

from .review_judge import Binding, JudgeNotVerified, JudgeUnavailable

_MAX_WIRE_BYTES = 65_536
_MAX_OUTPUT_TOKENS = 1_024


def _config():
    from hermes_cli.config import load_config_readonly

    return load_config_readonly()


def _bind_named(config, provider, model):
    from hermes_cli.runtime_provider_custom import bind_direct_named_child

    return bind_direct_named_child(config, provider, model)


def _resolve_reasoning_config(config, model):
    """Use Hermes' canonical per-model-over-global effort resolver."""
    from hermes_constants import resolve_reasoning_config

    return resolve_reasoning_config(config, model)


def _binding_effort(resolved):
    """Translate a resolved Hermes reasoning config into the binding's wire level."""
    if resolved is None:
        return None
    if type(resolved) is not dict or type(resolved.get("enabled")) is not bool:
        raise ValueError("Unsupported session reasoning configuration.")
    if resolved["enabled"] is False:
        return "none"
    effort = resolved.get("effort")
    if type(effort) is not str or not effort:
        raise ValueError("Unsupported session reasoning configuration.")
    return effort


def _session_model_config(session_id):
    from hermes_constants import get_hermes_home
    from persistence.core.errors import PersistenceError
    from persistence_assembly import open_persistence_reader

    try:
        with open_persistence_reader(get_hermes_home(), patience_s=0.25, record_init_error=False) as store:
            row = store.sessions.get(session_id)
            return row.model_config if row is not None else None
    except PersistenceError:
        return None


def main_binding(session_id=None):
    """Resolve the session's persisted main route, never the profile's model slot."""
    if type(session_id) is not str or not session_id:
        return None
    try:
        session = _session_model_config(session_id)
        if not isinstance(session, dict):
            return None
        # Hermes resume prioritizes gateway_runtime's primary route over the top-level snapshot.
        route = session.get("gateway_runtime") or session
        if not isinstance(route, dict) or route.get("api_mode") not in ("chat_completions", "codex_responses"):
            return None
        api_mode = route["api_mode"]
        provider, model, base_url = (route.get(key) for key in ("provider", "model", "base_url"))
        if (type(provider) is not str or provider.lower() in {"custom", "auto", "default", "inherit"}
                or type(base_url) is not str or not base_url or base_url != base_url.strip()):
            return None
        config = _config()
        if api_mode == "chat_completions" and not provider.startswith("custom:"):
            from hermes_cli.runtime_provider_custom import canonical_named_provider_selector

            provider = canonical_named_provider_selector(provider, config) or provider
        resolved = route.get("reasoning_config")
        if resolved is None and (route is session or session.get("model") == model):
            resolved = session.get("reasoning_config")
        if resolved is None:
            resolved = _resolve_reasoning_config(config, model)
        binding = Binding(provider, model, _binding_effort(resolved), expected_base_url=base_url.rstrip("/"),
                          api_mode=api_mode)
        return binding if binding.valid() else None
    except (AttributeError, ImportError, OSError, TypeError, ValueError):
        return None


def _disclosure_message(artifact, bindings, subject):
    destinations = "\n".join(f"{i}. {binding.provider} / {binding.model}" for i, binding in enumerate(bindings, 1))
    # Hermes Desktop's command card shows the message but can omit the description.
    # Keep the complete disclosure in the message, before the operator can respond.
    return (
        f"Send {subject} for Workflow Judge review?\n"
        f"SHA-256: {artifact}\n"
        f"Judge destinations in order:\n{destinations}\n"
        "This request only; it does not approve the work or a release."
    )


def authorize_disclosure(artifact, bindings):
    """Ask once in the active Hermes chat; it is not run or release approval."""
    try:
        from approval.prompt import request_elicitation_consent
    except ImportError:
        raise JudgeNotVerified("This Hermes host cannot request artifact disclosure in the active session.") from None
    return request_elicitation_consent(
        _disclosure_message(artifact, bindings, "the artifact contents and recorded check statuses"),
        "Orchestra Workflow Judge: one-time disclosure, not owner approval.",
        surface="orchestra-workflow-judge", title="Send this artifact for review?",
    ) == "accept"


def authorize_plan_choice(ask_choice, digest, bindings):
    require_plan_transport()
    if not callable(ask_choice):
        raise JudgeNotVerified("This Hermes chat cannot request disclosure consent for plan review.")
    return ask_choice(_disclosure_message(digest, bindings, "the exact project plan"), [
        {"value": "send", "label": "Send plan for review"}, {"value": "deny", "label": "Do not send"},
    ]) == "send"


def require_plan_transport():
    try:
        from hermes_cli.runtime_provider_custom import bind_direct_named_child
    except ImportError:
        bind_direct_named_child = None
    if not callable(bind_direct_named_child):
        raise JudgeNotVerified("This Hermes host has no exact named Judge transport. No plan was sent. "
                               "Use a compatible host, or /orchestra gates off to approve without a Judge.")


def authorize_plan_disclosure(digest, bindings):
    require_plan_transport()
    return authorize_disclosure(digest, bindings)


async def _request(endpoint, key, payload, timeout):
    import httpx

    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
                async with client.stream("POST", endpoint, json=payload,
                                         headers={"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}) as response:
                    status = response.status_code
                    if status in {401, 403, 404, 408, 410, 429} or 300 <= status < 400 or status >= 500:
                        raise JudgeUnavailable()
                    if status != 200:
                        raise JudgeNotVerified("Workflow Judge not verified: the provider rejected the request.")
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise JudgeNotVerified("Workflow Judge not verified: unsupported response encoding.")
                    data = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(data) + len(chunk) > _MAX_WIRE_BYTES:
                            raise JudgeNotVerified("Workflow Judge not verified: the provider response exceeded the byte limit.")
                        data.extend(chunk)
                    return data
    except (TimeoutError, httpx.RequestError):
        raise JudgeUnavailable() from None


def _send(endpoint, key, payload, timeout):
    try:
        return asyncio.run(_request(endpoint, key, payload, timeout))
    except ImportError:
        raise JudgeUnavailable() from None


def _content(raw):
    try:
        choices = json.loads(raw)["choices"]
        choice, = choices
        content = choice["message"]["content"]
        if choice["finish_reason"] == "stop" and type(content) is str:
            return content
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    raise JudgeNotVerified("Workflow Judge not verified: the provider returned no complete judge report.")


def _responses_content(raw):
    try:
        if raw.lstrip().startswith(b"{"):
            response = json.loads(raw)
        else:
            response = None
            frames = raw.replace(b"\r\n", b"\n").split(b"\n\n")
            for frame in frames:
                data = b"\n".join(line[5:].lstrip(b" ") for line in frame.split(b"\n") if line.startswith(b"data:"))
                if not data or data == b"[DONE]":
                    continue
                event = json.loads(data)
                kind = event["type"]
                if kind in ("error", "response.failed", "response.incomplete", "response.cancelled"):
                    raise ValueError("Unsuccessful Responses stream")
                if kind == "response.completed":
                    if response is not None:
                        raise ValueError("Ambiguous Responses stream")
                    response = event["response"]
        if response["status"] == "completed":
            outputs = [item for item in response["output"] if item["type"] != "reasoning"]
            message, = outputs
            part, = message["content"]
            if (message["type"] == "message" and message["role"] == "assistant" and
                    message["status"] == "completed" and part["type"] == "output_text" and type(part["text"]) is str):
                return part["text"]
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    raise JudgeNotVerified("Workflow Judge not verified: the provider returned no complete judge report.")


def _resolve_session_api_key(config, provider):
    """Resolve only this provider's API key and endpoint, never a model runtime fallback."""
    from hermes_cli.auth import AuthError, has_usable_secret, is_known_auth_provider, resolve_api_key_provider_credentials
    from hermes_cli.config_providers import find_provider_entry, is_provider_enabled

    stored, entry = find_provider_entry(config.get("providers"), provider)
    if entry is not None:
        if stored != provider or not is_provider_enabled(entry):
            raise JudgeUnavailable()
        if any(entry.get(key) for key in ("key_cmd", "extra_body", "extra_headers", "request_overrides")):
            raise JudgeUnavailable()
    if not is_known_auth_provider(provider) and entry is None:
        raise JudgeUnavailable()
    try:
        result = resolve_api_key_provider_credentials(provider)
    except AuthError:
        raise JudgeUnavailable() from None
    key, base_url, source = (result.get(field) for field in ("api_key", "base_url", "source"))
    if (result.get("provider") != provider or not has_usable_secret(key) or key == "no-key-required" or
            type(base_url) is not str or type(source) is not str or source.startswith("credential_pool:")):
        raise JudgeUnavailable()
    return base_url, key


def _session_api_key_destination(config, binding):
    """Pin the credential's URL to the saved session; refuse unsafe or changed destinations."""
    url = binding.expected_base_url
    if type(url) is not str or not url or any(ch in "?#\\" or ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        raise JudgeUnavailable()
    parsed = urlsplit(url)
    loopback = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if (not parsed.hostname or parsed.username is not None or parsed.port == 0 or
            (parsed.scheme != "https" and not (parsed.scheme == "http" and loopback))):
        raise JudgeUnavailable()
    actual_url, key = _resolve_session_api_key(config, binding.provider)
    if actual_url.rstrip("/") != url:
        raise JudgeUnavailable()
    return url, key


def _responses_payload(binding, messages):
    if (len(messages) != 2 or any(type(message) is not dict or message.keys() != {"role", "content"} or
                                  type(message["content"]) is not str for message in messages) or
            [message["role"] for message in messages] != ["system", "user"]):
        raise JudgeNotVerified("Workflow Judge not verified: unsupported Responses judge input.")
    rubric, artifact = messages
    payload = {"model": binding.model, "instructions": rubric["content"], "input": [artifact],
               "store": False, "stream": True, "max_output_tokens": _MAX_OUTPUT_TOKENS}
    if binding.reasoning_effort is not None:
        payload["reasoning"] = {"effort": binding.reasoning_effort}
    return payload


def invoke(binding, messages, timeout):
    """Send one request to the exact endpoint; never inherit provider or tool fallbacks."""
    if type(binding) is not Binding or not binding.valid() or timeout <= 0:
        raise JudgeUnavailable()
    deadline = monotonic() + timeout
    try:
        config = _config()
        if binding.expected_base_url is not None and not binding.provider.startswith("custom:"):
            base_url, key = _session_api_key_destination(config, binding)
        else:
            destination = _bind_named(config, binding.provider, binding.model)
            if destination.attestation != (binding.provider, binding.model, binding.api_mode):
                raise JudgeUnavailable()
            base_url, key = destination.base_url.rstrip("/"), destination.api_key
            if binding.expected_base_url is not None and base_url != binding.expected_base_url:
                raise JudgeUnavailable()
    except (ImportError, OSError, TypeError, ValueError):
        raise JudgeUnavailable() from None
    responses = binding.api_mode == "codex_responses"
    if responses:
        payload = _responses_payload(binding, messages)
    else:
        payload = {"model": binding.model, "messages": messages, "max_tokens": _MAX_OUTPUT_TOKENS, "stream": False}
        if binding.reasoning_effort is not None:
            payload["reasoning_effort"] = binding.reasoning_effort
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise JudgeUnavailable()
    data = _send(base_url + ("/responses" if responses else "/chat/completions"), key, payload, remaining)
    return _responses_content(data) if responses else _content(data)
