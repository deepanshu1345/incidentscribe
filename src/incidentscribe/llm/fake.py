"""The client the test suite uses.

Scripted, deterministic and offline. It exists so every test of the agent can
assert on real control flow -- step budgets, repair retries, the interrupt --
without a network call, a key or a cent of spend.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from incidentscribe.llm.base import Completion, LLMError, Message


class FakeLLM:
    """Replay a list of responses, in order.

    A response is either a string, or an exception instance to raise, or a
    callable taking the messages and returning a string. The callable form is
    how a test makes the fake react to what the agent actually asked.
    """

    name = "fake"

    def __init__(
        self,
        responses: Sequence[str | BaseException | Callable[[list[Message]], str]] | None = None,
        *,
        model: str = "fake-1",
        repeat_last: bool = False,
    ) -> None:
        self.model = model
        self._responses = list(responses or ["{}"])
        self._repeat_last = repeat_last
        self.calls: list[list[Message]] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def last_prompt(self) -> str:
        """Everything the agent sent on the most recent call, joined."""
        if not self.calls:
            raise AssertionError("FakeLLM was never called")
        return "\n".join(m.content for m in self.calls[-1])

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        self.calls.append(list(messages))

        if not self._responses:
            raise LLMError("FakeLLM ran out of scripted responses")

        response = (
            self._responses[0]
            if self._repeat_last and len(self._responses) == 1
            else self._responses.pop(0)
        )

        if isinstance(response, BaseException):
            raise response
        if callable(response):
            response = response(list(messages))

        return Completion(
            text=response,
            provider=self.name,
            model=self.model,
            input_tokens=sum(len(m.content) // 4 for m in messages),
            output_tokens=len(response) // 4,
        )
