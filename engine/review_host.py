"""A bounded, no-fallback transport for a Hermes-proven judge binding."""

import asyncio
import json
from time import monotonic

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


def _binding_effort(config, model):
    """Translate a resolved Hermes reasoning config into the binding's wire level."""
    resolved = _resolve_reasoning_config(config, model)
    if resolved is None:
        return None
    if type(resolved) is not dict or type(resolved.get("enabled")) is not bool:
        raise ValueError("Unsupported profile reasoning configuration.")
    if resolved["enabled"] is False:
        return "none"
    effort = resolved.get("effort")
    if type(effort) is not str or not effort:
        raise ValueError("Unsupported profile reasoning configuration.")
    return effort


def main_binding():
    """Resolve the active profile's explicit main model, never a goal/auxiliary slot."""
    try:
        config = _config()
        model = config.get("model", {})
        provider = model.get("provider")
        if type(provider) is not str or provider.lower() in {"auto", "default", "inherit"}:
            return None
        if not provider.startswith("custom:"):
            from hermes_cli.runtime_provider_custom import canonical_named_provider_selector

            provider = canonical_named_provider_selector(provider, config)
        model_name = model.get("default")
        binding = Binding(provider, model_name, _binding_effort(config, model_name))
        return binding if binding.valid() else None
    except (AttributeError, ImportError, OSError, ValueError):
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


def invoke(binding, messages, timeout):
    """Send one request to the exact endpoint; never inherit provider or tool fallbacks."""
    if type(binding) is not Binding or not binding.valid() or timeout <= 0:
        raise JudgeUnavailable()
    deadline = monotonic() + timeout
    try:
        destination = _bind_named(_config(), binding.provider, binding.model)
    except (ImportError, OSError, ValueError):
        raise JudgeUnavailable() from None
    if destination.attestation != (binding.provider, binding.model, "chat_completions"):
        raise JudgeUnavailable()
    payload = {"model": binding.model, "messages": messages, "max_tokens": _MAX_OUTPUT_TOKENS, "stream": False}
    if binding.reasoning_effort is not None:
        payload["reasoning_effort"] = binding.reasoning_effort
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise JudgeUnavailable()
    data = _send(destination.base_url.rstrip("/") + "/chat/completions", destination.api_key, payload, remaining)
    return _content(data)
