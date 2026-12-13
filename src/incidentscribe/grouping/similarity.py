"""Is this alert related to that incident?

The spec's window rule is "same service, within ten minutes". The eval showed
what that costs: 200 alerts over 10 labelled scenarios collapsed into 7
incidents at pairwise precision 0.442 with recall 1.000 -- it never split a
real incident, but it merged unrelated ones, because two different failures in
`payments` inside the same ten minutes are not the same incident.

So the window now needs a second signal as well as the clock: the alert must
look like something the incident has already seen. Still no LLM -- token
overlap on the normalised message, which is cheap, deterministic, and
explainable to the engineer who gets paged.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9_]+")
# The normaliser leaves placeholders like <n> and <id> behind. They carry no
# information about which failure this is, and glued to a unit they produce a
# junk token ("<n>ms"), so they come out before tokenising rather than being
# filtered afterwards.
_PLACEHOLDER = re.compile(r"<[a-z]+>")

# Words that say nothing about which failure this is. Without this, two
# unrelated alerts share "the", "after", "failed" and score as related.
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "to",
        "of",
        "for",
        "in",
        "on",
        "at",
        "is",
        "are",
        "was",
        "were",
        "has",
        "have",
        "had",
        "it",
        "its",
        "this",
        "that",
        "with",
        "from",
        "by",
        "or",
        "be",
        "been",
        "after",
        "before",
        "during",
        "than",
        "then",
        "too",
        "very",
        "<n>",
        "<id>",
        "<hex>",
        "<uuid>",
        "<ip>",
        "<ts>",
    }
)


def tokens(normalised_message: str) -> frozenset[str]:
    """Content words of an already-normalised message."""
    return frozenset(
        token
        for token in _TOKEN.findall(_PLACEHOLDER.sub(" ", normalised_message.lower()))
        if token not in _STOPWORDS and len(token) > 1
    )


def jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    """Overlap of two token sets, 0.0 to 1.0. Two empty sets count as identical."""
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def is_related(
    incoming_alertname: str,
    incoming_normalised: str,
    seen: list[tuple[str, str]],
    *,
    min_similarity: float,
) -> bool:
    """True when the incoming alert looks like something in `seen`.

    `seen` is (alertname, normalised_message) for the alerts already attached to
    the candidate incident. Two ways to qualify:

    1. The same alertname fired. The same rule firing again is the same
       problem, whatever the message says.
    2. The message shares enough content words with one already on the
       incident, which is what catches a cascade that is worded differently.
    """
    if not seen:
        return False

    incoming_name = incoming_alertname.strip().lower()
    if any(incoming_name == name.strip().lower() for name, _ in seen):
        return True

    incoming_tokens = tokens(incoming_normalised)
    return any(jaccard(incoming_tokens, tokens(message)) >= min_similarity for _, message in seen)
