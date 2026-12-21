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


@lru_cache
def get_client() -> anthropic.Anthropic:
    # Resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
    return anthropic.Anthropic()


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


def _raise_unavailable(exc: Exception) -> None:
    log.warning("llm call failed", extra={"data": {"error": type(exc).__name__}})
    raise ServiceUnavailable("The language model is unavailable right now") from exc


def stream_text(system: str, messages: list[dict]) -> Iterator[str]:
    """Yield text deltas. Raises ServiceUnavailable on API errors; yields a notice on refusal."""
    if not get_settings().llm_enabled:
        raise ServiceUnavailable("LLM disabled (NEXUS_LLM_ENABLED=false)")
    try:
        with get_client().beta.messages.stream(**base_params(system, messages)) as stream:
            yield from stream.text_stream
            final = stream.get_final_message()
    except (anthropic.APIConnectionError, anthropic.APIStatusError) as exc:
        _raise_unavailable(exc)
        return
    if final.stop_reason == "refusal":
        yield "\n\nI can't help with that request."
    elif final.stop_reason == "max_tokens":
        yield "\n\n(answer truncated)"


def create(system: str, messages: list[dict], **extra: Any):
    """Non-streaming call for tool loops. Returns the SDK message object."""
    if not get_settings().llm_enabled:
        raise ServiceUnavailable("LLM disabled (NEXUS_LLM_ENABLED=false)")
    params = base_params(system, messages, **extra)
    params["max_tokens"] = min(params["max_tokens"], 16000)
    try:
        return get_client().beta.messages.create(**params)
    except (anthropic.APIConnectionError, anthropic.APIStatusError) as exc:
        _raise_unavailable(exc)
