"""Prompts. Kept in one file so they can be read and changed without the graph."""

from __future__ import annotations

import json

from incidentscribe.tools.base import ToolResult

SYSTEM = """You are an on-call engineer's assistant. You read evidence that has
already been gathered and write an incident report for a human to approve.

Hard rules:
- Every likely cause must cite evidence copied verbatim from the tool output you
  were given. Copy the text exactly; do not paraphrase it.
- Evidence you cannot find in the tool output does not exist. Say so instead of
  guessing, and lower your confidence accordingly.
- If the evidence does not identify a cause, say that plainly. "Unclear from the
  available evidence" is a valid and useful answer.
- Reply with JSON only. No prose, no code fence."""


def _render(results: list[ToolResult]) -> str:
    parts = []
    for result in results:
        if result.ok:
            parts.append(f"### {result.tool}\n{json.dumps(result.data, indent=2, default=str)}")
        else:
            parts.append(f"### {result.tool}\nUNAVAILABLE: {result.summary()}")
    return "\n\n".join(parts) if parts else "No tool output was collected."


def investigate_prompt(
    service: str, alert_summary: str, results: list[ToolResult], steps_left: int
) -> str:
    return f"""Service: {service}

Alerts:
{alert_summary}

Evidence gathered so far:
{_render(results)}

You may request up to {steps_left} more tool calls, or none.

Available tools:
- search_logs(service, query, since_minutes=30) - find log lines containing a string
- error_summary(service, since_minutes=30) - the most frequent errors
- recent_commits(service_path, since_hours=24) - recent commits touching a service
- show_diff(sha, max_lines=200) - the contents of one commit

Request a call only if it would change the report. Each one spends part of a
fixed budget, and an incident report that is late is worth less than one that is
slightly less complete.

Reply with JSON: {{"done": bool, "requests": [{{"tool": str, "args": object, "why": str}}]}}"""


def draft_prompt(
    service: str, alert_summary: str, results: list[ToolResult], note: str | None = None
) -> str:
    feedback = ""
    if note:
        feedback = f"""

A reviewer rejected your previous draft with this note. Address it directly:
{note}"""

    return f"""Write the incident report for {service}.

Alerts:
{alert_summary}

Evidence:
{_render(results)}{feedback}

Reply with JSON in exactly this shape:
{{
  "summary": "what happened, under 400 characters",
  "impact": "who or what is affected",
  "timeline": [{{"at": "ISO timestamp", "what": "what happened then"}}],
  "likely_causes": [
    {{
      "cause": "the cause",
      "evidence": [{{"kind": "log" or "commit", "ref": "sha or timestamp",
                     "quote": "text copied verbatim from the evidence above"}}],
      "confidence": 0.0
    }}
  ],
  "next_steps": ["what the on-call engineer should do now"]
}}

Between one and three causes, most likely first. Every cause needs at least one
piece of evidence, quoted exactly."""


def redraft_prompt(dropped: list[str]) -> str:
    """Sent when the grounding check threw causes out."""
    listed = "\n".join(f"- {item}" for item in dropped)
    return f"""These causes were removed because their evidence could not be found
in the tool output:

{listed}

Write the report again. Use only evidence that appears verbatim in the tool
output you were given. If that leaves you without a confident cause, say the
cause is unclear and keep the confidence low. Do not invent a replacement."""
