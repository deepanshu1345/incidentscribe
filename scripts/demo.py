#!/usr/bin/env python3
"""Send one synthetic alert batch and prepare a draft for human review."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def request(url: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else b""
    req = Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=120) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--data", type=Path, default=ROOT / "sample_data/alerts.json")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    try:
        scenarios = json.loads(args.data.read_text(encoding="utf-8"))
        if not scenarios:
            raise ValueError("No synthetic alert scenarios available")
        result = request(f"{base}/alerts", scenarios[0]["payload"])
        incident_id = result["incidents"][0]["id"]
        outcome = request(f"{base}/incidents/{incident_id}/draft")
        print(f"Accepted {result['accepted']} alerts. Incident: {incident_id}.")
        print(f"Status: {outcome['status']}. Review at {base}/")
        if outcome.get("errors"):
            print("Agent errors: " + "; ".join(outcome["errors"]))
        if not outcome.get("awaiting_approval"):
            parser.exit(1, "The incident is not awaiting review.\n")
    except (OSError, HTTPError, URLError, ValueError, KeyError, IndexError) as exc:
        parser.exit(1, f"Demo failed: {exc}\n")


if __name__ == "__main__":
    main()
