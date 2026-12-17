#!/usr/bin/env python3
"""Score exported agent runs against simulator labels without an LLM judge.

Input format is documented in docs/eval.md. This tool does not run the agent or
invent predictions: callers must export their observed drafts and tool outputs.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def score_runs(scenarios: list[dict], runs: list[dict]) -> dict:
    """Count exact cause-label matches and citations found in recorded outputs."""
    labels = {item["id"]: item["cause_label"] for item in scenarios}
    if len(labels) != len(scenarios):
        raise ValueError("duplicate scenario IDs in labels")
    seen = set()
    matched = grounded = citations = 0
    durations = []
    for run in runs:
        scenario_id = run["scenario_id"]
        if scenario_id not in labels or scenario_id in seen:
            raise ValueError(f"unknown or duplicate scenario: {scenario_id}")
        seen.add(scenario_id)
        matched += run.get("predicted_cause_label") == labels[scenario_id]
        outputs = run.get("tool_outputs", [])
        if not isinstance(outputs, list) or not all(isinstance(v, str) for v in outputs):
            raise ValueError("tool_outputs must be a list of recorded strings")
        for cause in run.get("draft", {}).get("likely_causes", []):
            for evidence in cause.get("evidence", []):
                quote = evidence.get("quote", "")
                if not isinstance(quote, str):
                    raise ValueError("evidence quote must be a string")
                citations += 1
                grounded += bool(quote) and any(quote in output for output in outputs)
        duration = run.get("draft_latency_ms")
        if duration is not None:
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration < 0
            ):
                raise ValueError("draft_latency_ms must be a finite non-negative number")
            durations.append(duration)
    return {
        "scenarios_scored": len(runs),
        "scenarios_available": len(labels),
        "root_cause_matches": matched,
        "citations": citations,
        "grounded_citations": grounded,
        "draft_latency_samples": len(durations),
        "draft_latency_p50_ms": statistics.median(durations) if durations else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, help="JSON list of exported agent runs")
    parser.add_argument("--scenarios", type=Path, default=ROOT / "sample_data" / "scenarios.json")
    args = parser.parse_args()
    try:
        scenarios = json.loads(args.scenarios.read_text(encoding="utf-8"))
        runs = json.loads(args.runs.read_text(encoding="utf-8"))
        print(json.dumps(score_runs(scenarios, runs), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot score agent runs: {exc}\n")


if __name__ == "__main__":
    main()
