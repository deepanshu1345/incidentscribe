"""Try providers in order, each with a hard timeout.

The rule the agent depends on: `complete()` either returns a Completion or
raises LLMUnavailable. It never hangs, and it never raises a vendor exception,
so no caller has to know which provider answered.
"""

from __future__ import annotations

import asyncio
import logging

from incidentscribe.config import settings
from incidentscribe.llm.base import Completion, LLMClient, LLMError, LLMUnavailable, Message

log = logging.getLogger(__name__)


class FallbackChain:
    name = "chain"

    def __init__(self, clients: list[LLMClient], *, timeout: float | None = None) -> None:
        if not clients:
            raise ValueError("a fallback chain needs at least one client")
        self._clients = clients
        self._timeout = timeout if timeout is not None else settings.llm_timeout_seconds

    @property
    def model(self) -> str:
        return self._clients[0].model

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        tried: list[str] = []
        failures: list[str] = []

        for client in self._clients:
            tried.append(client.name)
            try:
                async with asyncio.timeout(self._timeout):
                    completion = await client.complete(messages, max_tokens=max_tokens)
            except TimeoutError:
                failures.append(f"{client.name}: timed out after {self._timeout:g}s")
                log.warning("llm %s timed out, falling back", client.name)
                continue
            except LLMError as exc:
                failures.append(f"{client.name}: {exc}")
                log.warning("llm %s failed (%s), falling back", client.name, exc)
                continue

            return Completion(
                text=completion.text,
                provider=completion.provider,
                model=completion.model,
                input_tokens=completion.input_tokens,
                output_tokens=completion.output_tokens,
                attempts=len(tried),
                tried=tuple(tried),
            )

        raise LLMUnavailable("every provider failed: " + "; ".join(failures))
