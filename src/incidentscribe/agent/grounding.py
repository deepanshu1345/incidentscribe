"""Check that a cause's evidence actually appears in the tool output.

This is the answer to "how do you know the model didn't make it up?". A cause
is kept only if every quote it cites can be found in something a tool really
returned. Nothing here asks a model to mark its own homework.

Matching is deliberately forgiving about shape and strict about substance: a
quote is normalised for whitespace and case before the search, because a model
reflows text it copies, but the words themselves have to be there. A quote that
has been paraphrased will not match, which is the point.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from incidentscribe.agent.state import Evidence, IncidentDraft, LikelyCause
from incidentscribe.tools.base import ToolResult

_WHITESPACE = re.compile(r"\s+")
# Short quotes match by accident. "error" appears in every log file.
MIN_QUOTE_CHARS = 12


def _flatten(value: object) -> str:
    """Every string in a tool payload, lowercased with whitespace collapsed."""
    return _WHITESPACE.sub(" ", json.dumps(value, default=str).lower())


@dataclass(frozen=True)
class GroundingReport:
    kept: list[LikelyCause]
    dropped: list[str]
    checked: int
    found: int

    @property
    def grounded_share(self) -> float:
        """Share of cited evidence that was found. Reported in docs/results.md."""
        return self.found / self.checked if self.checked else 1.0


def _quote_is_present(quote: str, haystack: str) -> bool:
    cleaned = _WHITESPACE.sub(" ", quote.strip().lower())
    if len(cleaned) < MIN_QUOTE_CHARS:
        # Too short to be meaningful on its own; require an exact token match
        # rather than a substring, so "error" does not ground a whole cause.
        return f" {cleaned} " in f" {haystack} "
    return cleaned in haystack


def check_evidence(evidence: Evidence, haystack: str) -> bool:
    """A reference on its own is not evidence; the quote has to be there too."""
    if not _quote_is_present(evidence.quote, haystack):
        return False
    ref = _WHITESPACE.sub(" ", evidence.ref.strip().lower())
    # A commit sha is checkable on its own. A log timestamp often is not,
    # because the model may cite the line it quoted without the exact stamp.
    if evidence.kind == "commit" and ref:
        return ref in haystack
    return True


def validate_draft(draft: IncidentDraft, tool_results: list[ToolResult]) -> GroundingReport:
    """Keep the causes whose evidence checks out, and say what was dropped."""
    haystack = " ".join(_flatten(result.data) for result in tool_results if result.ok)

    kept: list[LikelyCause] = []
    dropped: list[str] = []
    checked = 0
    found = 0

    for cause in draft.likely_causes:
        if not cause.evidence:
            dropped.append(f"{cause.cause} (no evidence cited)")
            continue

        good = []
        for evidence in cause.evidence:
            checked += 1
            if check_evidence(evidence, haystack):
                found += 1
                good.append(evidence)

        if len(good) == len(cause.evidence):
            kept.append(cause)
        elif good:
            dropped.append(
                f"{cause.cause} ({len(cause.evidence) - len(good)} of "
                f"{len(cause.evidence)} quotes not found in any tool output)"
            )
        else:
            dropped.append(f"{cause.cause} (no cited evidence found in any tool output)")

    return GroundingReport(kept=kept, dropped=dropped, checked=checked, found=found)
