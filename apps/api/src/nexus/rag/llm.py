"""Thin wrapper around the Anthropic SDK so the rest of the app never imports it directly."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import anthropic

from nexus.core.config import get_settings
from nexus.core.errors import ServiceUnavailable
from nexus.core.logging import get_logger

log = get_logger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMUnavailable(ServiceUnavailable):
    """Claude could not be reached or rejected the call. `reason` is safe to show users."""

    def __init__(self, reason: str):
        super().__init__(f"The language model is unavailable: {reason}")
        self.reason = reason


@lru_cache
def get_client() -> anthropic.Anthropic:
    s = get_settings()
    key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else None
    # With no key here the SDK resolves ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
    return (
        anthropic.Anthropic(api_key=key, timeout=s.llm_timeout_seconds)
        if key
        else (anthropic.Anthropic(timeout=s.llm_timeout_seconds))
    )


def base_params(system: str, messages: list[dict], **extra: Any) -> dict[str, Any]:
    s = get_settings()
    params: dict[str, Any] = {
        "model": s.llm_model,
        "max_tokens": s.llm_max_tokens,
        "system": system,
        "messages": messages,
        # Thinking is adaptive by default on current models; effort is the depth control.
        "output_config": {"effort": s.llm_effort},
        **extra,
    }
    if s.llm_fallbacks:
        # On a safety refusal the API re-runs the request on a fallback model in the same call.
        params["betas"] = [FALLBACK_BETA]
        params["fallbacks"] = "default"
    return params


def _reason(exc: Exception) -> str:
    if isinstance(exc, TypeError):  # raised by the SDK when no credentials can be resolved
        return "no Claude credentials are configured on the server"
    if isinstance(exc, anthropic.AuthenticationError):
        return "the server's Claude API key was rejected"
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "the server's Claude credentials lack permission for this model"
    if isinstance(exc, anthropic.RateLimitError):
        return "the Claude API rate limit was reached; try again shortly"
    if isinstance(exc, anthropic.APITimeoutError):
        return "the request to Claude timed out"
    if isinstance(exc, anthropic.APIConnectionError):
        return "the server could not connect to the Claude API"
    if isinstance(exc, anthropic.APIStatusError):
        if "credit balance" in str(exc).lower():
            return "the Claude account has no API credits left; add credits in the Claude Console"
        return f"the Claude API returned an error (HTTP {exc.status_code})"
    return "the call to Claude failed"


def _raise_unavailable(exc: Exception) -> None:
    reason = _reason(exc)
    # Log the type and reason only: SDK messages can echo request details.
    log.warning("llm call failed", extra={"data": {"error": type(exc).__name__, "reason": reason}})
    raise LLMUnavailable(reason) from exc


_LLM_ERRORS = (anthropic.AnthropicError, TypeError)


def stream_text(system: str, messages: list[dict]) -> Iterator[str]:
    """Yield text deltas. Raises ServiceUnavailable on API errors; yields a notice on refusal."""
    if not get_settings().llm_enabled:
        raise LLMUnavailable("it is turned off (NEXUS_LLM_ENABLED=false)")
    try:
        with get_client().beta.messages.stream(**base_params(system, messages)) as stream:
            yield from stream.text_stream
            final = stream.get_final_message()
    except _LLM_ERRORS as exc:
        _raise_unavailable(exc)
        return
    if final.stop_reason == "refusal":
        yield "\n\nI can't help with that request."
    elif final.stop_reason == "max_tokens":
        yield "\n\n(answer truncated)"


def create(system: str, messages: list[dict], **extra: Any):
    """Non-streaming call for tool loops. Returns the SDK message object."""
    if not get_settings().llm_enabled:
        raise LLMUnavailable("it is turned off (NEXUS_LLM_ENABLED=false)")
    params = base_params(system, messages, **extra)
    params["max_tokens"] = min(params["max_tokens"], 16000)
    try:
        return get_client().beta.messages.create(**params)
    except _LLM_ERRORS as exc:
        _raise_unavailable(exc)
