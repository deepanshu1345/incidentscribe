"""LLM access. Nothing outside this package imports a provider SDK."""

from __future__ import annotations

from incidentscribe.config import settings
from incidentscribe.llm.base import (
    Completion,
    LLMClient,
    LLMError,
    LLMUnavailable,
    Message,
)
from incidentscribe.llm.chain import FallbackChain
from incidentscribe.llm.demo import DemoLLM
from incidentscribe.llm.fake import FakeLLM
from incidentscribe.llm.providers import AnthropicClient, GeminiClient, OpenAIClient
from incidentscribe.llm.structured import (
    StructuredOutputError,
    complete_structured,
    extract_json,
)

__all__ = [
    "AnthropicClient",
    "Completion",
    "DemoLLM",
    "FakeLLM",
    "FallbackChain",
    "GeminiClient",
    "LLMClient",
    "LLMError",
    "LLMUnavailable",
    "Message",
    "OpenAIClient",
    "StructuredOutputError",
    "build_client",
    "complete_structured",
    "extract_json",
]


def build_client() -> LLMClient:
    """The client the app runs with, from configuration.

    `LLM_PROVIDER=fake` is the default so a fresh clone, and CI, work with no
    keys. Otherwise the named provider goes first and whichever others have a
    key follow it, so a dead provider degrades instead of stopping the agent.
    """
    if settings.llm_provider == "fake":
        return FakeLLM(repeat_last=True)

    if settings.llm_provider == "demo":
        # No key, but a working pipeline: writes a draft from the real tool
        # output. Template filling, not a model. See llm/demo.py.
        return DemoLLM()

    available: dict[str, LLMClient] = {}
    if settings.anthropic_api_key:
        available["anthropic"] = AnthropicClient(settings.anthropic_api_key)
    if settings.openai_api_key:
        available["openai"] = OpenAIClient(settings.openai_api_key)
    if settings.gemini_api_key:
        available["gemini"] = GeminiClient(settings.gemini_api_key)

    if not available:
        raise LLMUnavailable(
            f"LLM_PROVIDER={settings.llm_provider!r} but no API key is set. "
            "Set one, or use LLM_PROVIDER=fake."
        )

    preferred = available.pop(settings.llm_provider, None)
    ordered = ([preferred] if preferred else []) + list(available.values())
    return FallbackChain(ordered)
