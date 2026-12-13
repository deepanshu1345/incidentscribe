"""Turn an alert message into a stable shape so near-duplicates collapse.

No LLM here on purpose: grouping must be cheap, deterministic and explainable.
The same storm has to produce the same fingerprint every single time, including
after a restart, and an on-call engineer has to be able to read the rule.

The order of the substitutions matters. UUIDs and hex blobs go before plain
numbers, otherwise the digits inside a UUID get replaced first and the UUID
pattern no longer matches.
"""

from __future__ import annotations

import re

_SUBSTITUTIONS: list[tuple[re.Pattern[str], str]] = [
    # uuid, with or without dashes
    (
        re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
        "<uuid>",
    ),
    # ipv4, optionally with a port
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<ip>"),
    # iso-8601 timestamps
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}:\d{2}(?:\.\d+)?z?\b", re.I), "<ts>"),
    # key=value identifiers. A log writes ids as `conn_id=8f2a1c`, and the value
    # may be hex, digits or a word. Without this rule `conn=000009` normalises
    # to a number while `conn=8f2a1c` normalises to hex, and one storm splits
    # into two incidents -- which is exactly what a test caught.
    (
        re.compile(
            r"\b([a-z_]*(?:id|key|token|conn|req|trace|span|session|txn|pod|host|instance))"
            r"(_id)?=[^\s,;)\]}]+",
            re.I,
        ),
        r"\1\2=<id>",
    ),
    # hex ids: 0x-prefixed, or a bare run of 6+ hex chars that is not all digits
    (re.compile(r"\b0x[0-9a-f]+\b", re.I), "<hex>"),
    (re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{6,}\b", re.I), "<hex>"),
    # durations and sizes keep their unit, because the unit carries meaning
    (re.compile(r"\b\d+(?:\.\d+)?\s?(ms|s|m|h|kb|mb|gb|%)\b", re.I), r"<n>\1"),
    # anything else numeric
    (re.compile(r"\b\d+(?:\.\d+)?\b"), "<n>"),
]

_WHITESPACE = re.compile(r"\s+")


def normalise_message(message: str) -> str:
    """Lowercase, strip variable parts, collapse whitespace.

    >>> normalise_message("DB pool exhausted: timeout after 5000ms (conn_id=8f2a1c)")
    'db pool exhausted: timeout after <n>ms (conn_id=<id>)'
    """
    text = message.strip().lower()
    for pattern, replacement in _SUBSTITUTIONS:
        text = pattern.sub(replacement, text)
    return _WHITESPACE.sub(" ", text).strip()
