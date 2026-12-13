"""Provider wire formats, mocked with respx. No key, no network, no spend."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from incidentscribe.llm import (
    AnthropicClient,
    GeminiClient,
    LLMError,
    Message,
    OpenAIClient,
)

PROMPT = [Message(role="system", content="be terse"), Message(role="user", content="why?")]


@respx.mock
async def test_anthropic_reply_is_parsed_and_the_system_prompt_is_hoisted():
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "the db pool"}],
                "usage": {"input_tokens": 11, "output_tokens": 4},
            },
        )
    )

    result = await AnthropicClient("k").complete(PROMPT)

    assert result.text == "the db pool"
    assert result.provider == "anthropic"
    assert result.input_tokens == 11
    sent = route.calls.last.request
    body = json.loads(sent.read())
    # The system prompt becomes a top-level field, not a message, which is what
    # the Messages API expects.
    assert body["system"] == "be terse"
    assert body["messages"] == [{"role": "user", "content": "why?"}]
    assert sent.headers["x-api-key"] == "k"
    assert sent.headers["anthropic-version"] == "2023-06-01"


@respx.mock
async def test_openai_reply_is_parsed():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "a bad config"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 3},
            },
        )
    )

    result = await OpenAIClient("k").complete(PROMPT)

    assert result.text == "a bad config"
    assert result.provider == "openai"
    assert result.output_tokens == 3


@respx.mock
async def test_gemini_reply_is_parsed():
    respx.post(url__startswith="https://generativelanguage.googleapis.com").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "a leak"}]}}],
                "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2},
            },
        )
    )

    result = await GeminiClient("k").complete(PROMPT)

    assert result.text == "a leak"
    assert result.provider == "gemini"


@respx.mock
async def test_an_http_error_becomes_an_llm_error_the_chain_can_fall_back_from():
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(429, text="rate limited")
    )

    with pytest.raises(LLMError, match="http 429"):
        await AnthropicClient("k").complete(PROMPT)


@respx.mock
async def test_a_transport_error_becomes_an_llm_error_too():
    respx.post("https://api.anthropic.com/v1/messages").mock(
        side_effect=httpx.ConnectError("no route to host")
    )

    with pytest.raises(LLMError, match="transport error"):
        await AnthropicClient("k").complete(PROMPT)


@respx.mock
async def test_an_unexpected_body_shape_is_an_llm_error_not_a_keyerror():
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(200, json={"surprise": True})
    )

    with pytest.raises(LLMError, match="unexpected shape"):
        await AnthropicClient("k").complete(PROMPT)
