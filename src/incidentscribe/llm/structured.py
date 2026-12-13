"""Get a validated Pydantic object out of a model, or fail loudly.

An LLM will happily wrap JSON in prose, in a code fence, or get one field
wrong. Two defences, in this order:

1. Pull the JSON out of whatever it sent.
2. If validation fails, send the validation error back once and ask for a
   correction. Exactly once -- an unbounded repair loop is how an agent burns
   a budget on a model that will never comply.
"""

from __future__ import annotations

import json
import logging
import re

from pydantic import BaseModel, ValidationError

from incidentscribe.llm.base import Completion, LLMClient, Message

log = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


class StructuredOutputError(ValueError):
    """The model could not produce the requested shape, even after a repair."""


def extract_json(text: str) -> str:
    """Find the JSON in a reply that may be fenced or padded with prose."""
    if match := _FENCE.search(text):
        return match.group(1).strip()

    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        return text.strip()

    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for i, char in enumerate(text[start:], start=start):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return text[start:].strip()


async def complete_structured[T: BaseModel](
    client: LLMClient,
    messages: list[Message],
    schema: type[T],
    *,
    max_tokens: int = 2048,
) -> tuple[T, Completion]:
    """Return a validated `schema` instance and the completion that produced it."""
    completion = await client.complete(messages, max_tokens=max_tokens)
    try:
        return _parse(completion.text, schema), completion
    except StructuredOutputError as exc:
        # Python unbinds the `except` name at the end of the block, so keep the
        # message: the repair prompt is built from it below.
        first_error = str(exc)
        log.info("structured output invalid, asking for one repair: %s", first_error)

    repair = [
        *messages,
        Message(role="assistant", content=completion.text),
        Message(
            role="user",
            content=(
                "That response did not match the required schema. "
                f"The error was:\n{first_error}\n\n"
                "Reply with corrected JSON only. No prose, no code fence, no explanation. "
                f"It must validate against this schema:\n{json.dumps(schema.model_json_schema())}"
            ),
        ),
    ]
    repaired = await client.complete(repair, max_tokens=max_tokens)
    parsed = _parse(repaired.text, schema)  # a second failure is a real failure
    return parsed, repaired


def _parse[T: BaseModel](text: str, schema: type[T]) -> T:
    payload = extract_json(text)
    try:
        return schema.model_validate_json(payload)
    except ValidationError as exc:
        raise StructuredOutputError(
            f"{schema.__name__} validation failed: {exc.errors(include_url=False)}"
        ) from exc
    except ValueError as exc:
        raise StructuredOutputError(f"not valid JSON: {exc}; got {payload[:200]!r}") from exc
