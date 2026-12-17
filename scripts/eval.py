#!/usr/bin/env python3
"""Measure alert grouping against generated labels on a running local API.

Use a fresh database for meaningful results. This script sends synthetic alerts
and therefore changes the target application's database.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def choose2(n: int) -> int:
    return n * (n - 1) // 2


def pairwise_scores(assignments: list[tuple[str, str]]) -> dict:
    """Pairwise grouping scores: scenarios are truth; incident IDs are predictions."""
    truth = Counter(label for label, _ in assignments)
    predicted = Counter(incident for _, incident in assignments)
    both = Counter(assignments)
    true_positive = sum(choose2(count) for count in both.values())
    predicted_pairs = sum(choose2(count) for count in predicted.values())
    actual_pairs = sum(choose2(count) for count in truth.values())
    return {
        "alerts": len(assignments),
        "predicted_incidents": len(predicted),
        "true_positive_pairs": true_positive,
        "predicted_pairs": predicted_pairs,
        "actual_pairs": actual_pairs,
        "precision": true_positive / predicted_pairs if predicted_pairs else None,
        "recall": true_positive / actual_pairs if actual_pairs else None,
    }


def evaluate(payloads: list[dict], base_url: str) -> tuple[dict, list[float]]:
    assignments = []
    latencies = []
    for scenario in payloads:
        body = json.dumps(scenario["payload"]).encode()
        request = Request(
            f"{base_url.rstrip('/')}/alerts",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.perf_counter()
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        latencies.append((time.perf_counter() - started) * 1000)
        alerts = scenario["payload"]["alerts"]
        incidents = result.get("incidents", [])
        if result.get("accepted") != len(alerts) or len(incidents) != len(alerts):
            raise ValueError(
                "API must return one incident entry for each accepted alert; "
                "grouping cannot otherwise be evaluated"
            )
        assignments.extend((scenario["scenario_id"], str(item["id"])) for item in incidents)
    return pairwise_scores(assignments), latencies


def preserve_comparison(previous: str) -> str:
    """Keep the labeled historical comparison when refreshing current measurements."""
    marker = "\n## Grouping comparison\n"
    return marker + previous.split(marker, 1)[1] if marker in previous else ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--data", type=Path, default=ROOT / "sample_data" / "alerts.json")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "results.md")
    args = parser.parse_args()
    try:
        payloads = json.loads(args.data.read_text(encoding="utf-8"))
        if not payloads:
            raise ValueError("no scenario payloads provided")
        scores, latencies = evaluate(payloads, args.base_url)
    except (OSError, URLError, ValueError, KeyError) as exc:
        parser.exit(1, f"Evaluation failed: {exc}\n")

    def fmt(value):
        return "undefined" if value is None else f"{value:.3f}"

    text = (
        "# Measured results\n\n"
        "Synthetic grouping evaluation; existing incidents may affect results. "
        "Scenarios for the same service overlap in time, testing whether the window "
        "merges distinct causes.\n\n"
        f"Command: `python scripts/eval.py --base-url {args.base_url}`\n\n"
        f"- Alerts: {scores['alerts']}\n"
        f"- Scenario labels: {len(payloads)}\n"
        f"- Predicted incidents: {scores['predicted_incidents']}\n"
        f"- Pairwise precision: {fmt(scores['precision'])}\n"
        f"- Pairwise recall: {fmt(scores['recall'])}\n"
        f"- Mean webhook latency per scenario: {sum(latencies) / len(latencies):.1f} ms\n\n"
        "These are synthetic grouping results, not measurements of root-cause accuracy, "
        "grounding, or draft latency.\n"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        text += preserve_comparison(args.output.read_text(encoding="utf-8"))
    args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
