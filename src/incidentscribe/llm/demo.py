"""An offline stand-in that produces a usable draft, for the demo.

`FakeLLM` is for tests: it replays a script. This one is for `make demo` and for
anyone who clones the repo without an API key. It reads the evidence out of the
prompt it was given and writes a draft that quotes it verbatim, so the draft
passes the same grounding check a real model's would.

It is not a language model and does not pretend to be one. It is deterministic
template filling over the tool output, and the README says so. It exists so the
pipeline -- grouping, tools, grounding, approval, persistence -- can be
demonstrated end to end for free.
"""

from __future__ import annotations

import json
import re
from typing import Any

from incidentscribe.llm.base import Completion, Message
from incidentscribe.llm.structured import extract_json

_BLOCK_HEADING = re.compile(r"^### (\w+)$", re.M)


def _evidence_from(prompt: str) -> dict[str, Any]:
    """Pull the tool payloads back out of the rendered prompt.

    Each payload is a balanced JSON object after a `### toolname` heading, and
    the last one is followed by more prose rather than the end of the string --
    so the object is found by brace matching, not by a lookahead for what comes
    after it. A regex that assumed the latter silently saw only the first tool.
    """
    found: dict[str, Any] = {}
    headings = list(_BLOCK_HEADING.finditer(prompt))

    for index, heading in enumerate(headings):
        start = heading.end()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(prompt)
        body = prompt[start:end]
        if "{" not in body:
            continue
        try:
            found[heading.group(1)] = json.loads(extract_json(body))
        except (json.JSONDecodeError, ValueError):
            continue

    return found


class DemoLLM:
    """Writes a grounded draft from whatever the tools returned."""

    name = "demo"
    model = "offline-demo"

    def __init__(self) -> None:
        self.calls: list[list[Message]] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def last_prompt(self) -> str:
        return "\n".join(message.content for message in self.calls[-1])

    async def complete(self, messages: list[Message], *, max_tokens: int = 2048) -> Completion:
        self.calls.append(list(messages))
        prompt = "\n".join(message.content for message in messages)

        if '"done"' in prompt and '"requests"' in prompt:
            text = self._plan(prompt)
        else:
            text = self._draft(prompt)

        return Completion(text=text, provider=self.name, model=self.model)

    def _plan(self, prompt: str) -> str:
        """Ask for one commit diff if a commit is known, otherwise stop."""
        evidence = _evidence_from(prompt)
        commits = (evidence.get("recent_commits") or {}).get("commits") or []
        already_seen = "### show_diff" in prompt

        if commits and not already_seen:
            return json.dumps(
                {
                    "done": False,
                    "requests": [
                        {
                            "tool": "show_diff",
                            "args": {"sha": commits[0]["sha"]},
                            "why": "the most recent change to this service",
                        }
                    ],
                }
            )
        return json.dumps({"done": True, "requests": []})

    def _draft(self, prompt: str) -> str:
        evidence = _evidence_from(prompt)
        errors = (evidence.get("error_summary") or {}).get("errors") or []
        commits = (evidence.get("recent_commits") or {}).get("commits") or []
        lines = (evidence.get("search_logs") or {}).get("lines") or []

        top_error = errors[0] if errors else None
        error_text = (top_error or {}).get("message") or (lines[0]["message"] if lines else "")
        count = (top_error or {}).get("count", len(lines))

        causes: list[dict[str, Any]] = []

        if commits and error_text:
            commit = commits[0]
            causes.append(
                {
                    "cause": f"the change in {commit['sha']} ({commit['message']})",
                    "evidence": [
                        {"kind": "commit", "ref": commit["sha"], "quote": commit["message"]},
                        {
                            "kind": "log",
                            "ref": (top_error or {}).get("first_seen", ""),
                            "quote": error_text,
                        },
                    ],
                    "confidence": 0.6,
                }
            )
        elif error_text:
            causes.append(
                {
                    "cause": "the failure described in the most frequent error",
                    "evidence": [
                        {
                            "kind": "log",
                            "ref": (top_error or {}).get("first_seen", ""),
                            "quote": error_text,
                        }
                    ],
                    "confidence": 0.4,
                }
            )
        else:
            # No evidence came back. Say so rather than invent a cause: that is
            # the behaviour the grounding check is there to enforce.
            causes.append(
                {
                    "cause": "unclear from the available evidence; no tool output was collected",
                    "evidence": [],
                    "confidence": 0.1,
                }
            )

        service = _service_from(prompt)
        summary = (
            f"{service} reported {count} occurrence(s) of: {error_text[:150]}"
            if error_text
            else f"{service} raised alerts but no evidence could be collected"
        )

        return json.dumps(
            {
                "summary": summary[:400],
                "impact": f"{service} is degraded; see the alert count for scale.",
                "timeline": (
                    [{"at": (top_error or {}).get("first_seen", ""), "what": "errors began"}]
                    if top_error
                    else []
                ),
                "likely_causes": causes,
                "next_steps": [
                    "confirm the cited change is responsible",
                    "roll it back or raise the limit it lowered",
                ],
            }
        )


# Anchored to the exact lines the prompts write. A loose "incident report for
# (\S+)" also matched the system prompt's "an incident report for a human",
# and every summary came out about a service called "a".
_SERVICE_LINES = (
    re.compile(r"^Service: (\S+)$", re.M),
    re.compile(r"^Write the incident report for (.+?)\.$", re.M),
)


def _service_from(prompt: str) -> str:
    for pattern in _SERVICE_LINES:
        if match := pattern.search(prompt):
            return match.group(1).strip()
    return "the service"
