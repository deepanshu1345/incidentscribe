# Measured results

Synthetic grouping evaluation; existing incidents may affect results. Scenarios for the same service overlap in time, testing whether the window merges distinct causes.

Command: `python scripts/eval.py --base-url http://127.0.0.1:8000`

- Alerts: 200
- Scenario labels: 10
- Predicted incidents: 10
- Pairwise precision: 1.000
- Pairwise recall: 1.000
- Mean webhook latency per scenario: 58.0 ms

These are synthetic grouping results, not measurements of root-cause accuracy, grounding, or draft latency.

## Grouping comparison

The following runs used the same ten labeled scenarios (200 alerts) on a cleared test database. The original rule grouped any recent alerts for the same service; the revised rule also checks alert-name or message similarity. The comparison is a historical snapshot, retained when `scripts/eval.py` refreshes the latest run.

| Rule | Predicted incidents | Pairwise precision | Pairwise recall |
| --- | ---: | ---: | ---: |
| Time window only | 7 | 0.442 | 1.000 |
| Time window plus similarity | 10 | 1.000 | 1.000 |

These synthetic scenarios were designed to represent distinct problems. A score of 1.000 on this small set does not establish production accuracy. To reproduce the original time-only behavior with the current code, start a fresh test database and set `GROUPING_MIN_SIMILARITY=0` before starting the app; then generate fixtures and run the grouping evaluation. Measurements will vary with timing and data already present.

## Local review workflow check

On 2026-12-17, with PostgreSQL and the deterministic `demo` backend, a local synthetic run accepted 20 alerts and produced a draft awaiting approval. The report endpoint returned HTTP 409 before approval. After stopping and restarting the application, approving the same incident returned `approved` and the report was present. A separate synthetic incident returned to `awaiting_approval` after rejection with a reviewer note. The test used real local MCP servers, generated logs and Git data, and PostgreSQL; the demo backend is template-based, not an LLM.

To exercise the same path, start the application using the README instructions, run `make demo`, and select the incident on the dashboard. For the restart check, stop and restart the application after the draft appears, then approve it. The 157-test suite also passed against a separate test database. These observations do not measure production reliability or root-cause accuracy.
