"""What the rest of the project is allowed to assume about an LLM.

One narrow interface, so the agent never imports a vendor SDK and the tests
never need a key. Everything that varies between providers -- auth, message
shape, token fields -- stops at this boundary.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class Completion:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1
    tried: tuple[str, ...] = field(default_factory=tuple)


class LLMError(RuntimeError):
    """A provider failed in a way worth falling back from."""


class LLMUnavailable(LLMError):
    """No provider is configured or all of them failed."""


@runtime_checkable
class LLMClient(Protocol):
    name: str
    model: str

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        """Return one completion, or raise LLMError."""
        ...
