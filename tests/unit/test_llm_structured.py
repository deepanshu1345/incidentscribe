"""Structured output: extraction, and the single repair retry."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from incidentscribe.llm import (
    FakeLLM,
    Message,
    StructuredOutputError,
    complete_structured,
    extract_json,
)


class Cause(BaseModel):
    cause: str
    confidence: float = Field(ge=0.0, le=1.0)


PROMPT = [Message(role="user", content="name the cause")]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"a": 1}', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('Sure! Here you go:\n{"a": 1}\nHope that helps.', '{"a": 1}'),
        ('{"a": "}"}', '{"a": "}"}'),
        ('{"a": {"b": 2}} trailing', '{"a": {"b": 2}}'),
        ('[{"a": 1}]', '[{"a": 1}]'),
    ],
)
def test_json_is_found_however_it_is_wrapped(raw: str, expected: str) -> None:
    assert extract_json(raw) == expected


def test_a_brace_inside_a_string_does_not_end_the_object() -> None:
    # The naive "find the last }" approach gets this wrong.
    assert extract_json('{"msg": "oops {not json}"} tail') == '{"msg": "oops {not json}"}'


async def test_valid_json_parses_on_the_first_try():
    fake = FakeLLM(['{"cause": "db pool lowered", "confidence": 0.8}'])

    parsed, completion = await complete_structured(fake, PROMPT, Cause)

    assert parsed.cause == "db pool lowered"
    assert fake.call_count == 1
    assert completion.provider == "fake"


async def test_prose_wrapped_json_still_parses_without_a_repair():
    fake = FakeLLM(['Here it is:\n```json\n{"cause": "bad url", "confidence": 0.5}\n```'])

    parsed, _ = await complete_structured(fake, PROMPT, Cause)

    assert parsed.cause == "bad url"
    assert fake.call_count == 1


async def test_an_invalid_response_gets_exactly_one_repair_attempt():
    fake = FakeLLM(
        [
            '{"cause": "db pool lowered", "confidence": 7}',  # out of range
            '{"cause": "db pool lowered", "confidence": 0.7}',
        ]
    )

    parsed, _ = await complete_structured(fake, PROMPT, Cause)

    assert parsed.confidence == 0.7
    assert fake.call_count == 2
    # The repair prompt must actually tell the model what was wrong.
    assert "confidence" in fake.last_prompt()
    assert "less than or equal to 1" in fake.last_prompt()


async def test_two_bad_responses_give_up_instead_of_looping():
    fake = FakeLLM(['{"nope": 1}', '{"still": "wrong"}'])

    with pytest.raises(StructuredOutputError):
        await complete_structured(fake, PROMPT, Cause)

    assert fake.call_count == 2  # not 3, not forever


async def test_a_reply_with_no_json_at_all_is_reported_clearly():
    fake = FakeLLM(["I am not able to help with that.", "Still no."])

    with pytest.raises(StructuredOutputError, match="not valid JSON|validation failed"):
        await complete_structured(fake, PROMPT, Cause)
