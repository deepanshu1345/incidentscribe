"""The fallback chain. No network: every client here is a fake or a stub."""

from __future__ import annotations

import asyncio

import pytest

from incidentscribe.llm import (
    Completion,
    FakeLLM,
    FallbackChain,
    LLMError,
    LLMUnavailable,
    Message,
)

PROMPT = [Message(role="user", content="why did payments fall over?")]


class SlowClient:
    """Sleeps past any sane timeout."""

    name = "slow"
    model = "slow-1"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, messages, *, max_tokens: int = 2048) -> Completion:
        self.calls += 1
        await asyncio.sleep(30)
        raise AssertionError("should never get here")


class BrokenClient:
    name = "broken"
    model = "broken-1"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, messages, *, max_tokens: int = 2048) -> Completion:
        self.calls += 1
        raise LLMError("502 from upstream")


async def test_the_first_healthy_client_answers():
    good = FakeLLM(["it was the db pool"])
    chain = FallbackChain([good, BrokenClient()])

    result = await chain.complete(PROMPT)

    assert result.text == "it was the db pool"
    assert result.tried == ("fake",)
    assert result.attempts == 1


async def test_a_failing_client_falls_through_to_the_next():
    broken = BrokenClient()
    chain = FallbackChain([broken, FakeLLM(["recovered"])])

    result = await chain.complete(PROMPT)

    assert result.text == "recovered"
    assert broken.calls == 1
    assert result.tried == ("broken", "fake")
    assert result.attempts == 2


async def test_a_hanging_client_is_cut_off_and_does_not_block_the_agent():
    slow = SlowClient()
    chain = FallbackChain([slow, FakeLLM(["answered by the fallback"])], timeout=0.05)

    result = await asyncio.wait_for(chain.complete(PROMPT), timeout=5)

    assert result.text == "answered by the fallback"
    assert slow.calls == 1
    assert result.provider == "fake"


async def test_when_everything_fails_it_raises_one_clear_error():
    chain = FallbackChain([BrokenClient(), SlowClient()], timeout=0.05)

    with pytest.raises(LLMUnavailable) as caught:
        await chain.complete(PROMPT)

    message = str(caught.value)
    assert "broken: 502 from upstream" in message
    assert "slow: timed out" in message


async def test_an_empty_chain_is_a_programming_error():
    with pytest.raises(ValueError, match="at least one client"):
        FallbackChain([])


async def test_the_fake_records_what_it_was_asked():
    fake = FakeLLM(["ok"])

    await fake.complete([Message(role="system", content="be terse"), *PROMPT])

    assert fake.call_count == 1
    assert "be terse" in fake.last_prompt()
    assert "payments" in fake.last_prompt()
