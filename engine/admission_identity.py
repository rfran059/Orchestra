"""Admission identities and compatibility keys; never resolve credentials here."""

from .policy import PROVIDER, valid_identifier

# These are the inference-auth synonyms from Hermes a6a705983d77. Generic
# local selectors that can resolve to different endpoints are not one group.
# Keep custom:<name> opaque: its spelling identifies a named configuration.
_GROUPS = {
    "actual": ("actual-computer", "actualcomputer", "aci"),
    "ai-gateway": ("aigateway", "vercel", "vercel-ai-gateway"),
    "alibaba-coding-plan": ("alibaba_coding", "alibaba-coding", "alibaba_coding_plan"),
    "anthropic": ("claude", "claude-code"),
    "arcee": ("arcee-ai", "arceeai"),
    "bedrock": ("aws", "aws-bedrock", "amazon-bedrock", "amazon"),
    "gemini": ("google", "google-gemini", "google-ai-studio"),
    "gmi": ("gmi-cloud", "gmicloud"),
    "huggingface": ("hf", "hugging-face", "huggingface-hub"),
    "kilocode": ("kilo", "kilo-code", "kilo-gateway"),
    "kimi-coding": ("kimi", "kimi-for-coding", "moonshot"),
    "kimi-coding-cn": ("kimi-cn", "moonshot-cn"),
    "lmstudio": ("lm-studio", "lm_studio"),
    "minimax-cn": ("minimax-china", "minimax_cn"),
    "minimax-oauth": ("minimax-portal", "minimax-global", "minimax_oauth"),
    "ollama-cloud": ("ollama_cloud",),
    "openai-codex": ("chatgpt", "chatgpt-codex"),
    "opencode-go": ("go", "opencode-go-sub"),
    "opencode-zen": ("opencode", "zen"),
    "qwen-oauth": ("qwen-portal", "qwen-cli"),
    "stepfun": ("step", "stepfun-coding-plan"),
    "tencent-tokenhub": ("tencent", "tokenhub", "tencent-cloud", "tencentmaas"),
    "tencent-tokenplan": ("tokenplan", "tencent-lkeap"),
    "xai": ("x-ai", "x.ai", "grok"),
    "xai-oauth": ("x-ai-oauth", "grok-oauth", "xai-grok-oauth"),
    "xiaomi": ("mimo", "xiaomi-mimo"),
    "zai": ("glm", "z-ai", "z.ai", "zhipu"),
}
_CANONICAL = {alias: name for name, aliases in _GROUPS.items() for alias in aliases}


def provider_key(provider: str) -> str:
    name = provider.casefold()
    return _CANONICAL.get(name, name)


def provider_history_keys(provider: str) -> tuple[str, ...]:
    """Return the disk keys that share one admission budget."""
    key = provider_key(provider)
    return (key, *_GROUPS.get(key, ()))


def has_admission_conflict(aliases) -> bool:
    identities = {(provider_key(entry["provider"]), entry["model"]) for entry in aliases.values()}
    return len(identities) != len(aliases)


def _verified_key(provider, proof):
    if type(proof) is not dict or proof.keys() != {"status", "selector"}:
        return None
    selector = proof["selector"]
    if not valid_identifier(selector, PROVIDER) or selector != selector.lower():
        return None
    if proof["status"] == "named" and selector.startswith("custom:") and selector == provider:
        return selector
    if (proof["status"] == "built_in" and ":" not in selector and ":" not in provider
            and selector not in {"auto", "custom", "default", "inherit"} and provider.casefold() != "custom"):
        return f"builtin:{selector}"
    return None


def verified_identities(aliases, identify):
    """Only accept positive, credential-free proofs from a trusted host callback."""
    if identify is None:
        return {}
    providers = {entry["provider"] for entry in aliases.values()}
    keys = {provider: _verified_key(provider, identify(provider)) for provider in sorted(providers)}
    return {alias: keys[entry["provider"]] for alias, entry in aliases.items() if keys[entry["provider"]] is not None}


def has_verified_conflict(aliases, identities):
    return len({(identity, aliases[alias]["model"]) for alias, identity in identities.items()}) != len(identities)